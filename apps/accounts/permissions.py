# apps/accounts/permissions.py
#
# Role-scoped DRF permission classes.
#
# Composition pattern:
#   - Each class checks one role. Combine with DRF's bitwise operators in
#     view bodies, e.g.   permission_classes = [IsTeacher | IsAdmin]
#   - All classes assume IsAuthenticated has already passed (set as the
#     project default in settings.REST_FRAMEWORK). They check role only.

from rest_framework.permissions import BasePermission

from .models import Role


class _RolePermission(BasePermission):
    """Base class — subclasses set ``required_role`` to a Role value."""
    required_role: str = ""
    message = "You do not have the required role for this action."

    def has_permission(self, request, view):
        user = request.user
        return bool(
            user
            and user.is_authenticated
            and getattr(user, "role", None) == self.required_role
        )


class IsStudent(_RolePermission):
    required_role = Role.STUDENT


class IsTeacher(_RolePermission):
    required_role = Role.TEACHER


class IsDeptHead(_RolePermission):
    required_role = Role.DEPT_HEAD


class IsAdmin(_RolePermission):
    required_role = Role.ADMIN


# ---------------------------------------------------------------------------
# Compound roles — kept as named classes (rather than ad-hoc | unions) so
# permission intent is grep-able and consistent across views.
# ---------------------------------------------------------------------------

class IsStaff(BasePermission):
    """Department Head or Admin — i.e. anyone with oversight
    over students/teachers within a department."""
    message = "Department Head or Admin role required."

    def has_permission(self, request, view):
        user = request.user
        return bool(
            user
            and user.is_authenticated
            and getattr(user, "role", None) in {
                Role.DEPT_HEAD,
                Role.ADMIN,
            }
        )


class IsTeachingStaff(BasePermission):
    """Teacher, Department Head, or Admin.
    Used for endpoints that any non-student staff member can hit (e.g.
    reading attendance breakdowns)."""
    message = "Teaching staff role required."

    def has_permission(self, request, view):
        user = request.user
        return bool(
            user
            and user.is_authenticated
            and getattr(user, "role", None) in {
                Role.TEACHER,
                Role.DEPT_HEAD,
                Role.ADMIN,
            }
        )


class IsAdminOrDeptHead(BasePermission):
    message = "Admin or Department Head role required."

    def has_permission(self, request, view):
        user = request.user
        return bool(
            user
            and user.is_authenticated
            and getattr(user, "role", None) in {Role.DEPT_HEAD, Role.ADMIN}
        )


class IsSelfOrStaff(BasePermission):
    """Object-level: allow the resource owner (matched against ``user_id``
    or ``student_id`` URL kwarg) or any staff member.

    Used by student-scoped read endpoints (e.g. a student viewing their own
    attendance stats) so a student cannot see other students' data.
    """
    message = "You can only access your own data."

    def has_permission(self, request, view):
        user = request.user
        if not (user and user.is_authenticated):
            return False
        # Staff always allowed
        if getattr(user, "role", None) in {
            Role.TEACHER, Role.DEPT_HEAD, Role.ADMIN
        }:
            return True
        # Otherwise the path must reference this student's own id
        target_id = (
            view.kwargs.get("student_id")
            or view.kwargs.get("user_id")
        )
        if target_id is None:
            return False
        try:
            return int(target_id) == user.pk
        except (TypeError, ValueError):
            return False


# ---------------------------------------------------------------------------
# Department Head isolation utility — used across views/services
# ---------------------------------------------------------------------------

def get_dept_head_department(user):
    """
    Return the Department object for a DEPT_HEAD user, or None.

    headed_department is a reverse OneToOne accessor on CustomUser.
    - hasattr() always returns True on reverse OneToOne accessors.
    - We must try/except the actual access to detect "no department".
    - Never call .first() on it — it is NOT a Manager.

    Usage:
        dept = get_dept_head_department(request.user)
        if dept is not None:
            qs = qs.filter(department=dept)
    """
    if getattr(user, 'role', None) != Role.DEPT_HEAD:
        return None
    try:
        return user.headed_department  # Department instance
    except Exception:
        return None
