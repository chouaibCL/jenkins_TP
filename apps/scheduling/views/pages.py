from django.contrib.auth.mixins import LoginRequiredMixin
from django.shortcuts import get_object_or_404
from django.views.generic import TemplateView
from rest_framework.response import Response
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.views.decorators.http import require_GET
 
from apps.academics.models import Group, Section, Level
from apps.scheduling.models import Timetable
from apps.accounts.models import CustomUser, Department
from rest_framework.permissions import IsAuthenticated

from apps.accounts.permissions import (
    IsAdmin,
    IsAdminOrDeptHead,
    IsStaff,
    IsTeacher,
    IsTeachingStaff,
)
from apps.academics.models import Course, Group, Level, Section, Specialty
from apps.common.views import BaseServiceAPIView

from apps.scheduling import services
from apps.scheduling.models import Classroom, Session, Timetable
from apps.scheduling.serializers import (
    ClassroomSerializer,
    CreateClassroomSerializer,
    CreateTimetableSerializer,
    GenerateSessionsSerializer,
    SessionSerializer,
    TimetableSerializer,
    UpdateClassroomSerializer,
    UpdateTimetableSerializer,
    WeeklyTeacherSerializer,
    WeeklyTrackSerializer,
)



class MyWeekPageView(LoginRequiredMixin, TemplateView):
    template_name = "scheduling/week_grid.html"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["data_url"] = "/api/scheduling/timetable/my-week/"
        ctx["pattern_url"] = "/api/scheduling/timetable/my-pattern/"
        ctx["page_title"] = "My schedule"
        ctx["page_subtitle"] = "Academic week — Sunday to Thursday plus Saturday (Friday off)."
        return ctx


class TeacherWeekPageView(LoginRequiredMixin, TemplateView):
    template_name = "scheduling/week_grid.html"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        teacher_id = self.kwargs["teacher_id"]
        ctx["teacher_id"] = teacher_id
        ctx["data_url"] = (
            f"/api/scheduling/timetable/teacher/weekly/?teacher_id={teacher_id}"
        )
        ctx["page_title"] = "Teacher schedule"
        ctx["page_subtitle"] = "Academic week — Sunday to Thursday plus Saturday (Friday off)."
        return ctx


class TrackWeekPageView(LoginRequiredMixin, TemplateView):
    """
    Timetable page for staff.

    Context injected into the template so the Alpine component can populate
    its filter dropdowns entirely from the server-rendered data — no extra
    API round-trip needed on initial load.

    Role-based context:
      ADMIN       → departments + teachers + levels + specialties + sections
      DEPT_HEAD   → their own department's teachers + levels + specialties + sections
      TEACHER → same as DEPT_HEAD but scoped to their department
    """
    template_name = "scheduling/track_week.html"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        user = self.request.user

        from apps.accounts.models import TeacherProfile

        is_admin = user.role in ("ADMIN",) or user.is_superuser

        # ── Determine the department scope ──────────────────────────────
        if is_admin:
            departments = Department.objects.order_by("name")
            # Admin starts with no department filter; levels/specialties/etc.
            # are loaded dynamically via JS when a dept is selected.
            scoped_dept_ids = list(departments.values_list("id", flat=True))
        else:
            # Dept Head / Section Head / Teacher — scoped to their department.
            # hasattr() always returns True for reverse OneToOne accessors; we
            # must try/except the actual attribute access instead.
            dept = None
            try:
                dept = user.headed_department  # Department object (DEPT_HEAD)
            except Exception:
                pass
            if dept is None:
                try:
                    dept = user.teacher_profile.department  # TEACHER
                except Exception:
                    pass

            if dept is None:
                try:
                    dept = user.student_profile.department  # STUDENT fallback
                except Exception:
                    pass
            departments = Department.objects.filter(pk=dept.pk) if dept else Department.objects.none()
            scoped_dept_ids = [dept.pk] if dept else []

        # ── Levels ──────────────────────────────────────────────────────
        levels = (
            Level.objects
            .filter(department_id__in=scoped_dept_ids)
            .select_related("department")
            .order_by("department__name", "order")
        )

        # ── Specialties ─────────────────────────────────────────────────
        specialties = (
            Specialty.objects
            .filter(department_id__in=scoped_dept_ids)
            .select_related("department")
            .prefetch_related("levels")
            .order_by("name")
        )

        # ── Sections ────────────────────────────────────────────────────
        # All sections whose level or specialty is in scope.
        sections = (
            Section.objects
            .filter(
                level__department_id__in=scoped_dept_ids
            )
            .select_related("level", "specialty")
            .order_by("level__code", "name")
            | Section.objects
            .filter(
                specialty__department_id__in=scoped_dept_ids
            )
            .select_related("level", "specialty")
            .order_by("specialty__name", "name")
        ).distinct().order_by("level__code", "specialty__name", "name")

        # ── Teachers ────────────────────────────────────────────────────
        teacher_ids = (
            TeacherProfile.objects
            .filter(department_id__in=scoped_dept_ids)
            .values_list("user_id", flat=True)
        )
        teachers = (
            CustomUser.objects
            .filter(pk__in=teacher_ids, role="TEACHER")
            .order_by("last_name", "first_name")
        )

        # ── Groups ──────────────────────────────────────────────────────
        from apps.academics.models import Group as AcademicGroup
        section_ids = list(sections.values_list("id", flat=True))
        groups = (
            AcademicGroup.objects
            .filter(section_id__in=section_ids)
            .select_related("section")
            .order_by("section__name", "name")
        )

        ctx.update({
            "is_admin":    is_admin,
            "departments": departments,
            "levels":      levels,
            "specialties": specialties,
            "sections":    sections,
            "groups":      groups,
            "teachers":    teachers,
            "page_title":   "Timetable",
            "page_subtitle": "Department timetable — filter by class or teacher.",
        })
        return ctx
