# attendance/services.py
#
# Owns attendance recording, justification workflow, and the Algerian
# absence-rule computation.
#
# Key invariants
# --------------
# 1. Students are sourced from Enrollment (academics), never from
#    StudentProfile.department. Records are only created for students who
#    are genuinely enrolled in the course.
# 2. Absence status is computed PER COURSE PER SEMESTER, not globally.
#    The threshold (configurable in settings):
#       - ABSENCE_MAX_TOTAL (5) total absences → EXCLUDED  (regardless of justified/unjustified)
#       - ABSENCE_WARN_TOTAL (4) total absences → WARNING
# 3. Justification status (APPROVED/REJECTED/PENDING) is INFORMATIONAL ONLY.
#    It is stored and displayed but does NOT affect the exclusion calculation.
#    Approving a justification does NOT convert an absence from unjustified to
#    justified for exclusion purposes — only the total count matters.
# 4. EXCLUDED is a derived state, never stored. Service helpers re-compute
#    it on demand.
# 5. Attendance submission blocks students already EXCLUDED in that course.

from __future__ import annotations

import datetime
from datetime import date
import profile
from typing import Iterable, Optional

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Count, Exists, OuterRef, Q
from django.utils import timezone

from .models import (
    AbsenceJustification,
    AttendanceRecord,
    AttendanceStatus,
    CourseAbsenceState,
    JustificationStatus,
    PunctualityStatus,
    TeacherPunctualityLog,
    JustificationKind,
)
from apps.academics.models import Enrollment


# ---------------------------------------------------------------------------
# Absence policy thresholds
# ---------------------------------------------------------------------------

def _policy() -> dict:
    """Read absence-rule thresholds from settings, with safe defaults.

    NEW POLICY (v2):
      Exclusion is based solely on TOTAL absences (justified + unjustified).
      The justification status is informational only and does NOT affect exclusion.

      Defaults:
        max_total  = 5  -> student is excluded after 5 total absences
        warn_total = 4  -> student gets a warning at 4 total absences

    Legacy keys (max_unjustified, max_justified, warn_unjustified, warn_justified)
    are kept for backward compatibility with templates/analytics that may still
    reference them, but they are no longer used for exclusion calculations.
    """
    max_total  = getattr(settings, "ABSENCE_MAX_TOTAL",  5)
    warn_total = getattr(settings, "ABSENCE_WARN_TOTAL", max_total - 1)
    return {
        # New total-based keys
        "max_total":  max_total,
        "warn_total": warn_total,
        # Legacy keys -- kept for template/analytics backward compat
        "max_justified":    max_total,
        "max_unjustified":  max_total,
        "warn_justified":   warn_total,
        "warn_unjustified": warn_total,
    }


# ---------------------------------------------------------------------------
# Per-course absence counters
# ---------------------------------------------------------------------------

def _course_absence_counts(student, course) -> tuple[int, int]:
    """
    Return (justified_count, unjustified_count) for a student in a course.

    NOTE: These counts are now INFORMATIONAL ONLY. Exclusion is determined
    by the total (justified + unjustified), not by either bucket alone.
    A record is "justified" iff it has a OneToOne AbsenceJustification
    with status APPROVED.
    """
    approved = AbsenceJustification.objects.filter(
        attendance_record=OuterRef("pk"),
        status=JustificationStatus.APPROVED,
    )
    qs = (
        AttendanceRecord.objects
        .filter(
            student=student,
            session__timetable__course=course,
            status=AttendanceStatus.ABSENT,
        )
        .annotate(_justified=Exists(approved))
    )
    aggregated = qs.aggregate(
        justified=Count("id", filter=Q(_justified=True)),
        unjustified=Count("id", filter=Q(_justified=False)),
    )
    return (aggregated["justified"] or 0, aggregated["unjustified"] or 0)


def _course_full_counts(student, course) -> dict:
    """
    Return a complete attendance count dict for a student in a course:
    {present, justified, unjustified, total_sessions}

    A single pass over AttendanceRecord annotated with justification status.
    """
    approved = AbsenceJustification.objects.filter(
        attendance_record=OuterRef("pk"),
        status=JustificationStatus.APPROVED,
    )
    qs = (
        AttendanceRecord.objects
        .filter(
            student=student,
            session__timetable__course=course,
        )
        .annotate(_justified=Exists(approved))
    )
    agg = qs.aggregate(
        total=Count("id"),
        present=Count("id", filter=Q(status=AttendanceStatus.PRESENT)),
        justified=Count(
            "id",
            filter=Q(status=AttendanceStatus.ABSENT, _justified=True),
        ),
        unjustified=Count(
            "id",
            filter=Q(status=AttendanceStatus.ABSENT, _justified=False),
        ),
    )
    total = agg["total"] or 0
    present = agg["present"] or 0
    justified = agg["justified"] or 0
    unjustified = agg["unjustified"] or 0
    return {
        "present": present,
        "justified": justified,
        "unjustified": unjustified,
        "total_sessions": total,
        "attendance_rate": round((present / total) * 100) if total > 0 else 0,
    }


def _state_for_counts(justified: int, unjustified: int) -> str:
    """Map (justified, unjustified) -> CourseAbsenceState value.

    NEW POLICY: Only the TOTAL absence count matters for exclusion.
    The justified/unjustified split is informational only.

    EXCLUDED takes precedence over WARNING, which takes precedence over NORMAL.
    The WARNING state is now a single WARNING_UNJUSTIFIED used for
    total-based warnings (name kept for backward compat with templates).
    """
    p = _policy()
    total = justified + unjustified
    if total >= p["max_total"]:
        return CourseAbsenceState.EXCLUDED
    if total >= p["warn_total"]:
        return CourseAbsenceState.WARNING_UNJUSTIFIED
    return CourseAbsenceState.NORMAL


def get_student_course_status(student, course) -> dict:
    """
    Return the full absence-rule status for a student in a single course.

    Shape
    -----
    {
        "course_id": int,
        "course_name": str,
        "present": int,
        "justified": int,       # informational — does NOT affect exclusion
        "unjustified": int,     # informational — does NOT affect exclusion
        "total_absences": int,  # THE value used for exclusion (justified + unjustified)
        "total_sessions": int,
        "attendance_rate": int,          # 0-100
        "max_total": int,               # exclusion threshold (default 5)
        "max_justified": int,           # backward-compat alias for max_total
        "max_unjustified": int,         # backward-compat alias for max_total
        "state": CourseAbsenceState value,
        "is_excluded": bool,
        "is_warning": bool,
    }
    """
    counts = _course_full_counts(student, course)
    justified = counts["justified"]
    unjustified = counts["unjustified"]
    state = _state_for_counts(justified, unjustified)
    p = _policy()
    return {
        "course_id":        course.pk,
        "course_name":      course.name,
        "present":          counts["present"],
        "justified":        justified,
        "unjustified":      unjustified,
        "total_absences":   justified + unjustified,
        "total_sessions":   counts["total_sessions"],
        "attendance_rate":  counts["attendance_rate"],
        "max_total":        p["max_total"],
        "max_justified":    p["max_justified"],
        "max_unjustified":  p["max_unjustified"],
        "state":            state,
        "is_excluded":      state == CourseAbsenceState.EXCLUDED,
        "is_warning":       state in {
            CourseAbsenceState.WARNING_JUSTIFIED,
            CourseAbsenceState.WARNING_UNJUSTIFIED,
        },
    }


def get_student_status_overview(student) -> list[dict]:
    """
    Return the per-course status for every course the student is enrolled in.

    Used by the student dashboard and by Section/Dept Head dashboards
    listing at-risk students.
    """
    courses = (
        Enrollment.objects
        .filter(student=student, is_active=True)
        .select_related("course")
        .values_list("course", flat=True)
    )
    from apps.academics.models import Course
    qs = Course.objects.filter(pk__in=list(courses))
    return [get_student_course_status(student, c) for c in qs]


