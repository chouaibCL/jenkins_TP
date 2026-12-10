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
from apps.employees.views.management import _require_employee


class EmployeeSelfDashboardView(LoginRequiredMixin, TemplateView):
    template_name = "employees/self_dashboard.html"

    def dispatch(self, request, *args, **kwargs):
        _require_employee(request)
        return super().dispatch(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        ctx   = super().get_context_data(**kwargs)
        user  = self.request.user
        today = timezone.localdate()

        try:
            profile = user.employee_profile
        except EmployeeProfile.DoesNotExist:
            profile = None

        ctx["profile"] = profile
        if profile:
            shift = (
                EmployeeShift.objects.filter(employee=user, date=today).first()
                if profile.is_guard else None
            )
            ctx["today_status"] = compute_daily_status(
                employee_id=user.pk, date=today,
                is_guard=profile.is_guard, shift=shift,
            )
            ctx["today_shift"] = shift
        else:
            ctx["today_status"] = ctx["today_shift"] = None

        since     = today - datetime.timedelta(days=14)
        summaries = (
            DailyEmployeeAttendanceSummary.objects
            .filter(employee=user, date__gte=since)
            .order_by("-date")
        )
        ctx["summaries"] = summaries

        # Which absences can still be justified?
        absent_dates = list(summaries.filter(is_absent=True).values_list("date", flat=True))
        already_submitted = set(
            EmployeeAbsenceJustification.objects
            .filter(employee=user, date__in=absent_dates)
            .values_list("date", flat=True)
        )
        deadline_cutoff = today - datetime.timedelta(days=3)
        ctx["submittable_absences"] = [
            d for d in absent_dates
            if d not in already_submitted and d >= deadline_cutoff
        ]
        ctx["justifications"] = (
            EmployeeAbsenceJustification.objects
            .filter(employee=user)
            .order_by("-submitted_at")[:10]
        )

        # Show employee's own deductions
        ctx["deduction_summary"] = get_employee_deduction_summary(user)

        return ctx


class SubmitJustificationView(LoginRequiredMixin, View):
    template_name = "employees/submit_justification.html"

    def dispatch(self, request, *args, **kwargs):
        _require_employee(request)
        return super().dispatch(request, *args, **kwargs)

    def get(self, request):
        today  = timezone.localdate()
        cutoff = today - datetime.timedelta(days=3)
        summaries   = DailyEmployeeAttendanceSummary.objects.filter(
            employee=request.user, is_absent=True, date__gte=cutoff
        ).order_by("-date")
        already = set(
            EmployeeAbsenceJustification.objects
            .filter(employee=request.user, date__in=[s.date for s in summaries])
            .values_list("date", flat=True)
        )
        open_dates = [s for s in summaries if s.date not in already]
        return render(request, self.template_name, {"open_dates": open_dates})

    def post(self, request):
        absence_date_str = request.POST.get("date")
        reason           = request.POST.get("reason", "").strip()
        uploaded_file    = request.FILES.get("file")

        if not absence_date_str or not reason:
            messages.error(request, _("Date and reason are required."))
            return redirect("employees:submit_justification")

        try:
            absence_date = datetime.date.fromisoformat(absence_date_str)
        except ValueError:
            messages.error(request, _("Invalid date."))
            return redirect("employees:submit_justification")

        try:
            submit_justification(
                employee=request.user,
                date=absence_date,
                reason=reason,
                file=uploaded_file,
                submitted_by=request.user,
            )
            messages.success(request, _("Justification submitted and pending review."))
        except ValueError as exc:
            messages.error(request, str(exc))

        return redirect("employees:self_dashboard")
