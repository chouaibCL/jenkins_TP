# apps/accounts/views/__init__.py
from .auth import login_view, custom_logout
from .api import (
    AssignDepartmentHeadAPIView,
    BulkImportUsersAPIView,
    CurrentUserAPIView,
    DepartmentDetailAPIView,
    DepartmentListCreateAPIView,
    UserDeactivateAPIView,
    UserDetailAPIView,
    UserListCreateAPIView,
)
from .pages import ProfilePageView, UsersListPageView

__all__ = [
    "login_view",
    "custom_logout",
    "AssignDepartmentHeadAPIView",
    "BulkImportUsersAPIView",
    "CurrentUserAPIView",
    "DepartmentDetailAPIView",
    "DepartmentListCreateAPIView",
    "UserDeactivateAPIView",
    "UserDetailAPIView",
    "UserListCreateAPIView",
    "ProfilePageView",
    "UsersListPageView",
]