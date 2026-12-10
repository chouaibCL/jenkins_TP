# academics/services_tasks.py
#
# Business logic layer for the Task / Marks system.
# Views are thin — all invariant enforcement lives here.
#
# Public API:
#   create_task(teacher, data)            → Task
#   update_task(task, data)               → Task
#   publish_task(task)                    → Task
#   assign_task_to_students(task)         → int (rows created)
#   bulk_set_scores(task, student, scores_data) → TaskCompletion
#   get_marks_table(task)                 → dict

from django.db import transaction
from django.core.exceptions import ValidationError, PermissionDenied

from .models import (
    ComponentScore,
    Course,
    Enrollment,
    Group,
    MarkComponent,
    Section,
    SessionType,
    Task,
    TaskCompletion,
    TaskType,
)


# ──────────────────────────────────────────────────────────────────────────────
# Internal helpers
# ──────────────────────────────────────────────────────────────────────────────

_teacher_can_access_course_cache = {}


def _teacher_can_access_course(teacher, course: Course) -> bool:
    if course.teacher_id == teacher.pk:
        return True
    from apps.scheduling.models import Timetable
    return Timetable.objects.filter(teacher=teacher, course=course).exists()

def _assert_teacher_owns_course(teacher, course: Course):
    """Allow the course owner OR any teacher who has a timetable session for this course."""
    if course.teacher_id == teacher.pk:
        return  # course owner — always allowed
    from apps.scheduling.models import Timetable
    if Timetable.objects.filter(teacher=teacher, course=course).exists():
        return  # TD/TP teacher for this course — allowed
    raise PermissionDenied("You can only create tasks for courses you teach.")


def _assert_session_type_valid(course: Course, session_type):
    if session_type == SessionType.TD and not course.has_td:
        raise ValidationError(
            {"session_type": "This course has no TD sessions."}
        )
    if session_type == SessionType.TP and not course.has_tp:
        raise ValidationError(
            {"session_type": "This course has no TP sessions."}
        )


def _assert_components_sum_to_20(components_data: list):
    total = sum(c["max_score"] for c in components_data)
    if total != 20:
        raise ValidationError(
            {"components": f"Component max_scores must sum to 20. Got {total}."}
        )


def _get_audience_queryset(task: Task):
    """
    Returns a QuerySet of CustomUser (students) that are the audience for this task.
    Covers all three targeting modes.
    """
    from apps.accounts.models import CustomUser

    base = CustomUser.objects.filter(
        enrollments__course=task.course,
        enrollments__is_active=True,
        role="STUDENT",
    )

    if task.target_all:
        return base

    if task.target_section_id:
        # All students in this section who are enrolled in the course
        return base.filter(
            student_profile__section_id=task.target_section_id
        )

    if task.target_group_id:
        # All students in this TP group who are enrolled in the course
        return base.filter(
            student_profile__group_id=task.target_group_id
        )

    return base.none()


# ──────────────────────────────────────────────────────────────────────────────
# create_task
# ──────────────────────────────────────────────────────────────────────────────

