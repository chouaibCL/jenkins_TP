# Drop the LATE status from AttendanceRecord.
#
# Student attendance is binary in the Algerian system (present or absent).
# Tardiness for students was an early-design holdover and is not tracked
# separately. Teacher punctuality remains tracked via TeacherPunctualityLog.
#
# Existing LATE rows are reinterpreted as PRESENT: the student was
# physically there, just late. Reinterpreting as ABSENT would silently
# bump some students' unjustified-absence count over the 3-strike threshold,
# which would be the wrong way to reconcile a UX simplification.

from django.db import migrations, models


def late_to_present(apps, schema_editor):
    AttendanceRecord = apps.get_model("attendance", "AttendanceRecord")
    AttendanceRecord.objects.filter(status="LATE").update(status="PRESENT")


def noop_reverse(apps, schema_editor):
    # We can't recover which rows were originally LATE, so the reverse is
    # a no-op. Re-introducing LATE as a choice is what unblocks rollback.
    pass


class Migration(migrations.Migration):

    dependencies = [
        ("attendance", "0003_absencejustification"),
    ]

    operations = [
        migrations.RunPython(late_to_present, noop_reverse),
        migrations.AlterField(
            model_name="attendancerecord",
            name="status",
            field=models.CharField(
                choices=[("PRESENT", "Present"), ("ABSENT", "Absent")],
                default="PRESENT",
                max_length=10,
            ),
        ),
    ]
