# App: attendance
# Responsibilities: AttendanceRecord, TeacherPunctualityLog.
#
# This app records what happened during a session — whether each student
# was present, and whether the teacher was on time.
#
# No structural model changes from the original design. The key improvement
# in this rebuild is downstream, in the service layer (attendance/services.py):
# when fetching the student list for a session, the service now queries
# Enrollment (academics) instead of "all students in the department".
# That means AttendanceRecord rows are always created against students who
# are genuinely enrolled in the course — not every student in the department.
#
# Cross-app dependencies (string FK references):
#   AttendanceRecord.student  → accounts.CustomUser
#   AttendanceRecord.session  → scheduling.Session
#   TeacherPunctualityLog.teacher, .recorded_by → accounts.CustomUser
#   TeacherPunctualityLog.session               → scheduling.Session

from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import UniqueConstraint
from django.utils import timezone
from django.utils.translation import gettext_lazy as _


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

class AttendanceStatus(models.TextChoices):
    # Student attendance is binary in the Algerian system: a student either
    # attended the session or did not. Tardiness for students is not tracked
    # separately. Teacher punctuality, which IS tracked, lives on
    # TeacherPunctualityLog and uses PunctualityStatus instead.
    PRESENT = "PRESENT", _("Present")
    ABSENT  = "ABSENT",  _("Absent")


class PunctualityStatus(models.TextChoices):
    LATE    = "LATE",    _("Late")
    ABSENT  = "ABSENT",  _("Absent")
    EXCUSED = "EXCUSED", _("Excused")


class JustificationKind(models.TextChoices):
    MEDICAL        = "MEDICAL",        _("Medical")
    ADMINISTRATIVE = "ADMINISTRATIVE", _("Administrative")
    FAMILY         = "FAMILY",         _("Family")
    OTHER          = "OTHER",          _("Other")


class JustificationStatus(models.TextChoices):
    PENDING  = "PENDING",  _("Pending review")
    APPROVED = "APPROVED", _("Approved")
    REJECTED = "REJECTED", _("Rejected")


# Course-status states surfaced by the absence-rule service.
# Stored nowhere — derived from AttendanceRecord count.
#
# NEW POLICY (v2): Exclusion is based on TOTAL absences only (5 total).
# WARNING_JUSTIFIED is kept for backward compatibility but is no longer
# emitted by the service. WARNING_UNJUSTIFIED is used for total-based warnings.
class CourseAbsenceState(models.TextChoices):
    NORMAL              = "NORMAL",              _("Normal")
    WARNING_JUSTIFIED   = "WARNING_JUSTIFIED",   _("Warning — approaching absence limit")
    WARNING_UNJUSTIFIED = "WARNING_UNJUSTIFIED", _("Warning — approaching absence limit")
    EXCLUDED            = "EXCLUDED",            _("Excluded from final exam")


# ---------------------------------------------------------------------------
# 1. AttendanceRecord
# ---------------------------------------------------------------------------

