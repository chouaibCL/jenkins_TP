
# ---------------------------------------------------------------------------
# New cascading AJAX helpers for the track_week timetable page
# ---------------------------------------------------------------------------

from django.http import JsonResponse

from apps.academics.models import Section
from apps.accounts.models import CustomUser

from django.http import JsonResponse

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
         