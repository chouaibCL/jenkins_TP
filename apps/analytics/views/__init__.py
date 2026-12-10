# apps/analytics/__init__.py

from .dashboards import (
    main_dashboard,
    admin_dashboard,
    teacher_dashboard,
    student_dashboard,
    department_dashboard,
    AnalyticsDashboardPageView,
    TeacherDashboardPageView,
)

# Make views available at the package level
from .dashboards import *