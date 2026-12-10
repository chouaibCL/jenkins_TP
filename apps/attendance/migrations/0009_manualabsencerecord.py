# Generated migration for ManualAbsenceRecord

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('attendance', '0008_alter_absencejustification_reviewed_by_and_more'),
        ('academics', '0011_alter_markcomponent_max_score_and_more'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='ManualAbsenceRecord',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('absence_weight', models.PositiveSmallIntegerField(
                    choices=[(2, '2/3 (Partial absence)'), (3, '3/3 (Full absence)')],
                    help_text='2 = partial absence (2/3), 3 = full absence (3/3)',
                )),
                ('date', models.DateField()),
                ('note', models.TextField(blank=True, help_text='Optional note from the teacher.')),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('course', models.ForeignKey(
                    on_delete=django.db.models.deletion.CASCADE,
                    related_name='manual_absences',
                    to='academics.course',
                )),
                ('recorded_by', models.ForeignKey(
                    limit_choices_to={'role': 'TEACHER'},
                    on_delete=django.db.models.deletion.CASCADE,
                    related_name='manual_absences_recorded',
                    to=settings.AUTH_USER_MODEL,
                )),
                ('student', models.ForeignKey(
                    limit_choices_to={'role': 'STUDENT'},
                    on_delete=django.db.models.deletion.CASCADE,
                    related_name='manual_absence_records',
                    to=settings.AUTH_USER_MODEL,
                )),
            ],
            options={
                'ordering': ['-date', 'student__last_name'],
                'verbose_name': 'Manual Absence Record',
                'verbose_name_plural': 'Manual Absence Records',
            },
        ),
        migrations.AddConstraint(
            model_name='manualabsencerecord',
            constraint=models.UniqueConstraint(
                fields=['student', 'course', 'date'],
                name='unique_manual_absence_per_student_course_date',
            ),
        ),
    ]
