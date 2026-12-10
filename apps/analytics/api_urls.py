# apps/analytics/api_urls.py
#
# REST API endpoints for the analytics app.
# Mounted at: /api/analytics/
#
# What changed vs. original:
#   Added four new teacher-dashboard endpoints under /api/analytics/teacher/*
#   These replace the old (non-existent) /api/attendance/dashboard/* routes
#   that teacher_dashboard.html was calling and getting 404s on.

from django.urls import path
from .views.charts_api import (
    AttendanceChartAPIView,
    AtRiskChartAPIView,
    TeacherPunctualityChartAPIView,
    WeeklyAttendanceStatsAPIView,
    KPIsAPIView,
)
from .views.reports import (
    AttendanceReportAPIView,
    CoursePerformanceReportAPIView,
)
from .views.dashboards import (
    TeacherDashboardStatsAPIView,
    TeacherTodaySessionsAPIView,
    TeacherAtRiskAPIView,
    TeacherWeeklyStatsAPIView,
)

urlpatterns = [

    # -------------------------------------------------------------------
    # KPI summary — consumed by the analytics dashboard fetchKpis()
    # -------------------------------------------------------------------

    path(
        "kpis/",
        KPIsAPIView.as_view(),
        name="api_kpis",
    ),

    # -------------------------------------------------------------------
    # Chart data — consumed by the analytics dashboard
    # -------------------------------------------------------------------

    path(
        "charts/",
        AttendanceChartAPIView.as_view(),
        name="api_chart_attendance",
    ),

    path(
        "charts/attendance/",
        AttendanceChartAPIView.as_view(),
        name="api_chart_attendance_alt",
    ),

    path(
        "at-risk/",
        AtRiskChartAPIView.as_view(),
        name="api_at_risk",
    ),

    path(
        "charts/at-risk/",
        AtRiskChartAPIView.as_view(),
        name="api_chart_at_risk",
    ),

    path(
        "charts/punctuality/",
        TeacherPunctualityChartAPIView.as_view(),
        name="api_chart_punctuality",
    ),

    path(
        "charts/weekly-stats/<int:teacher_id>/",
        WeeklyAttendanceStatsAPIView.as_view(),
        name="api_chart_weekly_stats",
    ),

    # -------------------------------------------------------------------
    # Teacher dashboard data endpoints  ← NEW
    #
    # These fix the broken /api/attendance/dashboard/* calls in
    # teacher_dashboard.html by providing real, correctly-routed endpoints.
    # -------------------------------------------------------------------

    # GET /api/analytics/teacher/stats/
    #   Returns sessions_today, total_students, attendance_rate, at_risk_count
    path(
        "teacher/stats/",
        TeacherDashboardStatsAPIView.as_view(),
        name="api_teacher_stats",
    ),

    # GET /api/analytics/teacher/today-sessions/
    #   Returns today's sessions for the logged-in teacher, shaped for the
    #   dashboard session-list widget.
    path(
        "teacher/today-sessions/",
        TeacherTodaySessionsAPIView.as_view(),
        name="api_teacher_today_sessions",
    ),

    # GET /api/analytics/teacher/at-risk/
    #   Returns at-risk students scoped to this teacher's own courses.
    path(
        "teacher/at-risk/",
        TeacherAtRiskAPIView.as_view(),
        name="api_teacher_at_risk",
    ),

    # GET /api/analytics/teacher/weekly-stats/
    #   Returns day-by-day attendance rates for the current Algerian week.
    path(
        "teacher/weekly-stats/",
        TeacherWeeklyStatsAPIView.as_view(),
        name="api_teacher_weekly_stats",
    ),

    # -------------------------------------------------------------------
    # Reports — downloadable / exportable data
    # -------------------------------------------------------------------

    path(
        "reports/attendance/",
        AttendanceReportAPIView.as_view(),
        name="api_report_attendance",
    ),

    path(
        "reports/course-performance/",
        CoursePerformanceReportAPIView.as_view(),
        name="api_report_course_performance",
    ),
]