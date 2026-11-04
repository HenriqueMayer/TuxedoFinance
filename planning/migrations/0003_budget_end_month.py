# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Keep the single-month meaning of every existing category limit (package 4.1, R5).

Before 2.0.0 a ``CategoryBudget`` row applied to its ``month`` only. New rows
can repeat without an end (``end_month`` empty). This step sets
``end_month = month`` on each existing row, so no limit starts to repeat and
consecutive rows of one category family do not overlap. Amounts and other
fields do not change. The reverse step does nothing: the schema step 0002
removes the column.
"""
from django.db import migrations

BATCH = 500


def close_existing_budgets(apps, schema_editor):
    CategoryBudget = apps.get_model('planning', 'CategoryBudget')
    manager = CategoryBudget.objects.using(schema_editor.connection.alias)
    # Read the keys first: SQLite does not update a table safely while a
    # cursor over the same table is open.
    rows = list(manager.filter(end_month__isnull=True).order_by('pk').values_list('pk', 'month'))
    for start in range(0, len(rows), BATCH):
        batch = [CategoryBudget(pk=pk, end_month=month) for pk, month in rows[start:start + BATCH]]
        manager.bulk_update(batch, ['end_month'], batch_size=BATCH)


class Migration(migrations.Migration):

    dependencies = [
        ('planning', '0002_plan_settings'),
    ]

    operations = [
        migrations.RunPython(close_existing_budgets, migrations.RunPython.noop),
    ]
