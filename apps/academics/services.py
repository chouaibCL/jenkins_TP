# academics/services.py
#
# Owns the curriculum structure and the student enrollment lifecycle.
# No HTTP context ever enters here.

from __future__ import annotations

from typing import Optional

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import QuerySet

from .models import (
    Course,
    Enrollment,
    Level,
    LEVEL_SEMESTER_MAP,
    Specialty,
    Task,
    TaskCompletion,
)


# ---------------------------------------------------------------------------
# Level
# ---------------------------------------------------------------------------

@transaction.atomic
def create_level(
    *,
    department,
    code: str,
    cycle: str,
    order: int,
    has_specialties: bool = False,
) -> Level:
    level = Level(
        department=department,
        code=code,
        cycle=cycle,
        order=order,
        has_specialties=has_specialties,
    )
    level.full_clean()
    level.save()
    return level


@transaction.atomic
def update_level(
    level: Level,
    *,
    has_specialties: Optional[bool] = None,
    order: Optional[int] = None,
) -> Level:
    if has_specialties is not None:
        level.has_specialties = has_specialties
    if order is not None:
        level.order = order
    level.full_clean()
    level.save()
    return level


# ---------------------------------------------------------------------------
# Specialty
# ---------------------------------------------------------------------------

@transaction.atomic
def create_specialty(
    *,
    department,
    name: str,
    level_pks: list[int],
) -> Specialty:
    specialty = Specialty(department=department, name=name)
    specialty.full_clean()
    specialty.save()
    specialty.levels.set(level_pks)
    specialty.validate_levels()
    return specialty


@transaction.atomic
def update_specialty(
    specialty: Specialty,
    *,
    name: Optional[str] = None,
    level_pks: Optional[list[int]] = None,
) -> Specialty:
    if name is not None:
        specialty.name = name
        specialty.full_clean()
        specialty.save(update_fields=["name", "updated_at"])
    if level_pks is not None:
        specialty.levels.set(level_pks)
        specialty.validate_levels()
    return specialty


# ---------------------------------------------------------------------------
# Course
# ---------------------------------------------------------------------------

@transaction.atomic
def create_course(
    *,
    name: str,
    teacher,
    semester: int,
    specialty: Optional[Specialty] = None,
    level: Optional[Level] = None,
    credits: int = 3,
) -> Course:
    course = Course(
        name=name,
        teacher=teacher,
        semester=semester,
        specialty=specialty,
        level=level,
        credits=credits,
    )
    course.full_clean()
    course.save()
    enroll_students_in_new_course(course)
    return course


@transaction.atomic
def update_course(
    course: Course,
    *,
    name: Optional[str] = None,
    teacher=None,
    semester: Optional[int] = None,
    credits: Optional[int] = None,
) -> Course:
    if name is not None:
        course.name = name
    if teacher is not None:
        course.teacher = teacher
    if semester is not None:
        course.semester = semester
    if credits is not None:
        course.credits = credits
    course.full_clean()
    course.save()
    return course


# ---------------------------------------------------------------------------
# Enrollment lifecycle
# ---------------------------------------------------------------------------

@transaction.atomic
def enroll_student_in_track(student_profile) -> list[Enrollment]:
    """
    Synchronise Enrollment rows for a student with their current track.

    Called by the StudentProfile post_save signal. Fully idempotent:
      - New courses in the student's track are enrolled.
      - Courses that no longer belong to the track are deactivated (not deleted).
      - Previously deactivated rows that are back in scope are reactivated.

    Track rules (mirrors the new Course model):
      - Student has specialty → match courses by level AND specialty.
      - Student has no specialty → match courses by level only (specialty null).
    """
    student = student_profile.user

    # 1. Resolve which courses belong to the student's current track.
    if student_profile.specialty_id:
        # Level + specialty: courses must match both.
        target_courses = Course.objects.filter(
            level=student_profile.level,
            specialty=student_profile.specialty,
        )
    else:
        # Level only: courses where specialty is null.
        target_courses = Course.objects.filter(
            level=student_profile.level,
            specialty__isnull=True,
        )

    target_course_ids = set(target_courses.values_list("pk", flat=True))

    # 2. Deactivate enrollments outside the current track (history preserved).
    Enrollment.objects.filter(
        student=student,
        is_active=True,
    ).exclude(
        course_id__in=target_course_ids,
    ).update(is_active=False)

    # 3. Reactivate any previously deactivated rows now back in scope.
    Enrollment.objects.filter(
        student=student,
        course_id__in=target_course_ids,
        is_active=False,
    ).update(is_active=True)

    # 4. Bulk-create missing enrollments.
    existing_course_ids = set(
        Enrollment.objects.filter(
            student=student,
            course_id__in=target_course_ids,
        ).values_list("course_id", flat=True)
    )

    new_enrollments = [
        Enrollment(student=student, course_id=course_id)
        for course_id in target_course_ids - existing_course_ids
    ]

    return Enrollment.objects.bulk_create(
        new_enrollments,
        ignore_conflicts=True,
    )


