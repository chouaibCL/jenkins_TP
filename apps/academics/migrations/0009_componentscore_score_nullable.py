from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ('academics', '0008_task_marks_system'),
    ]

    operations = [
        # 1. Drop the old non-negative check constraint (which didn't allow NULL)
        migrations.RemoveConstraint(
            model_name='componentscore',
            name='component_score_non_negative',
        ),
        # 2. Make score nullable (NULL = not yet graded)
        migrations.AlterField(
            model_name='componentscore',
            name='score',
            field=models.PositiveSmallIntegerField(
                null=True,
                blank=True,
                default=None,
                help_text='Points earned. Must be ≤ component.max_score. None = not yet graded.',
            ),
        ),
        # 3. Add back the constraint allowing NULL
        migrations.AddConstraint(
            model_name='componentscore',
            constraint=models.CheckConstraint(
                condition=models.Q(score__gte=0) | models.Q(score__isnull=True),
                name='component_score_non_negative',
            ),
        ),
    ]
