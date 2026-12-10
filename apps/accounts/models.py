# App: accounts
# Responsibilities: CustomUser, role definitions, Department, and all user
# profile models (StudentProfile, TeacherProfile).
# Department lives here because the DepartmentHead owns it and it is the
# top-level anchor for every other entity in the system.
# accounts has no inbound FKs from other apps — it is always the dependency,
# never the dependent.

from django.contrib.auth.models import AbstractUser
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import UniqueConstraint
from django.utils import timezone
from django.utils.translation import gettext_lazy as _


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

class Role(models.TextChoices):
    STUDENT      = "STUDENT",      _("Student")
    TEACHER      = "TEACHER",      _("Teacher")
    DEPT_HEAD    = "DEPT_HEAD",    _("Department Head")
    ADMIN        = "ADMIN",        _("Admin")
    EMPLOYEE     = "EMPLOYEE",     _("Employee")


# ---------------------------------------------------------------------------
# 1. CustomUser
# ---------------------------------------------------------------------------

class CustomUser(AbstractUser):
    """
    Central user model. The `role` field drives all permission checks.
    A single model covers all actor types; profile models carry the
    role-specific extra data.
    """

    role = models.CharField(
        max_length=12,
        choices=Role.choices,
        default=Role.STUDENT,
    )

    @property
    def created_at(self):
        return self.date_joined

    # ------------------------------------------------------------------
    # Role helpers — used in decorators and templates
    # ------------------------------------------------------------------
    @property
    def is_student(self):
        return self.role == Role.STUDENT

    @property
    def is_teacher(self):
        return self.role == Role.TEACHER

    @property
    def is_dept_head(self):
        return self.role == Role.DEPT_HEAD

    @property
    def is_admin_user(self):
        return self.role == Role.ADMIN

    @property
    def is_employee(self):
        return self.role == Role.EMPLOYEE

    class Meta:
        verbose_name = _("User")
        verbose_name_plural = _("Users")

    def __str__(self):
        return f"{self.get_full_name()} ({self.role})"


# ---------------------------------------------------------------------------
# 2. Department
# ---------------------------------------------------------------------------

class Department(models.Model):
    """
    Top-level academic unit, e.g. Computer Science, Mathematics, Biology.
    The department head is a CustomUser with role=DEPT_HEAD.
    Levels and Specialties (defined in academics) belong to a Department.
    """

    name       = models.CharField(max_length=120, unique=True)
    head       = models.OneToOneField(
        CustomUser,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="headed_department",
        limit_choices_to={"role": Role.DEPT_HEAD},
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


# ---------------------------------------------------------------------------
# 3. StudentProfile
# ---------------------------------------------------------------------------

class StudentProfile(models.Model):
    """
    Extra data for users with role=STUDENT.

    A student belongs to a Department, a Level, and optionally a Specialty.
    - If the level has no specialties (e.g. L1, L2 in CS), specialty is null.
    - If the level has specialties (e.g. L3, M1, M2 in CS), specialty is
      required and must belong to that level.

    Track assignment is permanent — the system does not support mid-year
    track changes. Once saved, the post_save signal in academics/services.py
    auto-generates Enrollment rows for all courses in the student's track.
    """

    user       = models.OneToOneField(
        CustomUser,
        on_delete=models.CASCADE,
        related_name="student_profile",
        limit_choices_to={"role": Role.STUDENT},
    )
    department = models.ForeignKey(
        Department,
        on_delete=models.PROTECT,
        related_name="students",
    )
    # Level and Specialty are defined in academics — string references avoid
    # circular imports between apps.
    level      = models.ForeignKey(
        "academics.Level",
        on_delete=models.PROTECT,
        related_name="students",
    )
    specialty  = models.ForeignKey(
        "academics.Specialty",
        on_delete=models.PROTECT,
        related_name="students",
        null=True,
        blank=True,
        help_text=_(
            "Required when the level has specialties; must be null otherwise."
        ),
    )
    # Section is the TD partition; Group is the TP partition within Section.
    # Both are nullable to allow gradual rollout — pre-existing students will
    # have null section/group until manually assigned. Once assigned, all
    # TD/TP attendance queries route via these.
    section    = models.ForeignKey(
        "academics.Section",
        on_delete=models.PROTECT,
        related_name="students",
        null=True,
        blank=True,
        help_text=_(
            "TD section. Required for TD-based attendance to work — students "
            "without a section won't appear in TD session rosters."
        ),
    )
    group      = models.ForeignKey(
        "academics.Group",
        on_delete=models.PROTECT,
        related_name="students",
        null=True,
        blank=True,
        help_text=_(
            "TP group, must belong to the student's section. Required for "
            "TP-based attendance to work."
        ),
    )
    year_of_study = models.PositiveSmallIntegerField(
        default=1,
        help_text=_("Academic year within their current level, e.g. 1 or 2."),
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = _("Student Profile")

    def clean(self):
        errors = {}

        if self.level_id:
            # Avoid an extra query if level is already loaded
            level = self.level

            if level.has_specialties and not self.specialty_id:
                errors["specialty"] = _(
                    "This level has specialties — a specialty must be assigned."
                )

            if not level.has_specialties and self.specialty_id:
                errors["specialty"] = _(
                    "This level has no specialties — specialty must be left blank."
                )

            if self.specialty_id:
                # Verify the chosen specialty actually belongs to the student's level
                if not level.specialties.filter(pk=self.specialty_id).exists():
                    errors["specialty"] = _(
                        "The selected specialty does not belong to the selected level."
                    )

        if self.level_id and self.department_id:
            if self.level.department_id != self.department_id:
                errors["level"] = _(
                    "The selected level does not belong to the student's department."
                )

        # Section must be attached to the student's level/specialty.
        if self.section_id:
            sec = self.section
            if self.specialty_id:
                if sec.specialty_id != self.specialty_id:
                    errors["section"] = _(
                        "The selected section does not belong to the student's specialty."
                    )
            elif self.level_id:
                if sec.level_id != self.level_id:
                    errors["section"] = _(
                        "The selected section does not belong to the student's level."
                    )

        # Group must belong to the student's section.
        if self.group_id:
            if not self.section_id:
                errors["group"] = _("A student with a group must also have a section.")
            elif self.group.section_id != self.section_id:
                errors["group"] = _(
                    "The selected group does not belong to the student's section."
                )

        if errors:
            raise ValidationError(errors)

    def __str__(self):
        if self.specialty:
            return f"{self.user.get_full_name()} — {self.level.code} / {self.specialty.name}"
        return f"{self.user.get_full_name()} — {self.level.code}"


# ---------------------------------------------------------------------------
# 4. TeacherProfile
# ---------------------------------------------------------------------------

class TeacherProfile(models.Model):
    """
    Extra data for users with role=TEACHER.
    A teacher belongs to one department. Their relationship to levels and
    specialties is indirect — they are assigned to a Course, and the course
    carries the level/specialty context. Teachers never hold a specialty
    or level assignment directly.
    """

    user       = models.OneToOneField(
        CustomUser,
        on_delete=models.CASCADE,
        related_name="teacher_profile",
        limit_choices_to={"role": Role.TEACHER},
    )
    department = models.ForeignKey(
        Department,
        on_delete=models.PROTECT,
        related_name="teachers",
    )
    speciality = models.CharField(max_length=120, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = _("Teacher Profile")

    def __str__(self):
        return f"Teacher: {self.user.get_full_name()}"
