# apps/analytics/views/dashboards.py

from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required
from django.contrib.auth.mixins import LoginRequiredMixin
from django.views.generic import TemplateView
from django.utils import timezone
from django.db.models import Count, Q, Exists, OuterRef

from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated

from apps.accounts.models import Role, Department, CustomUser
from apps.accounts.permissions import IsTeacher, IsAdmin
from apps.scheduling.models import Session
from apps.attendance.models import AttendanceRecord, AttendanceStatus


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------

def _analytics_context():
    return {'departments': Department.objects.all().order_by('name')}


# ---------------------------------------------------------------------------
# Page views — route users to their role-appropriate dashboard
# ---------------------------------------------------------------------------

@login_required
def main_dashboard(request):
    """Route the user to the correct dashboard based on their role."""
    role = request.user.role
    if role == Role.TEACHER:
        return redirect('analytics:teacher_dashboard')
    elif role == Role.STUDENT:
        return redirect('analytics:student_dashboard')
    elif role == Role.DEPT_HEAD:
        return redirect('analytics:department_dashboard')
    elif role == Role.EMPLOYEE:
        return redirect('employees:self_dashboard')
    # Admin, Section Head → main analytics dashboard
    return render(request, 'analytics/dashboard.html', {**_analytics_context(), 'user': request.user})


@login_required
def admin_dashboard(request):
    return render(request, 'analytics/dashboard.html', {**_analytics_context(), 'user': request.user})


def _bulk_at_risk_count(teacher_course_ids):
    """
    Compute at-risk student count using a single bulk DB query instead of
    calling get_student_status_overview() per student (which causes N×M queries).

    A student is "at-risk" if they have >= warn_unjustified unjustified absences
    OR >= warn_justified justified absences in ANY of the given courses.
    """
    from django.conf import settings
    from apps.attendance.models import (
        AttendanceRecord, AttendanceStatus, AbsenceJustification, JustificationStatus,
    )

    warn_unj = getattr(settings, 'ABSENCE_WARN_UNJUSTIFIED', 2)
    warn_j   = getattr(settings, 'ABSENCE_WARN_JUSTIFIED',   4)

    approved_just = AbsenceJustification.objects.filter(
        attendance_record=OuterRef('pk'),
        status=JustificationStatus.APPROVED,
    )

    # Single query: per (student, course) counts of justified & unjustified absences
    absence_agg = (
        AttendanceRecord.objects
        .filter(
            session__timetable__course_id__in=teacher_course_ids,
            status=AttendanceStatus.ABSENT,
        )
        .annotate(_justified=Exists(approved_just))
        .values('student_id', 'session__timetable__course_id')
        .annotate(
            justified=Count('id', filter=Q(_justified=True)),
            unjustified=Count('id', filter=Q(_justified=False)),
        )
    )

    at_risk_students = set()
    for row in absence_agg:
        if row['unjustified'] >= warn_unj or row['justified'] >= warn_j:
            at_risk_students.add(row['student_id'])

    return len(at_risk_students)


@login_required
def teacher_dashboard(request):
    """
    Teacher dashboard — renders immediately with server-side KPI context,
    then JS fills charts via fast API endpoints.
    """
    user = request.user
    if user.role == Role.STUDENT:
        return redirect('analytics:student_dashboard')

    from apps.academics.models import Enrollment
    from apps.scheduling.models import Timetable

    today = timezone.localdate()

    today_count = Session.objects.filter(
        timetable__teacher=user,
        timetable__session_date=today,
    ).count()

    teacher_course_ids = list(
        Timetable.objects.filter(teacher=user)
        .values_list('course_id', flat=True).distinct()
    )

    total_students = (
        Enrollment.objects
        .filter(course_id__in=teacher_course_ids, is_active=True)
        .values('student_id').distinct().count()
    )

    agg = (
        AttendanceRecord.objects
        .filter(session__timetable__teacher=user)
        .aggregate(
            total=Count('id'),
            present=Count('id', filter=Q(status=AttendanceStatus.PRESENT)),
        )
    )
    total_r = agg['total'] or 0
    attendance_rate = round((agg['present'] / total_r) * 100) if total_r > 0 else 0

    at_risk_count = _bulk_at_risk_count(teacher_course_ids)

    ctx = {
        'user': user,
        'today_count': today_count,
        'total_students': total_students,
        'attendance_rate': attendance_rate,
        'at_risk_count': at_risk_count,
    }
    return render(request, 'analytics/dashboards/teacher_dashboard.html', ctx)


