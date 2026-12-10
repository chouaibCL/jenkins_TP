# apps/scheduling/urls.py
#
# Template-rendered pages for the scheduling app.
# All views here return HTML responses.

from django.urls import path
from .views import (
    MyWeekPageView,
    TeacherWeekPageView,
    TrackWeekPageView,
    api_levels_for_dept,
    api_sections_for_specialty,
    api_specialties_for_level,
    api_teachers_for_dept,
)

app_name = "scheduling"

urlpatterns = [
    path("schedule/my/",                   MyWeekPageView.as_view(),      name="my_week"),
    path("schedule/teacher/<int:teacher_id>/", TeacherWeekPageView.as_view(), name="teacher_week"),
    path("schedule/track/",                TrackWeekPageView.as_view(),   name="track_week"),
    path("api/levels/",                    api_levels_for_dept,           name="api_levels"),
    path("api/specialties/",               api_specialties_for_level,     name="api_specialties"),
    path("api/sections-by-specialty/",     api_sections_for_specialty,    name="api_sections_specialty"),
    path("api/teachers/",                  api_teachers_for_dept,         name="api_teachers"),
]