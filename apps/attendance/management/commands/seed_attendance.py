"""
Management command: seed_attendance
Usage:  python manage.py seed_attendance

What it does
------------
1. Activates every CustomUser (is_active = True).
2. For every past Session (session_date <= today) that has NOT yet had
   attendance submitted, marks attendance_submitted = True.
3. For every past TD or TP Session (submitted or not), creates an
   AttendanceRecord for each student enrolled in that session's course —
   skipping rows that already exist.

Attendance distribution (realistic Algerian university data):
  90 % PRESENT
  10 % ABSENT  — but capped at a maximum of 3 absent sessions
                  per student per course across all TD/TP sessions.

Run it as many times as you like — all operations use get_or_create /
update_or_create, so it is fully idempotent.
"""

import random

from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone


class Command(BaseCommand):
    help = (
        "Seed AttendanceRecord rows for all past TD/TP sessions "
        "and activate all users"
    )

    # Maximum number of absent sessions allowed per student per course
    MAX_ABSENCES_PER_COURSE = 3

    # ------------------------------------------------------------------
    # Entry point
    # ------------------------------------------------------------------
    def handle(self, *args, **options):
        self.stdout.write(self.style.WARNING("🌱 seed_attendance starting …"))
        with transaction.atomic():
            self._activate_all_users()
            self._submit_past_sessions()
            self._seed_attendance_records()
        self.stdout.write(self.style.SUCCESS("✅ seed_attendance complete!"))

    # ------------------------------------------------------------------
    # Step 1 — activate every user
    # ------------------------------------------------------------------
    def _activate_all_users(self):
        from apps.accounts.models import CustomUser

        updated = CustomUser.objects.filter(is_active=False).update(is_active=True)
        total   = CustomUser.objects.count()
        self.stdout.write(
            f"  → Activated {updated} previously-inactive user(s). "
            f"Total users: {total}"
        )

    # ------------------------------------------------------------------
    # Step 2 — mark all past sessions as attendance_submitted
    # ------------------------------------------------------------------
    def _submit_past_sessions(self):
        from apps.scheduling.models import Session

        today = timezone.localdate()

        # Sessions whose timetable date is in the past but not yet submitted.
        # BUG FIX: exclude teacher_absent=True sessions — those were intentionally
        # left with attendance_submitted=False by close_ended_sessions (CASE A).
        # Overwriting them here is what causes every teacher to show 100% absent
        # on the dept-head dashboard (submitted=True AND teacher_absent=True).
        pending = Session.objects.filter(
            timetable__session_date__lte=today,
            attendance_submitted=False,
            teacher_absent=False,  # never touch teacher-absent sessions
        )
        count = pending.update(attendance_submitted=True)
        self.stdout.write(
            f"  → Marked {count} past session(s) as attendance_submitted=True"
        )

    # ------------------------------------------------------------------
    # Step 3 — create AttendanceRecord rows (TD and TP only)
    # ------------------------------------------------------------------
    def _seed_attendance_records(self):
        from apps.scheduling.models import Session
        from apps.attendance.models import AttendanceRecord, AttendanceStatus
        from apps.academics.models import Enrollment
        from apps.accounts.models import CustomUser

        today = timezone.localdate()

        # ── Only TD and TP session types ──────────────────────────────
        TD_TP_TYPES = ("TD", "TP")

        past_sessions = (
            Session.objects
            .filter(
                timetable__session_date__lte=today,
                timetable__session_type__in=TD_TP_TYPES,   # <-- filter here
            )
            .select_related("timetable__course")
            .order_by("timetable__session_date")            # chronological so
        )                                                   # absence cap is fair

        # ── Track how many absences each student already has per course ─
        # key: (student_id, course_id)  →  absence count
        absence_counter: dict[tuple, int] = {}

        # Pre-load existing absences so the cap is respected on re-runs
        existing_absences = (
            AttendanceRecord.objects
            .filter(
                session__timetable__session_date__lte=today,
                session__timetable__session_type__in=TD_TP_TYPES,
                status=AttendanceStatus.ABSENT,
            )
            .select_related("session__timetable__course")
            .values("student_id", "session__timetable__course_id")
        )
        for row in existing_absences:
            key = (row["student_id"], row["session__timetable__course_id"])
            absence_counter[key] = absence_counter.get(key, 0) + 1

        created_total = 0
        skipped_total = 0

        for session in past_sessions:
            course       = session.timetable.course
            session_date = session.timetable.session_date

            # Students genuinely enrolled in this course
            enrolled_ids = list(
                Enrollment.objects
                .filter(course=course)
                .values_list("student_id", flat=True)
            )

            if not enrolled_ids:
                continue

            # Fetch all student objects in one query
            students = CustomUser.objects.filter(pk__in=enrolled_ids)

            # Which students already have a record for this session?
            already_recorded = set(
                AttendanceRecord.objects
                .filter(session=session)
                .values_list("student_id", flat=True)
            )

            records_to_create = []
            for student in students:
                if student.pk in already_recorded:
                    skipped_total += 1
                    continue

                key = (student.pk, course.pk)
                current_absences = absence_counter.get(key, 0)

                # Decide status:
                #   • 10 % base chance of ABSENT
                #   • Hard cap: never exceed MAX_ABSENCES_PER_COURSE
                if (
                    current_absences < self.MAX_ABSENCES_PER_COURSE
                    and random.random() < 0.10          # 10 % absence rate
                ):
                    status = AttendanceStatus.ABSENT
                    absence_counter[key] = current_absences + 1
                else:
                    status = AttendanceStatus.PRESENT

                records_to_create.append(
                    AttendanceRecord(
                        student=student,
                        session=session,
                        date=session_date,
                        status=status,
                    )
                )

            if records_to_create:
                AttendanceRecord.objects.bulk_create(
                    records_to_create,
                    ignore_conflicts=True,   # safety net for the unique constraint
                )
                created_total += len(records_to_create)

        self.stdout.write(
            f"  → AttendanceRecord: {created_total} created, "
            f"{skipped_total} already existed (skipped)"
        )
