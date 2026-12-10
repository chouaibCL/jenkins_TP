# Add session_type/section/group to Timetable.
#
# session_type defaults to COURS so existing rows interpret as cours
# magistral (whole cohort, no section/group). New rows must obey the
# Timetable.clean() rules: TD requires section, TP requires group.

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("scheduling", "0001_initial"),
        ("academics",  "0003_section_group"),
    ]

    operations = [
        migrations.AddField(
            model_name="timetable",
            name="session_type",
            field=models.CharField(
                choices=[
                    ("COURS", "Cours magistral"),
                    ("TD",    "Travaux dirigés (TD)"),
                    ("TP",    "Travaux pratiques (TP)"),
                ],
                default="COURS",
                max_length=8,
                help_text="COURS targets the cohort, TD targets a section, TP targets a group.",
            ),
        ),
        migrations.AddField(
            model_name="timetable",
            name="section",
            field=models.ForeignKey(
                blank=True, null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="timetable_entries",
                to="academics.section",
            ),
        ),
        migrations.AddField(
            model_name="timetable",
            name="group",
            field=models.ForeignKey(
                blank=True, null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="timetable_entries",
                to="academics.group",
            ),
        ),
    ]
