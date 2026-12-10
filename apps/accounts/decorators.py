# apps/accounts/decorators.py
#
# Role gating for template views (server-rendered HTML pages).
# DRF API views use apps.accounts.permissions instead.

from functools import wraps

from django.contrib.auth.decorators import login_required
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied

from .models import Role


def role_required(*roles):
    """
    Decorator for function-based views: requires login + one of the given
    roles. Raises PermissionDenied (rendered as 403) on role mismatch.

    Usage:
        @role_required(Role.TEACHER, Role.ADMIN)
        def my_view(request): ...
    """
    allowed = set(roles)

    def decorator(view_func):
        @wraps(view_func)
        @login_required
        def _wrapped(request, *args, **kwargs):
            if getattr(request.user, "role", None) not in allowed:
                raise PermissionDenied(
                    "Your role does not allow access to this page."
                )
            return view_func(request, *args, **kwargs)
        return _wrapped
    return decorator


class RoleRequiredMixin(LoginRequiredMixin):
    """
    Class-based view mixin: requires login + one of ``allowed_roles``.

    Usage:
        class TeacherDashboard(RoleRequiredMixin, TemplateView):
            allowed_roles = (Role.TEACHER, Role.ADMIN)
            template_name = "..."
    """
    allowed_roles: tuple = ()

    def dispatch(self, request, *args, **kwargs):
        response = super().dispatch  # noqa: F841 — keep super reference
        if not request.user.is_authenticated:
            return super().dispatch(request, *args, **kwargs)
        if self.allowed_roles and request.user.role not in self.allowed_roles:
            raise PermissionDenied(
                "Your role does not allow access to this page."
            )
        return super().dispatch(request, *args, **kwargs)


# Convenience pre-bound mixins, mirroring permissions.py for symmetry.
class TeacherRequiredMixin(RoleRequiredMixin):
    allowed_roles = (Role.TEACHER, Role.ADMIN)


class StaffRequiredMixin(RoleRequiredMixin):
    allowed_roles = (Role.DEPT_HEAD, Role.ADMIN)


class TeachingStaffRequiredMixin(RoleRequiredMixin):
    allowed_roles = (
        Role.TEACHER, Role.DEPT_HEAD, Role.ADMIN,
    )