def _course_full_counts_by_type(student, course, session_type: str) -> dict:
    """
    Return attendance counts for a student in a course filtered by session_type
    ('TD', 'TP', or 'COURS').
    """
    approved = AbsenceJustification.objects.filter(
        attendance_record=OuterRef("pk"),
        status=JustificationStatus.APPROVED,
    )
    qs = (
        AttendanceRecord.objects
        .filter(
            student=student,
            session__timetable__course=course,
            session__timetable__session_type=session_type,
        )
        .annotate(_justified=Exists(approved))
    )
    agg = qs.aggregate(
        total=Count("id"),
        present=Count("id", filter=Q(status=AttendanceStatus.PRESENT)),
        justified=Count(
            "id",
            filter=Q(status=AttendanceStatus.ABSENT, _justified=True),
        ),
        unjustified=Count(
            "id",
            filter=Q(status=AttendanceStatus.ABSENT, _justified=False),
        ),
    )
    total = agg["total"] or 0
    present = agg["present"] or 0
    justified = agg["justified"] or 0
    unjustified = agg["unjustified"] or 0
    return {
        "present": present,
        "justified": justified,
        "unjustified": unjustified,
        "total_sessions": total,
        "attendance_rate": round((present / total) * 100) if total > 0 else 0,
    }


def get_student_course_status_by_type(student, course) -> dict:
    """
    Return per-course attendance broken down by session type (TD / TP).

    The student's section/group assignment determines which TD/TP sessions
    they are expected to attend. Only sessions targeting the student's
    section (for TD) or group (for TP) are counted.

    Shape
    -----
    {
        "course_id": int,
        "course_name": str,
        "has_td": bool,
        "has_tp": bool,
        "overall": { present, justified, unjustified, total_sessions,
                     attendance_rate, state, is_excluded, is_warning,
                     max_justified, max_unjustified },
        "td": { present, justified, unjustified, total_sessions,
                attendance_rate } | None,
        "tp": { present, justified, unjustified, total_sessions,
                attendance_rate } | None,
    }
    """
    from apps.scheduling.models import Session, Timetable

    profile = getattr(student, "student_profile", None)
    student_section_id = profile.section_id if profile else None
    student_group_id = profile.group_id if profile else None

    p = _policy()
    counts = _course_full_counts(student, course)
    justified = counts["justified"]
    unjustified = counts["unjustified"]
    state = _state_for_counts(justified, unjustified)

    overall = {
        "present":        counts["present"],
        "justified":      justified,
        "unjustified":    unjustified,
        "total_absences": justified + unjustified,
        "total_sessions": counts["total_sessions"],
        "attendance_rate": counts["attendance_rate"],
        "state":          state,
        "is_excluded":    state == CourseAbsenceState.EXCLUDED,
        "is_warning":     state in {
            CourseAbsenceState.WARNING_JUSTIFIED,
            CourseAbsenceState.WARNING_UNJUSTIFIED,
        },
        "max_total":       p["max_total"],
        "max_justified":   p["max_justified"],
        "max_unjustified": p["max_unjustified"],
    }

    # --- TD breakdown (only for the student's own section) ----------------
    td_data = None
    if course.has_td and student_section_id:
        approved = AbsenceJustification.objects.filter(
            attendance_record=OuterRef("pk"),
            status=JustificationStatus.APPROVED,
        )
        td_qs = (
            AttendanceRecord.objects
            .filter(
                student=student,
                session__timetable__course=course,
                session__timetable__session_type="TD",
                session__timetable__section_id=student_section_id,
            )
            .annotate(_justified=Exists(approved))
        )
        td_agg = td_qs.aggregate(
            total=Count("id"),
            present=Count("id", filter=Q(status=AttendanceStatus.PRESENT)),
            justified=Count("id", filter=Q(status=AttendanceStatus.ABSENT, _justified=True)),
            unjustified=Count("id", filter=Q(status=AttendanceStatus.ABSENT, _justified=False)),
        )
        td_total = td_agg["total"] or 0
        td_present = td_agg["present"] or 0
        td_data = {
            "present":        td_present,
            "justified":      td_agg["justified"] or 0,
            "unjustified":    td_agg["unjustified"] or 0,
            "total_sessions": td_total,
            "attendance_rate": round((td_present / td_total) * 100) if td_total > 0 else 0,
        }

    # --- TP breakdown (only for the student's own group) ------------------
    tp_data = None
    if course.has_tp and student_group_id:
        approved = AbsenceJustification.objects.filter(
            attendance_record=OuterRef("pk"),
            status=JustificationStatus.APPROVED,
        )
        tp_qs = (
            AttendanceRecord.objects
            .filter(
                student=student,
                session__timetable__course=course,
                session__timetable__session_type="TP",
                session__timetable__group_id=student_group_id,
            )
            .annotate(_justified=Exists(approved))
        )
        tp_agg = tp_qs.aggregate(
            total=Count("id"),
            present=Count("id", filter=Q(status=AttendanceStatus.PRESENT)),
            justified=Count("id", filter=Q(status=AttendanceStatus.ABSENT, _justified=True)),
            unjustified=Count("id", filter=Q(status=AttendanceStatus.ABSENT, _justified=False)),
        )
        tp_total = tp_agg["total"] or 0
        tp_present = tp_agg["present"] or 0
        tp_data = {
            "present":        tp_present,
            "justified":      tp_agg["justified"] or 0,
            "unjustified":    tp_agg["unjustified"] or 0,
            "total_sessions": tp_total,
            "attendance_rate": round((tp_present / tp_total) * 100) if tp_total > 0 else 0,
        }

    return {
        "course_id":   course.pk,
        "course_name": course.name,
        "has_td":      course.has_td,
        "has_tp":      course.has_tp,
        "overall":     overall,
        "td":          td_data,
        "tp":          tp_data,
    }


def get_student_status_overview_by_type(student) -> list[dict]:
    """
    Return per-course attendance broken down by TD/TP for every enrolled course.
    Used by the student attendance status page.
    """
    courses = (
        Enrollment.objects
        .filter(student=student, is_active=True)
        .select_related("course")
        .values_list("course", flat=True)
    )
    from apps.academics.models import Course
    qs = Course.objects.filter(pk__in=list(courses))
    return [get_student_course_status_by_type(student, c) for c in qs]


def is_student_excluded(student, course) -> bool:
    """Cheap boolean check used by submit_attendance and exam-eligibility."""
    j, u = _course_absence_counts(student, course)
    return _state_for_counts(j, u) == CourseAbsenceState.EXCLUDED


# ---------------------------------------------------------------------------
# Student list for a session
# ---------------------------------------------------------------------------

def get_students_for_session(session) -> list[dict]:
    """
    Return the enrolled students who were *expected* to attend this
    session, each annotated with their current course-absence state.

    Filtering by session type:
      - COURS → all students enrolled in the course (whole cohort).
      - TD    → students enrolled in the course AND assigned to the
                session's section.
      - TP    → students enrolled in the course AND assigned to the
                session's group.

    Students enrolled in the course but missing a section/group assignment
    are excluded from TD/TP rosters (they wouldn't be expected to attend
    a TD/TP that targets a cohort partition they don't belong to).

    Shape
    -----
    [
        {
            "student": <CustomUser>,
            "state": <CourseAbsenceState>,
            "is_excluded": bool,
            "justified": int,
            "unjustified": int,
        },
        ...
    ]
    """
    timetable = session.timetable
    course = timetable.course

    enrollments = (
        Enrollment.objects
        .filter(course=course, is_active=True)
        .select_related("student", "student__student_profile")
    )

    section_id = timetable.section_id
    group_id   = timetable.group_id
    session_type = timetable.session_type

    out = []
    for enrollment in enrollments:
        student = enrollment.student
        profile = getattr(student, "student_profile", None)

        # Cohort-narrow the roster.
        if session_type == "TD":
            if profile is None or profile.section_id != section_id:
                continue
        elif session_type == "TP":
            if profile is None or profile.group_id != group_id:
                continue
        # COURS: include everyone enrolled.

        status = get_student_course_status(student, course)
        out.append({
            "student":     student,
            "state":       status["state"],
            "is_excluded": status["is_excluded"],
            "justified":   status["justified"],
            "unjustified": status["unjustified"],
        })
    return out


