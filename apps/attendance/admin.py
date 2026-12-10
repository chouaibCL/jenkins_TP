# apps/attendance/admin.py
#
# AttendanceRecord is the highest-volume model in the system (one row per
# student per session), so its admin leans on raw FK widgets and a date
# hierarchy to stay performant. AbsenceJustification gets an explicit
# fieldset split between submission data and review data so the queue
# can be triaged from the admin if the in-app review UI is unavailable.
# TeacherPunctualityLog ships with a "Mark notified" bulk action.

from django.contrib import admin

from .models import AbsenceJustification, AttendanceRecord, TeacherPunctualityLog


@admin.register(AttendanceRecord)
class AttendanceRecordAdmin(admin.ModelAdmin):
    list_display = ("student", "session", "date", "status", "created_at")
    list_filter = ("status", "date")
    search_fields = (
        "student__last_name", "student__first_name",
        "session__timetable__course__name",
    )
    autocomplete_fields = ("student", "session")
    readonly_fields = ("created_at", "updated_at")
    date_hierarchy = "date"
    list_select_related = ("student", "session")


@admin.register(TeacherPunctualityLog)
class TeacherPunctualityLogAdmin(admin.ModelAdmin):
    list_per_page = 50
    list_display = (
        "teacher", "date", "status",
        "teacher_notified", "recorded_by",
    )
    list_filter = ("status", "teacher_notified", "date")
    search_fields = (
        "teacher__last_name", "teacher__first_name", "reason",
    )
    autocomplete_fields = ("teacher", "session", "recorded_by")
    readonly_fields = ("created_at", "updated_at")
    date_hierarchy = "date"
    list_select_related = ("teacher", "recorded_by")
    actions = ("mark_notified",)

    @admin.action(description="Mark selected as teacher-notified")
    def mark_notified(self, request, queryset):
        # Mirrors the service-layer mark_teacher_notified call. Bulk-update
        # is fine here — there are no side effects beyond the boolean flip.
        updated = queryset.update(teacher_notified=True)
        self.message_user(request, f"{updated} log entr{'y' if updated == 1 else 'ies'} marked as notified.")


@admin.register(AbsenceJustification)
class AbsenceJustificationAdmin(admin.ModelAdmin):
    list_display = (
        "attendance_record", "kind", "status",
        "submitted_by", "reviewed_by", "created_at",
    )
    list_filter = ("status", "kind")
    search_fields = (
        "attendance_record__student__last_name",
        "attendance_record__student__first_name",
        "note", "review_note",
    )
    autocomplete_fields = (
        "attendance_record", "submitted_by", "reviewed_by",
    )
    readonly_fields = ("created_at", "updated_at")
    date_hierarchy = "created_at"
    list_select_related = (
        "attendance_record", "submitted_by", "reviewed_by",
    )
    fieldsets = (
        (None, {"fields": ("attendance_record", "kind", "status")}),
        ("Submission", {"fields": ("note", "document", "submitted_by")}),
        ("Review", {"fields": ("reviewed_by", "reviewed_at", "review_note")}),
        ("Timestamps", {
            "fields": ("created_at", "updated_at"),
            "classes": ("collapse",),
        }),
    )


from .models import ManualAbsenceRecord

@admin.register(ManualAbsenceRecord)
class ManualAbsenceRecordAdmin(admin.ModelAdmin):
    list_display  = ["student", "course", "absence_weight", "date", "recorded_by", "created_at"]
    list_filter   = ["absence_weight", "date", "course"]
    search_fields = ["student__first_name", "student__last_name", "course__name"]
    ordering      = ["-date"]
    raw_id_fields = ["student", "course", "recorded_by"]
