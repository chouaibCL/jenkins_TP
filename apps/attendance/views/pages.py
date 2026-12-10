from django.shortcuts import get_object_or_404
from django.contrib.auth.mixins import LoginRequiredMixin
from django.views.generic import TemplateView
from rest_framework import status
from rest_framework.exceptions import ValidationError as DRFValidationError
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.response import Response

from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated

from apps.accounts.models import CustomUser, Department
from apps.accounts.permissions import (
    IsAdmin,
    IsAdminOrDeptHead,
    IsSelfOrStaff,
    IsStaff,
    IsTeacher,
    IsTeachingStaff,
)
from apps.accounts.serializers import UserSerializer
from apps.academics.models import Course, Level, Specialty
from apps.common.views import BaseServiceAPIView
from apps.scheduling.models import Session

from apps.attendance import services
from apps.attendance.models import AbsenceJustification, AttendanceRecord, TeacherPunctualityLog
from apps.attendance.serializers import (
    AbsenceJustificationSerializer,
    AtRiskQuerySerializer,
    AttendanceRecordSerializer,
    DateRangeQuerySerializer,
    JustificationCreateInputSerializer,
    JustificationReviewInputSerializer,
    SubmitAttendanceInputSerializer,
    TeacherPunctualityLogCreateInputSerializer,
    TeacherPunctualityLogSerializer,
)



class StudentStatusPageView(LoginRequiredMixin, TemplateView):
    """
    A student's own per-course absence-rule status.
    Staff can view any student's page via ?student_id=<id>.
    """
    template_name = "attendance/student_status.html"

    def get_context_data(self, **kwargs):
        from apps.accounts.models import Role
        ctx = super().get_context_data(**kwargs)

        explicit_id = self.request.GET.get("student_id")
        target_id = self.request.user.pk
        if explicit_id and self.request.user.role in {
            Role.TEACHER, Role.DEPT_HEAD, Role.ADMIN,
        }:
            try:
                target_id = int(explicit_id)
            except ValueError:
                pass

        target = get_object_or_404(CustomUser, pk=target_id)
        ctx["target_student_id"] = target.pk
        ctx["target_student_name"] = target.get_full_name() or target.username
        ctx["is_self"] = target.pk == self.request.user.pk
        return ctx


class JustificationQueuePageView(LoginRequiredMixin, TemplateView):
    """Pending-justification review queue for staff."""
    template_name = "attendance/justification_queue.html"


class ExamEligibilityPageView(LoginRequiredMixin, TemplateView):
    """Eligible / excluded student lists for a course before final exam."""
    template_name = "attendance/exam_eligibility.html"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        course = get_object_or_404(Course, pk=self.kwargs["course_id"])
        ctx["course_id"] = course.pk
        ctx["course_name"] = course.name
        return ctx


class SessionAttendancePageView(LoginRequiredMixin, TemplateView):
    """
    DEPRECATED: Manual attendance has been replaced by QR-only attendance.

    This view now permanently redirects to the QR attendance page for the same session.
    The old manual attendance workflow (/attendance/session/<id>/) is no longer supported.
    """
    template_name = "attendance/qr_attendance.html"  # fallback, should not render

    def dispatch(self, request, *args, **kwargs):
        from django.shortcuts import redirect
        from apps.accounts.models import Role
        # Students redirect to their status page
        if request.user.is_authenticated and request.user.role == Role.STUDENT:
            return redirect('attendance:my_status')
        # Everyone else is redirected to the QR attendance page for this session
        session_id = kwargs.get("session_id")
        if session_id:
            return redirect('attendance:qr_attendance_session', session_id=session_id)
        return redirect('attendance:qr_attendance')

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        return ctx

# Add after StudentWeeklyTrendAPIView
class StudentJustificationsPageView(LoginRequiredMixin, TemplateView):
    """Student justification page - view absences and submit justifications."""
    template_name = "attendance/student_justifications.html"
    
    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["target_student_id"] = self.request.user.pk
        ctx["target_student_name"] = self.request.user.get_full_name() or self.request.user.username
        return ctx