@transaction.atomic
def create_task(teacher, data: dict) -> Task:
    """
    data keys (after serializer validation):
        title, task_type, session_type, course_id,
        description, due_date, is_published,
        target_all, target_section (int|None), target_group (int|None),
        components: [{"name", "max_score", "order"}, ...]
    """
    course = Course.objects.select_related("level").get(pk=data["course_id"])
    _assert_teacher_owns_course(teacher, course)

    session_type = data.get("session_type")
    if session_type:
        _assert_session_type_valid(course, session_type)

    # MARKS on a TD/TP course MUST declare a session_type
    if data["task_type"] == TaskType.MARKS and (course.has_td or course.has_tp):
        if not session_type:
            raise ValidationError(
                {"session_type": "This course has TD/TP. Specify TD or TP for this marks sheet."}
            )

    components_data = data.get("components", [])
    if data["task_type"] == TaskType.MARKS:
        _assert_components_sum_to_20(components_data)

    task = Task(
        title        = data["title"],
        task_type    = data["task_type"],
        session_type = session_type,
        course       = course,
        created_by   = teacher,
        description  = data.get("description", ""),
        due_date     = data.get("due_date"),
        is_published = data.get("is_published", False),
        target_all   = data.get("target_all", False),
        target_section_id = data.get("target_section"),
        target_group_id   = data.get("target_group"),
    )

    # Check for duplicate MARKS task before hitting the DB constraint.
    # The DB constraints only cover section/group targets (not target_all),
    # so we only check when a specific section or group is targeted.
    if data["task_type"] == TaskType.MARKS:
        if task.target_section_id:
            dup_exists = Task.objects.filter(
                task_type=TaskType.MARKS,
                course=course,
                session_type=session_type,
                target_section_id=task.target_section_id,
            ).exists()
            if dup_exists:
                raise ValidationError(
                    f"A marks sheet already exists for this course, {session_type} session, "
                    f"and this section. Only one marks sheet is allowed per combination."
                )
        elif task.target_group_id:
            dup_exists = Task.objects.filter(
                task_type=TaskType.MARKS,
                course=course,
                session_type=session_type,
                target_group_id=task.target_group_id,
            ).exists()
            if dup_exists:
                raise ValidationError(
                    f"A marks sheet already exists for this course, {session_type} session, "
                    f"and this group. Only one marks sheet is allowed per combination."
                )

    task.full_clean()
    task.save()

    # Create MarkComponents
    for c in components_data:
        MarkComponent.objects.create(
            task      = task,
            name      = c["name"],
            max_score = c["max_score"],
            order     = c.get("order", 0),
        )

    # Auto-assign the task (create TaskCompletion + ComponentScore stubs)
    assign_task_to_students(task)

    return task


# ──────────────────────────────────────────────────────────────────────────────
# update_task
# ──────────────────────────────────────────────────────────────────────────────

@transaction.atomic
def update_task(task: Task, teacher, data: dict) -> Task:
    """Partial update — only touch what's in data."""
    if not _teacher_can_access_course(teacher, task.course):
        raise PermissionDenied("Cannot edit another teacher's task.")

    if task.is_published:
        # Prevent structural changes after publish
        forbidden = {"components", "course_id", "session_type", "task_type"}
        if forbidden.intersection(data.keys()):
            raise ValidationError(
                "Cannot change task structure after publishing. Unpublish first."
            )

    simple_fields = ("title", "description", "due_date", "is_published",
                     "target_all", "session_type")
    for f in simple_fields:
        if f in data:
            setattr(task, f, data[f])

    if "target_section" in data:
        task.target_section_id = data["target_section"]
    if "target_group" in data:
        task.target_group_id = data["target_group"]

    if "components" in data and not task.is_published:
        _assert_components_sum_to_20(data["components"])
        task.components.all().delete()
        for c in data["components"]:
            MarkComponent.objects.create(
                task=task, name=c["name"],
                max_score=c["max_score"], order=c.get("order", 0),
            )
        # Re-create ComponentScore stubs for the new components
        for tc in task.completions.all():
            _create_score_stubs(tc)

    task.full_clean()
    task.save()
    return task


# ──────────────────────────────────────────────────────────────────────────────
# publish_task
# ──────────────────────────────────────────────────────────────────────────────

def publish_task(task: Task, teacher) -> Task:
    if not _teacher_can_access_course(teacher, task.course):
        raise PermissionDenied("Cannot publish another teacher's task.")

    task.is_published = True
    task.save(update_fields=["is_published", "updated_at"])

    # Auto-assign students when publishing so they can immediately see the task
    assign_task_to_students(task)

    return task


def unpublish_task(task: Task, teacher) -> Task:
    from django.core.exceptions import PermissionDenied
    if not _teacher_can_access_course(teacher, task.course):
        raise PermissionDenied("Cannot unpublish another teacher's task.")
    task.is_published = False
    task.save(update_fields=["is_published", "updated_at"])
    return task


# ──────────────────────────────────────────────────────────────────────────────
# assign_task_to_students
# ──────────────────────────────────────────────────────────────────────────────

