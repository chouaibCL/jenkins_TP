# academics/views.py


# ---------------------------------------------------------------------------
# Department Head isolation helper
# ---------------------------------------------------------------------------

def _get_dept_head_dept(user):
    """
    Returns the Department object for a DEPT_HEAD user, or None.
    headed_department is a reverse OneToOne — access directly, catch if unset.
    """
    from apps.accounts.models import Role as _Role
    if getattr(user, 'role', None) == _Role.DEPT_HEAD:
        try:
            return user.headed_department
        except Exception:
            return None
    return None


from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status
from django.shortcuts import get_object_or_404
from django.core.exceptions import ValidationError
from django.contrib.auth.mixins import LoginRequiredMixin
from django.views.generic import TemplateView

from apps.academics import services
from apps.academics.models import Level, Specialty, Course
from apps.accounts.models import Department, CustomUser

from apps.academics.serializers import (
    LevelSerializer, CreateLevelSerializer, UpdateLevelSerializer,
    SpecialtySerializer, CreateSpecialtySerializer, UpdateSpecialtySerializer,
    CourseSerializer, CreateCourseSerializer, UpdateCourseSerializer,
    ImportCoursesSerializer
)


# ---------------------------------------------------------------------------
# Level Views
# ---------------------------------------------------------------------------

class LevelListCreateAPIView(APIView):
    def post(self, request):
        serializer = CreateLevelSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        try:
            dept = get_object_or_404(Department, pk=serializer.validated_data["department_id"])
            level = services.create_level(
                department=dept,
                code=serializer.validated_data["code"],
                cycle=serializer.validated_data["cycle"],
                order=serializer.validated_data["order"],
                has_specialties=serializer.validated_data.get("has_specialties", False),
            )
            return Response(LevelSerializer(level).data, status=status.HTTP_201_CREATED)
        except ValidationError as e:
            return Response(e.message_dict, status=400)


class LevelDetailAPIView(APIView):
    def patch(self, request, pk):
        serializer = UpdateLevelSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        try:
            level = get_object_or_404(Level, pk=pk)
            level = services.update_level(
                level,
                has_specialties=serializer.validated_data.get("has_specialties"),
                order=serializer.validated_data.get("order"),
            )
            return Response(LevelSerializer(level).data)
        except ValidationError as e:
            return Response(e.message_dict, status=400)


# ---------------------------------------------------------------------------
# Specialty Views
# ---------------------------------------------------------------------------

class SpecialtyListCreateAPIView(APIView):
    def post(self, request):
        serializer = CreateSpecialtySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        try:
            dept = get_object_or_404(Department, pk=serializer.validated_data["department_id"])
            specialty = services.create_specialty(
                department=dept,
                name=serializer.validated_data["name"],
                level_pks=serializer.validated_data["level_pks"],
            )
            return Response(SpecialtySerializer(specialty).data, status=201)
        except ValidationError as e:
            return Response(e.message_dict, status=400)


class SpecialtyDetailAPIView(APIView):
    def patch(self, request, pk):
        serializer = UpdateSpecialtySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        try:
            specialty = get_object_or_404(Specialty, pk=pk)
            specialty = services.update_specialty(
                specialty,
                name=serializer.validated_data.get("name"),
                level_pks=serializer.validated_data.get("level_pks"),
            )
            return Response(SpecialtySerializer(specialty).data)
        except ValidationError as e:
            return Response(e.message_dict, status=400)


# ---------------------------------------------------------------------------
# Course Views
# ---------------------------------------------------------------------------

class CourseListCreateAPIView(APIView):
    def get(self, request):
        from django.core.paginator import Paginator
        from django.db.models import Q

        qs = Course.objects.select_related(
            "teacher",
            "specialty", "specialty__department",
            "level", "level__department",
        ).order_by("semester", "name")

        # mine=true -> courses the teacher owns OR teaches sessions for (TD/TP)
        mine = request.query_params.get("mine", "").lower()
        if mine == "true":
            from apps.scheduling.models import Timetable
            timetable_course_ids = (
                Timetable.objects
                .filter(teacher=request.user)
                .values_list("course_id", flat=True)
                .distinct()
            )
            qs = qs.filter(
                Q(teacher=request.user) | Q(pk__in=timetable_course_ids)
            ).distinct()

        search = request.query_params.get("search", "").strip()
        department_id = request.query_params.get("department")

        # Department Head isolation: always restrict to their own department
        dept_head_dept = _get_dept_head_dept(request.user)
        if dept_head_dept is not None:
            department_id = str(dept_head_dept.pk)
        level_id = request.query_params.get("level")
        specialty_id = request.query_params.get("specialty")
        semester = request.query_params.get("semester")
        has_td = request.query_params.get("has_td")
        has_tp = request.query_params.get("has_tp")

        if search:
            qs = qs.filter(
                Q(name__icontains=search) |
                Q(teacher__first_name__icontains=search) |
                Q(teacher__last_name__icontains=search)
            )

        if department_id:
            qs = qs.filter(level__department_id=department_id)

        if level_id:
            qs = qs.filter(level_id=level_id)

        if specialty_id:
            qs = qs.filter(specialty_id=specialty_id)

        if semester:
            qs = qs.filter(semester=semester)
        if has_td == "true":
            qs = qs.filter(has_td=True)
        if has_tp == "true":
            qs = qs.filter(has_tp=True)

        page = int(request.query_params.get("page", 1))
        per_page = int(request.query_params.get("per_page", 20))
        paginator = Paginator(qs, per_page)
        page_obj = paginator.get_page(page)

        return Response({
            "results": CourseSerializer(page_obj.object_list, many=True).data,
            "count": paginator.count,
            "total_pages": paginator.num_pages,
            "current_page": page_obj.number,
        })

    def post(self, request):
        serializer = CreateCourseSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        try:
            teacher = get_object_or_404(CustomUser, pk=serializer.validated_data["teacher_id"])
            specialty = None
            level = None

            if serializer.validated_data.get("specialty_id"):
                specialty = get_object_or_404(Specialty, pk=serializer.validated_data["specialty_id"])
            if serializer.validated_data.get("level_id"):
                level = get_object_or_404(Level, pk=serializer.validated_data["level_id"])

            course = services.create_course(
                name=serializer.validated_data["name"],
                teacher=teacher,
                semester=serializer.validated_data["semester"],
                specialty=specialty,
                level=level,
                credits=serializer.validated_data.get("credits", 3),
            )
            has_td = serializer.validated_data.get("has_td", False)
            has_tp = serializer.validated_data.get("has_tp", False)
            if has_td != course.has_td or has_tp != course.has_tp:
                Course.objects.filter(pk=course.pk).update(has_td=has_td, has_tp=has_tp)
                course.has_td = has_td
                course.has_tp = has_tp
            return Response(CourseSerializer(course).data, status=201)
        except ValidationError as e:
            return Response(e.message_dict, status=400)


