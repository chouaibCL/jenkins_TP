"""
Management command: apply_salary_deductions

Applies salary deductions for all employees who:
  1. Were absent on the target date.
  2. The 72-hour justification window has passed.
  3. No APPROVED justification exists.
  4. No deduction row already exists for that (employee, date).

Schedule alongside aggregate_employee_attendance, ~4 days after the fact
(to give the 72h window time to close), or run for specific past dates.

Usage:
    # Apply deductions for yesterday (default)
    python manage.py apply_salary_deductions

    # Apply deductions for a specific date
    python manage.py apply_salary_deductions --date 2026-05-10

    # Dry run (shows what would be created, writes nothing)
    python manage.py apply_salary_deductions --dry-run

Cron example (runs daily at 01:00, processes the day 4 days ago):
    0 1 * * * /path/to/venv/bin/python /path/to/manage.py apply_salary_deductions
"""

import datetime
import logging

from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from apps.employees.services import apply_pending_deductions
from apps.employees.models import (
    DailyEmployeeAttendanceSummary,
    EmployeeAbsenceJustification,
    JustificationStatus,
    SalaryDeduction,
    JUSTIFICATION_DEADLINE_HOURS,
)

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = "Create SalaryDeduction rows for unjustified absences past the 72-hour window."

    def add_arguments(self, parser):
        parser.add_argument(
            "--date",
            type=str,
            default=None,
            help="Target absence date (YYYY-MM-DD). Defaults to yesterday.",
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            default=False,
            help="Show what would be created without writing to the database.",
        )

    def handle(self, *args, **options):
        raw_date = options.get("date")
        dry_run  = options.get("dry_run")

        if raw_date:
            try:
                target_date = datetime.date.fromisoformat(raw_date)
            except ValueError:
                raise CommandError(f"Invalid date format: '{raw_date}'. Use YYYY-MM-DD.")
        else:
            target_date = timezone.localdate() - datetime.timedelta(days=1)

        self.stdout.write(
            self.style.NOTICE(
                f"{'[DRY RUN] ' if dry_run else ''}Applying salary deductions for {target_date}…"
            )
        )

        if dry_run:
            self._dry_run(target_date)
            return

        result = apply_pending_deductions(target_date=target_date)

        self.stdout.write(
            self.style.SUCCESS(
                f"Done. Date: {result['date']} | "
                f"Created: {result['created']} | "
                f"Skipped: {result['skipped']} | "
                f"Errors: {result['errors']}"
            )
        )

        if result["errors"] > 0:
            raise CommandError(
                f"{result['errors']} employee(s) failed. Check logs for details."
            )

    def _dry_run(self, target_date: datetime.date):
        """Show what would be deducted without writing anything."""
        deadline = timezone.now() - datetime.timedelta(hours=JUSTIFICATION_DEADLINE_HOURS)
        absence_end = timezone.make_aware(
            datetime.datetime.combine(target_date, datetime.time.max)
        )

        if absence_end >= deadline:
            self.stdout.write(self.style.WARNING(
                f"72-hour window NOT yet closed for {target_date}. "
                "No deductions would be created."
            ))
            return

        absent_summaries = DailyEmployeeAttendanceSummary.objects.filter(
            date=target_date, is_absent=True
        ).select_related("employee__employee_profile")

        rows = []
        for s in absent_summaries:
            emp = s.employee
            has_approved = EmployeeAbsenceJustification.objects.filter(
                employee=emp, date=target_date, status=JustificationStatus.APPROVED
            ).exists()
            already_exists = SalaryDeduction.objects.filter(
                employee=emp, absence_date=target_date
            ).exists()

            if has_approved or already_exists:
                continue
            try:
                amount = emp.employee_profile.daily_salary
            except Exception:
                amount = "N/A"
            rows.append((emp.get_full_name(), amount))

        if not rows:
            self.stdout.write(self.style.SUCCESS("No new deductions would be created."))
            return

        self.stdout.write(f"\nWould create {len(rows)} deduction(s):\n")
        for name, amount in rows:
            self.stdout.write(f"  • {name}: {amount} DA")
        self.stdout.write("")
