# attendance/qr_views.py  (REFACTORED — QR-only attendance)
#
# All attendance is now QR-code only. Manual attendance has been removed.
#
#   Teacher side
#   ------------
#   QRAttendancePageView       – renders the teacher's QR-attendance page
#                                (session_id in URL auto-opens that session)
#   QRGenerateAPIView          – POST: issue a fresh QRToken for a session
#   TeacherWeekSessionsAPIView – GET:  this week's sessions for the teacher
#   QRLiveStatsAPIView         – GET:  real-time attendance snapshot
#
#   Student side
#   ------------
#   QRScanPageView             – renders the student's scan page
#   QRScanRedirectView         – handles phone-native camera scan URLs
#   QRScanAPIView              – POST: validate token + create AttendanceRecord

from django.contrib.auth.mixins import LoginRequiredMixin
from django.shortcuts import get_object_or_404, redirect
from django.views.generic import TemplateView
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.models import Role
from apps.scheduling.models import Session

from . import qr
from apps.attendance.qr_services import (
    QRDuplicateError,
    QRError,
    QRExpiredError,
    QRFutureSessionError,
    QRInvalidError,
    QRNotEnrolledError,
    QRNotTeacherError,
    QRRateLimitError,
    QRSessionEndedError,
    QRSessionNotStartedError,
    QRSessionTypeError,
    QRWrongGroupError,
    get_teacher_week_sessions,
)
# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _qr_error_response(exc: QRError) -> Response:
    code_map = {
        QRExpiredError:           "EXPIRED",
        QRInvalidError:           "INVALID",
        QRNotEnrolledError:       "NOT_ENROLLED",
        QRWrongGroupError:        "WRONG_GROUP",
        QRDuplicateError:         "DUPLICATE",
        QRFutureSessionError:     "FUTURE_SESSION",
        QRSessionNotStartedError: "SESSION_NOT_STARTED",
        QRSessionEndedError:      "SESSION_ENDED",
        QRNotTeacherError:        "FORBIDDEN",
        QRRateLimitError:         "RATE_LIMITED",
        QRSessionTypeError:       "COURS_NOT_ALLOWED",
    }
    extra = {}
    if isinstance(exc, QRRateLimitError):
        extra["retry_after"] = exc.retry_after

    return Response(
        {
            "detail": str(exc),
            "code":   code_map.get(type(exc), "ERROR"),
            **extra,
        },
        status=exc.http_status,
    )


# ---------------------------------------------------------------------------
# Teacher: page view
# ---------------------------------------------------------------------------

