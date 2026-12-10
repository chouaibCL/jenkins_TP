# apps/accounts/views/api.py
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.response import Response

from apps.common.views import BaseServiceAPIView
from .. import services
from ..models import CustomUser, Department
from ..permissions import IsAdmin, IsAdminOrDeptHead
from ..serializers import (
    BulkImportInputSerializer,
    DepartmentCreateInputSerializer,
    DepartmentSerializer,
    DepartmentUpdateInputSerializer,
    UserCreateInputSerializer,
    UserSerializer,
    UserUpdateInputSerializer,
)


class UserListCreateAPIView(BaseServiceAPIView):
    permission_classes = [IsAdminOrDeptHead]

    def get(self, request):
        # Extract query params
        role = request.query_params.get("role")
        # Accept both "department_id" and "department" (JS sends "department")
        department_id = request.query_params.get("department_id") or request.query_params.get("department")
        is_active_param = request.query_params.get("is_active")
        search = request.query_params.get("search")
        page = int(request.query_params.get("page", 1))
        per_page = int(request.query_params.get("per_page", 20))

        # Department Head isolation: always scope to their own department
        from apps.accounts.models import Role as _Role
        if request.user.role == _Role.DEPT_HEAD:
            try:
                dept_head_dept = request.user.headed_department
            except Exception:
                dept_head_dept = None
            if dept_head_dept is None:
                return Response({"results": [], "count": 0, "total_pages": 0, "current_page": 1})
            department = dept_head_dept
        else:
            department = get_object_or_404(Department, pk=department_id) if department_id else None

        is_active = None
        if is_active_param is not None:
            is_active = is_active_param.lower() == "true"

        # Call service
        result = services.get_paginated_users(
            role=role,
            department=department,
            is_active=is_active,
            search=search,
            page=page,
            per_page=per_page,
        )

        # Return in the shape the JS expects: { results, count, total_pages, current_page }
        return Response({
            "results": UserSerializer(result["users"], many=True).data,
            "count": result["total"],
            "total_pages": result["total_pages"],
            "current_page": result["current_page"],
        })

    def post(self, request):
        serializer = UserCreateInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        # Department Head isolation for user creation
        from apps.accounts.models import Role as _Role
        from django.core.exceptions import PermissionDenied
        if request.user.role == _Role.DEPT_HEAD:
            try:
                dept_head_dept = request.user.headed_department
            except Exception:
                dept_head_dept = None
            if dept_head_dept is None:
                raise PermissionDenied("You have no department assigned.")
            # Force the department to be the dept head's own dept
            department = dept_head_dept
            # Dept head cannot create ADMIN or DEPT_HEAD accounts
            role = data.get("role")
            if role in {_Role.ADMIN, _Role.DEPT_HEAD}:
                raise PermissionDenied("You cannot create Admin or Department Head accounts.")
        else:
            department_id = data.get("department_id")
            department = get_object_or_404(Department, pk=department_id) if department_id else None

        user = services.create_user(
            username=data.get("username") or data["email"],
            email=data["email"],
            password=data["password"],
            first_name=data.get("first_name", ""),
            last_name=data.get("last_name", ""),
            role=data.get("role"),
            department=department,
            extra_profile_data=data.get("extra_profile_data", {}),
        )
        return Response(UserSerializer(user).data, status=status.HTTP_201_CREATED)

class UserDetailAPIView(BaseServiceAPIView):
    permission_classes = [IsAdminOrDeptHead]

    def _check_dept_head_owns_user(self, request, target_user):
        """Raise PermissionDenied if a dept head tries to modify a user outside their dept."""
        from apps.accounts.models import Role as _Role
        from django.core.exceptions import PermissionDenied
        if request.user.role != _Role.DEPT_HEAD:
            return
        try:
            dept = request.user.headed_department
        except Exception:
            dept = None
        if dept is None:
            raise PermissionDenied("You have no department assigned.")
        # Check the target user belongs to the dept head's department
        user_dept = None
        try:
            user_dept = target_user.student_profile.department
        except Exception:
            pass
        if user_dept is None:
            try:
                user_dept = target_user.teacher_profile.department
            except Exception:
                pass
        # Employee has no department FK — allow dept heads to edit employees they created
        # (i.e. don't block EMPLOYEE-role users from being edited by any dept head)
        if target_user.role == _Role.EMPLOYEE:
            return
        if user_dept is None or user_dept.pk != dept.pk:
            raise PermissionDenied("You can only modify users in your own department.")

    def patch(self, request, user_id):
        user = get_object_or_404(CustomUser, pk=user_id)
        self._check_dept_head_owns_user(request, user)

        serializer = UserUpdateInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        # Dept head cannot change a user's department
        from apps.accounts.models import Role as _Role
        department = None
        if "department_id" in data:
            if request.user.role == _Role.DEPT_HEAD:
                # Ignore department_id from dept head — they cannot reassign to another dept
                pass
            else:
                department = get_object_or_404(Department, pk=data["department_id"]) if data["department_id"] else None

        updated_user = services.update_user(
            user=user,
            first_name=data.get("first_name"),
            last_name=data.get("last_name"),
            email=data.get("email"),
            role=data.get("role"),
            password=data.get("password"),
            department=department,
            extra_profile_data=data.get("extra_profile_data"),
        )
        return Response(UserSerializer(updated_user).data)


