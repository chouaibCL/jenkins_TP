# apps/common/admin.py

from django.contrib import admin

# Common app has no models - this is a placeholder
# Add common admin utilities here if needed

admin.site.site_header = "FacultyTracker Administration"
admin.site.site_title = "FacultyTracker Admin"
admin.site.index_title = "Welcome to FacultyTracker Admin Panel"