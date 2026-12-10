# apps/analytics/admin.py

from django.contrib import admin
from django.utils.html import format_html

# Analytics app has no models - this is a placeholder
# Add custom admin views or dashboard widgets here if needed

class AnalyticsAdminSite(admin.AdminSite):
    site_header = "Analytics Dashboard"
    site_title = "Analytics"
    index_title = "Attendance & Performance Analytics"

# Register any custom analytics admin views here