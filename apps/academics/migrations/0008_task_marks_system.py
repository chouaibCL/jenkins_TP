# apps/academics/migrations/0008_task_marks_system.py
#
# What this migration does:
#   1. Drop old Task + TaskCompletion tables (simple flat schema, no marks).
#   2. Recreate Task with the new schema:
#        - task_type: ANNOUNCEMENT | MARKS (replaces ASSIGNMENT/QUIZ/PROJECT/LAB/EXAM)
#        - session_type: TD | TP | null
#        - target_all / target_section / target_group audience targeting
#        - created_by FK (teacher who owns the task)
#        - is_published lifecycle flag
#   3. Add MarkComponent (grading schema for MARKS tasks, must sum to 20).
#   4. Recreate TaskCompletion with the new schema.
#   5. Add ComponentScore (per-student per-component score).
#
# SAFE to run because: the old Task/TaskCompletion rows were prototype data
# with no referential dependents in production.
# If you have real data to preserve, write a data migration first.

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("academics", "0007_alter_course_options_alter_section_options_and_more"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [

        # ── 1. Drop old tables ────────────────────────────────────────────────
        migrations.DeleteModel(name="TaskCompletion"),
        migrations.DeleteModel(name="Task"),

        # ── 2. Recreate Task ──────────────────────────────────────────────────
        migrations.CreateModel(
            name="Task",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("title",        models.CharField(max_length=255)),
                ("task_type",    models.CharField(
                    choices=[("ANNOUNCEMENT", "Announcement"), ("MARKS", "Marks")],
                    max_length=12,
                    db_index=True,
                )),
                ("session_type", models.CharField(
                    blank=True, null=True,
                    choices=[("TD", "TD (Directed Work)"), ("TP", "TP (Practical Work)")],
                    max_length=2,
                )),
                ("target_all",   models.BooleanField(default=False)),
                ("description",  models.TextField(blank=True)),
                ("due_date",     models.DateField(blank=True, null=True)),
                ("is_published", models.BooleanField(default=False)),
                ("created_at",   models.DateTimeField(auto_now_add=True)),
                ("updated_at",   models.DateTimeField(auto_now=True)),
                ("course", models.ForeignKey(
                    on_delete=django.db.models.deletion.CASCADE,
                    related_name="tasks",
                    to="academics.course",
                )),
                ("created_by", models.ForeignKey(
                    limit_choices_to={"role": "TEACHER"},
                    on_delete=django.db.models.deletion.PROTECT,
                    related_name="tasks_created",
                    to=settings.AUTH_USER_MODEL,
                )),
                ("target_section", models.ForeignKey(
                    blank=True, null=True,
                    on_delete=django.db.models.deletion.PROTECT,
                    related_name="tasks",
                    to="academics.section",
                )),
                ("target_group", models.ForeignKey(
                    blank=True, null=True,
                    on_delete=django.db.models.deletion.PROTECT,
                    related_name="tasks",
                    to="academics.group",
                )),
            ],
            options={"ordering": ["-created_at"]},
        ),
        migrations.AddConstraint(
            model_name="task",
            constraint=models.UniqueConstraint(
                condition=models.Q(task_type="MARKS", target_section__isnull=False),
                fields=["course", "session_type", "target_section"],
                name="unique_marks_per_course_session_section",
            ),
        ),
        migrations.AddConstraint(
            model_name="task",
            constraint=models.UniqueConstraint(
                condition=models.Q(task_type="MARKS", target_group__isnull=False),
                fields=["course", "session_type", "target_group"],
                name="unique_marks_per_course_session_group",
            ),
        ),

        # ── 3. MarkComponent ──────────────────────────────────────────────────
        migrations.CreateModel(
            name="MarkComponent",
            fields=[
                ("id",        models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("name",      models.CharField(max_length=100)),
                ("max_score", models.PositiveSmallIntegerField()),
                ("order",     models.PositiveSmallIntegerField(default=0)),
                ("task", models.ForeignKey(
                    on_delete=django.db.models.deletion.CASCADE,
                    related_name="components",
                    to="academics.task",
                )),
            ],
            options={"ordering": ["task", "order", "name"]},
        ),
        migrations.AddConstraint(
            model_name="markcomponent",
            constraint=models.UniqueConstraint(
                fields=["task", "name"],
                name="unique_component_name_per_task",
            ),
        ),

        # ── 4. Recreate TaskCompletion ────────────────────────────────────────
        migrations.CreateModel(
            name="TaskCompletion",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("read_at",    models.DateTimeField(blank=True, null=True)),
                ("notes",      models.TextField(blank=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("task", models.ForeignKey(
                    on_delete=django.db.models.deletion.CASCADE,
                    related_name="completions",
                    to="academics.task",
                )),
                ("student", models.ForeignKey(
                    limit_choices_to={"role": "STUDENT"},
                    on_delete=django.db.models.deletion.CASCADE,
                    related_name="task_completions",
                    to=settings.AUTH_USER_MODEL,
                )),
                ("graded_by", models.ForeignKey(
                    blank=True, null=True,
                    limit_choices_to={"role": "TEACHER"},
                    on_delete=django.db.models.deletion.SET_NULL,
                    related_name="grades_given",
                    to=settings.AUTH_USER_MODEL,
                )),
            ],
            options={"ordering": ["task", "student__last_name", "student__first_name"]},
        ),
        migrations.AddConstraint(
            model_name="taskcompletion",
            constraint=models.UniqueConstraint(
                fields=["task", "student"],
                name="unique_task_student_completion",
            ),
        ),

        # ── 5. ComponentScore ─────────────────────────────────────────────────
        migrations.CreateModel(
            name="ComponentScore",
            fields=[
                ("id",         models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("score",      models.PositiveSmallIntegerField(default=0)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("completion", models.ForeignKey(
                    on_delete=django.db.models.deletion.CASCADE,
                    related_name="component_scores",
                    to="academics.taskcompletion",
                )),
                ("component", models.ForeignKey(
                    on_delete=django.db.models.deletion.CASCADE,
                    related_name="scores",
                    to="academics.markcomponent",
                )),
            ],
            options={"ordering": ["completion", "component__order"]},
        ),
        migrations.AddConstraint(
            model_name="componentscore",
            constraint=models.UniqueConstraint(
                fields=["completion", "component"],
                name="unique_score_per_completion_component",
            ),
        ),
        migrations.AddConstraint(
            model_name="componentscore",
            constraint=models.CheckConstraint(
                condition=models.Q(score__gte=0),
                name="component_score_non_negative",
            ),
        ),
    ]
