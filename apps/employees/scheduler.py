# apps/employees/scheduler.py
#
# Automated jobs — runs inside the Django process via APScheduler.
#
# Jobs:
#   1. aggregate_attendance   — every day at 23:45 (local TZ)
#      Reads BiometricLog rows and writes DailyEmployeeAttendanceSummary.
#
#   2. apply_deductions       — every day at 01:00 (local TZ)
#      For absences > 72 h old with no approved justification,
#      creates SalaryDeduction rows.
#
#   3. close_ended_sessions   — every 5 minutes
#      Auto-closes student sessions that ended 5+ minutes ago:
#      CASE A (0 scans)  → teacher marked absent, TeacherPunctualityLog created
#      CASE B (1+ scans) → remaining students marked absent, session locked
#
# All jobs are idempotent — safe to re-run.
# APScheduler stores job state in the DB (DjangoJobExecution table),
# so the scheduler survives restarts and avoids duplicate runs.

import logging

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger
from django_apscheduler.jobstores import DjangoJobStore
from django_apscheduler.models import DjangoJobExecution

logger = logging.getLogger(__name__)

_scheduler = None   # module-level singleton


# ---------------------------------------------------------------------------
# Job functions
# ---------------------------------------------------------------------------

def job_aggregate_attendance():
    """
    Nightly job: aggregate BiometricLog → DailyEmployeeAttendanceSummary
    for ALL active employees for today.
    Runs at 23:45 so most check-outs have already been recorded.
    """
    from apps.employees.services import run_daily_aggregation
    try:
        result = run_daily_aggregation()
        logger.info(
            "[scheduler] aggregate_attendance done — date=%s processed=%s errors=%s",
            result["date"], result["processed"], result["errors"],
        )
    except Exception as exc:
        logger.exception("[scheduler] aggregate_attendance FAILED: %s", exc)


def job_apply_deductions():
    """
    Nightly job: create SalaryDeduction rows for unjustified absences
    whose 72-hour window has passed.
    Runs at 01:00 the following day (processes yesterday by default).
    """
    from apps.employees.services import apply_pending_deductions
    try:
        result = apply_pending_deductions()
        logger.info(
            "[scheduler] apply_deductions done — date=%s created=%s skipped=%s errors=%s",
            result["date"], result["created"], result["skipped"], result["errors"],
        )
    except Exception as exc:
        logger.exception("[scheduler] apply_deductions FAILED: %s", exc)


