# apps/employees/admin.py
#
# Django admin registrations for the employee attendance subsystem.
# Adds an "Employees" section to the admin sidebar with:
#   - EmployeeProfile
#   - EmployeeShift
#   - BiometricLog
#   - EmployeeAbsenceJustification
#   - DailyEmployeeAttendanceSummary

from django.contrib import admin
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

import datetime

from .models import (
    BiometricLog,
    DailyEmployeeAttendanceSummary,
    EmployeeAbsenceJustification,
    EmployeeProfile,
    EmployeeShift,
    JUSTIFICATION_DEADLINE_HOURS,
)
from .services import is_penalized, is_waiting_justification


# ---------------------------------------------------------------------------
# EmployeeProfile
# ---------------------------------------------------------------------------

@admin.register(EmployeeProfile)
class EmployeeProfileAdmin(admin.ModelAdmin):
    list_display  = ("user", "job_title", "is_guard", "created_at")
    list_filter   = ("is_guard",)
    search_fields = ("user__first_name", "user__last_name", "user__username", "job_title")
    raw_id_fields = ("user",)


# ---------------------------------------------------------------------------
# EmployeeShift
# ---------------------------------------------------------------------------

@admin.register(EmployeeShift)
class EmployeeShiftAdmin(admin.ModelAdmin):
    list_display  = ("employee", "date", "start_time", "end_time")
    list_filter   = ("date",)
    search_fields = ("employee__first_name", "employee__last_name")
    raw_id_fields = ("employee",)
    date_hierarchy = "date"


# ---------------------------------------------------------------------------
# BiometricLog
# ---------------------------------------------------------------------------

@admin.register(BiometricLog)
class BiometricLogAdmin(admin.ModelAdmin):
    list_display  = ("employee", "timestamp", "device_id")
    list_filter   = ("device_id",)
    search_fields = ("employee__first_name", "employee__last_name", "device_id")
    raw_id_fields = ("employee",)
    date_hierarchy = "timestamp"
    readonly_fields = ("timestamp",)


# ---------------------------------------------------------------------------
# EmployeeAbsenceJustification
# ---------------------------------------------------------------------------

@admin.register(EmployeeAbsenceJustification)
class EmployeeAbsenceJustificationAdmin(admin.ModelAdmin):
    list_display  = (
        "employee", "date", "status", "submitted_at",
        "within_deadline_display", "reviewed_by",
    )
    list_filter   = ("status",)
    search_fields = ("employee__first_name", "employee__last_name")
    raw_id_fields = ("employee", "reviewed_by")
    readonly_fields = ("submitted_at", "updated_at")
    date_hierarchy = "date"
    actions = ["approve_justifications", "reject_justifications"]

    @admin.display(boolean=True, description=_("Within 72h?"))
    def within_deadline_display(self, obj):
        return obj.is_within_deadline

    @admin.action(description=_("Approve selected justifications"))
    def approve_justifications(self, request, queryset):
        updated = queryset.update(
            status="APPROVED",
            reviewed_by=request.user,
            reviewed_at=timezone.now(),
        )
        self.message_user(request, f"{updated} justification(s) approved.")

    @admin.action(description=_("Reject selected justifications"))
    def reject_justifications(self, request, queryset):
        updated = queryset.update(
            status="REJECTED",
            reviewed_by=request.user,
            reviewed_at=timezone.now(),
        )
        self.message_user(request, f"{updated} justification(s) rejected.")


# ---------------------------------------------------------------------------
# DailyEmployeeAttendanceSummary
# ---------------------------------------------------------------------------

@admin.register(DailyEmployeeAttendanceSummary)
class DailyEmployeeAttendanceSummaryAdmin(admin.ModelAdmin):
    list_display = (
        "employee", "date", "is_absent",
        "first_check_in", "last_check_out",
        "worked_minutes", "late_minutes",
        "penalized_display",
    )
    list_filter   = ("is_absent", "date")
    search_fields = ("employee__first_name", "employee__last_name")
    raw_id_fields = ("employee",)
    readonly_fields = (
        "employee", "date", "first_check_in", "last_check_out",
        "worked_minutes", "late_minutes", "is_absent",
        "created_at", "updated_at",
    )
    date_hierarchy = "date"

    @admin.display(boolean=True, description=_("Penalized?"))
    def penalized_display(self, obj):
        if not obj.is_absent:
            return False
        return is_penalized(obj.employee_id, obj.date)
