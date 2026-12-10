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

from .models import (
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
from .services import (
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


# ---------------------------------------------------------------------------
# Permission helpers
# ---------------------------------------------------------------------------

def _require_admin(request):
    if not request.user.is_authenticated or request.user.role != Role.ADMIN:
        raise PermissionDenied


def _require_employee(request):
    if not request.user.is_authenticated or request.user.role != "EMPLOYEE":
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


# ===========================================================================
# SECTION 2 — Attendance Dashboard (Admin)
# ===========================================================================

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


# ===========================================================================
# SECTION 5 — Salary Deduction Management (Admin)
# ===========================================================================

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


# ===========================================================================
# SECTION 6 — Aggregation trigger
# ===========================================================================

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


# ===========================================================================
# SECTION 7 — Employee self-service
# ===========================================================================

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
