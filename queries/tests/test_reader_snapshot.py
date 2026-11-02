# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""JSON snapshot of the ``FinanceReader`` reads (design 2.2, section 1.6).

Before package 2.2, the equality tests of package 2.1 compared each read
with a separate copy in ``dashboard.services``. Package 2.2 turns those
copies into adapters over the reader, so a comparison with them compares a
read with itself. This snapshot replaces those comparisons: it records the
reads of three owners on the integrated 2.1 + 2.3a tree, before the
dashboard copies were deleted, and each later run must give the same JSON.
The only exception is the recent card purchases of ``benchmark_due_5``: the
package 2.2 fix round added them and recorded that owner again, after the
deletion. ``test_card_amounts_move_with_the_basis`` checks their effect on
the monthly totals against amounts calculated by hand.

The owners (``queries.tests.fixtures``):

- ``demo``: the English demo profile on its date (``DEMO_AS_OF``);
- ``benchmark_due_28``: the reporting benchmark with 60 sources, a card due
  in its statement month;
- ``benchmark_due_5``: the same benchmark with a card due on the 5th of the
  next month, plus four recent card purchases. The card purchases of the
  benchmark are five years old, so without these purchases no recorded month
  has a card amount, and the two bases give the same reads.

For each owner, T is the financial date and M each month from T-3 to T+3.
The reads on each basis are ``spending(M)``, ``spending(M, through=cutoff)``
for months through T, ``spending(M, CATEGORY, through=cutoff)``,
``spending(M, INSTRUMENT)``, ``spending(M, RECURRENCE)``, the twelve-month
category and rolling-year reads, ``instrument_activity(month(T))``, two
forecasts and the commitments of the months T to T+2. The cutoff is T in
the current month and the month end in a past month. The reads without a
basis are income, balances, availability, invoices and card debt.

Normalization. Each id becomes ``Model#rank``: the rank of the record in
the owner's primary-key order. Keys such as ``cc:12`` and
``transaction:40:once`` get the same label. Commitment rows with the same
payment date are ordered by key, which contains ids, so the snapshot sorts
these rows by payment date and normalized key. The file then does not
depend on database sequences.

Compact form. A Money value is written as one string, ``"<amount> <currency>"``,
with the exact amount string. A complete ``Completeness`` value is written as
``"complete"``. Both forms are lossless, and they keep the file under 400 KB.

