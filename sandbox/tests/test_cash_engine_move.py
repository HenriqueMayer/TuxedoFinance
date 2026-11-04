# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The cash engine moved to ``planning.cash_engine`` without a change of results (package 4.2).

The golden file ``sandbox/tests/data/cash_engine_golden.json`` was recorded
with ``sandbox/cash_flow.py`` before the move. For each fixture, it holds the
canonical JSON text of the snapshots (without ``captured_at``), of the
``calculate_cash_flow`` results and of the ``compare_snapshots`` results.
The moved engine must give byte-identical text.

Determinism:

- The clock is fixed (``queries.tests.fixtures.SteppingClock``) and English is active.
- Each test deletes the rows of ``sqlite_sequence`` before it creates its
  fixture. The tables of the fixture are empty at that time, so primary keys
  start at 1 and the snapshots (user id, source keys, URLs and fingerprint)
  do not depend on other tests. The test transaction rolls the change back.
- Canonical text tags each value with its type: ``D:`` for ``Decimal``,
  ``d:`` for ``date``. A value of another type changes the text.
- The file keeps the full text of the ``cash_owner`` section. To keep the file
  small, the ``demo`` and ``matrix`` sections keep the SHA-256 digest of each
  text. Equal digests mean byte-identical text.

Fixtures: the owner of ``sandbox/tests/test_cash_flow.py`` with the sources of
its tests, the demo user and the R1 characterization matrix.