class CourseDetailAPIView(APIView):
    def patch(self, request, pk):
        serializer = UpdateCourseSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        try:
            course = get_object_or_404(Course, pk=pk)

            teacher = None
            if serializer.validated_data.get("teacher_id"):
                teacher = get_object_or_404(CustomUser, pk=serializer.validated_data["teacher_id"])

            course = services.update_course(
                course,
                name=serializer.validated_data.get("name"),
                teacher=teacher,
                semester=serializer.validated_data.get("semester"),
                credits=serializer.validated_data.get("credits"),
            )
            update_kwargs = {}
            if "has_td" in serializer.validated_data:
                update_kwargs["has_td"] = serializer.validated_data["has_td"]
            if "has_tp" in serializer.validated_data:
                update_kwargs["has_tp"] = serializer.validated_data["has_tp"]
            if update_kwargs:
                Course.objects.filter(pk=course.pk).update(**update_kwargs)
                for k, v in update_kwargs.items():
                    setattr(course, k, v)
            return Response(CourseSerializer(course).data)
        except ValidationError as e:
            return Response(e.message_dict, status=400)


# ---------------------------------------------------------------------------
# Import View
# ---------------------------------------------------------------------------

class ImportCoursesAPIView(APIView):
    def post(self, request):
        serializer = ImportCoursesSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        result = services.import_courses_from_rows(serializer.validated_data["rows"])
        return Response(result)


class TeachersByDepartmentAPIView(APIView):
    def get(self, request):
        department_id = request.query_params.get("department_id")
        from apps.accounts.models import CustomUser, TeacherProfile
        qs = CustomUser.objects.filter(role="TEACHER").order_by("first_name", "last_name")
        # Department Head isolation: always scope to their own department
        dept_head_dept = _get_dept_head_dept(request.user)
        if dept_head_dept is not None:
            department_id = str(dept_head_dept.pk)
        if department_id:
            teacher_ids = TeacherProfile.objects.filter(
                department_id=department_id
            ).values_list("user_id", flat=True)
            qs = qs.filter(pk__in=teacher_ids)
        data = [{"id": u.pk, "name": u.get_full_name() or u.username} for u in qs]
        return Response(data)


class CoursesListPageView(LoginRequiredMixin, TemplateView):
    template_name = "academics/courses_list.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        from apps.accounts.models import Department, CustomUser, TeacherProfile
        user = self.request.user
        dept_head_dept = _get_dept_head_dept(user)
        if dept_head_dept is not None:
            context["departments"] = Department.objects.filter(pk=dept_head_dept.pk)
            teacher_ids = TeacherProfile.objects.filter(
                department=dept_head_dept
            ).values_list("user_id", flat=True)
            context["teachers"] = CustomUser.objects.filter(
                pk__in=teacher_ids, role="TEACHER"
            ).order_by("first_name", "last_name")
            context["specialties"] = Specialty.objects.filter(
                department=dept_head_dept
            ).select_related("department").prefetch_related("levels").order_by("name")
            context["levels"] = Level.objects.filter(
                department=dept_head_dept
            ).select_related("department").order_by("order")
            context["dept_head_department_id"] = dept_head_dept.pk
        else:
            context["departments"] = Department.objects.order_by("name")
            context["teachers"] = CustomUser.objects.filter(role="TEACHER").order_by("first_name", "last_name")
            context["specialties"] = Specialty.objects.select_related("department").prefetch_related("levels").order_by("name")
            context["levels"] = Level.objects.select_related("department").order_by("department", "order")
        return context
