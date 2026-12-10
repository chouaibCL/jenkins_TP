# Add Section + Group: Algerian TD/TP cohort partitions.

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("academics", "0002_initial"),
    ]

    operations = [
        migrations.CreateModel(
            name="Section",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("name", models.CharField(
                    max_length=40,
                    help_text="Section identifier within the cohort, e.g. 'A', 'B', 'Section 1'.",
                )),
                ("capacity", models.PositiveSmallIntegerField(default=40, help_text="Soft target headcount for this section.")),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("level", models.ForeignKey(
                    blank=True, null=True,
                    on_delete=django.db.models.deletion.PROTECT,
                    related_name="sections",
                    to="academics.level",
                )),
                ("specialty", models.ForeignKey(
                    blank=True, null=True,
                    on_delete=django.db.models.deletion.PROTECT,
                    related_name="sections",
                    to="academics.specialty",
                )),
            ],
            options={"ordering": ["specialty", "level", "name"]},
        ),
        migrations.AddConstraint(
            model_name="section",
            constraint=models.CheckConstraint(
                condition=(
                    models.Q(("specialty__isnull", True), ("level__isnull", False))
                    | models.Q(("specialty__isnull", False), ("level__isnull", True))
                ),
                name="section_belongs_to_specialty_xor_level",
            ),
        ),
        migrations.AddConstraint(
            model_name="section",
            constraint=models.UniqueConstraint(
                condition=models.Q(("specialty__isnull", False)),
                fields=("specialty", "name"),
                name="unique_section_name_per_specialty",
            ),
        ),
        migrations.AddConstraint(
            model_name="section",
            constraint=models.UniqueConstraint(
                condition=models.Q(("level__isnull", False)),
                fields=("level", "name"),
                name="unique_section_name_per_level",
            ),
        ),
        migrations.CreateModel(
            name="Group",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("name", models.CharField(
                    max_length=40,
                    help_text="Group identifier within the section, e.g. '1', '2', 'TP-A'.",
                )),
                ("capacity", models.PositiveSmallIntegerField(default=15, help_text="Soft target headcount for this group.")),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("section", models.ForeignKey(
                    on_delete=django.db.models.deletion.PROTECT,
                    related_name="groups",
                    to="academics.section",
                )),
            ],
            options={"ordering": ["section", "name"]},
        ),
        migrations.AddConstraint(
            model_name="group",
            constraint=models.UniqueConstraint(
                fields=("section", "name"),
                name="unique_group_name_per_section",
            ),
        ),
    ]
