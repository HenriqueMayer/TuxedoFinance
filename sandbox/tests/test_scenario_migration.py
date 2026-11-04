# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Migrations 0004 and 0005 (package 4.2): versions and base months of saved scenarios.

The data migration fills ``schema_version``, ``revision`` and ``base_month``
for the payload fixtures of ``data/scenarios`` and for invalid shapes. The
payloads stay byte-identical and ``updated_at`` does not change.
"""
from datetime import date
import importlib
import json

from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import SimpleTestCase, TransactionTestCase

from sandbox.tests.test_scenario_registry import FIXTURES, load_fixture


BEFORE = [('sandbox', '0003_cashcapture')]
AFTER = [('sandbox', '0005_scenario_versions')]


def text(payload):
    return json.dumps(payload, sort_keys=True, ensure_ascii=False)


class ScenarioMigrationTests(TransactionTestCase):
    def test_versions_and_base_months_without_payload_changes(self):
        executor = MigrationExecutor(connection)
        latest = executor.loader.graph.leaf_nodes()
        try:
            executor.migrate(BEFORE)
            old = executor.loader.project_state(BEFORE).apps
            user = old.get_model('auth', 'User').objects.create(username='before-registry')
            Draft = old.get_model('sandbox', 'ScenarioDraft')
            expected, payloads, updated = {}, {}, {}
            for name in FIXTURES:
                fixture = load_fixture(name)
                draft = Draft.objects.create(user=user, kind=fixture['kind'], name=name, payload=fixture['payload'])
                migration = fixture['migration']
                expected[draft.pk] = (migration['schema_version'], migration['base_month'])
            extra = {
                'empty payload': ('budget', {}, (1, None)),
                'text version': ('yield', {'schema_version': '2', 'inputs': {'start_month': ['2026-02']}},
                                 (1, '2026-02-01')),
                'later version': ('yield', {'schema_version': 3, 'inputs': {'start_month': ['1900-12']}}, (3, None)),
                'invalid cutoff': ('cash_flow', {'schema_version': 1, 'snapshot': {'cutoff': '2026-02-30'}}, (1, None)),
                'snapshot not a dict': ('cash_flow', {'snapshot': 'text'}, (1, None)),
                'month not a list': ('budget', {'inputs': {'planning_month': '2026-05'}}, (1, None)),
                'cutoff layout': ('cash_flow', {'snapshot': {'cutoff': '2026-03-31'}}, (1, '2026-03-01')),
            }
            for name, (kind, payload, result) in extra.items():
                draft = Draft.objects.create(user=user, kind=kind, name=name, payload=payload)
                expected[draft.pk] = result
            for draft in Draft.objects.all():
                payloads[draft.pk], updated[draft.pk] = text(draft.payload), draft.updated_at
            executor = MigrationExecutor(connection)
            executor.migrate(AFTER)
            current = executor.loader.project_state(AFTER).apps
            for draft in current.get_model('sandbox', 'ScenarioDraft').objects.all():
                with self.subTest(name=draft.name):
                    base = draft.base_month.isoformat() if draft.base_month else None
                    self.assertEqual((draft.schema_version, base), expected[draft.pk])
                    self.assertEqual(draft.revision, 1)
                    self.assertEqual(text(draft.payload), payloads[draft.pk])
                    self.assertEqual(draft.updated_at, updated[draft.pk])
            executor = MigrationExecutor(connection)
            executor.migrate(BEFORE)
            with connection.cursor() as cursor:
                columns = {column.name for column in connection.introspection.get_table_description(
                    cursor, 'sandbox_scenariodraft')}
            self.assertFalse({'schema_version', 'revision', 'base_month'} & columns)
            self.assertEqual(old.get_model('sandbox', 'ScenarioDraft').objects.count(), len(expected))
        finally:
            MigrationExecutor(connection).migrate(latest)


class BaseMonthTests(SimpleTestCase):
    """``base_month`` of migration 0005 for cash-flow snapshot shapes."""

    def test_an_invalid_start_month_falls_back_to_the_cutoff_month(self):
        migration = importlib.import_module('sandbox.migrations.0005_scenario_versions')
        for snapshot, expected in (
            ({'start_month': 'bad', 'cutoff': '2026-03-31'}, date(2026, 3, 1)),
            ({'start_month': '2026-04-01', 'cutoff': '2026-03-31'}, date(2026, 4, 1)),
            ({'cutoff': '2026-03-31'}, date(2026, 3, 1)),
            ({'start_month': 'bad', 'cutoff': 'bad'}, None),
        ):
            with self.subTest(snapshot=snapshot):
                self.assertEqual(migration.base_month('cash_flow', {'snapshot': snapshot}), expected)
