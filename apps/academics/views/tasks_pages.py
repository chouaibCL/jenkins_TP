# academics/views_tasks_pages.py
#
# HTML page views for the Tasks & Marks system.
# These serve the teacher_tasks.html and student_tasks.html templates.
# Add these to apps/academics/urls.py.

from django.contrib.auth.mixins import LoginRequiredMixin
from django.views.generic import TemplateView


class TeacherTasksPageView(LoginRequiredMixin, TemplateView):
    """
    Serves teacher_tasks.html.
    Accessible to TEACHER and superuser roles only.
    The page itself uses JS to call /api/tasks/ — no server-side context needed.
    """
    template_name = "academics/teacher_tasks.html"

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated:
            role = getattr(request.user, "role", None)
            if not (request.user.is_superuser or role == "TEACHER"):
                from django.core.exceptions import PermissionDenied
                raise PermissionDenied
        return super().dispatch(request, *args, **kwargs)


class StudentTasksPageView(LoginRequiredMixin, TemplateView):
    """
    Serves student_tasks.html.
    Accessible to STUDENT role only.
    The page itself uses JS to call /api/tasks/student/ — no server-side context needed.
    """
    template_name = "academics/student_tasks.html"

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated:
            role = getattr(request.user, "role", None)
            if not (request.user.is_superuser or role == "STUDENT"):
                from django.core.exceptions import PermissionDenied
                raise PermissionDenied
        return super().dispatch(request, *args, **kwargs)
