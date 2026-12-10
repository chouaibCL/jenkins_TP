# apps/employees/services.py
#
# Pure business logic — no Django views, no HTTP.
#
# Key responsibilities:
#   compute_daily_status()       → real-time status from BiometricLog (no DB write)
#   aggregate_day()              → writes DailyEmployeeAttendanceSummary (idempotent)
#   run_daily_aggregation()      → nightly cron; processes all active employees
#   apply_pending_deductions()   → finds penalized absences and writes SalaryDeduction rows
#   review_justification()       → approve/reject; auto-waives deduction on approve
#   log_fingerprint_checkin()    → called by biometric API ingest endpoint
#   log_manual_attendance()      → called by admin manual-entry view

import datetime
import logging
from decimal import Decimal
from typing import Optional

from django.db import transaction
from django.db.models import QuerySet
from django.utils import timezone

from .models import (
    MORNING_START,
    AFTERNOON_START,
    JUSTIFICATION_DEADLINE_HOURS,
    BiometricLog,
    DailyEmployeeAttendanceSummary,
    DeductionStatus,
    EmployeeAbsenceJustification,
    EmployeeProfile,
    EmployeeShift,
    JustificationStatus,
    SalaryDeduction,
)

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Status result (no ORM write)
# ---------------------------------------------------------------------------

class DailyAttendanceResult:
    """Immutable result of compute_daily_status()."""

    def __init__(
        self,
        is_absent: bool,
        first_check_in: Optional[datetime.time],
        last_check_out: Optional[datetime.time],
        worked_minutes: int,
        late_minutes: int,
        source: str = "",
    ):
        self.is_absent      = is_absent
        self.first_check_in = first_check_in
        self.last_check_out = last_check_out
        self.worked_minutes = worked_minutes
        self.late_minutes   = late_minutes
        self.source         = source   # 'FINGERPRINT' | 'MANUAL' | ''

    @property
    def status_label(self) -> str:
        if self.is_absent:
            return "absent"
        if self.late_minutes > 0:
            return "late"
        return "present"

    def __repr__(self):
        return (
            f"DailyAttendanceResult("
            f"status={self.status_label}, "
            f"worked={self.worked_minutes}min, "
            f"late={self.late_minutes}min, "
            f"source={self.source})"
        )


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _logs_for_day(employee_id: int, date: datetime.date) -> QuerySet:
    """Return ordered BiometricLog entries for one employee on one day."""
    day_start = timezone.make_aware(datetime.datetime.combine(date, datetime.time.min))
    day_end   = timezone.make_aware(datetime.datetime.combine(date, datetime.time.max))
    return (
        BiometricLog.objects
        .filter(employee_id=employee_id, timestamp__range=(day_start, day_end))
        .order_by("timestamp")
    )


# ---------------------------------------------------------------------------
# Core attendance computation
# ---------------------------------------------------------------------------

