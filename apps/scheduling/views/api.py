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
