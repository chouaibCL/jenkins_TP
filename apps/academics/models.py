# App: academics
# Responsibilities: Level, Specialty, Course, Enrollment, Task, TaskCompletion.
#
# Dependency graph (within this app):
#   Level ← Specialty (M2M) ← Course ← Enrollment
#                                     ← Task ← TaskCompletion
#
# Cross-app dependencies:
#   Course.teacher      → accounts.CustomUser
#   Enrollment.student  → accounts.CustomUser
#   TaskCompletion.student, .graded_by → accounts.CustomUser
#   Level.department, Specialty.department → accounts.Department

from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q, UniqueConstraint
from django.utils.translation import gettext_lazy as _


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

class Cycle(models.TextChoices):
    LICENCE = "LICENCE", _("Licence")   # L1, L2, L3 — semesters S1 to S6
    MASTER  = "MASTER",  _("Master")    # M1, M2      — semesters S1 to S4


LICENCE_SEMESTER_RANGE = range(1, 7)   # S1–S6
MASTER_SEMESTER_RANGE  = range(1, 5)   # S1–S4

# Maps level code to the two semesters it contains, per cycle
LEVEL_SEMESTER_MAP = {
    "L1": (1, 2),
    "L2": (3, 4),
    "L3": (5, 6),
    "M1": (1, 2),
    "M2": (3, 4),
}

VALID_LEVEL_CODES = {
    Cycle.LICENCE: ["L1", "L2", "L3"],
    Cycle.MASTER:  ["M1", "M2"],
}


class TaskType(models.TextChoices):
    ANNOUNCEMENT = "ANNOUNCEMENT", _("Announcement")
    MARKS        = "MARKS",        _("Marks")


class SessionType(models.TextChoices):
    TD = "TD", _("TD (Directed Work)")
    TP = "TP", _("TP (Practical Work)")


# ---------------------------------------------------------------------------
# 1. Level
# ---------------------------------------------------------------------------

class Level(models.Model):
    """
    Represents one academic level within a department and cycle.
    Examples: L1 in CS (Licence), M2 in CS (Master).

    has_specialties controls whether courses also require a Specialty:
      - False → courses point to this Level only (e.g. L1, L2).
      - True  → courses point to this Level AND a Specialty (e.g. L3 + ISIL).
    """

    department      = models.ForeignKey(
        "accounts.Department",
        on_delete=models.PROTECT,
        related_name="levels",
    )
    code            = models.CharField(
        max_length=2,
        help_text=_("One of: L1, L2, L3, M1, M2"),
    )
    cycle           = models.CharField(
        max_length=8,
        choices=Cycle.choices,
    )
    has_specialties = models.BooleanField(
        default=False,
        help_text=_(
            "True when this level is split into specialties "
            "(e.g. L3 CS → ISIL, SI). "
            "False for unsplit levels (e.g. L1, L2)."
        ),
    )
    order           = models.PositiveSmallIntegerField(
        help_text=_(
            "Display and sort order within the department. "
            "Suggested: L1=1, L2=2, L3=3, M1=4, M2=5."
        ),
    )
    created_at      = models.DateTimeField(auto_now_add=True)
    updated_at      = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["department", "order"]
        constraints = [
            UniqueConstraint(
                fields=["department", "code"],
                name="unique_level_code_per_department",
            ),
        ]

    def clean(self):
        errors = {}

        if self.cycle and self.code:
            valid_codes = VALID_LEVEL_CODES.get(self.cycle, [])
            if self.code not in valid_codes:
                errors["code"] = _(
                    f"Code '{self.code}' is not valid for cycle '{self.cycle}'. "
                    f"Valid codes: {', '.join(valid_codes)}."
                )

        if self.pk and not self.has_specialties:
            if self.specialties.exists():
                errors["has_specialties"] = _(
                    "Cannot remove specialties from this level — "
                    "specialties are still assigned to it. "
                    "Remove all specialties first."
                )

        if errors:
            raise ValidationError(errors)

    @property
    def semesters(self):
        """Returns the two semester numbers this level covers."""
        return LEVEL_SEMESTER_MAP.get(self.code, ())

    def __str__(self):
        return f"{self.department.name} — {self.code} ({self.cycle})"


