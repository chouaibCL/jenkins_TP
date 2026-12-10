# apps/academics/urls.py
#
# Template-rendered pages for the academics app.
# All views here return HTML responses.

from django.urls import path
# apps/academics/urls.py
from django.urls import path
from .views import (
    CoursesListPageView,
    TeacherTasksPageView,
    StudentTasksPageView,
)

app_name = "academics"

urlpatterns = [
    path("courses/", CoursesListPageView.as_view(), name="courses_list"),
    path("tasks/", TeacherTasksPageView.as_view(), name="teacher_tasks"),
    path("my-tasks/", StudentTasksPageView.as_view(), name="student_tasks"),
]
app_name = "academics"

urlpatterns = [
    # Course catalogue — accessible to ADMIN, DEPT_HEAD.
    # Template: templates/academics/courses_list.html
    path(
        "courses/",
        CoursesListPageView.as_view(),
        name="courses_list",
    ),

    # Tasks & Marks — teacher view
    # Template: templates/academics/teacher_tasks.html
    path(
        "tasks/",
        TeacherTasksPageView.as_view(),
        name="teacher_tasks",
    ),

    # My Tasks — student view
    # Template: templates/academics/student_tasks.html
    path(
        "my-tasks/",
        StudentTasksPageView.as_view(),
        name="student_tasks",
    ),
]
