# Generated for the P0 absence-rule rebuild.

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('attendance', '0002_initial'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='AbsenceJustification',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('kind', models.CharField(
                    choices=[
                        ('MEDICAL', 'Medical'),
                        ('ADMINISTRATIVE', 'Administrative'),
                        ('FAMILY', 'Family'),
                        ('OTHER', 'Other'),
                    ],
                    default='OTHER',
                    max_length=16,
                )),
                ('document', models.FileField(
                    blank=True,
                    null=True,
                    upload_to='justifications/%Y/%m/',
                    help_text='Optional supporting document (medical certificate, etc.).',
                )),
                ('note', models.TextField(
                    blank=True,
                    help_text='Free-text explanation submitted by the student.',
                )),
                ('status', models.CharField(
                    choices=[
                        ('PENDING', 'Pending review'),
                        ('APPROVED', 'Approved'),
                        ('REJECTED', 'Rejected'),
                    ],
                    default='PENDING',
                    max_length=10,
                )),
                ('reviewed_at', models.DateTimeField(blank=True, null=True)),
                ('review_note', models.TextField(blank=True)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('attendance_record', models.OneToOneField(
                    on_delete=django.db.models.deletion.CASCADE,
                    related_name='justification',
                    to='attendance.attendancerecord',
                )),
                ('submitted_by', models.ForeignKey(
                    null=True,
                    on_delete=django.db.models.deletion.SET_NULL,
                    related_name='justifications_submitted',
                    to=settings.AUTH_USER_MODEL,
                )),
                ('reviewed_by', models.ForeignKey(
                    blank=True,
                    null=True,
                    limit_choices_to={'role__in': ['SECTION_HEAD', 'DEPT_HEAD', 'ADMIN']},
                    on_delete=django.db.models.deletion.SET_NULL,
                    related_name='justifications_reviewed',
                    to=settings.AUTH_USER_MODEL,
                )),
            ],
            options={
                'ordering': ['-created_at'],
            },
        ),
    ]
