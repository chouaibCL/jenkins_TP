# academics/serializers_tasks.py
#
# Task / Marks serializer layer.
# These are SEPARATE from the existing serializers.py so we don't break
# the existing Level / Specialty / Course serializers that views.py uses.
#
# Import these in api_urls.py and the task-specific views only.

from django.db.models import Sum
from rest_framework import serializers

from .models import (
    ComponentScore,
    MarkComponent,
    SessionType,
    Task,
    TaskCompletion,
    TaskType,
)


# ──────────────────────────────────────────────────────────────────────────────
# MarkComponent
# ──────────────────────────────────────────────────────────────────────────────

class MarkComponentSerializer(serializers.ModelSerializer):
    class Meta:
        model  = MarkComponent
        fields = ("id", "name", "max_score", "order")


# ──────────────────────────────────────────────────────────────────────────────
# Task — read
# ──────────────────────────────────────────────────────────────────────────────

class TaskReadSerializer(serializers.ModelSerializer):
    """
    Full task representation for list / detail views.
    Includes embedded components (for MARKS tasks).
    """
    course_name     = serializers.CharField(source="course.name", read_only=True)
    created_by_name = serializers.SerializerMethodField()
    components      = MarkComponentSerializer(many=True, read_only=True)
    component_total = serializers.SerializerMethodField()
    audience        = serializers.SerializerMethodField()

    class Meta:
        model  = Task
        fields = (
            "id", "title", "task_type", "session_type",
            "course", "course_name", "created_by", "created_by_name",
            "target_all", "target_section", "target_group",
            "audience",
            "description", "due_date",
            "is_published",
            "components", "component_total",
            "created_at", "updated_at",
        )

    def get_created_by_name(self, obj):
        return obj.created_by.get_full_name() if obj.created_by_id else None

    def get_component_total(self, obj):
        if obj.task_type != TaskType.MARKS:
            return None
        return obj.components.aggregate(s=Sum("max_score"))["s"] or 0

    def get_audience(self, obj):
        if obj.target_all:
            return "ALL"
        if obj.target_section_id:
            return f"SECTION:{obj.target_section_id}"
        if obj.target_group_id:
            return f"GROUP:{obj.target_group_id}"
        return None


# ──────────────────────────────────────────────────────────────────────────────
# Task — create / update
# ──────────────────────────────────────────────────────────────────────────────

class MarkComponentInputSerializer(serializers.Serializer):
    name      = serializers.CharField(max_length=100)
    max_score = serializers.IntegerField(min_value=1)
    order     = serializers.IntegerField(default=0)


class TaskWriteSerializer(serializers.Serializer):
    """
    Used for both CREATE and UPDATE (partial=True for updates).
    Validates the full task including its components in one shot.
    """
    title        = serializers.CharField(max_length=255)
    task_type    = serializers.ChoiceField(choices=TaskType.choices)
    session_type = serializers.ChoiceField(choices=SessionType.choices, required=False, allow_null=True)
    course_id    = serializers.IntegerField()
    description  = serializers.CharField(required=False, allow_blank=True, default="")
    due_date     = serializers.DateField(required=False, allow_null=True)
    is_published = serializers.BooleanField(required=False, default=False)

    # Audience — exactly one must be set (validated in validate())
    target_all     = serializers.BooleanField(required=False, default=False)
    target_section = serializers.IntegerField(required=False, allow_null=True)
    target_group   = serializers.IntegerField(required=False, allow_null=True)

    # Components — only for MARKS tasks
    components = MarkComponentInputSerializer(many=True, required=False, default=list)

    def validate(self, data):
        task_type    = data.get("task_type")
        session_type = data.get("session_type")
        components   = data.get("components", [])

        # 1. Audience: exactly one mode
        modes = [
            bool(data.get("target_all")),
            bool(data.get("target_section")),
            bool(data.get("target_group")),
        ]
        if modes.count(True) == 0:
            raise serializers.ValidationError(
                "You must specify a target: target_all, target_section, or target_group."
            )
        if modes.count(True) > 1:
            raise serializers.ValidationError(
                "Only one targeting mode is allowed at a time."
            )

        # 2. MARKS validation
        if task_type == TaskType.MARKS:
            # session_type required when course has TD/TP
            # (full check against course done in the view/service after course fetch)

            # Components must sum to 20
            if not components:
                raise serializers.ValidationError(
                    {"components": "A MARKS task must have at least one MarkComponent."}
                )
            total = sum(c["max_score"] for c in components)
            if total != 20:
                raise serializers.ValidationError(
                    {"components": f"Component max_scores must sum to 20. Current total: {total}."}
                )

        # 3. ANNOUNCEMENT must not carry components
        if task_type == TaskType.ANNOUNCEMENT and components:
            raise serializers.ValidationError(
                {"components": "An ANNOUNCEMENT task cannot have MarkComponents."}
            )

        return data


