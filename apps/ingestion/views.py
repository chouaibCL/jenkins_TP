# Page views and DRF endpoints for the ingestion pipeline.
#
# Page views (HTML) live alongside the DRF endpoints to keep the app
# self-contained. Two-step flow:
#
#   1. Operator hits /ingestion/upload/<kind>/, picks a file + params,
#      submits to the preview endpoint. The endpoint stores the parsed
#      file as a new ImportRun (status=PENDING_REVIEW), runs the plan
#      builder, and stashes the report in summary_json.
#   2. Operator reviews on /ingestion/runs/<id>/preview/. Confirming
#      hits the commit endpoint, which rebuilds the plan from the same
#      stored file (so the diff is deterministic) and applies it.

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

from .models import ImportKind, ImportRun, ImportStatus
from .parsers.fet import parse_fet
from .parsers.students_xlsx import parse_student_roster
from .parsers.employees_xlsx import parse_employee_roster
from .services.fet_import import apply_fet_plan, build_fet_plan
from .services.student_import import apply_student_plan, build_student_plan
from .services.employee_import import apply_employee_plan, build_employee_plan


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


# ---------------------------------------------------------------------------
# DRF endpoints
# ---------------------------------------------------------------------------

class _IngestBase(BaseServiceAPIView):
    permission_classes = [IsAuthenticated, IsAdminOrDeptHead]


# ---------- FET ----------

class FetPreviewAPIView(_IngestBase):
    parser_classes = [MultiPartParser]

    def post(self, request, *args, **kwargs):
        f = request.FILES.get("file")
        if f is None:
            return Response({"file": "A file is required."}, status=400)

        # Parse & build params before persisting the run, so that a bad
        # file or missing param doesn't leave PENDING rows behind.
        try:
            holiday_weeks = [int(x) for x in request.data.getlist("holiday_weeks")] if hasattr(request.data, "getlist") else []
        except (TypeError, ValueError):
            holiday_weeks = []

        params = {
            "department_id":       int(request.data.get("department_id") or 0) or None,
            "semester_half":       request.data.get("semester_half") or "S1",
            "semester_start_date": request.data.get("semester_start_date") or "",
            "n_weeks":             int(request.data.get("n_weeks") or 14),
            "holiday_weeks":       holiday_weeks,
        }

        # TASK 4: Dept heads can only import for their own department
        user_dept = _get_user_department(request.user)
        if user_dept is not None:
            if params.get("department_id") and params["department_id"] != user_dept.pk:
                return Response(
                    {"detail": "You can only import data for your own department."},
                    status=403,
                )
            # Auto-set the department if not specified
            if not params.get("department_id"):
                params["department_id"] = user_dept.pk

        xml_bytes = f.read()
        try:
            parsed = parse_fet(xml_bytes)
        except Exception as e:
            return Response({"file": f"Could not parse FET XML: {e}"}, status=400)

        run = ImportRun.objects.create(
            uploader=request.user,
            kind=ImportKind.FET_TIMETABLE,
            status=ImportStatus.PENDING_REVIEW,
            params_json=params,
        )
        f.seek(0)
        run.source_file.save(f.name, f, save=True)

        plan = build_fet_plan(parsed, params)
        run.summary_json = plan
        run.save(update_fields=["summary_json"])
        return Response({"run_id": run.id, "report": plan})


class FetCommitAPIView(_IngestBase):
    parser_classes = [JSONParser]

    def post(self, request, *args, **kwargs):
        run = get_object_or_404(ImportRun, pk=request.data.get("run_id"))
        # Dept head can only commit runs for their own department
        _check_dept_head_owns_run(request.user, run)
        if run.status == ImportStatus.COMMITTED:
            return Response({"detail": "Already committed."}, status=409)
        if run.kind != ImportKind.FET_TIMETABLE:
            return Response({"detail": "Wrong import kind for this endpoint."}, status=400)

        force = bool(request.data.get("force"))
        with run.source_file.open("rb") as f:
            xml_bytes = f.read()
        parsed = parse_fet(xml_bytes)
        plan = build_fet_plan(parsed, run.params_json)
        run.summary_json = plan
        run.save(update_fields=["summary_json"])
        result = apply_fet_plan(plan, run, force=force)
        return Response({"run_id": run.id, "result": result})


# ---------- Students ----------

