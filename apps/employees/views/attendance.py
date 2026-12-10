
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
from apps.employees.views.management import _require_admin






class EmployeeAdminDashboardView(LoginRequiredMixin, TemplateView):
    template_name = "employees/admin_dashboard.html"

    def dispatch(self, request, *args, **kwargs):
        _require_admin(request)
        return super().dispatch(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        today = timezone.localdate()
        tab   = self.request.GET.get("tab", "absent")

        ctx["today"]      = today
        ctx["active_tab"] = tab

        if tab == "absent":
            ctx["summaries"] = get_absent_today()
        elif tab == "waiting":
            ctx["summaries"] = get_waiting_justification()
        elif tab == "justifications":
            ctx["pending_justifications"] = (
                EmployeeAbsenceJustification.objects
                .filter(status=JustificationStatus.PENDING)
                .select_related("employee", "employee__employee_profile")
                .order_by("submitted_at")
            )
        elif tab == "penalized":
            ctx["penalized"] = get_penalized_employees()
        elif tab == "deductions":
            ctx["deductions"] = (
                SalaryDeduction.objects
                .select_related("employee", "employee__employee_profile", "waived_by")
                .order_by("-absence_date")[:100]
            )

        ctx["absent_count"]    = DailyEmployeeAttendanceSummary.objects.filter(date=today, is_absent=True).count()
        ctx["waiting_count"]   = len(get_waiting_justification())
        ctx["justification_count"] = EmployeeAbsenceJustification.objects.filter(status=JustificationStatus.PENDING).count()
        ctx["penalized_count"] = len(get_penalized_employees())
        ctx["deduction_count"] = SalaryDeduction.objects.filter(status=DeductionStatus.PENDING).count()
        return ctx


# ===========================================================================
# SECTION 3 — Manual Attendance Entry (Admin)
# ===========================================================================

class ManualAttendanceView(LoginRequiredMixin, TemplateView):
    template_name = "employees/manual_attendance.html"

    def dispatch(self, request, *args, **kwargs):
        _require_admin(request)
        return super().dispatch(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["employees"] = (
            CustomUser.objects
            .filter(role="EMPLOYEE", is_active=True)
            .select_related("employee_profile")
            .order_by("last_name", "first_name")
        )
        ctx["today"] = timezone.localdate()

        emp_id   = self.request.GET.get("employee")
        date_str = self.request.GET.get("date")
        if emp_id and date_str:
            try:
                sel_date = datetime.date.fromisoformat(date_str)
                sel_emp  = CustomUser.objects.get(pk=emp_id, role="EMPLOYEE")
                ctx["selected_employee"] = sel_emp
                ctx["selected_date"]     = sel_date

                day_start = timezone.make_aware(datetime.datetime.combine(sel_date, datetime.time.min))
                day_end   = timezone.make_aware(datetime.datetime.combine(sel_date, datetime.time.max))

                all_logs = BiometricLog.objects.filter(
                    employee=sel_emp, timestamp__range=(day_start, day_end)
                ).order_by("timestamp")
                ctx["fingerprint_logs"] = all_logs.filter(source=BiometricLog.SOURCE_FINGERPRINT)
                ctx["manual_logs"]      = all_logs.filter(source=BiometricLog.SOURCE_MANUAL)
                ctx["existing_summary"] = DailyEmployeeAttendanceSummary.objects.filter(
                    employee=sel_emp, date=sel_date
                ).first()

                # Justification and deduction for this date
                ctx["justification"] = EmployeeAbsenceJustification.objects.filter(
                    employee=sel_emp, date=sel_date
                ).first()
                ctx["deduction"] = SalaryDeduction.objects.filter(
                    employee=sel_emp, absence_date=sel_date
                ).first()
            except (ValueError, CustomUser.DoesNotExist):
                pass
        return ctx


class ManualAttendanceSaveView(LoginRequiredMixin, View):
    def dispatch(self, request, *args, **kwargs):
        _require_admin(request)
        return super().dispatch(request, *args, **kwargs)

    def post(self, request):
        employee_id   = request.POST.get("employee_id")
        date_str      = request.POST.get("date")
        check_in_str  = request.POST.get("check_in", "").strip()
        check_out_str = request.POST.get("check_out", "").strip()
        action        = request.POST.get("action", "save")

        if not employee_id or not date_str:
            messages.error(request, _("Employee and date are required."))
            return redirect("employees:manual_attendance")

        try:
            sel_date = datetime.date.fromisoformat(date_str)
            employee = get_object_or_404(CustomUser, pk=employee_id, role="EMPLOYEE")
        except ValueError:
            messages.error(request, _("Invalid date."))
            return redirect("employees:manual_attendance")

        back_url = f"/employees/manual/?employee={employee.pk}&date={sel_date}"

        if action == "clear":
            clear_manual_attendance(employee=employee, date=sel_date)
            messages.success(request, _("Manual logs cleared and re-aggregated."))
            return redirect(back_url)

        if not check_in_str:
            messages.error(request, _("Check-in time is required."))
            return redirect(back_url)

        try:
            ci_time = datetime.time.fromisoformat(check_in_str)
        except ValueError:
            messages.error(request, _("Invalid check-in time."))
            return redirect(back_url)

        co_time = None
        if check_out_str:
            try:
                co_time = datetime.time.fromisoformat(check_out_str)
            except ValueError:
                messages.error(request, _("Invalid check-out time."))
                return redirect(back_url)

        try:
            summary = log_manual_attendance(
                employee=employee,
                date=sel_date,
                check_in=ci_time,
                check_out=co_time,
                admin_user=request.user,
            )
        except ValueError as exc:
            messages.error(request, str(exc))
            return redirect(back_url)

        status_label = "Absent" if summary.is_absent else ("Late" if summary.late_minutes > 0 else "Present")
        messages.success(
            request,
            _("Attendance recorded for %(name)s on %(date)s — %(status)s.") % {
                "name": employee.get_full_name(),
                "date": sel_date,
                "status": status_label,
            }
        )
        return redirect(back_url)


# ===========================================================================
# SECTION 4 — Justification review (Admin)
# ===========================================================================

class ReviewJustificationView(LoginRequiredMixin, View):
    def dispatch(self, request, *args, **kwargs):
        _require_admin(request)
        return super().dispatch(request, *args, **kwargs)

    def post(self, request, pk):
        j      = get_object_or_404(EmployeeAbsenceJustification, pk=pk)
        action = request.POST.get("action")
        note   = request.POST.get("note", "")

        if action == "approve":
            review_justification(j, approve=True,  reviewer=request.user, review_note=note)
            messages.success(request, _("Justification approved. Any related salary deduction has been waived."))
        elif action == "reject":
            review_justification(j, approve=False, reviewer=request.user, review_note=note)
            messages.warning(request, _("Justification rejected. Salary deduction will proceed."))
        else:
            messages.error(request, _("Invalid action."))

        # Return to wherever the admin came from (dashboard queue or employee detail)
        next_url = request.POST.get("next") or request.GET.get("next")
        if next_url:
            return redirect(next_url)
        return redirect("employees:admin_dashboard")

class TriggerAggregationView(LoginRequiredMixin, View):
    def dispatch(self, request, *args, **kwargs):
        _require_admin(request)
        return super().dispatch(request, *args, **kwargs)

    def post(self, request):
        result = run_daily_aggregation()
        messages.success(
            request,
            _("Aggregation: %(processed)s processed, %(errors)s error(s).") % {
                "processed": result['processed'],
                "errors": result['errors'],
            }
        )
        return redirect("employees:admin_dashboard")
