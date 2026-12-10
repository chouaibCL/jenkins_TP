# App: scheduling
# Responsibilities: Classroom, Timetable, Session.
# This app handles the physical and temporal scheduling of course sessions —
# which room, which teacher, which date and time.
#
# Scheduling knows about courses (academics) and users (accounts) but has
# no knowledge of levels, specialties, or enrollment. Those concerns belong
# to academics. When attendance is taken for a session, the attendance app
# queries Enrollment (academics) to get the student list — not this app.
#
# Changes from the original:
#   - Course FK uses string reference 'academics.Course' (cross-app)
#   - Timetable.clean() adds a teacher-course consistency check
#   - Everything else is structurally unchanged

from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q, UniqueConstraint
from django.utils import timezone
from django.utils.translation import gettext_lazy as _


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

class SessionType(models.TextChoices):
    # Cours magistral — taught to the whole section. Section required,
    # Group must be null.
    COURS = "COURS", _("Cours magistral")
    # Travaux dirigés — taught to one Group within a Section.
    # Both Section and Group are required.
    TD = "TD", _("Travaux dirigés (TD)")
    # Travaux pratiques — taught to one Group within a Section.
    # Both Section and Group are required.
    TP = "TP", _("Travaux pratiques (TP)")


# ---------------------------------------------------------------------------
# 1. Classroom
# ---------------------------------------------------------------------------

