# apps/employees/views/__init__.py
from .management import (
    CreateEmployeeView,
    DeactivateEmployeeView,
    EmployeeUserDetailView,
    EmployeeUsersListView,
)
from .attendance import (
    EmployeeAdminDashboardView,
    ManualAttendanceSaveView,
    ManualAttendanceView,
    ReviewJustificationView,
    TriggerAggregationView,
)
from .deductions import (
    ApplyDeductionView,
    ApplyPendingDeductionsView,
    SalaryDeductionListView,
    WaiveDeductionView,
)
from .self_service import (
    EmployeeSelfDashboardView,
    SubmitJustificationView,
)

__all__ = [
    "CreateEmployeeView",
    "DeactivateEmployeeView",
    "EmployeeUserDetailView",
    "EmployeeUsersListView",
    "EmployeeAdminDashboardView",
    "ManualAttendanceSaveView",
    "ManualAttendanceView",
    "ReviewJustificationView",
    "TriggerAggregationView",
    "ApplyDeductionView",
    "ApplyPendingDeductionsView",
    "SalaryDeductionListView",
    "WaiveDeductionView",
    "EmployeeSelfDashboardView",
    "SubmitJustificationView",
]