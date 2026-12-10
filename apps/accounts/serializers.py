# accounts/serializers.py
from rest_framework import serializers
from .models import CustomUser, Department, Role


# ---------------------------------------------------------------------------
# Output Serializers (Model -> JSON)
# ---------------------------------------------------------------------------

ROLE_DISPLAY = {
    "STUDENT":   "Student",
    "TEACHER":   "Teacher",
    "DEPT_HEAD": "Dept. Head",
    "ADMIN":     "Admin",
    "EMPLOYEE":  "Employee",
}

AVATAR_COLORS = [
    "#6366f1", "#8b5cf6", "#ec4899", "#f59e0b",
    "#10b981", "#3b82f6", "#ef4444", "#14b8a6",
]


class UserSerializer(serializers.ModelSerializer):
    full_name = serializers.SerializerMethodField()
    initials = serializers.SerializerMethodField()
    avatar_color = serializers.SerializerMethodField()
    role_display = serializers.SerializerMethodField()
    department_id = serializers.SerializerMethodField()
    department = serializers.SerializerMethodField()
    employee_id = serializers.SerializerMethodField()

    class Meta:
        model = CustomUser
        fields = [
            "id", "username", "email", "first_name", "last_name",
            "role", "role_display", "is_active",
            "full_name", "initials", "avatar_color",
            "department_id", "department", "employee_id",
        ]

    def get_full_name(self, obj):
        return obj.get_full_name() or obj.username

    def get_initials(self, obj):
        parts = [obj.first_name, obj.last_name]
        return "".join(p[0].upper() for p in parts if p) or obj.username[:2].upper()

    def get_avatar_color(self, obj):
        return AVATAR_COLORS[obj.pk % len(AVATAR_COLORS)]

    def get_role_display(self, obj):
        return ROLE_DISPLAY.get(obj.role, obj.role)

    def _get_department_obj(self, obj):
        """Return the Department linked to this user via whichever profile they have."""
        if obj.role == "TEACHER":
            p = getattr(obj, "teacher_profile", None)
            return p.department if p else None
        if obj.role == "DEPT_HEAD":
            try:
                return obj.headed_department
            except Exception:
                return None
        if obj.role == "STUDENT":
            p = getattr(obj, "student_profile", None)
            return p.department if p else None
        # EMPLOYEE: no department in EmployeeProfile — return None
        # (employees are institution-wide, not department-scoped)
        return None

    def get_department_id(self, obj):
        dept = self._get_department_obj(obj)
        return dept.pk if dept else None

    def get_department(self, obj):
        dept = self._get_department_obj(obj)
        return dept.name if dept else None

    def get_employee_id(self, obj):
        return getattr(obj, "employee_id", None) or obj.username


class DepartmentSerializer(serializers.ModelSerializer):
    class Meta:
        model = Department
        fields = ["id", "name", "head_id"]


# ---------------------------------------------------------------------------
# Input Serializers (JSON -> Validation)
# ---------------------------------------------------------------------------

class UserCreateInputSerializer(serializers.Serializer):
    email = serializers.EmailField()
    password = serializers.CharField(write_only=True)
    username = serializers.CharField(required=False, allow_blank=True)
    first_name = serializers.CharField(required=False, allow_blank=True, default="")
    last_name = serializers.CharField(required=False, allow_blank=True, default="")
    role = serializers.CharField(required=False)
    department_id = serializers.IntegerField(required=False, allow_null=True)
    extra_profile_data = serializers.DictField(required=False, default=dict)


class UserUpdateInputSerializer(serializers.Serializer):
    email = serializers.EmailField(required=False)
    password = serializers.CharField(required=False, write_only=True)
    first_name = serializers.CharField(required=False, allow_blank=True)
    last_name = serializers.CharField(required=False, allow_blank=True)
    role = serializers.CharField(required=False)
    department_id = serializers.IntegerField(required=False, allow_null=True)
    extra_profile_data = serializers.DictField(required=False)
    is_active = serializers.BooleanField(required=False)


class BulkImportInputSerializer(serializers.Serializer):
    rows = serializers.ListField(child=serializers.DictField())


class DepartmentCreateInputSerializer(serializers.Serializer):
    name = serializers.CharField()
    head_id = serializers.IntegerField(required=False, allow_null=True)


class DepartmentUpdateInputSerializer(serializers.Serializer):
    name = serializers.CharField(required=False)
    head_id = serializers.IntegerField(required=False, allow_null=True)
    clear_head = serializers.BooleanField(default=False)
