# academics/views_tasks.py
#
# DRF ViewSets for the Task / Marks system.
# Views are intentionally thin — all logic lives in services_tasks.py.
#
# URL structure (register in api_urls.py):
#
#   /api/tasks/                               TaskViewSet list/create
#   /api/tasks/{id}/                          TaskViewSet retrieve/update/destroy
#   /api/tasks/{id}/publish/                  POST — publish action
#   /api/tasks/{id}/marks-table/              GET  — full student×component grid
#   /api/tasks/{id}/assign-students/          POST — (re)assign students
#   /api/tasks/{id}/completions/              GET  — list completions for this task
#   /api/tasks/{task_id}/scores/{student_id}/ PATCH — bulk set scores for one student

from django.core.exceptions import PermissionDenied, ValidationError
from django.shortcuts import get_object_or_404
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError as DRFValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from apps.academics.models import Task, TaskCompletion, TaskType
from apps.academics.serializers_tasks import (
    ComponentScoreUpdateSerializer,
    MarksTableSerializer,
    TaskCompletionReadSerializer,
    TaskReadSerializer,
    TaskWriteSerializer,
)
from apps.academics.services_tasks import (
    assign_task_to_students,
    bulk_set_scores,
    create_task,
    get_marks_table,
    publish_task,
    unpublish_task,
    update_task,
)


class IsTeacher:
    """Minimal inline permission — replace with your actual permission class."""
    def has_permission(self, request, view):
        return request.user.is_authenticated and (
            request.user.is_superuser or getattr(request.user, "role", None) == "TEACHER"
        )


class TaskViewSet(viewsets.ModelViewSet):
    """
    CRUD for Tasks.
    Teachers see only tasks for their own courses.
    Students see only published tasks targeting them (handled via get_queryset).
    """
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        user = self.request.user

        if user.is_superuser:
            qs = Task.objects.all().select_related(
                "course", "created_by", "target_section", "target_group"
            ).prefetch_related("components")

        elif getattr(user, "role", None) == "TEACHER":
            # A teacher can see tasks for any course they own OR teach via
            # a Timetable entry (TD/TP teachers). This mirrors the permission
            # check in _assert_teacher_owns_course used at create time.
            from apps.scheduling.models import Timetable
            from django.db.models import Q as _Q
            timetable_course_ids = Timetable.objects.filter(
                teacher=user
            ).values_list("course_id", flat=True)
            qs = Task.objects.filter(
                _Q(course__teacher=user) | _Q(course_id__in=timetable_course_ids)
            ).distinct().select_related(
                "course", "created_by", "target_section", "target_group"
            ).prefetch_related("components")

        else:
            # STUDENT — only published tasks in their audience
            profile = getattr(user, "student_profile", None)
            if not profile:
                return Task.objects.none()

            from django.db.models import Q
            qs = Task.objects.filter(
                is_published=True,
            ).filter(
                Q(target_all=True, course__enrollments__student=user, course__enrollments__is_active=True)
                | Q(target_section=profile.section)
                | Q(target_group=profile.group)
            ).distinct().select_related("course").prefetch_related("components")

        # Honour ?task_type=MARKS|ANNOUNCEMENT filter from the frontend
        task_type = self.request.query_params.get("task_type")
        if task_type:
            qs = qs.filter(task_type=task_type.upper())

        return qs

    def get_serializer_class(self):
        if self.action in ("create", "update", "partial_update"):
            return TaskWriteSerializer
        return TaskReadSerializer

    def create(self, request, *args, **kwargs):
        ser = TaskWriteSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        try:
            task = create_task(teacher=request.user, data=ser.validated_data)
        except ValidationError as exc:
            raise DRFValidationError(detail=exc.message_dict if hasattr(exc, "message_dict") else exc.messages)
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        return Response(TaskReadSerializer(task).data, status=status.HTTP_201_CREATED)

    def update(self, request, *args, **kwargs):
        task = self.get_object()
        partial = kwargs.pop("partial", False)
        ser = TaskWriteSerializer(data=request.data, partial=partial)
        ser.is_valid(raise_exception=True)
        try:
            task = update_task(task=task, teacher=request.user, data=ser.validated_data)
        except ValidationError as exc:
            raise DRFValidationError(detail=exc.message_dict if hasattr(exc, "message_dict") else exc.messages)
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        return Response(TaskReadSerializer(task).data)

    # ── Custom actions ────────────────────────────────────────────────────────

    @action(detail=True, methods=["post"])
    def publish(self, request, pk=None):
        """POST /tasks/{id}/publish/ → publishes the task."""
        task = self.get_object()
        try:
            task = publish_task(task, teacher=request.user)
        except ValidationError as exc:
            raise DRFValidationError(detail=exc.message_dict if hasattr(exc, "message_dict") else exc.messages)
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        return Response(TaskReadSerializer(task).data)

    @action(detail=True, methods=["post"], url_path="unpublish")
    def unpublish(self, request, pk=None):
        """POST /tasks/{id}/unpublish/ → unpublishes (hides from students) the task."""
        task = self.get_object()
        task = unpublish_task(task, teacher=request.user)
        return Response(TaskReadSerializer(task).data)

    @action(detail=True, methods=["get"], url_path="marks-table")
    def marks_table(self, request, pk=None):
        """
        GET /tasks/{id}/marks-table/
        Returns the full student×component grid for a MARKS task.
        """
        task = self.get_object()
        if task.task_type != TaskType.MARKS:
            return Response(
                {"detail": "This task is not a MARKS task."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        data = get_marks_table(task)
        return Response(data)

    @action(detail=True, methods=["post"], url_path="assign-students")
    def assign_students(self, request, pk=None):
        """
        POST /tasks/{id}/assign-students/
        (Re)creates TaskCompletion rows for the current audience.
        Idempotent — existing completions are untouched.
        """
        task = self.get_object()
        count = assign_task_to_students(task)
        return Response({"assigned": count})

    @action(detail=True, methods=["get"], url_path="completions")
    def completions(self, request, pk=None):
        """GET /tasks/{id}/completions/ — list all TaskCompletion records."""
        task = self.get_object()
        qs = task.completions.select_related("student", "graded_by").prefetch_related(
            "component_scores__component"
        )
        return Response(TaskCompletionReadSerializer(qs, many=True).data)

    @action(
        detail=True,
        methods=["patch"],
        url_path=r"scores/(?P<student_id>\d+)",
    )
    def set_scores(self, request, pk=None, student_id=None):
        """
        PATCH /tasks/{task_id}/scores/{student_id}/
        Body: [{"component_id": 5, "score": 7}, {"component_id": 6, "score": 4}]
        Sets scores for one student on this task.
        """
        task = self.get_object()
        from apps.accounts.models import CustomUser
        student = get_object_or_404(CustomUser, pk=student_id, role="STUDENT")

        scores_ser = ComponentScoreUpdateSerializer(data=request.data, many=True)
        scores_ser.is_valid(raise_exception=True)

        tc = bulk_set_scores(
            task=task,
            student=student,
            scores_data=scores_ser.validated_data,
            teacher=request.user,
        )
        return Response(TaskCompletionReadSerializer(tc).data)