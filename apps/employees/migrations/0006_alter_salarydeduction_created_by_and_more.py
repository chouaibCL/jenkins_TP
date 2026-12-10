# Fixed migration: original tried to AlterField on fields that didn't exist yet.
# Replaced with AddField so that 0007 (RemoveField) can succeed cleanly.

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('employees', '0005_seed_riyad_deduction'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name='salarydeduction',
            name='created_by',
            field=models.ForeignKey(
                blank=True,
                help_text='User who created this record (null = automatic nightly job).',
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name='salary_deductions_created',
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name='salarydeduction',
            name='monthly_salary',
            field=models.DecimalField(
                decimal_places=2,
                default=0,
                help_text='Snapshot of the employee monthly salary at time of deduction.',
                max_digits=10,
            ),
        ),
    ]