@transaction.atomic
def assign_task_to_students(task: Task) -> int:
    """
    Creates TaskCompletion rows (+ ComponentScore stubs for MARKS) for
    every student in the task's audience who doesn't already have one.
    Returns number of new completions created.
    """
    students = _get_audience_queryset(task)
    existing = set(
        task.completions.values_list("student_id", flat=True)
    )

    created = 0
    for student in students:
        if student.pk in existing:
            continue
        tc = TaskCompletion.objects.create(task=task, student=student)
        if task.task_type == TaskType.MARKS:
            _create_score_stubs(tc)
        created += 1

    return created


def _create_score_stubs(completion: TaskCompletion):
    """Create null-score ComponentScore rows for every component of the task."""
    existing_component_ids = set(
        completion.component_scores.values_list("component_id", flat=True)
    )
    new_scores = [
        ComponentScore(completion=completion, component=comp, score=None)
        for comp in completion.task.components.all()
        if comp.pk not in existing_component_ids
    ]
    ComponentScore.objects.bulk_create(new_scores, ignore_conflicts=True)


# ──────────────────────────────────────────────────────────────────────────────
# bulk_set_scores
# ──────────────────────────────────────────────────────────────────────────────

@transaction.atomic
def bulk_set_scores(task: Task, student, scores_data: list, teacher) -> TaskCompletion:
    """
    scores_data: [{"component_id": int, "score": int}, ...]
    Updates (or creates) ComponentScore rows for one student on one task.
    """
    if task.course.teacher_id != teacher.pk:
        raise PermissionDenied("Cannot grade a task you don't own.")

    tc, _ = TaskCompletion.objects.get_or_create(task=task, student=student)
    tc.graded_by = teacher
    tc.save(update_fields=["graded_by", "updated_at"])

    component_map = {c.pk: c for c in task.components.all()}

    for entry in scores_data:
        comp_id = entry["component_id"]
        score   = entry["score"]   # may be None (clear/unset)

        if comp_id not in component_map:
            raise ValidationError(
                {"component_id": f"Component {comp_id} does not belong to this task."}
            )
        component = component_map[comp_id]
        if score is not None and score > component.max_score:
            raise ValidationError(
                {"score": f"Score {score} exceeds max {component.max_score} for '{component.name}'."}
            )

        ComponentScore.objects.update_or_create(
            completion=tc,
            component=component,
            defaults={"score": score},
        )

    return tc


# ──────────────────────────────────────────────────────────────────────────────
# get_marks_table
# ──────────────────────────────────────────────────────────────────────────────

def get_marks_table(task: Task) -> dict:
    """
    Returns a dictionary suitable for the MarksTableSerializer /
    the UI marks grid.

    Shape:
    {
      "task_id": ...,
      "task_title": ...,
      "session_type": ...,
      "is_published": ...,
      "components": [{"id", "name", "max_score", "order"}, ...],
      "rows": [
        {
          "student_id": ...,
          "student_name": ...,
          "completion_id": ...,
          "scores": {component_id: score, ...},
          "final_score": ...
        }, ...
      ]
    }
    """
    if task.task_type != TaskType.MARKS:
        raise ValueError("get_marks_table called on a non-MARKS task.")

    components = list(task.components.order_by("order", "name"))

    completions = (
        task.completions
        .select_related("student")
        .prefetch_related("component_scores__component")
        .order_by("student__last_name", "student__first_name")
    )

    rows = []
    for tc in completions:
        score_map = {cs.component_id: cs.score for cs in tc.component_scores.all()}
        # None means not yet scored; only sum scores that have been set
        score_values = [score_map.get(c.pk) for c in components]
        final = sum(v for v in score_values if v is not None) if any(v is not None for v in score_values) else None
        rows.append({
            "student_id"   : tc.student_id,
            "student_name" : tc.student.get_full_name(),
            "completion_id": tc.pk,
            "scores"       : {str(c.pk): score_map.get(c.pk) for c in components},
            "final_score"  : final,
        })

    return {
        "task_id"     : task.pk,
        "task_title"  : task.title,
        "session_type": task.session_type,
        "is_published": task.is_published,
        "components"  : [
            {"id": c.pk, "name": c.name, "max_score": c.max_score, "order": c.order}
            for c in components
        ],
        "rows": rows,
    }