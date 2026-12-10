# attendance/qr_services.py  (REFACTORED — QR-only attendance)
#
# Service layer for QR-code-based attendance.
#
# This module is the SOLE attendance mechanism after the refactor.
# Manual attendance has been completely removed.
#
#   • generate_qr_token         – teacher side: issue a fresh 30-second token
#   • scan_qr_token             – student side: validate + mark PRESENT
#   • get_session_live_stats    – real-time snapshot for teacher panel
#   • get_teacher_week_sessions – list this week's sessions for the teacher
#
# Security:
#   - QR generation only allowed DURING session time window
#   - QR scanning validates group/section membership
#   - Duplicate scans are rejected atomically
#   - Per-student rate-limiting prevents brute-force
#   - HMAC-signed tokens prevent forgery

from __future__ import annotations

import datetime
from typing import Optional

from django.core.cache import cache
from django.db import transaction
from django.utils import timezone

from apps.academics.models import Enrollment
from apps.scheduling.models import Session, Timetable
from apps.scheduling.services import algerian_week_start, algerian_week_end

from .models import (
    AttendanceRecord,
    AttendanceStatus,
    QRToken,
)


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

SCAN_RATE_LIMIT_SECONDS = 10
SCAN_SUCCESS_GRACE_SECONDS = 60


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------

class QRError(Exception):
    http_status: int = 400


class QRExpiredError(QRError):
    http_status = 410
    def __init__(self):
        super().__init__("QR code has expired. Ask the teacher to show the latest code.")


class QRInvalidError(QRError):
    http_status = 400
    def __init__(self):
        super().__init__("QR code is invalid or has been tampered with.")


class QRNotEnrolledError(QRError):
    http_status = 403
    def __init__(self):
        super().__init__("You are not enrolled in the course for this session.")


class QRWrongGroupError(QRError):
    http_status = 403
    def __init__(self):
        super().__init__(
            "This session is for a different group. "
            "You are not assigned to the group or section for this session."
        )


class QRDuplicateError(QRError):
    http_status = 409
    def __init__(self):
        super().__init__("Attendance has already been recorded for this session.")


class QRFutureSessionError(QRError):
    http_status = 400
    def __init__(self):
        super().__init__("Attendance cannot be recorded for a future session.")


class QRSessionNotStartedError(QRError):
    http_status = 400
    def __init__(self, start_time=""):
        super().__init__(
            f"Session has not started yet. QR attendance opens at {start_time}."
        )


class QRSessionEndedError(QRError):
    http_status = 400
    def __init__(self):
        super().__init__("Session has ended. The attendance window is now closed.")


class QRNotTeacherError(QRError):
    http_status = 403
    def __init__(self):
        super().__init__("Only the session teacher can generate QR codes.")


class QRRateLimitError(QRError):
    http_status = 429
    def __init__(self, retry_after: int = SCAN_RATE_LIMIT_SECONDS):
        self.retry_after = retry_after
        super().__init__(
            f"Too many scan attempts. Please wait {retry_after} second(s) before trying again."
        )


class QRSessionTypeError(QRError):
    """Raised when a teacher tries to open QR attendance for a COURS session.

    QR attendance is only allowed for TD and TP sessions because COURS
    sessions do not have a group/section split and attendance is tracked
    differently (teacher punctuality, not student scanning).
    """
    http_status = 400
    def __init__(self):
        super().__init__(
            "QR attendance is only available for TD and TP sessions. "
            "COURS sessions do not support QR-based student attendance."
        )


# ---------------------------------------------------------------------------
# Teacher side: generate / refresh QR token
# ---------------------------------------------------------------------------

