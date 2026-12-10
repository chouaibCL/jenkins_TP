from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("scheduling", "0003_alter_timetable_group_alter_timetable_section"),
    ]

    operations = [
        migrations.AddField(
            model_name="timetable",
            name="fet_activity_id",
            field=models.CharField(
                blank=True,
                db_index=True,
                help_text=(
                    "Stable Activity Id from the source FET XML. "
                    "Set automatically by the ingestion pipeline; leave blank "
                    "for manually-created entries."
                ),
                max_length=20,
                null=True,
                unique=True,
            ),
        ),
    ]