def job_close_ended_sessions():
    """
    Every-5-minutes job: auto-close student sessions that ended 5+ min ago.

    CASE A (0 attendance records) → teacher marked absent, TeacherPunctualityLog created
    CASE B (1+ attendance records) → remaining students marked absent, session locked

    This calls the same logic as `python manage.py close_ended_sessions`
    but runs automatically inside the Django process — no cron needed.
    """
    import datetime
    from django.core.cache import cache
    from django.db import transaction
    from django.utils import timezone

    from apps.scheduling.models import Session
    from apps.attendance.models import (
        AttendanceRecord, AttendanceStatus, TeacherPunctualityLog,
    )
    from apps.academics.models import Enrollment

    GRACE_MINUTES = 5

    try:
        now_local = timezone.localtime(timezone.now())
        today = now_local.date()
        cutoff_time = (now_local - datetime.timedelta(minutes=GRACE_MINUTES)).time()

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

        if not sessions_to_process:
            return  # nothing to do — skip noisy log

        case_a = case_b = absent_marked = 0

        for session in sessions_to_process:
            tt = session.timetable
            course = tt.course
            teacher = tt.teacher
            session_date = tt.session_date

            with transaction.atomic():
                existing_records = AttendanceRecord.objects.filter(session=session)

                if not existing_records.exists():
                    # CASE A: no scans → teacher absent
                    already_logged = TeacherPunctualityLog.objects.filter(
                        teacher=teacher, date=session_date, session=session,
                    ).exists()

                    session.teacher_absent = True
                    session.auto_closed = True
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
                    cache.delete(f"qr_live_stats:{session.pk}")
                    case_a += 1

                else:
                    # CASE B: 1+ scans → mark remaining students absent, lock session
                    enrolled_ids = set(
                        Enrollment.objects
                        .filter(course=course, is_active=True)
                        .values_list("student_id", flat=True)
                    )
                    recorded_ids = set(existing_records.values_list("student_id", flat=True))
                    absent_ids = enrolled_ids - recorded_ids

                    for student_id in absent_ids:
                        AttendanceRecord.objects.get_or_create(
                            student_id=student_id,
                            session=session,
                            defaults={"date": session_date, "status": AttendanceStatus.ABSENT},
                        )
                        cache.delete(f"student_course_status:{student_id}")
                        cache.delete(f"my_justifications:{student_id}")

                    session.attendance_submitted = True
                    session.auto_closed = True
                    session.save(update_fields=[
                        "attendance_submitted", "auto_closed", "updated_at"
                    ])
                    cache.delete(f"qr_live_stats:{session.pk}")

                    absent_marked += len(absent_ids)
                    case_b += 1

        logger.info(
            "[scheduler] close_ended_sessions done — "
            "%d teacher-absent, %d auto-closed (%d students marked absent)",
            case_a, case_b, absent_marked,
        )

    except Exception as exc:
        logger.exception("[scheduler] close_ended_sessions FAILED: %s", exc)


# ---------------------------------------------------------------------------
# Scheduler lifecycle
# ---------------------------------------------------------------------------

def start():
    """
    Start the background scheduler.
    Called once from EmployeesConfig.ready().
    Guards against double-start in Django's auto-reloader (RUN_MAIN check).
    """
    import os
    # Django's dev server forks twice; only start in the child process.
    if os.environ.get("RUN_MAIN") != "true":
        return

    global _scheduler
    if _scheduler is not None:
        return  # already running

    _scheduler = BackgroundScheduler(timezone="Africa/Algiers")
    _scheduler.add_jobstore(DjangoJobStore(), "default")

    # ── Job 1: aggregate attendance at 23:45 every day ───────────────────
    _scheduler.add_job(
        job_aggregate_attendance,
        trigger=CronTrigger(hour=23, minute=45),
        id="aggregate_attendance",
        name="Aggregate employee attendance",
        jobstore="default",
        replace_existing=True,
        misfire_grace_time=3600,
    )

    # ── Job 2: apply deductions at 01:00 every day ───────────────────────
    _scheduler.add_job(
        job_apply_deductions,
        trigger=CronTrigger(hour=1, minute=0),
        id="apply_deductions",
        name="Apply salary deductions",
        jobstore="default",
        replace_existing=True,
        misfire_grace_time=3600,
    )

    # ── Job 3: close ended sessions every 5 minutes ───────────────────────
    _scheduler.add_job(
        job_close_ended_sessions,
        trigger=IntervalTrigger(minutes=5),
        id="close_ended_sessions",
        name="Auto-close ended attendance sessions",
        jobstore="default",
        replace_existing=True,
        misfire_grace_time=300,   # tolerate up to 5 min delay
    )

    _scheduler.start()
    logger.info(
        "[scheduler] APScheduler started — "
        "aggregate_attendance @ 23:45, "
        "apply_deductions @ 01:00, "
        "close_ended_sessions every 5 min (Africa/Algiers)"
    )


def get_last_runs() -> dict:
    """
    Return the last execution record for each job.
    Used by the admin dashboard context.
    """
    result = {}
    for job_id in ("aggregate_attendance", "apply_deductions", "close_ended_sessions"):
        result[job_id] = (
            DjangoJobExecution.objects
            .filter(job_id=job_id)
            .order_by("-run_time")
            .first()
        )
    return result
