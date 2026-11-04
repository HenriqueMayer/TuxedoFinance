# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The scenario registry loads, upgrades and calculates saved drafts (package 4.2).

The payload fixtures are in ``sandbox/tests/data/scenarios/``: one file for
each draft shape (design 4.2, fixtures 1 to 7). ``golden_results.json`` holds
the canonical text (``test_cash_engine_move.canonical``) of the result that
the old views gave for each fixture before the move (package 4.5 removed
those views; the golden results stay as recorded):

- salary and yield drafts: ``context['result']`` of a GET of the old draft page;
- cash-flow drafts: the old compare view, which calculated
  ``calculate_cash_flow(payload['snapshot'], payload['adjustments'])``. For
  fixture 7, which has no ``adjustments``, the compare view showed no result;
  the old cash workspace calculated from its inputs, which hold no assumptions.
  Its golden result is ``calculate_cash_flow(snapshot)``.

The fixture user has the primary key 4201, which the cash-flow snapshots
contain. The clock is fixed on 2026-11-10, because a draft with an invalid
month falls back to the current month.

To record the fixtures again and check them against the golden results, set
``TUXEDO_UPDATE_SCENARIO_GOLDEN=1``.
"""
from copy import deepcopy
from datetime import date
from decimal import Decimal
import json
import os
from pathlib import Path

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import TestCase

from sandbox.models import ScenarioDraft
from sandbox.tests.test_cash_engine_move import (
    GoldenMixin, build_cash_owner, canonical, scenario_adjustments,
)


DATA = Path(__file__).resolve().parent / 'data' / 'scenarios'
GOLDEN_PATH = DATA / 'golden_results.json'
UPDATE_VARIABLE = 'TUXEDO_UPDATE_SCENARIO_GOLDEN'
USER_PK = 4201
INPUT_FORMAT = {'date_order': 'DMY', 'month': 'YYYY-MM', 'decimal': '.'}
FIXTURES = (
    'budget_s1_c1_payment_date',
    'budget_s1_c2_reference_month',
    'budget_s1_c2_invalid_month',
    'yield_s1_c1_overrides',
    'cash_flow_s1_c1_cutoff_layout',
    'cash_flow_s1_c1_start_month',
    'cash_flow_s1_c1_no_adjustments',
)


def load_fixture(name):
    return json.loads((DATA / f'{name}.json').read_text(encoding='utf-8'))


def _commitment(key, label, amount, payment_date, reference_month, *, kind='oneoff', included=True, override='',
                currency='BRL', native=None):
    return {'key': key, 'label': label, 'native_amount': native or amount, 'currency': currency, 'amount': amount,
            'payment_date': payment_date, 'reference_month': reference_month, 'instrument': 'Cash',
            'kind': kind, 'installment': '', 'included': included, 'override': override}


def _salary_inputs(month):
    return {
        'planning_month': [month], 'gross_salary': ['5000.00'], 'clt_dependents': ['1'], 'clt_pension': ['0.00'],
        'clt_transport': ['220.00'], 'clt_food': ['0.00'], 'clt_health': ['85.50'], 'clt_other': ['0.00'],
        'variable_label': ['Rent', 'Gym'], 'variable_type': ['currency', 'percent'],
        'variable_value': ['1200.00', '2.00'],
    }


def _salary_snapshot(basis=None):
    rows = [
        _commitment('transaction:11:once', 'Groceries', '410.35', '2026-11-08', '2026-11'),
        _commitment('transaction:12:recurring:2026-11', 'Streaming', '39.90', '2026-11-20', '2026-11',
                    kind='recurring', override='29.90'),
        _commitment('transaction:13:installment:2', 'Phone', '150.00', '2026-12-05', '2026-11',
                    kind='installment'),
        _commitment('transaction:14:once', 'Excluded dinner', '90.00', '2026-11-15', '2026-11', included=False),
        _commitment('invoice-credit:3', 'Refund', '25.00', '2026-11-28', '2026-11', kind='invoice_credit'),
        _commitment('iof:2', 'Redemption IOF', '12.60', '2026-10-28', '2026-10', currency='USD', native='2.10'),
    ]
    snapshot = {'user_id': USER_PK, 'start_month': '2026-11', 'currency': 'BRL',
                'captured_at': '2026-11-01T12:00:00+00:00', 'rows': rows}
    if basis:
        snapshot['month_basis'] = basis
    return snapshot


def handwritten_payloads():
    """Return the salary and yield fixtures, in the shapes that the views saved."""
    def budget(version, month, basis, complete):
        return {'schema_version': 1, 'calculation_version': version, 'input_format': INPUT_FORMAT,
                'inputs': _salary_inputs(month), 'snapshot': _salary_snapshot(basis), 'complete': complete,
                'tax_rule_year': 2026}

    yield_inputs = {
        'currency': ['USD'], 'start_month': ['2026-11'], 'months': ['6'], 'initial_balance': ['1000.00'],
        'rate': ['12.000000'], 'rate_period': ['annual'], 'contribution': ['100.00'], 'withdrawal': ['0.00'],
        'contribution_2': ['250.00'], 'withdrawal_4': ['50.00'],
    }
    return {
        'budget_s1_c1_payment_date': ('budget', 'Salary before month basis', budget(1, '2026-11', None, True),
                                      {'schema_version': 1, 'base_month': '2026-11-01'}),
        'budget_s1_c2_reference_month': ('budget', 'Salary of version 1.0.0',
                                         budget(2, '2026-11', 'reference_month', True),
                                         {'schema_version': 1, 'base_month': '2026-11-01'}),
        'budget_s1_c2_invalid_month': ('budget', 'Salary with an unfinished month',
                                       budget(2, '2026-', 'reference_month', False),
                                       {'schema_version': 1, 'base_month': None}),
        'yield_s1_c1_overrides': ('yield', 'Yield with overrides',
                                  {'schema_version': 1, 'calculation_version': 1, 'input_format': INPUT_FORMAT,
                                   'inputs': yield_inputs, 'snapshot': None, 'complete': True,
                                   'tax_rule_year': 2026},
                                  {'schema_version': 1, 'base_month': '2026-11-01'}),
    }


def cash_payloads(user, scoped):
    """Return the cash-flow fixtures, from snapshots of the cash owner."""
    from sandbox.cash_flow import capture_snapshot

    def payload(snapshot, adjustments, *, keep_adjustments=True):
        inputs = {'name': ['Cash plan'], 'cutoff': [snapshot['cutoff']], 'months': [str(snapshot['months'])],
                  'accounts': [str(pk) for pk in snapshot['account_ids']]}
        data = {'schema_version': 1, 'calculation_version': 1, 'inputs': inputs, 'snapshot': snapshot,
                'adjustments': adjustments, 'complete': snapshot['complete']}
        if not keep_adjustments:
            del data['adjustments']
        return data

    legacy = capture_snapshot(user, date(2026, 10, 15), months=2)
    del legacy['start_month']
    month_end = capture_snapshot(user, date(2026, 9, 30), months=2)
    scoped_snapshot = capture_snapshot(user, date(2026, 10, 15), months=3, account_ids=scoped)
    return {
        'cash_flow_s1_c1_cutoff_layout': ('cash_flow', 'Cash plan in the cutoff-month layout',
                                          payload(legacy, scenario_adjustments(legacy)),
                                          {'schema_version': 1, 'base_month': '2026-10-01'}),
        'cash_flow_s1_c1_start_month': ('cash_flow', 'Cash plan with a start month',
                                        payload(month_end, scenario_adjustments(month_end)),
                                        {'schema_version': 1, 'base_month': '2026-10-01'}),
        'cash_flow_s1_c1_no_adjustments': ('cash_flow', 'Cash plan without adjustments',
                                           payload(scoped_snapshot, None, keep_adjustments=False),
                                           {'schema_version': 1, 'base_month': '2026-10-01'}),
    }


class ScenarioFixtureMixin(GoldenMixin):
    """Create the fixture user with primary key 4201 and one draft for each fixture."""

    def setUp(self):
        super().setUp()
        self.user = get_user_model().objects.create_user('scenario-owner', pk=USER_PK, password='test')
        self.client.force_login(self.user)

    def create_drafts(self):
        return {name: ScenarioDraft.objects.create(user=self.user, kind=fixture['kind'], name=fixture['name'],
                                                   payload=fixture['payload'])
                for name, fixture in ((name, load_fixture(name)) for name in FIXTURES)}


class ScenarioGoldenRecordingTests(ScenarioFixtureMixin, TestCase):
    """Record the fixtures again when ``TUXEDO_UPDATE_SCENARIO_GOLDEN=1``.

    The golden results stay as recorded: package 4.5 removed the old views
    that gave them. The recorder checks that the registry still gives the
    recorded result for each new fixture.
    """

    def test_record_fixtures_and_check_the_golden_results(self):
        if os.environ.get(UPDATE_VARIABLE) != '1':
            self.skipTest(f'Set {UPDATE_VARIABLE}=1 to record the scenario fixtures.')
        from sandbox import scenarios

        golden = json.loads(GOLDEN_PATH.read_text(encoding='utf-8'))
        owner, scoped = build_cash_owner(self.user)
        fixtures = {**handwritten_payloads(), **cash_payloads(owner, scoped)}
        DATA.mkdir(parents=True, exist_ok=True)
        for name in FIXTURES:
            kind, title, payload, migration = fixtures[name]
            text = json.dumps({'kind': kind, 'name': title, 'payload': payload, 'migration': migration},
                              sort_keys=True, indent=1, ensure_ascii=False) + '\n'
            (DATA / f'{name}.json').write_text(text, encoding='utf-8')
            result = scenarios.get(kind).legacy_result(self.user, payload)
            self.assertEqual(canonical(result), golden[name], name)
        self.skipTest('Recorded the scenario fixtures.')


class ScenarioRegistryTests(ScenarioFixtureMixin, TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.golden = json.loads(GOLDEN_PATH.read_text(encoding='utf-8'))

    def test_registry_reproduces_the_view_result_of_every_fixture(self):
        from sandbox import scenarios

        for name, draft in self.create_drafts().items():
            with self.subTest(fixture=name):
                kind = scenarios.get(draft.kind)
                payload = scenarios.load(draft)
                self.assertEqual(canonical(kind.legacy_result(self.user, payload)), self.golden[name])
                # The raw payload gives the same result: calculate upgrades it too.
                self.assertEqual(canonical(kind.legacy_result(self.user, draft.payload)), self.golden[name])

    def test_load_upgrade_and_calculate_never_write_or_change_the_draft(self):
        from sandbox import scenarios

        drafts = self.create_drafts()
        stored = {name: (deepcopy(draft.payload), draft.updated_at) for name, draft in drafts.items()}
        with self.assertNumQueries(0):
            for draft in drafts.values():
                kind = scenarios.get(draft.kind)
                original = deepcopy(draft.payload)
                upgraded = kind.upgrade(draft.payload)
                self.assertEqual(draft.payload, original, 'upgrade changed its argument.')
                self.assertEqual(kind.upgrade(upgraded), upgraded, 'upgrade is not idempotent.')
                kind.calculate(self.user, kind.load(draft))
        for name, draft in drafts.items():
            draft.refresh_from_db()
            self.assertEqual((draft.payload, draft.updated_at), stored[name])
            self.assertEqual(draft.payload, load_fixture(name)['payload'])

    def test_cash_flow_results_follow_the_engine_months(self):
        from planning.cash_engine import account_checks
        from sandbox import scenarios

        kind = scenarios.get('cash_flow')
        for name in ('cash_flow_s1_c1_cutoff_layout', 'cash_flow_s1_c1_start_month', 'cash_flow_s1_c1_no_adjustments'):
            with self.subTest(fixture=name):
                payload = kind.upgrade(load_fixture(name)['payload'])
                raw = kind.legacy_result(self.user, payload)
                rows = kind.calculate(self.user, payload)
                checks = account_checks(payload['snapshot'], raw)
                self.assertEqual([row.month for row in rows], [month['month_start'] for month in raw['months']])
                for row, month in zip(rows, raw['months']):
                    self.assertEqual((row.opening, row.closing, row.currency), (month['opening'], month['closing'], 'BRL'))
                    self.assertEqual(row.inflow - row.outflow, row.closing - row.opening)
                    self.assertEqual(row.checks, checks[month['month']])
                    self.assertEqual(row.available, sum(item.available for item in row.checks))
        layout = kind.calculate(self.user, load_fixture('cash_flow_s1_c1_cutoff_layout')['payload'])
        self.assertEqual(layout[0].month, date(2026, 10, 1))

    def test_missing_or_null_adjustments_calculate_without_assumptions(self):
        from planning.cash_engine import calculate_cash_flow
        from sandbox import scenarios

        kind = scenarios.get('cash_flow')
        payload = load_fixture('cash_flow_s1_c1_no_adjustments')['payload']
        self.assertNotIn('adjustments', payload)
        expected = canonical(calculate_cash_flow(payload['snapshot']))
        for variant in (payload, {**payload, 'adjustments': None}, {**payload, 'adjustments': {}}):
            self.assertEqual(canonical(kind.legacy_result(self.user, variant)), expected)

    def test_salary_versions_month_basis_and_invalid_month(self):
        from sandbox import scenarios

        kind = scenarios.get('budget')
        legacy = load_fixture('budget_s1_c1_payment_date')['payload']
        self.assertNotIn('month_basis', legacy['snapshot'])
        (gross,) = kind.calculate(self.user, legacy)
        # Version 1 keeps the gross-based result.
        self.assertEqual((gross.month, gross.inflow, gross.currency), (date(2026, 11, 1), Decimal('5000.00'), 'BRL'))
        self.assertEqual(gross.inflow - gross.outflow, gross.available)
        explicit = deepcopy(legacy)
        explicit['snapshot']['month_basis'] = 'payment_date'
        self.assertEqual(kind.calculate(self.user, explicit), (gross,))
        (net,) = kind.calculate(self.user, load_fixture('budget_s1_c2_reference_month')['payload'])
        self.assertLess(net.inflow, Decimal('5000.00'))
        self.assertEqual(kind.calculate(self.user, load_fixture('budget_s1_c2_invalid_month')['payload']), ())
        self.assertEqual(kind.calculate(self.user, {**legacy, 'currency': 'USD'})[0].currency, 'USD')

    def test_yield_rows_and_currency(self):
        from sandbox import scenarios

        kind = scenarios.get('yield')
        payload = load_fixture('yield_s1_c1_overrides')['payload']
        raw = kind.legacy_result(self.user, payload)
        rows = kind.calculate(self.user, payload)
        self.assertEqual(len(rows), 6)
        self.assertEqual({row.currency for row in rows}, {'USD'})
        self.assertEqual([row.closing for row in rows], [item['closing'] for item in raw['rows']])
        self.assertEqual(rows[2].inflow - rows[2].outflow, rows[2].closing - rows[2].opening)

    def test_a_negative_yield_is_an_outflow(self):
        import copy

        from sandbox import scenarios

        kind = scenarios.get('yield')
        payload = copy.deepcopy(load_fixture('yield_s1_c1_overrides')['payload'])
        payload['inputs']['rate'] = ['-12.000000']
        raw = kind.legacy_result(self.user, payload)
        rows = kind.calculate(self.user, payload)
        self.assertTrue(all(item['yield'] < 0 for item in raw['rows']))
        for row, item in zip(rows, raw['rows'], strict=True):
            self.assertEqual(row.inflow, item['contribution'])
            self.assertEqual(row.outflow, item['withdrawal'] - item['yield'])
            self.assertGreater(row.outflow, item['withdrawal'])

    def test_unsupported_drafts_raise_validation_errors(self):
        from sandbox import scenarios

        other = get_user_model().objects.create_user('scenario-other')
        cash = load_fixture('cash_flow_s1_c1_start_month')['payload']
        salary = load_fixture('budget_s1_c1_payment_date')['payload']
        cases = {
            'foreign snapshot': ScenarioDraft(user=other, kind='cash_flow', payload=cash),
            'missing snapshot': ScenarioDraft(user=self.user, kind='cash_flow', payload={'schema_version': 1}),
            'newer schema': ScenarioDraft(user=self.user, kind='budget', payload={**salary, 'schema_version': 2}),
            'inputs not lists': ScenarioDraft(user=self.user, kind='yield', payload={'inputs': {'months': '6'}}),
            'payload not a dict': ScenarioDraft(user=self.user, kind='budget', payload=['inputs']),
            'unknown kind': ScenarioDraft(user=self.user, kind='retired', payload={}),
        }
        for label, draft in cases.items():
            with self.subTest(case=label), self.assertRaises(ValidationError):
                scenarios.load(draft)
        with self.assertRaises(ValidationError):
            scenarios.get('cash_flow').calculate(other, cash)

    def test_a_draft_without_inputs_or_snapshot_has_no_result(self):
        from sandbox import scenarios

        for kind in ('budget', 'yield'):
            with self.subTest(kind=kind):
                draft = ScenarioDraft.objects.create(user=self.user, kind=kind, name='Empty')
                self.assertEqual(scenarios.get(kind).calculate(self.user, scenarios.load(draft)), ())
