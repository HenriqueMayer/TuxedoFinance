# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Spending reads against independent calculations (docs/apps/queries.md#methods).

Package 2.1 compared each statement-basis read with its separate copy in
``dashboard.services``. Package 2.2 made the dashboard functions adapters
over ``FinanceReader``, so those comparisons were replaced by the reader
snapshot (``queries/tests/test_reader_snapshot.py``), recorded before the
copies were deleted. This module keeps the comparisons with code that does
not read through ``queries``:

- the stored results of ``planning.services.budget_progress`` (removed in
  package 4.5) on the English demo profile and on the R1 matrix of
  ``transactions.tests.test_schedule_characterization``
  (``queries/tests/data/budget_progress_reference.json``, captured before the
  removal);
- in-test summations that show the order of sums with inverse exchange rates;
- the SQL budget of each read and the month cache of ``ReportSources``.

"Exact" means equal ``str()`` of every Decimal, so the value and the
exponent agree, and equal row order.
"""
from datetime import date
from decimal import Decimal
import json
from pathlib import Path
from unittest import mock

from django.contrib.auth import get_user_model
from django.test import TestCase

from banking.models import Bank, BankAccount, ExchangeRate
from banking.services import ConversionContext
from categories.models import Category
from queries.reader import FinanceReader
from queries.spending import instrument_activity, month_flows
from queries.tests.fixtures import (
    ClockMixin,
    DEMO_AS_OF,
    MATRIX_TODAY,
    assert_no_ties,
    build_matrix,
    read_only,
    seed_benchmark,
    seed_demo,
)
from queries.types import Basis, Breakdown, Period
from queries.valuation import month_end
from transactions import schedule
from transactions.models import Transaction, TransactionSplit


D = Decimal
ZERO = D('0.00')
CENT = D('0.01')
STATEMENT, PAYMENT = Basis.STATEMENT, Basis.PAYMENT
CATEGORY, INSTRUMENT, RECURRENCE = Breakdown.CATEGORY, Breakdown.INSTRUMENT, Breakdown.RECURRENCE


def first_day(year, month):
    return date(year, month, 1)


def text(money):
    return str(money.amount)


def in_order(values):
    total = ZERO
    for value in values:
        total += value
    return total


def instrument_rows(rows):
    return [(row.key, str(row.label), text(row.total)) for row in rows]


REFERENCE_PATH = Path(__file__).resolve().parent / 'data' / 'budget_progress_reference.json'


class BudgetCrossCheck:
    """The stored ``budget_progress`` results as a statement-basis cross-check (design 2.1, section 5.3).

    ``budget_progress`` read the reference month and the economic date, as
    the statement basis does. It converted with ``amount × rate(1)`` at the
    earlier of the month end and ``as_of``, added in its own order and
    rounded at the end. So it equals the rows of the budget's category
    family, rounded to cents, only for a budget in the base currency (BRL
    here). The reference file holds, for each month and limit
    (``category:currency``), its ``actual``, ``forecast`` and category family.

    ``BUDGET_MONTHS`` are months up to the current month. A month of
    ``FUTURE_BUDGET_MONTHS`` compares only ``forecast``: there ``actual`` is
    0 by rule, while the statement basis realizes a purchase made before
    today in a later statement.
    """

    FUTURE_BUDGET_MONTHS = ()
    REFERENCE = None

    def test_budget_progress_cross_check(self):
        user, reader, today = self.user, FinanceReader(self.user), self.TODAY
        self.assertEqual(reader.base_currency, 'BRL')
        reference = json.loads(REFERENCE_PATH.read_text(encoding='utf-8'))[self.REFERENCE]
        ids = dict(Category.objects.filter(user=user).values_list('name', 'pk'))
        checked = 0

        def family_total(spent, family):
            return str(sum((row.total.amount for row in spent.rows if row.ref_id in family), ZERO).quantize(CENT))

        for month in (*self.BUDGET_MONTHS, *self.FUTURE_BUDGET_MONTHS):
            future = month in self.FUTURE_BUDGET_MONTHS
            with self.subTest(month=month):
                period = Period((month,))
                with read_only():
                    actual = reader.spending(period, STATEMENT, CATEGORY, through=today)
                    forecast = reader.spending(period, STATEMENT, CATEGORY)
                rows = reference[f'{month:%Y-%m}']
                self.assertTrue(rows)
                for key, row in rows.items():
                    if not key.endswith(f':{reader.base_currency}'):
                        continue
                    family = {ids[name] for name in row['categories']}
                    self.assertEqual(family_total(forecast, family), row['forecast'])
                    if future:
                        self.assertEqual(row['actual'], '0.00')
                    else:
                        self.assertEqual(family_total(actual, family), row['actual'])
                    checked += 1
        self.assertGreater(checked, 0)


class DemoBudgetCrossCheckTests(BudgetCrossCheck, ClockMixin, TestCase):
    TODAY = DEMO_AS_OF
    REFERENCE = 'demo'
    BUDGET_MONTHS = (date(2026, 8, 1), date(2026, 9, 1))

    @classmethod
    def setUpTestData(cls):
        cls.user = seed_demo()
        assert_no_ties(cls.user)


class MatrixBudgetCrossCheckTests(BudgetCrossCheck, ClockMixin, TestCase):
    """The R1 matrix: every month of its window, which holds SUMMARY_MONTHS and REPORT_MONTHS."""

    TODAY = MATRIX_TODAY
    REFERENCE = 'matrix'
    MONTHS = Period.window(date(2026, 1, 1), 15).months
    # BUDGET_MONTHS of the matrix: 2026-10 and 2026-11 are past and current, 2026-12 is future.
    BUDGET_MONTHS = (date(2026, 10, 1), date(2026, 11, 1))
    FUTURE_BUDGET_MONTHS = (date(2026, 12, 1),)

    @classmethod
    def setUpTestData(cls):
        cls.user = build_matrix().owner
        # The second owner of build_matrix: a bank, an account, a card and two transactions.
        cls.other = get_user_model().objects.get(username='schedule-other')
        assert_no_ties(cls.user)

    def test_a_second_owner_reads_only_its_own_rows(self):
        """The second owner of the matrix never reaches the rows, ids or totals of the main owner."""
        main = FinanceReader(self.user)
        other = FinanceReader(self.other)
        for reader in (main, other):
            ids = {item.pk for item in reader.sources.transactions}
            self.assertEqual(ids, set(Transaction.objects.filter(user=reader.user).values_list('pk', flat=True)))
        main_keys = {row.key for row in main.spending(Period(self.MONTHS), STATEMENT, INSTRUMENT).rows}
        other_read = other.spending(Period(self.MONTHS), STATEMENT, INSTRUMENT)
        self.assertTrue(other_read.rows)
        self.assertFalse(main_keys & {row.key for row in other_read.rows})


class InverseRateSumOrderTests(ClockMixin, TestCase):
    """Sum order with inverse exchange rates (the cases of dashboard/tests/test_occurrence_readers.py).

    A BRL → USD rate converts USD amounts by division, so a converted value
    can have 28 significant digits, and the Decimal context then rounds each
    sum. Each case first shows that another order changes the result, then
    that the read adds in the order of the old dashboard reader, as an
    in-test summation gives it.
    """

    TODAY = date(2025, 6, 15)

    @classmethod
    def setUpTestData(cls):
        cls.user = get_user_model().objects.create_user('inverse-rates')
        bank = Bank.objects.create(user=cls.user, name='Bank')
        cls.account = BankAccount.objects.create(user=cls.user, bank=bank, name='Cash', currency='BRL',
                                                 opening_balance=D('1000.00'))
        cls.dollar = BankAccount.objects.create(user=cls.user, bank=bank, name='Dollar', currency='USD',
                                                opening_balance=D('0.00'))
        cls.category = Category.objects.create(user=cls.user, name='Spending', transaction_type='EXPENSE')
        cls.other = Category.objects.create(user=cls.user, name='Other spending', transaction_type='EXPENSE')

    def transaction(self, **values):
        fields = {
            'user': self.user, 'title': 'Source', 'amount': D('10.00'), 'transaction_type': 'EXPENSE',
            'category': self.category, 'payment_channel': 'ACCOUNT', 'bank_account': self.dollar,
            'date': date(2025, 1, 10),
        }
        fields.update(values)
        return Transaction.objects.create(**fields)

    def rate(self, effective_date, rate):
        ExchangeRate.objects.create(user=self.user, from_currency='BRL', to_currency='USD', rate=D(rate),
                                    effective_date=effective_date)

    def reader(self):
        return FinanceReader(self.user, base_currency='BRL')

    def test_monthly_totals_add_sources_in_list_order(self):
        self.rate(date(2025, 1, 1), '0.13')
        for day, amount in ((10, '155.55'), (11, '650.37'), (12, '998.40')):
            self.transaction(amount=D(amount), date=date(2025, 1, day))
        reader = self.reader()
        conversion = ConversionContext(self.user)
        # List order: the latest date first.
        values = [conversion.convert(item.amount, 'USD', as_of=date(2025, 1, 31)) for item in reader.sources.transactions]
        self.assertNotEqual(in_order(values), in_order(reversed(values)))
        expected = in_order(values)
        self.assertEqual(text(reader.spending(Period.month(2025, 1), STATEMENT).total), str(expected))
        self.assertEqual(text(month_flows(reader, date(2025, 1, 1), STATEMENT).expenses), str(expected))

    def test_instrument_rows_total_adds_instruments_in_the_order_of_their_first_item(self):
        # The instrument totals are added in the order in which list order
        # (latest date first) first reaches each instrument, not in ranked order.
        self.rate(date(2025, 1, 1), '0.13')
        accounts = [self.dollar] + [
            BankAccount.objects.create(user=self.user, bank=self.dollar.bank, name=name, currency='USD',
                                       opening_balance=D('0.00'))
            for name in ('Dollar two', 'Dollar three')
        ]
        amounts = ('155.55', '650.37', '998.40')
        for account, day, amount in zip(accounts, (12, 11, 10), amounts, strict=True):
            self.transaction(amount=D(amount), date=date(2025, 1, day), bank_account=account)
        conversion = ConversionContext(self.user)
        values = [conversion.convert(D(amount), 'USD', as_of=date(2025, 1, 31)) for amount in amounts]
        self.assertNotEqual(in_order(values), in_order(sorted(values, reverse=True)))
        ranked = sorted(zip(accounts, values), key=lambda pair: pair[1], reverse=True)
        # A row starts at 0.00, so its total has at least two decimal places.
        expected_rows = [(f'account:{account.pk}', f'Bank > {account.name}', str(ZERO + value))
                         for account, value in ranked]
        reader = self.reader()
        for basis in (STATEMENT, PAYMENT):
            with self.subTest(basis=basis):
                spent = reader.spending(Period.month(2025, 1), basis, INSTRUMENT)
                self.assertEqual(text(spent.rows_total), str(in_order(values)))
                self.assertEqual(instrument_rows(spent.rows), expected_rows)

    def test_window_reads_add_the_months_of_a_source_in_period_order(self):
        for effective_date, rate in ((date(2025, 1, 1), '0.23'), (date(2025, 2, 1), '0.13'),
                                     (date(2025, 3, 1), '0.11')):
            self.rate(effective_date, rate)
        self.transaction(amount=D('692.57'), is_fixed=True)
        conversion = ConversionContext(self.user)
        window = [(2025, 1), (2025, 2), (2025, 3)]
        values = [conversion.convert(D('692.57'), 'USD', as_of=month_end(first_day(*target))) for target in window]
        self.assertNotEqual(in_order(values), in_order(reversed(values)))
        reader = self.reader()
        for targets, ordered in ((window, values), (window[::-1], values[::-1])):
            period = Period(tuple(first_day(*target) for target in targets))
            spent = reader.spending(period, STATEMENT, INSTRUMENT)
            activity = instrument_activity(reader, period, STATEMENT)
            for total in (spent.sources_total, spent.total, spent.rows[0].total, activity.expenses,
                          activity.rows[0].expenses):
                self.assertEqual(text(total), str(in_order(ordered)))

    def test_rolling_reads_start_with_the_current_month(self):
        # Period.trailing keeps the order of the rolling-year reads: the current
        # month first. Period.window adds the same months in ascending order.
        for effective_date, rate in ((date(2025, 1, 1), '0.23'), (date(2025, 2, 1), '0.13'),
                                     (date(2025, 3, 1), '0.11'), (date(2025, 4, 1), '0.07'),
                                     (date(2025, 5, 1), '0.17')):
            self.rate(effective_date, rate)
        self.transaction(amount=D('692.57'), is_fixed=True)
        reader = self.reader()
        trailing = reader.spending(Period.trailing(date(2025, 6, 1), 6), STATEMENT, INSTRUMENT)
        ascending = reader.spending(Period.window(date(2025, 1, 1), 6), STATEMENT, INSTRUMENT)
        self.assertNotEqual(text(trailing.total), text(ascending.total))
        # The months of one source are added in period order: the current month first.
        expected = in_order(reader.spending(Period((month,)), STATEMENT).total.amount for month in trailing.period.months)
        self.assertEqual(text(trailing.rows_total), str(expected))
        self.assertEqual([text(row.total) for row in trailing.rows], [str(expected)])
        spent = reader.spending(Period.trailing(date(2025, 6, 1), 6), STATEMENT, RECURRENCE)
        self.assertEqual(text(spent.rows_total), str(expected))
        self.assertEqual([text(row.total) for row in spent.rows], ['0.00', str(expected), '0.00'])

    def test_category_values_add_up_to_the_converted_occurrence(self):
        self.rate(date(2025, 1, 1), '0.17')
        item = self.transaction(amount=D('458.25'))
        TransactionSplit.objects.create(transaction=item, category=self.category, amount=D('426.60'))
        TransactionSplit.objects.create(transaction=item, category=self.other, amount=D('31.65'))
        conversion = ConversionContext(self.user)
        parts = [conversion.convert(D(amount), 'USD', as_of=date(2025, 1, 31)) for amount in ('426.60', '31.65')]
        reader = self.reader()
        spent = reader.spending(Period.month(2025, 1), STATEMENT, CATEGORY)
        # The converted parts do not add up to the converted total; the last
        # category receives the residual.
        self.assertNotEqual(in_order(parts), spent.total.amount)
        self.assertEqual([row.ref_id for row in spent.rows], [self.category.pk, self.other.pk])
        self.assertEqual(spent.rows[0].total.amount, parts[0])
        self.assertEqual(str(in_order(row.total.amount for row in spent.rows)), text(spent.total))
        self.assertEqual(text(spent.rows_total), text(spent.total))

    def test_split_category_values_use_the_rate_date_of_the_economic_date(self):
        # In the current month, a full read converts an occurrence after today
        # at the month-end rate: 1 USD = 10 BRL on 30 June, not 5 BRL on today.
        self.rate(date(2025, 6, 1), '0.20')
        self.rate(date(2025, 6, 20), '0.10')
        item = self.transaction(amount=D('100.00'), date=date(2025, 6, 25))
        TransactionSplit.objects.create(transaction=item, category=self.category, amount=D('60.00'))
        TransactionSplit.objects.create(transaction=item, category=self.other, amount=D('40.00'))
        spent = self.reader().spending(Period.month(2025, 6), STATEMENT, CATEGORY)
        self.assertEqual([(row.ref_id, row.total.amount) for row in spent.rows],
                         [(self.category.pk, D('600')), (self.other.pk, D('400'))])
        self.assertEqual(spent.completeness.missing_currencies, ())


# Each read and its SQL budget on a fresh reader with a given base currency.
# The loads (design 2.1, section 3.3):
# - report items: accounts, debit cards, credit cards, categories,
#   transactions and invoice credits, one query each (6);
# - bank costs: points purchases and reward IOF, one query each (2);
# - category rows: the split rows, one query (1).
# The benchmark is in BRL, so no exchange rate is read.
BENCHMARK_MONTH = Period.month(2026, 11)
BENCHMARK_YEAR = Period.window(date(2026, 1, 1), 12)
READ_BUDGETS = (
    ('spending', lambda reader: reader.spending(BENCHMARK_MONTH, STATEMENT), 8),
    ('spending, payment basis', lambda reader: reader.spending(BENCHMARK_MONTH, PAYMENT), 8),
    ('spending over twelve months', lambda reader: reader.spending(BENCHMARK_YEAR, PAYMENT), 8),
    ('spending by instrument', lambda reader: reader.spending(BENCHMARK_MONTH, STATEMENT, INSTRUMENT), 8),
    ('spending by recurrence', lambda reader: reader.spending(BENCHMARK_MONTH, PAYMENT, RECURRENCE), 8),
    ('spending by category', lambda reader: reader.spending(BENCHMARK_MONTH, STATEMENT, CATEGORY), 9),
    ('spending by category, payment basis', lambda reader: reader.spending(BENCHMARK_YEAR, PAYMENT, CATEGORY), 9),
    ('income', lambda reader: reader.income(BENCHMARK_MONTH), 6),
    ('income by instrument', lambda reader: reader.income(BENCHMARK_YEAR, INSTRUMENT), 6),
    ('month flows', lambda reader: month_flows(reader, date(2026, 11, 1), STATEMENT), 8),
)


class QueryBudgetTests(ClockMixin, TestCase):
    """SQL budgets of the spending reads, without growth from N=60 to N=240.

    The numbers are the loading plan of the design (section 3.3), measured on
    the first run. A second call on the same reader issues no query, and a
    reader without a base currency reads the preference with one more query.
    """

    TODAY = MATRIX_TODAY

    @classmethod
    def setUpTestData(cls):
        cls.small = get_user_model().objects.create_user('budget-60')
        seed_benchmark(cls.small, 60, cls.TODAY)
        cls.large = get_user_model().objects.create_user('budget-240')
        seed_benchmark(cls.large, 240, cls.TODAY)

    def test_each_read_has_a_fixed_query_budget(self):
        for user in (self.small, self.large):
            for name, read, budget in READ_BUDGETS:
                with self.subTest(user=user.username, read=name):
                    reader = FinanceReader(user, base_currency='BRL')
                    with self.assertNumQueries(budget):
                        read(reader)
                    with self.assertNumQueries(0):
                        read(reader)

    def test_the_preference_costs_one_query(self):
        for name, read, budget in READ_BUDGETS:
            with self.subTest(read=name):
                with self.assertNumQueries(budget + 1):
                    read(FinanceReader(self.small))

    def test_one_reader_serves_all_spending_reads(self):
        # The loads of the whole spending side: 6 + 2 + 1.
        reader = FinanceReader(self.large, base_currency='BRL')
        with self.assertNumQueries(9):
            for _name, read, _budget in READ_BUDGETS:
                read(reader)


class MonthCacheTests(ClockMixin, TestCase):
    """``ReportSources`` expands each source at most once for each reference month (design 2.1, section 3.2).

    The benchmark has 60 transactions and no invoice credit, so an expansion
    of new reference months calls ``schedule.expand`` 60 times: once for each
    transaction. Only the 12 fixed sources have amounts after 2022.
    """

    TODAY = MATRIX_TODAY
    WINDOW = Period.window(date(2026, 8, 1), 6)

    @classmethod
    def setUpTestData(cls):
        cls.user = get_user_model().objects.create_user('month-cache')
        seed_benchmark(cls.user, 60, cls.TODAY, due_day=5)

    def test_reads_inside_an_expanded_window_do_not_expand_again(self):
        reader = FinanceReader(self.user, base_currency='BRL')
        with mock.patch('queries.occurrences.schedule.expand', wraps=schedule.expand) as expand:
            reader.spending(self.WINDOW, STATEMENT)
            self.assertEqual(expand.call_count, 60)
            expand.reset_mock()
            for month in self.WINDOW.months:
                period = Period((month,))
                reader.spending(period, STATEMENT)
                reader.spending(period, STATEMENT, INSTRUMENT)
                reader.spending(period, STATEMENT, RECURRENCE)
                reader.income(period)
                month_flows(reader, month, STATEMENT)
            # A payment month reads its reference month and the month before it.
            reader.spending(Period.window(date(2026, 9, 1), 5), PAYMENT)
            self.assertEqual(expand.call_count, 0)
            # August on the payment basis also needs July 2026.
            reader.spending(Period.month(2026, 8), PAYMENT)
            self.assertEqual(expand.call_count, 60)
            expand.reset_mock()
            # The first category read expands with split rows only the sources
            # that have an amount in its months.
            reader.spending(self.WINDOW, STATEMENT, CATEGORY)
            self.assertEqual(expand.call_count, 12)
            expand.reset_mock()
            reader.spending(Period.month(2026, 9), STATEMENT, CATEGORY)
            reader.spending(self.WINDOW, PAYMENT, CATEGORY)
            self.assertEqual(expand.call_count, 0)

    def test_cached_reads_equal_fresh_reads(self):
        cached = FinanceReader(self.user, base_currency='BRL')
        cached.spending(Period.window(date(2026, 7, 1), 8), PAYMENT, CATEGORY)
        for month in self.WINDOW.months:
            for basis in (STATEMENT, PAYMENT):
                for by in (None, CATEGORY, INSTRUMENT, RECURRENCE):
                    with self.subTest(month=month, basis=basis, by=by):
                        fresh = FinanceReader(self.user, base_currency='BRL')
                        self.assertEqual(cached.spending(Period((month,)), basis, by).to_json(),
                                         fresh.spending(Period((month,)), basis, by).to_json())