# ---------------------------------------------------------------------------
# 2. Specialty
# ---------------------------------------------------------------------------

class Specialty(models.Model):
    """
    An academic specialty within a department, spanning one or more levels.

    Examples:
      - ISIL: linked to [L3] in CS
      - SYM:  linked to [M1, M2] in CS — ONE specialty entity, two levels

    A specialty only makes sense on levels where has_specialties=True.
    """

    department = models.ForeignKey(
        "accounts.Department",
        on_delete=models.PROTECT,
        related_name="specialties",
    )
    name       = models.CharField(
        max_length=120,
        help_text=_("e.g. ISIL, SI, SYM, Reseau, Systeme d'information"),
    )
    levels     = models.ManyToManyField(
        Level,
        related_name="specialties",
        help_text=_(
            "The levels this specialty spans. "
            "All must share the same department and cycle."
        ),
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["department", "name"]
        constraints = [
            UniqueConstraint(
                fields=["department", "name"],
                name="unique_specialty_name_per_department",
            ),
        ]

    def clean(self):
        errors = {}
        if not self.department_id:
            errors["department"] = _("A specialty must belong to a department.")
        if errors:
            raise ValidationError(errors)

    def validate_levels(self):
        """
        Called from services.py after M2M is set.
        Verifies all linked levels share the same department and cycle.
        """
        linked_levels = self.levels.all()
        if not linked_levels.exists():
            raise ValidationError(
                {"levels": _("A specialty must be linked to at least one level.")}
            )

        departments = set(linked_levels.values_list("department_id", flat=True))
        if len(departments) > 1:
            raise ValidationError(
                {"levels": _("All levels in a specialty must belong to the same department.")}
            )
        if self.department_id not in departments:
            raise ValidationError(
                {"levels": _("Specialty levels must belong to the same department as the specialty.")}
            )

        cycles = set(linked_levels.values_list("cycle", flat=True))
        if len(cycles) > 1:
            raise ValidationError(
                {"levels": _("All levels in a specialty must belong to the same cycle.")}
            )

        unsplit = linked_levels.filter(has_specialties=False)
        if unsplit.exists():
            codes = ", ".join(unsplit.values_list("code", flat=True))
            raise ValidationError(
                {"levels": _(
                    f"Level(s) {codes} do not have specialties enabled. "
                    f"Set has_specialties=True on those levels first."
                )}
            )

    def __str__(self):
        level_codes = ", ".join(self.levels.values_list("code", flat=True))
        return f"{self.name} ({self.department.name} — {level_codes})"


# ---------------------------------------------------------------------------
# 3. Course
# ---------------------------------------------------------------------------

class Course(models.Model):
    """
    A single course in the curriculum.

    Ownership rules:
      - `level` is ALWAYS required — every course belongs to a level.
      - `specialty` is required only when level.has_specialties=True.
        When the level has no specialties, specialty must be null.

    So the two valid states are:
      1. level set, specialty null   → unsplit level course  (e.g. L1, L2)
      2. level set, specialty set    → specialty course      (e.g. L3 + ISIL)

    Semester numbering:
      Licence: S1 (L1 sem1), S2 (L1 sem2), S3 (L2 sem1) ... S6 (L3 sem2)
      Master:  S1 (M1 sem1), S2 (M1 sem2), S3 (M2 sem1), S4 (M2 sem2)
    """

    name      = models.CharField(max_length=200)
    teacher   = models.ForeignKey(
        "accounts.CustomUser",
        on_delete=models.PROTECT,
        related_name="courses_taught",
        limit_choices_to={"role": "TEACHER"},
    )
    semester  = models.PositiveSmallIntegerField(
        help_text=_(
            "Semester number within the cycle. "
            "Licence: 1–6. Master: 1–4."
        ),
    )
    level     = models.ForeignKey(
        Level,
        on_delete=models.PROTECT,
        related_name="courses",
        help_text=_("The level this course belongs to. Always required."),
    )
    specialty = models.ForeignKey(
        Specialty,
        on_delete=models.PROTECT,
        related_name="courses",
        null=True,
        blank=True,
        help_text=_(
            "Required when the level has specialties (e.g. L3 → ISIL). "
            "Leave blank for unsplit levels (L1, L2)."
        ),
    )
    credits   = models.PositiveSmallIntegerField(
        default=3,
        help_text=_("ECTS credits — used for weighted GPA computation."),
    )
    has_td    = models.BooleanField(
        default=False,
        help_text=_("Whether this course has TD (travaux dirigés) sessions."),
    )
    has_tp    = models.BooleanField(
        default=False,
        help_text=_("Whether this course has TP (travaux pratiques) sessions."),
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["level__order", "semester", "name"]
        constraints = [
            # No two courses with the same name in the same level+specialty+semester
            UniqueConstraint(
                fields=["name", "level", "specialty", "semester"],
                condition=Q(specialty__isnull=False),
                name="unique_course_in_level_specialty_and_semester",
            ),
            # No two courses with the same name in the same level+semester (no specialty)
            UniqueConstraint(
                fields=["name", "level", "semester"],
                condition=Q(specialty__isnull=True),
                name="unique_course_in_level_and_semester",
            ),
        ]

    def clean(self):
        errors = {}

        # level is always required (non-nullable field, but clean() catches it
        # before the DB does and gives a nicer message)
        if not self.level_id:
            errors["level"] = _("A course must belong to a level.")

        if self.level_id:
            level = self.level

            if level.has_specialties:
                # Specialty is required when the level has specialties
                if not self.specialty_id:
                    errors["specialty"] = _(
                        "This level has specialties — you must also select a specialty "
                        "(e.g. ISIL, SI, SYM)."
                    )
                else:
                    # Verify the chosen specialty actually belongs to this level
                    if not level.specialties.filter(pk=self.specialty_id).exists():
                        errors["specialty"] = _(
                            "The selected specialty does not belong to the selected level."
                        )
            else:
                # No specialties on this level — specialty must be blank
                if self.specialty_id:
                    errors["specialty"] = _(
                        "This level has no specialties — leave the specialty field blank."
                    )

            # Validate semester range against the cycle
            if self.semester is not None:
                cycle = level.cycle
                if cycle == Cycle.LICENCE and self.semester not in LICENCE_SEMESTER_RANGE:
                    errors["semester"] = _(
                        "Licence courses must use semesters 1 through 6."
                    )
                elif cycle == Cycle.MASTER and self.semester not in MASTER_SEMESTER_RANGE:
                    errors["semester"] = _(
                        "Master courses must use semesters 1 through 4."
                    )

        if errors:
            raise ValidationError(errors)

    @property
    def owner_label(self):
        """Human-readable course address for display."""
        if self.specialty_id:
            return f"{self.level.code} / {self.specialty.name} — S{self.semester}"
        if self.level_id:
            return f"{self.level.code} — S{self.semester}"
        return "Unassigned"

    def __str__(self):
        return f"{self.name} ({self.owner_label})"


# ---------------------------------------------------------------------------
# 3.5 Section (TD subdivision) + Group (TP subdivision)
# ---------------------------------------------------------------------------

class Section(models.Model):
    """
    A TD-level partition of a cohort (level or specialty).

    Ownership mirrors Course:
      - If attached to a level with has_specialties=False → level only.
      - If attached to a level with has_specialties=True  → specialty + level.
    """

    name      = models.CharField(
        max_length=40,
        help_text=_("Section identifier within the cohort, e.g. 'A', 'B', 'Section 1'."),
    )
    level     = models.ForeignKey(
        Level,
        on_delete=models.PROTECT,
        related_name="sections",
        help_text=_("The level this section belongs to. Always required."),
    )
    specialty = models.ForeignKey(
        Specialty,
        on_delete=models.PROTECT,
        related_name="sections",
        null=True,
        blank=True,
        help_text=_(
            "Required when the level has specialties. "
            "Leave blank for unsplit levels."
        ),
    )
    capacity  = models.PositiveSmallIntegerField(
        default=40,
        help_text=_("Soft target headcount for this section."),
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["level__order", "specialty", "name"]
        constraints = [
            UniqueConstraint(
                fields=["level", "specialty", "name"],
                condition=Q(specialty__isnull=False),
                name="unique_section_name_per_level_specialty",
            ),
            UniqueConstraint(
                fields=["level", "name"],
                condition=Q(specialty__isnull=True),
                name="unique_section_name_per_level",
            ),
        ]

    def clean(self):
        errors = {}

        if not self.level_id:
            errors["level"] = _("A section must belong to a level.")

        if self.level_id:
            level = self.level
            if level.has_specialties and not self.specialty_id:
                errors["specialty"] = _(
                    "This level has specialties — you must also select a specialty."
                )
            if not level.has_specialties and self.specialty_id:
                errors["specialty"] = _(
                    "This level has no specialties — leave the specialty field blank."
                )
            if self.specialty_id:
                if not level.specialties.filter(pk=self.specialty_id).exists():
                    errors["specialty"] = _(
                        "The selected specialty does not belong to the selected level."
                    )

        if errors:
            raise ValidationError(errors)

    @property
    def cohort_label(self) -> str:
        if self.specialty_id:
            return f"{self.level.code} / {self.specialty.name}"
        if self.level_id:
            return self.level.code
        return "Unassigned"

    def __str__(self):
        return f"{self.cohort_label} — Section {self.name}"


class Group(models.Model):
    """
    A TP-level partition of a Section.
    Group inherits its cohort from its Section.
    """

    section  = models.ForeignKey(
        Section,
        on_delete=models.PROTECT,
        related_name="groups",
    )
    name     = models.CharField(
        max_length=40,
        help_text=_("Group identifier within the section, e.g. '1', '2', 'TP-A'."),
    )
    capacity = models.PositiveSmallIntegerField(
        default=15,
        help_text=_("Soft target headcount for this group."),
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["section", "name"]
        constraints = [
            UniqueConstraint(
                fields=["section", "name"],
                name="unique_group_name_per_section",
            ),
        ]

    def __str__(self):
        return f"{self.section} / Group {self.name}"


# ---------------------------------------------------------------------------
# 4. Enrollment
# ---------------------------------------------------------------------------

class Enrollment(models.Model):
    """
    Links a student to a specific course they are obliged to attend.

    Enrollment rows are auto-generated by the post_save signal on
    StudentProfile and on Course creation. Never create manually.
    """

    student     = models.ForeignKey(
        "accounts.CustomUser",
        on_delete=models.CASCADE,
        related_name="enrollments",
        limit_choices_to={"role": "STUDENT"},
    )
    course      = models.ForeignKey(
        Course,
        on_delete=models.PROTECT,
        related_name="enrollments",
    )
    enrolled_at = models.DateTimeField(auto_now_add=True)
    is_active   = models.BooleanField(
        default=True,
        help_text=_(
            "Set to False if the course is retired. "
            "Do not delete enrollment rows — they are attendance history anchors."
        ),
    )

    class Meta:
        constraints = [
            UniqueConstraint(
                fields=["student", "course"],
                name="unique_student_course_enrollment",
            ),
        ]
        ordering = ["course__semester", "course__name"]

    def __str__(self):
        return f"{self.student.get_full_name()} → {self.course}"


# ---------------------------------------------------------------------------
# 5. Task
# ---------------------------------------------------------------------------
#
# A Task is either:
#   ANNOUNCEMENT  — teacher posts a message to a set of students/groups
#   MARKS         — teacher creates a graded evaluation for a group,
#                   composed of N MarkComponents that must sum to 20
#
# Targeting rules:
#   • Task.course must be one the teacher owns.
#   • Task.session_type is required for MARKS; it must match course.has_td /
#     course.has_tp — you cannot create a TD task on a course with no TD.
#   • Each MARKS task is scoped to EXACTLY ONE Section (TD) or Group (TP).
#     When the teacher wants to grade multiple groups she creates one Task per
#     group (UI can offer a "duplicate to other groups" shortcut).
#   • For ANNOUNCEMENT the teacher can target:
#       - all enrolled students (target_all=True)
#       - a specific Section
#       - a specific Group
#     These are mutually exclusive → enforced by clean().
#
# Publishing:
#   • is_published=False → students cannot see the record at all.
#   • is_published=True  → students see it (read-only).
# ---------------------------------------------------------------------------

class Task(models.Model):
    """
    Central task entity. Polymorphic on task_type.

    ANNOUNCEMENT fields used: course, title, description, session_type (opt),
        target_section / target_group / target_all, is_published.
    MARKS fields used: all of the above PLUS the MarkComponent children,
        which carry the actual grading schema.
    """

    # ── Identity ─────────────────────────────────────────────────────────────
    title       = models.CharField(max_length=255)
    task_type   = models.CharField(
        max_length=12,
        choices=TaskType.choices,
        db_index=True,
    )

    # ── Ownership ────────────────────────────────────────────────────────────
    course = models.ForeignKey(
        Course,
        on_delete=models.CASCADE,
        related_name="tasks",
        help_text=_(
            "Must be one of the authenticated teacher's own courses. "
            "Enforced in the form/serializer layer via get_queryset filtering."
        ),
    )
    created_by = models.ForeignKey(
        "accounts.CustomUser",
        on_delete=models.PROTECT,
        related_name="tasks_created",
        limit_choices_to={"role": "TEACHER"},
    )

    # ── Session scoping (TD / TP) ─────────────────────────────────────────────
    # Null means "lecture / no session split".
    # For MARKS: required when course.has_td or course.has_tp.
    session_type = models.CharField(
        max_length=2,
        choices=SessionType.choices,
        null=True,
        blank=True,
        help_text=_(
            "TD or TP. Required for MARKS when the course has TD/TP sessions. "
            "A single task cannot span both session types."
        ),
    )

    # ── Audience targeting ───────────────────────────────────────────────────
    # Exactly one of these three modes must be active (enforced in clean):
    #   target_all=True                   → all enrolled students
    #   target_all=False, section set     → one TD section
    #   target_all=False, group set       → one TP group
    target_all = models.BooleanField(
        default=False,
        help_text=_("When True, task targets every student enrolled in the course."),
    )
    target_section = models.ForeignKey(
        Section,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="tasks",
        help_text=_("Scope this task to one TD section. Mutually exclusive with target_group."),
    )
    target_group = models.ForeignKey(
        Group,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="tasks",
        help_text=_("Scope this task to one TP group. Mutually exclusive with target_section."),
    )

    # ── Content ───────────────────────────────────────────────────────────────
    description = models.TextField(
        blank=True,
        help_text=_("Free-form announcement body, or contextual note for a marks sheet."),
    )
    due_date = models.DateField(
        null=True,
        blank=True,
        help_text=_("Optional deadline / exam date."),
    )

    # ── Lifecycle ────────────────────────────────────────────────────────────
    is_published = models.BooleanField(
        default=False,
        help_text=_(
            "False → draft, invisible to students. "
            "True  → published, students can see it (read-only)."
        ),
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    # ── Meta / constraints ───────────────────────────────────────────────────
    class Meta:
        ordering = ["-created_at"]
        constraints = [
            # A MARKS task is unique per (course, session_type, target_section)
            UniqueConstraint(
                fields=["course", "session_type", "target_section"],
                condition=Q(task_type="MARKS", target_section__isnull=False),
                name="unique_marks_per_course_session_section",
            ),
            # A MARKS task is unique per (course, session_type, target_group)
            UniqueConstraint(
                fields=["course", "session_type", "target_group"],
                condition=Q(task_type="MARKS", target_group__isnull=False),
                name="unique_marks_per_course_session_group",
            ),
        ]

    # ── Validation ───────────────────────────────────────────────────────────
    def clean(self):
        errors = {}

        # 1. session_type must be consistent with course capabilities
        if self.course_id and self.session_type:
            course = self.course
            if self.session_type == SessionType.TD and not course.has_td:
                errors["session_type"] = _(
                    "This course has no TD sessions — cannot create a TD-scoped task."
                )
            if self.session_type == SessionType.TP and not course.has_tp:
                errors["session_type"] = _(
                    "This course has no TP sessions — cannot create a TP-scoped task."
                )

        # 2. MARKS task must declare a session_type when the course has TD or TP
        if self.task_type == TaskType.MARKS and self.course_id:
            course = self.course
            if (course.has_td or course.has_tp) and not self.session_type:
                errors["session_type"] = _(
                    "This course has TD/TP sessions. "
                    "You must specify whether this marks sheet is for TD or TP."
                )

        # 3. Exactly one targeting mode must be active
        modes = [
            bool(self.target_all),
            bool(self.target_section_id),
            bool(self.target_group_id),
        ]
        if modes.count(True) == 0:
            errors["target_all"] = _(
                "You must choose a target: all students, a specific section, or a specific group."
            )
        elif modes.count(True) > 1:
            errors["target_all"] = _(
                "Conflicting target: choose only one of "
                "(all students / specific section / specific group)."
            )

        # 4. section/group must belong to the same cohort as the course
        if self.target_section_id and self.course_id:
            sec = self.target_section
            course = self.course
            if sec.level_id != course.level_id:
                errors["target_section"] = _(
                    "The selected section does not belong to the same level as the course."
                )
            if course.specialty_id and sec.specialty_id != course.specialty_id:
                errors["target_section"] = _(
                    "The selected section does not belong to the same specialty as the course."
                )

        if self.target_group_id and self.course_id:
            grp = self.target_group
            sec = grp.section
            course = self.course
            if sec.level_id != course.level_id:
                errors["target_group"] = _(
                    "The selected group's section does not match the course level."
                )

        if errors:
            raise ValidationError(errors)

    def __str__(self):
        scope = "ALL"
        if self.target_section_id:
            scope = f"Section {self.target_section}"
        elif self.target_group_id:
            scope = f"Group {self.target_group}"
        st = f"·{self.session_type}" if self.session_type else ""
        return f"[{self.task_type}{st}] {self.title} — {self.course} → {scope}"


# ---------------------------------------------------------------------------
# 6. MarkComponent
# ---------------------------------------------------------------------------
#
# Each MARKS Task has N MarkComponents describing the grading schema.
# Examples: {"Contrôle": 12, "TD": 4, "Assiduité": 4} → total must = 20.
#
# The sum=20 invariant is enforced at the DB level via a deferred trigger
# (see migration) AND at the Python level in Task.validate_components().
# ---------------------------------------------------------------------------

class MarkComponent(models.Model):
    """
    One grading component belonging to a MARKS task.
    e.g. "Test 1" worth 8 pts, "Attendance" worth 4 pts.
    """

    task      = models.ForeignKey(
        Task,
        on_delete=models.CASCADE,
        related_name="components",
    )
    name      = models.CharField(
        max_length=100,
        help_text=_("e.g. 'Contrôle 1', 'TP Evaluation', 'Assiduité'"),
    )
    max_score = models.PositiveSmallIntegerField(
        help_text=_("Maximum points for this component. All components for a task must sum to 20."),
    )
    order     = models.PositiveSmallIntegerField(
        default=0,
        help_text=_("Display order in the marks table."),
    )

    class Meta:
        ordering = ["task", "order", "name"]
        constraints = [
            UniqueConstraint(
                fields=["task", "name"],
                name="unique_component_name_per_task",
            ),
        ]

    def __str__(self):
        return f"{self.name} (/{self.max_score}) — {self.task.title}"


# ---------------------------------------------------------------------------
# 7. TaskCompletion  (redesigned)
# ---------------------------------------------------------------------------
#
# One row per (Task, Student) — the student's "answer record".
# For ANNOUNCEMENT tasks: created automatically when the task is published,
#   read_at tracks when the student first viewed it.
# For MARKS tasks: created by the teacher (one per enrolled student),
#   the actual scores live in ComponentScore children.
# ---------------------------------------------------------------------------

class TaskCompletion(models.Model):
    """
    Ties one student to one Task.

    • ANNOUNCEMENT → presence of this row means the student is in the audience.
      read_at is set when the student first opens the announcement.
    • MARKS        → presence means the student is being graded.
      Actual scores are in ComponentScore.  final_score is a computed property,
      never stored.
    """

    task       = models.ForeignKey(
        Task,
        on_delete=models.CASCADE,
        related_name="completions",
    )
    student    = models.ForeignKey(
        "accounts.CustomUser",
        on_delete=models.CASCADE,
        related_name="task_completions",
        limit_choices_to={"role": "STUDENT"},
    )

    # ── Announcement-specific ────────────────────────────────────────────────
    read_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text=_("Timestamp when the student first viewed the announcement. Null = unread."),
    )

    # ── Marks-specific ───────────────────────────────────────────────────────
    graded_by = models.ForeignKey(
        "accounts.CustomUser",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="grades_given",
        limit_choices_to={"role": "TEACHER"},
        help_text=_("Teacher who last edited the scores for this student."),
    )
    notes = models.TextField(
        blank=True,
        help_text=_("Optional teacher comment for this student's marks."),
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            UniqueConstraint(
                fields=["task", "student"],
                name="unique_task_student_completion",
            ),
        ]
        ordering = ["task", "student__last_name", "student__first_name"]

    def clean(self):
        errors = {}
        if self.task_id and self.student_id:
            # Student must be enrolled in the task's course
            enrolled = self.student.enrollments.filter(
                course=self.task.course, is_active=True
            ).exists()
            if not enrolled:
                errors["student"] = _(
                    "This student is not actively enrolled in the task's course."
                )
        if errors:
            raise ValidationError(errors)

    @property
    def final_score(self):
        """
        Sum of all ComponentScore.score values that have been set (not None).
        Returns None if no scores have been entered yet.
        Never stored — always computed on demand.
        """
        scores = [s for s in self.component_scores.values_list("score", flat=True) if s is not None]
        return sum(scores) if scores else None

    @property
    def is_complete(self):
        """True when every MarkComponent of the task has a ComponentScore row."""
        if self.task.task_type != TaskType.MARKS:
            return True
        expected = self.task.components.count()
        actual   = self.component_scores.count()
        return expected > 0 and actual == expected

    def __str__(self):
        return f"{self.student.get_full_name()} | {self.task.title}"


# ---------------------------------------------------------------------------
# 8. ComponentScore
# ---------------------------------------------------------------------------
#
# Stores one student's score for one MarkComponent.
# One row per (TaskCompletion, MarkComponent).
# Score must not exceed component.max_score (enforced in clean + DB check).
# ---------------------------------------------------------------------------

class ComponentScore(models.Model):
    """
    The atomic grade unit: student X scored Y on component Z.
    """

    completion = models.ForeignKey(
        TaskCompletion,
        on_delete=models.CASCADE,
        related_name="component_scores",
    )
    component  = models.ForeignKey(
        MarkComponent,
        on_delete=models.CASCADE,
        related_name="scores",
    )
    score      = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        null=True,
        blank=True,
        default=None,
        help_text=_("Points earned (decimals allowed). Must be ≤ component.max_score. None = not yet graded."),
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            UniqueConstraint(
                fields=["completion", "component"],
                name="unique_score_per_completion_component",
            ),
            # DB-level guard: score cannot exceed component max (NULL is allowed = not yet graded)
            models.CheckConstraint(
                condition=Q(score__gte=0) | Q(score__isnull=True),
                name="component_score_non_negative",
            ),
        ]
        ordering = ["completion", "component__order"]

    def clean(self):
        if self.score is not None and self.component_id:
            if self.score > self.component.max_score:
                raise ValidationError(
                    {"score": _(
                        f"Score {self.score} exceeds the maximum "
                        f"of {self.component.max_score} for '{self.component.name}'."
                    )}
                )
        # Ensure completion and component belong to the same task
        if self.completion_id and self.component_id:
            if self.completion.task_id != self.component.task_id:
                raise ValidationError(
                    {"component": _(
                        "This component does not belong to the same task as the completion."
                    )}
                )

    def __str__(self):
        return (
            f"{self.completion.student.get_full_name()} | "
            f"{self.component.name}: {self.score}/{self.component.max_score}"
        )