def compute_daily_status(
    employee_id: int,
    date: datetime.date,
    is_guard: bool,
    shift: Optional[EmployeeShift] = None,
) -> DailyAttendanceResult:
    """
    Derive attendance status from BiometricLog without writing anything.

    Regular employees:
      - Expected start: 08:00
      - late_minutes = max(0, first_check_in − 08:00)

    Guards:
      - shift must be provided; logs outside the shift window are ignored.
      - late_minutes = max(0, first_check_in − shift.start_time)

    source: taken from the first log's source field so UI can show
    whether the day was recorded via fingerprint or manual entry.
    """
    logs = list(_logs_for_day(employee_id, date))

    if is_guard and shift:
        logs = [
            log for log in logs
            if shift.start_time <= log.timestamp.time() <= shift.end_time
        ]

    if not logs:
        return DailyAttendanceResult(
            is_absent=True,
            first_check_in=None,
            last_check_out=None,
            worked_minutes=0,
            late_minutes=0,
            source="",
        )

    first_ts   = logs[0].timestamp
    last_ts    = logs[-1].timestamp
    first_time = first_ts.time()
    last_time  = last_ts.time()
    source     = logs[0].source   # fingerprint or manual

    worked_minutes = int((last_ts - first_ts).total_seconds() // 60)

    expected_start = shift.start_time if (is_guard and shift) else MORNING_START
    expected_dt    = datetime.datetime.combine(date, expected_start)
    actual_dt      = datetime.datetime.combine(date, first_time)
    late_seconds   = (actual_dt - expected_dt).total_seconds()
    late_minutes   = max(0, int(late_seconds // 60))

    return DailyAttendanceResult(
        is_absent=False,
        first_check_in=first_time,
        last_check_out=last_time,
        worked_minutes=worked_minutes,
        late_minutes=late_minutes,
        source=source,
    )


# ---------------------------------------------------------------------------
# 72-hour penalization helpers
# ---------------------------------------------------------------------------

def _absence_deadline_passed(absence_date: datetime.date) -> bool:
    """True if the 72-hour justification window for absence_date has closed."""
    deadline    = timezone.now() - datetime.timedelta(hours=JUSTIFICATION_DEADLINE_HOURS)
    absence_end = timezone.make_aware(
        datetime.datetime.combine(absence_date, datetime.time.max)
    )
    return absence_end < deadline


def is_penalized(employee_id: int, absence_date: datetime.date) -> bool:
    """
    True if:
      1. The employee was absent on absence_date.
      2. The 72-hour window has closed.
      3. No APPROVED justification exists.

    Never stored — always computed on demand.
    """
    if not _absence_deadline_passed(absence_date):
        return False
    return not EmployeeAbsenceJustification.objects.filter(
        employee_id=employee_id,
        date=absence_date,
        status=JustificationStatus.APPROVED,
    ).exists()


def is_waiting_justification(employee_id: int, absence_date: datetime.date) -> bool:
    """
    True if: absent + window still open + no justification submitted yet.
    """
    if _absence_deadline_passed(absence_date):
        return False
    return not EmployeeAbsenceJustification.objects.filter(
        employee_id=employee_id,
        date=absence_date,
    ).exists()


# ---------------------------------------------------------------------------
# Biometric / Fingerprint log ingestion
# ---------------------------------------------------------------------------

@transaction.atomic
def log_fingerprint_checkin(
    *,
    employee,
    timestamp: datetime.datetime,
    device_id: str = "",
) -> BiometricLog:
    """
    Record a biometric device event (fingerprint check-in or check-out).

    Called by the biometric ingest API endpoint.
    No deduplication is applied — the device may send the same timestamp
    twice; that is acceptable (the aggregation takes first/last anyway).
    """
    log = BiometricLog.objects.create(
        employee=employee,
        timestamp=timestamp,
        device_id=device_id,
        source=BiometricLog.SOURCE_FINGERPRINT,
    )
    logger.info(
        "Fingerprint log created: employee=%s, ts=%s, device=%s",
        employee.pk, timestamp, device_id,
    )
    return log


# ---------------------------------------------------------------------------
# Manual attendance entry (admin)
# ---------------------------------------------------------------------------

@transaction.atomic
def log_manual_attendance(
    *,
    employee,
    date: datetime.date,
    check_in: datetime.time,
    check_out: Optional[datetime.time] = None,
    admin_user,
) -> DailyEmployeeAttendanceSummary:
    """
    Admin override: replaces any prior MANUAL logs for the given (employee, date)
    and re-runs the day's aggregation.

    Fingerprint-sourced logs for the same day are preserved — the manual
    entry only replaces previously-saved manual logs. If BOTH fingerprint
    and manual logs exist for the same day, the earliest check-in and
    latest check-out across all sources are used by the aggregator.

    Returns the updated DailyEmployeeAttendanceSummary.
    """
    if check_out and check_out <= check_in:
        raise ValueError("Check-out must be after check-in.")

    day_start = timezone.make_aware(datetime.datetime.combine(date, datetime.time.min))
    day_end   = timezone.make_aware(datetime.datetime.combine(date, datetime.time.max))

    # Remove previous manual logs for this day only
    BiometricLog.objects.filter(
        employee=employee,
        timestamp__range=(day_start, day_end),
        source=BiometricLog.SOURCE_MANUAL,
    ).delete()

    ci_dt = timezone.make_aware(datetime.datetime.combine(date, check_in))
    BiometricLog.objects.create(
        employee=employee,
        timestamp=ci_dt,
        device_id="MANUAL",
        source=BiometricLog.SOURCE_MANUAL,
    )

    if check_out:
        co_dt = timezone.make_aware(datetime.datetime.combine(date, check_out))
        BiometricLog.objects.create(
            employee=employee,
            timestamp=co_dt,
            device_id="MANUAL",
            source=BiometricLog.SOURCE_MANUAL,
        )

    logger.info(
        "Manual attendance logged by admin=%s for employee=%s date=%s",
        admin_user.pk, employee.pk, date,
    )

    return aggregate_day(employee.pk, date)


@transaction.atomic
def clear_manual_attendance(
    *,
    employee,
    date: datetime.date,
) -> DailyEmployeeAttendanceSummary:
    """Remove manual logs for (employee, date) and re-aggregate."""
    day_start = timezone.make_aware(datetime.datetime.combine(date, datetime.time.min))
    day_end   = timezone.make_aware(datetime.datetime.combine(date, datetime.time.max))
    BiometricLog.objects.filter(
        employee=employee,
        timestamp__range=(day_start, day_end),
        source=BiometricLog.SOURCE_MANUAL,
    ).delete()
    return aggregate_day(employee.pk, date)


# ---------------------------------------------------------------------------
# Day aggregation
# ---------------------------------------------------------------------------

def aggregate_day(
    employee_id: int,
    date: datetime.date,
) -> DailyEmployeeAttendanceSummary:
    """
    Compute and persist DailyEmployeeAttendanceSummary for one employee/day.
    Idempotent — safe to re-run.
    """
    try:
        profile = EmployeeProfile.objects.get(user_id=employee_id)
    except EmployeeProfile.DoesNotExist:
        logger.warning("No EmployeeProfile for employee_id=%s; skipping.", employee_id)
        raise

    shift = None
    if profile.is_guard:
        shift = EmployeeShift.objects.filter(employee_id=employee_id, date=date).first()

    result = compute_daily_status(
        employee_id=employee_id,
        date=date,
        is_guard=profile.is_guard,
        shift=shift,
    )

    summary, _ = DailyEmployeeAttendanceSummary.objects.update_or_create(
        employee_id=employee_id,
        date=date,
        defaults={
            "first_check_in":  result.first_check_in,
            "last_check_out":  result.last_check_out,
            "worked_minutes":  result.worked_minutes,
            "late_minutes":    result.late_minutes,
            "is_absent":       result.is_absent,
            "source":          result.source,
        },
    )
    return summary


def run_daily_aggregation(
    target_date: Optional[datetime.date] = None,
) -> dict:
    """
    Aggregate attendance for ALL active employees for target_date.
    Defaults to today (server local time).
    Called by: cron at 23:59, or management command, or manual admin trigger.
    """
    from apps.accounts.models import CustomUser

    if target_date is None:
        target_date = timezone.localdate()

    employees = (
        CustomUser.objects
        .filter(role="EMPLOYEE", is_active=True)
        .select_related("employee_profile")
    )

    processed = errors = 0
    for emp in employees:
        try:
            aggregate_day(emp.pk, target_date)
            processed += 1
        except Exception as exc:
            logger.error(
                "aggregate_day failed for employee=%s date=%s: %s",
                emp.pk, target_date, exc,
            )
            errors += 1

    return {"date": target_date, "processed": processed, "errors": errors}


# ---------------------------------------------------------------------------
# Salary deduction application  ← NEW
# ---------------------------------------------------------------------------

@transaction.atomic
def apply_pending_deductions(
    target_date: Optional[datetime.date] = None,
) -> dict:
    """
    Find all employees who:
      1. Have a DailyEmployeeAttendanceSummary with is_absent=True for target_date.
      2. The 72-hour justification window has passed (absence_date + 72h < now).
      3. No APPROVED justification exists.
      4. No SalaryDeduction row already exists for (employee, absence_date).

    Creates one SalaryDeduction per qualifying employee/date.

    Returns {"date": date, "created": n, "skipped": n, "errors": n}
    """
    from apps.accounts.models import CustomUser

    if target_date is None:
        target_date = timezone.localdate() - datetime.timedelta(days=1)

    if not _absence_deadline_passed(target_date):
        logger.info(
            "apply_pending_deductions: 72-hour window not yet closed for %s; skipping.",
            target_date,
        )
        return {"date": target_date, "created": 0, "skipped": 0, "errors": 0}

    absent_summaries = DailyEmployeeAttendanceSummary.objects.filter(
        date=target_date,
        is_absent=True,
    ).select_related("employee__employee_profile")

    created = skipped = errors = 0

    for summary in absent_summaries:
        employee = summary.employee
        try:
            profile = employee.employee_profile
        except EmployeeProfile.DoesNotExist:
            errors += 1
            continue

        # Skip if APPROVED justification exists
        has_approved = EmployeeAbsenceJustification.objects.filter(
            employee=employee,
            date=target_date,
            status=JustificationStatus.APPROVED,
        ).exists()
        if has_approved:
            skipped += 1
            continue

        # Skip if deduction already created
        already_exists = SalaryDeduction.objects.filter(
            employee=employee,
            absence_date=target_date,
        ).exists()
        if already_exists:
            skipped += 1
            continue

        daily_amount = profile.daily_salary

        SalaryDeduction.objects.create(
            employee=employee,
            absence_date=target_date,
            amount=daily_amount,
            status=DeductionStatus.PENDING,
            reason=(
                f"Unjustified absence on {target_date} — "
                f"72-hour justification window expired without an approved justification."
            ),
        )
        created += 1
        logger.info(
            "SalaryDeduction created: employee=%s date=%s amount=%s",
            employee.pk, target_date, daily_amount,
        )

    return {"date": target_date, "created": created, "skipped": skipped, "errors": errors}


# ---------------------------------------------------------------------------
# Justification workflow
# ---------------------------------------------------------------------------

@transaction.atomic
def submit_justification(
    *,
    employee,
    date: datetime.date,
    reason: str,
    file=None,
    submitted_by=None,
) -> EmployeeAbsenceJustification:
    """
    Submit (or resubmit) a justification for an absence date.

    Raises ValueError if:
      - No recorded absence for that date.
      - The 72-hour window has passed.
    """
    if not DailyEmployeeAttendanceSummary.objects.filter(
        employee=employee, date=date, is_absent=True
    ).exists():
        raise ValueError(f"No recorded absence for {employee.get_full_name()} on {date}.")

    if _absence_deadline_passed(date):
        raise ValueError(
            f"The 72-hour justification window for {date} has passed. "
            "Contact your administrator if you believe this is an error."
        )

    j, _ = EmployeeAbsenceJustification.objects.get_or_create(
        employee=employee,
        date=date,
        defaults={
            "reason": reason,
            "status": JustificationStatus.PENDING,
        },
    )
    # Resubmission: reset to PENDING
    j.reason      = reason
    j.status      = JustificationStatus.PENDING
    j.reviewed_by = None
    j.reviewed_at = None
    j.review_note = ""
    if file is not None:
        j.file = file
    j.save()
    return j


@transaction.atomic
def review_justification(
    justification: EmployeeAbsenceJustification,
    *,
    approve: bool,
    reviewer,
    review_note: str = "",
) -> EmployeeAbsenceJustification:
    """
    Approve or reject a justification.

    On APPROVE:
      - Justification status → APPROVED.
      - Any matching SalaryDeduction (PENDING or APPLIED) is automatically WAIVED.

    On REJECT:
      - Justification status → REJECTED.
      - apply_pending_deductions() will create (or retain) the deduction on its next run.
    """
    justification.status      = JustificationStatus.APPROVED if approve else JustificationStatus.REJECTED
    justification.reviewed_by = reviewer
    justification.reviewed_at = timezone.now()
    justification.review_note = review_note
    justification.save()

    if approve:
        # Auto-waive any matching salary deduction
        try:
            deduction = SalaryDeduction.objects.get(
                employee=justification.employee,
                absence_date=justification.date,
            )
            if deduction.status != DeductionStatus.WAIVED:
                deduction.waive(
                    admin_user=reviewer,
                    note=f"Auto-waived: justification #{justification.pk} approved by {reviewer.get_full_name()}.",
                    justification=justification,
                )
        except SalaryDeduction.DoesNotExist:
            pass   # Deduction not yet created — no action needed

    return justification


@transaction.atomic
def waive_deduction(
    deduction: SalaryDeduction,
    *,
    admin_user,
    note: str = "",
) -> SalaryDeduction:
    """Manually waive a salary deduction (admin action, outside justification flow)."""
    deduction.waive(admin_user=admin_user, note=note)
    logger.info(
        "SalaryDeduction waived manually: id=%s employee=%s date=%s by admin=%s",
        deduction.pk, deduction.employee_id, deduction.absence_date, admin_user.pk,
    )
    return deduction


@transaction.atomic
def mark_deduction_applied(deduction: SalaryDeduction) -> SalaryDeduction:
    """Mark a salary deduction as applied to payroll."""
    deduction.mark_applied()
    return deduction


# ---------------------------------------------------------------------------
# Dashboard query helpers
# ---------------------------------------------------------------------------

def get_absent_today():
    """Return DailyEmployeeAttendanceSummary rows for today's absences."""
    return (
        DailyEmployeeAttendanceSummary.objects
        .filter(date=timezone.localdate(), is_absent=True)
        .select_related("employee", "employee__employee_profile")
        .order_by("employee__last_name", "employee__first_name")
    )


def get_waiting_justification():
    """
    Absent employees who have NOT submitted a justification yet
    and whose 72h window is still open.
    """
    today    = timezone.localdate()
    cutoff   = today - datetime.timedelta(hours=JUSTIFICATION_DEADLINE_HOURS / 24)
    deadline = timezone.now() - datetime.timedelta(hours=JUSTIFICATION_DEADLINE_HOURS)

    absent_summaries = DailyEmployeeAttendanceSummary.objects.filter(
        is_absent=True,
        date__gte=cutoff,
    ).select_related("employee", "employee__employee_profile")

    submitted_pairs = set(
        EmployeeAbsenceJustification.objects
        .filter(date__gte=cutoff)
        .values_list("employee_id", "date")
    )

    result = []
    for s in absent_summaries:
        absence_end = timezone.make_aware(
            datetime.datetime.combine(s.date, datetime.time.max)
        )
        if absence_end < deadline:
            continue   # window closed
        if (s.employee_id, s.date) not in submitted_pairs:
            result.append(s)
    return result


def get_penalized_employees() -> list[dict]:
    """
    Return a list of {employee, date, amount} for pending/unwaived deductions.
    """
    deductions = (
        SalaryDeduction.objects
        .filter(status=DeductionStatus.PENDING)
        .select_related("employee", "employee__employee_profile")
        .order_by("-absence_date")
    )
    return [
        {
            "employee":     d.employee,
            "date":         d.absence_date,
            "amount":       d.amount,
            "deduction_id": d.pk,
        }
        for d in deductions
    ]


def get_employee_deduction_summary(employee) -> dict:
    """
    Return deduction totals for one employee.

    Shape:
    {
        "total_deductions": Decimal,
        "pending": Decimal,
        "applied": Decimal,
        "waived": Decimal,
        "deductions": [SalaryDeduction, ...]
    }
    """
    deductions = SalaryDeduction.objects.filter(employee=employee).order_by("-absence_date")
    total   = sum(d.amount for d in deductions if d.status != DeductionStatus.WAIVED)
    pending = sum(d.amount for d in deductions if d.status == DeductionStatus.PENDING)
    applied = sum(d.amount for d in deductions if d.status == DeductionStatus.APPLIED)
    waived  = sum(d.amount for d in deductions if d.status == DeductionStatus.WAIVED)
    return {
        "total_deductions": total,
        "pending":          pending,
        "applied":          applied,
        "waived":           waived,
        "deductions":       list(deductions),
    }
