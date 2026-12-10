# apps/accounts/views/pages.py
from django.contrib.auth.mixins import LoginRequiredMixin
from django.views.generic import TemplateView

from apps.accounts.models import Department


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