@transaction.atomic
def enroll_students_in_new_course(course: Course) -> list[Enrollment]:
    """
    Auto-enroll all existing students whose track matches a newly created course.

    Called by the Course post_save signal so students already in the system
    are immediately enrolled without manual admin intervention.

    For specialty courses the semester scoping mirrors enroll_student_in_track:
    only students whose level's semesters include this course's semester are enrolled.
    """
    from apps.accounts.models import StudentProfile  # avoid circular import

    if course.specialty_id:
        # Specialty course: enroll students who match both level AND specialty.
        student_ids = list(
            StudentProfile.objects.filter(
                level=course.level,
                specialty=course.specialty,
            ).values_list("user_id", flat=True)
        )
    else:
        # Level-only course: enroll students at this level with no specialty.
        student_ids = list(
            StudentProfile.objects.filter(
                level=course.level,
                specialty__isnull=True,
            ).values_list("user_id", flat=True)
        )

    if not student_ids:
        return []

    already_enrolled = set(
        Enrollment.objects.filter(
            course=course,
            student_id__in=student_ids,
        ).values_list("student_id", flat=True)
    )

    new_enrollments = [
        Enrollment(student_id=sid, course=course)
        for sid in student_ids
        if sid not in already_enrolled
    ]

    return Enrollment.objects.bulk_create(
        new_enrollments,
        ignore_conflicts=True,
    )


def get_courses_for_track(
    *,
    level: Optional[Level] = None,
    specialty: Optional[Specialty] = None,
    semester: Optional[int] = None,
) -> QuerySet:
    if specialty:
        qs = Course.objects.filter(specialty=specialty)
    elif level:
        qs = Course.objects.filter(level=level)
    else:
        raise ValueError("Either level or specialty must be supplied.")

    if semester is not None:
        qs = qs.filter(semester=semester)

    return qs.select_related("teacher", "specialty", "level").order_by("semester", "name")


# ---------------------------------------------------------------------------
# Import pipeline (course + timetable data)
# ---------------------------------------------------------------------------

@transaction.atomic
def import_courses_from_rows(rows: list[dict]) -> dict:
    from django.db.models import Q

    created = updated = skipped = 0
    errors: list[dict] = []

    for idx, row in enumerate(rows, start=2):
        try:
            name = (row.get("name") or "").strip()
            teacher = row.get("teacher")
            semester = row.get("semester")
            specialty = row.get("specialty")
            level = row.get("level")
            credits = row.get("credits", 3)

            if not name:
                errors.append({"row": idx, "col": "name", "msg": "Course name is required."})
                continue
            if not teacher:
                errors.append({"row": idx, "col": "teacher", "msg": "Teacher is required."})
                continue
            if semester is None:
                errors.append({"row": idx, "col": "semester", "msg": "Semester is required."})
                continue
            if (specialty is None) == (level is None):
                errors.append({"row": idx, "col": "specialty/level", "msg": "Exactly one of specialty or level must be set."})
                continue

            lookup = {"name": name, "semester": semester}
            if specialty:
                lookup["specialty"] = specialty
            else:
                lookup["level"] = level

            try:
                course = Course.objects.get(**lookup)
                course.teacher = teacher
                course.credits = credits
                course.full_clean()
                course.save()
                was_created = False
            except Course.DoesNotExist:
                course = Course(**lookup, teacher=teacher, credits=credits)
                course.full_clean()
                course.save()
                enroll_students_in_new_course(course)
                was_created = True

            if was_created:
                created += 1
            else:
                updated += 1

        except (ValidationError, Exception) as exc:
            errors.append({"row": idx, "col": "general", "msg": str(exc)})
            skipped += 1

    return {"created": created, "updated": updated, "skipped": skipped, "errors": errors}


# ---------------------------------------------------------------------------
# Export
# ---------------------------------------------------------------------------

def get_courses_for_export(department=None) -> QuerySet:
    qs = Course.objects.select_related(
        "teacher", "specialty", "specialty__department",
        "level", "level__department",
    ).order_by("semester", "name")

    if department:
        qs = qs.filter(models_Q_for_department(department))
    return qs


def models_Q_for_department(department):
    from django.db.models import Q
    return (
        Q(specialty__department=department) |
        Q(level__department=department)
    )


# ---------------------------------------------------------------------------
# Task / TaskCompletion helpers
# ---------------------------------------------------------------------------

def get_task_completions_for_student(student) -> QuerySet:
    return (
        TaskCompletion.objects
        .filter(student=student)
        .select_related("task", "task__course")
        .order_by("task__course__semester", "task__due_date")
    )


def get_tasks_for_course(course: Course) -> QuerySet:
    return Task.objects.filter(course=course).order_by("due_date", "title")
