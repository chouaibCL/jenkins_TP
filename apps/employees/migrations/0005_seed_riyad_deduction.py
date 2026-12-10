# apps/employees/migrations/0005_seed_riyad_deduction.py
#
# Data migration — generates SalaryDeduction rows for every employee who has
# an unjustified absence in the seeded data (72-hour window expired, no
# approved justification, no existing deduction).
#
# Runs automatically with `python manage.py migrate`. Idempotent.

from django.db import migrations


def seed_all_deductions(apps, schema_editor):
    """
    Sweep all past absent dates (up to 30 days) and create SalaryDeduction
    rows for qualifying employees. Uses get_or_create — safe to re-run.
    """
    # Use the live service layer so all business rules are applied consistently.
    # Migrations run after the schema is in place, so importing services here
    # is safe (models are fully registered).
    from apps.employees.services import apply_all_pending_deductions
    apply_all_pending_deductions(days_back=30)


def reverse_seed(apps, schema_editor):
    """Remove all PENDING deductions created by this migration."""
    SalaryDeduction = apps.get_model("employees", "SalaryDeduction")
    SalaryDeduction.objects.filter(status="PENDING").delete()


class Migration(migrations.Migration):

    dependencies = [
        ("employees", "0004_deductionwaiveraudit"),
        ("accounts",  "__first__"),
    ]

    operations = [
        migrations.RunPython(
            seed_all_deductions,
            reverse_code=reverse_seed,
        ),
    ]