# ──────────────────────────────────────────────────────────────────────────────
# ComponentScore — bulk update input
# ──────────────────────────────────────────────────────────────────────────────

class ComponentScoreUpdateSerializer(serializers.Serializer):
    """
    Used for the bulk-score endpoint:
        PATCH /tasks/{task_id}/students/{student_id}/scores/
    Body: [{"component_id": 5, "score": 7}, ...]
    score=null means "clear this score" (set back to ungraded).
    """
    component_id = serializers.IntegerField()
    score        = serializers.DecimalField(max_digits=5, decimal_places=2, min_value=0, allow_null=True)

    def validate(self, data):
        from .models import MarkComponent
        try:
            component = MarkComponent.objects.get(pk=data["component_id"])
        except MarkComponent.DoesNotExist:
            raise serializers.ValidationError({"component_id": "Component not found."})
        if data["score"] is not None and data["score"] > component.max_score:
            raise serializers.ValidationError(
                {"score": f"Score {data['score']} exceeds component max of {component.max_score}."}
            )
        return data


# ──────────────────────────────────────────────────────────────────────────────
# TaskCompletion — read
# ──────────────────────────────────────────────────────────────────────────────

class ComponentScoreSerializer(serializers.ModelSerializer):
    component_name      = serializers.CharField(source="component.name", read_only=True)
    component_max_score = serializers.IntegerField(source="component.max_score", read_only=True)
    component_order     = serializers.IntegerField(source="component.order", read_only=True)

    class Meta:
        model  = ComponentScore
        fields = ("id", "component", "component_name", "component_max_score", "component_order", "score", "updated_at")


class TaskCompletionReadSerializer(serializers.ModelSerializer):
    student_name  = serializers.SerializerMethodField()
    final_score   = serializers.SerializerMethodField()
    is_complete   = serializers.BooleanField(read_only=True)
    scores        = ComponentScoreSerializer(source="component_scores", many=True, read_only=True)

    class Meta:
        model  = TaskCompletion
        fields = (
            "id", "task", "student", "student_name",
            "read_at",
            "graded_by", "notes",
            "final_score", "is_complete",
            "scores",
            "created_at", "updated_at",
        )

    def get_student_name(self, obj):
        return obj.student.get_full_name()

    def get_final_score(self, obj):
        return obj.final_score


# ──────────────────────────────────────────────────────────────────────────────
# Marks table  (the per-task student×component grid the UI renders)
# ──────────────────────────────────────────────────────────────────────────────

class MarksTableSerializer(serializers.Serializer):
    """
    Read-only. Returns the full marks table for one Task:
        {
          "task_id": 12,
          "task_title": "...",
          "components": [{"id": 1, "name": "Test 1", "max_score": 8}, ...],
          "rows": [
            {
              "student_id": 7,
              "student_name": "...",
              "completion_id": 44,
              "scores": {"1": 6, "2": 5, ...},   // keyed by component_id
              "final_score": 11
            }, ...
          ]
        }
    """
    task_id    = serializers.IntegerField()
    task_title = serializers.CharField()
    components = MarkComponentSerializer(many=True)
    rows       = serializers.ListField(child=serializers.DictField())
