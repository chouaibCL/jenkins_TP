# apps/attendance/api_urls.py  (QR-ONLY REFACTOR)
#
# REST API endpoints for the attendance app.
# Mounted at: /api/attendance/
#
# ATTENDANCE IS NOW QR-ONLY. Manual submission endpoint returns 410 Gone.
# QR endpoints:
#   POST /api/attendance/qr/generate/<session_id>/  — issue fresh token
#   POST /api/attendance/qr/scan/                  — student scans token
#   GET  /api/attendance/qr/live-stats/<session_id>/— live attendance snapshot
#   GET  /api/attendance/qr/my-sessions/            — teacher's week sessions

from django.urls import path

from apps.analytics import views
from .views import (
    AtRiskStudentsAPIView,
    AttendanceRecordJustificationAPIView,
    CourseAttendanceBreakdownAPIView,
    CourseExamEligibilityAPIView,
    DeptHeadTeacherAbsencesAPIView,
    JustificationListAPIView,
    JustificationReviewAPIView,
    ManualAttendanceStudentsAPIView,
    ManualAttendanceSubmitAPIView,
    MarkTeacherNotifiedAPIView,
    MyJustificationsAPIView,
    QRGenerateAPIView,
    QRLiveStatsAPIView,
    QRScanAPIView,
    SessionStudentsAPIView,
    StudentAbsencesListAPIView,
    StudentAttendanceStatsAPIView,
    StudentCourseStatusAPIView,
    StudentCourseStatusByTypeAPIView,
    StudentTodaySessionsAPIView,
    StudentWeeklyTrendAPIView,
    SubmitAttendanceAPIView,
    TeacherCoursesAPIView,
    TeacherJustificationCreateAPIView,
    TeacherJustificationListAPIView,
    TeacherPunctualityLogCreateAPIView,
    TeacherStatsAPIView,
    TeacherTodaySessionsAPIView,
    TeacherWeekSessionsAPIView,
    TeacherWeeklyTrendAPIView,
)