To record a reviewed, intended change, run this module in the isolated
environment of CONTRIBUTING.md with ``UPDATE_READER_SNAPSHOT=1``: each test
class then writes its owners into the file and skips the comparison.
"""
from datetime import date
from decimal import Decimal
import json
import os
from pathlib import Path
import re

from django.contrib.auth import get_user_model
from django.test import TestCase

from banking.models import (
    Bank,
    BankAccount,
    CardInvoice,
    CardInvoiceCredit,
    CreditCard,
    DebitCard,
    LoyaltyEntry,
    RewardRedemption,
)
from categories.models import Category
from investments.models import Asset, InvestmentProduct
from queries.reader import FinanceReader
from queries.spending import instrument_activity
from queries.tests.fixtures import ClockMixin, DEMO_AS_OF, MATRIX_TODAY, read_only, seed_benchmark, seed_demo
from queries.types import Basis, Breakdown, Period
from queries.valuation import month_end
from transactions.models import Transaction
from transactions.services import sync_user_ledger


SNAPSHOT_PATH = Path(__file__).resolve().parent / 'data' / 'reader_snapshot.json'
UPDATE_VARIABLE = 'UPDATE_READER_SNAPSHOT'
LINE_WIDTH = 160
# A container whose compact JSON fits on a line of this width stays on one line.
FILE_WIDTH = 200
# The commitment reads cover three months; they are the largest reads.
COMMITMENT_MONTHS = 3

# The models whose ids the snapshot normalizes.
MODELS = (Bank, BankAccount, CreditCard, DebitCard, CardInvoice, CardInvoiceCredit, Category, Transaction,
          LoyaltyEntry, RewardRedemption, InvestmentProduct, Asset)
# Result fields that hold the id of one model.
ID_FIELDS = {
    'account_id': BankAccount, 'bank_id': Bank, 'card_id': CreditCard, 'invoice_id': CardInvoice,
    'product_id': InvestmentProduct, 'asset_id': Asset,
}
# Result fields that hold a list of account ids.
ACCOUNT_LISTS = frozenset({'accounts', 'unknown_opening_accounts'})
# Key prefixes, as in ``BreakdownRow.key``, ``ActivityRow.key`` and ``CommitmentRow.key``.
KEY_MODELS = {
    'account': BankAccount, 'cc': CreditCard, 'dc': DebitCard, 'category': Category, 'transaction': Transaction,
    'invoice-credit': CardInvoiceCredit, 'points': LoyaltyEntry, 'iof': RewardRedemption,
}
RECORD_MODELS = {'loyaltyentry': LoyaltyEntry, 'rewardredemption': RewardRedemption}
KEY_ID = re.compile(r'(?<![a-z-])(account|cc|dc|category|transaction|invoice-credit|points|iof):(\d+)')


# The recent card purchases of ``benchmark_due_5``: title, amount, date and
# installments. The card closes on the 20th and is due on the 5th of the next
# month, and T is 10 November 2026.
RECENT_CARD_PURCHASES = (
    ('Card purchase, September statement', '200.00', date(2026, 9, 15), 1),
    ('Card purchase, October statement', '60.00', date(2026, 10, 5), 1),
    ('Card purchase in 3 installments', '90.00', date(2026, 10, 22), 3),
    ('Card purchase, November statement', '40.00', date(2026, 11, 3), 1),
)
# The monthly spending of ``benchmark_due_5``, calculated by hand. Each month
# has 120.12 of fixed account expenses (12 x 10.01). On the statement basis a
# card amount counts in its statement month: 200.00 in September, 60.00 in
# October, 30.00 + 40.00 in November and 30.00 in December and January (the
# purchase of 22 October is after the closing day). On the payment basis each
# card amount counts one month later, in the month of its due date.
DUE_5_MONTHLY_TOTALS = {
    'statement': {'2026-08': '120.12', '2026-09': '320.12', '2026-10': '180.12', '2026-11': '190.12',
                  '2026-12': '150.12', '2027-01': '150.12', '2027-02': '120.12'},
    'payment': {'2026-08': '120.12', '2026-09': '120.12', '2026-10': '320.12', '2026-11': '180.12',
                '2026-12': '190.12', '2027-01': '150.12', '2027-02': '150.12'},
}


def months_from(first, count):
    return Period.window(first, count).months


def shift(month, offset):
    index = month.year * 12 + month.month - 1 + offset
    return date(index // 12, index % 12 + 1, 1)


class Normalizer:
    """Replace the ids of one owner's records with ``Model#rank``."""

    def __init__(self, user):
        self.names = {}
        for model in MODELS:
            pks = model.objects.filter(user=user).order_by('pk').values_list('pk', flat=True)
            for rank, pk in enumerate(pks, start=1):
                self.names[(model, pk)] = f'{model.__name__}#{rank}'

    def name(self, model, pk):
        if pk is None:
            return None
        try:
            return self.names[(model, pk)]
        except KeyError:
            raise AssertionError(f'No {model.__name__} {pk} of the owner.') from None

    def key(self, text):
        return KEY_ID.sub(lambda match: f'{match[1]}:{self.name(KEY_MODELS[match[1]], int(match[2]))}', text)

    def __call__(self, value):
        if isinstance(value, list):
            return [self(item) for item in value]
        if not isinstance(value, dict):
            return value
        result = {}
        for field, item in value.items():
            if field in ID_FIELDS and type(item) is int:
                result[field] = self.name(ID_FIELDS[field], item)
            elif field in ACCOUNT_LISTS and isinstance(item, list) and all(type(pk) is int for pk in item):
                result[field] = [self.name(BankAccount, pk) for pk in item]
            elif field == 'ref_id' and type(item) is int:
                result[field] = self.name(KEY_MODELS[value['key'].partition(':')[0]], item)
            elif field == 'record_id' and type(item) is int:
                result[field] = self.name(RECORD_MODELS[value['model']], item)
            elif field == 'key' and type(item) is str:
                result[field] = self.key(item)
            else:
                result[field] = self(item)
        return result