def generate_qr_token(session: Session, requesting_teacher) -> QRToken:
    """
    Issue a new 30-second QRToken for *session*.

    Rules:
    - Only the session's own teacher (or admin/dept-head) may call this.
    - QR can only be generated DURING the session time window (today, between start and end).
    - Session must not already be submitted/locked.
    - All old tokens are revoked to prevent replay attacks.
    """
    from apps.accounts.models import Role

    is_own_teacher = (
        requesting_teacher.role == Role.TEACHER
        and session.timetable.teacher_id == requesting_teacher.pk
    )
    is_admin = requesting_teacher.role in {Role.ADMIN, Role.DEPT_HEAD}

    if not (is_own_teacher or is_admin):
        raise QRNotTeacherError()

    today = timezone.localdate()
    now_time = timezone.localtime(timezone.now()).time()
    tt = session.timetable

    # Block for future sessions
    if tt.session_date > today:
        raise QRFutureSessionError()

    # Block for past sessions
    if tt.session_date < today:
        raise QRSessionEndedError()

    # Session day: enforce start-time gate
    if now_time < tt.start_time:
        raise QRSessionNotStartedError(tt.start_time.strftime("%H:%M"))

    # Block after session ends
    if now_time > tt.end_time:
        raise QRSessionEndedError()

    # Block COURS sessions — QR attendance is TD/TP only
    if tt.session_type == "COURS":
        raise QRSessionTypeError()

    # Block if already submitted/locked
    if session.attendance_submitted:
        raise QRError("Attendance has already been submitted and locked for this session.")

    with transaction.atomic():
        # Revoke all previous active tokens for this session (anti-replay)
        QRToken.objects.filter(session=session, is_revoked=False).update(is_revoked=True)
        return QRToken.issue(session)


# ---------------------------------------------------------------------------
# Student side: validate token + record attendance
# ---------------------------------------------------------------------------

def scan_qr_token(token_str: str, student) -> AttendanceRecord:
    """
    Validate *token_str* (scanned by *student*) and create a PRESENT record.

    Validation chain (fail-fast):
    0. Per-student rate-limit (anti-brute-force).
    1. Token exists in DB.
    2. Signature is valid (tamper check).
    3. Token is not expired/revoked.
    4. Session date is not future.
    5. Current time is within session window.
    6. Student is enrolled in the course.
    7. Student is in the correct group/section for this session.
    8. No duplicate attendance record.
    """
    # 0. Rate-limit
    rl_key = f"qr_scan_rl:{student.pk}"
    if cache.get(rl_key):
        ttl = cache.ttl(rl_key) if hasattr(cache, 'ttl') else SCAN_RATE_LIMIT_SECONDS
        raise QRRateLimitError(retry_after=int(ttl) or SCAN_RATE_LIMIT_SECONDS)

    # 1. Token lookup
    try:
        qr = QRToken.objects.select_related(
            "session__timetable__course",
            "session__timetable__classroom",
        ).get(token=token_str)
    except QRToken.DoesNotExist:
        cache.set(rl_key, True, SCAN_RATE_LIMIT_SECONDS)
        raise QRInvalidError()

    # 2. Signature check
    if not qr.verify_signature():
        cache.set(rl_key, True, SCAN_RATE_LIMIT_SECONDS)
        raise QRInvalidError()

    # 3. Expiry / revocation
    if not qr.is_valid():
        raise QRExpiredError()

    session = qr.session
    tt = session.timetable
    today = timezone.localdate()
    now_time = timezone.localtime(timezone.now()).time()

    # 4. Future session guard
    if tt.session_date > today:
        raise QRFutureSessionError()

    # 5. Session time window validation
    if tt.session_date == today:
        if now_time < tt.start_time:
            raise QRSessionNotStartedError(tt.start_time.strftime("%H:%M"))
        if now_time > tt.end_time:
            raise QRSessionEndedError()

    # 6. Enrollment check
    enrolled = Enrollment.objects.filter(
        student=student,
        course=tt.course,
        is_active=True,
    ).exists()
    if not enrolled:
        raise QRNotEnrolledError()

    # 7. Group/section validation
    _validate_student_session_membership(student, session)

    # 8. Duplicate check + atomic record creation
    with transaction.atomic():
        if AttendanceRecord.objects.filter(
            student=student,
            session=session,
        ).exists():
            raise QRDuplicateError()

        record = AttendanceRecord.objects.create(
            student=student,
            session=session,
            date=tt.session_date,
            status=AttendanceStatus.PRESENT,
        )

    # Success grace cache (prevents double-POST within 60s)
    grace_key = f"qr_scan_ok:{student.pk}:{session.pk}"
    cache.set(grace_key, True, SCAN_SUCCESS_GRACE_SECONDS)

    # Invalidate live-stats cache (teacher panel polls this every 3s)
    cache.delete(f"qr_live_stats:{session.pk}")

    # Invalidate student-specific caches (their dashboard updates immediately)
    cache.delete(f"student_course_status:{student.pk}")
    cache.delete(f"my_justifications:{student.pk}")

    return record


