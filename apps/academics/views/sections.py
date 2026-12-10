# academics/views_sections_groups.py
#
# Lightweight read-only list endpoints for Section and Group.
# Used by teacher_tasks.html to populate the audience dropdowns.
#
#   GET /api/academics/sections/?level=<level_id>
#   GET /api/academics/groups/?course=<course_id>&session_type=TD|TP

from rest_framework import serializers
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.academics.models import Group, Section


class SectionSerializer(serializers.ModelSerializer):
    label = serializers.SerializerMethodField()

    class Meta:
        model = Section
        fields = ("id", "name", "level", "specialty", "capacity", "label")

    def get_label(self, obj):
        return str(obj)


class GroupSerializer(serializers.ModelSerializer):
    label = serializers.SerializerMethodField()
    section_name = serializers.CharField(source="section.name", read_only=True)

    class Meta:
        model = Group
        fields = ("id", "name", "section", "section_name", "capacity", "label")

    def get_label(self, obj):
        return str(obj)


class SectionListAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        level_id = request.query_params.get("level")
        if not level_id:
            return Response({"detail": "level query param is required."}, status=400)
        qs = Section.objects.filter(level_id=level_id).select_related(
            "level", "specialty"
        ).order_by("name")

        # Department Head isolation: only return sections for levels in their dept
        from apps.accounts.models import Role as _Role
        if request.user.role == _Role.DEPT_HEAD:
            try:
                dept = request.user.headed_department
                qs = qs.filter(level__department=dept)
            except Exception:
                return Response([])

        return Response(SectionSerializer(qs, many=True).data)


class GroupListAPIView(APIView):
    """
    GET /api/academics/groups/?course=<id>&session_type=TD|TP

    TD → returns the Groups (within their Section) that the requesting teacher
         is scheduled to teach for this course under TD timetable entries.
    TP → returns the Groups that the requesting teacher is scheduled to teach
         for this course under TP timetable entries.
    Both filters use Timetable.teacher so each teacher only sees their own groups.
    Falls back to level-based listing if no course given.
    """
    permission_classes = [IsAuthenticated]

    def get(self, request):
        course_id    = request.query_params.get("course")
        session_type = request.query_params.get("session_type", "").upper()
        level_id     = request.query_params.get("level")

        if course_id:
            from apps.academics.models import Course
            from apps.scheduling.models import Timetable
            try:
                course = Course.objects.select_related("level", "specialty").get(pk=course_id)
            except Course.DoesNotExist:
                return Response([], status=200)

            if session_type == "TD":
                # TD timetable entries have both section + group.
                # Return only the Groups this teacher is assigned to teach
                # for this course under TD sessions.
                group_ids = (
                    Timetable.objects
                    .filter(
                        course=course,
                        session_type="TD",
                        teacher=request.user,
                        group__isnull=False,
                    )
                    .values_list("group_id", flat=True)
                    .distinct()
                )
                qs = Group.objects.filter(id__in=group_ids).select_related(
                    "section", "section__level", "section__specialty"
                ).order_by("section__name", "name")
                data = [
                    {
                        "id": g.id,
                        "name": g.name,
                        "section": g.section_id,
                        "section_name": g.section.name,
                        "label": str(g),
                        "kind": "group",
                    }
                    for g in qs
                ]
                return Response(data)

            elif session_type == "TP":
                # Return only the Groups this teacher is assigned to teach
                # for this course under TP sessions.
                group_ids = (
                    Timetable.objects
                    .filter(
                        course=course,
                        session_type="TP",
                        teacher=request.user,
                        group__isnull=False,
                    )
                    .values_list("group_id", flat=True)
                    .distinct()
                )
                qs = Group.objects.filter(id__in=group_ids).select_related(
                    "section", "section__level", "section__specialty"
                ).order_by("section__name", "name")
                return Response(GroupSerializer(qs, many=True).data)

            else:
                level_id = course.level_id

        if not level_id:
            return Response({"detail": "course or level query param is required."}, status=400)

        qs = Group.objects.filter(section__level_id=level_id).select_related(
            "section", "section__level", "section__specialty"
        ).order_by("section__name", "name")
        return Response(GroupSerializer(qs, many=True).data)