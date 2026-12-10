"""
Management command: seed_salary_deductions
Usage: python manage.py seed_salary_deductions

Generates SalaryDeduction rows for every employee who has an unjustified
absence in the past 30 days (72-hour window closed, no approved justification,
no deduction row yet). Idempotent — safe to re-run.
"""

from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "Generate salary deductions for all employees with past unjustified absences."

    def add_arguments(self, parser):
        parser.add_argument(
            "--days",
            type=int,
            default=30,
            help="How many days back to scan for absent dates (default: 30).",
        )

    def handle(self, *args, **options):
        from apps.employees.services import apply_all_pending_deductions

        days = options["days"]
        self.stdout.write(
            self.style.WARNING(f"🌱  Generating salary deductions (last {days} days) …")
        )

        result = apply_all_pending_deductions(days_back=days)

        self.stdout.write(
            self.style.SUCCESS(
                f"✅  Done — {result['created']} deduction(s) created, "
                f"{result['skipped']} skipped, {result['errors']} error(s) "
                f"across {result['processed_dates']} absence date(s)."
            )
        )
