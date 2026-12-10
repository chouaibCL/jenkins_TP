"""
Migration: Add TeacherJustification model.

Teacher justifications cannot reuse AbsenceJustification because that model
has a NOT NULL OneToOne FK to AttendanceRecord, and teachers have
TeacherPunctualityLog rows instead.  This separate table keeps a clean
schema without touching any existing model.
"""

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("attendance", "0006_qrtoken"),
    ]

    operations = [
        migrations.CreateModel(
            name="TeacherJustification",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "punctuality_log",
                    models.OneToOneField(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="justification",
                        to="attendance.teacherpunctualitylog",
                        help_text="The punctuality log this justification covers.",
                    ),
                ),
                (
                    "kind",
                    models.CharField(
                        choices=[
                            ("MEDICAL", "Medical"),
                            ("ADMINISTRATIVE", "Administrative"),
                            ("FAMILY", "Family"),
                            ("OTHER", "Other"),
                        ],
                        default="OTHER",
                        max_length=16,
                    ),
                ),
                (
                    "document",
                    models.FileField(
                        blank=True,
                        null=True,
                        upload_to="teacher_justifications/%Y/%m/",
                        help_text="Optional supporting document.",
                    ),
                ),
                (
                    "note",
                    models.TextField(
                        blank=True,
                        help_text="Free-text explanation submitted by the teacher.",
                    ),
                ),
                (
                    "status",
                    models.CharField(
                        choices=[
                            ("PENDING", "Pending review"),
                            ("APPROVED", "Approved"),
                            ("REJECTED", "Rejected"),
                        ],
                        default="PENDING",
                        max_length=10,
                    ),
                ),
                (
                    "submitted_by",
                    models.ForeignKey(
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="teacher_justifications_submitted",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "reviewed_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        limit_choices_to={
                            "role__in": ["DEPT_HEAD", "ADMIN"]
                        },
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="teacher_justifications_reviewed",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                ("reviewed_at", models.DateTimeField(blank=True, null=True)),
                ("review_note", models.TextField(blank=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
            ],
            options={
                "ordering": ["-created_at"],
                "verbose_name": "Teacher Justification",
                "verbose_name_plural": "Teacher Justifications",
            },
        ),
    ]