class QRAttendancePageView(LoginRequiredMixin, TemplateView):
    """
    Teacher-side QR attendance page.

    When accessed with /attendance/qr/<session_id>/, the session is
    automatically loaded and QR generation starts immediately.
    This is the ONLY entry point for teacher attendance — no manual form.

    COURS sessions are rejected: QR attendance is TD/TP only.
    """
    template_name = "attendance/qr_attendance.html"

    def get(self, request, *args, **kwargs):
        session_id = self.kwargs.get("session_id")
        if session_id:
            session = get_object_or_404(Session, pk=session_id)
            if session.timetable.session_type == "COURS":
                from django.contrib import messages
                messages.error(
                    request,
                    "QR attendance is only available for TD and TP sessions. "
                    "COURS sessions do not support QR-based student attendance."
                )
                return redirect("attendance:qr_attendance")
        return super().get(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["initial_session_id"] = self.kwargs.get("session_id", None)
        return ctx


# ---------------------------------------------------------------------------
# Teacher: API – list this week's sessions
# ---------------------------------------------------------------------------

class TeacherWeekSessionsAPIView(APIView):
    """GET /api/attendance/qr/my-sessions/ → list of current-week sessions."""
    permission_classes = [IsAuthenticated]

    def get(self, request):
        if request.user.role not in {Role.TEACHER, Role.ADMIN, Role.DEPT_HEAD}:
            return Response({"detail": "Only teachers can use this endpoint."}, status=403)

        sessions = get_teacher_week_sessions(request.user)
        return Response(sessions)


# ---------------------------------------------------------------------------
# Teacher: API – generate / refresh QR token
# ---------------------------------------------------------------------------

class QRGenerateAPIView(APIView):
    """
    POST /api/attendance/qr/generate/<session_id>/

    Issues a new 30-second token for the given session.
    Only works DURING the session's scheduled time window.

    Response::

        {
          "token":      "<token_string>",
          "scan_url":   "http://192.168.1.40:8000/attendance/scan/go/?token=...",
          "session_id": 42,
          "expires_at": "2025-05-13T10:00:30Z",
          "ttl":        30
        }
    """
    permission_classes = [IsAuthenticated]

    def post(self, request, session_id):
        session = get_object_or_404(Session, pk=session_id)
        try:
            qr = qr.generate_qr_token(session, request.user)
        except QRError as exc:
            return _qr_error_response(exc)

        scan_url = request.build_absolute_uri(
            f"/attendance/scan/go/?token={qr.token}"
        )

        return Response(
            {
                "token":      qr.token,
                "scan_url":   scan_url,
                "session_id": session.pk,
                "expires_at": qr.expires_at.isoformat(),
                "ttl":        30,
            },
            status=status.HTTP_201_CREATED,
        )


# ---------------------------------------------------------------------------
# Teacher: API – live attendance stats
# ---------------------------------------------------------------------------

class QRLiveStatsAPIView(APIView):
    """
    GET /api/attendance/qr/live-stats/<session_id>/

    Returns a real-time snapshot of who has scanned for this session.
    Cached server-side for 5 seconds.
    """
    permission_classes = [IsAuthenticated]

    def get(self, request, session_id):
        session = get_object_or_404(Session, pk=session_id)

        is_own_teacher = (
            request.user.role == Role.TEACHER
            and session.timetable.teacher_id == request.user.pk
        )
        is_admin = request.user.role in {Role.ADMIN, Role.DEPT_HEAD}

        if not (is_own_teacher or is_admin):
            return Response({"detail": "Access denied."}, status=403)

        stats = qr.get_session_live_stats(session)
        return Response(stats)


# ---------------------------------------------------------------------------
# Student: page view
# ---------------------------------------------------------------------------

class QRScanPageView(LoginRequiredMixin, TemplateView):
    """
    Student-side scan page.

    Two entry points:
    1. Direct navigation → camera-based scanning (jsQR).
    2. Phone native camera scans QR → opens /attendance/scan/go/?token=<token>
       → auto-submits without needing the camera.
    """
    template_name = "attendance/qr_scan.html"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["auto_token"] = self.request.GET.get("token", "")
        return ctx


# ---------------------------------------------------------------------------
# Student: API – scan / validate QR token
# ---------------------------------------------------------------------------

class QRScanAPIView(APIView):
    """
    POST /api/attendance/qr/scan/

    Body::  { "token": "<scanned_token_string>" }

    Success (201)::

        {
          "status":       "PRESENT",
          "session_id":   42,
          "course":       "Algorithmique",
          "session_type": "TD",
          "date":         "2025-05-13",
          "start_time":   "08:00",
          "end_time":     "09:30",
          "room":         "B204",
          "message":      "Attendance recorded successfully."
        }

    Failure (4xx)::

        { "detail": "<human message>", "code": "<error_code>" }
    """
    permission_classes = [IsAuthenticated]

    def post(self, request):
        token_str = request.data.get("token", "").strip()
        if not token_str:
            return Response({"detail": "No token provided.", "code": "MISSING_TOKEN"}, status=400)

        if request.user.role != Role.STUDENT:
            return Response(
                {"detail": "Only students can scan QR codes.", "code": "FORBIDDEN"},
                status=403,
            )

        try:
            record = qr.scan_qr_token(token_str, request.user)
        except QRError as exc:
            return _qr_error_response(exc)

        tt = record.session.timetable
        return Response(
            {
                "status":       "PRESENT",
                "session_id":   record.session_id,
                "course":       tt.course.name,
                "session_type": tt.session_type,
                "date":         record.date.isoformat(),
                "start_time":   tt.start_time.strftime("%H:%M"),
                "end_time":     tt.end_time.strftime("%H:%M"),
                "room":         tt.classroom.name if tt.classroom else "—",
                "message":      "Attendance recorded successfully.",
            },
            status=status.HTTP_201_CREATED,
        )


# ---------------------------------------------------------------------------
# Student: URL-based scan redirect (phone native camera)
# ---------------------------------------------------------------------------

class QRScanRedirectView(LoginRequiredMixin, TemplateView):
    """
    GET /attendance/scan/go/?token=<token>

    URL embedded inside every QR code.
    When a student's phone camera scans the QR, it opens this URL.

    - If not logged in  → redirect to login, then return here.
    - If logged in      → redirect to scan page with token as query param
                           so the page auto-submits without needing the camera.
    """
    template_name = "attendance/qr_scan.html"

    def get(self, request, *args, **kwargs):
        token = request.GET.get("token", "").strip()
        if not token:
            return redirect("attendance:qr_scan")
        from django.urls import reverse
        scan_url = reverse("attendance:qr_scan") + f"?token={token}"
        return redirect(scan_url)