from django.urls import path

from .views import (
    CancelRunAPIView,
    EmployeesCommitAPIView,
    EmployeesPreviewAPIView,
    FetCommitAPIView,
    FetPreviewAPIView,
    StudentsCommitAPIView,
    StudentsPreviewAPIView,
)

urlpatterns = [
    path("fet/preview/",        FetPreviewAPIView.as_view(),        name="fet_preview"),
    path("fet/commit/",         FetCommitAPIView.as_view(),         name="fet_commit"),
    path("students/preview/",   StudentsPreviewAPIView.as_view(),   name="students_preview"),
    path("students/commit/",    StudentsCommitAPIView.as_view(),    name="students_commit"),
    path("employees/preview/",  EmployeesPreviewAPIView.as_view(),  name="employees_preview"),
    path("employees/commit/",   EmployeesCommitAPIView.as_view(),   name="employees_commit"),
    path("runs/cancel/",        CancelRunAPIView.as_view(),         name="run_cancel"),
]
