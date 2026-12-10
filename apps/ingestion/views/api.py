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
# DRF endpoints
# ---------------------------------------------------------------------------
# api.py
from .pages import _DeptHeadOrAdminMixin, _check_dept_head_owns_run, _dept_limited_qs, _get_user_department

from apps.ingestion.models import ImportKind, ImportRun, ImportStatus
from apps.ingestion.models import ImportStatus

from apps.ingestion.parsers.employees_xlsx import parse_employee_roster
from apps.ingestion.services.employee_import import apply_employee_plan, build_employee_plan

from apps.ingestion.services.employee_import import apply_employee_plan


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