@login_required
def student_dashboard(request):
    if request.user.role != Role.STUDENT:
        return redirect('analytics:teacher_dashboard')
    return render(request, 'analytics/dashboards/student.html', {'user': request.user})


@login_required
def department_dashboard(request):
    """
    Department Head dashboard — filters ALL data to the dept head's
    own department. Admin gets the full analytics dashboard with all departments.
    headed_department is a reverse OneToOne: access directly, catch if unset.
    """
    from apps.accounts.models import Role
    user = request.user

    if user.role == Role.DEPT_HEAD:
        # Get the dept head's own department (reverse OneToOne — not a manager)
        dept = None
        try:
            dept = user.headed_department
        except Exception:
            dept = None

        if dept is None:
            # No department assigned — show empty analytics
            return render(request, 'analytics/dashboard.html', {
                'departments': Department.objects.none(),
                'user': user,
                'dept_head_department_id': None,
                'dept_head_department_name': 'No department assigned',
            })
        return render(request, 'analytics/dashboard.html', {
            'departments': Department.objects.filter(pk=dept.pk),
            'user': user,
            'dept_head_department_id': dept.pk,
            'dept_head_department_name': dept.name,
        })

    # Admin and others see full dashboard
    return render(request, 'analytics/dashboard.html', {**_analytics_context(), 'user': user})


# ---------------------------------------------------------------------------
# Class-based page views (used by URL conf)
# ---------------------------------------------------------------------------

class AnalyticsDashboardPageView(LoginRequiredMixin, TemplateView):
    template_name = 'analytics/dashboard.html'

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx.update(_analytics_context())
        return ctx

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated:
            role = request.user.role
            if role == Role.TEACHER:
                return redirect('analytics:teacher_dashboard')
            elif role == Role.STUDENT:
                return redirect('analytics:student_dashboard')
            elif role == Role.DEPT_HEAD:
                return redirect('analytics:department_dashboard')
            elif role == Role.EMPLOYEE:
                return redirect('employees:self_dashboard')
        return super().dispatch(request, *args, **kwargs)


class TeacherDashboardPageView(LoginRequiredMixin, TemplateView):
    template_name = 'analytics/dashboards/teacher_dashboard.html'

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated and request.user.role == Role.STUDENT:
            return redirect('analytics:student_dashboard')
        return super().dispatch(request, *args, **kwargs)


class StudentDashboardPageView(LoginRequiredMixin, TemplateView):
    template_name = 'analytics/dashboards/student.html'

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated and request.user.role != Role.STUDENT:
            return redirect('analytics:teacher_dashboard')
        return super().dispatch(request, *args, **kwargs)


# ---------------------------------------------------------------------------
# Teacher Dashboard REST API endpoints
# Mounted under /api/analytics/teacher/ via analytics/api_urls.py
#
# These replace the old (non-existent) /api/attendance/dashboard/* routes
# that the teacher_dashboard.html template was calling and getting 404s on.
# ---------------------------------------------------------------------------