# ---------------------------------------------------------------------------
# Attendance submission
# ---------------------------------------------------------------------------

@transaction.atomic
def submit_attendance(
    session,
    records: list[dict],
    submitted_by,
) -> dict:
    """
    Validate and persist attendance records for a session, then lock it.

    Excluded students (those who have already crossed an absence threshold
    in this course) are rejected. The teacher must take action through the
    Section/Dept Head — they cannot silently flip an excluded student's
    record from ABSENT to PRESENT to "save" them.

    Parameters
    ----------
    records:
        List of dicts: [{"student": <CustomUser>, "status": <str>}, ...]

    Returns
    -------
    dict with keys: created, updated, skipped_excluded, errors
    """
    if session.attendance_submitted:
        raise ValidationError(
            "Attendance for this session has already been submitted and is locked."
        )

    timetable = session.timetable
    course = timetable.course

    expected_ids = {
        row["student"].pk for row in get_students_for_session(session)
    }

    session_date = session.timetable.session_date
    created_count = updated_count = skipped_excluded = 0
    errors: list[dict] = []

    for record in records:
        student = record.get("student")
        status_value = record.get("status", AttendanceStatus.PRESENT)

        if student is None:
            errors.append({"student": None, "msg": "Student is required."})
            continue

        if student.pk not in expected_ids:
            errors.append({
                "student": student.pk,
                "msg": f"{student.get_full_name()} is not on this session's roster.",
            })
            continue

        if status_value not in AttendanceStatus.values:
            errors.append({
                "student": student.pk,
                "msg": f"Invalid status '{status_value}'.",
            })
            continue

        # Block excluded students. The session is real and they are still
        # nominally enrolled, but they are no longer eligible to attend or
        # be marked. Their record stands as-is.
        if is_student_excluded(student, course):
            skipped_excluded += 1
            errors.append({
                "student": student.pk,
                "msg": (
                    f"{student.get_full_name()} is excluded from this course "
                    "(absence threshold exceeded). Attendance cannot be recorded."
                ),
            })
            continue

        attendance = AttendanceRecord(
            student=student,
            session=session,
            date=session_date,
            status=status_value,
        )
        try:
            attendance.full_clean()
        except ValidationError as exc:
            errors.append({"student": student.pk, "msg": str(exc)})
            continue

        _, was_created = AttendanceRecord.objects.update_or_create(
            student=student,
            session=session,
            defaults={"date": session_date, "status": status_value},
        )
        if was_created:
            created_count += 1
        else:
            updated_count += 1

    # Lock the session only when no errors at all (including excluded skips).
    if not errors:
        session.attendance_submitted = True
        session.save(update_fields=["attendance_submitted", "updated_at"])

    return {
        "created":          created_count,
        "updated":          updated_count,
        "skipped_excluded": skipped_excluded,
        "errors":           errors,
    }


# ---------------------------------------------------------------------------
# Justification workflow
# ---------------------------------------------------------------------------

@transaction.atomic
def submit_justification(
    *,
    attendance_record: AttendanceRecord,
    kind: str,
    note: str = "",
    document=None,
    submitted_by,
) -> AbsenceJustification:
    """
    Create or replace the justification for an attendance record.

    If a justification already exists for this record (e.g. the student
    is resubmitting after rejection), it is overwritten and reset to
    PENDING. Approving/rejecting then becomes the reviewer's responsibility
    again — never auto-approve a resubmission.
    """
    if attendance_record.status != AttendanceStatus.ABSENT:
        raise ValidationError({
            "attendance_record":
                "Only ABSENT records can be justified.",
        })

    existing = AbsenceJustification.objects.filter(
        attendance_record=attendance_record
    ).first()

    if existing:
        existing.kind = kind
        existing.note = note
        if document is not None:
            existing.document = document
        existing.status = JustificationStatus.PENDING
        existing.reviewed_by = None
        existing.reviewed_at = None
        existing.review_note = ""
        existing.submitted_by = submitted_by
        existing.full_clean()
        existing.save()
        return existing

    justification = AbsenceJustification(
        attendance_record=attendance_record,
        kind=kind,
        note=note,
        document=document,
        submitted_by=submitted_by,
        status=JustificationStatus.PENDING,
    )
    justification.full_clean()
    justification.save()
    # Invalidate caches so department sees the new pending justification immediately
    sync_justification_to_attendance(justification)
    return justification


def list_justifications(*, reviewer, status: Optional[str] = None) -> list[dict]:
    """
    Return justifications visible to the reviewer — both student AND teacher.

    Scope rules:
      - ADMIN     → all justifications system-wide.
      - DEPT_HEAD → student justifications for students in their department
                    + teacher justifications for teachers in their department.
      - other     → empty list (no review authority).

    Each row has a ``submitter_type`` key: "STUDENT" or "TEACHER".
    """
    from apps.accounts.models import Role
    from django.db.models import Q

    qs = (
        AbsenceJustification.objects
        .select_related(
            "attendance_record__student__student_profile__department",
            "attendance_record__session__timetable__course",
            "teacher__teacher_profile__department",
        )
    )
    if status:
        qs = qs.filter(status=status)

    if reviewer.role == Role.ADMIN:
        pass  # no scoping — all justifications visible

    elif reviewer.role == Role.DEPT_HEAD:
        # headed_department is a reverse OneToOne — access directly, catch if unassigned
        try:
            dept = reviewer.headed_department
        except Exception:
            dept = None
        if dept is None:
            return []
        # Student justifications in this department
        student_q = Q(
            attendance_record__isnull=False,
            attendance_record__student__student_profile__department=dept,
        )
        # Teacher justifications for teachers in this department
        teacher_q = Q(
            attendance_record__isnull=True,
            teacher__teacher_profile__department=dept,
        )
        qs = qs.filter(student_q | teacher_q)

    else:
        return []

    qs = qs.order_by("-created_at")

    result = []
    for j in qs:
        is_teacher_justification = j.attendance_record_id is None

        if is_teacher_justification:
            # ── Teacher justification ──────────────────────────────────────
            teacher = j.teacher

            result.append({
                "id":             j.pk,
                "submitter_type": "TEACHER",
                "kind":           j.kind,
                "note":           j.note or "",
                "status":         j.status,
                "review_note":    j.review_note,
                "created_at":     j.created_at.isoformat(),
                "reviewed_at":    j.reviewed_at.isoformat() if j.reviewed_at else None,
                "document_url":   j.document.url if j.document else None,
                "absence_date":   j.absence_date.isoformat() if j.absence_date else None,
                "record":         None,
                "student":        None,
                "teacher": {
                    "id":        teacher.pk,
                    "full_name": teacher.get_full_name() or teacher.username,
                    "email":     teacher.email,
                } if teacher else None,
                "course":         None,
            })
        else:
            # ── Student justification ─────────────────────────────────────
            record  = j.attendance_record
            student = record.student
            try:
                course = record.session.timetable.course
                course_data = {"id": course.pk, "name": course.name}
            except Exception:
                course_data = None

            result.append({
                "id":             j.pk,
                "submitter_type": "STUDENT",
                "kind":           j.kind,
                "note":           j.note,
                "status":         j.status,
                "review_note":    j.review_note,
                "created_at":     j.created_at.isoformat(),
                "reviewed_at":    j.reviewed_at.isoformat() if j.reviewed_at else None,
                "document_url":   j.document.url if j.document else None,
                "absence_date":   record.date.isoformat() if record.date else None,
                "record": {
                    "id":     record.pk,
                    "date":   record.date.isoformat() if record.date else None,
                    "status": record.status,
                },
                "student": {
                    "id":        student.pk,
                    "full_name": student.get_full_name() or student.username,
                    "email":     student.email,
                },
                "teacher":  None,
                "course":   course_data,
            })

    return result


