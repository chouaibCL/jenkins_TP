# apps/employees/migrations/0002_fingerprint_salary_deduction.py
#
# Adds:
#   - EmployeeProfile.fingerprint_id   (device enrollment ID)
#   - EmployeeProfile.monthly_salary   (base for deduction calculations)
#   - BiometricLog.source              (FINGERPRINT | MANUAL)
#   - DailyEmployeeAttendanceSummary.source
#   - SalaryDeduction model (new)

from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion
import django.utils.timezone


class Migration(migrations.Migration):

    dependencies = [
        ("employees", "0001_initial"),
        ("accounts",  "__first__"),
    ]

    operations = [
        # ── EmployeeProfile additions ──────────────────────────────────────
        migrations.AddField(
            model_name="employeeprofile",
            name="fingerprint_id",
            field=models.CharField(
                max_length=64,
                blank=True,
                null=True,
                unique=True,
                help_text="Fingerprint device enrollment ID. Must match the biometric device's user ID.",
            ),
        ),
        migrations.AddField(
            model_name="employeeprofile",
            name="monthly_salary",
            field=models.DecimalField(
                max_digits=10,
                decimal_places=2,
                default=0,
                help_text="Monthly gross salary used for deduction calculations.",
            ),
        ),

        # ── BiometricLog.source ───────────────────────────────────────────
        migrations.AddField(
            model_name="biometriclog",
            name="source",
            field=models.CharField(
                max_length=16,
                choices=[("FINGERPRINT", "Fingerprint Device"), ("MANUAL", "Manual Entry (Admin)")],
                default="FINGERPRINT",
            ),
        ),
        migrations.AddField(
            model_name="biometriclog",
            name="created_at",
            field=models.DateTimeField(auto_now_add=True, default=django.utils.timezone.now),
            preserve_default=False,
        ),

        # ── DailyEmployeeAttendanceSummary.source ─────────────────────────
        migrations.AddField(
            model_name="dailyemployeeattendancesummary",
            name="source",
            field=models.CharField(
                max_length=16,
                choices=[("FINGERPRINT", "Fingerprint Device"), ("MANUAL", "Manual Entry (Admin)")],
                blank=True,
                default="",
                help_text="Source of the last-written log for this day.",
            ),
        ),

        # ── SalaryDeduction model (new) ───────────────────────────────────
        migrations.CreateModel(
            name="SalaryDeduction",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("absence_date", models.DateField(
                    help_text="The date of the unjustified absence that triggered this deduction.",
                )),
                ("amount", models.DecimalField(
                    max_digits=10,
                    decimal_places=2,
                    help_text="Amount deducted (daily_salary = monthly_salary / 30).",
                )),
                ("status", models.CharField(
                    max_length=10,
                    choices=[("PENDING", "Pending"), ("APPLIED", "Applied"), ("WAIVED", "Waived")],
                    default="PENDING",
                )),
                ("reason", models.TextField(
                    default="Unjustified absence — 72-hour justification window expired.",
                )),
                ("waived_at",    models.DateTimeField(null=True, blank=True)),
                ("waiver_note",  models.TextField(blank=True)),
                ("created_at",   models.DateTimeField(auto_now_add=True)),
                ("updated_at",   models.DateTimeField(auto_now=True)),
                ("employee", models.ForeignKey(
                    to=settings.AUTH_USER_MODEL,
                    on_delete=django.db.models.deletion.CASCADE,
                    related_name="salary_deductions",
                    limit_choices_to={"role": "EMPLOYEE"},
                )),
                ("waived_by", models.ForeignKey(
                    to=settings.AUTH_USER_MODEL,
                    on_delete=django.db.models.deletion.SET_NULL,
                    null=True,
                    blank=True,
                    related_name="deductions_waived",
                    limit_choices_to={"role": "ADMIN"},
                )),
                ("justification", models.OneToOneField(
                    to="employees.EmployeeAbsenceJustification",
                    on_delete=django.db.models.deletion.SET_NULL,
                    null=True,
                    blank=True,
                    related_name="salary_deduction",
                )),
            ],
            options={
                "verbose_name":        "Salary Deduction",
                "verbose_name_plural": "Salary Deductions",
                "ordering":            ["-absence_date"],
            },
        ),
        migrations.AddConstraint(
            model_name="salarydeduction",
            constraint=models.UniqueConstraint(
                fields=["employee", "absence_date"],
                name="unique_employee_deduction_date",
            ),
        ),
        migrations.AddIndex(
            model_name="salarydeduction",
            index=models.Index(fields=["employee", "absence_date"], name="deduction_emp_date_idx"),
        ),
        migrations.AddIndex(
            model_name="salarydeduction",
            index=models.Index(fields=["status"], name="deduction_status_idx"),
        ),
    ]
