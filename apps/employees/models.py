# apps/employees/models.py
#
# Design principles:
#   - BiometricLog is the single source of truth for raw fingerprint/biometric events.
#   - Attendance status (present/absent/late) is COMPUTED, not stored,
#     except in DailyEmployeeAttendanceSummary which is a precomputed cache.
#   - The 72-hour justification deadline and "penalized" status are
#     always derived dynamically — never stored as flags on BiometricLog.
#   - SalaryDeduction is written by the nightly job (or on-demand by admin)
#     ONLY when: absence is confirmed + 72h window closed + no APPROVED justification.
#   - A deduction can be waived by admin at any time; waiver is stored on the record.

import datetime
from django.db import models
from django.db.models import UniqueConstraint
from django.core.exceptions import ValidationError
from django.utils import timezone
from django.utils.translation import gettext_lazy as _


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

MORNING_START   = datetime.time(8,  0)
MORNING_END     = datetime.time(12, 0)
AFTERNOON_START = datetime.time(13, 0)
AFTERNOON_END   = datetime.time(16, 30)

GUARD_WINDOW_START = datetime.time(6,  0)
GUARD_WINDOW_END   = datetime.time(22, 0)

JUSTIFICATION_DEADLINE_HOURS = 72

# Deduction: 1 day salary = monthly_salary / 30
DEDUCTION_DAYS_PER_UNJUSTIFIED_ABSENCE = 1


class JustificationStatus(models.TextChoices):
    PENDING  = "PENDING",  _("Pending")
    APPROVED = "APPROVED", _("Approved")
    REJECTED = "REJECTED", _("Rejected")


class DeductionStatus(models.TextChoices):
    PENDING = "PENDING", _("Pending")   # deduction created, not yet applied to payroll
    APPLIED = "APPLIED", _("Applied")   # applied to payroll
    WAIVED  = "WAIVED",  _("Waived")    # admin manually waived


# ---------------------------------------------------------------------------
# 1. EmployeeProfile
# ---------------------------------------------------------------------------

