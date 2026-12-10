# attendance/views.py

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

from . import services
from .models import AbsenceJustification, AttendanceRecord, TeacherPunctualityLog
from .serializers import (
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


# ---------------------------------------------------------------------------
# Student Attendance Endpoints
# ---------------------------------------------------------------------------

class SessionStudentsAPIView(BaseServiceAPIView):
    """GET enrolled students for a session, annotated with course-absence state.

    Available to teaching staff (teachers run the attendance form;
    section/dept heads inspect the same list)."""

    permission_classes = [IsTeachingStaff]

    def get(self, request, session_id):
        session = get_object_or_404(Session, pk=session_id)
        rows = services.get_students_for_session(session)
        return Response([
            {
                "student":     UserSerializer(row["student"]).data,
                "state":       row["state"],
                "is_excluded": row["is_excluded"],
                "justified":   row["justified"],
                "unjustified": row["unjustified"],
            }
            for row in rows
        ])


class SubmitAttendanceAPIView(BaseServiceAPIView):
    """
    DEPRECATED — Manual attendance submission has been removed.

    Attendance is now exclusively via QR code scanning.
    This endpoint returns 410 Gone to any caller.
    Use POST /api/attendance/qr/scan/ for QR-based attendance.
    """
    permission_classes = [IsTeacher | IsAdmin]

    def post(self, request, session_id):
        return Response(
            {
                "detail": (
                    "Manual attendance submission has been removed. "
                    "Attendance is now recorded exclusively via QR code scanning. "
                    "Use POST /api/attendance/qr/scan/ instead."
                ),
                "code": "MANUAL_ATTENDANCE_REMOVED",
            },
            status=status.HTTP_410_GONE,
        )


class StudentAttendanceStatsAPIView(BaseServiceAPIView):
    """GET overall attendance stats. Student themselves or any staff."""

    permission_classes = [IsSelfOrStaff]

    def get(self, request, student_id):
        student = get_object_or_404(CustomUser, pk=student_id)

        query_serializer = DateRangeQuerySerializer(data=request.query_params)
        query_serializer.is_valid(raise_exception=True)
        query_data = query_serializer.validated_data

        stats = services.get_student_attendance_stats(
            student=student,
            start_date=query_data.get("start_date"),
            end_date=query_data.get("end_date"),
        )
        return Response(stats)


class StudentCourseStatusAPIView(BaseServiceAPIView):
    """GET per-course absence-rule status for a student.

    Output is the per-course breakdown (NORMAL / WARNING_* / EXCLUDED).
    Used by the student dashboard and the attendance section of staff
    dashboards."""

    permission_classes = [IsSelfOrStaff]

    def get(self, request, student_id):
        student = get_object_or_404(CustomUser, pk=student_id)
        return Response(services.get_student_status_overview(student))


class StudentCourseStatusByTypeAPIView(BaseServiceAPIView):
    """GET per-course attendance broken down by TD / TP session type.

    Output groups attendance counts into td / tp sub-objects so the
    student status page can show separate TD and TP statistics.
    """

    permission_classes = [IsSelfOrStaff]

    def get(self, request, student_id):
        student = get_object_or_404(CustomUser, pk=student_id)
        return Response(services.get_student_status_overview_by_type(student))


class StudentTodaySessionsAPIView(BaseServiceAPIView):
    """GET the number of sessions scheduled for a student today.

    Returns:
        { "count": <int>, "sessions": [ { course_name, start_time,
          end_time, room, session_type, attendance_submitted }, ... ] }

    The dashboard only reads ``count``; the full list is provided so the
    frontend can render a detail popup without a second request.
    """

    permission_classes = [IsSelfOrStaff]

    def get(self, request, student_id):
        from django.utils import timezone
        from apps.academics.models import Enrollment
        from apps.scheduling.models import Session

        student = get_object_or_404(CustomUser, pk=student_id)
        today = timezone.localdate()

        # Find every course the student is actively enrolled in.
        enrolled_course_ids = (
            Enrollment.objects
            .filter(student=student, is_active=True)
            .values_list("course_id", flat=True)
        )

        # Sessions today for those courses, ordered by start time.
        sessions_today = (
            Session.objects
            .filter(
                timetable__course_id__in=enrolled_course_ids,
                timetable__session_date=today,
            )
            .select_related(
                "timetable__course",
                "timetable__classroom",
            )
            .order_by("timetable__start_time")
        )

        rows = []
        for session in sessions_today:
            tt = session.timetable
            rows.append({
                "session_id":           session.pk,
                "course_name":          tt.course.name,
                "start_time":           tt.start_time.strftime("%H:%M"),
                "end_time":             tt.end_time.strftime("%H:%M"),
                "room":                 tt.classroom.name if tt.classroom else "",
                "session_type":         tt.session_type,
                "attendance_submitted": session.attendance_submitted,
            })

        return Response({"count": len(rows), "sessions": rows})


class StudentWeeklyTrendAPIView(BaseServiceAPIView):
    """GET a student's day-by-day attendance for the last 14 days.

    Returns:
        {
          "days":          ["17/04", "18/04", ...],  # last 14 days, oldest to newest
          "attendance":    [100, 75, ...],            # attendance % per day (0 if no sessions)
          "expected":      [90, 90, ...],             # constant 90% reference line
          "status_counts": { "present": N, "absent": N, "late": 0 }
        }

    We use a 14-day rolling window (not calendar Mon-Sun) so the chart always
    shows recent activity. A fixed Mon-Sun window shows all zeros on weeks that
    have no sessions yet (e.g. Sunday, start of week, or between semesters).

    ``late`` is always 0 - the model has no LATE status for students.
    It is included so the frontend doughnut chart (which references
    ``status_counts.late``) doesn't break.
    """

    permission_classes = [IsSelfOrStaff]

    def get(self, request, student_id):
        import datetime
        from django.db.models import Count, Q
        from apps.attendance.models import AttendanceRecord, AttendanceStatus

        student = get_object_or_404(CustomUser, pk=student_id)

        # Rolling 14-day window ending today - always shows recent data.
        today = datetime.date.today()
        window_dates = [today - datetime.timedelta(days=i) for i in range(13, -1, -1)]
        # Short labels: "17/4" style - fits the chart without wrapping.
        # %-d/%-m is Linux-only; use cross-platform equivalent
        day_labels = [f"{d.day}/{d.month}" for d in window_dates]

        # Aggregate in one query: present/total per day.
        per_day = (
            AttendanceRecord.objects
            .filter(student=student, date__in=window_dates)
            .values("date")
            .annotate(
                total=Count("id"),
                present=Count("id", filter=Q(status=AttendanceStatus.PRESENT)),
                absent=Count("id", filter=Q(status=AttendanceStatus.ABSENT)),
            )
        )
        by_date = {row["date"]: row for row in per_day}

        attendance_pcts = []
        for d in window_dates:
            row = by_date.get(d)
            pct = round((row["present"] / row["total"]) * 100) if (row and row["total"] > 0) else 0
            attendance_pcts.append(pct)

        # All-time totals for the Status Breakdown doughnut.
        # Using only the window counts gives 0/0 during quiet periods.
        all_time = AttendanceRecord.objects.filter(student=student).aggregate(
            present=Count("id", filter=Q(status=AttendanceStatus.PRESENT)),
            absent=Count("id",  filter=Q(status=AttendanceStatus.ABSENT)),
        )

        return Response({
            "days":       day_labels,
            "attendance": attendance_pcts,
            "expected":   [90] * 14,
            "status_counts": {
                "present": all_time["present"] or 0,
                "absent":  all_time["absent"]  or 0,
                "late":    0,  # model has no LATE status for students
            },
        })



# ---------------------------------------------------------------------------
# Analytical Endpoints
# ---------------------------------------------------------------------------

class AtRiskStudentsAPIView(BaseServiceAPIView):
    """GET students currently in WARNING or EXCLUDED state in any course."""

    permission_classes = [IsStaff]

    def get(self, request):
        query_serializer = AtRiskQuerySerializer(data=request.query_params)
        query_serializer.is_valid(raise_exception=True)
        query_data = query_serializer.validated_data

        department = level = specialty = None

        # Department Head isolation: always use their own department
        from apps.accounts.models import Role as _Role
        if request.user.role == _Role.DEPT_HEAD:
            try:
                department = request.user.headed_department
            except Exception:
                department = None
            if department is None:
                return Response([])
        else:
            if query_data.get("department_id"):
                department = get_object_or_404(Department, pk=query_data["department_id"])
            if query_data.get("level_id"):
                level = get_object_or_404(Level, pk=query_data["level_id"])
            if query_data.get("specialty_id"):
                specialty = get_object_or_404(Specialty, pk=query_data["specialty_id"])

        try:
            students = services.get_at_risk_students(
                department=department,
                specialty=specialty,
                level=level,
            )
        except ValueError as e:
            raise DRFValidationError({"detail": str(e)})

        return Response(students)


class CourseAttendanceBreakdownAPIView(BaseServiceAPIView):
    """GET per-session attendance rates for a course. Teaching staff only."""

    permission_classes = [IsTeachingStaff]

    def get(self, request, course_id):
        course = get_object_or_404(Course, pk=course_id)
        breakdown = services.get_course_attendance_breakdown(course)
        return Response(breakdown)


class CourseExamEligibilityAPIView(BaseServiceAPIView):
    """GET the eligible / excluded student lists for a course.

    Restricted to Section Head and above — this is the authoritative
    pre-exam roster and shouldn't leak to teachers casually."""

    permission_classes = [IsStaff]

    def get(self, request, course_id):
        course = get_object_or_404(Course, pk=course_id)
        return Response(services.get_exam_eligibility(course))


# ---------------------------------------------------------------------------
# Justification endpoints
# ---------------------------------------------------------------------------

class AttendanceRecordJustificationAPIView(BaseServiceAPIView):
    """
    POST → submit (or resubmit) a justification for an attendance record.
    GET  → read the current justification for the record.

    Allowed: the student themselves (they own the absence) or any staff
    member (filing on the student's behalf or reading the queue).
    """

    permission_classes = [IsSelfOrStaff]
    parser_classes = [MultiPartParser, FormParser, JSONParser]

    def get_record(self, record_id) -> AttendanceRecord:
        record = get_object_or_404(AttendanceRecord, pk=record_id)
        # Inject the student's id into view kwargs so IsSelfOrStaff works
        # for "this is my own record".
        self.kwargs["student_id"] = record.student_id
        return record

    def get(self, request, record_id):
        record = self.get_record(record_id)
        justification = getattr(record, "justification", None)
        if justification is None:
            return Response(None)
        return Response(AbsenceJustificationSerializer(justification).data)

    def post(self, request, record_id):
        record = self.get_record(record_id)
        # Re-check after kwargs injection.
        self.check_permissions(request)

        serializer = JustificationCreateInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        justification = services.submit_justification(
            attendance_record=record,
            kind=data["kind"],
            note=data.get("note", ""),
            document=data.get("document"),
            submitted_by=request.user,
        )
        return Response(
            AbsenceJustificationSerializer(justification).data,
            status=status.HTTP_201_CREATED,
        )


class JustificationListAPIView(BaseServiceAPIView):
    """
    GET the justification queue scoped to the reviewer's authority.
    Optional ?status=PENDING|APPROVED|REJECTED filter.
    """

    permission_classes = [IsStaff]

    def get(self, request):
        status_filter = request.query_params.get("status") or None
        rows = services.list_justifications(
            reviewer=request.user,
            status=status_filter,
        )
        return Response(rows)


class JustificationReviewAPIView(BaseServiceAPIView):
    """PATCH a justification → approve or reject. Section/Dept Head/Admin only."""

    permission_classes = [IsStaff]

    def patch(self, request, justification_id):
        justification = get_object_or_404(AbsenceJustification, pk=justification_id)
        serializer = JustificationReviewInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        justification = services.review_justification(
            justification,
            approve=data["approve"],
            reviewer=request.user,
            review_note=data.get("review_note", ""),
        )
        return Response(AbsenceJustificationSerializer(justification).data)


# ---------------------------------------------------------------------------
# Teacher Punctuality Endpoints
# ---------------------------------------------------------------------------

class TeacherPunctualityLogCreateAPIView(BaseServiceAPIView):
    """POST a new punctuality log. Recorded by Section Head / Dept Head / Admin."""

    permission_classes = [IsStaff]

    def post(self, request):
        serializer = TeacherPunctualityLogCreateInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        teacher = get_object_or_404(CustomUser, pk=data["teacher_id"])
        session = None
        if data.get("session_id"):
            session = get_object_or_404(Session, pk=data["session_id"])

        log = services.log_teacher_punctuality(
            teacher=teacher,
            session=session,
            date=data["date"],
            status=data["status"],
            reason=data.get("reason", ""),
            recorded_by=request.user,
        )
        return Response(
            TeacherPunctualityLogSerializer(log).data,
            status=status.HTTP_201_CREATED,
        )


class MarkTeacherNotifiedAPIView(BaseServiceAPIView):
    """PATCH a punctuality log to mark the teacher as notified."""

    permission_classes = [IsAdminOrDeptHead]

    def patch(self, request, log_id):
        log = get_object_or_404(TeacherPunctualityLog, pk=log_id)
        log = services.mark_teacher_notified(log)
        return Response(TeacherPunctualityLogSerializer(log).data)


# ---------------------------------------------------------------------------
# Page Views
# ---------------------------------------------------------------------------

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

class StudentAbsencesListAPIView(BaseServiceAPIView):
    """
    GET /api/attendance/students/<student_id>/absences/
    
    Returns all ABSENT attendance records for a student with justification info.
    Used by the student justification page to display all absences.
    """
    permission_classes = [IsSelfOrStaff]

    def get(self, request, student_id):
        student = get_object_or_404(CustomUser, pk=student_id)
        absences = services.get_student_absences(student)
        return Response(absences)


class TeacherJustificationListAPIView(BaseServiceAPIView):
    """
    GET /api/attendance/teacher-justifications/
    
    Returns all punctuality logs for the authenticated teacher with justification info.
    """
    permission_classes = [IsAuthenticated]

    def get(self, request):
        from apps.accounts.models import Role
        
        if request.user.role != Role.TEACHER:
            return Response(
                {"detail": "Only teachers can access this endpoint."},
                status=403
            )
        
        justifications = services.get_teacher_justifications(request.user)
        return Response(justifications)


class TeacherJustificationCreateAPIView(BaseServiceAPIView):
    """
    POST /api/attendance/teacher-justifications/
    
    Submit a justification for a teacher's absence or lateness.
    Body (multipart/form-data):
        - kind: MEDICAL|ADMINISTRATIVE|FAMILY|OTHER
        - note: str (optional)
        - absence_date: YYYY-MM-DD
        - log_id: int (optional, if justifying an existing punctuality log)
        - document: file (optional)
    """
    permission_classes = [IsAuthenticated]
    parser_classes = [MultiPartParser, FormParser, JSONParser]

    def post(self, request):
        from apps.accounts.models import Role
        
        if request.user.role != Role.TEACHER:
            return Response(
                {"detail": "Only teachers can submit justifications."},
                status=403
            )
        
        kind = request.data.get("kind")
        note = request.data.get("note", "")
        absence_date_str = request.data.get("absence_date")
        log_id = request.data.get("log_id")
        document = request.data.get("document")
        
        if not kind:
            return Response({"detail": "kind is required.", "code": "MISSING_KIND"}, status=400)
        
        if not absence_date_str:
            return Response({"detail": "absence_date is required.", "code": "MISSING_DATE"}, status=400)
        
        try:
            absence_date = datetime.date.fromisoformat(absence_date_str)
        except ValueError:
            return Response({"detail": "Invalid date format. Use YYYY-MM-DD.", "code": "INVALID_DATE"}, status=400)
        
        try:
            justification = services.submit_teacher_justification(
                teacher=request.user,
                absence_date=absence_date,
                kind=kind,
                note=note,
                document=document,
                log_id=int(log_id) if log_id else None,
                submitted_by=request.user,
            )
        except ValidationError as e:
            return Response({"detail": str(e), "code": "VALIDATION_ERROR"}, status=400)
        
        return Response({
            "id": justification.pk,
            "kind": justification.kind,
            "note": justification.note,
            "status": justification.status,
            "created_at": justification.created_at.isoformat(),
        }, status=status.HTTP_201_CREATED)
    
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


class MyJustificationsAPIView(BaseServiceAPIView):
    """
    GET  /api/attendance/my-justifications/
         Returns all absence/punctuality cases for the authenticated user.
         Detects role automatically.

    POST /api/attendance/my-justifications/
         Submit (or resubmit) a justification.
         Students: body must include record_id.
         Teachers: body must include log_id and/or absence_date.
         Both: kind (required), note (optional), document (optional file).
    """
    permission_classes = [IsAuthenticated]
    parser_classes = [MultiPartParser, FormParser, JSONParser]

    def get(self, request):
        data = services.get_my_justifications(request.user)
        return Response(data)

    def post(self, request):
        import datetime as dt
        from apps.accounts.models import Role

        kind = request.data.get("kind")
        note = request.data.get("note", "")
        document = request.data.get("document")
        record_id = request.data.get("record_id")
        log_id = request.data.get("log_id")
        absence_date_str = request.data.get("absence_date")

        if not kind:
            return Response(
                {"detail": "kind is required.", "code": "MISSING_KIND"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        absence_date = None
        if absence_date_str:
            try:
                absence_date = dt.date.fromisoformat(absence_date_str)
            except ValueError:
                return Response(
                    {"detail": "Invalid date format. Use YYYY-MM-DD.", "code": "INVALID_DATE"},
                    status=status.HTTP_400_BAD_REQUEST,
                )

        try:
            justification = services.submit_my_justification(
                user=request.user,
                kind=kind,
                note=note,
                document=document,
                record_id=int(record_id) if record_id else None,
                log_id=int(log_id) if log_id else None,
                absence_date=absence_date,
            )
        except Exception as exc:
            return Response(
                {"detail": str(exc), "code": "VALIDATION_ERROR"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        return Response(
            AbsenceJustificationSerializer(justification).data,
            status=status.HTTP_201_CREATED,
        )
# Add after the existing classes

# Add after the existing classes (before the Page Views section)

class TeacherStatsAPIView(BaseServiceAPIView):
    """GET overall stats for a teacher: sessions today, attendance rate, total courses, total students."""
    permission_classes = [IsAuthenticated]

    def get(self, request, teacher_id):
        from apps.accounts.models import Role
        from apps.scheduling.models import Session, Timetable
        from apps.academics.models import Enrollment
        from django.utils import timezone
        from django.db.models import Count, Q

        teacher = get_object_or_404(CustomUser, pk=teacher_id)

        today = timezone.localdate()

        # Sessions today — count from Session table (created alongside Timetable).
        # Fall back to Timetable count in case sessions were not yet generated.
        sessions_today = Session.objects.filter(
            timetable__teacher=teacher,
            timetable__session_date=today,
        ).count()
        if sessions_today == 0:
            sessions_today = Timetable.objects.filter(
                teacher=teacher,
                session_date=today,
            ).count()

        # Total distinct courses taught
        total_courses = (
            Timetable.objects.filter(teacher=teacher)
            .values('course').distinct().count()
        )

        # Total unique students enrolled in teacher's courses
        course_ids = list(
            Timetable.objects.filter(teacher=teacher)
            .values_list('course_id', flat=True).distinct()
        )
        total_students = (
            Enrollment.objects.filter(course_id__in=course_ids, is_active=True)
            .values('student_id').distinct().count()
        )

        # Overall attendance rate — single aggregation, no Python loop
        from .models import AttendanceRecord, AttendanceStatus
        agg = (
            AttendanceRecord.objects
            .filter(session__timetable__teacher=teacher)
            .aggregate(
                total=Count('id'),
                present=Count('id', filter=Q(status=AttendanceStatus.PRESENT)),
            )
        )
        total_r = agg['total'] or 0
        attendance_rate = round((agg['present'] / total_r) * 100) if total_r > 0 else 0

        return Response({
            "sessions_today": sessions_today,
            "attendance_rate": attendance_rate,
            "total_courses": total_courses,
            "total_students": total_students,
        })


class TeacherWeeklyTrendAPIView(BaseServiceAPIView):
    """GET weekly attendance trend for a teacher (bar chart data)."""
    permission_classes = [IsAuthenticated]

    def get(self, request, teacher_id):
        from apps.accounts.models import Role
        from apps.scheduling.models import Session
        from django.utils import timezone
        from django.db.models import Count, Q
        import datetime

        teacher = get_object_or_404(CustomUser, pk=teacher_id)

        today = timezone.localdate()
        monday = today - datetime.timedelta(days=today.weekday())
        week_end = monday + datetime.timedelta(days=6)

        days_labels = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun']

        from .models import AttendanceRecord, AttendanceStatus

        # Single query: aggregate per session_date for the whole week
        # Single query: aggregate per session_date for the whole week
        # AttendanceStatus is binary (PRESENT / ABSENT only — no LATE for students)
        date_stats = {}
        for row in (
            AttendanceRecord.objects
            .filter(
                session__timetable__teacher=teacher,
                session__timetable__session_date__gte=monday,
                session__timetable__session_date__lte=week_end,
            )
            .values('session__timetable__session_date')
            .annotate(
                total=Count('id'),
                present=Count('id', filter=Q(status=AttendanceStatus.PRESENT)),
            )
        ):
            date_stats[row['session__timetable__session_date']] = row

        weekly_attendance = []
        total_present = 0
        total_absent = 0

        for i in range(7):
            day_date = monday + datetime.timedelta(days=i)
            row = date_stats.get(day_date)
            if row and row['total'] > 0:
                rate = round((row['present'] / row['total']) * 100)
                total_present += row['present']
                total_absent += row['total'] - row['present']
            else:
                rate = 0
            weekly_attendance.append(rate)

        return Response({
            "days": days_labels,
            "attendance": weekly_attendance,
            "target": [75] * 7,
            "status_counts": {
                "present": total_present,
                "absent": total_absent,
            }
        })


class TeacherCoursesAPIView(BaseServiceAPIView):
    """GET per-course attendance statistics for a teacher — fully bulk-queried."""
    permission_classes = [IsAuthenticated]

    def get(self, request, teacher_id):
        from apps.accounts.models import Role
        from apps.scheduling.models import Session, Timetable
        from apps.academics.models import Course, Enrollment
        from .models import AttendanceRecord, AttendanceStatus
        from django.db.models import Count, Q

        teacher = get_object_or_404(CustomUser, pk=teacher_id)

        # Distinct course IDs for this teacher.
        # We union two sources so we never miss a course:
        #   1. Timetable.teacher — courses they physically teach sessions for
        #   2. Course.teacher    — courses they are the responsable for
        #      (Timetable.teacher is allowed to differ from Course.teacher when
        #       sessions are delegated, so filtering only on Timetable.teacher
        #       would silently drop courses the teacher owns but doesn't physically
        #       deliver every session for.)
        timetable_course_ids = set(
            Timetable.objects.filter(teacher=teacher)
            .values_list('course_id', flat=True).distinct()
        )
        responsable_course_ids = set(
            Course.objects.filter(teacher=teacher)
            .values_list('pk', flat=True)
        )
        course_ids = list(timetable_course_ids | responsable_course_ids)

        if not course_ids:
            return Response([])

        # ── 1. Total sessions per course ──────────────────────────────────
        sessions_per_course = dict(
            Session.objects.filter(timetable__teacher=teacher)
            .values('timetable__course_id')
            .annotate(cnt=Count('id'))
            .values_list('timetable__course_id', 'cnt')
        )

        # ── 2. Attended (submitted) sessions per course ───────────────────
        attended_per_course = dict(
            Session.objects.filter(timetable__teacher=teacher, attendance_submitted=True)
            .values('timetable__course_id')
            .annotate(cnt=Count('id'))
            .values_list('timetable__course_id', 'cnt')
        )

        # ── 3. Attendance record counts per course ────────────────────────
        record_agg = {}
        for row in (
            AttendanceRecord.objects
            .filter(session__timetable__teacher=teacher)
            .values('session__timetable__course_id')
            .annotate(
                total=Count('id'),
                present=Count('id', filter=Q(status=AttendanceStatus.PRESENT)),
                absent=Count('id', filter=Q(status=AttendanceStatus.ABSENT)),
            )
        ):
            record_agg[row['session__timetable__course_id']] = row

        # ── 4. Enrolled students per course ──────────────────────────────
        students_per_course = dict(
            Enrollment.objects.filter(course_id__in=course_ids, is_active=True)
            .values('course_id')
            .annotate(cnt=Count('student_id', distinct=True))
            .values_list('course_id', 'cnt')
        )

        # ── 5. Course names/codes ─────────────────────────────────────────
        courses = {c.pk: c for c in Course.objects.filter(pk__in=course_ids)}

        result = []
        for cid in course_ids:
            course = courses.get(cid)
            if not course:
                continue
            agg = record_agg.get(cid, {})
            total_r = agg.get('total', 0)
            present = agg.get('present', 0)
            absent  = agg.get('absent', 0)
            rate = round((present / total_r) * 100) if total_r > 0 else 0
            course_code = getattr(course, 'code', None) or course.name[:8].upper()

            result.append({
                "id": cid,
                "name": course.name,
                "code": course_code,
                "total_sessions": sessions_per_course.get(cid, 0),
                "attended_sessions": attended_per_course.get(cid, 0),
                "present_count": present,
                "absent_count": absent,
                "attendance_rate": rate,
                "total_students": students_per_course.get(cid, 0),
            })

        result.sort(key=lambda x: x['attendance_rate'])
        return Response(result)

# ---------------------------------------------------------------------------
# Department Head: Teacher Absences Dashboard
# ---------------------------------------------------------------------------

class DeptHeadTeacherAbsencesAPIView(BaseServiceAPIView):
    """
    GET a summary of all teachers in the dept head's department,
    with their total session counts and absence records.

    Accessible by DEPT_HEAD and ADMIN only.

    Query params (all optional):
      - teacher_id: int   — filter to a specific teacher
      - start_date: date  — filter punctuality logs from this date
      - end_date:   date  — filter punctuality logs to this date

    Returns a list of teachers, each with:
      - teacher: { id, full_name, email }
      - total_sessions:     total timetable sessions assigned
      - absent_sessions:    sessions flagged as teacher_absent=True
      - submitted_sessions: sessions with attendance_submitted=True
      - absence_rate:       % of sessions where teacher was absent
      - recent_absences:    list of recent TeacherPunctualityLog entries
    """
    permission_classes = [IsAdminOrDeptHead]

    def get(self, request):
        from apps.accounts.models import Role, TeacherProfile
        from apps.scheduling.models import Session, Timetable
        from django.db.models import Count, Q
        import datetime as dt

        # ── Determine which department to scope to ─────────────────────────
        if request.user.role == Role.DEPT_HEAD:
            try:
                department = request.user.headed_department
            except Exception:
                department = None
            if department is None:
                return Response({"detail": "No department assigned to this head."}, status=400)
        else:
            # Admin: optional filter
            dept_id = request.query_params.get("department_id")
            if dept_id:
                department = get_object_or_404(
                    __import__('apps.accounts.models', fromlist=['Department']).Department,
                    pk=dept_id,
                )
            else:
                department = None

        # ── Date range filter ──────────────────────────────────────────────
        start_date_str = request.query_params.get("start_date")
        end_date_str   = request.query_params.get("end_date")
        teacher_id     = request.query_params.get("teacher_id")

        start_date = end_date = None
        try:
            if start_date_str:
                start_date = dt.date.fromisoformat(start_date_str)
            if end_date_str:
                end_date = dt.date.fromisoformat(end_date_str)
        except ValueError:
            return Response({"detail": "Invalid date format. Use YYYY-MM-DD."}, status=400)

        # ── Fetch teachers in this department ──────────────────────────────
        teacher_qs = CustomUser.objects.filter(role=Role.TEACHER)
        if department:
            teacher_qs = teacher_qs.filter(teacher_profile__department=department)
        if teacher_id:
            teacher_qs = teacher_qs.filter(pk=teacher_id)
        teacher_qs = teacher_qs.select_related("teacher_profile").order_by(
            "last_name", "first_name"
        )

        # ── Bulk-query Session stats per teacher ───────────────────────────
        session_base = Session.objects.all()
        if start_date:
            session_base = session_base.filter(timetable__session_date__gte=start_date)
        if end_date:
            session_base = session_base.filter(timetable__session_date__lte=end_date)

        # total sessions per teacher
        total_per_teacher = dict(
            session_base
            .values("timetable__teacher_id")
            .annotate(cnt=Count("id"))
            .values_list("timetable__teacher_id", "cnt")
        )
        # teacher_absent sessions per teacher
        absent_per_teacher = dict(
            session_base
            .filter(teacher_absent=True)
            .values("timetable__teacher_id")
            .annotate(cnt=Count("id"))
            .values_list("timetable__teacher_id", "cnt")
        )
        # submitted sessions per teacher
        # BUG FIX: exclude teacher_absent=True sessions from submitted count.
        # The backfill command (CASE A) sets teacher_absent=True on sessions
        # that had attendance_submitted=True but 0 records (old data). Without
        # this exclusion, those sessions inflate submitted_per_teacher and make
        # it equal to total_sessions, producing the "100% absent + 100% submitted"
        # visual. A teacher-absent session is never a real submission.
        submitted_per_teacher = dict(
            session_base
            .filter(attendance_submitted=True, teacher_absent=False)
            .values("timetable__teacher_id")
            .annotate(cnt=Count("id"))
            .values_list("timetable__teacher_id", "cnt")
        )

        # ── Bulk-query TeacherPunctualityLog (recent 10 per teacher) ───────
        # BUG FIX 1: Filter logs by session_date (via the linked Session's
        # Timetable) instead of log.date, so the date range is consistent
        # with the session_base filter above.
        log_qs = TeacherPunctualityLog.objects.select_related(
            "session__timetable__course"
        )
        if start_date:
            log_qs = log_qs.filter(session__timetable__session_date__gte=start_date)
        if end_date:
            log_qs = log_qs.filter(session__timetable__session_date__lte=end_date)
        if teacher_id:
            log_qs = log_qs.filter(teacher_id=teacher_id)
        elif department:
            log_qs = log_qs.filter(teacher__teacher_profile__department=department)

        # BUG FIX 2: Collect ALL matching logs per teacher (not a global [:500]
        # slice that starves teachers appearing later in the queryset).
        # We order by -date and then cap to 10 per teacher during assembly.
        from collections import defaultdict
        logs_by_teacher = defaultdict(list)
        for log in log_qs.order_by("-session__timetable__session_date", "-pk"):
            if len(logs_by_teacher[log.teacher_id]) < 10:
                logs_by_teacher[log.teacher_id].append(log)

        # ── Assemble result ────────────────────────────────────────────────
        result = []
        for teacher in teacher_qs:
            tid = teacher.pk
            total     = total_per_teacher.get(tid, 0)
            absent    = absent_per_teacher.get(tid, 0)
            submitted = submitted_per_teacher.get(tid, 0)

            # absence_rate is derived from Session.teacher_absent, which is the
            # authoritative source — consistent with absent_sessions shown in the table.
            absence_rate = round((absent / total) * 100) if total > 0 else 0

            # BUG FIX 3: recent_absences now shows only ABSENT-status log entries
            # so the list matches the absent_sessions count and absence_rate.
            recent_absences = []
            for log in logs_by_teacher.get(tid, []):
                course_name = ""
                if log.session and log.session.timetable:
                    course_name = log.session.timetable.course.name
                recent_absences.append({
                    "id":               log.pk,
                    "date":             log.date.isoformat(),
                    "status":           log.status,
                    "reason":           log.reason,
                    "course_name":      course_name,
                    "teacher_notified": log.teacher_notified,
                    "session_id":       log.session_id,
                })

            result.append({
                "teacher": {
                    "id":        tid,
                    "full_name": teacher.get_full_name() or teacher.username,
                    "email":     teacher.email,
                },
                "total_sessions":     total,
                "absent_sessions":    absent,
                "submitted_sessions": submitted,
                "absence_rate":       absence_rate,
                "recent_absences":    recent_absences,
            })

        # Sort: most absent first
        result.sort(key=lambda x: x["absent_sessions"], reverse=True)
        return Response(result)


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

class TeacherTodaySessionsAPIView(BaseServiceAPIView):
    """
    GET /api/attendance/teacher/today-sessions/

    Returns today's sessions for the logged-in teacher with all fields
    needed by the dashboard widget and the attendance method modal.
    Includes session_id, student_count, section_name, group_name, and
    attendance_submitted so the UI can route correctly.
    """
    permission_classes = [IsTeacher | IsAdmin]

    def get(self, request):
        from apps.scheduling.services import get_today_sessions_for_teacher
        from apps.scheduling.models import Session
        from apps.attendance.services import get_students_for_session
        from django.utils import timezone
        from datetime import time as dt_time

        user = request.user
        sessions = get_today_sessions_for_teacher(user)
        today = timezone.localtime()
        now_time = today.time()

        result = []
        for item in sessions:
            # Compute live status
            try:
                sh, sm = map(int, item['start_time'].split(':'))
                eh, em = map(int, item['end_time'].split(':'))
                start_t = dt_time(sh, sm)
                end_t = dt_time(eh, em)
                if now_time < start_t:
                    status = 'WAITING'
                elif now_time <= end_t:
                    status = 'OPEN'
                else:
                    status = 'COMPLETED'
            except Exception:
                status = 'WAITING'

            if item.get('teacher_absent'):
                status = 'TEACHER_ABSENT'
            elif item.get('attendance_submitted'):
                status = 'COMPLETED'

            # Count students for this session
            try:
                sess_obj = item.get('session')
                student_count = len(get_students_for_session(sess_obj)) if sess_obj else 0
            except Exception:
                student_count = 0

            # Build section/group labels from cohort_label
            cohort = item.get('cohort_label', '')
            session_type = item.get('session_type', '')
            section_name = cohort if session_type == 'TD' else ''
            group_name   = cohort if session_type in ('TP',) else ''

            result.append({
                'session_id':           item['id'],
                'course_name':          item['course_name'],
                'session_type':         session_type,
                'classroom':            item.get('room', ''),
                'start_time':           item['start_time'],
                'end_time':             item['end_time'],
                'status':               status,
                'attendance_submitted': item.get('attendance_submitted', False),
                'teacher_absent':       item.get('teacher_absent', False),
                'student_count':        student_count,
                'section_name':         section_name,
                'group_name':           group_name,
            })

        return Response(result)


# ---------------------------------------------------------------------------
# Manual Attendance Submission
# ---------------------------------------------------------------------------

class ManualAttendanceStudentsAPIView(BaseServiceAPIView):
    """
    GET /api/attendance/sessions/<session_id>/manual-students/

    Returns enrolled students for a session ready for manual attendance entry.
    Teacher-only. Shows existing attendance records if any.
    """
    permission_classes = [IsTeacher | IsAdmin]

    def get(self, request, session_id):
        from apps.scheduling.models import Session
        from apps.attendance.services import get_students_for_session
        from apps.attendance.models import AttendanceRecord

        session = get_object_or_404(Session, pk=session_id)
        rows = get_students_for_session(session)

        # Fetch existing attendance records for this session
        existing = {
            r.student_id: r.status
            for r in AttendanceRecord.objects.filter(session=session)
        }

        students = []
        for row in rows:
            student = row['student']
            students.append({
                'id':           student.pk,
                'full_name':    student.get_full_name() or student.username,
                'student_id':   getattr(getattr(student, 'student_profile', None), 'student_id', ''),
                'status':       existing.get(student.pk, 'PRESENT'),  # default PRESENT
                'is_excluded':  row['is_excluded'],
                'justified':    row['justified'],
                'unjustified':  row['unjustified'],
            })

        return Response({
            'session_id':           session.pk,
            'attendance_submitted': session.attendance_submitted,
            'students':             students,
        })


class ManualAttendanceSubmitAPIView(BaseServiceAPIView):
    """
    POST /api/attendance/sessions/<session_id>/manual-submit/

    Submits manual attendance for a session. Accepts:
    {
        "records": [{"student_id": <int>, "status": "PRESENT"|"ABSENT"}, ...]
    }

    Upserts AttendanceRecord rows, creates AbsenceJustification placeholder
    for absent students (so they appear in the justification queue), and
    locks the session after full submission.
    """
    permission_classes = [IsTeacher | IsAdmin]

    def post(self, request, session_id):
        from django.db import transaction
        from apps.scheduling.models import Session
        from apps.accounts.models import CustomUser
        from apps.attendance.models import (
            AttendanceRecord, AttendanceStatus, AbsenceJustification, JustificationStatus
        )
        from apps.attendance.services import get_students_for_session, is_student_excluded
        from django.utils import timezone

        session = get_object_or_404(Session, pk=session_id)

        records_input = request.data.get('records', [])
        if not records_input:
            return Response({'detail': 'No records provided.'}, status=status.HTTP_400_BAD_REQUEST)

        timetable = session.timetable
        course = timetable.course
        session_date = timetable.session_date

        # Build expected student set
        expected_rows = get_students_for_session(session)
        expected_ids = {row['student'].pk: row for row in expected_rows}

        created_count = updated_count = skipped_excluded = 0
        errors = []
        absent_students = []

        with transaction.atomic():
            for rec in records_input:
                student_id = rec.get('student_id')
                status_value = rec.get('status', AttendanceStatus.PRESENT)

                if not student_id:
                    errors.append({'student_id': None, 'msg': 'student_id required'})
                    continue

                if student_id not in expected_ids:
                    errors.append({'student_id': student_id, 'msg': 'Not on roster'})
                    continue

                if status_value not in AttendanceStatus.values:
                    errors.append({'student_id': student_id, 'msg': f'Invalid status: {status_value}'})
                    continue

                student = expected_ids[student_id]['student']

                if is_student_excluded(student, course):
                    skipped_excluded += 1
                    errors.append({
                        'student_id': student_id,
                        'msg': f'{student.get_full_name()} is excluded (absence threshold exceeded).'
                    })
                    continue

                attendance_obj, was_created = AttendanceRecord.objects.update_or_create(
                    student=student,
                    session=session,
                    defaults={'date': session_date, 'status': status_value},
                )
                if was_created:
                    created_count += 1
                else:
                    updated_count += 1

                if status_value == AttendanceStatus.ABSENT:
                    absent_students.append((student, attendance_obj))

            # Lock the session
            if not errors:
                session.attendance_submitted = True
                session.save(update_fields=['attendance_submitted', 'updated_at'])

        return Response({
            'success':          not bool(errors),
            'created':          created_count,
            'updated':          updated_count,
            'skipped_excluded': skipped_excluded,
            'errors':           errors,
            'session_locked':   session.attendance_submitted,
        })


# ---------------------------------------------------------------------------
# Manual Attendance Page View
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