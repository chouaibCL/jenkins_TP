# apps/attendance/management/commands/backfill_teacher_absences.py
#
# Backfill teacher absence data for historical sessions already in the database.
#
# Run ONCE after deploying the teacher_absent feature to populate existing data:
#
#   python manage.py backfill_teacher_absences
#   python manage.py backfill_teacher_absences --dry-run          # preview only
#   python manage.py backfill_teacher_absences --from-date 2025-09-01
#   python manage.py backfill_teacher_absences --teacher-id 42    # one teacher
#
# What it does for every PAST session already in the database:
#
#   CASE A — attendance_submitted=True AND 0 AttendanceRecords exist
#     → The session was submitted with no data (shouldn't happen in normal flow,
#       but can occur from old data / seeds). Treat as teacher absent.
#     → Set teacher_absent=True, create TeacherPunctualityLog if not already there.
#
#   CASE B — attendance_submitted=False AND 0 AttendanceRecords AND session is past
#     → Session ended, nothing was recorded, close_ended_sessions never ran on it
#       (e.g. it existed before the feature was deployed).
#     → Set teacher_absent=True, create TeacherPunctualityLog if not already there.
#
#   CASE C — attendance_submitted=True AND 1+ AttendanceRecords exist
#     → Normal submitted session. Teacher was present. Nothing to do.
#
#   CASE D — attendance_submitted=False AND 1+ AttendanceRecords exist (ongoing)
#     → Session is either still live or partially recorded. Skip — let
#       close_ended_sessions handle it in real time.
#
# The command is SAFE TO RUN MULTIPLE TIMES — it is fully idempotent:
#   - It never overwrites teacher_absent=True sessions already processed.
#   - It uses get_or_create for TeacherPunctualityLog so no duplicates.
#   - It never modifies AttendanceRecord rows.
#
# Summary line printed at the end shows exactly what was done.

import datetime
import logging

