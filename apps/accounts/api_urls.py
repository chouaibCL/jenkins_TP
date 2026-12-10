# apps/accounts/api_urls.py
#
# REST API endpoints for the accounts app.
# Mounted at: /api/accounts/

from django.urls import path
from .views import (
    AssignDepartmentHeadAPIView,
    BulkImportUsersAPIView,
    CurrentUserAPIView,
    DepartmentDetailAPIView,
    DepartmentListCreateAPIView,
    UserDeactivateAPIView,
    UserDetailAPIView,
    UserListCreateAPIView,
)

urlpatterns = [

    # -------------------------------------------------------------------
    # Users
    # -------------------------------------------------------------------

    path(
        "users/",
        UserListCreateAPIView.as_view(),
        name="api_user_list_create",
    ),

    path(
        "users/<int:user_id>/",
        UserDetailAPIView.as_view(),
        name="api_user_detail",
    ),

    path(
        "users/<int:user_id>/deactivate/",
        UserDeactivateAPIView.as_view(),
        name="api_user_deactivate",
    ),

    path(
        "users/bulk-import/",
        BulkImportUsersAPIView.as_view(),
        name="api_user_bulk_import",
    ),

    # -------------------------------------------------------------------
    # Departments
    # -------------------------------------------------------------------

    path(
        "departments/",
        DepartmentListCreateAPIView.as_view(),
        name="api_department_list_create",
    ),

    path(
        "departments/<int:department_id>/",
        DepartmentDetailAPIView.as_view(),
        name="api_department_detail",
    ),

    path(
        "departments/<int:department_id>/assign-head/",
        AssignDepartmentHeadAPIView.as_view(),
        name="api_assign_department_head",
    ),

    # Current authenticated user (used by frontend role checks)
    path(
        "me/",
        CurrentUserAPIView.as_view(),
        name="api_current_user",
    ),
]
