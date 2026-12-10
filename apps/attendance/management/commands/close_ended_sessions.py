# apps/attendance/management/commands/close_ended_sessions.py
#
# Automatic Session Closure — QR-only Attendance System
#
# Run periodically (e.g. every 5 minutes via cron or Celery beat):
#
#   python manage.py close_ended_sessions
#
# Logic per ended session:
#
#   CASE A — 0 attendance records (teacher never opened QR / was absent):
#     • Sets session.teacher_absent = True
#     • Does NOT submit the session (attendance_submitted stays False)
#     • Does NOT mark any students absent (no data to submit)
#     • Logs a TeacherPunctualityLog entry with status=ABSENT
#     → Department head can see these sessions as "teacher absent"
#
#   CASE B — 1 or more attendance records (teacher was present):
#     • All enrolled students with no QR-scan record → marked ABSENT
#     • Sets session.attendance_submitted = True  (locks the session)
#     • Sets session.auto_closed = True           (flagged as auto-closed)
#     • Does NOT create a TeacherPunctualityLog
#     → Normal session closed, student absences recorded
#
# This command is idempotent — running it multiple times is safe.

import datetime
import logging

from django.core.cache import cache
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

logger = logging.getLogger(__name__)

# Grace period after session end before auto-closing (minutes)
GRACE_MINUTES = 5


class Command(BaseCommand):
    help = (
        "Auto-close ended sessions: "
        "mark teacher absent (no records) or auto-absent remaining students (1+ records)."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Print what would happen without making any DB changes.",
        )

    def handle(self, *args, **options):
        dry_run = options["dry_run"]
        now_local = timezone.localtime(timezone.now())
        today = now_local.date()
        cutoff_time = (now_local - datetime.timedelta(minutes=GRACE_MINUTES)).time()

        from apps.scheduling.models import Session
        from apps.attendance.models import (
            AttendanceRecord, AttendanceStatus, TeacherPunctualityLog,
        )
        from apps.academics.models import Enrollment

        # ── Collect all ended, not-yet-processed sessions ─────────────────
        # A session needs processing if:
        #   - attendance not submitted yet (CASE B not done), AND
        #   - teacher_absent not yet flagged (CASE A not done)
        # We skip sessions where teacher_absent=True (already handled as Case A)
        # and sessions where attendance_submitted=True (already handled as Case B).
        ended_sessions = (
            Session.objects
            .select_related(
                "timetable__course",
                "timetable__teacher",
                "timetable__classroom",
            )
            .filter(
                attendance_submitted=False,
                teacher_absent=False,
                timetable__session_date__lte=today,
            )
        )

        sessions_to_process = []
        for s in ended_sessions:
            tt = s.timetable
            if tt.session_date < today:
                sessions_to_process.append(s)
            elif tt.session_date == today and tt.end_time <= cutoff_time:
                sessions_to_process.append(s)

        processed = 0
        case_a_count = 0  # teacher absent
        case_b_count = 0  # auto-closed with students
        absent_marked = 0

        for session in sessions_to_process:
            tt = session.timetable
            course = tt.course
            teacher = tt.teacher
            session_date = tt.session_date

            with transaction.atomic():
                existing_records = AttendanceRecord.objects.filter(session=session)
                has_any_attendance = existing_records.exists()

                action = "[DRY RUN] Would process" if dry_run else "Processing"
                self.stdout.write(
                    f"{action} session {session.pk} "
                    f"({course.name} / {session_date} "
                    f"{tt.start_time}–{tt.end_time})"
                )

                if not has_any_attendance:
                    # ── CASE A: No students attended → Teacher was absent ──────
                    # Do NOT submit. Do NOT mark students absent.
                    # Flag the session as teacher_absent and log it.

                    already_logged = TeacherPunctualityLog.objects.filter(
                        teacher=teacher,
                        date=session_date,
                        session=session,
                    ).exists()

                    if not dry_run:
                        session.teacher_absent = True
                        session.auto_closed    = True
                        session.save(update_fields=["teacher_absent", "auto_closed", "updated_at"])

                        if not already_logged:
                            TeacherPunctualityLog.objects.create(
                                teacher=teacher,
                                date=session_date,
                                session=session,
                                status="ABSENT",
                                reason=(
                                    f"Auto-logged: no student attendance recorded for "
                                    f"{course.name} ({tt.session_type}) on {session_date} "
                                    f"({tt.start_time}–{tt.end_time}). "
                                    f"Teacher considered absent."
                                ),
                            )
                        # Invalidate live-stats cache
                        cache.delete(f"qr_live_stats:{session.pk}")

                    case_a_count += 1
                    self.stdout.write(
                        self.style.WARNING(
                            f"  → CASE A: Teacher absent (no attendance records). "
                            f"Session NOT submitted. TeacherPunctualityLog created."
                        )
                    )

                else:
                    # ── CASE B: 1+ students attended → Teacher was present ─────
                    # Mark all remaining (non-scanned) enrolled students as ABSENT.
                    # Then lock the session.

                    # BUG FIX: filter enrolled students by the session's
                    # group or section depending on session_type, so only
                    # students who actually belong to this TD/TP group (or
                    # COURS section) are marked absent — not the entire course.
                    enrollment_filter = {"course": course, "is_active": True}
                    if tt.session_type == "COURS":
                        # Whole-section lecture — scope to the session's section
                        if tt.section_id:
                            enrollment_filter["student__student_profile__section_id"] = tt.section_id
                    else:
                        # TD or TP — scope to the session's specific group
                        if tt.group_id:
                            enrollment_filter["student__student_profile__group_id"] = tt.group_id
                        elif tt.section_id:
                            enrollment_filter["student__student_profile__section_id"] = tt.section_id
                    enrolled_student_ids = set(
                        Enrollment.objects
                        .filter(**enrollment_filter)
                        .values_list("student_id", flat=True)
                    )
                    already_recorded_ids = set(
                        existing_records.values_list("student_id", flat=True)
                    )
                    absent_ids = enrolled_student_ids - already_recorded_ids

                    if not dry_run:
                        for student_id in absent_ids:
                            AttendanceRecord.objects.get_or_create(
                                student_id=student_id,
                                session=session,
                                defaults={
                                    "date":   session_date,
                                    "status": AttendanceStatus.ABSENT,
                                },
                            )

                        # Invalidate per-student caches
                        for student_id in absent_ids:
                            cache.delete(f"student_course_status:{student_id}")
                            cache.delete(f"my_justifications:{student_id}")

                        session.attendance_submitted = True
                        session.auto_closed = True
                        session.save(update_fields=[
                            "attendance_submitted", "auto_closed", "updated_at"
                        ])

                        # Invalidate live-stats cache
                        cache.delete(f"qr_live_stats:{session.pk}")

                    absent_marked += len(absent_ids)
                    case_b_count += 1
                    self.stdout.write(
                        self.style.SUCCESS(
                            f"  → CASE B: Teacher present. "
                            f"{len(absent_ids)} students auto-marked absent. "
                            f"Session submitted & locked."
                        )
                    )

                processed += 1

        summary = (
            f"\nDone: {processed} sessions processed — "
            f"{case_a_count} teacher-absent (not submitted), "
            f"{case_b_count} auto-closed ({absent_marked} students marked absent)."
        )
        if dry_run:
            summary = "[DRY RUN] " + summary
        self.stdout.write(self.style.SUCCESS(summary))
        logger.info(summary)