To record the file again, set ``TUXEDO_UPDATE_CASH_GOLDEN=1``. Do this only
when a reviewed change of the engine intends different results.
"""
from dataclasses import fields, is_dataclass
from datetime import date, timedelta
from decimal import Decimal
import hashlib
import json
import os
from pathlib import Path
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.utils import translation
from django.utils.functional import Promise

from banking.models import (
    Bank, BankAccount, BankMovement, CardInvoice, CardInvoiceCredit, CreditCard, ExchangeRate, InvoicePayment,
)
from banking.services import create_transfer
from banking.settlements import save_invoice_payment
from categories.models import Category
from planning.models import FinancialGoal, GoalAllocation
from queries.tests.fixtures import DEMO_AS_OF, MATRIX_TODAY, SteppingClock, build_matrix, seed_benchmark, seed_demo
from transactions.models import Transaction
from transactions.services import sync_user_ledger

from planning import cash_engine as engine
from sandbox import cash_flow as old_path


GOLDEN_PATH = Path(__file__).resolve().parent / 'data' / 'cash_engine_golden.json'
UPDATE_VARIABLE = 'TUXEDO_UPDATE_CASH_GOLDEN'
# Sections that keep a digest instead of the full text.
DIGEST_SECTIONS = frozenset({'demo', 'matrix'})
D = Decimal
CASH_CUTOFF = date(2026, 10, 15)
# The SQL budget of capture_snapshot on the benchmark-style fixture (design 4.2).
CAPTURE_QUERY_BUDGET = 16


def plain(value):
    """Return ``value`` as JSON data with type tags, so that canonical text compares types too."""
    if isinstance(value, dict):
        return {str(key): plain(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [plain(item) for item in value]
    if isinstance(value, bool) or value is None or isinstance(value, (int, str)):
        return value
    if isinstance(value, Decimal):
        return f'D:{value}'
    if isinstance(value, date):
        return f'd:{value.isoformat()}'
    if isinstance(value, Promise):
        return str(value)
    if is_dataclass(value):
        return {'__class__': type(value).__name__,
                **{field.name: plain(getattr(value, field.name)) for field in fields(value)}}
    raise TypeError(f'No canonical form for {type(value).__name__}')


def canonical(value):
    return json.dumps(plain(value), sort_keys=True, ensure_ascii=False, separators=(',', ':'))


def digest(text):
    return 'sha256:' + hashlib.sha256(text.encode()).hexdigest()


def without_capture_time(snapshot):
    return {key: value for key, value in snapshot.items() if key != 'captured_at'}


def reset_sequences():
    """Delete the SQLite sequence rows, so that the next primary key of an empty table is 1."""
    with connection.cursor() as cursor:
        cursor.execute('DELETE FROM sqlite_sequence')


def scenario_adjustments(snapshot):
    """Return what-if adjustments that use every adjustment kind inside the snapshot period."""
    cutoff, end = date.fromisoformat(snapshot['cutoff']), date.fromisoformat(snapshot['end_date'])
    first = min(cutoff + timedelta(days=5), end)
    months = [month.strftime('%Y-%m') for month in engine.plan_months(snapshot)]
    adjustments = {
        'incomes': [{'id': 'pay', 'label': 'Salary', 'amount': '2000.00', 'date': first.isoformat(),
                     'recurrence': 'monthly'}],
        'expenses': [{'id': 'trip', 'label': 'Trip', 'amount': '150.25', 'date': first.isoformat(),
                      'recurrence': 'once'}],
        'reserves': [{'id': 'save', 'label': 'Savings', 'amount': '300', 'date': first.isoformat(),
                      'recurrence': 'monthly'}],
        'consumption_targets': {months[0]: '0', months[-1]: ''},
    }
    removable = [event['source_key'] for event in snapshot['events'] if event['evidence_kind'] != 'confirmed_payment']
    if removable:
        adjustments['excluded_source_keys'] = removable[:1]
    incomes = [event['source_key'] for event in snapshot['events'] if event['cash_class'] == 'income']
    if incomes:
        adjustments['incomes'][0]['replace_source_keys'] = incomes[:1]
    return adjustments


def engine_outputs(user, captures):
    """Return the canonical text of each snapshot, its results and the comparisons of neighbors.

    ``captures`` maps a name to the keyword arguments of ``capture_snapshot``.
    """
    outputs, snapshots = {}, {}
    for name, arguments in captures.items():
        snapshot = engine.capture_snapshot(user, **arguments)
        snapshots[name] = snapshot
        outputs[f'{name}/snapshot'] = canonical(without_capture_time(snapshot))
        outputs[f'{name}/months'] = canonical([engine.snapshot_start(snapshot), engine.plan_months(snapshot),
                                               engine.plan_start(date.fromisoformat(snapshot['cutoff']))])
        outputs[f'{name}/result/none'] = canonical(engine.calculate_cash_flow(snapshot))
        outputs[f'{name}/result/empty'] = canonical(engine.calculate_cash_flow(snapshot, {}))
        outputs[f'{name}/result/scenario'] = canonical(
            engine.calculate_cash_flow(snapshot, scenario_adjustments(snapshot)))
        if 'start_month' in snapshot and date.fromisoformat(snapshot['start_month']) == engine._month(
                date.fromisoformat(snapshot['cutoff'])):
            # The cutoff-month layout of snapshots saved before start_month existed.
            legacy = {key: value for key, value in snapshot.items() if key != 'start_month'}
            outputs[f'{name}/result/legacy-layout'] = canonical(engine.calculate_cash_flow(legacy))
    names = list(snapshots)
    for before, after in zip(names, names[1:]):
        outputs[f'compare/{before}/{after}'] = canonical(engine.compare_snapshots(snapshots[before], snapshots[after]))
    return outputs


def build_cash_owner(user=None):
    """Create the owner of ``test_cash_flow.py`` with the sources of its tests in one fixture.

    Give ``user`` to add the sources to an existing user. Return the user and
    the primary keys of two of its accounts.
    """
    user = user or get_user_model().objects.create_user('cash-plan-owner')
    bank = Bank.objects.create(user=user, name='Bank')
    account = BankAccount.objects.create(user=user, bank=bank, name='Cash', currency='BRL', opening_balance='1000',
                                         opening_date=date(2026, 1, 1), reserved_amount='300')
    other = BankAccount.objects.create(user=user, bank=bank, name='Other account', currency='BRL')
    usd = BankAccount.objects.create(user=user, bank=bank, name='USD account', currency='USD')
    BankAccount.objects.create(user=user, bank=bank, name='Future opening', currency='BRL', opening_balance='40',
                               opening_date=date(2026, 11, 3))
    BankAccount.objects.create(user=user, bank=bank, name='Undated', currency='BRL', opening_balance='25')
    category = Category.objects.create(user=user, name='Spending')
    income = Category.objects.create(user=user, name='Pay', transaction_type='INCOME')
    ExchangeRate.objects.create(user=user, from_currency='USD', to_currency='BRL', rate='6',
                                effective_date=date(2026, 10, 1))
    ExchangeRate.objects.create(user=user, from_currency='USD', to_currency='BRL', rate='9',
                                effective_date=date(2026, 11, 1))

    def source(amount, day, **values):
        data = dict(user=user, category=category, title='Known spending', amount=D(amount), date=day,
                    transaction_type='EXPENSE', payment_channel='ACCOUNT', bank_account=account)
        data.update(values)
        return Transaction.objects.create(**data)

    automatic = CreditCard.objects.create(user=user, account=account, name='Card', closing_day=24, due_day=31)
    manual = CreditCard.objects.create(user=user, account=account, name='Manual card', closing_day=24, due_day=31,
                                       manual_settlement_from=date(2026, 1, 1))
    source('80', date(2026, 10, 10))
    source('120', date(2026, 10, 20))
    source('500', date(2026, 10, 20), is_fixed=True, title='Rent')
    source('3000', date(2026, 10, 5), is_fixed=True, transaction_type='INCOME', category=income, title='Salary')
    source('300', date(2026, 1, 5), is_fixed=True, requires_confirmation=True, confirmation_start=date(2026, 9, 1),
           title='Confirmed rent')
    source('15', date(2026, 10, 22), bank_account=usd, title='USD fee')
    source('300', date(2026, 10, 10), payment_channel='CREDIT_CARD', bank_account=None, credit_card=automatic)
    source('100', date(2026, 10, 20), payment_channel='CREDIT_CARD', bank_account=None, credit_card=automatic,
           is_fixed=True, title='Card subscription')
    source('600', date(2026, 9, 10), payment_channel='CREDIT_CARD', bank_account=None, credit_card=automatic,
           installments=3, title='Card installments')
    source('300', date(2026, 10, 10), payment_channel='CREDIT_CARD', bank_account=None, credit_card=manual)
    source('200', date(2026, 9, 10), payment_channel='CREDIT_CARD', bank_account=None, credit_card=manual,
           title='Overdue card purchase')
    CardInvoiceCredit.objects.create(user=user, card=automatic, category=category, title='Later refund',
                                     amount='40', date=date(2026, 10, 12), reference_month=date(2026, 10, 1))
    create_transfer(user=user, source_account=account, destination_account=other,
                    source_amount=D('100'), destination_amount=D('100'), date=date(2026, 10, 20))
    create_transfer(user=user, source_account=account, destination_account=usd,
                    source_amount=D('50'), destination_amount=D('10'), date=date(2026, 10, 21))
    BankMovement.objects.create(user=user, account=account, direction='DEBIT', kind='INVESTMENT', amount='250',
                                effective_date=date(2026, 10, 25), source_key='investment:1')
    goal = FinancialGoal.objects.create(user=user, name='Reserve', target_amount='1000', currency='BRL')
    GoalAllocation.objects.create(user=user, goal=goal, bank_account=other, amount='200')
    sync_user_ledger(user, through_date=CASH_CUTOFF)
    invoice = CardInvoice.objects.get(card=manual, reference_month=date(2026, 10, 1))
    with mock.patch('django.utils.timezone.localdate', return_value=CASH_CUTOFF):
        save_invoice_payment(InvoicePayment(user=user, invoice=invoice, account=account, amount=D('100'),
                                            date=date(2026, 10, 12)))
    with mock.patch('django.utils.timezone.localdate', return_value=date(2026, 12, 15)):
        save_invoice_payment(InvoicePayment(user=user, invoice=invoice, account=account, amount=D('120'),
                                            date=date(2026, 12, 10)))
    return user, [account.pk, usd.pk]


def cash_owner_outputs():
    user, scoped = build_cash_owner()
    return engine_outputs(user, {
        'cutoff_2026-10-15_months_2': {'cutoff': CASH_CUTOFF, 'months': 2},
        'cutoff_2026-10-15_months_3_scoped': {'cutoff': CASH_CUTOFF, 'months': 3, 'account_ids': scoped},
        'cutoff_2026-09-30_months_2': {'cutoff': date(2026, 9, 30), 'months': 2},
        'cutoff_2026-10-15_months_2_usd': {'cutoff': CASH_CUTOFF, 'months': 2, 'currency': 'USD'},
        'cutoff_2026-10-15_months_1_eur': {'cutoff': CASH_CUTOFF, 'months': 1, 'currency': 'EUR'},
    })


def demo_outputs():
    user = seed_demo(DEMO_AS_OF)
    first_account = BankAccount.objects.filter(user=user).order_by('pk').values_list('pk', flat=True).first()
    return engine_outputs(user, {
        'cutoff_demo_months_6': {'cutoff': DEMO_AS_OF, 'months': 6},
        'cutoff_demo_months_12': {'cutoff': DEMO_AS_OF, 'months': 12},
        'cutoff_demo_months_3_scoped': {'cutoff': DEMO_AS_OF, 'months': 3, 'account_ids': [first_account]},
        'cutoff_2026-08-31_months_2': {'cutoff': date(2026, 8, 31), 'months': 2},
    })


def matrix_outputs():
    matrix = build_matrix()
    outputs = {}
    for label, owner in (('owner', matrix.owner), ('legacy', matrix.legacy_owner),
                         ('transfer', matrix.transfer_owner)):
        found = engine_outputs(owner, {
            'cutoff_2026-11-10_months_6': {'cutoff': MATRIX_TODAY, 'months': 6},
            'cutoff_2026-08-31_months_2': {'cutoff': date(2026, 8, 31), 'months': 2},
            'cutoff_2026-10-31_months_2': {'cutoff': date(2026, 10, 31), 'months': 2},
        })
        outputs.update({f'{label}/{key}': value for key, value in found.items()})
    return outputs


class GoldenMixin:
    """Fix the clock and the sequences, then compare one fixture with its golden section."""

    TODAY = MATRIX_TODAY

    def setUp(self):
        super().setUp()
        clock = SteppingClock(self.TODAY)
        for target, replacement in (('django.utils.timezone.now', clock.now),
                                    ('django.utils.timezone.localdate', clock.localdate)):
            patcher = mock.patch(target, replacement)
            patcher.start()
            self.addCleanup(patcher.stop)
        override = translation.override('en')
        override.__enter__()
        self.addCleanup(override.__exit__, None, None, None)
        reset_sequences()

    def check_golden(self, section, outputs):
        if section in DIGEST_SECTIONS:
            outputs = {key: digest(text) for key, text in outputs.items()}
        if os.environ.get(UPDATE_VARIABLE) == '1':
            golden = json.loads(GOLDEN_PATH.read_text(encoding='utf-8')) if GOLDEN_PATH.exists() else {}
            golden[section] = outputs
            GOLDEN_PATH.parent.mkdir(exist_ok=True)
            GOLDEN_PATH.write_text(json.dumps(golden, sort_keys=True, indent=1, ensure_ascii=False) + '\n',
                                   encoding='utf-8')
            self.skipTest(f'{UPDATE_VARIABLE}=1: recorded section {section} without comparing.')
        golden = json.loads(GOLDEN_PATH.read_text(encoding='utf-8'))[section]
        self.assertEqual(sorted(outputs), sorted(golden), 'The golden keys differ.')
        for key in sorted(golden):
            with self.subTest(key=key):
                # Compare the text: equal text means equal values and equal types.
                self.assertTrue(outputs[key] == golden[key], f'{section} {key} is not byte-identical.')


class CashOwnerGoldenTests(GoldenMixin, TestCase):
    def test_cash_owner_results_are_byte_identical(self):
        self.check_golden('cash_owner', cash_owner_outputs())


class DemoGoldenTests(GoldenMixin, TestCase):
    TODAY = DEMO_AS_OF

    def test_demo_results_are_byte_identical(self):
        self.check_golden('demo', demo_outputs())


class MatrixGoldenTests(GoldenMixin, TestCase):
    def test_matrix_results_are_byte_identical(self):
        self.check_golden('matrix', matrix_outputs())


class CaptureQueryBudgetTests(GoldenMixin, TestCase):
    def test_capture_stays_within_its_query_budget(self):
        user = get_user_model().objects.create_user('synthetic-benchmark')
        seed_benchmark(user, 400, self.TODAY)
        with CaptureQueriesContext(connection) as queries:
            engine.capture_snapshot(user, self.TODAY)
        self.assertLessEqual(len(queries), CAPTURE_QUERY_BUDGET)
        self.assertTrue(all(query['sql'].lstrip().upper().startswith('SELECT') for query in queries))


class OldImportPathTests(TestCase):
    def test_old_path_re_exports_the_same_objects(self):
        self.assertEqual(old_path.__all__, [
            'MAX_ADJUSTMENTS', 'MAX_EVENTS', 'calculate_cash_flow', 'capture_snapshot', 'compare_snapshots',
            'plan_months', 'plan_start', 'snapshot_start',
        ])
        for name in old_path.__all__:
            with self.subTest(name=name):
                self.assertIs(getattr(old_path, name), getattr(engine, name))
        self.assertIs(old_path.capture_snapshot, engine.capture_snapshot)


class OwnedSourcesTests(TestCase):
    """The engine reads its sources through ``queries.sources.OwnedSources`` with the old error message."""

    def test_a_foreign_reference_keeps_the_engine_message(self):
        user, _scoped = build_cash_owner()
        other = get_user_model().objects.create_user('cash-plan-other')
        foreign = Category.objects.create(user=other, name='Private category')
        item = Transaction.objects.filter(user=user).first()
        Transaction.objects.filter(pk=item.pk).update(category=foreign)
        with self.assertRaises(ValidationError) as raised:
            engine.capture_snapshot(user, CASH_CUTOFF, months=2)
        self.assertEqual(raised.exception.messages,
                         ['A financial source has inconsistent ownership. Review it before planning.'])

    def test_a_source_always_has_a_category(self):
        # OwnedSources rejects a transaction without a category, where the old
        # loader accepted one. The model forbids it, so no stored source has none.
        self.assertFalse(Transaction._meta.get_field('category').null)


class AccountCheckTests(GoldenMixin, TestCase):
    """``account_checks`` replays a result for each account (design 4.2, J6)."""

    def owner(self, *accounts):
        user = get_user_model().objects.create_user('account-check-owner')
        bank = Bank.objects.create(user=user, name='Bank')
        created = [BankAccount.objects.create(user=user, bank=bank, name=name, currency='BRL', opening_balance=amount,
                                              opening_date=date(2026, 1, 1)) for name, amount in accounts]
        return user, created

    def test_j6_what_ifs_give_closing_available_and_next_opening(self):
        user, (checking,) = self.owner(('Checking', '1000'))
        snapshot = engine.capture_snapshot(user, self.TODAY, months=2)
        result = engine.calculate_cash_flow(snapshot, {
            'incomes': [{'amount': '2000', 'date': '2026-11-15'}],
            'expenses': [{'amount': '100', 'date': '2026-11-20'}],
            'reserves': [{'amount': '200', 'date': '2026-11-20'}],
            'consumption_targets': {'2026-11': '1500'},
        })
        checks = engine.account_checks(snapshot, result)
        november, december = checks['2026-11'][0], checks['2026-12'][0]
        self.assertEqual((november.account_id, november.label), (checking.pk, 'Checking'))
        self.assertEqual((november.closing, november.earmark, november.available), (D('1400'), D('200'), D('1200')))
        self.assertEqual(december.opening, D('1400'))
        # A monthly target has no dates: the daily path of November is incomplete.
        self.assertFalse(november.daily_complete)
        self.assertIsNone(november.lowest)
        self.assertTrue(december.daily_complete)

    def test_j6_shortage_names_the_account_that_the_total_hides(self):
        user, (checking, savings) = self.owner(('Checking', '0'), ('Savings', '1000'))
        income = Category.objects.create(user=user, name='Pay', transaction_type='INCOME')
        spending = Category.objects.create(user=user, name='Spending')
        card = CreditCard.objects.create(user=user, account=checking, name='Card', closing_day=20, due_day=1)
        for title, amount, day, kind, values in (
            ('Transfer in', '500', date(2026, 11, 30), 'INCOME', {'bank_account': checking}),
            ('Salary', '3000', date(2026, 12, 5), 'INCOME', {'bank_account': checking}),
            ('Purchase', '900', date(2026, 11, 15), 'EXPENSE', {'payment_channel': 'CREDIT_CARD', 'credit_card': card}),
        ):
            Transaction.objects.create(user=user, title=title, amount=D(amount), date=day, transaction_type=kind,
                                       category=income if kind == 'INCOME' else spending,
                                       **{'payment_channel': 'ACCOUNT', **values})
        snapshot = engine.capture_snapshot(user, self.TODAY, months=2)
        result = engine.calculate_cash_flow(snapshot)
        self.assertIsNone(result['months'][1]['first_shortage_date'])
        checks = engine.account_checks(snapshot, result)
        december = {item.label: item for item in checks['2026-12']}
        self.assertEqual(december['Checking'].first_shortage_date, date(2026, 12, 1))
        self.assertEqual(december['Checking'].first_shortage_amount, D('-400'))
        self.assertEqual(december['Checking'].lowest, D('-400'))
        self.assertIsNone(december['Savings'].first_shortage_date)
        self.assertEqual(checks['2026-11'][0].closing, D('500'))
        self.assertEqual(sum(item.closing for item in checks['2026-12']), result['months'][1]['closing'])

    def test_negative_opening_is_a_shortage_at_the_cutoff(self):
        user, (checking,) = self.owner(('Checking', '-50'))
        snapshot = engine.capture_snapshot(user, self.TODAY, months=2)
        checks = engine.account_checks(snapshot, engine.calculate_cash_flow(snapshot))
        self.assertEqual((checks['2026-11'][0].first_shortage_date, checks['2026-11'][0].first_shortage_amount),
                         (self.TODAY, D('-50')))
        self.assertEqual(checks['2026-12'][0].first_shortage_date, date(2026, 12, 1))
        self.assertEqual(checks['2026-11'][0].earmark, D('0'))

    def test_scenario_events_belong_to_the_given_account(self):
        user, (checking, savings) = self.owner(('Checking', '100'), ('Savings', '1000'))
        snapshot = engine.capture_snapshot(user, self.TODAY, months=1)
        result = engine.calculate_cash_flow(snapshot, {'expenses': [{'amount': '300', 'date': '2026-11-20'}]})
        by_default = {item.label: item for item in engine.account_checks(snapshot, result)['2026-11']}
        self.assertEqual((by_default['Checking'].closing, by_default['Savings'].closing), (D('100'), D('700')))
        chosen = {item.label: item for item in engine.account_checks(
            snapshot, result, default_account_id=checking.pk)['2026-11']}
        self.assertEqual((chosen['Checking'].closing, chosen['Checking'].first_shortage_date),
                         (D('-200'), date(2026, 11, 20)))
        with self.assertRaises(ValidationError):
            engine.account_checks(snapshot, result, default_account_id=savings.pk + 100)

    def test_zero_end_of_day_cash_is_not_a_shortage(self):
        # A shortage is cash below zero. Cash of exactly 0.00 is not a shortage.
        user, (checking,) = self.owner(('Checking', '100'))
        snapshot = engine.capture_snapshot(user, self.TODAY, months=1)
        result = engine.calculate_cash_flow(snapshot, {'expenses': [{'amount': '100', 'date': '2026-11-20'}]})
        november = engine.account_checks(snapshot, result)['2026-11'][0]
        self.assertTrue(november.daily_complete)
        self.assertEqual((november.closing, november.lowest), (D('0'), D('0')))
        self.assertIsNone(november.first_shortage_date)
        self.assertIsNone(november.first_shortage_amount)

    def test_equal_cash_gives_scenario_events_to_the_lower_account_key(self):
        user, (first, second) = self.owner(('First', '500'), ('Second', '500'))
        self.assertLess(first.pk, second.pk)
        snapshot = engine.capture_snapshot(user, self.TODAY, months=1)
        result = engine.calculate_cash_flow(snapshot, {'expenses': [{'amount': '100', 'date': '2026-11-20'}]})
        november = {item.account_id: item for item in engine.account_checks(snapshot, result)['2026-11']}
        self.assertEqual((november[first.pk].closing, november[second.pk].closing), (D('400'), D('500')))

    def test_account_closings_add_up_to_the_engine_closing(self):
        user, _scoped = build_cash_owner()
        for arguments in ({'months': 2}, {'months': 3}, {'months': 2, 'currency': 'USD'}):
            snapshot = engine.capture_snapshot(user, CASH_CUTOFF, **arguments)
            for adjustments in (None, scenario_adjustments(snapshot)):
                with self.subTest(arguments=arguments, scenario=adjustments is not None):
                    result = engine.calculate_cash_flow(snapshot, adjustments)
                    before = canonical(result)
                    checks = engine.account_checks(snapshot, result)
                    self.assertEqual(canonical(result), before, 'account_checks changed the result.')
                    for row in result['months']:
                        accounts = checks[row['month']]
                        self.assertEqual(len(accounts), len(snapshot['accounts']))
                        self.assertEqual(sum(item.closing for item in accounts), row['closing'])
                        for item in accounts:
                            self.assertEqual(item.available, item.closing - item.earmark)
                            self.assertLessEqual(item.earmark, max(item.closing, D('0')))