class StudentsPreviewAPIView(_IngestBase):
    parser_classes = [MultiPartParser]

    def post(self, request, *args, **kwargs):
        f = request.FILES.get("file")
        if f is None:
            return Response({"file": "A file is required."}, status=400)

        params = {
            "department_id": int(request.data.get("department_id") or 0) or None,
            "level_id":      int(request.data.get("level_id") or 0) or None,
            "specialty_id":  int(request.data.get("specialty_id") or 0) or None,
            "year_of_study": int(request.data.get("year_of_study") or 1),
        }

        # TASK 4: Dept heads can only import for their own department
        user_dept = _get_user_department(request.user)
        if user_dept is not None:
            if params.get("department_id") and params["department_id"] != user_dept.pk:
                return Response(
                    {"detail": "You can only import students for your own department."},
                    status=403,
                )
            if not params.get("department_id"):
                params["department_id"] = user_dept.pk

            # Validate level and specialty belong to this department
            if params.get("level_id"):
                from apps.academics.models import Level as _Level
                try:
                    lv = _Level.objects.get(pk=params["level_id"])
                    if lv.department_id != user_dept.pk:
                        return Response(
                            {"detail": "Selected level does not belong to your department."},
                            status=403,
                        )
                except _Level.DoesNotExist:
                    pass

        xlsx = f.read()
        try:
            parsed = parse_student_roster(xlsx)
        except Exception as e:
            return Response({"file": f"Could not parse roster: {e}"}, status=400)

        run = ImportRun.objects.create(
            uploader=request.user,
            kind=ImportKind.STUDENT_ROSTER,
            status=ImportStatus.PENDING_REVIEW,
            params_json=params,
        )
        f.seek(0)
        run.source_file.save(f.name, f, save=True)

        plan = build_student_plan(parsed, params)
        run.summary_json = plan
        run.save(update_fields=["summary_json"])
        return Response({"run_id": run.id, "report": plan})


class StudentsCommitAPIView(_IngestBase):
    parser_classes = [JSONParser]

    def post(self, request, *args, **kwargs):
        run = get_object_or_404(ImportRun, pk=request.data.get("run_id"))
        # Dept head can only commit runs for their own department
        _check_dept_head_owns_run(request.user, run)
        if run.status == ImportStatus.COMMITTED:
            return Response({"detail": "Already committed."}, status=409)
        if run.kind != ImportKind.STUDENT_ROSTER:
            return Response({"detail": "Wrong import kind for this endpoint."}, status=400)

        force = bool(request.data.get("force"))
        with run.source_file.open("rb") as f:
            xlsx = f.read()
        parsed = parse_student_roster(xlsx)
        plan = build_student_plan(parsed, run.params_json)
        run.summary_json = plan
        run.save(update_fields=["summary_json"])
        result = apply_student_plan(plan, run, force=force)
        return Response({"run_id": run.id, "result": result})


# ---------- Employees ----------

class EmployeesPreviewAPIView(_IngestBase):
    parser_classes = [MultiPartParser]

    def post(self, request, *args, **kwargs):
        f = request.FILES.get("file")
        if f is None:
            return Response({"file": "A file is required."}, status=400)

        xlsx = f.read()
        try:
            parsed = parse_employee_roster(xlsx)
        except Exception as e:
            return Response({"file": f"Could not parse employee roster: {e}"}, status=400)

        params: dict = {}  # no scope params needed for employees

        run = ImportRun.objects.create(
            uploader=request.user,
            kind=ImportKind.EMPLOYEE_ROSTER,
            status=ImportStatus.PENDING_REVIEW,
            params_json=params,
        )
        f.seek(0)
        run.source_file.save(f.name, f, save=True)

        plan = build_employee_plan(parsed, params)
        run.summary_json = plan
        run.save(update_fields=["summary_json"])
        return Response({"run_id": run.id, "report": plan})


class EmployeesCommitAPIView(_IngestBase):
    parser_classes = [JSONParser]

    def post(self, request, *args, **kwargs):
        run = get_object_or_404(ImportRun, pk=request.data.get("run_id"))
        if run.status == ImportStatus.COMMITTED:
            return Response({"detail": "Already committed."}, status=409)
        if run.kind != ImportKind.EMPLOYEE_ROSTER:
            return Response({"detail": "Wrong import kind for this endpoint."}, status=400)

        force = bool(request.data.get("force"))
        with run.source_file.open("rb") as f:
            xlsx = f.read()
        parsed = parse_employee_roster(xlsx)
        plan = build_employee_plan(parsed, run.params_json)
        run.summary_json = plan
        run.save(update_fields=["summary_json"])
        result = apply_employee_plan(plan, run, force=force)
        return Response({"run_id": run.id, "result": result})


# ---------- Cancel ----------

class CancelRunAPIView(_IngestBase):
    parser_classes = [JSONParser]

    def post(self, request, *args, **kwargs):
        run = get_object_or_404(ImportRun, pk=request.data.get("run_id"))
        if run.status != ImportStatus.PENDING_REVIEW:
            return Response({"detail": "Only pending runs can be cancelled."}, status=409)
        run.status = ImportStatus.CANCELLED
        run.save(update_fields=["status"])
        return Response({"run_id": run.id, "status": run.status})
