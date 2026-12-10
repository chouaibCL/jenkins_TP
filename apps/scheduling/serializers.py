# scheduling/serializers.py

from rest_framework import serializers
from .models import Classroom, Session, SessionType, Timetable


# ---------------------------------------------------------------------------
# Classroom
# ---------------------------------------------------------------------------

class ClassroomSerializer(serializers.ModelSerializer):
    class Meta:
        model = Classroom
        fields = "__all__"


class CreateClassroomSerializer(serializers.Serializer):
    name = serializers.CharField()
    capacity = serializers.IntegerField(default=30)
    building = serializers.CharField(required=False, allow_blank=True)
    department_id = serializers.IntegerField(required=False, allow_null=True)


class UpdateClassroomSerializer(serializers.Serializer):
    name = serializers.CharField(required=False)
    capacity = serializers.IntegerField(required=False)
    building = serializers.CharField(required=False, allow_blank=True)
    is_active = serializers.BooleanField(required=False)
    department_id = serializers.IntegerField(required=False, allow_null=True)


# ---------------------------------------------------------------------------
# Timetable
# ---------------------------------------------------------------------------

class TimetableSerializer(serializers.ModelSerializer):
    class Meta:
        model = Timetable
        fields = "__all__"


class CreateTimetableSerializer(serializers.Serializer):
    course_id    = serializers.IntegerField()
    teacher_id   = serializers.IntegerField()
    classroom_id = serializers.IntegerField()
    session_date = serializers.DateField()
    start_time   = serializers.TimeField()
    end_time     = serializers.TimeField()
    session_type = serializers.ChoiceField(
        choices=SessionType.choices,
        default=SessionType.COURS,
    )
    section_id   = serializers.IntegerField(required=False, allow_null=True)
    group_id     = serializers.IntegerField(required=False, allow_null=True)


class UpdateTimetableSerializer(serializers.Serializer):
    teacher_id   = serializers.IntegerField(required=False)
    classroom_id = serializers.IntegerField(required=False)
    session_date = serializers.DateField(required=False)
    start_time   = serializers.TimeField(required=False)
    end_time     = serializers.TimeField(required=False)
    session_type = serializers.ChoiceField(
        choices=SessionType.choices,
        required=False,
    )
    section_id   = serializers.IntegerField(required=False, allow_null=True)
    group_id     = serializers.IntegerField(required=False, allow_null=True)


# ---------------------------------------------------------------------------
# Session
# ---------------------------------------------------------------------------

class SessionSerializer(serializers.ModelSerializer):
    class Meta:
        model = Session
        fields = "__all__"


# ---------------------------------------------------------------------------
# Utility Serializers
# ---------------------------------------------------------------------------

class GenerateSessionsSerializer(serializers.Serializer):
    target_date = serializers.DateField()


class WeeklyTeacherSerializer(serializers.Serializer):
    teacher_id = serializers.IntegerField()
    reference_date = serializers.DateField(required=False)


class WeeklyTrackSerializer(serializers.Serializer):
    department_id = serializers.IntegerField(required=False, allow_null=True)
    level_id      = serializers.IntegerField(required=False, allow_null=True)
    specialty_id  = serializers.IntegerField(required=False, allow_null=True)
    section_id    = serializers.IntegerField(required=False, allow_null=True)
    group_id      = serializers.IntegerField(required=False, allow_null=True)
    reference_date = serializers.DateField(required=False)
