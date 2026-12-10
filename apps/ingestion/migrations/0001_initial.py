from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    initial = True

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="ImportRun",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("kind", models.CharField(choices=[("FET_TIMETABLE", "FET timetable XML"), ("STUDENT_ROSTER", "Student roster Excel")], max_length=20)),
                ("status", models.CharField(choices=[("PENDING_REVIEW", "Pending review"), ("COMMITTED", "Committed"), ("FAILED", "Failed"), ("CANCELLED", "Cancelled")], default="PENDING_REVIEW", max_length=20)),
                ("source_file", models.FileField(upload_to="ingestion/%Y/%m/")),
                ("params_json", models.JSONField(blank=True, default=dict)),
                ("summary_json", models.JSONField(blank=True, default=dict)),
                ("error_message", models.TextField(blank=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("committed_at", models.DateTimeField(blank=True, null=True)),
                ("uploader", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="ingestion_runs", to=settings.AUTH_USER_MODEL)),
            ],
            options={"ordering": ["-created_at"]},
        ),
    ]
