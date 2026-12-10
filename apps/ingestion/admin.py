from django.contrib import admin

from .models import ImportRun


@admin.register(ImportRun)
class ImportRunAdmin(admin.ModelAdmin):
    list_display = ("id", "kind", "status", "uploader", "created_at", "committed_at")
    list_filter = ("kind", "status")
    search_fields = ("uploader__username", "error_message")
    date_hierarchy = "created_at"
    readonly_fields = ("created_at", "committed_at", "summary_json", "params_json")
    autocomplete_fields = ("uploader",)