@transaction.atomic
def review_justification(
    justification: AbsenceJustification,
    *,
    approve: bool,
    reviewer,
    review_note: str = "",
) -> AbsenceJustification:
    """Approve or reject a pending justification.

    After saving, automatically synchronises all downstream state:
      - clears absence-counter caches for the student
      - invalidates teacher live-stats cache for the session
      - invalidates department-level analytics caches
    """
    from apps.accounts.models import Role
    if reviewer.role not in {Role.DEPT_HEAD, Role.ADMIN}:
        raise ValidationError({
            "reviewer": "Only Section Head, Department Head, or Admin can review.",
        })

    justification.status = (
        JustificationStatus.APPROVED if approve else JustificationStatus.REJECTED
    )
    justification.reviewed_by = reviewer
    justification.reviewed_at = timezone.now()
    justification.review_note = review_note
    justification.full_clean()
    justification.save()

    # ── Full automatic synchronisation ───────────────────────────────────────
    sync_justification_to_attendance(justification)
    return justification


# ---------------------------------------------------------------------------
# Student attendance statistics (kept for dashboards / read-only views)
# ---------------------------------------------------------------------------

def get_student_attendance_stats(
    student,
    start_date: Optional[datetime.date] = None,
    end_date: Optional[datetime.date] = None,
) -> dict:
    """
    Aggregate present/absent counts for a student across all courses.
    Use get_student_course_status / get_student_status_overview for the
    course-scoped 5/3 rule output.
    """
    qs = AttendanceRecord.objects.filter(student=student)
    if start_date:
        qs = qs.filter(date__gte=start_date)
    if end_date:
        qs = qs.filter(date__lte=end_date)

    aggregated = qs.aggregate(
        total=Count("id"),
        present=Count("id", filter=Q(status=AttendanceStatus.PRESENT)),
        absent=Count("id", filter=Q(status=AttendanceStatus.ABSENT)),
    )

    total = aggregated["total"] or 0
    present = aggregated["present"] or 0
    absent = aggregated["absent"] or 0

    attendance_rate = int((present / total) * 100) if total > 0 else 0
    absence_rate = int((absent / total) * 100) if total > 0 else 0

    return {
        "total":           total,
        "present":         present,
        "absent":          absent,
        "attendance_rate": attendance_rate,
        "absence_rate":    absence_rate,
    }


# ---------------------------------------------------------------------------
# At-risk and excluded students (per-course rule)
# ---------------------------------------------------------------------------

def get_at_risk_students(
    *,
    department=None,
    specialty=None,
    level=None,
) -> list[dict]:
    """
    Return students who are in WARNING or EXCLUDED state in at least one
    of their courses.

    Exactly one of department / specialty / level must be supplied — this
    matches the previous API contract so existing callers keep working.

    Returns
    -------
    list of dicts sorted by worst-state-first then unjustified-count desc:
        user_id, name, initials,
        worst_state, excluded_courses (list[str]), warning_courses (list[str]),
        max_unjustified_in_any_course
    """
    from apps.accounts.models import CustomUser, Role

    qs = CustomUser.objects.filter(role=Role.STUDENT)

    if specialty:
        qs = qs.filter(student_profile__specialty=specialty)
    elif level:
        qs = qs.filter(student_profile__level=level)
    elif department:
        qs = qs.filter(student_profile__department=department)
    else:
        raise ValueError("One of department, specialty, or level must be provided.")

    severity = {
        CourseAbsenceState.EXCLUDED:            3,
        CourseAbsenceState.WARNING_UNJUSTIFIED: 2,
        CourseAbsenceState.WARNING_JUSTIFIED:   1,
        CourseAbsenceState.NORMAL:              0,
    }

    result = []
    for user in qs:
        per_course = get_student_status_overview(user)
        if not per_course:
            continue
        worst = max((s["state"] for s in per_course), key=lambda v: severity[v])
        if severity[worst] == 0:
            continue

        excluded_courses = [
            s["course_name"] for s in per_course
            if s["state"] == CourseAbsenceState.EXCLUDED
        ]
        warning_courses = [
            s["course_name"] for s in per_course
            if s["state"] in {
                CourseAbsenceState.WARNING_JUSTIFIED,
                CourseAbsenceState.WARNING_UNJUSTIFIED,
            }
        ]
        max_unj = max(s["unjustified"] for s in per_course)

        initials = (
            (user.first_name[:1] if user.first_name else "")
            + (user.last_name[:1] if user.last_name else "")
        ).upper() or "NA"

        result.append({
            "user_id":          user.pk,
            "name":             user.get_full_name(),
            "initials":         initials,
            "worst_state":      worst,
            "excluded_courses": excluded_courses,
            "warning_courses":  warning_courses,
            "max_unjustified_in_any_course": max_unj,
        })

    result.sort(
        key=lambda r: (severity[r["worst_state"]], r["max_unjustified_in_any_course"]),
        reverse=True,
    )
    return result


def get_exam_eligibility(course) -> dict:
    """
    Return the exam-eligibility roster for a course.

    Shape
    -----
    {
        "course_id": int,
        "course_name": str,
        "eligible":   [ {user_id, name}, ... ],
        "excluded":   [ {user_id, name, justified, unjustified}, ... ],
    }

    Used by the Section Head before a final exam to print the official
    excluded-students list (will eventually back the MESRS-format export).
    """
    eligible: list[dict] = []
    excluded: list[dict] = []

    enrollments = (
        Enrollment.objects
        .filter(course=course, is_active=True)
        .select_related("student")
    )
    for enrollment in enrollments:
        status = get_student_course_status(enrollment.student, course)
        entry_base = {
            "user_id": enrollment.student.pk,
            "name":    enrollment.student.get_full_name(),
        }
        if status["is_excluded"]:
            excluded.append({
                **entry_base,
                "justified":   status["justified"],
                "unjustified": status["unjustified"],
            })
        else:
            eligible.append(entry_base)

    return {
        "course_id":   course.pk,
        "course_name": course.name,
        "eligible":    eligible,
        "excluded":    excluded,
    }


# ---------------------------------------------------------------------------
# Course attendance breakdown
# ---------------------------------------------------------------------------

def get_course_attendance_breakdown(course) -> list[dict]:
    """Return per-session attendance rates for a course."""
    from apps.scheduling.models import Session  # lazy import — avoid cycle

    sessions = (
        Session.objects
        .filter(timetable__course=course)
        .annotate(
            total=Count("attendance_records"),
            present=Count("attendance_records", filter=Q(attendance_records__status=AttendanceStatus.PRESENT)),
            absent=Count("attendance_records", filter=Q(attendance_records__status=AttendanceStatus.ABSENT)),
        )
        .order_by("timetable__session_date")
    )

    result = []
    for sess in sessions:
        total = sess.total or 0
        present = sess.present or 0
        result.append({
            "session_id":      sess.pk,
            "date":            sess.timetable.session_date,
            "total":           total,
            "present":         present,
            "absent":          sess.absent,
            "attendance_rate": int((present / total) * 100) if total > 0 else 0,
        })

    return result