class TeacherDashboardStatsAPIView(APIView):
    """
    GET /api/analytics/teacher/stats/

    Returns summary KPI stats for the logged-in teacher's dashboard:
      - sessions_today    : int   — number of sessions today
      - total_students    : int   — unique students enrolled in teacher's courses
      - attendance_rate   : int   — % across all sessions ever taken
      - at_risk_count     : int   — students below attendance threshold
      - total_sessions_week: int  — sessions this week (for "week workload")

    What was wrong:
      The old endpoint /api/attendance/dashboard/stats/ never existed.
      This new endpoint is correctly wired in api_urls.py.
    """
    permission_classes = [IsAuthenticated]

    def get(self, request):
        user = request.user
        today = timezone.localdate()

        from apps.scheduling.models import Timetable
        from apps.academics.models import Enrollment
        from apps.attendance.models import AttendanceRecord, AttendanceStatus, AbsenceJustification, JustificationStatus
        from django.conf import settings as dj_settings

        # Sessions today
        sessions_today = Session.objects.filter(
            timetable__teacher=user,
            timetable__session_date=today,
        ).count()

        # Teacher's active courses
        teacher_course_ids = list(
            Timetable.objects
            .filter(teacher=user)
            .values_list('course_id', flat=True)
            .distinct()
        )

        # Total students
        total_students = (
            Enrollment.objects
            .filter(course_id__in=teacher_course_ids, is_active=True)
            .values('student_id')
            .distinct()
            .count()
        )

        # Overall attendance rate
        records = AttendanceRecord.objects.filter(session__timetable__teacher=user)
        total_records = records.count()
        present_records = records.filter(status=AttendanceStatus.PRESENT).count()
        attendance_rate = round((present_records / total_records) * 100) if total_records > 0 else 0

        # At-risk count — bulk query, no per-student Python loop
        from apps.attendance.models import AbsenceJustification, JustificationStatus
        from django.conf import settings as dj_settings
        warn_unj = getattr(dj_settings, 'ABSENCE_WARN_UNJUSTIFIED', 2)
        warn_j   = getattr(dj_settings, 'ABSENCE_WARN_JUSTIFIED',   4)
        approved_just = AbsenceJustification.objects.filter(
            attendance_record=OuterRef('pk'),
            status=JustificationStatus.APPROVED,
        )
        absence_agg = (
            AttendanceRecord.objects
            .filter(
                session__timetable__course_id__in=teacher_course_ids,
                status=AttendanceStatus.ABSENT,
            )
            .annotate(_justified=Exists(approved_just))
            .values('student_id', 'session__timetable__course_id')
            .annotate(
                justified=Count('id', filter=Q(_justified=True)),
                unjustified=Count('id', filter=Q(_justified=False)),
            )
        )
        at_risk_students = set()
        for row in absence_agg:
            if row['unjustified'] >= warn_unj or row['justified'] >= warn_j:
                at_risk_students.add(row['student_id'])
        at_risk_count = len(at_risk_students)

        # total_courses: union of courses taught via Timetable AND courses
        # where the teacher is the responsable (Course.teacher), matching the
        # same logic used by TeacherCoursesAPIView so the card is consistent.
        from apps.academics.models import Course as _Course
        responsable_ids = set(
            _Course.objects.filter(teacher=user).values_list('pk', flat=True)
        )
        total_courses = len(set(teacher_course_ids) | responsable_ids)

        return Response({
            'sessions_today': sessions_today,
            'total_students': total_students,
            'attendance_rate': attendance_rate,
            'at_risk_count': at_risk_count,
            'total_courses': total_courses,
        })


class TeacherTodaySessionsAPIView(APIView):
    """
    GET /api/analytics/teacher/today-sessions/

    Returns today's sessions for the logged-in teacher, shaped for
    the dashboard session list widget.

    What was wrong:
      The old endpoint /api/attendance/dashboard/today-sessions/ never existed.
      There IS a real endpoint at /api/scheduling/sessions/today/<teacher_id>/
      but it requires the teacher_id in the URL and was not used in the template.
      This new endpoint uses request.user, which is cleaner for the dashboard.
    """
    permission_classes = [IsAuthenticated]

    def get(self, request):
        from apps.scheduling.services import get_today_sessions_for_teacher
        user = request.user
        sessions = get_today_sessions_for_teacher(user)

        today = timezone.localtime()

        result = []
        for item in sessions:
            # Determine live status based on current time
            try:
                from datetime import datetime, time as dt_time
                start_str = item['start_time']  # "HH:MM"
                end_str = item['end_time']
                now_time = today.time()
                sh, sm = map(int, start_str.split(':'))
                eh, em = map(int, end_str.split(':'))
                start_t = dt_time(sh, sm)
                end_t = dt_time(eh, em)
                if now_time < start_t:
                    status = 'upcoming'
                elif now_time <= end_t:
                    status = 'ongoing'
                else:
                    status = 'completed'
            except Exception:
                status = 'upcoming'

            result.append({
                'id': item['id'],
                'course_name': item['course_name'],
                'session_type': item.get('session_type', ''),
                'room': item.get('room', ''),
                'group': item.get('cohort_label', ''),
                'start_time': item['start_time'],
                'end_time': item['end_time'],
                'attendance_taken': item.get('attendance_submitted', False),
                'teacher_absent': item.get('teacher_absent', False),
                'status': status,
            })

        return Response(result)