def _validate_student_session_membership(student, session) -> None:
    """
    Ensure the student belongs to the correct group/section for this session.

    - COURS: whole-section → student must be in the session's section.
    - TD:    directed work  → student must be in the session's section.
    - TP:    lab work       → student must be in the session's specific group.

    Raises QRWrongGroupError if the student is mismatched.
    """
    tt = session.timetable

    try:
        profile = student.student_profile
    except Exception:
        # No profile — fallback to enrollment check only
        return

    session_type = tt.session_type

    if session_type == "COURS":
        if tt.section_id and profile.section_id:
            if profile.section_id != tt.section_id:
                raise QRWrongGroupError()

    elif session_type in ("TD", "TP"):
        if tt.group_id and profile.group_id:
            if profile.group_id != tt.group_id:
                raise QRWrongGroupError()
        elif tt.section_id and profile.section_id:
            if profile.section_id != tt.section_id:
                raise QRWrongGroupError()


# ---------------------------------------------------------------------------
# Live session attendance stats (teacher polling)
# ---------------------------------------------------------------------------

def get_session_live_stats(session: Session) -> dict:
    """
    Return a real-time snapshot of attendance for *session*.
    Cached for 5 seconds.

    Returns present and absent students with per-student detail so the
    teacher page can show exactly who has / has not scanned.
    """
    cache_key = f"qr_live_stats:{session.pk}"
    cached = cache.get(cache_key)
    if cached:
        return cached

    tt = session.timetable
    from apps.attendance.services import get_students_for_session

    # Use the same roster logic as the attendance service (respects
    # COURS / TD / TP group/section partitioning)
    roster = get_students_for_session(session)
    total_enrolled = len(roster)
    enrolled_ids = {row["student"].pk: row["student"] for row in roster}

    records = (
        AttendanceRecord.objects
        .filter(session=session)
        .select_related("student")
        .order_by("created_at")
    )

    present_students = []
    scanned_ids = set()
    for rec in records:
        if rec.status == AttendanceStatus.PRESENT:
            name = rec.student.get_full_name() or rec.student.username
            present_students.append({
                "id":         rec.student_id,
                "full_name":  name,
                "scanned_at": rec.created_at.isoformat(),
            })
            scanned_ids.add(rec.student_id)

    # Build absent list from roster minus scanned
    absent_students = []
    for pid, user in enrolled_ids.items():
        if pid not in scanned_ids:
            absent_students.append({
                "id":        pid,
                "full_name": user.get_full_name() or user.username,
            })

    present_count = len(present_students)
    absent_count  = len(absent_students)
    attendance_pct = round(present_count / total_enrolled * 100) if total_enrolled else 0

    today    = timezone.localdate()
    now_time = timezone.localtime(timezone.now()).time()
    if tt.session_date > today:
        timing_status = "future"
    elif tt.session_date < today:
        timing_status = "past"
    elif now_time < tt.start_time:
        timing_status = "not_started"
    elif now_time > tt.end_time:
        timing_status = "ended"
    else:
        timing_status = "active"

    result = {
        "session_id":           session.pk,
        "course_name":          tt.course.name,
        "session_type":         tt.session_type,
        "date":                 tt.session_date.isoformat(),
        "start_time":           tt.start_time.strftime("%H:%M"),
        "end_time":             tt.end_time.strftime("%H:%M"),
        "room":                 tt.classroom.name if tt.classroom else "—",
        "total_enrolled":       total_enrolled,
        "present_count":        present_count,
        "absent_count":         absent_count,
        "attendance_pct":       attendance_pct,
        "present_students":     present_students,
        "absent_students":      absent_students,
        "timing_status":        timing_status,
        "attendance_submitted": session.attendance_submitted,
        "teacher_absent":       session.teacher_absent,
    }

    cache.set(cache_key, result, 5)
    return result


