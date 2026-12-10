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




class SalaryDeductionListView(LoginRequiredMixin, TemplateView):
    """List all salary deductions with filter by status."""
    template_name = "employees/salary_deductions.html"

    def dispatch(self, request, *args, **kwargs):
        _require_admin(request)
        return super().dispatch(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        status_filter = self.request.GET.get("status", "")
        qs = (
            SalaryDeduction.objects
            .select_related("employee", "employee__employee_profile", "waived_by", "justification")
            .order_by("-absence_date")
        )
        if status_filter:
            qs = qs.filter(status=status_filter)
        ctx["deductions"]     = qs[:200]
        ctx["status_filter"]  = status_filter
        ctx["status_choices"] = DeductionStatus.choices
        ctx["total_pending"]  = SalaryDeduction.objects.filter(status=DeductionStatus.PENDING).count()
        ctx["total_applied"]  = SalaryDeduction.objects.filter(status=DeductionStatus.APPLIED).count()
        ctx["total_waived"]   = SalaryDeduction.objects.filter(status=DeductionStatus.WAIVED).count()
        return ctx


class WaiveDeductionView(LoginRequiredMixin, View):
    """Admin manually waives a salary deduction."""

    def dispatch(self, request, *args, **kwargs):
        _require_admin(request)
        return super().dispatch(request, *args, **kwargs)

    def post(self, request, pk):
        deduction = get_object_or_404(SalaryDeduction, pk=pk)
        note      = request.POST.get("note", "").strip()
        waive_deduction(deduction, admin_user=request.user, note=note)
        messages.success(request, _("Deduction waived successfully."))
        next_url = request.POST.get("next") or "employees:salary_deductions"
        return redirect(next_url)


class ApplyDeductionView(LoginRequiredMixin, View):
    """Admin marks a salary deduction as applied to payroll."""

    def dispatch(self, request, *args, **kwargs):
        _require_admin(request)
        return super().dispatch(request, *args, **kwargs)

    def post(self, request, pk):
        deduction = get_object_or_404(SalaryDeduction, pk=pk)
        if deduction.status != DeductionStatus.PENDING:
            messages.error(request, _("Only PENDING deductions can be marked as applied."))
        else:
            mark_deduction_applied(deduction)
            messages.success(request, _("Deduction marked as applied to payroll."))
        return redirect("employees:salary_deductions")


class ApplyPendingDeductionsView(LoginRequiredMixin, View):
    """
    Admin manually triggers the deduction-application job for a specific date.
    In production this runs automatically via cron / Celery Beat.
    """

    def dispatch(self, request, *args, **kwargs):
        _require_admin(request)
        return super().dispatch(request, *args, **kwargs)

    def post(self, request):
        date_str = request.POST.get("date")
        if date_str:
            try:
                target_date = datetime.date.fromisoformat(date_str)
            except ValueError:
                messages.error(request, _("Invalid date."))
                return redirect("employees:salary_deductions")
        else:
            target_date = timezone.localdate() - datetime.timedelta(days=1)

        result = apply_pending_deductions(target_date=target_date)
        messages.success(
            request,
            _(
                f"Deduction job for {result['date']}: "
                f"{result['created']} created, "
                f"{result['skipped']} skipped, "
                f"{result['errors']} error(s)."
            ),
        )
        return redirect("employees:salary_deductions")
