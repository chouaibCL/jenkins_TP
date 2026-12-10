# apps/scheduling/views/__init__.py
from .api import (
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
from .pages import (
    MyWeekPageView,
    TeacherWeekPageView,
    TrackWeekPageView,
)
from .ajax import (
    
    api_levels_for_dept,
    api_sections_for_specialty,
    
    api_specialties_for_level,
    api_teachers_for_dept,
)

__all__ = [
    "ClassroomDetailAPIView",
    "ClassroomListCreateAPIView",
    "GenerateSessionsAPIView",
    "MyPatternAPIView",
    "MyWeekAPIView",
    "TimetableDetailAPIView",
    "TimetableListCreateAPIView",
    "TodaySessionsTeacherAPIView",
    "WeeklyTeacherAPIView",
    "WeeklyTrackAPIView",
    "MyWeekPageView",
    "TeacherWeekPageView",
    "TrackWeekPageView",
    "api_groups_for_section",
    "api_levels_for_dept",
    "api_sections_for_specialty",
    "api_sections_for_year",
    "api_specialties_for_level",
    "api_teachers_for_dept",
]