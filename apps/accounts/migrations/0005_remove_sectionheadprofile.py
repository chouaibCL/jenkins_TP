# Generated migration: Remove SectionHeadProfile model and SECTION_HEAD role choice.
#
# This migration:
#   1. Drops the accounts_sectionheadprofile table.
#   2. Removes SECTION_HEAD from the role field's choices list.
#      (Existing rows with role='SECTION_HEAD' should be manually updated before
#       running this in production — see pre-migration checklist below.)
#
# Pre-migration checklist (production):
#   - Ensure no CustomUser rows have role='SECTION_HEAD':
#       from apps.accounts.models import CustomUser
#       CustomUser.objects.filter(role='SECTION_HEAD').update(role='DEPT_HEAD')
#   - Or deactivate them:
#       CustomUser.objects.filter(role='SECTION_HEAD').update(is_active=False)

from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0004_alter_customuser_role'),
        ('academics', '0001_initial'),  # SectionHeadProfile has FK to academics.Level/Specialty
    ]

    operations = [
        # Step 1: Drop the SectionHeadProfile table
        migrations.DeleteModel(
            name='SectionHeadProfile',
        ),

        # Step 2: Update role field choices — remove SECTION_HEAD
        migrations.AlterField(
            model_name='customuser',
            name='role',
            field=models.CharField(
                choices=[
                    ('STUDENT', 'Student'),
                    ('TEACHER', 'Teacher'),
                    ('DEPT_HEAD', 'Department Head'),
                    ('ADMIN', 'Admin'),
                    ('EMPLOYEE', 'Employee'),
                ],
                default='STUDENT',
                max_length=12,
            ),
        ),
    ]
