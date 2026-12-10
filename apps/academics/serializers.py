# academics/serializers.py

from rest_framework import serializers
from .models import Level, Specialty, Course, Task, TaskCompletion


# ---------------------------------------------------------------------------
# Level
# ---------------------------------------------------------------------------

class LevelSerializer(serializers.ModelSerializer):
    class Meta:
        model = Level
        fields = "__all__"


class CreateLevelSerializer(serializers.Serializer):
    department_id = serializers.IntegerField()
    code = serializers.CharField()
    cycle = serializers.CharField()
    order = serializers.IntegerField()
    has_specialties = serializers.BooleanField(default=False)


class UpdateLevelSerializer(serializers.Serializer):
    has_specialties = serializers.BooleanField(required=False)
    order = serializers.IntegerField(required=False)


# ---------------------------------------------------------------------------
# Specialty
# ---------------------------------------------------------------------------

class SpecialtySerializer(serializers.ModelSerializer):
    class Meta:
        model = Specialty
        fields = "__all__"


class CreateSpecialtySerializer(serializers.Serializer):
    department_id = serializers.IntegerField()
    name = serializers.CharField()
    level_pks = serializers.ListField(child=serializers.IntegerField())


class UpdateSpecialtySerializer(serializers.Serializer):
    name = serializers.CharField(required=False)
    level_pks = serializers.ListField(child=serializers.IntegerField(), required=False)


# ---------------------------------------------------------------------------
# Course — output
# ---------------------------------------------------------------------------

# Maps level code to an approximate academic year number (1-based)
LEVEL_CODE_TO_YEAR = {"L1": 1, "L2": 2, "L3": 3, "M1": 4, "M2": 5}


class CourseSerializer(serializers.ModelSerializer):
    # All extra computed fields the template uses
    teacher_name = serializers.SerializerMethodField()
    teacher_id   = serializers.SerializerMethodField()
    department   = serializers.SerializerMethodField()
    department_id = serializers.SerializerMethodField()
    track        = serializers.SerializerMethodField()   # "ISIL" or "L1"
    year         = serializers.SerializerMethodField()   # 1–5
    # has_lecture is always True (every course has lectures)
    has_lecture  = serializers.SerializerMethodField()

    class Meta:
        model = Course
        fields = [
            "id", "name",
            "semester", "credits", "has_td", "has_tp", "has_lecture",
            "teacher_name", "teacher_id",
            "department", "department_id",
            "track", "year",
            "specialty", "level",
        ]

    # ---- helpers -----------------------------------------------------------

    def _dept(self, obj):
        if obj.specialty_id:
            return obj.specialty.department
        if obj.level_id:
            return obj.level.department
        return None

    def _level_code(self, obj):
        """Return the level code string, e.g. 'L1', 'M2'."""
        if obj.level_id:
            return obj.level.code
        if obj.specialty_id:
            # specialty may span several levels; pick the first one
            lvl = obj.specialty.levels.order_by("order").first()
            return lvl.code if lvl else None
        return None

    # ---- field methods -----------------------------------------------------

    def get_teacher_name(self, obj):
        t = obj.teacher
        if not t:
            return None
        name = t.get_full_name()
        return name if name.strip() else t.username

    def get_teacher_id(self, obj):
        return obj.teacher_id

    def get_department(self, obj):
        dept = self._dept(obj)
        return dept.name if dept else None

    def get_department_id(self, obj):
        dept = self._dept(obj)
        return dept.pk if dept else None

    def get_track(self, obj):
        """Human-readable cohort label: specialty name OR level code."""
        if obj.specialty_id:
            return obj.specialty.name
        if obj.level_id:
            return obj.level.code
        return "—"

    def get_year(self, obj):
        code = self._level_code(obj)
        return LEVEL_CODE_TO_YEAR.get(code) if code else None

    def get_has_lecture(self, obj):
        return True   # every course implicitly has lectures


class CreateCourseSerializer(serializers.Serializer):
    name = serializers.CharField()
    teacher_id = serializers.IntegerField()
    semester = serializers.IntegerField()
    specialty_id = serializers.IntegerField(required=False, allow_null=True)
    level_id = serializers.IntegerField(required=False, allow_null=True)
    credits = serializers.IntegerField(default=3)
    has_td = serializers.BooleanField(default=False)
    has_tp = serializers.BooleanField(default=False)


class UpdateCourseSerializer(serializers.Serializer):
    name = serializers.CharField(required=False)
    teacher_id = serializers.IntegerField(required=False)
    semester = serializers.IntegerField(required=False)
    credits = serializers.IntegerField(required=False)
    has_td = serializers.BooleanField(required=False)
    has_tp = serializers.BooleanField(required=False)


# ---------------------------------------------------------------------------
# Import
# ---------------------------------------------------------------------------

class ImportCoursesSerializer(serializers.Serializer):
    rows = serializers.ListField(child=serializers.DictField())


# ---------------------------------------------------------------------------
# Task
# ---------------------------------------------------------------------------

class TaskSerializer(serializers.ModelSerializer):
    class Meta:
        model = Task
        fields = "__all__"


class TaskCompletionSerializer(serializers.ModelSerializer):
    class Meta:
        model = TaskCompletion
        fields = "__all__"
