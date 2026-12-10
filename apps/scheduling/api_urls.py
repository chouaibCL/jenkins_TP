# apps/scheduling/api_urls.py
#
# REST API endpoints for the scheduling app.
# Mounted at: /api/scheduling/
#
# URL design notes:
#   - Timetable creation also creates the corresponding Session (done
#     atomically in the service). The response includes both objects.
#   - Session generation is a separate action endpoint because it can
#     be called by a scheduled job (Celery beat) for a given date,
#     independently of timetable creation.
#   - Weekly query endpoints use GET with query parameters (teacher_id,
#     reference_date, etc.) — they are read-only and idempotent.
#   - today-sessions is a convenience endpoint used by the teacher
#     dashboard to populate today's session list without a date param.

from django.urls import path
from .views import (
    ClassroomDetailAPIView,
    ClassroomListCreateAPIView,
    GenerateSessionsAPIView,
    MyPatternAPIView,
    MyWeekAPIView,
    TimetableDetailAPIView,
    TimetableListCreateAPIView,
    TodaySessionsTeacherAPIView,
    WeeklyTeacherAPIView,
    WeeklyTrackAPIView,
)

urlpatterns = [

    # -------------------------------------------------------------------
    # Classrooms
    # -------------------------------------------------------------------

    # POST /api/scheduling/classrooms/
    #   Body: { name, capacity?, building?, department_id? }
    path(
        "classrooms/",
        ClassroomListCreateAPIView.as_view(),
        name="api_classroom_list_create",
    ),

    # PATCH /api/scheduling/classrooms/<pk>/
    #   Mutable: name, capacity, building, is_active, department_id
    path(
        "classrooms/<int:pk>/",
        ClassroomDetailAPIView.as_view(),
        name="api_classroom_detail",
    ),

    # -------------------------------------------------------------------
    # Timetable
    # -------------------------------------------------------------------

    # POST /api/scheduling/timetable/
    #   Body: { course_id, teacher_id, classroom_id, session_date, start_time, end_time }
    #   Creates Timetable entry + Session atomically.
    #   Returns: { timetable: {...}, session: {...} }
    path(
        "timetable/",
        TimetableListCreateAPIView.as_view(),
        name="api_timetable_list_create",
    ),

    # PATCH /api/scheduling/timetable/<pk>/
    #   Mutable: teacher_id, classroom_id, session_date, start_time, end_time.
    #   Re-runs overlap checks on any time/resource change.
    path(
        "timetable/<int:pk>/",
        TimetableDetailAPIView.as_view(),
        name="api_timetable_detail",
    ),

    # -------------------------------------------------------------------
    # Sessions
    # -------------------------------------------------------------------

    # POST /api/scheduling/sessions/generate/
    #   Body: { target_date: "YYYY-MM-DD" }
    #   Idempotent: creates Session rows for all Timetable entries on
    #   that date. Called by the Celery beat job each morning.
    path(
        "sessions/generate/",
        GenerateSessionsAPIView.as_view(),
        name="api_sessions_generate",
    ),

    # -------------------------------------------------------------------
    # Timetable query views
    # -------------------------------------------------------------------

    # GET /api/scheduling/timetable/my-week/?reference_date=<YYYY-MM-DD>
    #   The calling user's own weekly schedule, scoped by their role
    #   (teacher → teaching schedule, student → cohort/section/group).
    #   Open to any authenticated user — no target_id is accepted.
    path(
        "timetable/my-week/",
        MyWeekAPIView.as_view(),
        name="api_timetable_my_week",
    ),

    # GET /api/scheduling/timetable/my-pattern/
    #   Time-agnostic recurring weekly pattern for the calling user. Same
    #   role scoping as my-week, but with no calendar dates — one row per
    #   distinct (weekday, slot, course, cohort, room, teacher) tuple.
    path(
        "timetable/my-pattern/",
        MyPatternAPIView.as_view(),
        name="api_timetable_my_pattern",
    ),

    # GET /api/scheduling/timetable/teacher/weekly/?teacher_id=<id>&reference_date=<YYYY-MM-DD>
    #   Returns a structured weekly grid for the given teacher.
    #   reference_date defaults to today if omitted.
    path(
        "timetable/teacher/weekly/",
        WeeklyTeacherAPIView.as_view(),
        name="api_timetable_teacher_weekly",
    ),

    # GET /api/scheduling/timetable/track/weekly/
    #   Query params: department_id?, level_id?, specialty_id?, section_id?,
    #                 group_id?, reference_date?
    #   Returns the flat session list for the requested cohort and week.
    #   Cohort filters are evaluated most-specific-first (group > section >
    #   specialty > level > department).
    path(
        "timetable/track/weekly/",
        WeeklyTrackAPIView.as_view(),
        name="api_timetable_track_weekly",
    ),

    # GET /api/scheduling/sessions/today/<teacher_id>/
    #   Returns today's sessions for a teacher with computed display fields.
    #   Used by the teacher dashboard to populate the session list on load.
    path(
        "sessions/today/<int:teacher_id>/",
        TodaySessionsTeacherAPIView.as_view(),
        name="api_sessions_today_teacher",
    ),
]