class UserDeactivateAPIView(BaseServiceAPIView):
    permission_classes = [IsAdminOrDeptHead]

    def post(self, request, user_id):
        user = get_object_or_404(CustomUser, pk=user_id)
        # Dept head can only deactivate users in their own department
        from apps.accounts.models import Role as _Role
        from django.core.exceptions import PermissionDenied
        if request.user.role == _Role.DEPT_HEAD:
            try:
                dept = request.user.headed_department
            except Exception:
                dept = None
            if dept is None:
                raise PermissionDenied("You have no department assigned.")
            # Employees are institution-wide — any dept head can deactivate them
            if user.role != _Role.EMPLOYEE:
                user_dept = None
                for attr in ("student_profile", "teacher_profile"):
                    try:
                        user_dept = getattr(user, attr).department
                        break
                    except Exception:
                        continue
                if user_dept is None or user_dept.pk != dept.pk:
                    raise PermissionDenied("You can only deactivate users in your own department.")
        user = services.deactivate_user(user)
        return Response(UserSerializer(user).data)


# ---------------------------------------------------------------------------
# Department Endpoints
# ---------------------------------------------------------------------------

class DepartmentListCreateAPIView(BaseServiceAPIView):
    permission_classes = [IsAdmin]

    def post(self, request):
        serializer = DepartmentCreateInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        head_id = data.get("head_id")
        head = get_object_or_404(CustomUser, pk=head_id) if head_id else None

        dept = services.create_department(name=data["name"], head=head)
        return Response(DepartmentSerializer(dept).data, status=status.HTTP_201_CREATED)


class DepartmentDetailAPIView(BaseServiceAPIView):
    permission_classes = [IsAdmin]

    def patch(self, request, department_id):
        dept = get_object_or_404(Department, pk=department_id)

        serializer = DepartmentUpdateInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        head = None
        if "head_id" in data and data["head_id"] is not None:
            head = get_object_or_404(CustomUser, pk=data["head_id"])

        updated_dept = services.update_department(
            dept,
            name=data.get("name"),
            head=head,
            clear_head=data.get("clear_head", False),
        )
        return Response(DepartmentSerializer(updated_dept).data)

    def delete(self, request, department_id):
        dept = get_object_or_404(Department, pk=department_id)
        services.delete_department(dept)
        return Response(status=status.HTTP_204_NO_CONTENT)


# ---------------------------------------------------------------------------
# Role / Head Assignments
# ---------------------------------------------------------------------------

class AssignDepartmentHeadAPIView(BaseServiceAPIView):
    permission_classes = [IsAdmin]

    def post(self, request, department_id):
        department = get_object_or_404(Department, pk=department_id)

        user_id = request.data.get("user_id")
        new_head = get_object_or_404(CustomUser, pk=user_id)

        department = services.assign_department_head(department, new_head)
        return Response(DepartmentSerializer(department).data)


# ---------------------------------------------------------------------------
# Bulk Actions
# ---------------------------------------------------------------------------

class BulkImportUsersAPIView(BaseServiceAPIView):
    permission_classes = [IsAdmin]

    def post(self, request):
        serializer = BulkImportInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        rows = serializer.validated_data.get("rows", [])

        result = services.bulk_create_users(rows)

        return Response(result, status=status.HTTP_201_CREATED)

class CurrentUserAPIView(BaseServiceAPIView):
    """
    Returns the authenticated user's id, username, role, and full name.

    Used by frontend JavaScript (e.g. the justification queue page) to
    determine the current user's role without relying on template context.
    """

    def get(self, request):
        user = request.user
        return Response({
            "id":        user.pk,
            "username":  user.username,
            "full_name": user.get_full_name() or user.username,
            "email":     user.email,
            "role":      getattr(user, "role", None),
        })