class AttendanceRecord(models.Model):
    """
    Records whether a student was present, absent, or late for a session.

    One row per student per session. The UniqueConstraint prevents duplicate
    records for the same student/session pair.

    Critical constraint: the attendance date must not be in the future.
    Enforced in clean(). A DB-level CheckConstraint cannot reference
    timezone.localdate() dynamically, so application-level enforcement is
    the correct approach here.

    Important: the student FK here should always correspond to a student
    who has an Enrollment row for the session's course. The attendance service
    (attendance/services.py) enforces this when creating records — it fetches
    the student list from Enrollment, not from StudentProfile.department.
    """

    student    = models.ForeignKey(
        "accounts.CustomUser",
        on_delete=models.CASCADE,
        related_name="attendance_records",
        limit_choices_to={"role": "STUDENT"},
    )
    session    = models.ForeignKey(
        "scheduling.Session",
        on_delete=models.CASCADE,
        related_name="attendance_records",
    )
    date       = models.DateField(
        help_text=_("Date the session took place. Must not be in the future."),
    )
    status     = models.CharField(
        max_length=10,
        choices=AttendanceStatus.choices,
        default=AttendanceStatus.PRESENT,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-date"]
        constraints = [
            UniqueConstraint(
                fields=["student", "session"],
                name="unique_student_session_attendance",
            ),
        ]

    def clean(self):
        if self.date and self.date > timezone.localdate():
            raise ValidationError(
                {"date": _("Attendance cannot be recorded for a future date.")}
            )

    def __str__(self):
        return f"{self.student} | {self.session} | {self.status}"


# ---------------------------------------------------------------------------
# 2. TeacherPunctualityLog
# ---------------------------------------------------------------------------

class TeacherPunctualityLog(models.Model):
    """
    Logged by a Section Head, Department Head, or Admin when a teacher
    is late, absent, or excused for a session.

    The teacher_notified flag records whether the teacher has been informed.
    In the current system this is set manually. A future Celery-based
    notification system should set it automatically upon email dispatch.

    recorded_by is nullable (SET_NULL) to preserve log history if the
    person who recorded the log is later deactivated.
    """

    teacher          = models.ForeignKey(
        "accounts.CustomUser",
        on_delete=models.CASCADE,
        related_name="punctuality_logs",
        limit_choices_to={"role": "TEACHER"},
    )
    session          = models.ForeignKey(
        "scheduling.Session",
        on_delete=models.CASCADE,
        related_name="punctuality_logs",
        null=True,
        blank=True,
        help_text=_("The session this log entry relates to, if applicable."),
    )
    date             = models.DateField()
    status           = models.CharField(
        max_length=8,
        choices=PunctualityStatus.choices,
    )
    reason           = models.TextField(blank=True)
    teacher_notified = models.BooleanField(
        default=False,
        help_text=_(
            "True once the teacher has been notified of this log entry. "
            "Set automatically by the notification service when implemented."
        ),
    )
    recorded_by      = models.ForeignKey(
        "accounts.CustomUser",
        on_delete=models.SET_NULL,
        null=True,
        related_name="punctuality_logs_recorded",
        limit_choices_to={"role__in": ["DEPT_HEAD", "ADMIN"]},
    )
    created_at       = models.DateTimeField(auto_now_add=True)
    updated_at       = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-date"]

    def __str__(self):
        return f"{self.teacher} | {self.date} | {self.status}"


# ---------------------------------------------------------------------------
# 3. AbsenceJustification
# ---------------------------------------------------------------------------

class AbsenceJustification(models.Model):
    """
    A justification submitted for an ABSENT AttendanceRecord.

    Lifecycle:
      PENDING  → submitted by the student (or created on their behalf by
                 staff). The justification status is PENDING until reviewed.
      APPROVED → reviewed by Department Head / Admin.
                 The justification_status shown to teacher changes to
                 "Justified" but the absence STILL COUNTS toward exclusion.
      REJECTED → reviewed and rejected. The absence remains unjustified.

    IMPORTANT (v2 policy):
      Approving a justification does NOT change the exclusion calculation.
      A student is excluded after 5 TOTAL absences regardless of whether
      they are justified or unjustified. The justification status is
      purely informational — it is displayed to the teacher and the
      department head but does not remove the absence from the count.

    One justification per record (OneToOne). If a student needs to resubmit
    after a rejection, the record's justification is overwritten.

    Teacher justifications (for punctuality logs) have attendance_record = NULL
    and instead use teacher + absence_date fields.
    """

    attendance_record = models.OneToOneField(
        "attendance.AttendanceRecord",
        on_delete=models.CASCADE,
        related_name="justification",
        null=True,
        blank=True,
        help_text=_("Required for student justifications. NULL for teacher justifications."),
    )
    
    # For teacher justifications (when attendance_record is NULL)
    teacher = models.ForeignKey(
        "accounts.CustomUser",
        on_delete=models.CASCADE,
        related_name="teacher_justifications",
        null=True,
        blank=True,
        limit_choices_to={"role": "TEACHER"},
        help_text=_("Teacher this justification applies to (for teacher punctuality)."),
    )
    
    absence_date = models.DateField(
        null=True,
        blank=True,
        help_text=_("Date of absence (required for teacher justifications)."),
    )
    
    kind = models.CharField(
        max_length=16,
        choices=JustificationKind.choices,
        default=JustificationKind.OTHER,
    )
    document = models.FileField(
        upload_to="justifications/%Y/%m/",
        blank=True,
        null=True,
        help_text=_("Optional supporting document (medical certificate, etc.)."),
    )
    note = models.TextField(
        blank=True,
        help_text=_("Free-text explanation submitted by the student."),
    )
    status = models.CharField(
        max_length=10,
        choices=JustificationStatus.choices,
        default=JustificationStatus.PENDING,
    )
    submitted_by = models.ForeignKey(
        "accounts.CustomUser",
        on_delete=models.SET_NULL,
        null=True,
        related_name="justifications_submitted",
        help_text=_(
            "Whoever filed this justification — usually the student, "
            "occasionally a staff member acting on their behalf."
        ),
    )
    reviewed_by = models.ForeignKey(
        "accounts.CustomUser",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="justifications_reviewed",
        limit_choices_to={"role__in": ["DEPT_HEAD", "ADMIN"]},
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    review_note = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]

    def clean(self):
        # Student justification validation
        if self.attendance_record_id:
            if self.attendance_record.status != AttendanceStatus.ABSENT:
                raise ValidationError({
                    "attendance_record": _(
                        "Only ABSENT attendance records can be justified."
                    ),
                })
        # Teacher justification validation
        else:
            if not self.teacher_id:
                raise ValidationError({
                    "teacher": _("Teacher is required for teacher justifications."),
                })
            if not self.absence_date:
                raise ValidationError({
                    "absence_date": _("Absence date is required for teacher justifications."),
                })
                
        if self.status in {JustificationStatus.APPROVED, JustificationStatus.REJECTED}:
            if not self.reviewed_by_id:
                raise ValidationError({
                    "reviewed_by": _(
                        "A reviewer must be set when approving or rejecting."
                    ),
                })

    @property
    def is_approved(self) -> bool:
        return self.status == JustificationStatus.APPROVED

    def __str__(self):
        if self.attendance_record_id:
            return f"Student Justification[{self.status}] for {self.attendance_record_id}"
        return f"Teacher Justification[{self.status}] for {self.teacher}"


# ---------------------------------------------------------------------------
# 4. QRToken  (dynamic QR-code attendance)
# ---------------------------------------------------------------------------

import hashlib
import hmac
import secrets

from django.conf import settings


QR_TTL_SECONDS = 30  # each QR code lives for 30 seconds


class QRToken(models.Model):
    """
    A short-lived signed token embedded in a QR code shown by a teacher.

    Lifecycle
    ---------
    1. Teacher opens "QR Code Attendance" for a session.
    2. Frontend calls POST /api/attendance/qr/generate/<session_id>/
       every 30 s to obtain a fresh token.
    3. A student scans the code → POST /api/attendance/qr/scan/
       validates token authenticity, expiry, enrollment, and duplicate.
    4. On success an AttendanceRecord (PRESENT) is created.

    Token format
    ------------
    The token stored in the DB (and embedded in the QR payload) is::

        <random_hex_16>.<hmac_sha256_hex>

    HMAC covers: random_part + session_id + expires_at (ISO string).
    This prevents students from forging tokens for different sessions
    or extending expiry.
    """

    session    = models.ForeignKey(
        "scheduling.Session",
        on_delete=models.CASCADE,
        related_name="qr_tokens",
    )
    token      = models.CharField(
        max_length=128,
        unique=True,
        db_index=True,
        help_text=_("HMAC-signed opaque token embedded in the QR code."),
    )
    issued_at  = models.DateTimeField(default=timezone.now)
    expires_at = models.DateTimeField(
        help_text=_("30 seconds after issued_at."),
    )
    is_revoked = models.BooleanField(
        default=False,
        help_text=_("Manually revoked tokens are never accepted."),
    )

    class Meta:
        ordering = ["-issued_at"]

    # ------------------------------------------------------------------
    # Factory
    # ------------------------------------------------------------------
    @classmethod
    def issue(cls, session: "scheduling.Session") -> "QRToken":
        """Create and persist a fresh token for *session*."""
        now = timezone.now()
        expires = now + timezone.timedelta(seconds=QR_TTL_SECONDS)

        random_part = secrets.token_hex(16)
        sig = cls._sign(random_part, session.pk, expires.isoformat())
        token_str = f"{random_part}.{sig}"

        return cls.objects.create(
            session=session,
            token=token_str,
            issued_at=now,
            expires_at=expires,
        )

    # ------------------------------------------------------------------
    # Validation helpers
    # ------------------------------------------------------------------
    @classmethod
    def _sign(cls, random_part: str, session_id: int, expires_iso: str) -> str:
        key   = settings.SECRET_KEY.encode()
        msg   = f"{random_part}:{session_id}:{expires_iso}".encode()
        return hmac.new(key, msg, digestmod=hashlib.sha256).hexdigest()

    def is_valid(self) -> bool:
        """True iff the token has not expired and has not been revoked."""
        return (not self.is_revoked) and (timezone.now() <= self.expires_at)

    def verify_signature(self) -> bool:
        parts = self.token.split(".", 1)
        if len(parts) != 2:
            return False
        random_part, provided_sig = parts
        expected = self._sign(random_part, self.session_id, self.expires_at.isoformat())
        return hmac.compare_digest(expected, provided_sig)

    def __str__(self):
        return f"QRToken[session={self.session_id}, expires={self.expires_at}]"

# ---------------------------------------------------------------------------
# 5. ManualAbsenceRecord
# ---------------------------------------------------------------------------
#
# Teacher-initiated absence record for a student in a specific course.
# Designed for the "Student Attendance" teacher interface:
#   - 2 = partial absence (2 out of 3 hours, i.e. 2/3)
#   - 3 = full absence   (3 out of 3 hours, i.e. 3/3)
#
# This is separate from the QR/session-based AttendanceRecord because it
# allows manual tracking per course, not per individual session.
# ---------------------------------------------------------------------------

class AbsenceWeight(models.IntegerChoices):
    PARTIAL = 2, _("2/3 (Partial absence)")
    FULL    = 3, _("3/3 (Full absence)")


class ManualAbsenceRecord(models.Model):
    """
    A manually-entered absence for a student in a course, recorded by a teacher.

    absence_weight:
      2 = attended partially (2/3 of the session)
      3 = fully absent (3/3 of the session)

    One record per (student, course, date) — the teacher can update the weight
    but cannot create two absence entries for the same student/course/day.
    """

    student       = models.ForeignKey(
        "accounts.CustomUser",
        on_delete=models.CASCADE,
        related_name="manual_absence_records",
        limit_choices_to={"role": "STUDENT"},
    )
    course        = models.ForeignKey(
        "academics.Course",
        on_delete=models.CASCADE,
        related_name="manual_absences",
    )
    recorded_by   = models.ForeignKey(
        "accounts.CustomUser",
        on_delete=models.CASCADE,
        related_name="manual_absences_recorded",
        limit_choices_to={"role": "TEACHER"},
    )
    absence_weight = models.PositiveSmallIntegerField(
        choices=AbsenceWeight.choices,
        help_text=_("2 = partial absence (2/3), 3 = full absence (3/3)"),
    )
    date          = models.DateField()
    note          = models.TextField(
        blank=True,
        help_text=_("Optional note from the teacher."),
    )
    created_at    = models.DateTimeField(auto_now_add=True)
    updated_at    = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-date", "student__last_name"]
        verbose_name = _("Manual Absence Record")
        verbose_name_plural = _("Manual Absence Records")
        constraints = [
            models.UniqueConstraint(
                fields=["student", "course", "date"],
                name="unique_manual_absence_per_student_course_date",
            ),
        ]

    def __str__(self):
        return (
            f"{self.student.get_full_name()} | {self.course} | "
            f"{self.date} | {self.absence_weight}/3"
        )