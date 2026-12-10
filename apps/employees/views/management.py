from apps.accounts.models import Role
# apps/employees/views.py

import datetime
from urllib import request

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.contrib.auth.hashers import make_password
from django.core.exceptions import PermissionDenied
from django.db.models import Count, Q, Sum
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.translation import gettext_lazy as _
from django.views import View
from django.views.generic import TemplateView

from apps.accounts.models import CustomUser, Role

from apps.employees.models import (
    BiometricLog,
    DailyEmployeeAttendanceSummary,
    DeductionStatus,
    EmployeeAbsenceJustification,
    EmployeeProfile,
    EmployeeShift,
    JustificationStatus,
    JUSTIFICATION_DEADLINE_HOURS,
    SalaryDeduction,
)
from apps.employees.services import (
    aggregate_day,
    apply_pending_deductions,
    clear_manual_attendance,
    compute_daily_status,
    get_absent_today,
    get_employee_deduction_summary,
    get_penalized_employees,
    get_waiting_justification,
    is_penalized,
    log_manual_attendance,
    mark_deduction_applied,
    review_justification,
    run_daily_aggregation,
    submit_justification,
    waive_deduction,
)



def _require_admin(request):
    if not request.user.is_authenticated or request.user.role != Role.ADMIN:
        raise PermissionDenied


def _require_employee(request):
    if not request.user.is_authenticated or request.user.role != Role.EMPLOYEE:
        raise PermissionDenied


# ===========================================================================
# SECTION 1 — Employee Users list & management
# ===========================================================================

class EmployeeUsersListView(LoginRequiredMixin, TemplateView):
    template_name = "employees/employee_users_list.html"

    def dispatch(self, request, *args, **kwargs):
        _require_admin(request)
        return super().dispatch(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        since = timezone.localdate() - datetime.timedelta(days=30)

        employees = (
            CustomUser.objects
            .filter(role="EMPLOYEE", is_active=True)
            .select_related("employee_profile")
            .order_by("last_name", "first_name")
        )

        summary_qs = (
            DailyEmployeeAttendanceSummary.objects
            .filter(date__gte=since)
            .values("employee_id")
            .annotate(
                absent_count=Count("id", filter=Q(is_absent=True)),
                present_count=Count("id", filter=Q(is_absent=False)),
                late_count=Count("id", filter=Q(is_absent=False, late_minutes__gt=0)),
            )
        )
        stats = {row["employee_id"]: row for row in summary_qs}

        # Pending deduction totals per employee
        deduction_qs = (
            SalaryDeduction.objects
            .filter(status=DeductionStatus.PENDING)
            .values("employee_id")
            .annotate(total=Sum("amount"))
        )
        deductions = {row["employee_id"]: row["total"] for row in deduction_qs}

        rows = []
        for emp in employees:
            s = stats.get(emp.pk, {"absent_count": 0, "present_count": 0, "late_count": 0})
            rows.append({
                "user":             emp,
                "absent_count":     s["absent_count"],
                "present_count":    s["present_count"],
                "late_count":       s["late_count"],
                "pending_deduction": deductions.get(emp.pk, 0),
            })

        ctx["rows"]  = rows
        ctx["total"] = len(rows)
        return ctx


class CreateEmployeeView(LoginRequiredMixin, View):
    def dispatch(self, request, *args, **kwargs):
        _require_admin(request)
        return super().dispatch(request, *args, **kwargs)

    def post(self, request):
        first_name     = request.POST.get("first_name", "").strip()
        last_name      = request.POST.get("last_name", "").strip()
        username       = request.POST.get("username", "").strip()
        password       = request.POST.get("password", "").strip()
        job_title      = request.POST.get("job_title", "").strip()
        is_guard       = request.POST.get("is_guard") == "1"
        fingerprint_id = request.POST.get("fingerprint_id", "").strip() or None
        monthly_salary = request.POST.get("monthly_salary", "0").strip()

        if not (first_name and last_name and username and password):
            messages.error(request, _("First name, last name, username and password are required."))
            return redirect("employees:employee_users_list")

        if CustomUser.objects.filter(username=username).exists():
            messages.error(request, _("Username already taken."))
            return redirect("employees:employee_users_list")

        try:
            salary = float(monthly_salary)
        except ValueError:
            salary = 0.0

        user = CustomUser.objects.create(
            username=username,
            first_name=first_name,
            last_name=last_name,
            role="EMPLOYEE",
            password=make_password(password),
        )
        EmployeeProfile.objects.create(
            user=user,
            is_guard=is_guard,
            job_title=job_title,
            fingerprint_id=fingerprint_id,
            monthly_salary=salary,
        )
        messages.success(request, _("Employee %(name)s created.") % {"name": user.get_full_name()})
        return redirect("employees:employee_detail_user", pk=user.pk)


class DeactivateEmployeeView(LoginRequiredMixin, View):
    def dispatch(self, request, *args, **kwargs):
        _require_admin(request)
        return super().dispatch(request, *args, **kwargs)

    def post(self, request, pk):
        employee = get_object_or_404(CustomUser, pk=pk, role="EMPLOYEE")
        employee.is_active = False
        employee.save(update_fields=["is_active"])
        messages.success(request, _("%(name)s deactivated.") % {"name": employee.get_full_name()})
        return redirect("employees:employee_users_list")


class EmployeeUserDetailView(LoginRequiredMixin, TemplateView):
    template_name = "employees/employee_detail.html"

    def dispatch(self, request, *args, **kwargs):
        _require_admin(request)
        return super().dispatch(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        employee = get_object_or_404(
            CustomUser.objects.select_related("employee_profile"),
            pk=self.kwargs["pk"], role="EMPLOYEE",
        )
        ctx["employee"] = employee

        since     = timezone.localdate() - datetime.timedelta(days=30)
        summaries = (
            DailyEmployeeAttendanceSummary.objects
            .filter(employee=employee, date__gte=since)
            .order_by("-date")
        )
        ctx["summaries"]    = summaries
        ctx["total_absent"] = summaries.filter(is_absent=True).count()
        ctx["total_present"]= summaries.filter(is_absent=False).count()
        ctx["total_late"]   = summaries.filter(is_absent=False, late_minutes__gt=0).count()
        present_qs          = summaries.filter(is_absent=False)
        ctx["avg_late_mins"]= (
            sum(s.late_minutes for s in present_qs) // max(1, present_qs.count())
        )
        ctx["justifications"] = (
            EmployeeAbsenceJustification.objects
            .filter(employee=employee)
            .order_by("-submitted_at")[:20]
        )

        # Salary deduction summary
        ctx["deduction_summary"] = get_employee_deduction_summary(employee)

        today = timezone.localdate()
        try:
            profile = employee.employee_profile
            shift   = (
                EmployeeShift.objects.filter(employee=employee, date=today).first()
                if profile.is_guard else None
            )
            ctx["today_status"] = compute_daily_status(
                employee_id=employee.pk, date=today,
                is_guard=profile.is_guard, shift=shift,
            )
        except EmployeeProfile.DoesNotExist:
            ctx["today_status"] = None

        return ctx
