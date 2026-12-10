# Migration: fix Course and Section ownership model.
#
# OLD design: Course.level nullable, XOR constraint (specialty OR level).
# NEW design: Course.level NON-NULLABLE, specialty optional.
#
# Data migration step: for existing specialty-only courses (level_id IS NULL),
# we backfill level from the specialty's first linked level before making
# the column non-nullable.
#
# ──────────────────────────────────────────────────────────────────────────────
# WHY THE SAFE RemoveConstraint WRAPPERS?
#
# This migration was previously deployed as "0006_course_level_always_required"
# (the name was later changed to "0006_fix_course_level_always_required" to be
# more descriptive).  Databases that ran the old version already have these
# constraints removed.  Using RunSQL with ALTER TABLE … DROP CONSTRAINT IF EXISTS
# is idempotent and safe whether or not the constraint currently exists.
# ──────────────────────────────────────────────────────────────────────────────

from django.db import migrations, models
import django.db.models.deletion


def backfill_course_level(apps, schema_editor):
    """
    For every Course that has specialty set but level is NULL,
    assign level from specialty.levels.first().
    This handles existing specialty-only courses in the DB.
    """
    Course = apps.get_model("academics", "Course")
    for course in Course.objects.filter(level__isnull=True, specialty__isnull=False):
        first_level = course.specialty.levels.order_by("order").first()
        if first_level:
            course.level = first_level
            course.save(update_fields=["level"])
        else:
            # Specialty has no levels at all — can't fix automatically.
            raise Exception(
                f"Course id={course.pk} '{course.name}' has specialty "
                f"'{course.specialty}' which has no linked levels. "
                f"Fix this manually before running the migration."
            )


def backfill_section_level(apps, schema_editor):
    """
    Same backfill for Section rows that have specialty but no level.
    """
    Section = apps.get_model("academics", "Section")
    for section in Section.objects.filter(level__isnull=True, specialty__isnull=False):
        first_level = section.specialty.levels.order_by("order").first()
        if first_level:
            section.level = first_level
            section.save(update_fields=["level"])
        else:
            raise Exception(
                f"Section id={section.pk} '{section.name}' has specialty "
                f"'{section.specialty}' which has no linked levels. "
                f"Fix this manually before running the migration."
            )


class Migration(migrations.Migration):

    dependencies = [
        ("academics", "0005_remove_section_section_belongs_to_specialty_xor_level_and_more"),
    ]

    operations = [
        # ------------------------------------------------------------------
        # COURSE
        # ------------------------------------------------------------------

        # 1. Drop old XOR CheckConstraint (IF EXISTS — safe for re-runs)
        migrations.RunSQL(
            sql='ALTER TABLE "academics_course" DROP CONSTRAINT IF EXISTS "course_belongs_to_specialty_xor_level"',
            reverse_sql=migrations.RunSQL.noop,
            hints={"model_name": "course"},
        ),

        # 2. Drop old unique constraints (IF EXISTS — safe for re-runs)
        migrations.RunSQL(
            sql='ALTER TABLE "academics_course" DROP CONSTRAINT IF EXISTS "unique_course_in_specialty_and_semester"',
            reverse_sql=migrations.RunSQL.noop,
            hints={"model_name": "course"},
        ),
        migrations.RunSQL(
            sql='ALTER TABLE "academics_course" DROP CONSTRAINT IF EXISTS "unique_course_in_level_and_semester"',
            reverse_sql=migrations.RunSQL.noop,
            hints={"model_name": "course"},
        ),

        # 3. Backfill level for specialty-only rows BEFORE making it non-nullable
        migrations.RunPython(
            backfill_course_level,
            reverse_code=migrations.RunPython.noop,
        ),

        # 4. Now make Course.level non-nullable
        migrations.AlterField(
            model_name="course",
            name="level",
            field=models.ForeignKey(
                help_text="The level this course belongs to. Always required.",
                on_delete=django.db.models.deletion.PROTECT,
                related_name="courses",
                to="academics.level",
            ),
        ),

        # 5. Update specialty field (still nullable)
        migrations.AlterField(
            model_name="course",
            name="specialty",
            field=models.ForeignKey(
                blank=True,
                help_text=(
                    "Required when the level has specialties (e.g. L3 → ISIL). "
                    "Leave blank for unsplit levels (L1, L2)."
                ),
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="courses",
                to="academics.specialty",
            ),
        ),

        # 6. Add corrected unique constraints
        migrations.AddConstraint(
            model_name="course",
            constraint=models.UniqueConstraint(
                condition=models.Q(specialty__isnull=False),
                fields=["name", "level", "specialty", "semester"],
                name="unique_course_in_level_specialty_and_semester",
            ),
        ),
        migrations.AddConstraint(
            model_name="course",
            constraint=models.UniqueConstraint(
                condition=models.Q(specialty__isnull=True),
                fields=["name", "level", "semester"],
                name="unique_course_in_level_and_semester",
            ),
        ),

        # ------------------------------------------------------------------
        # SECTION
        # ------------------------------------------------------------------

        # 7. Drop old XOR CheckConstraint on Section (IF EXISTS)
        migrations.RunSQL(
            sql='ALTER TABLE "academics_section" DROP CONSTRAINT IF EXISTS "section_belongs_to_specialty_xor_level"',
            reverse_sql=migrations.RunSQL.noop,
            hints={"model_name": "section"},
        ),

        # 8. Drop old unique constraints (IF EXISTS)
        migrations.RunSQL(
            sql='ALTER TABLE "academics_section" DROP CONSTRAINT IF EXISTS "unique_section_name_per_specialty"',
            reverse_sql=migrations.RunSQL.noop,
            hints={"model_name": "section"},
        ),
        migrations.RunSQL(
            sql='ALTER TABLE "academics_section" DROP CONSTRAINT IF EXISTS "unique_section_name_per_level"',
            reverse_sql=migrations.RunSQL.noop,
            hints={"model_name": "section"},
        ),

        # 9. Backfill level for specialty-only Section rows
        migrations.RunPython(
            backfill_section_level,
            reverse_code=migrations.RunPython.noop,
        ),

        # 10. Make Section.level non-nullable
        migrations.AlterField(
            model_name="section",
            name="level",
            field=models.ForeignKey(
                help_text="The level this section belongs to. Always required.",
                on_delete=django.db.models.deletion.PROTECT,
                related_name="sections",
                to="academics.level",
            ),
        ),

        # 11. Update Section.specialty
        migrations.AlterField(
            model_name="section",
            name="specialty",
            field=models.ForeignKey(
                blank=True,
                help_text=(
                    "Required when the level has specialties. "
                    "Leave blank for unsplit levels."
                ),
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="sections",
                to="academics.specialty",
            ),
        ),

        # 12. Add corrected unique constraints for Section
        migrations.AddConstraint(
            model_name="section",
            constraint=models.UniqueConstraint(
                condition=models.Q(specialty__isnull=False),
                fields=["level", "specialty", "name"],
                name="unique_section_name_per_level_specialty",
            ),
        ),
        migrations.AddConstraint(
            model_name="section",
            constraint=models.UniqueConstraint(
                condition=models.Q(specialty__isnull=True),
                fields=["level", "name"],
                name="unique_section_name_per_level",
            ),
        ),
    ]