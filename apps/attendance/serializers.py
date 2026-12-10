# attendance/serializers.py

from rest_framework import serializers

from .models import (
    AbsenceJustification,
    AttendanceRecord,
    AttendanceStatus,
    JustificationKind,
    JustificationStatus,
    PunctualityStatus,
    TeacherPunctualityLog,
)


# ---------------------------------------------------------------------------
# Output Serializers
# ---------------------------------------------------------------------------

class AttendanceRecordSerializer(serializers.ModelSerializer):
    is_justified = serializers.SerializerMethodField()

    class Meta:
        model = AttendanceRecord
        fields = [
            "id", "student_id", "session_id", "date", "status",
            "is_justified", "created_at",
        ]

    def get_is_justified(self, obj) -> bool:
        # OneToOne reverse — accessing .justification raises if missing
        return (
            hasattr(obj, "justification")
            and obj.justification.status == JustificationStatus.APPROVED
        )


class TeacherPunctualityLogSerializer(serializers.ModelSerializer):
    class Meta:
        model = TeacherPunctualityLog
        fields = [
            "id", "teacher_id", "session_id", "date", "status",
            "reason", "teacher_notified", "recorded_by_id", "created_at",
        ]


class AbsenceJustificationSerializer(serializers.ModelSerializer):
    class Meta:
        model = AbsenceJustification
        fields = [
            "id", "attendance_record_id", "kind", "document", "note",
            "status", "submitted_by_id", "reviewed_by_id", "reviewed_at",
            "review_note", "created_at", "updated_at",
        ]
        read_only_fields = [
            "status", "submitted_by_id", "reviewed_by_id", "reviewed_at",
            "review_note", "created_at", "updated_at",
        ]


# ---------------------------------------------------------------------------
# Input Serializers
# ---------------------------------------------------------------------------

class AttendanceRecordItemInputSerializer(serializers.Serializer):
    student_id = serializers.IntegerField()
    status = serializers.ChoiceField(
        choices=AttendanceStatus.choices,
        default=AttendanceStatus.PRESENT,
    )


class SubmitAttendanceInputSerializer(serializers.Serializer):
    records = serializers.ListField(
        child=AttendanceRecordItemInputSerializer(),
        allow_empty=False,
    )


class TeacherPunctualityLogCreateInputSerializer(serializers.Serializer):
    teacher_id = serializers.IntegerField()
    session_id = serializers.IntegerField(required=False, allow_null=True)
    date = serializers.DateField()
    status = serializers.ChoiceField(choices=PunctualityStatus.choices)
    reason = serializers.CharField(required=False, allow_blank=True, default="")


class JustificationCreateInputSerializer(serializers.Serializer):
    kind = serializers.ChoiceField(
        choices=JustificationKind.choices,
        default=JustificationKind.OTHER,
    )
    note = serializers.CharField(required=False, allow_blank=True, default="")
    document = serializers.FileField(required=False, allow_null=True)


class JustificationReviewInputSerializer(serializers.Serializer):
    approve = serializers.BooleanField()
    review_note = serializers.CharField(required=False, allow_blank=True, default="")


# ---------------------------------------------------------------------------
# Query Parameter Validation
# ---------------------------------------------------------------------------

class DateRangeQuerySerializer(serializers.Serializer):
    start_date = serializers.DateField(required=False, allow_null=True)
    end_date = serializers.DateField(required=False, allow_null=True)


class AtRiskQuerySerializer(serializers.Serializer):
    department_id = serializers.IntegerField(required=False, allow_null=True)
    specialty_id = serializers.IntegerField(required=False, allow_null=True)
    level_id = serializers.IntegerField(required=False, allow_null=True)

class TeacherJustificationCreateSerializer(serializers.Serializer):
    kind = serializers.ChoiceField(choices=JustificationKind.choices)
    note = serializers.CharField(required=False, allow_blank=True, default="")
    absence_date = serializers.DateField()
    log_id = serializers.IntegerField(required=False, allow_null=True)
    document = serializers.FileField(required=False, allow_null=True)