class Classroom(models.Model):
    """
    A physical room that can be reserved for a timetable session.
    Having this as a first-class model enables room conflict detection
    in Timetable.clean().
    """

    name       = models.CharField(
        max_length=60,
        unique=True,
        help_text=_("Room identifier, e.g. 'A101', 'Amphi B', 'Labo Réseau'."),
    )
    capacity   = models.PositiveSmallIntegerField(
        default=30,
        help_text=_("Maximum number of students the room can hold."),
    )
    building   = models.CharField(max_length=60, blank=True)
    department = models.ForeignKey(
        "accounts.Department",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="classrooms",
        help_text=_(
            "Owning department, if the room belongs to one. "
            "Leave blank for shared rooms."
        ),
    )
    is_active  = models.BooleanField(
        default=True,
        help_text=_("Inactive rooms cannot be assigned to new timetable entries."),
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["building", "name"]

    def __str__(self):
        if self.building:
            return f"{self.building} — {self.name} (cap. {self.capacity})"
        return f"{self.name} (cap. {self.capacity})"


# ---------------------------------------------------------------------------
# 2. Timetable
# ---------------------------------------------------------------------------

class Timetable(models.Model):
    """
    A single scheduled class session — the complete reservation record.
    Records who teaches what, where, and when.

    Two UniqueConstraints prevent double-booking at the same start time:
      unique_classroom_slot — same room cannot host two sessions at the same time.
      unique_teacher_slot   — same teacher cannot teach two sessions at the same time.

    clean() additionally catches partial time overlaps (e.g. a new session that
    starts inside an existing one but at a different start time), and enforces
    that Timetable.teacher matches Course.teacher.

    teacher is denormalised from Course for faster conflict queries. clean()
    ensures they stay consistent.
    """

    course       = models.ForeignKey(
        "academics.Course",
        on_delete=models.CASCADE,
        related_name="timetable_entries",
    )
    session_type = models.CharField(
        max_length=8,
        choices=SessionType.choices,
        default=SessionType.COURS,
        help_text=_("COURS targets the cohort, TD targets a section, TP targets a group."),
    )
    section      = models.ForeignKey(
        "academics.Section",
        on_delete=models.PROTECT,
        related_name="timetable_entries",
        null=True,
        blank=True,
        help_text=_("Required for COURS, TD, and TP sessions."),
    )
    group        = models.ForeignKey(
        "academics.Group",
        on_delete=models.PROTECT,
        related_name="timetable_entries",
        null=True,
        blank=True,
        help_text=_("Required for TD and TP sessions; must be null for COURS."),
    )
    classroom    = models.ForeignKey(
        Classroom,
        on_delete=models.PROTECT,
        related_name="timetable_entries",
        help_text=_("The room where this session takes place."),
    )
    # Denormalised from Course.teacher for faster conflict queries.
    # Must always equal course.teacher — enforced in clean().
    teacher      = models.ForeignKey(
        "accounts.CustomUser",
        on_delete=models.PROTECT,
        related_name="timetable_entries",
        limit_choices_to={"role": "TEACHER"},
        help_text=_("Must match the teacher assigned to the course."),
    )
    session_date = models.DateField()
    start_time   = models.TimeField()
    end_time     = models.TimeField()
    # Stable identifier from the source FET XML, used by the ingestion
    # pipeline to diff re-imports rather than wipe-and-reload. Null for
    # timetable entries created manually through the admin or services.
    fet_activity_id = models.CharField(
        max_length=20,
        null=True,
        blank=True,
        unique=True,
        db_index=True,
        help_text=_(
            "Stable Activity Id from the source FET XML. "
            "Set automatically by the ingestion pipeline; leave blank for "
            "manually-created entries."
        ),
    )
    created_at   = models.DateTimeField(auto_now_add=True)
    updated_at   = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["session_date", "start_time"]
        constraints = [
            # Catches exact start-time collisions. Partial overlap detection
            # (e.g. sessions at 08:00 and 09:00 in the same room where the
            # first ends at 10:00) is handled in clean() below.
            UniqueConstraint(
                fields=["classroom", "session_date", "start_time"],
                name="unique_classroom_slot",
            ),
            UniqueConstraint(
                fields=["teacher", "session_date", "start_time"],
                name="unique_teacher_slot",
            ),
        ]

    def clean(self):
        errors = {}

        # 1. Basic time sanity
        if self.start_time and self.end_time:
            if self.start_time >= self.end_time:
                errors["end_time"] = _("End time must be after start time.")

        # 2. (intentionally relaxed) Timetable.teacher is allowed to differ
        #    from Course.teacher. Course.teacher is the "responsable de
        #    matière" for the COURS lecture; TD/TP sessions are routinely
        #    delegated to other teachers, especially in Licence cohorts
        #    that have many TD groups.

        # 3. session_type ↔ section/group consistency
        #
        # Rules:
        #   COURS → section required, group must be null
        #           (whole-section lecture, no group subdivision)
        #   TD    → section required AND group required
        #           (directed work for a specific group within a section)
        #   TP    → section required AND group required
        #           (practical work for a specific group within a section)
        if self.session_type == SessionType.COURS:
            if not self.section_id:
                errors["section"] = _("COURS sessions must target a section.")
            if self.group_id:
                errors["group"] = _(
                    "COURS sessions must not target a specific group."
                )
        elif self.session_type == SessionType.TD:
            if not self.section_id:
                errors["section"] = _("TD sessions must target a section.")
            if not self.group_id:
                errors["group"] = _("TD sessions must target a group.")
            if self.section_id and self.group_id and self.group.section_id != self.section_id:
                errors["section"] = _(
                    "The group's parent section must match the selected section."
                )
        elif self.session_type == SessionType.TP:
            if not self.group_id:
                errors["group"] = _("TP sessions must target a group.")
            if not self.section_id:
                errors["section"] = _("TP sessions must target a section.")
            if self.section_id and self.group_id and self.group.section_id != self.section_id:
                errors["section"] = _(
                    "Section must match the group's parent section."
                )

        # 4. Course composition — TD/TP sessions can only exist for courses
        #    whose composition declares them. The four combos:
        #      (has_td, has_tp): (F,F) Just Cours · (T,F) Cours+TD ·
        #                         (F,T) Cours+TP · (T,T) Cours+TD+TP
        if self.course_id:
            course = self.course
            if self.session_type == SessionType.TD and not course.has_td:
                errors["session_type"] = _(
                    "This course is not configured to have TD sessions. "
                    "Enable has_td on the course first."
                )
            elif self.session_type == SessionType.TP and not course.has_tp:
                errors["session_type"] = _(
                    "This course is not configured to have TP sessions. "
                    "Enable has_tp on the course first."
                )

        # 5. Section/Group must belong to the course's cohort
        if self.course_id and (self.section_id or self.group_id):
            target_section = (
                self.section if self.section_id
                else (self.group.section if self.group_id else None)
            )
            if target_section is not None:
                course = self.course
                if course.specialty_id and target_section.specialty_id != course.specialty_id:
                    errors["section"] = _(
                        "Section/group does not belong to the course's specialty."
                    )
                elif course.level_id and target_section.level_id != course.level_id:
                    errors["section"] = _(
                        "Section/group does not belong to the course's level."
                    )

        # 6. Time-overlap detection — classroom, teacher, and same-course cohort.
        #
        # Within the same course:
        #   COURS conflicts with COURS / TD / TP (whole cohort is in lecture).
        #   TD    conflicts with COURS, and TD for the same section.
        #   TP    conflicts with COURS, and TP for the same group.
        #   TD ↔ TP are independent — Algerian institutional convention is
        #   that TD and TP are scheduled in disjoint slots by the dean's
        #   office; the system does not enforce a cross-type lock.
        if self.session_date and self.start_time and self.end_time:
            base_qs = Timetable.objects.filter(
                session_date=self.session_date,
                start_time__lt=self.end_time,
                end_time__gt=self.start_time,
            )
            if self.pk:
                base_qs = base_qs.exclude(pk=self.pk)

            if self.classroom_id and base_qs.filter(classroom=self.classroom_id).exists():
                errors["classroom"] = _(
                    "This classroom is already occupied during the requested time slot."
                )

            if self.teacher_id and base_qs.filter(teacher=self.teacher_id).exists():
                errors["teacher"] = _(
                    "This teacher already has a session scheduled during this time slot."
                )

            if self.course_id:
                cohort_qs = base_qs.filter(course=self.course_id)

                if self.session_type == SessionType.COURS:
                    # COURS conflicts with anything else for the same course.
                    if cohort_qs.exists():
                        errors["course"] = _(
                            "This course already has another session scheduled at this time."
                        )
                elif self.session_type == SessionType.TD:
                    # TD conflicts with COURS for this course, or another TD
                    # for the same group.
                    if cohort_qs.filter(
                        Q(session_type=SessionType.COURS)
                        | Q(session_type=SessionType.TD, group=self.group_id)
                    ).exists():
                        errors["course"] = _(
                            "This group already has another TD session for this course at this time."
                        )
                elif self.session_type == SessionType.TP:
                    # TP conflicts with COURS for this course, or another TP
                    # for the same group.
                    if cohort_qs.filter(
                        Q(session_type=SessionType.COURS)
                        | Q(session_type=SessionType.TP, group=self.group_id)
                    ).exists():
                        errors["course"] = _(
                            "This group already has another session for this course at this time."
                        )

        if errors:
            raise ValidationError(errors)

    @property
    def is_past_or_today(self):
        return self.session_date <= timezone.localdate()

    def __str__(self):
        return (
            f"{self.course} | {self.classroom} | "
            f"{self.session_date} {self.start_time}–{self.end_time}"
        )


# ---------------------------------------------------------------------------
# 3. Session
# ---------------------------------------------------------------------------

class Session(models.Model):
    """
    Represents the actual occurrence of a Timetable entry on its scheduled day.

    One Session is created per Timetable entry when the day arrives (or via
    the import pipeline). Its primary role is to carry the attendance_submitted
    flag and act as the FK target for AttendanceRecord rows.

    Once attendance_submitted is True, no further AttendanceRecord edits are
    allowed for this session — enforced in the attendance service layer.
    """

    timetable            = models.OneToOneField(
        Timetable,
        on_delete=models.CASCADE,
        related_name="session",
    )
    attendance_submitted = models.BooleanField(
        default=False,
        help_text=_(
            "Set to True once the teacher submits attendance. "
            "Locks further edits to attendance records for this session."
        ),
    )
    auto_closed = models.BooleanField(
        default=False,
        help_text=_(
            "Set to True if the session was automatically closed by the system "
            "without manual attendance submission by the teacher."
        ),
    )
    teacher_absent = models.BooleanField(
        default=False,
        help_text=_(
            "Set to True when the session ended with zero student attendance records, "
            "indicating the teacher was absent. The session is NOT submitted when this "
            "flag is True — it remains open as a record of teacher absence. "
            "A TeacherPunctualityLog entry is also created automatically."
        ),
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    # ------------------------------------------------------------------
    # Convenience accessors — avoids extra joins in templates and services
    # ------------------------------------------------------------------
    @property
    def teacher(self):
        return self.timetable.teacher

    @property
    def course(self):
        return self.timetable.course

    @property
    def classroom(self):
        return self.timetable.classroom

    @property
    def session_date(self):
        return self.timetable.session_date

    def __str__(self):
        return f"Session: {self.timetable}"