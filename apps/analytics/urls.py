# apps/analytics/urls.py

from django.urls import path
from .views.dashboards import (
    AnalyticsDashboardPageView,
    TeacherDashboardPageView,
    StudentDashboardPageView,
    department_dashboard,  # ADD THIS IMPORT
)

app_name = "analytics"

urlpatterns = [
    # Entry point — redirects based on role
    path("analytics/", AnalyticsDashboardPageView.as_view(), name="analytics_dashboard"),

    # Teacher/admin dashboard — students are redirected away
    path("dashboard/", TeacherDashboardPageView.as_view(), name="teacher_dashboard"),

    # Student dashboard — non-students are redirected away
    path("student-dashboard/", StudentDashboardPageView.as_view(), name="student_dashboard"),
    
    # ADD THIS LINE - Department head dashboard
    path("department-dashboard/", department_dashboard, name="department_dashboard"),
]