urlpatterns = [

    # -------------------------------------------------------------------
    # Session-scoped attendance
    # -------------------------------------------------------------------

    # Read-only: still used for analytics/reports. Writing is QR-only.
    path(
        "sessions/<int:session_id>/students/",
        SessionStudentsAPIView.as_view(),
        name="api_session_students",
    ),
    # DEPRECATED: Returns 410 Gone. Attendance is now QR-only.
    path(
        "sessions/<int:session_id>/submit/",
        SubmitAttendanceAPIView.as_view(),
        name="api_attendance_submit",
    ),

    # -------------------------------------------------------------------
    # Student-scoped queries
    # -------------------------------------------------------------------

    path(
        "students/<int:student_id>/stats/",
        StudentAttendanceStatsAPIView.as_view(),
        name="api_student_attendance_stats",
    ),
    path(
        "students/<int:student_id>/course-status/",
        StudentCourseStatusAPIView.as_view(),
        name="api_student_course_status",
    ),
    path(
        "students/<int:student_id>/course-status-by-type/",
        StudentCourseStatusByTypeAPIView.as_view(),
        name="api_student_course_status_by_type",
    ),
    path(
        "students/<int:student_id>/today-sessions/",
        StudentTodaySessionsAPIView.as_view(),
        name="api_student_today_sessions",
    ),
    path(
        "students/<int:student_id>/weekly-trend/",
        StudentWeeklyTrendAPIView.as_view(),
        name="api_student_weekly_trend",
    ),
    path(
        "students/at-risk/",
        AtRiskStudentsAPIView.as_view(),
        name="api_students_at_risk",
    ),

    # -------------------------------------------------------------------
    # Course-scoped queries
    # -------------------------------------------------------------------

    path(
        "courses/<int:course_id>/breakdown/",
        CourseAttendanceBreakdownAPIView.as_view(),
        name="api_course_attendance_breakdown",
    ),
    path(
        "courses/<int:course_id>/exam-eligibility/",
        CourseExamEligibilityAPIView.as_view(),
        name="api_course_exam_eligibility",
    ),

    # -------------------------------------------------------------------
    # Absence justification workflow
    # -------------------------------------------------------------------

    path(
        "records/<int:record_id>/justification/",
        AttendanceRecordJustificationAPIView.as_view(),
        name="api_record_justification",
    ),
    path(
        "justifications/",
        JustificationListAPIView.as_view(),
        name="api_justification_list",
    ),
    path(
        "justifications/<int:justification_id>/review/",
        JustificationReviewAPIView.as_view(),
        name="api_justification_review",
    ),

    # -------------------------------------------------------------------
    # Teacher punctuality logs
    # -------------------------------------------------------------------

    path(
        "punctuality/",
        TeacherPunctualityLogCreateAPIView.as_view(),
        name="api_punctuality_log_create",
    ),
    path(
        "punctuality/<int:log_id>/mark-notified/",
        MarkTeacherNotifiedAPIView.as_view(),
        name="api_punctuality_mark_notified",
    ),

    # -------------------------------------------------------------------
    # QR-code attendance
    # -------------------------------------------------------------------

    # GET  /api/attendance/qr/my-sessions/
    path(
        "qr/my-sessions/",
        TeacherWeekSessionsAPIView.as_view(),
        name="api_qr_my_sessions",
    ),

    # POST /api/attendance/qr/generate/<session_id>/
    path(
        "qr/generate/<int:session_id>/",
        QRGenerateAPIView.as_view(),
        name="api_qr_generate",
    ),

    # GET  /api/attendance/qr/live-stats/<session_id>/   ← NEW
    path(
        "qr/live-stats/<int:session_id>/",
        QRLiveStatsAPIView.as_view(),
        name="api_qr_live_stats",
    ),

    # POST /api/attendance/qr/scan/   body: { token: "..." }
    path(
        "qr/scan/",
        QRScanAPIView.as_view(),
        name="api_qr_scan",
    ),

# Add after the student weekly trend endpoint

    # Student absences list (for justification page)
    path(
        "students/<int:student_id>/absences/",
        StudentAbsencesListAPIView.as_view(),
        name="api_student_absences",
    ),

    # Unified justification endpoint (Student + Teacher, same URL)
    path(
        "my-justifications/",
        MyJustificationsAPIView.as_view(),
        name="api_my_justifications",
    ),
    # Teacher-specific justification endpoints
    path(
        "teacher/<int:teacher_id>/justifications/",
        TeacherJustificationListAPIView.as_view(),
        name="api_teacher_justifications",
    ),
    path(
        "teacher/<int:teacher_id>/justifications/create/",
        TeacherJustificationCreateAPIView.as_view(),
        name="api_teacher_justification_create",
    ),
    # Teacher stats endpoints
    path(
        "teacher/<int:teacher_id>/stats/",
        TeacherStatsAPIView.as_view(),
        name="api_teacher_stats",
    ),
    path(
        "teacher/<int:teacher_id>/weekly-trend/",   # NEW endpoint for teacher weekly trend     
        TeacherWeeklyTrendAPIView.as_view(),
        name="api_teacher_weekly_trend",
    ),
    path(
        "teacher/<int:teacher_id>/courses/",   # NEW endpoint for teacher courses list    
        TeacherCoursesAPIView.as_view(),
        name="api_teacher_courses",
    ),

    # -------------------------------------------------------------------
    # Department Head: Teacher Absences API
    # -------------------------------------------------------------------
    path(
        "dept-head/teacher-absences/",
        DeptHeadTeacherAbsencesAPIView.as_view(),
        name="api_dept_head_teacher_absences",
    ),

  
    
]
# Append to urlpatterns — done at module level via list extension
urlpatterns += [

    # ------------------------------------------------------------------
    # Teacher today sessions (fixes /api/attendance/teacher/today-sessions/)
    # ------------------------------------------------------------------
    path(
        "teacher/today-sessions/",
        TeacherTodaySessionsAPIView.as_view(),
        name="api_teacher_today_sessions",
    ),

    # ------------------------------------------------------------------
    # Manual attendance
    # ------------------------------------------------------------------

    # GET — student list for manual marking
    path(
        "sessions/<int:session_id>/manual-students/",
        ManualAttendanceStudentsAPIView.as_view(),
        name="api_manual_attendance_students",
    ),

    # POST — submit manual attendance
    path(
        "sessions/<int:session_id>/manual-submit/",
        ManualAttendanceSubmitAPIView.as_view(),
        name="api_manual_attendance_submit",
    ),
]