# ---------------------------------------------------------------------------
# Teacher punctuality logging
# ---------------------------------------------------------------------------

@transaction.atomic
def log_teacher_punctuality(
    *,
    teacher,
    session=None,
    date: datetime.date,
    status: str,
    reason: str = "",
    recorded_by,
) -> TeacherPunctualityLog:
    """Create a punctuality log entry for a teacher."""
    from apps.accounts.models import Role

    if teacher.role != Role.TEACHER:
        raise ValidationError({"teacher": "Only users with the TEACHER role can be logged."})

    if status not in PunctualityStatus.values:
        raise ValidationError({"status": f"Invalid status '{status}'."})

    log = TeacherPunctualityLog(
        teacher=teacher,
        session=session,
        date=date,
        status=status,
        reason=reason,
        recorded_by=recorded_by,
        teacher_notified=False,
    )
    log.full_clean()
    log.save()
    return log


@transaction.atomic
def mark_teacher_notified(log: TeacherPunctualityLog) -> TeacherPunctualityLog:
    """Mark a punctuality log entry as having notified the teacher."""
    log.teacher_notified = True
    log.save(update_fields=["teacher_notified", "updated_at"])
    return log

# ============================================================================
# STUDENT JUSTIFICATION - Sync with Attendance Record
# ============================================================================

def sync_justification_to_attendance(justification: AbsenceJustification) -> None:
    """
    Full synchronisation after a justification is created, approved, or rejected.

    Called automatically by:
      - review_justification() after approve/reject
      - submit_justification()  after student submits (for live-stats refresh)

    Invalidates ALL caches that depend on absence / justification state so that:
      - Student dashboard reflects updated justified/unjustified counts immediately.
      - Teacher live-stats panel refreshes on next poll.
      - Department analytics and at-risk lists stay current.
      - Course statistics update without a manual page reload.
    """
    from django.core.cache import cache

    if justification.attendance_record_id:
        # ── Student justification ─────────────────────────────────────────
        record = justification.attendance_record
        # Ensure the record is properly selected_related
        if not hasattr(record, '_session_cached') or record.session_id is None:
            record = (
                AbsenceJustification.objects
                .select_related(
                    "attendance_record__student",
                    "attendance_record__session__timetable__course",
                    "attendance_record__session__timetable__teacher",
                )
                .get(pk=justification.pk)
                .attendance_record
            )

        student = record.student
        course  = record.session.timetable.course
        session = record.session

        # 1. Per-course absence counter caches
        cache.delete(f"course_absence_counts:{student.pk}:{course.pk}")
        cache.delete(f"student_course_status:{student.pk}")

        # 2. Teacher's live-stats panel for the affected session
        cache.delete(f"qr_live_stats:{session.pk}")

        # 3. Department analytics / at-risk lists
        #    Keys used by analytics/views/charts_api and dashboards
        cache.delete(f"at_risk_students")
        cache.delete(f"dept_absence_stats")
        cache.delete(f"course_breakdown:{course.pk}")
        cache.delete(f"exam_eligibility:{course.pk}")

        # 4. Student's own justification list cache (for the My Justifications page)
        cache.delete(f"my_justifications:{student.pk}")

        # 5. Department justification queue cache
        try:
            dept = student.student_profile.department
            if dept:
                cache.delete(f"dept_justification_queue:{dept.pk}")
                cache.delete(f"dept_stats:{dept.pk}")
        except Exception:
            pass

    else:
        # ── Teacher justification ─────────────────────────────────────────
        if justification.teacher_id:
            cache.delete(f"my_justifications:teacher:{justification.teacher_id}")
            try:
                dept = justification.teacher.teacher_profile.department
                if dept:
                    cache.delete(f"dept_justification_queue:{dept.pk}")
                    cache.delete(f"dept_stats:{dept.pk}")
            except Exception:
                pass


def get_student_absences(student) -> list[dict]:
    """
    Return all ABSENT attendance records for a student with justification info.
    
    Used by the student justification page to display all absences and
    allow submitting justifications.
    
    Returns:
        [
            {
                "record_id": 1,
                "date": "2025-05-13",
                "course_name": "Algorithmique",
                "course_id": 5,
                "session_id": 42,
                "session_type": "TD",
                "justification": {...} or None,
            },
            ...
        ]
    """
    from .models import AbsenceJustification, AttendanceRecord, AttendanceStatus
    
    records = (
        AttendanceRecord.objects
        .filter(student=student, status=AttendanceStatus.ABSENT)
        .select_related(
            "session__timetable__course",
            "session__timetable__classroom",
        )
        .prefetch_related("justification")
        .order_by("-date")
    )
    
    result = []
    for record in records:
        tt = record.session.timetable
        justification = getattr(record, "justification", None)
        
        item = {
            "record_id": record.pk,
            "date": record.date.isoformat(),
            "course_name": tt.course.name,
            "course_id": tt.course_id,
            "session_id": record.session_id,
            "session_type": tt.session_type,
            "justification": None,
        }
        
        if justification:
            item["justification"] = {
                "id": justification.pk,
                "kind": justification.kind,
                "note": justification.note,
                "status": justification.status,
                "document_url": justification.document.url if justification.document else None,
                "created_at": justification.created_at.isoformat(),
                "review_note": justification.review_note,
                "reviewed_at": justification.reviewed_at.isoformat() if justification.reviewed_at else None,
            }
        
        result.append(item)
    
    return result


def get_student_absence_detail_for_course(student, course) -> list[dict]:
    """
    Return all ABSENT attendance records for a student in a specific course,
    with justification status (INFORMATIONAL ONLY).

    Used by the teacher's student-list page when the teacher clicks on the
    absence count for a student to see the detailed absence history.

    The teacher can see the date and justification status but cannot approve
    or reject justifications, and cannot see uploaded documents.

    Returns:
        [
            {
                "date": "2025-05-13",
                "session_type": "TD",
                "justification_status": "Justified" | "Unjustified",
            },
            ...
        ]
    """
    approved = AbsenceJustification.objects.filter(
        attendance_record=OuterRef("pk"),
        status=JustificationStatus.APPROVED,
    )
    records = (
        AttendanceRecord.objects
        .filter(
            student=student,
            status=AttendanceStatus.ABSENT,
            session__timetable__course=course,
        )
        .annotate(_has_approved_justification=Exists(approved))
        .select_related("session__timetable")
        .order_by("-date")
    )

    result = []
    for record in records:
        tt = record.session.timetable
        result.append({
            "date": record.date.isoformat(),
            "session_type": tt.session_type,
            "justification_status": "Justified" if record._has_approved_justification else "Unjustified",
        })
    return result


# ============================================================================
# TEACHER JUSTIFICATION (Punctuality)
# ============================================================================

def submit_teacher_justification(
    *,
    teacher,
    absence_date: datetime.date,
    kind: str,
    note: str = "",
    document=None,
    log_id: Optional[int] = None,
    submitted_by,
) -> AbsenceJustification:
    """
    Submit a justification for a teacher's absence or lateness.

    Uses the teacher FK + absence_date on AbsenceJustification (not note hacks).
    If log_id is supplied the absence_date is derived from that log so the two
    stay in sync; otherwise the caller-supplied absence_date is used directly.

    Idempotent: updates an existing justification for the same teacher + date
    rather than creating a duplicate.
    """
    from .models import JustificationKind, JustificationStatus

    if kind not in [c[0] for c in JustificationKind.choices]:
        raise ValidationError({"kind": f"Invalid justification kind '{kind}'."})

    # Derive absence_date from the log when log_id is given.
    if log_id:
        log = TeacherPunctualityLog.objects.filter(pk=log_id, teacher=teacher).first()
        if log:
            absence_date = log.date

    if not absence_date:
        raise ValidationError({"absence_date": "Absence date is required."})

    # Upsert: one justification per teacher per date.
    existing = AbsenceJustification.objects.filter(
        attendance_record__isnull=True,
        teacher=teacher,
        absence_date=absence_date,
    ).first()

    if existing:
        existing.kind = kind
        existing.note = note
        if document is not None:
            existing.document = document
        existing.status = JustificationStatus.PENDING
        existing.reviewed_by = None
        existing.reviewed_at = None
        existing.review_note = ""
        existing.submitted_by = submitted_by
        existing.full_clean()
        existing.save()
        return existing

    justification = AbsenceJustification(
        attendance_record=None,
        teacher=teacher,
        absence_date=absence_date,
        kind=kind,
        note=note,
        document=document,
        submitted_by=submitted_by,
        status=JustificationStatus.PENDING,
    )
    justification.full_clean()
    justification.save()
    return justification


