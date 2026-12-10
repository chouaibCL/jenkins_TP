# apps/academics/api_urls.py  ← REPLACE the existing file with this
#
# REST API endpoints for the academics app.
# Mounted at: /api/academics/   (existing courses/levels/specialties)
#             /api/tasks/        (new task system — registered via router)
#
# URL map:
#   GET/POST   /api/academics/levels/
#   PATCH      /api/academics/levels/<pk>/
#   GET/POST   /api/academics/specialties/
#   PATCH      /api/academics/specialties/<pk>/
#   GET/POST   /api/academics/courses/
#   PATCH      /api/academics/courses/<pk>/
#   POST       /api/academics/courses/import/
#   GET        /api/academics/sections/?level=<id>
#   GET        /api/academics/groups/?level=<id>
#
#   GET/POST   /api/tasks/
#   GET/PATCH/DELETE /api/tasks/<id>/
#   POST       /api/tasks/<id>/publish/
#   GET        /api/tasks/<id>/marks-table/
#   POST       /api/tasks/<id>/assign-students/
#   GET        /api/tasks/<id>/completions/
#   PATCH      /api/tasks/<id>/scores/<student_id>/
#   GET        /api/tasks/student/               ← student view
#   POST       /api/tasks/<id>/read/             ← mark announcement read

from django.urls import path, include
from rest_framework.routers import DefaultRouter

from .views import (
    CourseDetailAPIView,
    CourseListCreateAPIView,
    ImportCoursesAPIView,
    LevelDetailAPIView,
    LevelListCreateAPIView,
    SpecialtyDetailAPIView,
    SpecialtyListCreateAPIView,
    TaskViewSet,
    StudentTaskListAPIView,
    MarkAnnouncementReadAPIView,
    SectionListAPIView,
    GroupListAPIView,
)
# ── Task router ───────────────────────────────────────────────────────────────
# NOTE: "student" must be listed BEFORE the router urls so that
# /api/tasks/student/ is matched before /api/tasks/{pk}/.
router = DefaultRouter()
router.register(r"", TaskViewSet, basename="task")

task_urlpatterns = [
    # Custom student endpoint — must come first
    path("student/", StudentTaskListAPIView.as_view(), name="api_student_task_list"),
    # Mark-as-read — must come before the router's <pk>/ catch-all
    path("<int:pk>/read/", MarkAnnouncementReadAPIView.as_view(), name="api_task_mark_read"),
    # Router-generated: list, create, retrieve, update, destroy + custom actions
    path("", include(router.urls)),
]

# ── Academics urlpatterns ─────────────────────────────────────────────────────
urlpatterns = [

    # Levels
    path("levels/",       LevelListCreateAPIView.as_view(),  name="api_level_list_create"),
    path("levels/<int:pk>/", LevelDetailAPIView.as_view(),   name="api_level_detail"),

    # Specialties
    path("specialties/",       SpecialtyListCreateAPIView.as_view(),  name="api_specialty_list_create"),
    path("specialties/<int:pk>/", SpecialtyDetailAPIView.as_view(),   name="api_specialty_detail"),

    # Courses
    path("courses/",           CourseListCreateAPIView.as_view(), name="api_course_list_create"),
    path("courses/import/",    ImportCoursesAPIView.as_view(),    name="api_course_import"),
    path("courses/<int:pk>/",  CourseDetailAPIView.as_view(),     name="api_course_detail"),

    # Sections & Groups (used by teacher_tasks.html audience dropdowns)
    path("sections/", SectionListAPIView.as_view(), name="api_section_list"),
    path("groups/",   GroupListAPIView.as_view(),   name="api_group_list"),
]

# ── config/urls.py additions needed ──────────────────────────────────────────
# Add this line to config/urls.py alongside the other api/ includes:
#
#   path("api/tasks/", include(("apps.academics.api_urls_tasks", "tasks"))),
#
# Where api_urls_tasks.py contains:
#
#   from django.urls import path, include
#   from .api_urls import task_urlpatterns
#   urlpatterns = task_urlpatterns
#
# OR — simpler — just add directly in config/urls.py:
#
#   from apps.academics.api_urls import task_urlpatterns
#   urlpatterns += [ path("api/tasks/", include(task_urlpatterns)) ]
