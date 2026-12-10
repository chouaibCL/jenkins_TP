# apps/attendance/urls.py
#
# Template-rendered pages for the attendance app.
#
# CHANGES:
#   - StudentAttendanceMarkView replaced by StudentAttendanceReadOnlyView
#   - URL path is IDENTICAL (no break to existing links/bookmarks)
#   - URL name kept as "student_attendance_mark" for backward compatibility
#     (any existing {% url 'attendance:student_attendance_mark' ... %} tags
#     continue to work without modification)

from django.urls import path
from django.urls import path
from .views import (
    # page views
    DeptHeadTeacherAbsencesPageView,
    ExamEligibilityPageView,
    JustificationQueuePageView,
    ManualAttendancePageView,
    MyJustificationsPageView,
    StudentStatusPageView,
    # API views used in page-level urls.py
    DeptHeadTeacherAbsencesAPIView,
    TeacherCoursesAPIView,
    TeacherStatsAPIView,
    TeacherWeeklyTrendAPIView,
    # QR page views
    QRAttendancePageView,
    QRScanPageView,
    QRScanRedirectView,
    # Student attendance views
    StudentAbsenceDetailAPIView,
    StudentAttendanceGroupsAPIView,
    StudentAttendanceGroupView,
    StudentAttendanceLandingView,
    StudentAttendanceReadOnlyView,
    StudentAttendanceSectionsAPIView,
    StudentAttendanceSectionView,
)

app_name = "attendance"

urlpatterns = [

    # ------------------------------------------------------------------
    # Teacher: Student Attendance (read-only — no longer modifies data)
    # ------------------------------------------------------------------
    path(
        "attendance/students/",
        StudentAttendanceLandingView.as_view(),
        name="student_attendance",
    ),
    path(
        "attendance/students/<int:course_id>/sections/",
        StudentAttendanceSectionView.as_view(),
        name="student_attendance_sections",
    ),
    path(
        "attendance/students/<int:course_id>/sections/<int:section_id>/groups/",
        StudentAttendanceGroupView.as_view(),
        name="student_attendance_groups",
    ),
    path(
        # Same URL as before — now served by the read-only view
        "attendance/students/<int:course_id>/sections/<int:section_id>/groups/<int:group_id>/",
        StudentAttendanceReadOnlyView.as_view(),
        name="student_attendance_mark",   # name kept for backward-compat
    ),
    # AJAX helpers (read-only by nature — no change needed)
    path(
        "api/attendance/students/course/<int:course_id>/sections/",
        StudentAttendanceSectionsAPIView.as_view(),
        name="student_attendance_api_sections",
    ),
    path(
        "api/attendance/students/section/<int:section_id>/groups/",
        StudentAttendanceGroupsAPIView.as_view(),
        name="student_attendance_api_groups",
    ),
    # Absence detail for a student in a course (teacher view — read-only)
    path(
        "api/attendance/students/<int:student_id>/course/<int:course_id>/absence-detail/",
        StudentAbsenceDetailAPIView.as_view(),
        name="student_absence_detail",
    ),


    # ------------------------------------------------------------------
    # Teacher: QR Code Attendance
    # ------------------------------------------------------------------

    # Landing page (no session pre-selected)
    path(
        "attendance/qr/",
        QRAttendancePageView.as_view(),
        name="qr_attendance",
    ),

    # Direct link from timetable/scheduler — opens a specific session's QR
    path(
        "attendance/qr/<int:session_id>/",
        QRAttendancePageView.as_view(),
        name="qr_attendance_session",
    ),

    # ------------------------------------------------------------------
    # Teacher: Manual Attendance
    # ------------------------------------------------------------------
    path(
        "attendance/manual/<int:session_id>/",
        ManualAttendancePageView.as_view(),
        name="manual_attendance",
    ),

    # ------------------------------------------------------------------
    # Student: Scan QR Code
    # ------------------------------------------------------------------

    # Camera-based scanning page
    path(
        "attendance/scan/",
        QRScanPageView.as_view(),
        name="qr_scan",
    ),

    # Native camera entry point: QR code encodes /attendance/scan/go/?token=<token>
    path(
        "attendance/scan/go/",
        QRScanRedirectView.as_view(),
        name="qr_scan_go",
    ),

    # ------------------------------------------------------------------
    # Shared: Justifications & Status
    # ------------------------------------------------------------------

    path(
        "attendance/my-status/",
        StudentStatusPageView.as_view(),
        name="my_status",
    ),

    path(
        "attendance/justifications/",
        JustificationQueuePageView.as_view(),
        name="justification_queue",
    ),

    path(
        "attendance/courses/<int:course_id>/eligibility/",
        ExamEligibilityPageView.as_view(),
        name="exam_eligibility",
    ),

    path(
        "attendance/my-justifications/",
        MyJustificationsPageView.as_view(),
        name="my_justifications",
    ),

    # ------------------------------------------------------------------
    # Teacher stats (page-based API — used by analytics pages)
    # ------------------------------------------------------------------
    path(
        "teacher/<int:teacher_id>/stats/",
        TeacherStatsAPIView.as_view(),
        name="api_teacher_stats",
    ),
    path(
        "teacher/<int:teacher_id>/weekly-trend/",
        TeacherWeeklyTrendAPIView.as_view(),
        name="api_teacher_weekly_trend",
    ),
    path(
        "teacher/<int:teacher_id>/courses/",
        TeacherCoursesAPIView.as_view(),
        name="api_teacher_courses",
    ),

    # ------------------------------------------------------------------
    # Department Head: Teacher Absences Dashboard
    # ------------------------------------------------------------------
    path(
        "attendance/teacher-absences/",
        DeptHeadTeacherAbsencesPageView.as_view(),
        name="dept_head_teacher_absences",
    ),

]

# NOTE: The old manual attendance route has been intentionally removed:
#   /attendance/session/<session_id>/   → SessionAttendancePageView
# Attendance is now exclusively via QR code at:
#   /attendance/qr/<session_id>/        → QRAttendancePageView