def get_teacher_justifications(teacher) -> list[dict]:
    """
    Return all punctuality logs for a teacher with justification info.

    Matches justifications by teacher FK + absence_date (not note hacks).
    """
    from .models import TeacherPunctualityLog, AbsenceJustification

    logs = (
        TeacherPunctualityLog.objects
        .filter(teacher=teacher)
        .select_related("session__timetable__course")
        .order_by("-date")
    )

    # Pre-fetch all justifications for this teacher keyed by absence_date.
    justifications_by_date = {}
    for j in AbsenceJustification.objects.filter(
        attendance_record__isnull=True,
        teacher=teacher,
    ).order_by("-created_at"):
        # Keep only the most recent justification per date.
        if j.absence_date not in justifications_by_date:
            justifications_by_date[j.absence_date] = j

    result = []
    for log in logs:
        js = justifications_by_date.get(log.date)

        justification = None
        if js:
            justification = {
                "id": js.pk,
                "kind": js.kind,
                "note": js.note,
                "status": js.status,
                "document_url": js.document.url if js.document else None,
                "created_at": js.created_at.isoformat(),
                "review_note": js.review_note,
                "reviewed_at": js.reviewed_at.isoformat() if js.reviewed_at else None,
            }

        result.append({
            "log_id": log.pk,
            "date": log.date.isoformat(),
            "status": log.status,
            "reason": log.reason,
            "course_name": log.session.timetable.course.name if log.session else None,
            "course_id": log.session.timetable.course_id if log.session else None,
            "session_id": log.session_id,
            "justification": justification,
        })

    return result


def review_teacher_justification(
    justification: AbsenceJustification,
    *,
    approve: bool,
    reviewer,
    review_note: str = "",
) -> AbsenceJustification:
    """
    Approve or reject a teacher's justification.
    
    When approved, the associated TeacherPunctualityLog status is NOT changed
    because that would be historical revision. Instead, the justification
    is recorded as approved for departmental records.
    """
    from .models import JustificationStatus
    from apps.accounts.models import Role
    
    if reviewer.role not in {Role.DEPT_HEAD, Role.ADMIN}:
        raise ValidationError({
            "reviewer": "Only Section Head, Department Head, or Admin can review."
        })
    
    justification.status = (
        JustificationStatus.APPROVED if approve else JustificationStatus.REJECTED
    )
    justification.reviewed_by = reviewer
    justification.reviewed_at = timezone.now()
    justification.review_note = review_note
    justification.full_clean()
    justification.save()
    
    return justification

# ============================================================================
# UNIFIED JUSTIFICATION SERVICE (Student + Teacher)
# ============================================================================

def get_my_justifications(user) -> list[dict]:
    """
    Return all absence/punctuality cases for the authenticated user,
    detecting their role automatically.

    - STUDENT: returns all ABSENT AttendanceRecords with justification info.
    - TEACHER: returns all TeacherPunctualityLog entries with justification info.

    Each item carries:
        {
            "record_id":     int | None,   # AttendanceRecord pk (student only)
            "log_id":        int | None,   # TeacherPunctualityLog pk (teacher only)
            "date":          "YYYY-MM-DD",
            "module_name":   str,          # course/module name
            "session_type":  str | None,
            "session_id":    int | None,
            "absence_status": str,         # "ABSENT" | "LATE" | "EXCUSED"
            "justification": {             # None if not submitted yet
                "id": int,
                "kind": str,
                "note": str,
                "status": str,            # PENDING|APPROVED|REJECTED
                "document_url": str|None,
                "created_at": str,
                "review_note": str,
                "reviewed_at": str|None,
            } | None,
        }
    """
    from apps.accounts.models import Role

    if user.role == Role.STUDENT:
        return _get_student_justification_cases(user)
    elif user.role == Role.TEACHER:
        return _get_teacher_justification_cases(user)
    return []


def _get_student_justification_cases(student) -> list[dict]:
    """Return ABSENT records for a student, ready for the shared justification page."""
    records = (
        AttendanceRecord.objects
        .filter(student=student, status=AttendanceStatus.ABSENT)
        .select_related(
            "session__timetable__course",
            "justification__reviewed_by",
        )
        .prefetch_related("justification")
        .order_by("-date")
    )

    result = []
    for record in records:
        tt = record.session.timetable
        justification = getattr(record, "justification", None)

        item = {
            "record_id":      record.pk,
            "log_id":         None,
            "date":           record.date.isoformat(),
            "module_name":    tt.course.name,
            "session_type":   tt.session_type,
            "session_id":     record.session_id,
            "course_id":      tt.course_id,
            "absence_status": "ABSENT",
            "justification":  None,
        }

        if justification:
            reviewer_name = None
            if justification.reviewed_by:
                reviewer_name = justification.reviewed_by.get_full_name() or justification.reviewed_by.username
            item["justification"] = {
                "id":            justification.pk,
                "kind":          justification.kind,
                "note":          justification.note,
                "status":        justification.status,
                "document_url":  justification.document.url if justification.document else None,
                "created_at":    justification.created_at.isoformat(),
                "review_note":   justification.review_note,
                "reviewed_at":   justification.reviewed_at.isoformat() if justification.reviewed_at else None,
                "reviewer_name": reviewer_name,
            }

        result.append(item)

    return result