def owner_reads(reader):
    """Return the JSON of the reads of one owner, in a dict with sorted keys."""
    today = reader.today
    current = today.replace(day=1)
    window = months_from(shift(current, -3), 7)
    reads = {}

    def add(name, result):
        if name in reads:
            raise AssertionError(f'Duplicate read name: {name}')
        reads[name] = result.to_json()

    for basis in Basis:
        for month in window:
            label = f'{basis}/{month:%Y-%m}'
            period = Period((month,))
            cutoff = None if month > current else (today if month == current else month_end(month))
            add(f'{label}/spending', reader.spending(period, basis))
            if cutoff is not None:
                add(f'{label}/spending_through_cutoff', reader.spending(period, basis, through=cutoff))
            add(f'{label}/spending_category', reader.spending(period, basis, Breakdown.CATEGORY, through=cutoff))
            add(f'{label}/spending_instrument', reader.spending(period, basis, Breakdown.INSTRUMENT))
            add(f'{label}/spending_recurrence', reader.spending(period, basis, Breakdown.RECURRENCE))
        add(f'{basis}/window_12_category', reader.spending(
            Period.window(shift(current, -5), 12), basis, Breakdown.CATEGORY))
        trailing = Period.trailing(current, 12)
        add(f'{basis}/trailing_12_instrument', reader.spending(trailing, basis, Breakdown.INSTRUMENT))
        add(f'{basis}/trailing_12_recurrence', reader.spending(trailing, basis, Breakdown.RECURRENCE))
        add(f'{basis}/instrument_activity', instrument_activity(reader, Period((current,)), basis))
        add(f'{basis}/forecast_6', reader.forecast(6, start=current, basis=basis))
        add(f'{basis}/forecast_12', reader.forecast(12, start=shift(current, -5), basis=basis))
        add(f'{basis}/commitments', reader.commitments(current, COMMITMENT_MONTHS, basis=basis))
    for month in window:
        period = Period((month,))
        add(f'income/{month:%Y-%m}', reader.income(period))
        add(f'income_instrument/{month:%Y-%m}', reader.income(period, Breakdown.INSTRUMENT))
        add(f'balances_projected/{month:%Y-%m}', reader.balances(month_end(month), projected=True))
    add('balances', reader.balances(today))
    add('availability', reader.availability())
    add('invoices_open', reader.invoices())
    add('invoices_all', reader.invoices(open_only=False))
    add('card_debt', reader.card_debt(today))
    add('card_debt_previous_month_end', reader.card_debt(month_end(shift(current, -1))))
    return reads


def compact(value):
    """Return ``value`` with each Money as one string and each complete ``Completeness`` as ``"complete"``."""
    if isinstance(value, list):
        return [compact(item) for item in value]
    if not isinstance(value, dict):
        return value
    if set(value) == {'amount', 'currency'}:
        return f"{value['amount']} {value['currency']}"
    if set(value) == COMPLETENESS_FIELDS and value['complete']:
        return 'complete'
    return {field: compact(item) for field, item in value.items()}


COMPLETENESS_FIELDS = frozenset({'missing_currencies', 'unknown_opening_accounts', 'partial_months', 'complete'})


def snapshot_of(user, today):
    reader = FinanceReader(user, today=today)
    with read_only():
        reads = owner_reads(reader)
    normalized = Normalizer(user)(reads)
    for name, value in normalized.items():
        if name.endswith('/commitments'):
            value['rows'].sort(key=lambda row: (row['payment_date'] or '', row['key']))
    return {'today': today.isoformat(), 'base_currency': reader.base_currency, 'reads': compact(normalized)}


def _layout(value, level):
    """Return the JSON text of ``value``: sorted keys, and one line for each container that fits ``FILE_WIDTH``."""
    text = json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False)
    if not isinstance(value, (dict, list)) or not value or level + len(text) <= FILE_WIDTH:
        return text
    pad = ' ' * (level + 1)
    if isinstance(value, dict):
        lines = [f'{pad}{json.dumps(key, ensure_ascii=False)}:{_layout(value[key], level + 1)}' for key in sorted(value)]
        return '{\n' + ',\n'.join(lines) + '\n' + ' ' * level + '}'
    lines = [pad + _layout(item, level + 1) for item in value]
    return '[\n' + ',\n'.join(lines) + '\n' + ' ' * level + ']'


