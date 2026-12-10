# scheduling/views.py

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

from . import services
from .models import Classroom, Session, Timetable
from .serializers import (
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



# ---------------------------------------------------------------------------
# Department Head isolation helper
# ---------------------------------------------------------------------------

def _get_dept_head_dept_id(user):
    """
    Returns the PK (int) of the dept head's department, or None.
    headed_department is a reverse OneToOne — not a Manager.
    """
    from apps.accounts.models import Role as _Role
    if getattr(user, 'role', None) == _Role.DEPT_HEAD:
        try:
            return user.headed_department.pk
        except Exception:
            return None
    return None


# ---------------------------------------------------------------------------
# Classroom Views
# ---------------------------------------------------------------------------

class ClassroomListCreateAPIView(BaseServiceAPIView):
    permission_classes = [IsAdminOrDeptHead]

    def post(self, request):
        serializer = CreateClassroomSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        department = None
        if data.get("department_id"):
            department = get_object_or_404(Department, pk=data["department_id"])

        classroom = services.create_classroom(
            name=data["name"],
            capacity=data.get("capacity", 30),
            building=data.get("building", ""),
            department=department,
        )
        return Response(ClassroomSerializer(classroom).data, status=201)


class ClassroomDetailAPIView(BaseServiceAPIView):
    permission_classes = [IsAdminOrDeptHead]

    def patch(self, request, pk):
        serializer = UpdateClassroomSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        classroom = get_object_or_404(Classroom, pk=pk)
        data = serializer.validated_data

        department = None
        if "department_id" in data:
            department = (
                get_object_or_404(Department, pk=data["department_id"])
                if data["department_id"] else None
            )

        classroom = services.update_classroom(
            classroom=classroom,
            name=data.get("name"),
            capacity=data.get("capacity"),
            building=data.get("building"),
            is_active=data.get("is_active"),
            department=department,
        )
        return Response(ClassroomSerializer(classroom).data)


# ---------------------------------------------------------------------------
# Timetable Views
# ---------------------------------------------------------------------------

class TimetableListCreateAPIView(BaseServiceAPIView):
    permission_classes = [IsStaff]

    def post(self, request):
        serializer = CreateTimetableSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        course    = get_object_or_404(Course, pk=data["course_id"])
        teacher   = get_object_or_404(CustomUser, pk=data["teacher_id"])
        classroom = get_object_or_404(Classroom, pk=data["classroom_id"])
        section = (
            get_object_or_404(Section, pk=data["section_id"])
            if data.get("section_id") else None
        )
        group = (
            get_object_or_404(Group, pk=data["group_id"])
            if data.get("group_id") else None
        )

        timetable, session, _ = services.create_timetable_entry(
            course=course,
            teacher=teacher,
            classroom=classroom,
            session_date=data["session_date"],
            start_time=data["start_time"],
            end_time=data["end_time"],
            session_type=data.get("session_type", "COURS"),
            section=section,
            group=group,
        )
        return Response({
            "timetable": TimetableSerializer(timetable).data,
            "session":   SessionSerializer(session).data,
        }, status=201)


class TimetableDetailAPIView(BaseServiceAPIView):
    permission_classes = [IsStaff]

    def patch(self, request, pk):
        serializer = UpdateTimetableSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        timetable = get_object_or_404(Timetable, pk=pk)
        data = serializer.validated_data

        teacher = (
            get_object_or_404(CustomUser, pk=data["teacher_id"])
            if data.get("teacher_id") else None
        )
        classroom = (
            get_object_or_404(Classroom, pk=data["classroom_id"])
            if data.get("classroom_id") else None
        )

        section = None
        clear_section = False
        if "section_id" in data:
            if data["section_id"]:
                section = get_object_or_404(Section, pk=data["section_id"])
            else:
                clear_section = True

        group = None
        clear_group = False
        if "group_id" in data:
            if data["group_id"]:
                group = get_object_or_404(Group, pk=data["group_id"])
            else:
                clear_group = True

        timetable = services.update_timetable_entry(
            timetable,
            teacher=teacher,
            classroom=classroom,
            session_date=data.get("session_date"),
            start_time=data.get("start_time"),
            end_time=data.get("end_time"),
            session_type=data.get("session_type"),
            section=section,
            group=group,
            clear_section=clear_section,
            clear_group=clear_group,
        )
        return Response(TimetableSerializer(timetable).data)


# ---------------------------------------------------------------------------
# Session Generation Views
# ---------------------------------------------------------------------------

class GenerateSessionsAPIView(BaseServiceAPIView):
    permission_classes = [IsAdmin]

    def post(self, request):
        serializer = GenerateSessionsSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        result = services.generate_sessions_for_date(
            serializer.validated_data["target_date"]
        )
        return Response(result)


# ---------------------------------------------------------------------------
# Query Views — flat session-list shape
# ---------------------------------------------------------------------------

class MyWeekAPIView(BaseServiceAPIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        ref_param = request.query_params.get("reference_date")
        ref_date = None
        if ref_param:
            from datetime import date
            try:
                ref_date = date.fromisoformat(ref_param)
            except ValueError:
                ref_date = None
        return Response(services.get_my_weekly_timetable(
            user=request.user,
            reference_date=ref_date,
        ))


class MyPatternAPIView(BaseServiceAPIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        return Response(services.get_weekly_pattern_for_user(request.user))


class WeeklyTeacherAPIView(BaseServiceAPIView):
    permission_classes = [IsTeachingStaff]

    def get(self, request):
        serializer = WeeklyTeacherSerializer(data=request.query_params)
        serializer.is_valid(raise_exception=True)
        teacher = get_object_or_404(
            CustomUser, pk=serializer.validated_data["teacher_id"]
        )
        return Response(services.get_weekly_timetable_for_teacher(
            teacher=teacher,
            reference_date=serializer.validated_data.get("reference_date"),
        ))


class WeeklyTrackAPIView(BaseServiceAPIView):
    permission_classes = [IsTeachingStaff]

    def get(self, request):
        serializer = WeeklyTrackSerializer(data=request.query_params)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        # Department Head isolation: always use their own department
        from apps.accounts.models import Role as _Role
        if request.user.role == _Role.DEPT_HEAD:
            try:
                department = request.user.headed_department
            except Exception:
                department = None
        else:
            department = (
                get_object_or_404(Department, pk=data["department_id"])
                if data.get("department_id") else None
            )
        level = (
            get_object_or_404(Level, pk=data["level_id"])
            if data.get("level_id") else None
        )
        specialty = (
            get_object_or_404(Specialty, pk=data["specialty_id"])
            if data.get("specialty_id") else None
        )
        section = (
            get_object_or_404(Section, pk=data["section_id"])
            if data.get("section_id") else None
        )
        group = (
            get_object_or_404(Group, pk=data["group_id"])
            if data.get("group_id") else None
        )

        return Response(services.get_weekly_timetable_for_track(
            department=department,
            level=level,
            specialty=specialty,
            section=section,
            group=group,
            reference_date=data.get("reference_date"),
        ))


class TodaySessionsTeacherAPIView(BaseServiceAPIView):
    permission_classes = [IsTeacher | IsAdmin]

    def get(self, request, teacher_id):
        teacher = get_object_or_404(CustomUser, pk=teacher_id)
        result = services.get_today_sessions_for_teacher(teacher)
        for item in result:
            if "session" in item:
                item["session"] = SessionSerializer(item["session"]).data
        return Response(result)


# ---------------------------------------------------------------------------
# Page Views
# ---------------------------------------------------------------------------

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

# ---------------------------------------------------------------------------
# AJAX / API endpoints for cascading dropdowns
# ---------------------------------------------------------------------------

@require_GET
@login_required
def api_sections_for_year(request):
    """
    GET /schedule/api/sections/?level_id=<id>
    Returns JSON list of sections belonging to a level.
    """
    level_id = request.GET.get("level_id")
    if not level_id:
        return JsonResponse({"sections": []})

    sections = (
        Section.objects.filter(level_id=level_id)
        .order_by("name")
        .values("id", "name")
    )
    return JsonResponse({"sections": list(sections)})


@require_GET
def api_groups_for_section(request):
    """
    GET /schedule/api/groups/?section_id=<id>
    Returns JSON list of groups belonging to a section.
    """
    section_id = request.GET.get("section_id")
    if not section_id:
        return JsonResponse({"groups": []})

    groups = (
        Group.objects.filter(section_id=section_id)
        .order_by("name")
        .values("id", "name")
    )
    return JsonResponse({"groups": list(groups)})


# ---------------------------------------------------------------------------
# New cascading AJAX helpers for the track_week timetable page
# ---------------------------------------------------------------------------

@require_GET
@login_required
def api_levels_for_dept(request):
    """
    GET /schedule/api/levels/?dept_id=<id>
    Returns levels (and whether they have specialties) for the department.
    Dept heads are restricted to their own department.
    """
    dept_id = request.GET.get("dept_id")
    # Department Head isolation: force to their own dept
    forced_dept_id = _get_dept_head_dept_id(request.user)
    if forced_dept_id is not None:
        dept_id = str(forced_dept_id)
    if not dept_id:
        return JsonResponse({"levels": []})

    qs = (
        Level.objects
        .filter(department_id=dept_id)
        .order_by("order")
        .values("id", "code", "has_specialties")
    )
    return JsonResponse({"levels": list(qs)})


@require_GET
@login_required
def api_specialties_for_level(request):
    """
    GET /schedule/api/specialties/?level_id=<id>
    Returns specialties linked to that level (only when has_specialties=True).
    """
    level_id = request.GET.get("level_id")
    if not level_id:
        return JsonResponse({"specialties": []})

    from apps.academics.models import Specialty
    qs = (
        Specialty.objects
        .filter(levels__id=level_id)
        .order_by("name")
        .values("id", "name")
    )
    return JsonResponse({"specialties": list(qs)})


@require_GET
@login_required
def api_sections_for_specialty(request):
    """
    GET /schedule/api/sections-by-specialty/?specialty_id=<id>
    Returns sections whose specialty matches.
    """
    specialty_id = request.GET.get("specialty_id")
    if not specialty_id:
        return JsonResponse({"sections": []})

    qs = (
        Section.objects
        .filter(specialty_id=specialty_id)
        .order_by("name")
        .values("id", "name")
    )
    return JsonResponse({"sections": list(qs)})


@require_GET
@login_required
def api_teachers_for_dept(request):
    """
    GET /schedule/api/teachers/?dept_id=<id>
    Returns teachers belonging to the department.
    Dept heads are restricted to their own department.
    """
    from apps.accounts.models import TeacherProfile
    dept_id = request.GET.get("dept_id")
    # Department Head isolation: force to their own dept
    forced_dept_id = _get_dept_head_dept_id(request.user)
    if forced_dept_id is not None:
        dept_id = str(forced_dept_id)
    if not dept_id:
        return JsonResponse({"teachers": []})

    teacher_ids = (
        TeacherProfile.objects
        .filter(department_id=dept_id)
        .values_list("user_id", flat=True)
    )
    qs = (
        CustomUser.objects
        .filter(pk__in=teacher_ids, role="TEACHER")
        .order_by("last_name", "first_name")
    )
    teachers = [
        {"id": t.pk, "name": t.get_full_name() or t.username}
        for t in qs
    ]
    return JsonResponse({"teachers": teachers})
         