def _get_teacher_justification_cases(teacher) -> list[dict]:
    """Return punctuality logs for a teacher, ready for the shared justification page."""
    logs = (
        TeacherPunctualityLog.objects
        .filter(teacher=teacher)
        .select_related("session__timetable__course")
        .order_by("-date")
    )

    # Pre-fetch all justifications for this teacher indexed by absence_date
    # Use select_related to get reviewer name too
    teacher_justifications = {}
    for j in AbsenceJustification.objects.filter(
        attendance_record__isnull=True,
        teacher=teacher,
    ).select_related("reviewed_by").order_by("-created_at"):
        # Only keep the most recent one per date (order_by -created_at ensures this)
        if j.absence_date not in teacher_justifications:
            teacher_justifications[j.absence_date] = j

    # Also collect justification dates that do NOT match any log
    # (submitted via "New Justification" button with no log_id)
    log_dates = {log.date for log in logs}
    orphan_justifications = [
        j for date, j in teacher_justifications.items()
        if date not in log_dates
    ]

    result = []
    for log in logs:
        # Match by date (teacher + absence_date uniquely identifies a justification)
        js = teacher_justifications.get(log.date)

        justification = None
        if js:
            reviewer_name = None
            if js.reviewed_by:
                reviewer_name = js.reviewed_by.get_full_name() or js.reviewed_by.username
            justification = {
                "id":            js.pk,
                "kind":          js.kind,
                "note":          js.note,
                "status":        js.status,
                "document_url":  js.document.url if js.document else None,
                "created_at":    js.created_at.isoformat(),
                "review_note":   js.review_note,
                "reviewed_at":   js.reviewed_at.isoformat() if js.reviewed_at else None,
                "reviewer_name": reviewer_name,
            }

        module_name = None
        session_type = None
        if log.session:
            try:
                module_name = log.session.timetable.course.name
                session_type = log.session.timetable.session_type
            except Exception:
                pass

        result.append({
            "record_id":      None,
            "log_id":         log.pk,
            "date":           log.date.isoformat(),
            "module_name":    module_name or "—",
            "session_type":   session_type,
            "session_id":     log.session_id,
            "course_id":      log.session.timetable.course_id if log.session else None,
            "absence_status": log.status,   # LATE | ABSENT | EXCUSED
            "justification":  justification,
        })

    # Append orphan justifications (submitted without a matching log)
    for js in orphan_justifications:
        reviewer_name = None
        if js.reviewed_by:
            reviewer_name = js.reviewed_by.get_full_name() or js.reviewed_by.username
        result.append({
            "record_id":      None,
            "log_id":         None,
            "date":           js.absence_date.isoformat() if js.absence_date else None,
            "module_name":    "—",
            "session_type":   None,
            "session_id":     None,
            "course_id":      None,
            "absence_status": "ABSENT",
            "justification": {
                "id":            js.pk,
                "kind":          js.kind,
                "note":          js.note,
                "status":        js.status,
                "document_url":  js.document.url if js.document else None,
                "created_at":    js.created_at.isoformat(),
                "review_note":   js.review_note,
                "reviewed_at":   js.reviewed_at.isoformat() if js.reviewed_at else None,
                "reviewer_name": reviewer_name,
            },
        })

    # Sort combined list by date descending
    result.sort(key=lambda x: x["date"] or "", reverse=True)
    return result


def submit_my_justification(
    *,
    user,
    kind: str,
    note: str = "",
    document=None,
    record_id: Optional[int] = None,
    log_id: Optional[int] = None,
    absence_date=None,
) -> AbsenceJustification:
    """
    Unified justification submission for both Student and Teacher.

    - Student: supply record_id (AttendanceRecord pk).
    - Teacher: supply log_id (TeacherPunctualityLog pk) and/or absence_date.

    Automatically routes to the correct department on first submission
    (stored via submitted_by → user → profile → department relationship).

    Returns the saved AbsenceJustification instance.
    """
    from apps.accounts.models import Role
    from .models import JustificationStatus, TeacherPunctualityLog

    valid_kinds = [c[0] for c in JustificationKind.choices]
    if kind not in valid_kinds:
        raise ValidationError({"kind": f"Invalid justification kind '{kind}'."})

    if user.role == Role.STUDENT:
        if not record_id:
            raise ValidationError({"record_id": "record_id is required for students."})
        record = AttendanceRecord.objects.get(pk=record_id)
        if record.student_id != user.pk:
            raise ValidationError({"record_id": "You can only justify your own absences."})
        return submit_justification(
            attendance_record=record,
            kind=kind,
            note=note,
            document=document,
            submitted_by=user,
        )

    elif user.role == Role.TEACHER:
        # Teacher justification - properly stored via teacher FK + absence_date.
        from .models import JustificationStatus

        # Resolve log and derive absence_date from it when available.
        log = None
        if log_id:
            log = TeacherPunctualityLog.objects.filter(pk=log_id, teacher=user).first()
            if log:
                absence_date = log.date

        if not absence_date:
            raise ValidationError({"absence_date": "Absence date is required for teacher justifications."})

        # Upsert: one justification per teacher per absence date.
        existing = AbsenceJustification.objects.filter(
            attendance_record__isnull=True,
            teacher=user,
            absence_date=absence_date,
        ).first()

        if existing:
            existing.kind = kind
            existing.note = note
            if document is not None:
                existing.document = document
            existing.status = JustificationStatus.PENDING
            existing.reviewed_by = None
            existing.reviewed_at = None
            existing.review_note = ""
            existing.submitted_by = user
            existing.save(update_fields=[
                "kind", "note", "document", "status",
                "reviewed_by", "reviewed_at", "review_note",
                "submitted_by", "updated_at",
            ])
            return existing

        # Create new teacher justification — attendance_record is NULL,
        # teacher FK carries the owner, absence_date carries the date.
        justification = AbsenceJustification(
            attendance_record=None,
            teacher=user,
            absence_date=absence_date,
            kind=kind,
            note=note,
            document=document,
            submitted_by=user,
            status=JustificationStatus.PENDING,
        )
        justification.full_clean()
        justification.save()
        return justification

    raise ValidationError({"detail": "Unsupported role for justification submission."})


# ============================================================================
# SEMESTER MANAGEMENT - Department End-of-Semester Features
# ============================================================================

# Semester periods configuration
# Update these based on your academic calendar
SEMESTER_PERIODS = {
    1: {  # First Semester (Sept - Dec)
        "name_ar": "السداسي الأول",
        "name_en": "First Semester",
        "months": [9, 10, 11, 12],
        "start_month": 9,
        "end_month": 12,
    },
    2: {  # Second Semester (Jan - May)
        "name_ar": "السداسي الثاني",
        "name_en": "Second Semester",
        "months": [1, 2, 3, 4, 5],
        "start_month": 1,
        "end_month": 5,
    },
}

# Academic year ranges (2020-2021, etc.)
ACADEMIC_YEARS = [f"{year}-{year+1}" for year in range(2020, 2030)]


def get_semester_from_date(session_date: date) -> dict:
    """
    Determine which semester a date belongs to based on month.
    
    Returns:
        {
            "semester": 1 or 2,
            "name": "First Semester" or "Second Semester",
            "academic_year": "2024-2025",
        }
    """
    month = session_date.month
    year = session_date.year
    
    # Determine semester based on month
    if month >= 9:  # September to December
        semester = 1
        semester_info = SEMESTER_PERIODS[1]
        academic_year = f"{year}-{year+1}"
    elif month <= 5:  # January to May
        semester = 2
        semester_info = SEMESTER_PERIODS[2]
        # For Jan-May, academic year started in previous year
        academic_year = f"{year-1}-{year}"
    else:  # June-August (summer break - typically no sessions)
        semester = None
        semester_info = None
        academic_year = f"{year-1}-{year}" if year > 1 else f"{year}-{year+1}"
    
    return {
        "semester": semester,
        "name_ar": semester_info["name_ar"] if semester_info else None,
        "name_en": semester_info["name_en"] if semester_info else None,
        "academic_year": academic_year,
    }


def get_available_semesters() -> list[dict]:
    """
    Get list of semesters that have justifications data.
    Returns semesters with justification counts.
    """
    from .models import AbsenceJustification
    from django.db.models import Count, Q, F
    from django.db.models.functions import ExtractYear, ExtractMonth
    
    # Get all justification dates
    justifications = AbsenceJustification.objects.filter(
        # Only include student justifications (attendance_record exists)
        attendance_record__isnull=False,
        created_at__isnull=False,
    )
    
    # Group by academic year and semester
    semesters_map = {}
    
    for j in justifications.select_related('attendance_record'):
        if not j.attendance_record:
            continue
        session_date = j.attendance_record.date
        sem_info = get_semester_from_date(session_date)
        
        if sem_info['semester'] is None:
            continue
            
        key = f"{sem_info['academic_year']}_S{sem_info['semester']}"
        
        if key not in semesters_map:
            semesters_map[key] = {
                "academic_year": sem_info['academic_year'],
                "semester": sem_info['semester'],
                "name_ar": sem_info['name_ar'],
                "name_en": sem_info['name_en'],
                "count": 0,
                "justification_ids": [],
            }
        
        semesters_map[key]["count"] += 1
        semesters_map[key]["justification_ids"].append(j.pk)
    
    # Convert to list and sort by academic year desc, semester desc
    result = list(semesters_map.values())
    result.sort(key=lambda x: (x['academic_year'], x['semester']), reverse=True)
    
    # Remove the justification_ids list for response (too large)
    for r in result:
        r.pop('justification_ids', None)
    
    return result