def dumps(value):
    return _layout(value, 0) + '\n'


class ReaderSnapshot:
    """Compare the owners of a test class with their part of the snapshot file."""

    def owners(self):
        raise NotImplementedError

    def test_reads_match_snapshot(self):
        actual = {name: snapshot_of(user, self.TODAY) for name, user in self.owners().items()}
        if os.environ.get(UPDATE_VARIABLE) == '1':
            stored = json.loads(SNAPSHOT_PATH.read_text()) if SNAPSHOT_PATH.exists() else {}
            stored.update(actual)
            SNAPSHOT_PATH.parent.mkdir(exist_ok=True)
            SNAPSHOT_PATH.write_text(dumps(stored))
            self.skipTest(f'{UPDATE_VARIABLE}=1: wrote {", ".join(sorted(actual))} to {SNAPSHOT_PATH.name}.')
        if not SNAPSHOT_PATH.exists():
            self.fail(f'{SNAPSHOT_PATH} is missing. Run this test once with {UPDATE_VARIABLE}=1.')
        stored = json.loads(SNAPSHOT_PATH.read_text())
        for name, value in actual.items():
            with self.subTest(owner=name):
                expected = stored.get(name)
                # The JSON round trip gives the stored types (lists, not tuples).
                value = json.loads(dumps(value))
                if value != expected:
                    lines = [line[:LINE_WIDTH] for line in _difference(expected, value)]
                    self.fail(f'The reads of {name} differ from {SNAPSHOT_PATH.name}. If the change is intended, '
                              f'review it and run this test with {UPDATE_VARIABLE}=1.\n' + '\n'.join(lines[:40]))


def _difference(expected, actual, path=''):
    """Yield one line for each differing leaf, as ``path: expected -> actual``."""
    if isinstance(expected, dict) and isinstance(actual, dict):
        for key in sorted(set(expected) | set(actual)):
            if key not in actual or key not in expected:
                yield f'{path}/{key}: {"missing" if key not in actual else "added"}'
            else:
                yield from _difference(expected[key], actual[key], f'{path}/{key}')
    elif isinstance(expected, list) and isinstance(actual, list) and len(expected) == len(actual):
        for index, (left, right) in enumerate(zip(expected, actual)):
            yield from _difference(left, right, f'{path}[{index}]')
    elif expected != actual:
        yield f'{path}: {json.dumps(expected)} -> {json.dumps(actual)}'


class DemoReaderSnapshotTests(ReaderSnapshot, ClockMixin, TestCase):
    TODAY = DEMO_AS_OF

    @classmethod
    def setUpTestData(cls):
        cls.demo = seed_demo()

    def owners(self):
        return {'demo': self.demo}


class BenchmarkReaderSnapshotTests(ReaderSnapshot, ClockMixin, TestCase):
    TODAY = MATRIX_TODAY

    @classmethod
    def setUpTestData(cls):
        users = get_user_model().objects
        cls.due_28 = users.create_user('snapshot-benchmark-28')
        seed_benchmark(cls.due_28, 60, cls.TODAY)
        cls.due_5 = users.create_user('snapshot-benchmark-5')
        card = seed_benchmark(cls.due_5, 60, cls.TODAY, due_day=5)['card']
        category = Category.objects.create(user=cls.due_5, name='Recent card purchases', transaction_type='EXPENSE')
        for title, amount, when, installments in RECENT_CARD_PURCHASES:
            Transaction.objects.create(user=cls.due_5, title=title, amount=Decimal(amount),
                                       transaction_type='EXPENSE', category=category,
                                       payment_channel='CREDIT_CARD', credit_card=card, date=when,
                                       installments=installments)
        sync_user_ledger(cls.due_5)

    def owners(self):
        return {'benchmark_due_28': self.due_28, 'benchmark_due_5': self.due_5}

    def test_card_amounts_move_with_the_basis(self):
        reader = FinanceReader(self.due_5)
        found = {
            basis.value: {f'{month:%Y-%m}': str(reader.spending(Period((month,)), basis).total.amount)
                          for month in months_from(date(2026, 8, 1), 7)}
            for basis in Basis
        }
        self.assertEqual(found, DUE_5_MONTHLY_TOTALS)
