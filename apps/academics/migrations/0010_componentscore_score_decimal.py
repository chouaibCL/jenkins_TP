from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('academics', '0009_componentscore_score_nullable'),
    ]

    operations = [
        migrations.AlterField(
            model_name='componentscore',
            name='score',
            field=models.DecimalField(
                max_digits=5,
                decimal_places=2,
                null=True,
                blank=True,
                default=None,
                help_text='Points earned (decimals allowed). Must be ≤ component.max_score. None = not yet graded.',
            ),
        ),
    ]
