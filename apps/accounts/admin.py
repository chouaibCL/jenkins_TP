# apps/accounts/admin.py
#
# CustomUser uses Django's UserAdmin as its base so the password-change UI,
# group/permission management, and date_joined / last_login displays all
# behave correctly. The only addition is the `role` field, surfaced in both
# the change form and the create form.

from django.contrib import admin
from django.contrib.auth.admin import UserAdmin
from django.utils.translation import gettext_lazy as _

from .models import (
    CustomUser,
    Department,
    StudentProfile,
    TeacherProfile,
)


@admin.register(CustomUser)
class CustomUserAdmin(UserAdmin):
    list_display = (
        "username", "email", "first_name", "last_name",
        "role", "is_active", "date_joined",
    )
    list_filter = ("role", "is_active", "is_staff", "is_superuser")
    search_fields = ("username", "email", "first_name", "last_name")
    ordering = ("username",)

    fieldsets = UserAdmin.fieldsets + (
        (_("Faculty role"), {"fields": ("role",)}),
    )
    add_fieldsets = UserAdmin.add_fieldsets + (
        (_("Faculty role"), {"fields": ("role",)}),
    )


@admin.register(Department)
class DepartmentAdmin(admin.ModelAdmin):
    list_display = ("name", "head", "created_at")
    search_fields = ("name",)
    autocomplete_fields = ("head",)
    readonly_fields = ("created_at", "updated_at")


@admin.register(StudentProfile)
class StudentProfileAdmin(admin.ModelAdmin):
    list_display = (
        "user", "department", "level", "specialty",
        "section", "group", "year_of_study",
    )
    list_filter = ("department", "level", "specialty", "year_of_study")
    search_fields = (
        "user__username", "user__email",
        "user__first_name", "user__last_name",
    )
    autocomplete_fields = (
        "user", "department", "level", "specialty", "section", "group",
    )
    readonly_fields = ("created_at", "updated_at")
    list_select_related = (
        "user", "department", "level", "specialty", "section", "group",
    )


@admin.register(TeacherProfile)
class TeacherProfileAdmin(admin.ModelAdmin):
    list_display = ("user", "department", "speciality")
    list_filter = ("department",)
    search_fields = (
        "user__username", "user__email",
        "user__first_name", "user__last_name", "speciality",
    )
    autocomplete_fields = ("user", "department")
    readonly_fields = ("created_at", "updated_at")
    list_select_related = ("user", "department")