# ---------------------------------------------------------------------------
# Helper: list this week's sessions for the logged-in teacher
# ---------------------------------------------------------------------------

def get_teacher_week_sessions(teacher) -> list[dict]:
    """
    Return sessions for the current ISO week belonging to *teacher*,
    ordered chronologically.

    Bulk-queries present counts and enrolled counts to avoid N+1 queries.
    """
    from apps.academics.models import Enrollment

    today      = timezone.localdate()
    # Use the Algerian Sun–Sat academic week, matching the schedule page.
    week_start = algerian_week_start(today)
    week_end   = algerian_week_end(today)

    # Query Timetable directly (like the schedule page) so TD/TP entries appear
    # even before their Session rows have been generated for the week.
    timetables = list(
        Timetable.objects
        .select_related("course", "classroom", "teacher", "section", "group")
        .filter(
            teacher=teacher,
            session_date__range=(week_start, week_end),
            session_type__in=("TD", "TP"),
        )
        .order_by("session_date", "start_time")
    )

    if not timetables:
        return []

    # Build a map from timetable_id → Session.
    # Auto-create Session rows for timetable entries that don't have one yet
    # (the schedule page shows timetable entries regardless; we must match).
    timetable_ids = [tt.pk for tt in timetables]
    existing = {s.timetable_id: s for s in Session.objects.filter(timetable_id__in=timetable_ids)}
    sessions_by_timetable: dict[int, Session] = {}
    for tt in timetables:
        if tt.pk in existing:
            sessions_by_timetable[tt.pk] = existing[tt.pk]
        else:
            session_obj, _ = Session.objects.get_or_create(timetable=tt)
            sessions_by_timetable[tt.pk] = session_obj
    session_ids = [s.pk for s in sessions_by_timetable.values()]

    # Bulk: present count per session — one query.
    from django.db.models import Count, Q
    present_by_session = dict(
        AttendanceRecord.objects
        .filter(session_id__in=session_ids, status=AttendanceStatus.PRESENT)
        .values("session_id")
        .annotate(cnt=Count("id"))
        .values_list("session_id", "cnt")
    )

    # Bulk: enrolled student count per (course, section, group) combination.
    enrolled_by_timetable: dict[int, int] = {}

    from collections import defaultdict
    # buckets: (session_type, course_id, section_id, group_id) → [timetable_pks]
    buckets: dict[tuple, list[int]] = defaultdict(list)
    for tt in timetables:
        buckets[(tt.session_type, tt.course_id, tt.section_id, tt.group_id)].append(tt.pk)

    for (stype, course_id, section_id, group_id), tpks in buckets.items():
        qs = Enrollment.objects.filter(course_id=course_id, is_active=True)
        if stype == "TD":
            qs = qs.filter(student__student_profile__section_id=section_id)
        elif stype == "TP":
            qs = qs.filter(student__student_profile__group_id=group_id)
        count = qs.values("student_id").distinct().count()
        for tpk in tpks:
            enrolled_by_timetable[tpk] = count

    now_time = timezone.localtime(timezone.now()).time()

    result = []
    for tt in timetables:
        session = sessions_by_timetable[tt.pk]  # always present (get_or_create above)
        is_active_now = (
            tt.session_date == today
            and tt.start_time <= now_time <= tt.end_time
            and not session.attendance_submitted
        )
        result.append({
            "session_id":     session.pk,
            "course_name":    tt.course.name,
            "session_type":   tt.session_type,
            "date":           tt.session_date.isoformat(),
            "start_time":     tt.start_time.strftime("%H:%M"),
            "end_time":       tt.end_time.strftime("%H:%M"),
            "room":           tt.classroom.name if tt.classroom else "—",
            "is_today":       tt.session_date == today,
            "is_past":        tt.session_date < today,
            "is_active_now":  is_active_now,
            "submitted":      session.attendance_submitted,
            "teacher_absent": session.teacher_absent,
            "present_count":  present_by_session.get(session.pk, 0),
            "total_enrolled": enrolled_by_timetable.get(tt.pk, 0),
        })

    return result