from __future__ import annotations

from django.contrib.auth.mixins import LoginRequiredMixin, UserPassesTestMixin
from django.shortcuts import get_object_or_404
from django.views.generic import TemplateView
from rest_framework.parsers import JSONParser, MultiPartParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from apps.accounts.models import Department, Role
from apps.academics.models import Level, Specialty
from apps.accounts.permissions import IsAdminOrDeptHead
from apps.common.views import BaseServiceAPIView

from apps.ingestion.models import ImportKind, ImportRun, ImportStatus
from apps.ingestion.parsers.fet import parse_fet
from apps.ingestion.parsers.students_xlsx import parse_student_roster
from apps.ingestion.parsers.employees_xlsx import parse_employee_roster
from apps.ingestion.services.fet_import import apply_fet_plan, build_fet_plan
from apps.ingestion.services.student_import import apply_student_plan, build_student_plan
from apps.ingestion.services.employee_import import apply_employee_plan, build_employee_plan





# ---------------------------------------------------------------------------
# Helper: get the department a user is allowed to manage
# ---------------------------------------------------------------------------

def _get_user_department(user):
    """
    For DEPT_HEAD: returns their headed department (or None if not assigned).
    For ADMIN: returns None (no restriction — all departments).
    headed_department is a reverse OneToOne — NOT a Manager. Access directly.
    """
    if user.role == Role.DEPT_HEAD:
        try:
            return user.headed_department  # Department object, not queryset
        except Exception:
            return None
    return None


def _dept_limited_qs(user):
    """Return a Department queryset limited to what the user may manage."""
    dept = _get_user_department(user)
    if dept is not None:
        return Department.objects.filter(pk=dept.pk)
    return Department.objects.all().order_by("name")


def _check_dept_head_owns_run(user, run):
    """
    For DEPT_HEAD: verify the ImportRun's department matches their own.
    Raises PermissionDenied if the run belongs to a different department.
    Admin: no restriction.
    """
    from django.core.exceptions import PermissionDenied
    user_dept = _get_user_department(user)
    if user_dept is None:
        return  # Admin — no restriction
    run_dept_id = run.params_json.get("department_id") if run.params_json else None
    if run_dept_id is None or int(run_dept_id) != user_dept.pk:
        raise PermissionDenied("You can only commit import runs for your own department.")



# ---------------------------------------------------------------------------
# Page-view permission mixin
# ---------------------------------------------------------------------------

class _DeptHeadOrAdminMixin(LoginRequiredMixin, UserPassesTestMixin):
    raise_exception = True

    def test_func(self):
        u = self.request.user
        return u.is_authenticated and getattr(u, "role", None) in {Role.DEPT_HEAD, Role.ADMIN}


# ---------------------------------------------------------------------------
# Page views
# ---------------------------------------------------------------------------

class UploadChooserView(_DeptHeadOrAdminMixin, TemplateView):
    template_name = "ingestion/upload_chooser.html"


class UploadFetView(_DeptHeadOrAdminMixin, TemplateView):
    template_name = "ingestion/upload_fet.html"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        # TASK 4: Dept heads only see their own department
        ctx["departments"] = _dept_limited_qs(self.request.user)
        ctx["user_department"] = _get_user_department(self.request.user)
        return ctx


class UploadStudentsView(_DeptHeadOrAdminMixin, TemplateView):
    template_name = "ingestion/upload_students.html"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        user = self.request.user
        user_dept = _get_user_department(user)

        # TASK 4: Filter everything to the dept head's department
        if user_dept:
            dept_qs = Department.objects.filter(pk=user_dept.pk)
            levels = Level.objects.filter(department=user_dept).select_related("department").order_by("order")
            specialties = Specialty.objects.filter(department=user_dept).select_related("department").prefetch_related("levels").order_by("name")
        else:
            dept_qs = Department.objects.all().order_by("name")
            levels = Level.objects.select_related("department").order_by("department__name", "order")
            specialties = Specialty.objects.select_related("department").prefetch_related("levels").order_by("department__name", "name")

        ctx["departments"] = dept_qs
        ctx["levels"] = levels
        ctx["specialties"] = specialties
        ctx["user_department"] = user_dept
        return ctx


class UploadEmployeesView(_DeptHeadOrAdminMixin, TemplateView):
    """Upload page for the employee Excel import. Admin-only in practice."""
    template_name = "ingestion/upload_employees.html"


class PreviewPageView(_DeptHeadOrAdminMixin, TemplateView):
    template_name = "ingestion/preview.html"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        run = get_object_or_404(ImportRun, pk=kwargs["run_id"])
        ctx["run"] = run
        ctx["report"] = run.summary_json
        return ctx

