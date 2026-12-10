# apps/employees/migrations/0004_deductionwaiveraudit.py
#
# Adds:
#   - DeductionWaiverAudit  (immutable audit trail for salary deduction waivers)

from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion
import django.utils.timezone


class Migration(migrations.Migration):

    dependencies = [
        ("employees", "0003_alter_biometriclog_device_id_and_more"),
        ("accounts",  "__first__"),
    ]

    operations = [
        migrations.CreateModel(
            name="DeductionWaiverAudit",
            fields=[
                ("id", models.BigAutoField(
                    auto_created=True, primary_key=True, serialize=False, verbose_name="ID"
                )),
                ("deduction", models.ForeignKey(
                    help_text="The deduction that was waived.",
                    on_delete=django.db.models.deletion.CASCADE,
                    related_name="waiver_audit_entries",
                    to="employees.salarydeduction",
                )),
                ("employee", models.ForeignKey(
                    help_text="Snapshot: the employee whose deduction was waived.",
                    on_delete=django.db.models.deletion.CASCADE,
                    related_name="waiver_audits",
                    to=settings.AUTH_USER_MODEL,
                )),
                ("absence_date", models.DateField(
                    help_text="Snapshot: the absence date of the waived deduction.",
                )),
                ("deduction_amount", models.DecimalField(
                    decimal_places=2,
                    help_text="Snapshot: the amount that was waived.",
                    max_digits=10,
                )),
                ("waived_by", models.ForeignKey(
                    help_text="Admin who performed the waiver.",
                    limit_choices_to={"role": "ADMIN"},
                    on_delete=django.db.models.deletion.CASCADE,
                    related_name="waiver_audit_actions",
                    to=settings.AUTH_USER_MODEL,
                )),
                ("waiver_reason", models.TextField(
                    help_text="Required reason provided by the admin for the waiver.",
                )),
                ("waived_at", models.DateTimeField(
                    help_text="Exact timestamp when the waiver was performed.",
                )),
                ("created_at", models.DateTimeField(auto_now_add=True)),
            ],
            options={
                "verbose_name": "Deduction Waiver Audit",
                "verbose_name_plural": "Deduction Waiver Audits",
                "ordering": ["-waived_at"],
            },
        ),
        migrations.AddIndex(
            model_name="deductionwaiveraudit",
            index=models.Index(
                fields=["deduction"], name="waiver_audit_deduction_idx"
            ),
        ),
        migrations.AddIndex(
            model_name="deductionwaiveraudit",
            index=models.Index(
                fields=["waived_by"], name="waiver_audit_admin_idx"
            ),
        ),
        migrations.AddIndex(
            model_name="deductionwaiveraudit",
            index=models.Index(
                fields=["waived_at"], name="waiver_audit_ts_idx"
            ),
        ),
    ]
