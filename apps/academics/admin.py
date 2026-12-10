# apps/academics/admin.py
#
# Admin design philosophy:
#   • Teachers are scoped: they only see their own courses, tasks, and students.
#   • MarkComponent is edited inline directly on the Task form.
#   • ComponentScore is edited inline directly on the TaskCompletion form,
#     giving the teacher a per-student score table.
#   • "Publish" is a bulk action on the Task list.
#   • The sum-of-components=20 invariant is shown as a readonly helper.

from django.contrib import admin, messages
from django.db.models import Sum
from django.utils.translation import gettext_lazy as _

from .models import (
    ComponentScore,
    Course,
    Enrollment,
    Group,
    Level,
    MarkComponent,
    Section,
    Specialty,
    Task,
    TaskCompletion,
    TaskType,
)


# ──────────────────────────────────────────────────────────────────────────────
# Helpers
# ──────────────────────────────────────────────────────────────────────────────

def _teacher_courses(request):
    return Course.objects.filter(teacher=request.user)


# ──────────────────────────────────────────────────────────────────────────────
# Level / Specialty / Section / Group
# ──────────────────────────────────────────────────────────────────────────────

@admin.register(Level)
class LevelAdmin(admin.ModelAdmin):
    list_display        = ("code", "department", "cycle", "has_specialties", "order")
    list_filter         = ("cycle", "has_specialties", "department")
    search_fields       = ("code", "department__name")
    autocomplete_fields = ("department",)
    readonly_fields     = ("created_at", "updated_at")
    ordering            = ("department", "order")


@admin.register(Specialty)
class SpecialtyAdmin(admin.ModelAdmin):
    list_display        = ("name", "department")
    list_filter         = ("department",)
    search_fields       = ("name", "department__name")
    autocomplete_fields = ("department",)
    filter_horizontal   = ("levels",)
    readonly_fields     = ("created_at", "updated_at")


class GroupInline(admin.TabularInline):
    model  = Group
    extra  = 0
    fields = ("name", "capacity")


@admin.register(Section)
class SectionAdmin(admin.ModelAdmin):
    list_display        = ("name", "level", "specialty", "capacity")
    list_filter         = ("level", "specialty")
    search_fields       = ("name", "specialty__name", "level__code")
    autocomplete_fields = ("level", "specialty")
    inlines             = [GroupInline]
    readonly_fields     = ("created_at", "updated_at")


@admin.register(Group)
class GroupAdmin(admin.ModelAdmin):
    list_display        = ("name", "section", "capacity")
    list_filter         = ("section__specialty", "section__level")
    search_fields       = ("name", "section__name")
    autocomplete_fields = ("section",)
    readonly_fields     = ("created_at", "updated_at")


# ──────────────────────────────────────────────────────────────────────────────
# Course + Enrollment
# ──────────────────────────────────────────────────────────────────────────────

class EnrollmentInline(admin.TabularInline):
    model           = Enrollment
    extra           = 0
    fields          = ("student", "is_active", "enrolled_at")
    readonly_fields = ("student", "enrolled_at")
    can_delete      = False

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(Course)
class CourseAdmin(admin.ModelAdmin):
    list_display        = ("name", "level", "specialty", "semester", "teacher", "credits", "has_td", "has_tp")
    list_filter         = ("level", "specialty", "semester", "has_td", "has_tp")
    search_fields       = ("name", "teacher__last_name", "teacher__first_name")
    autocomplete_fields = ("teacher", "level", "specialty")
    readonly_fields     = ("created_at", "updated_at", "owner_label")
    fieldsets = (
        (None, {"fields": ("name", "teacher", "credits", "semester")}),
        (_("Cohort"), {
            "fields": ("level", "specialty", "owner_label"),
            "description": _("Always select a Level. Add Specialty only for split levels."),
        }),
        (_("Session types"), {"fields": ("has_td", "has_tp")}),
        (_("Timestamps"), {"fields": ("created_at", "updated_at"), "classes": ("collapse",)}),
    )
    inlines = [EnrollmentInline]


@admin.register(Enrollment)
class EnrollmentAdmin(admin.ModelAdmin):
    list_display        = ("student", "course", "is_active", "enrolled_at")
    list_filter         = ("is_active", "course__level", "course__specialty", "course__semester")
    search_fields       = ("student__last_name", "student__first_name", "course__name")
    readonly_fields     = ("student", "course", "enrolled_at")
    list_select_related = ("student", "course", "course__specialty", "course__level")

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


# ──────────────────────────────────────────────────────────────────────────────
# MarkComponent inline  (on Task form)
# ──────────────────────────────────────────────────────────────────────────────

