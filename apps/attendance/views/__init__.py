# apps/attendance/views/__init__.py

from .api import (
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
    TeacherWeeklyTrendAPIView,
)

from .pages import (
    DeptHeadTeacherAbsencesPageView,
    ExamEligibilityPageView,
    JustificationQueuePageView,
    ManualAttendancePageView,
    MyJustificationsPageView,
    SessionAttendancePageView,
    StudentJustificationsPageView,
    StudentStatusPageView,
    TeacherJustificationsPageView,
)

from .qr import (
    QRAttendancePageView,
    QRGenerateAPIView,
    QRLiveStatsAPIView,
    QRScanAPIView,
    QRScanPageView,
    QRScanRedirectView,
    TeacherWeekSessionsAPIView,
)

from .student import (
    StudentAbsenceDetailAPIView,
    StudentAttendanceGroupsAPIView,
    StudentAttendanceGroupView,
    StudentAttendanceLandingView,
    StudentAttendanceReadOnlyView,
    StudentAttendanceSectionsAPIView,
    StudentAttendanceSectionView,
)