# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Fill the version, revision and base month of existing scenarios (package 4.2).

The migration reads each payload and writes only the three new fields. The
payload never changes. A value that does not parse leaves ``base_month`` as
``None``. The reverse operation does nothing, because migration 0004 removes
the fields when it reverses.

``base_month`` comes from:

- a cash-flow plan: ``snapshot.start_month``, else the month of ``snapshot.cutoff``
  (the layout of snapshots saved before ``start_month`` existed);
- a salary calculation (kind ``budget``): ``inputs.planning_month``;
- a yield simulation: ``inputs.start_month``.

The code does not import application modules, so later changes of the app
cannot change this migration.
"""
from datetime import date
import re

from django.db import migrations


BATCH = 500
MONTH = re.compile(r'(\d{4})-(\d{2})')
DAY = re.compile(r'(\d{4})-(\d{2})-(\d{2})')


def _month(text, pattern):
    """Return the first day of the month in ``text``, or ``None`` when it does not parse."""
    if not isinstance(text, str):
        return None
    match = pattern.fullmatch(text)
    if match is None:
        return None
    year, month, day = (*(int(part) for part in match.groups()), 1)[:3]
    try:
        value = date(year, month, day)
    except ValueError:
        return None
    return value.replace(day=1) if 1901 <= value.year <= 9988 else None


def _input(payload, name):
    inputs = payload.get('inputs')
    values = inputs.get(name) if isinstance(inputs, dict) else None
    return values[0] if isinstance(values, list) and values else None


def base_month(kind, payload):
    if kind == 'cash_flow':
        snapshot = payload.get('snapshot')
        if not isinstance(snapshot, dict):
            return None
        # The start month, else the cutoff month (also when start_month is not valid).
        return _month(snapshot.get('start_month'), DAY) or _month(snapshot.get('cutoff'), DAY)
    if kind == 'budget':
        return _month(_input(payload, 'planning_month'), MONTH)
    if kind == 'yield':
        return _month(_input(payload, 'start_month'), MONTH)
    return None


def schema_version(payload):
    value = payload.get('schema_version', 1)
    # The field is a PositiveSmallIntegerField; another value keeps the default.
    return value if type(value) is int and 1 <= value <= 32767 else 1


def fill(apps, schema_editor):
    ScenarioDraft = apps.get_model('sandbox', 'ScenarioDraft')
    # Read the keys first: SQLite does not isolate an open read from the
    # updates of the same connection.
    keys = list(ScenarioDraft.objects.order_by('pk').values_list('pk', flat=True))
    for start in range(0, len(keys), BATCH):
        batch = list(ScenarioDraft.objects.filter(pk__in=keys[start:start + BATCH]).order_by('pk'))
        for draft in batch:
            payload = draft.payload if isinstance(draft.payload, dict) else {}
            draft.schema_version = schema_version(payload)
            draft.revision = 1
            draft.base_month = base_month(draft.kind, payload)
        # bulk_update writes only these columns: the payload and updated_at stay.
        ScenarioDraft.objects.bulk_update(batch, ['schema_version', 'revision', 'base_month'])


class Migration(migrations.Migration):
    dependencies = [
        ('sandbox', '0004_scenario_revision'),
    ]

    operations = [
        migrations.RunPython(fill, migrations.RunPython.noop),
    ]
