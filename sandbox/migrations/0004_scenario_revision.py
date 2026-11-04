# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Add the version, revision and base month of a saved scenario (package 4.2).

The fields are additive and have defaults. The kind choices change only a
label (``budget`` is now "Salary calculation"), so that operation changes the
migration state and no column.
"""
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('sandbox', '0003_cashcapture'),
    ]

    operations = [
        migrations.AddField(
            model_name='scenariodraft',
            name='schema_version',
            field=models.PositiveSmallIntegerField(default=1),
        ),
        migrations.AddField(
            model_name='scenariodraft',
            name='revision',
            field=models.PositiveIntegerField(default=1),
        ),
        migrations.AddField(
            model_name='scenariodraft',
            name='base_month',
            field=models.DateField(blank=True, null=True),
        ),
        migrations.AlterField(
            model_name='scenariodraft',
            name='kind',
            field=models.CharField(choices=[('budget', 'Salary calculation'), ('yield', 'Yield simulation'),
                                            ('cash_flow', 'Cash flow plan')], max_length=10),
        ),
    ]
