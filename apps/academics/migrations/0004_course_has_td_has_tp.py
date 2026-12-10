# Add Course.has_td / Course.has_tp.
#
# Captures the four Algerian course-composition combinations:
#   (False, False) → Just Cours
#   (True,  False) → Cours + TD
#   (False, True ) → Cours + TP
#   (True,  True ) → Cours + TD + TP
#
# Defaulting both to False is conservative — existing rows are interpreted
# as "Just Cours" and operators must opt in to TD/TP per course before any
# such session can be scheduled.

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("academics", "0003_section_group"),
    ]

    operations = [
        migrations.AddField(
            model_name="course",
            name="has_td",
            field=models.BooleanField(
                default=False,
                help_text="Whether this course has TD (travaux dirigés) sessions.",
            ),
        ),
        migrations.AddField(
            model_name="course",
            name="has_tp",
            field=models.BooleanField(
                default=False,
                help_text="Whether this course has TP (travaux pratiques) sessions.",
            ),
        ),
    ]
