"""
Management command: aggregate_employee_attendance

Runs the daily attendance aggregation for all active employees.

Usage:
    python manage.py aggregate_employee_attendance
    python manage.py aggregate_employee_attendance --date 2026-05-13

The command is idempotent — safe to re-run for any date.
Schedule via cron at 23:59 or via Celery Beat.

Cron example:
    59 23 * * * /path/to/venv/bin/python /path/to/manage.py aggregate_employee_attendance
"""

import datetime
import logging

from django.core.management.base import BaseCommand, CommandError

from apps.employees.services import run_daily_aggregation

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = "Aggregate daily employee attendance into DailyEmployeeAttendanceSummary."

    def add_arguments(self, parser):
        parser.add_argument(
            "--date",
            type=str,
            default=None,
            help=(
                "Target date in YYYY-MM-DD format. "
                "Defaults to today (server local time)."
            ),
        )

    def handle(self, *args, **options):
        raw_date = options.get("date")
        if raw_date:
            try:
                target_date = datetime.date.fromisoformat(raw_date)
            except ValueError:
                raise CommandError(f"Invalid date format: '{raw_date}'. Use YYYY-MM-DD.")
        else:
            target_date = None  # services.run_daily_aggregation defaults to today

        self.stdout.write(
            self.style.NOTICE(
                f"Starting employee attendance aggregation for "
                f"{target_date or 'today (local)'}…"
            )
        )

        result = run_daily_aggregation(target_date=target_date)

        self.stdout.write(
            self.style.SUCCESS(
                f"Done. Date: {result['date']} | "
                f"Processed: {result['processed']} | "
                f"Errors: {result['errors']}"
            )
        )

        if result["errors"] > 0:
            raise CommandError(
                f"{result['errors']} employee(s) failed to aggregate. "
                "Check logs for details."
            )
