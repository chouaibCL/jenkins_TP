from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    initial = True

    dependencies = [
        ('accounts', '__first__'),
    ]

    operations = [
        migrations.CreateModel(
            name='EmployeeProfile',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('is_guard', models.BooleanField(default=False, help_text='Guards work shift-based hours; regular employees have fixed morning/afternoon hours.')),
                ('job_title', models.CharField(blank=True, max_length=120)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('user', models.OneToOneField(
                    limit_choices_to={'role': 'EMPLOYEE'},
                    on_delete=django.db.models.deletion.CASCADE,
                    related_name='employee_profile',
                    to='accounts.customuser',
                )),
            ],
            options={
                'verbose_name': 'Employee Profile',
                'verbose_name_plural': 'Employee Profiles',
            },
        ),
        migrations.CreateModel(
            name='EmployeeShift',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('date', models.DateField()),
                ('start_time', models.TimeField()),
                ('end_time', models.TimeField()),
                ('employee', models.ForeignKey(
                    limit_choices_to={'role': 'EMPLOYEE'},
                    on_delete=django.db.models.deletion.CASCADE,
                    related_name='shifts',
                    to='accounts.customuser',
                )),
            ],
            options={
                'verbose_name': 'Employee Shift',
                'verbose_name_plural': 'Employee Shifts',
                'ordering': ['-date'],
            },
        ),
        migrations.AddConstraint(
            model_name='employeeshift',
            constraint=models.UniqueConstraint(fields=['employee', 'date'], name='unique_employee_shift_date'),
        ),
        migrations.CreateModel(
            name='BiometricLog',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('timestamp', models.DateTimeField(db_index=True)),
                ('device_id', models.CharField(blank=True, max_length=64)),
                ('employee', models.ForeignKey(
                    limit_choices_to={'role': 'EMPLOYEE'},
                    on_delete=django.db.models.deletion.CASCADE,
                    related_name='biometric_logs',
                    to='accounts.customuser',
                )),
            ],
            options={
                'verbose_name': 'Biometric Log',
                'verbose_name_plural': 'Biometric Logs',
                'ordering': ['timestamp'],
            },
        ),
        migrations.AddIndex(
            model_name='biometriclog',
            index=models.Index(fields=['employee', 'timestamp'], name='biolog_emp_ts_idx'),
        ),
        migrations.CreateModel(
            name='EmployeeAbsenceJustification',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('date', models.DateField(help_text='The absence date this justification covers.')),
                ('reason', models.TextField()),
                ('file', models.FileField(blank=True, null=True, upload_to='employee_justifications/%Y/%m/')),
                ('status', models.CharField(
                    choices=[('PENDING', 'Pending'), ('APPROVED', 'Approved'), ('REJECTED', 'Rejected')],
                    default='PENDING',
                    max_length=10,
                )),
                ('submitted_at', models.DateTimeField(auto_now_add=True)),
                ('reviewed_at', models.DateTimeField(blank=True, null=True)),
                ('review_note', models.TextField(blank=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('employee', models.ForeignKey(
                    limit_choices_to={'role': 'EMPLOYEE'},
                    on_delete=django.db.models.deletion.CASCADE,
                    related_name='employee_justifications',
                    to='accounts.customuser',
                )),
                ('reviewed_by', models.ForeignKey(
                    blank=True,
                    limit_choices_to={'role__in': ['ADMIN']},
                    null=True,
                    on_delete=django.db.models.deletion.SET_NULL,
                    related_name='employee_justifications_reviewed',
                    to='accounts.customuser',
                )),
            ],
            options={
                'verbose_name': 'Employee Absence Justification',
                'verbose_name_plural': 'Employee Absence Justifications',
                'ordering': ['-submitted_at'],
            },
        ),
        migrations.AddConstraint(
            model_name='employeeabsencejustification',
            constraint=models.UniqueConstraint(fields=['employee', 'date'], name='unique_employee_justification_date'),
        ),
        migrations.CreateModel(
            name='DailyEmployeeAttendanceSummary',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('date', models.DateField(db_index=True)),
                ('first_check_in', models.TimeField(blank=True, help_text='Time of the first BiometricLog event for this day.', null=True)),
                ('last_check_out', models.TimeField(blank=True, help_text='Time of the last BiometricLog event for this day.', null=True)),
                ('worked_minutes', models.PositiveIntegerField(default=0, help_text='Total minutes between first check-in and last check-out.')),
                ('late_minutes', models.PositiveIntegerField(default=0, help_text='Minutes late at start of shift/morning. 0 if the employee arrived on time or is absent.')),
                ('is_absent', models.BooleanField(default=False, help_text='True when there are no BiometricLog entries for this day.')),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('employee', models.ForeignKey(
                    limit_choices_to={'role': 'EMPLOYEE'},
                    on_delete=django.db.models.deletion.CASCADE,
                    related_name='daily_summaries',
                    to='accounts.customuser',
                )),
            ],
            options={
                'verbose_name': 'Daily Attendance Summary',
                'verbose_name_plural': 'Daily Attendance Summaries',
                'ordering': ['-date'],
            },
        ),
        migrations.AddConstraint(
            model_name='dailyemployeeattendancesummary',
            constraint=models.UniqueConstraint(fields=['employee', 'date'], name='unique_employee_daily_summary'),
        ),
        migrations.AddIndex(
            model_name='dailyemployeeattendancesummary',
            index=models.Index(fields=['employee', 'date'], name='daily_summary_emp_date_idx'),
        ),
        migrations.AddIndex(
            model_name='dailyemployeeattendancesummary',
            index=models.Index(fields=['date', 'is_absent'], name='daily_summary_date_absent_idx'),
        ),
    ]
