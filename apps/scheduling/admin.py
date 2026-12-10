# apps/scheduling/admin.py
#
# Classroom is plain CRUD. Timetable carries every scheduling field plus
# Algerian cohort scope (session_type / section / group), so its form
# uses fieldsets to keep things readable. Session is shown as an inline
# on Timetable (it's effectively a 1:1 child) and also has its own admin
# for direct lookups.

from django.contrib import admin

from .models import Classroom, Session, Timetable


@admin.register(Classroom)
class ClassroomAdmin(admin.ModelAdmin):
    list_display = ("name", "building", "capacity", "department", "is_active")
    list_filter = ("is_active", "department", "building")
    search_fields = ("name", "building")
    autocomplete_fields = ("department",)
    readonly_fields = ("created_at", "updated_at")


class SessionInline(admin.StackedInline):
    """
    OneToOne child of Timetable. Cannot be deleted from the parent form
    (the lifecycle is "Timetable creates Session, Session never outlives
    Timetable"). Edits are limited to attendance_submitted in normal use.
    """
    model = Session
    extra = 0
    can_delete = False
    fields = ("attendance_submitted", "created_at", "updated_at")
    readonly_fields = ("created_at", "updated_at")


@admin.register(Timetable)
class TimetableAdmin(admin.ModelAdmin):
    list_display = (
        "course", "session_type", "section", "group",
        "teacher", "classroom",
        "session_date", "start_time", "end_time",
    )
    list_filter = ("session_type", "session_date", "classroom__building")
    search_fields = (
        "course__name",
        "teacher__last_name", "teacher__first_name",
        "classroom__name",
    )
    autocomplete_fields = (
        "course", "teacher", "classroom", "section", "group",
    )
    readonly_fields = ("created_at", "updated_at")
    date_hierarchy = "session_date"
    inlines = [SessionInline]
    list_select_related = ("course", "teacher", "classroom", "section", "group")
    fieldsets = (
        (None, {"fields": ("course", "session_type", "teacher")}),
        ("Cohort scope", {
            "fields": ("section", "group"),
            "description": (
                "TD requires section, TP requires group, "
                "COURS requires neither."
            ),
        }),
        ("When + where", {
            "fields": ("classroom", "session_date", "start_time", "end_time"),
        }),
        ("Timestamps", {
            "fields": ("created_at", "updated_at"),
            "classes": ("collapse",),
        }),
    )


@admin.register(Session)
class SessionAdmin(admin.ModelAdmin):
    list_display = ("timetable", "attendance_submitted", "created_at")
    list_filter = ("attendance_submitted",)
    search_fields = (
        "timetable__course__name",
        "timetable__teacher__last_name",
        "timetable__teacher__first_name",
    )
    autocomplete_fields = ("timetable",)
    readonly_fields = ("created_at", "updated_at")
    list_select_related = ("timetable", "timetable__course", "timetable__teacher")