class TeacherAtRiskAPIView(APIView):
    """
    GET /api/analytics/teacher/at-risk/

    Returns students at risk (WARNING or EXCLUDED state) across all courses
    this teacher teaches. Scoped to only the teacher's own students.

    What was wrong:
      The old endpoint /api/attendance/dashboard/at-risk/ never existed.
      The real /api/attendance/students/at-risk/ requires department/specialty/
      level param and is too broad for a teacher dashboard.
    """
    permission_classes = [IsAuthenticated]

    def get(self, request):
        from apps.scheduling.models import Timetable
        from apps.academics.models import Enrollment
        from apps.attendance.models import CourseAbsenceState
        from apps.attendance.services import get_student_status_overview

        user = request.user

        teacher_course_ids = list(
            Timetable.objects
            .filter(teacher=user)
            .values_list('course_id', flat=True)
            .distinct()
        )

        enrolled_student_ids = list(
            Enrollment.objects
            .filter(course_id__in=teacher_course_ids, is_active=True)
            .values_list('student_id', flat=True)
            .distinct()
        )

        result = []
        for sid in enrolled_student_ids:
            try:
                student_obj = CustomUser.objects.select_related().get(pk=sid)
                overview = get_student_status_overview(student_obj)
                at_risk_courses = []
                for course_status in overview:
                    if course_status.get('state') in {
                        CourseAbsenceState.WARNING_UNJUSTIFIED,
                        CourseAbsenceState.WARNING_JUSTIFIED,
                        CourseAbsenceState.EXCLUDED,
                    }:
                        at_risk_courses.append(course_status.get('course_name', ''))

                if not at_risk_courses:
                    continue

                # Compute an approximate attendance rate for display
                total_abs = sum(
                    (c.get('unjustified', 0) + c.get('justified', 0))
                    for c in overview
                )
                max_allowed = sum(
                    (c.get('max_justified', 5) + c.get('max_unjustified', 3))
                    for c in overview
                )
                rate = round(max(0, ((max_allowed - total_abs) / max_allowed) * 100)) if max_allowed > 0 else 0

                initials = (
                    (student_obj.first_name[:1] if student_obj.first_name else '')
                    + (student_obj.last_name[:1] if student_obj.last_name else '')
                ).upper() or 'NA'

                result.append({
                    'id': student_obj.pk,
                    'full_name': student_obj.get_full_name() or student_obj.username,
                    'initials': initials,
                    'course': ', '.join(at_risk_courses[:2]),  # show up to 2 course names
                    'attendance_rate': rate,
                })
            except Exception:
                continue

        # Sort worst first
        result.sort(key=lambda r: r['attendance_rate'])
        return Response(result[:20])  # cap at 20 to keep the UI manageable


class TeacherWeeklyStatsAPIView(APIView):
    """
    GET /api/analytics/teacher/weekly-stats/

    Returns day-by-day attendance rates for the teacher's sessions
    over the current Algerian week (Sun–Sat).

    What was wrong:
      The old endpoint /api/attendance/dashboard/weekly-stats/ never existed.
      The template was falling back to hardcoded zeros for every day.
    """
    permission_classes = [IsAuthenticated]

    def get(self, request):
        from apps.scheduling.services import algerian_week_start, algerian_week_end
        from datetime import timedelta

        user = request.user
        today = timezone.localdate()
        week_start = algerian_week_start(today)
        week_end = algerian_week_end(today)

        # Build daily buckets for the week
        DAY_LABELS = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat']
        result = []

        current = week_start
        while current <= week_end:
            sessions_today = Session.objects.filter(
                timetable__teacher=user,
                timetable__session_date=current,
                attendance_submitted=True,
            )

            total_records = AttendanceRecord.objects.filter(
                session__timetable__teacher=user,
                session__timetable__session_date=current,
            ).count()

            present_records = AttendanceRecord.objects.filter(
                session__timetable__teacher=user,
                session__timetable__session_date=current,
                status=AttendanceStatus.PRESENT,
            ).count()

            rate = round((present_records / total_records) * 100) if total_records > 0 else 0

            result.append({
                'label': DAY_LABELS[current.weekday() % 7 if current.weekday() != 6 else 0],
                'date': current.isoformat(),
                'rate': rate,
                'is_today': current == today,
                'has_sessions': sessions_today.exists(),
            })
            current += timedelta(days=1)

        return Response(result)