class MarkComponentInline(admin.TabularInline):
    model    = MarkComponent
    extra    = 1
    fields   = ("order", "name", "max_score")
    ordering = ("order",)

    def has_delete_permission(self, request, obj=None):
        if obj and obj.is_published:
            return False
        return True


# ──────────────────────────────────────────────────────────────────────────────
# Bulk actions for Task
# ──────────────────────────────────────────────────────────────────────────────

@admin.action(description=_("Publish selected tasks (make visible to students)"))
def publish_tasks(modeladmin, request, queryset):
    updated = queryset.filter(is_published=False).update(is_published=True)
    modeladmin.message_user(request, _("%(n)s task(s) published.") % {"n": updated}, messages.SUCCESS)


@admin.action(description=_("Unpublish selected tasks (revert to draft)"))
def unpublish_tasks(modeladmin, request, queryset):
    updated = queryset.filter(is_published=True).update(is_published=False)
    modeladmin.message_user(request, _("%(n)s task(s) moved back to draft.") % {"n": updated}, messages.SUCCESS)


# ──────────────────────────────────────────────────────────────────────────────
# Task admin
# ──────────────────────────────────────────────────────────────────────────────

@admin.register(Task)
class TaskAdmin(admin.ModelAdmin):
    # ── List ─────────────────────────────────────────────────────────────────
    list_display = (
        "title", "task_type", "course", "session_type",
        "audience_label", "is_published", "due_date", "component_sum_display",
    )
    list_filter    = ("task_type", "is_published", "session_type", "course__level")
    search_fields  = ("title", "course__name")
    date_hierarchy = "due_date"
    actions        = [publish_tasks, unpublish_tasks]

    # ── Form ─────────────────────────────────────────────────────────────────
    readonly_fields     = ("created_at", "updated_at", "component_sum", "created_by")
    autocomplete_fields = ("course",)

    fieldsets = (
        (_("Step 1 — Type & content"), {
            "fields": ("task_type", "title", "description", "due_date"),
            "description": _(
                "ANNOUNCEMENT: share a message with students (free text). "
                "MARKS: create a graded evaluation — add components below."
            ),
        }),
        (_("Step 2 — Course & session type"), {
            "fields": ("course", "session_type"),
            "description": _(
                "Select one of your courses. "
                "For MARKS on a TD/TP course, also pick TD or TP. "
                "One task covers one session type — create separate tasks for TD and TP."
            ),
        }),
        (_("Step 3 — Audience"), {
            "fields": ("target_all", "target_section", "target_group"),
            "description": _(
                "Choose exactly one targeting mode: "
                "(a) Target all → every enrolled student, "
                "(b) Section → one TD section, "
                "(c) Group → one TP group."
            ),
        }),
        (_("Step 4 — Publish"), {
            "fields": ("is_published",),
            "description": _(
                "Leave unchecked to save as draft. "
                "Check when ready — students will see it immediately."
            ),
        }),
        (_("Meta"), {
            "fields": ("created_by", "created_at", "updated_at", "component_sum"),
            "classes": ("collapse",),
        }),
    )
    inlines = [MarkComponentInline]

    # ── Scoping ───────────────────────────────────────────────────────────────

    def get_queryset(self, request):
        qs = super().get_queryset(request)
        if request.user.is_superuser:
            return qs
        return qs.filter(course__teacher=request.user)

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        if not request.user.is_superuser:
            if db_field.name == "course":
                kwargs["queryset"] = _teacher_courses(request)
            elif db_field.name == "target_section":
                level_ids = _teacher_courses(request).values_list("level_id", flat=True)
                kwargs["queryset"] = Section.objects.filter(level_id__in=level_ids)
            elif db_field.name == "target_group":
                level_ids = _teacher_courses(request).values_list("level_id", flat=True)
                kwargs["queryset"] = Group.objects.filter(section__level_id__in=level_ids)
        return super().formfield_for_foreignkey(db_field, request, **kwargs)

    def save_model(self, request, obj, form, change):
        if not change:
            obj.created_by = request.user
        super().save_model(request, obj, form, change)

    # ── Columns ───────────────────────────────────────────────────────────────

    @admin.display(description=_("Audience"))
    def audience_label(self, obj):
        if obj.target_all:
            return _("All enrolled")
        if obj.target_section_id:
            return f"Section: {obj.target_section}"
        if obj.target_group_id:
            return f"Group: {obj.target_group}"
        return "—"

    @admin.display(description=_("Components /20"))
    def component_sum_display(self, obj):
        if obj.task_type != TaskType.MARKS:
            return "—"
        total = obj.components.aggregate(s=Sum("max_score"))["s"] or 0
        icon = "✅" if total == 20 else "⚠️"
        return f"{icon} {total}/20"

    @admin.display(description=_("Components total (must = 20)"))
    def component_sum(self, obj):
        if not obj.pk or obj.task_type != TaskType.MARKS:
            return _("N/A — only for MARKS tasks")
        total = obj.components.aggregate(s=Sum("max_score"))["s"] or 0
        if total == 20:
            return _("✅  %(total)s / 20 — valid, ready to publish") % {"total": total}
        return _("⚠️  %(total)s / 20 — must equal exactly 20 before publishing") % {"total": total}


