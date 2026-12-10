from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('scheduling', '0005_session_auto_closed_alter_timetable_group_and_more'),
    ]

    operations = [
        migrations.AddField(
            model_name='session',
            name='teacher_absent',
            field=models.BooleanField(
                default=False,
                help_text=(
                    'Set to True when the session ended with zero student attendance records, '
                    'indicating the teacher was absent. The session is NOT submitted when this '
                    'flag is True — it remains open as a record of teacher absence. '
                    'A TeacherPunctualityLog entry is also created automatically.'
                ),
            ),
        ),
    ]