from django.core.cache import cache
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = (
        "Backfill teacher_absent flag and TeacherPunctualityLog entries "
        "for historical sessions that ended with zero attendance records."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Preview changes without writing anything to the database.",
        )
        parser.add_argument(
            "--from-date",
            type=str,
            default=None,
            metavar="YYYY-MM-DD",
            help=(
                "Only process sessions on or after this date. "
                "Defaults to the earliest session in the database."
            ),
        )
        parser.add_argument(
            "--to-date",
            type=str,
            default=None,
            metavar="YYYY-MM-DD",
            help=(
                "Only process sessions on or before this date. "
                "Defaults to yesterday (never touches today's live sessions)."
            ),
        )
        parser.add_argument(
            "--teacher-id",
            type=int,
            default=None,
            metavar="ID",
            help="Limit backfill to sessions belonging to one specific teacher.",
        )
        parser.add_argument(
            "--session-type",
            type=str,
            choices=["COURS", "TD", "TP"],
            default=None,
            metavar="TYPE",
            help="Limit backfill to one session type (COURS, TD, or TP).",
        )

    def handle(self, *args, **options):
        dry_run      = options["dry_run"]
        teacher_id   = options["teacher_id"]
        session_type = options["session_type"]

        # ── Date bounds ────────────────────────────────────────────────────
        today = timezone.localdate()
        yesterday = today - datetime.timedelta(days=1)

        try:
            from_date = (
                datetime.date.fromisoformat(options["from_date"])
                if options["from_date"] else None
            )
            to_date = (
                datetime.date.fromisoformat(options["to_date"])
                if options["to_date"] else yesterday
            )
        except ValueError as e:
            raise CommandError(f"Invalid date format: {e}. Use YYYY-MM-DD.")

        if to_date >= today:
            self.stdout.write(
                self.style.WARNING(
                    f"  ⚠  --to-date ({to_date}) is today or future. "
                    f"Clamping to yesterday ({yesterday}) to avoid touching live sessions."
                )
            )
            to_date = yesterday

        # ── Import models ──────────────────────────────────────────────────
        from apps.scheduling.models import Session
        from apps.attendance.models import (
            AttendanceRecord,
            TeacherPunctualityLog,
        )

        # ── Build the base queryset of candidate sessions ──────────────────
        # We want past sessions where teacher_absent is not yet set.
        qs = (
            Session.objects
            .select_related(
                "timetable__course",
                "timetable__teacher",
                "timetable__classroom",
            )
            .filter(
                teacher_absent=False,           # not yet flagged
                timetable__session_date__lte=to_date,  # only past sessions
            )
        )

        if from_date:
            qs = qs.filter(timetable__session_date__gte=from_date)

        if teacher_id:
            qs = qs.filter(timetable__teacher_id=teacher_id)

        if session_type:
            qs = qs.filter(timetable__session_type=session_type)

        total_candidates = qs.count()

        if total_candidates == 0:
            self.stdout.write(self.style.SUCCESS(
                "No candidate sessions found. Nothing to backfill."
            ))
            return

        self.stdout.write(
            f"\nFound {total_candidates} candidate sessions "
            f"(date range: {from_date or 'earliest'} → {to_date})"
        )
        if dry_run:
            self.stdout.write(self.style.WARNING("  [DRY RUN — no changes will be saved]\n"))
        else:
            self.stdout.write("")

        # ── Process each session ───────────────────────────────────────────
        case_a_count  = 0   # submitted=True,  0 records → teacher absent
        case_b_count  = 0   # submitted=False, 0 records → teacher absent
        case_c_count  = 0   # submitted=True,  1+ records → teacher present (skip)
        case_d_count  = 0   # submitted=False, 1+ records → partial/live (skip)
        log_created   = 0
        log_skipped   = 0

        for session in qs.iterator(chunk_size=200):
            tt           = session.timetable
            teacher      = tt.teacher
            course       = tt.course
            session_date = tt.session_date

            record_count = AttendanceRecord.objects.filter(session=session).count()
            has_records  = record_count > 0

            if session.attendance_submitted and not has_records:
                # CASE A: submitted but empty — teacher absent
                case_label = "A"
                case_a_count += 1
                is_teacher_absent = True

            elif not session.attendance_submitted and not has_records:
                # CASE B: never submitted, no records, past date — teacher absent
                case_label = "B"
                case_b_count += 1
                is_teacher_absent = True

            elif session.attendance_submitted and has_records:
                # CASE C: normal submitted session — skip
                case_c_count += 1
                continue

            else:
                # CASE D: not submitted but has partial records — skip
                case_d_count += 1
                continue

            # ── Flag the session ───────────────────────────────────────────
            action_prefix = "[DRY RUN] " if dry_run else ""

            self.stdout.write(
                f"  {action_prefix}CASE {case_label} → session {session.pk} "
                f"| {course.name} ({tt.session_type}) "
                f"| {session_date} {tt.start_time}–{tt.end_time} "
                f"| teacher: {teacher.get_full_name() or teacher.username}"
            )

            if not dry_run:
                with transaction.atomic():
                    # Mark the session as teacher_absent.
                    # BUG FIX: also clear attendance_submitted for CASE A sessions
                    # (submitted=True but 0 records). A teacher-absent session must
                    # never have attendance_submitted=True, or the dashboard
                    # double-counts it as both "absent" and "submitted".
                    session.teacher_absent = True
                    session.auto_closed = True
                    session.attendance_submitted = False  # clear bad state from CASE A
                    session.save(update_fields=[
                        "teacher_absent", "auto_closed", "attendance_submitted", "updated_at"
                    ])
                    cache.delete(f"qr_live_stats:{session.pk}")

                    # Create a TeacherPunctualityLog entry if one doesn't exist
                    log, created = TeacherPunctualityLog.objects.get_or_create(
                        teacher=teacher,
                        date=session_date,
                        session=session,
                        defaults={
                            "status": "ABSENT",
                            "reason": (
                                f"[BACKFILLED] No attendance recorded for "
                                f"{course.name} ({tt.session_type}) on {session_date} "
                                f"({tt.start_time}–{tt.end_time}). "
                                f"Teacher considered absent (historical backfill)."
                            ),
                        },
                    )
                    if created:
                        log_created += 1
                        self.stdout.write(
                            self.style.SUCCESS(f"    ✓ TeacherPunctualityLog created (id={log.pk})")
                        )
                    else:
                        log_skipped += 1
                        self.stdout.write(
                            f"    – TeacherPunctualityLog already exists (id={log.pk}), skipped."
                        )
            else:
                # Dry run: check what WOULD happen with the log
                already_exists = TeacherPunctualityLog.objects.filter(
                    teacher=teacher,
                    date=session_date,
                    session=session,
                ).exists()
                if already_exists:
                    log_skipped += 1
                    self.stdout.write(
                        f"    – [DRY RUN] TeacherPunctualityLog already exists, would skip."
                    )
                else:
                    log_created += 1
                    self.stdout.write(
                        self.style.SUCCESS(
                            f"    ✓ [DRY RUN] Would create TeacherPunctualityLog."
                        )
                    )

        # ── Summary ────────────────────────────────────────────────────────
        teacher_absent_total = case_a_count + case_b_count
        prefix = "[DRY RUN] " if dry_run else ""

        summary_lines = [
            f"\n{prefix}═══ Backfill Summary ═══",
            f"  Total sessions examined : {total_candidates}",
            f"  Case A (submitted, empty): {case_a_count}  → teacher absent",
            f"  Case B (open, empty, past): {case_b_count}  → teacher absent",
            f"  Case C (submitted, records): {case_c_count}  → teacher present (skipped)",
            f"  Case D (open, partial): {case_d_count}  → in-progress (skipped)",
            f"  ─────────────────────────────────────────",
            f"  Sessions flagged teacher_absent: {teacher_absent_total}",
            f"  TeacherPunctualityLog created  : {log_created}",
            f"  TeacherPunctualityLog skipped  : {log_skipped} (already existed)",
        ]

        if dry_run:
            summary_lines.append("\n  ⚠  DRY RUN — nothing was written. Remove --dry-run to apply.")
        else:
            summary_lines.append(
                f"\n  ✓  Done. Run the dept-head teacher-absences dashboard to review results."
            )

        self.stdout.write(self.style.SUCCESS("\n".join(summary_lines)))
        logger.info(
            "backfill_teacher_absences completed: "
            f"{teacher_absent_total} sessions flagged, "
            f"{log_created} logs created, dry_run={dry_run}"
        )