class TeacherJustificationsPageView(LoginRequiredMixin, TemplateView):
    """Teacher justification page - view punctuality logs and submit justifications."""
    template_name = "attendance/teacher_justifications.html"    

# ---------------------------------------------------------------------------
# Unified My-Justifications (Student + Teacher share same URL + view)
# ---------------------------------------------------------------------------

class MyJustificationsPageView(LoginRequiredMixin, TemplateView):
    """
    Unified justification page for both Students and Teachers.
    Served at /attendance/my-justifications/.
    Role is detected automatically from request.user.
    """
    template_name = "attendance/my_justifications.html"

    def get_context_data(self, **kwargs):
        from apps.accounts.models import Role
        ctx = super().get_context_data(**kwargs)
        ctx["user_role"] = self.request.user.role
        ctx["is_teacher"] = self.request.user.role == Role.TEACHER
        ctx["is_student"] = self.request.user.role == Role.STUDENT
        ctx["user_id"] = self.request.user.pk
        ctx["user_full_name"] = (
            self.request.user.get_full_name() or self.request.user.username
        )
        return ctx

class DeptHeadTeacherAbsencesPageView(LoginRequiredMixin, TemplateView):
    """HTML page for the Department Head to view teacher absences."""
    template_name = "attendance/dept_head_teacher_absences.html"

    def dispatch(self, request, *args, **kwargs):
        from apps.accounts.models import Role
        if not request.user.is_authenticated:
            from django.contrib.auth.views import redirect_to_login
            return redirect_to_login(request.get_full_path())
        if request.user.role not in {Role.DEPT_HEAD, Role.ADMIN}:
            from django.http import HttpResponseForbidden
            return HttpResponseForbidden("Access restricted to Department Heads and Admins.")
        return super().dispatch(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        from apps.accounts.models import Role
        user = self.request.user
        ctx["page_title"] = "Teacher Absences"
        if user.role == Role.DEPT_HEAD:
            try:
                ctx["department"] = user.headed_department
            except Exception:
                ctx["department"] = None
        else:
            ctx["department"] = None
        return ctx


# ---------------------------------------------------------------------------
# Teacher Today Sessions — used by teacher dashboard
# (fixes the broken /api/attendance/teacher/today-sessions/ route)
# ---------------------------------------------------------------------------
class ManualAttendancePageView(LoginRequiredMixin, TemplateView):
    """
    HTML page for teacher to take manual attendance for a specific session.
    Renders the manual_attendance.html template with session context.
    """
    template_name = "attendance/manual_attendance.html"

    def dispatch(self, request, *args, **kwargs):
        from apps.accounts.models import Role
        if not request.user.is_authenticated:
            from django.contrib.auth.views import redirect_to_login
            return redirect_to_login(request.get_full_path())
        if request.user.role not in {Role.TEACHER, Role.ADMIN}:
            from django.http import HttpResponseForbidden
            return HttpResponseForbidden("Teacher or Admin access only.")
        return super().dispatch(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        session_id = self.kwargs.get('session_id')
        session = get_object_or_404(Session, pk=session_id)
        tt = session.timetable
        ctx.update({
            'session_id':   session.pk,
            'course_name':  tt.course.name,
            'session_type': tt.session_type,
            'start_time':   tt.start_time.strftime('%H:%M'),
            'end_time':     tt.end_time.strftime('%H:%M'),
            'session_date': tt.session_date.strftime('%d %B %Y'),
            'classroom':    tt.classroom.name if tt.classroom_id else '',
            'group_name':   tt.group.name if tt.group_id else '',
            'section_name': tt.section.name if tt.section_id else '',
            'attendance_submitted': session.attendance_submitted,
        })
        return ctx