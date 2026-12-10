# academics/views_tasks_student.py
#
# Extra endpoints required by student_tasks.html:
#   GET  /api/tasks/student/               → student's own published tasks
#   POST /api/tasks/{id}/read/             → mark an announcement as read
#
# Register these in api_urls.py (see instructions at bottom of this file).

from django.utils import timezone
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.academics.models import Task, TaskCompletion, TaskType
from apps.academics.serializers_tasks import TaskReadSerializer, TaskCompletionReadSerializer


class StudentTaskListAPIView(APIView):
    """
    GET /api/tasks/student/?task_type=ANNOUNCEMENT|MARKS
    Returns all published tasks visible to the authenticated student,
    enriched with the student's own completion data (my_final_score,
    my_component_scores, teacher_notes, read_at).
    """
    permission_classes = [IsAuthenticated]

    def get(self, request):
        user = request.user
        if getattr(user, "role", None) != "STUDENT":
                return Response(
                {"detail": "Only students can access this endpoint."},
                status=status.HTTP_403_FORBIDDEN,
            )

        # Safely get the student profile (reverse OneToOne can raise RelatedObjectDoesNotExist)
        try:
            profile = user.student_profile
        except Exception:
            profile = None

        from django.db.models import Q

        # Build audience filter:
        # 1. target_all tasks for any course the student is actively enrolled in
        audience_q = Q(
            target_all=True,
            course__enrollments__student=user,
            course__enrollments__is_active=True,
        )
        # 2. section-targeted tasks (only when student has a section)
        if profile and profile.section_id:
            audience_q |= Q(target_section_id=profile.section_id)
        # 3. group-targeted tasks (only when student has a group)
        if profile and profile.group_id:
            audience_q |= Q(target_group_id=profile.group_id)

        qs = (
            Task.objects
            .filter(is_published=True)
            .filter(audience_q)
            .distinct()
            .select_related("course")
            .prefetch_related("components")
        )

        task_type = request.query_params.get("task_type")
        if task_type:
            qs = qs.filter(task_type=task_type.upper())

        # Fetch the student's own completions for these tasks in one query
        task_ids = list(qs.values_list("id", flat=True))
        completions = TaskCompletion.objects.filter(
            task_id__in=task_ids,
            student=user,
        ).prefetch_related("component_scores__component")
        completion_map = {tc.task_id: tc for tc in completions}

        # Serialize tasks and inject student-specific fields
        data = TaskReadSerializer(qs, many=True).data
        results = []
        for task_data in data:
            task_data = dict(task_data)
            tc = completion_map.get(task_data["id"])

            if task_data["task_type"] == "MARKS":
                if tc is not None:
                    # Build component scores list
                    component_scores = []
                    for cs in tc.component_scores.all():
                        component_scores.append({
                            "component_id":   cs.component_id,
                            "component_name": cs.component.name,
                            "score":          float(cs.score) if cs.score is not None else None,
                            "max_score":      cs.component.max_score,
                            "order":          cs.component.order,
                        })
                    component_scores.sort(key=lambda x: x["order"])

                    # Compute final only from non-None scores
                    scored = [c["score"] for c in component_scores if c["score"] is not None]
                    task_data["my_final_score"] = round(sum(scored), 2) if scored else None
                    task_data["my_component_scores"]  = component_scores
                    task_data["teacher_notes"]        = tc.notes
                else:
                    task_data["my_final_score"]       = None
                    task_data["my_component_scores"]  = []
                    task_data["teacher_notes"]        = None

            if task_data["task_type"] == "ANNOUNCEMENT":
                task_data["read_at"] = tc.read_at.isoformat() if (tc and tc.read_at) else None

            results.append(task_data)

        return Response(results)


class MarkAnnouncementReadAPIView(APIView):
    """
    POST /api/tasks/{id}/read/
    Sets TaskCompletion.read_at = now() for the calling student.
    Idempotent — subsequent calls are silently ignored.
    Only applies to ANNOUNCEMENT tasks.
    """
    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        user = request.user
        if getattr(user, "role", None) != "STUDENT":
            return Response(
                {"detail": "Only students can mark announcements as read."},
                status=status.HTTP_403_FORBIDDEN,
            )

        try:
            task = Task.objects.get(pk=pk, is_published=True)
        except Task.DoesNotExist:
            return Response({"detail": "Task not found."}, status=status.HTTP_404_NOT_FOUND)

        if task.task_type != TaskType.ANNOUNCEMENT:
            return Response(
                {"detail": "Only ANNOUNCEMENT tasks can be marked as read."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        tc, created = TaskCompletion.objects.get_or_create(
            task=task, student=user
        )
        if not tc.read_at:
            tc.read_at = timezone.now()
            tc.save(update_fields=["read_at", "updated_at"])

        return Response(TaskCompletionReadSerializer(tc).data)


# ─────────────────────────────────────────────────────────────────────────────
# HOW TO WIRE THESE INTO api_urls.py
# ─────────────────────────────────────────────────────────────────────────────
#
# In apps/academics/api_urls.py, add at the top:
#
#   from rest_framework.routers import DefaultRouter
#   from .views_tasks import TaskViewSet
#   from .views_tasks_student import StudentTaskListAPIView, MarkAnnouncementReadAPIView
#   from .views_sections_groups import SectionListAPIView, GroupListAPIView
#
# Then register:
#
#   router = DefaultRouter()
#   router.register(r"tasks", TaskViewSet, basename="task")
#
# And add these paths to urlpatterns:
#
#   path("tasks/student/",          StudentTaskListAPIView.as_view(),      name="api_student_task_list"),
#   path("tasks/<int:pk>/read/",    MarkAnnouncementReadAPIView.as_view(), name="api_task_mark_read"),
#   path("academics/sections/",     SectionListAPIView.as_view(),          name="api_section_list"),
#   path("academics/groups/",       GroupListAPIView.as_view(),            name="api_group_list"),
#
# NOTE: The router generates /api/tasks/ plus all sub-actions automatically.
# Mount it with:  urlpatterns += router.urls