# ──────────────────────────────────────────────────────────────────────────────
# ComponentScore inline  (on TaskCompletion form)
# ──────────────────────────────────────────────────────────────────────────────

class ComponentScoreInline(admin.TabularInline):
    """
    Per-student grade entry. Rows = components, editable score column only.
    The teacher CANNOT add or delete rows — those are managed by the service
    layer (which creates one ComponentScore per component when the task is
    assigned to a student).
    """
    model           = ComponentScore
    extra           = 0
    fields          = ("component", "score")
    readonly_fields = ("component",)

    def get_queryset(self, request):
        return super().get_queryset(request).select_related("component")

    def has_add_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


# ──────────────────────────────────────────────────────────────────────────────
# TaskCompletion admin
# ──────────────────────────────────────────────────────────────────────────────

@admin.register(TaskCompletion)
class TaskCompletionAdmin(admin.ModelAdmin):
    list_display = (
        "student_full_name", "task", "task_type_col",
        "final_score_col", "is_complete_col",
        "read_at", "updated_at",
    )
    list_filter         = ("task__task_type", "task__is_published", "task__course")
    search_fields       = ("student__last_name", "student__first_name", "task__title")
    readonly_fields     = ("created_at", "updated_at", "final_score_field", "task", "student")
    list_select_related = ("student", "task", "task__course")
    inlines             = [ComponentScoreInline]

    fieldsets = (
        (_("Record"), {
            "fields": ("task", "student"),
        }),
        (_("Announcement read receipt"), {
            "fields": ("read_at",),
            "description": _("Set automatically when the student opens the announcement."),
        }),
        (_("Marks"), {
            "fields": ("graded_by", "notes", "final_score_field"),
            "description": _(
                "Edit each component score in the table below. "
                "Final score = sum of all components (computed, never stored)."
            ),
        }),
        (_("Timestamps"), {
            "fields": ("created_at", "updated_at"),
            "classes": ("collapse",),
        }),
    )

    # ── Scoping ───────────────────────────────────────────────────────────────

    def get_queryset(self, request):
        qs = super().get_queryset(request)
        if request.user.is_superuser:
            return qs
        return qs.filter(task__course__teacher=request.user)

    # ── Columns ───────────────────────────────────────────────────────────────

    @admin.display(description=_("Student"), ordering="student__last_name")
    def student_full_name(self, obj):
        return obj.student.get_full_name()

    @admin.display(description=_("Type"))
    def task_type_col(self, obj):
        return obj.task.get_task_type_display()

    @admin.display(description=_("Final score"))
    def final_score_col(self, obj):
        score = obj.final_score
        if score is None:
            return "—"
        max_s = obj.task.components.aggregate(s=Sum("max_score"))["s"] or 20
        return f"{score}/{max_s}"

    @admin.display(description=_("All scores entered?"), boolean=True)
    def is_complete_col(self, obj):
        return obj.is_complete

    @admin.display(description=_("Final score (auto-computed)"))
    def final_score_field(self, obj):
        score = obj.final_score
        if score is None:
            return _("No scores entered yet")
        max_s = obj.task.components.aggregate(s=Sum("max_score"))["s"] or 20
        return f"{score} / {max_s}"


# ──────────────────────────────────────────────────────────────────────────────
# MarkComponent  (read-only overview, for admin oversight)
# ──────────────────────────────────────────────────────────────────────────────

@admin.register(MarkComponent)
class MarkComponentAdmin(admin.ModelAdmin):
    list_display  = ("name", "task", "max_score", "order", "task_total")
    list_filter   = ("task__course",)
    search_fields = ("name", "task__title")
    ordering      = ("task", "order")
    readonly_fields = ("task",)

    def get_queryset(self, request):
        qs = super().get_queryset(request)
        if request.user.is_superuser:
            return qs
        return qs.filter(task__course__teacher=request.user)

    @admin.display(description=_("Task total /20"))
    def task_total(self, obj):
        total = obj.task.components.aggregate(s=Sum("max_score"))["s"] or 0
        icon = "✅" if total == 20 else "⚠️"
        return f"{icon} {total}/20"