def get_semester_justification_stats(department=None) -> dict:
    """
    Get statistics for semester justifications visible to department.
    
    Returns:
        {
            "total": int,
            "by_semester": [...],
            "pending_count": int,
            "approved_count": int,
            "rejected_count": int,
            "has_data": bool,
        }
    """
    from .models import AbsenceJustification
    
    # Base queryset for student justifications visible to department
    qs = AbsenceJustification.objects.filter(
        attendance_record__isnull=False,  # Student justifications only
    )
    
    if department:
        # Filter by department if provided
        qs = qs.filter(
            attendance_record__student__student_profile__department=department
        )
    
    # Total count
    total = qs.count()
    
    # Count by semester (simplified - just get all and group in Python)
    semester_counts = {}
    for j in qs.select_related('attendance_record'):
        if j.attendance_record:
            sem_info = get_semester_from_date(j.attendance_record.date)
            if sem_info['semester']:
                key = f"{sem_info['academic_year']}_S{sem_info['semester']}"
                semester_counts[key] = semester_counts.get(key, 0) + 1
    
    # Status counts
    status_counts = qs.aggregate(
        pending=Count('id', filter=Q(status='PENDING')),
        approved=Count('id', filter=Q(status='APPROVED')),
        rejected=Count('id', filter=Q(status='REJECTED')),
    )
    
    return {
        "total": total,
        "by_semester": [
            {
                "academic_year": key.split('_')[0],
                "semester": int(key.split('_')[1].replace('S', '')),
                "count": count,
            }
            for key, count in semester_counts.items()
        ],
        "pending_count": status_counts['pending'] or 0,
        "approved_count": status_counts['approved'] or 0,
        "rejected_count": status_counts['rejected'] or 0,
        "has_data": total > 0,
    }


@transaction.atomic
def delete_semester_justifications(
    *,
    academic_year: str,
    semester: int,
    department,
    confirmed: bool = False,
) -> dict:
    """
    Delete all student justifications for a specific semester.

    ``department`` must be a CustomUser with role DEPT_HEAD (the dept head
    user, not a Department object). The function resolves their Department
    via the headed_department reverse OneToOne.

    Requires explicit confirmation via confirmed=True.

    Returns:
        {
            "success": bool,
            "deleted_count": int,
            "message": str,
        }
    """
    from apps.accounts.models import Role
    from .models import AbsenceJustification

    # Verify permission: department arg is a CustomUser (dept head), not a Department.
    if not department or getattr(department, 'role', None) != Role.DEPT_HEAD:
        return {
            "success": False,
            "deleted_count": 0,
            "message": "Only Department Heads can delete semester justifications.",
        }

    if not confirmed:
        return {
            "success": False,
            "deleted_count": 0,
            "message": "Deletion not confirmed. Set confirmed=True to proceed.",
        }

    # Parse academic year to get date range
    try:
        start_year = int(academic_year.split('-')[0])
        end_year = int(academic_year.split('-')[1])
    except (ValueError, IndexError):
        return {
            "success": False,
            "deleted_count": 0,
            "message": f"Invalid academic year format: {academic_year}. Use 'YYYY-YYYY'.",
        }

    # Determine date range for the semester
    sem_info = SEMESTER_PERIODS.get(semester)
    if not sem_info:
        return {
            "success": False,
            "deleted_count": 0,
            "message": f"Invalid semester: {semester}. Must be 1 or 2.",
        }

    # Build date range
    if semester == 1:  # September to December
        start_date = date(start_year, 9, 1)
        end_date = date(start_year, 12, 31)
    else:  # Semester 2: January to May
        start_date = date(end_year, 1, 1)
        end_date = date(end_year, 5, 31)

    # Resolve the Department object from the dept-head user.
    dept_obj = getattr(department, 'headed_department', None)
    if not dept_obj:
        return {
            "success": False,
            "deleted_count": 0,
            "message": "Department Head is not associated with any department.",
        }

    # Find justifications to delete — student justifications only.
    justifications = AbsenceJustification.objects.filter(
        attendance_record__isnull=False,
        attendance_record__date__gte=start_date,
        attendance_record__date__lte=end_date,
        attendance_record__student__student_profile__department=dept_obj,
    )

    deleted_count = justifications.count()

    if deleted_count == 0:
        return {
            "success": True,
            "deleted_count": 0,
            "message": f"No justifications found for {sem_info['name_en']} {academic_year}.",
        }

    # Collect student IDs BEFORE deleting — iterating after delete returns nothing.
    student_ids = set(
        justifications.values_list(
            'attendance_record__student_id', flat=True
        )
    )

    justifications.delete()

    # Invalidate per-student caches using cache.delete() (not delete_pattern,
    # which is django-redis-specific and unavailable on default backends).
    for student_id in student_ids:
        cache.delete(f"student_course_status:{student_id}")
        cache.delete(f"my_justifications:{student_id}")

    return {
        "success": True,
        "deleted_count": deleted_count,
        "message": f"Successfully deleted {deleted_count} justification(s) for {sem_info['name_en']} {academic_year}.",
    }


def get_semester_alert_status(department) -> dict:
    """
    Check if semester justifications should be cleaned up.
    Returns alert status for the Department interface.

    ``department`` is a CustomUser with role DEPT_HEAD.

    Returns:
        {
            "show_alert": bool,
            "current_semester": {...} or None,
            "message": str,
            "justifications_count": int,
        }
    """
    from apps.accounts.models import Role
    from .models import AbsenceJustification  # required — not in module-level scope here

    if not department or getattr(department, 'role', None) != Role.DEPT_HEAD:
        return {
            "show_alert": False,
            "current_semester": None,
            "message": "",
            "justifications_count": 0,
        }

    today = timezone.localdate()
    current_month = today.month

    # Determine if we're at semester end (May or December)
    is_semester_end = current_month in [5, 12]

    if not is_semester_end:
        return {
            "show_alert": False,
            "current_semester": None,
            "message": "",
            "justifications_count": 0,
        }

    # Determine which semester just ended
    if current_month == 5:  # May - Semester 2 ended
        semester = 2
        sem_name = "Second Semester"
        academic_year = f"{today.year-1}-{today.year}"
    else:  # December - Semester 1 ended
        semester = 1
        sem_name = "First Semester"
        academic_year = f"{today.year}-{today.year+1}"

    # Resolve Department object from the dept-head user.
    dept_obj = getattr(department, 'headed_department', None)
    if not dept_obj:
        return {
            "show_alert": False,
            "current_semester": None,
            "message": "",
            "justifications_count": 0,
        }

    # Count justifications for this semester
    if semester == 1:
        start_date = date(today.year, 9, 1)
        end_date = date(today.year, 12, 31)
    else:
        start_date = date(today.year, 1, 1)
        end_date = date(today.year, 5, 31)

    count = AbsenceJustification.objects.filter(
        attendance_record__isnull=False,
        attendance_record__date__gte=start_date,
        attendance_record__date__lte=end_date,
        attendance_record__student__student_profile__department=dept_obj,
    ).count()

    return {
        "show_alert": count > 0,
        "current_semester": {
            "semester": semester,
            "name_ar": SEMESTER_PERIODS[semester]["name_ar"],
            "name_en": SEMESTER_PERIODS[semester]["name_en"],
            "academic_year": academic_year,
        },
        "message": f"The {sem_name} {academic_year} has ended. You may delete old justifications.",
        "justifications_count": count,
    }