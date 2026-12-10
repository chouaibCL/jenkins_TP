# apps/employees/api_urls.py
#
# API endpoints for biometric device push and employee self check-in.
#
# Two fingerprint flows:
#   1. Device push  → POST /api/employees/biometric/ingest/
#      The hardware device POSTs employee's fingerprint_id + timestamp + device_id.
#      Uses a shared API key header for machine-to-machine auth.
#
#   2. Employee self check-in → POST /api/employees/checkin/
#      Employee submits their own check-in via a web/mobile UI (authenticated session).
#      Useful when the physical device is unavailable or for remote workers.

from django.urls import path
from rest_framework import status
from rest_framework.decorators import api_view, permission_classes, authentication_classes
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.authentication import SessionAuthentication, BasicAuthentication

from django.conf import settings
from django.utils import timezone

from apps.accounts.models import CustomUser
from .models import BiometricLog, EmployeeProfile
from .services import log_fingerprint_checkin, aggregate_day


# ---------------------------------------------------------------------------
# Device authentication helper
# ---------------------------------------------------------------------------

BIOMETRIC_DEVICE_API_KEY = getattr(settings, "BIOMETRIC_DEVICE_API_KEY", "")


def _check_device_api_key(request) -> bool:
    """
    Validate that the ingest request comes from a trusted biometric device.
    The device must include the header:  X-Device-API-Key: <BIOMETRIC_DEVICE_API_KEY>

    In production set BIOMETRIC_DEVICE_API_KEY in your Django settings / .env.
    Leave empty to disable key checking (development only — NEVER in production).
    """
    if not BIOMETRIC_DEVICE_API_KEY:
        return True   # Dev mode: accept all
    return request.headers.get("X-Device-API-Key", "") == BIOMETRIC_DEVICE_API_KEY


# ---------------------------------------------------------------------------
# 1. Biometric device ingest (fingerprint_id → employee)
# ---------------------------------------------------------------------------

@api_view(["POST"])
@permission_classes([AllowAny])
def biometric_ingest(request):
    """
    Ingestion endpoint for biometric device events.

    The device sends the fingerprint_id enrolled in its memory, which maps
    to EmployeeProfile.fingerprint_id, and optionally an ISO timestamp.
    If timestamp is omitted the server uses the current time.

    Expected payload:
        {
          "fingerprint_id": "EMP-0042",   ← enrolled in device
          "timestamp": "2026-05-14T08:03:00",   ← optional
          "device_id": "GATE-01"
        }

    Returns 201 on success, 401 if API key invalid, 404 if employee not found.
    """
    if not _check_device_api_key(request):
        return Response(
            {"detail": "Invalid or missing device API key."},
            status=status.HTTP_401_UNAUTHORIZED,
        )

    fingerprint_id = request.data.get("fingerprint_id", "").strip()
    device_id      = request.data.get("device_id", "").strip()
    timestamp_raw  = request.data.get("timestamp")

    if not fingerprint_id:
        return Response(
            {"fingerprint_id": "This field is required."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    # Resolve fingerprint_id → employee
    try:
        profile  = EmployeeProfile.objects.select_related("user").get(
            fingerprint_id=fingerprint_id,
            user__is_active=True,
        )
        employee = profile.user
    except EmployeeProfile.DoesNotExist:
        return Response(
            {"fingerprint_id": f"No active employee found with fingerprint_id '{fingerprint_id}'."},
            status=status.HTTP_404_NOT_FOUND,
        )

    # Parse timestamp
    if timestamp_raw:
        try:
            from django.utils.dateparse import parse_datetime
            ts = parse_datetime(str(timestamp_raw))
            if ts is None:
                raise ValueError
            if timezone.is_naive(ts):
                ts = timezone.make_aware(ts)
        except (ValueError, TypeError):
            return Response(
                {"timestamp": "Invalid timestamp format. Use ISO 8601 (e.g. 2026-05-14T08:03:00)."},
                status=status.HTTP_400_BAD_REQUEST,
            )
    else:
        ts = timezone.now()

    log = log_fingerprint_checkin(employee=employee, timestamp=ts, device_id=device_id)

    return Response(
        {
            "id":          log.pk,
            "employee_id": employee.pk,
            "full_name":   employee.get_full_name(),
            "timestamp":   log.timestamp.isoformat(),
            "device_id":   log.device_id,
            "source":      log.source,
            "status":      "logged",
        },
        status=status.HTTP_201_CREATED,
    )


# ---------------------------------------------------------------------------
# 2. Employee self check-in (authenticated, no device)
# ---------------------------------------------------------------------------

@api_view(["POST"])
@permission_classes([IsAuthenticated])
def employee_self_checkin(request):
    """
    Authenticated endpoint for an employee to record their own check-in
    (fingerprint-less fallback, e.g. web kiosk, mobile app).

    The timestamp defaults to now (server time).
    The source is set to FINGERPRINT to distinguish from admin manual entries.

    Payload (all optional):
        {
          "timestamp": "2026-05-14T08:05:00",   ← defaults to now
          "device_id": "KIOSK-WEB"
        }

    Only EMPLOYEE-role users can call this endpoint.
    """
    user = request.user
    if user.role != "EMPLOYEE":
        return Response(
            {"detail": "Only employees can use this endpoint."},
            status=status.HTTP_403_FORBIDDEN,
        )

    timestamp_raw = request.data.get("timestamp")
    device_id     = request.data.get("device_id", "SELF-CHECKIN").strip()

    if timestamp_raw:
        try:
            from django.utils.dateparse import parse_datetime
            ts = parse_datetime(str(timestamp_raw))
            if ts is None:
                raise ValueError
            if timezone.is_naive(ts):
                ts = timezone.make_aware(ts)
        except (ValueError, TypeError):
            return Response(
                {"timestamp": "Invalid timestamp format."},
                status=status.HTTP_400_BAD_REQUEST,
            )
    else:
        ts = timezone.now()

    log = log_fingerprint_checkin(employee=user, timestamp=ts, device_id=device_id)

    return Response(
        {
            "id":        log.pk,
            "timestamp": log.timestamp.isoformat(),
            "source":    log.source,
            "status":    "logged",
            "message":   f"Check-in recorded at {log.timestamp.strftime('%H:%M')}.",
        },
        status=status.HTTP_201_CREATED,
    )


urlpatterns = [
    path("biometric/ingest/",  biometric_ingest,      name="biometric_ingest"),
    path("biometric/checkin/", employee_self_checkin,  name="employee_self_checkin"),
]
