# Migration: Add EMPLOYEE_ROSTER to ImportKind choices.
#
# Why this migration is needed:
#   Django stores TextChoices values as plain VARCHAR in the DB, so no schema
#   change is required. However, Django records the choices in migrations so
#   that it can detect future drift. This migration simply updates the choices
#   list on the `kind` field — no table ALTER happens; it is purely metadata.
#
# Backward compatibility:
#   Existing rows with kind='FET_TIMETABLE' or kind='STUDENT_ROSTER' are
#   completely unaffected. No data is touched.

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('ingestion', '0001_initial'),
    ]

    operations = [
        migrations.AlterField(
            model_name='importrun',
            name='kind',
            field=models.CharField(
                max_length=20,
                choices=[
                    ('FET_TIMETABLE',   'FET timetable XML'),
                    ('STUDENT_ROSTER',  'Student roster Excel'),
                    ('EMPLOYEE_ROSTER', 'Employee roster Excel'),
                ],
            ),
        ),
    ]
