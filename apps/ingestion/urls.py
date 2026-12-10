from django.urls import path

from apps.ingestion.views import (
    PreviewPageView,
    UploadChooserView,
    UploadEmployeesView,
    UploadFetView,
    UploadStudentsView,
)

app_name = "ingestion"

urlpatterns = [
    path("ingestion/upload/",              UploadChooserView.as_view(),   name="upload_chooser"),
    path("ingestion/upload/fet/",          UploadFetView.as_view(),       name="upload_fet"),
    path("ingestion/upload/students/",     UploadStudentsView.as_view(),  name="upload_students"),
    path("ingestion/upload/employees/",    UploadEmployeesView.as_view(), name="upload_employees"),
    path("ingestion/runs/<int:run_id>/preview/", PreviewPageView.as_view(), name="preview"),
]
