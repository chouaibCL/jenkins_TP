# accounts/views.py

from django.shortcuts import get_object_or_404, render, redirect
from rest_framework import status
from rest_framework.response import Response
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.mixins import LoginRequiredMixin
from django.views.generic import TemplateView
from django.shortcuts import redirect
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_http_methods


from apps.common.views import BaseServiceAPIView

from . import services
from .models import CustomUser, Department
from .permissions import IsAdmin, IsAdminOrDeptHead
from .serializers import (
    BulkImportInputSerializer,
    DepartmentCreateInputSerializer,
    DepartmentSerializer,
    DepartmentUpdateInputSerializer,
    UserCreateInputSerializer,
    UserSerializer,
    UserUpdateInputSerializer,
)


# ---------------------------------------------------------------------------
# User Endpoints
# ---------------------------------------------------------------------------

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


def _get_post_login_redirect(user):
    """Return the correct redirect URL for a freshly authenticated user."""
    role = getattr(user, 'role', None)
    if role == 'EMPLOYEE':
        return '/my-attendance/'
    # All other roles land on the analytics hub, which then dispatches further
    # based on role (teacher → teacher_dashboard, student → student_dashboard, etc.)
    return '/'


def login_view(request):
    if request.method == 'POST':
        username = request.POST['username']
        password = request.POST['password']
        user = authenticate(request, username=username, password=password)
        if user:
            login(request, user)
            return redirect(_get_post_login_redirect(user))
        return render(request, 'accounts/login.html', {'error': 'بيانات خاطئة'})
    return render(request, 'accounts/login.html')

@require_http_methods(["POST"])
@csrf_protect
def custom_logout(request):
    """Custom logout view that clears session and redirects to login."""
    logout(request)
    return redirect('/login/')

# ---------------------------------------------------------------------------
# Page Views
# ---------------------------------------------------------------------------


class UsersListPageView(LoginRequiredMixin, TemplateView):
    template_name = "accounts/users_list.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        user = self.request.user
        from apps.accounts.models import Role as _Role
        if user.role == _Role.DEPT_HEAD:
            try:
                dept = user.headed_department
                context["departments"] = Department.objects.filter(pk=dept.pk)
                context["dept_head_department_id"] = dept.pk
                context["dept_head_department_name"] = dept.name
            except Exception:
                context["departments"] = Department.objects.none()
                context["dept_head_department_id"] = None
        else:
            context["departments"] = Department.objects.order_by("name")
        return context


# ---------------------------------------------------------------------------
# Current User API  (GET /api/accounts/me/)
# ---------------------------------------------------------------------------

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

# ── ADD THIS VIEW to apps/accounts/views.py ──────────────────────────────
# Place it alongside the existing page views (e.g. after UsersListPageView).

from django.contrib.auth.mixins import LoginRequiredMixin
from django.views.generic import TemplateView


class ProfilePageView(LoginRequiredMixin, TemplateView):
    """
    Renders the current user's profile page.
    Resolves department name and role-specific extra info from the
    appropriate profile model without touching any other app's models.
    """
    template_name = "accounts/profile.html"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        user = self.request.user

        department = None
        extra_info = None   # secondary detail line shown under department

        if user.is_student and hasattr(user, "student_profile"):
            sp = user.student_profile
            department = sp.department.name if sp.department_id else None
            # Show level + specialty as extra detail
            parts = [str(sp.level)] if sp.level_id else []
            if sp.specialty_id:
                parts.append(str(sp.specialty))
            extra_info = " / ".join(parts) if parts else None

        elif user.is_teacher and hasattr(user, "teacher_profile"):
            tp = user.teacher_profile
            department = tp.department.name if tp.department_id else None
            extra_info = tp.speciality or None

        elif user.is_dept_head:
            # Dept heads are the head of their department
            if hasattr(user, "headed_department"):
                department = user.headed_department.name

        ctx["department"] = department
        ctx["extra_info"] = extra_info
        return ctx