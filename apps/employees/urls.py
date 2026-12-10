# apps/employees/urls.py

from django.urls import path
from .views import (
    ApplyDeductionView,
    ApplyPendingDeductionsView,
    CreateEmployeeView,
    DeactivateEmployeeView,
    EmployeeAdminDashboardView,
    EmployeeSelfDashboardView,
    EmployeeUserDetailView,
    EmployeeUsersListView,
    ManualAttendanceSaveView,
    ManualAttendanceView,
    ReviewJustificationView,
    SalaryDeductionListView,
    SubmitJustificationView,
    TriggerAggregationView,
    WaiveDeductionView,
)

app_name = "employees"

urlpatterns = [
    # ── Employee Users section ─────────────────────────────────────────
    path("employees/users/",
         EmployeeUsersListView.as_view(),
         name="employee_users_list"),
    path("employees/users/create/",
         CreateEmployeeView.as_view(),
         name="create_employee"),
    path("employees/users/<int:pk>/",
         EmployeeUserDetailView.as_view(),
         name="employee_detail_user"),
    path("employees/users/<int:pk>/deactivate/",
         DeactivateEmployeeView.as_view(),
         name="deactivate_employee"),

    # ── Attendance Dashboard section ───────────────────────────────────
    path("employees/attendance/",
         EmployeeAdminDashboardView.as_view(),
         name="admin_dashboard"),
    path("employees/attendance/justification/<int:pk>/review/",
         ReviewJustificationView.as_view(),
         name="review_justification"),
    path("employees/attendance/aggregate/",
         TriggerAggregationView.as_view(),
         name="trigger_aggregation"),

    # ── Manual Attendance section ──────────────────────────────────────
    path("employees/manual/",
         ManualAttendanceView.as_view(),
         name="manual_attendance"),
    path("employees/manual/save/",
         ManualAttendanceSaveView.as_view(),
         name="manual_attendance_save"),

    # ── Salary Deductions section ──────────────────────────────────────
    path("employees/deductions/",
         SalaryDeductionListView.as_view(),
         name="salary_deductions"),
    path("employees/deductions/<int:pk>/waive/",
         WaiveDeductionView.as_view(),
         name="waive_deduction"),
    path("employees/deductions/<int:pk>/apply/",
         ApplyDeductionView.as_view(),
         name="apply_deduction"),
    path("employees/deductions/run/",
         ApplyPendingDeductionsView.as_view(),
         name="run_deductions"),

    # ── Employee self-service ──────────────────────────────────────────
    path("my-attendance/",
         EmployeeSelfDashboardView.as_view(),
         name="self_dashboard"),
    path("my-attendance/justify/",
         SubmitJustificationView.as_view(),
         name="submit_justification"),
]