class EmployeeProfile(models.Model):
    """
    Extends CustomUser for EMPLOYEE-role users.
    is_guard = True  → shift-based schedule
    is_guard = False → fixed morning/afternoon schedule (08:00–12:00, 13:00–16:30)

    monthly_salary is required for deduction calculations.
    daily_deduction is auto-computed as monthly_salary / 30.
    """

    user = models.OneToOneField(
        "accounts.CustomUser",
        on_delete=models.CASCADE,
        related_name="employee_profile",
        limit_choices_to={"role": "EMPLOYEE"},
    )
    is_guard = models.BooleanField(
        default=False,
        help_text=_("Guards work shift-based hours; regular employees have fixed morning/afternoon hours."),
    )
    job_title = models.CharField(max_length=120, blank=True)
    monthly_salary = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        default=0,
        help_text=_("Monthly gross salary used for deduction calculations."),
    )
    # fingerprint_id: the ID enrolled in the biometric device for this employee.
    # When the device pushes a log, it sends this ID. Allows device-ID → user mapping.
    fingerprint_id = models.CharField(
        max_length=64,
        blank=True,
        unique=True,
        null=True,
        help_text=_("Fingerprint device enrollment ID. Must match the biometric device's user ID."),
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = _("Employee Profile")
        verbose_name_plural = _("Employee Profiles")

    @property
    def daily_salary(self):
        """1/30 of monthly salary, used as base deduction unit."""
        return round(self.monthly_salary / 30, 2)

    def __str__(self):
        kind = _("Guard") if self.is_guard else _("Staff")
        return f"{self.user.get_full_name()} ({kind})"


# ---------------------------------------------------------------------------
# 2. EmployeeShift  (guards only)
# ---------------------------------------------------------------------------

class EmployeeShift(models.Model):
    """
    One row per guard per working day. Constrains which BiometricLog
    entries are valid for that day.
    """

    employee   = models.ForeignKey(
        "accounts.CustomUser",
        on_delete=models.CASCADE,
        related_name="shifts",
        limit_choices_to={"role": "EMPLOYEE"},
    )
    date       = models.DateField()
    start_time = models.TimeField()
    end_time   = models.TimeField()

    class Meta:
        verbose_name = _("Employee Shift")
        verbose_name_plural = _("Employee Shifts")
        constraints = [
            UniqueConstraint(fields=["employee", "date"], name="unique_employee_shift_date"),
        ]
        ordering = ["-date"]

    def clean(self):
        if self.start_time and self.end_time:
            if self.start_time >= self.end_time:
                raise ValidationError(_("Shift start time must be before end time."))
            if self.start_time < GUARD_WINDOW_START:
                raise ValidationError(_("Guard shifts cannot start before 06:00."))
            if self.end_time > GUARD_WINDOW_END:
                raise ValidationError(_("Guard shifts cannot end after 22:00."))
            duration = (
                datetime.datetime.combine(datetime.date.today(), self.end_time)
                - datetime.datetime.combine(datetime.date.today(), self.start_time)
            )
            if duration != datetime.timedelta(hours=8):
                raise ValidationError(_("Guard shifts must be exactly 8 hours."))

    def __str__(self):
        return f"{self.employee.get_full_name()} | {self.date} | {self.start_time}–{self.end_time}"


# ---------------------------------------------------------------------------
# 3. BiometricLog  (source of truth for all attendance events)
# ---------------------------------------------------------------------------

class BiometricLog(models.Model):
    """
    Raw check-in / check-out event. Populated by two sources:
      - source='FINGERPRINT': pushed by the biometric device via API
        (POST /api/employees/biometric/ingest/)  — device_id identifies the hardware unit.
      - source='MANUAL': created by admin via the manual attendance UI.

    No business logic is applied at ingestion time.
    All status derivation happens in the service layer.
    """

    SOURCE_FINGERPRINT = "FINGERPRINT"
    SOURCE_MANUAL      = "MANUAL"
    SOURCE_CHOICES = [
        (SOURCE_FINGERPRINT, _("Fingerprint Device")),
        (SOURCE_MANUAL,      _("Manual Entry (Admin)")),
    ]

    employee  = models.ForeignKey(
        "accounts.CustomUser",
        on_delete=models.CASCADE,
        related_name="biometric_logs",
        limit_choices_to={"role": "EMPLOYEE"},
    )
    timestamp = models.DateTimeField(db_index=True)
    device_id = models.CharField(
        max_length=64,
        blank=True,
        help_text=_("Hardware device identifier (e.g. 'GATE-01'). Empty for manual entries."),
    )
    source    = models.CharField(
        max_length=16,
        choices=SOURCE_CHOICES,
        default=SOURCE_FINGERPRINT,
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = _("Biometric Log")
        verbose_name_plural = _("Biometric Logs")
        ordering = ["timestamp"]
        indexes = [
            models.Index(fields=["employee", "timestamp"], name="biolog_emp_ts_idx"),
        ]

    def __str__(self):
        return f"{self.employee.get_full_name()} @ {self.timestamp:%Y-%m-%d %H:%M} [{self.source}]"


# ---------------------------------------------------------------------------
# 4. EmployeeAbsenceJustification
# ---------------------------------------------------------------------------

class EmployeeAbsenceJustification(models.Model):
    """
    A justification an employee submits within 72 hours of an absence date.

    Lifecycle:
        PENDING  → submitted, awaiting admin review.
        APPROVED → absence is excused; no salary deduction applied / existing deduction waived.
        REJECTED → absence stays unjustified; deduction proceeds.

    After 72 hours with no APPROVED justification the absence is "penalized"
    and a SalaryDeduction is written by the nightly job.

    One justification per (employee, date). Resubmission overwrites (reset to PENDING).
    """

    employee     = models.ForeignKey(
        "accounts.CustomUser",
        on_delete=models.CASCADE,
        related_name="employee_justifications",
        limit_choices_to={"role": "EMPLOYEE"},
    )
    date         = models.DateField(
        help_text=_("The absence date this justification covers."),
    )
    reason       = models.TextField()
    file         = models.FileField(
        upload_to="employee_justifications/%Y/%m/",
        blank=True,
        null=True,
        help_text=_("Optional supporting document (medical certificate, official letter, etc.)."),
    )
    status       = models.CharField(
        max_length=10,
        choices=JustificationStatus.choices,
        default=JustificationStatus.PENDING,
    )
    submitted_at = models.DateTimeField(auto_now_add=True)
    reviewed_by  = models.ForeignKey(
        "accounts.CustomUser",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="employee_justifications_reviewed",
        limit_choices_to={"role__in": ["ADMIN"]},
    )
    reviewed_at  = models.DateTimeField(null=True, blank=True)
    review_note  = models.TextField(blank=True)
    updated_at   = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = _("Employee Absence Justification")
        verbose_name_plural = _("Employee Absence Justifications")
        constraints = [
            UniqueConstraint(
                fields=["employee", "date"],
                name="unique_employee_justification_date",
            ),
        ]
        ordering = ["-submitted_at"]

    def clean(self):
        if self.date and not self.pk:
            deadline = timezone.now() - datetime.timedelta(hours=JUSTIFICATION_DEADLINE_HOURS)
            absence_dt = timezone.make_aware(
                datetime.datetime.combine(self.date, datetime.time.max)
            )
            if absence_dt < deadline:
                raise ValidationError(
                    _("The 72-hour justification window for this absence has passed.")
                )

    @property
    def is_within_deadline(self) -> bool:
        """True if the 72-hour submission window is still open."""
        cutoff = timezone.now() - datetime.timedelta(hours=JUSTIFICATION_DEADLINE_HOURS)
        absence_end = timezone.make_aware(
            datetime.datetime.combine(self.date, datetime.time.max)
        )
        return absence_end >= cutoff

    def __str__(self):
        return f"Justification[{self.status}] — {self.employee.get_full_name()} on {self.date}"


# ---------------------------------------------------------------------------
# 5. DailyEmployeeAttendanceSummary  (aggregation cache)
# ---------------------------------------------------------------------------

class DailyEmployeeAttendanceSummary(models.Model):
    """
    Precomputed attendance summary for one employee for one calendar day.
    Populated by the nightly aggregation job (run at 23:59).
    Idempotent: update_or_create per (employee, date).
    """

    employee        = models.ForeignKey(
        "accounts.CustomUser",
        on_delete=models.CASCADE,
        related_name="daily_summaries",
        limit_choices_to={"role": "EMPLOYEE"},
    )
    date            = models.DateField(db_index=True)
    first_check_in  = models.TimeField(null=True, blank=True)
    last_check_out  = models.TimeField(null=True, blank=True)
    worked_minutes  = models.PositiveIntegerField(default=0)
    late_minutes    = models.PositiveIntegerField(default=0)
    is_absent       = models.BooleanField(default=False)
    source          = models.CharField(
        max_length=16,
        choices=BiometricLog.SOURCE_CHOICES,
        blank=True,
        help_text=_("Source of the last-written log for this day."),
    )
    created_at      = models.DateTimeField(auto_now_add=True)
    updated_at      = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = _("Daily Attendance Summary")
        verbose_name_plural = _("Daily Attendance Summaries")
        constraints = [
            UniqueConstraint(
                fields=["employee", "date"],
                name="unique_employee_daily_summary",
            ),
        ]
        ordering = ["-date"]
        indexes = [
            models.Index(fields=["employee", "date"], name="daily_summary_emp_date_idx"),
            models.Index(fields=["date", "is_absent"],  name="daily_summary_date_absent_idx"),
        ]

    def __str__(self):
        status = _("Absent") if self.is_absent else f"{self.worked_minutes}min"
        return f"{self.employee.get_full_name()} | {self.date} | {status}"


# ---------------------------------------------------------------------------
# 6. SalaryDeduction  ← NEW
# ---------------------------------------------------------------------------

class SalaryDeduction(models.Model):
    """
    A monetary deduction applied to an employee's salary for an unjustified absence.

    Created automatically by apply_pending_deductions() (nightly job) when:
      1. DailyEmployeeAttendanceSummary.is_absent is True for the date.
      2. The 72-hour justification window has closed.
      3. No APPROVED EmployeeAbsenceJustification exists for (employee, date).

    Admin can WAIVE a deduction at any time; waiving also links back to a
    justification if one was approved late.

    amount = employee_profile.daily_salary  (monthly_salary / 30).
    """

    employee         = models.ForeignKey(
        "accounts.CustomUser",
        on_delete=models.CASCADE,
        related_name="salary_deductions",
        limit_choices_to={"role": "EMPLOYEE"},
    )
    absence_date     = models.DateField(
        help_text=_("The date of the unjustified absence that triggered this deduction."),
    )
    amount           = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        help_text=_("Amount deducted (daily_salary = monthly_salary / 30)."),
    )
    status           = models.CharField(
        max_length=10,
        choices=DeductionStatus.choices,
        default=DeductionStatus.PENDING,
    )
    reason           = models.TextField(
        default="Unjustified absence — 72-hour justification window expired.",
        help_text=_("Auto-generated or manually set reason."),
    )
    # Waiver fields
    waived_by        = models.ForeignKey(
        "accounts.CustomUser",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="deductions_waived",
        limit_choices_to={"role": "ADMIN"},
        help_text=_("Admin who waived this deduction, if applicable."),
    )
    waived_at        = models.DateTimeField(null=True, blank=True)
    waiver_note      = models.TextField(
        blank=True,
        help_text=_("Reason for waiving the deduction."),
    )
    # Link to justification (if waived because a late-approved justification came in)
    justification    = models.OneToOneField(
        EmployeeAbsenceJustification,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="salary_deduction",
        help_text=_("The approved justification that caused this deduction to be waived, if any."),
    )
    created_at       = models.DateTimeField(auto_now_add=True)
    updated_at       = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = _("Salary Deduction")
        verbose_name_plural = _("Salary Deductions")
        constraints = [
            UniqueConstraint(
                fields=["employee", "absence_date"],
                name="unique_employee_deduction_date",
            ),
        ]
        ordering = ["-absence_date"]
        indexes = [
            models.Index(fields=["employee", "absence_date"], name="deduction_emp_date_idx"),
            models.Index(fields=["status"],                   name="deduction_status_idx"),
        ]

    def waive(self, admin_user, note: str = "", justification=None):
        """Waive this deduction (admin action)."""
        self.status       = DeductionStatus.WAIVED
        self.waived_by    = admin_user
        self.waived_at    = timezone.now()
        self.waiver_note  = note
        if justification:
            self.justification = justification
        self.save()

    def mark_applied(self):
        """Mark as applied to payroll."""
        self.status = DeductionStatus.APPLIED
        self.save(update_fields=["status", "updated_at"])

    def __str__(self):
        return (
            f"Deduction[{self.status}] — {self.employee.get_full_name()} "
            f"| {self.absence_date} | {self.amount} DA"
        )
