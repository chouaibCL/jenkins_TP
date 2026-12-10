# Add Section/Group FKs to StudentProfile (nullable — gradual rollout).

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("accounts", "0001_initial"),
        ("academics", "0003_section_group"),
    ]

    operations = [
        migrations.AddField(
            model_name="studentprofile",
            name="section",
            field=models.ForeignKey(
                blank=True, null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="students",
                to="academics.section",
            ),
        ),
        migrations.AddField(
            model_name="studentprofile",
            name="group",
            field=models.ForeignKey(
                blank=True, null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="students",
                to="academics.group",
            ),
        ),
    ]
