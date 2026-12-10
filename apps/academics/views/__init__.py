# apps/academics/views/__init__.py
#
# Re-exports every public symbol so that existing imports like
#   from apps.academics.views import CoursesListPageView
# continue to work without modification anywhere in the codebase.

from .courses import (
    CoursesListPageView,
    CourseDetailAPIView,
    CourseListCreateAPIView,
    ImportCoursesAPIView,
    LevelDetailAPIView,
    LevelListCreateAPIView,
    SpecialtyDetailAPIView,
    SpecialtyListCreateAPIView,
    TeachersByDepartmentAPIView,
)
from apps.academics.views.tasks import TaskViewSet
from .tasks_student import (
    MarkAnnouncementReadAPIView,
    StudentTaskListAPIView,
)
from .tasks_pages import (
    StudentTasksPageView,
    TeacherTasksPageView,
)
from .sections import (
    GroupListAPIView,
    SectionListAPIView,
)

__all__ = [
    "CoursesListPageView",
    "CourseDetailAPIView",
    "CourseListCreateAPIView",
    "ImportCoursesAPIView",
    "LevelDetailAPIView",
    "LevelListCreateAPIView",
    "SpecialtyDetailAPIView",
    "SpecialtyListCreateAPIView",
    "TeachersByDepartmentAPIView",
    "TaskViewSet",
    "MarkAnnouncementReadAPIView",
    "StudentTaskListAPIView",
    "StudentTasksPageView",
    "TeacherTasksPageView",
    "GroupListAPIView",
    "SectionListAPIView",
]