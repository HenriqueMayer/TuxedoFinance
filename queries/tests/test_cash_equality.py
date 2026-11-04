# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Equality of the cash and obligation reads with the current readers.

Each read of ``FinanceReader`` below must give the same values as the
function that it replaces, down to the Decimal string and the row order
(design 2.1, section 5.3). The fixtures are the demo profile, the
reporting benchmark at N=60 (with a card due in the next month) and the R1
matrix (``transactions.tests.test_schedule_characterization``).

Package 2.2 made Home and Analytics read through ``FinanceReader``. A
comparison with their functions then compared a read with an adapter over
the same read, so package 2.4 removed those comparisons. The reader snapshot
(``test_reader_snapshot``) and the R1 characterization keep pinning their
values. The availability check compares ``availability`` with the dict of
``get_planning_availability``, which package 2.4 moved into
``queries.availability``: it checks how the typed result maps that dict.
"""
from datetime import date

from django.contrib.auth import get_user_model
from django.db import connection
from django.test import RequestFactory, TestCase
from django.test.utils import CaptureQueriesContext
from django.utils.translation import gettext as _

from banking.models import CardInvoice
from banking.services import ConversionContext
from banking.views.invoices import InvoiceListView
from dashboard.services import add_months
from queries.availability import get_planning_availability
from queries.reader import FinanceReader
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
from queries.types import Basis
from queries.valuation import month_end
from sandbox.planning import commitment_snapshot
from transactions.models import Transaction
from transactions.tests.test_schedule_characterization import COMMITMENT_START


def text(value):
    """Return ``str()`` of a Decimal or of a Money amount, or None."""
    if value is None:
        return None
    return str(getattr(value, 'amount', value))


def month_of(value, offset=0):
    year, month = add_months(value.year, value.month, offset)
    return date(year, month, 1)


class CashEqualityChecks:
    """The equality checks; each fixture class sets ``user``, ``TODAY`` and the dates."""

    COMMITMENT_START = None

    def reader(self):
        return FinanceReader(self.user)

    # Availability.

    def test_availability_equals_the_planning_availability(self):
        reader = self.reader()
        actual = reader.availability()
        conversion = ConversionContext(self.user, base_currency=reader.base_currency)
        expected = get_planning_availability(self.user, self.TODAY, conversion=conversion)
        self.assertEqual(actual.as_of, self.TODAY)
        self.assertEqual(
            [(row.account_id, row.currency, row.planning_enabled, text(row.balance), text(row.reserved),
              text(row.available), text(row.shortfall), text(row.balance_value), text(row.reserved_value),
              text(row.available_value), text(row.shortfall_value)) for row in actual.accounts],
            [(row['account'].pk, row['currency'], row['account'].planning_enabled, text(row['balance']),
              text(row['reserved']), text(row['available']), text(row['shortfall']), text(row['converted_balance']),
              text(row['converted_reserved']), text(row['converted_available']), text(row['converted_shortfall']))
             for row in expected['account_rows']],
        )
        self.assertEqual(
            [(row.product_id, row.asset_id, row.currency, row.planning_enabled, text(row.balance), text(row.reserved),
              text(row.available), text(row.shortfall), text(row.balance_value), text(row.reserved_value),
              text(row.available_value), text(row.shortfall_value)) for row in actual.cash_pots],
            [(row['product'].pk, row['asset'].pk, row['currency'], row['planning_enabled'], text(row['balance']),
              text(row['reserved']), text(row['available']), text(row['shortfall']), text(row['base_balance']),
              text(row['base_reserved']), text(row['base_available']), text(row['base_shortfall']))
             for row in expected['cash_pots']],
        )
        for field in ('bank_total', 'pot_total', 'reserved_total', 'reserve_shortfall', 'available_total'):
            with self.subTest(field=field):
                self.assertEqual(text(getattr(actual, field)), text(expected[field]))
        self.assertEqual(list(actual.completeness.missing_currencies), expected['missing_currencies'])
        # A4: the legacy total is the bank part plus the redeemable cash pots.
        self.assertEqual(text(actual.available_total), text(actual.available_bank + actual.redeemable_pots))

    # Invoices.

    def test_all_invoices_have_the_order_of_the_invoice_list(self):
        view = InvoiceListView()
        request = RequestFactory().get('/')
        request.user = self.user
        view.setup(request)
        expected = list(view.get_queryset())
        actual = self.reader().invoices(open_only=False)
        self.assertTrue(actual.rows)
        self.assertEqual([row.invoice_id for row in actual.rows], [invoice.pk for invoice in expected])
        self.assertEqual(
            [(row.status, row.manual_settlement, text(row.paid), text(row.remaining)) for row in actual.rows],
            [(invoice.status, invoice.manual_settlement, text(invoice.confirmed_amount), text(invoice.remaining_amount))
             for invoice in expected],
        )

    # Commitments.

    def test_commitments_equal_the_snapshot_rows(self):
        reader = self.reader()
        start = self.COMMITMENT_START
        for basis, month_basis in ((Basis.PAYMENT, 'payment_date'), (Basis.STATEMENT, 'reference_month')):
            with self.subTest(basis=basis):
                actual = reader.commitments(start, basis=basis)
                expected = commitment_snapshot(self.user, start, month_basis=month_basis)['rows']
                self.assertEqual([self.commitment(row) for row in actual.rows],
                                 [self.snapshot_row(row) for row in expected])
                self.assertGreater(len(actual.rows), 0)

    def commitment(self, row):
        if row.key.startswith('points:'):
            label = _('Points purchase: %(name)s') % {'name': row.label}
        elif row.key.startswith('iof:'):
            self.assertIsNone(row.label)
            label = _('Redemption IOF')
        else:
            label = str(row.label)
        installment = '' if row.installment is None else '%d/%d' % row.installment
        return (row.key, row.kind, label, row.native.currency, text(row.native), text(row.value),
                row.payment_date.isoformat(), f'{row.reference_month:%Y-%m}', str(row.instrument), installment)

    def snapshot_row(self, row):
        return (row['key'], row['kind'], row['label'], row['currency'], row['native_amount'], row['amount'],
                row['payment_date'], row['reference_month'], row['instrument'], row['installment'])

    def test_cash_reads_are_select_only(self):
        reader = self.reader()
        with read_only():
            reader.balances(projected=True)
            reader.balances(month_end(month_of(self.TODAY, 3)), projected=True)
            reader.availability()
            reader.invoices()
            reader.invoices(open_only=False)
            reader.card_debt()
            reader.commitments()
            reader.commitments(basis=Basis.STATEMENT)
            reader.forecast()
            reader.forecast(12, basis=Basis.STATEMENT)


class DemoCashEqualityTests(CashEqualityChecks, ClockMixin, TestCase):
    """The demo profile: BRL, USD and EUR accounts, a manual card, reserves, redemptions and cash pots."""

    TODAY = DEMO_AS_OF
    COMMITMENT_START = DEMO_AS_OF.replace(day=1)

    @classmethod
    def setUpTestData(cls):
        cls.user = seed_demo()
        assert_no_ties(cls.user)

    def test_the_fixture_has_the_cases_of_the_checks(self):
        reader = self.reader()
        self.assertEqual({account.currency for account in reader.sources.accounts}, {'BRL', 'USD', 'EUR'})
        self.assertTrue(any(invoice.manual_settlement for invoice in reader.sources.invoices))
        self.assertTrue(reader.availability().cash_pots)
        self.assertTrue(any(row.obligations for row in reader.balances(month_end(month_of(self.TODAY, 1)),
                                                                       projected=True).accounts))


class BenchmarkCashEqualityTests(CashEqualityChecks, ClockMixin, TestCase):
    """The reporting benchmark at N=60, with a card due on the 5th of the next month."""

    TODAY = MATRIX_TODAY
    COMMITMENT_START = MATRIX_TODAY.replace(day=1)

    @classmethod
    def setUpTestData(cls):
        cls.user = get_user_model().objects.create_user('cash-benchmark')
        seed_benchmark(cls.user, 60, cls.TODAY, due_day=5)
        cls.large = get_user_model().objects.create_user('cash-benchmark-240')
        seed_benchmark(cls.large, 240, cls.TODAY, due_day=5)
        assert_no_ties(cls.user)

    def count(self, call, user=None):
        reader = FinanceReader(user or self.user, base_currency='BRL')
        with CaptureQueriesContext(connection) as queries:
            call(reader)
        return len(queries.captured_queries)

    def test_query_budgets(self):
        """The SQL budgets of a fresh reader with ``base_currency`` given (design 3.3).

        The fixture is BRL, so no conversion reads a rate. The loads are:

        - ``balances``: accounts, the daily movement totals and the movement
          owner check (3). A projected read on or after today adds the check
          of the payments of manual invoices (1) and the manual obligations
          (1: no manual invoice, so no payment prefetch and no credit check).
          The payment check is the reason for 5 instead of the 4 of design
          3.3: a check of the returned obligations alone would miss a payment
          of another user that settles a whole invoice.
        - ``availability``: the movement owner check (1, Q13; shared with
          ``balances``), then ``get_planning_availability``: the reserves (2), the
          balances (2), the position settings (1) and the cash positions (2).
          The check is the reason for 8 instead of 7.
        - ``invoices``: accounts, credit cards, invoices, payments (4).
        - ``card_debt``: accounts, debit cards, credit cards, categories,
          transactions, invoice credits, points purchases, invoices and
          payments (9).
        - ``commitments``: the eight loads of ``spending``: accounts, debit
          cards, credit cards, categories, transactions, invoice credits,
          points purchases and IOF (8).
        - ``forecast(6)``: the spending loads (8), investment legs (1),
          balances (2 after the accounts), the payment check (1) and
          obligations (1): 13.
        - The Home-equivalent sequence on one reader: the spending loads (8),
          splits (1), balances (2), the payment check (1), obligations (1),
          investment legs (1), invoices and payments (2) and availability (7,
          because ``balances`` already ran the movement owner check): 23.
        """
        from queries.types import Breakdown, Period

        month = Period.month(self.TODAY.year, self.TODAY.month)

        def home(reader):
            reader.spending(month, Basis.STATEMENT)
            reader.spending(month, Basis.STATEMENT, through=self.TODAY)
            reader.spending(month, Basis.STATEMENT, Breakdown.CATEGORY, through=self.TODAY)
            reader.income(month)
            reader.balances()
            reader.forecast(6, basis=Basis.STATEMENT)
            reader.invoices()
            reader.availability()

        budgets = {
            'balances': (lambda reader: reader.balances(), 3),
            # 6 since R4 (package 3.1): one EXISTS query for sources that require
            # confirmation, because the transactions are not loaded yet.
            'projected balances': (lambda reader: reader.balances(month_end(month_of(self.TODAY, 2)), projected=True), 6),
            'availability': (lambda reader: reader.availability(), 8),
            'invoices': (lambda reader: reader.invoices(), 4),
            'all invoices': (lambda reader: reader.invoices(open_only=False), 4),
            'card debt': (lambda reader: reader.card_debt(), 9),
            'commitments': (lambda reader: reader.commitments(), 8),
            'statement commitments': (lambda reader: reader.commitments(basis=Basis.STATEMENT), 8),
            'forecast': (lambda reader: reader.forecast(6), 13),
            'statement forecast': (lambda reader: reader.forecast(12, basis=Basis.STATEMENT), 13),
            'home': (home, 23),
        }
        for name, (call, budget) in budgets.items():
            with self.subTest(read=name):
                self.assertEqual(self.count(call), budget)
                # The budget does not grow with the number of transactions.
                self.assertEqual(self.count(call, self.large), budget)

    def test_a_second_read_loads_nothing_again(self):
        reader = FinanceReader(self.user, base_currency='BRL')
        reader.balances(projected=True)
        reader.forecast(6)
        reader.card_debt()
        reader.invoices()
        reader.commitments()
        first = reader.availability()
        with self.assertNumQueries(0):
            # The reader keeps the availability of each date.
            self.assertIs(reader.availability(), first)
            self.assertIs(reader.availability(self.TODAY), first)
            for step in range(-3, 9):
                reader.balances(month_end(month_of(self.TODAY, step)), projected=True)
                reader.balances(month_end(month_of(self.TODAY, step)))
            reader.forecast(6)
            reader.forecast(12, start=month_of(self.TODAY, -5), basis=Basis.STATEMENT)
            reader.card_debt(date(2026, 1, 31))
            reader.invoices(open_only=False)
            reader.commitments(month_of(self.TODAY, -1), basis=Basis.STATEMENT)


class MatrixCashEqualityTests(CashEqualityChecks, ClockMixin, TestCase):
    """The R1 matrix: USD with direct rates, a manual card, a card due in the next month and a second owner."""

    TODAY = MATRIX_TODAY
    COMMITMENT_START = COMMITMENT_START

    @classmethod
    def setUpTestData(cls):
        cls.matrix = build_matrix()
        cls.user = cls.matrix.owner
        cls.other = get_user_model().objects.get(username='schedule-other')
        assert_no_ties(cls.user)

    def test_a_clean_second_owner_never_reaches_the_main_owner(self):
        main = self.reader()
        other = FinanceReader(self.other)
        own = {
            'accounts': set(main.sources.account_ids),
            'cards': set(main.sources.credit_cards),
            'invoices': {invoice.pk for invoice in main.sources.invoices},
        }
        balances = other.balances(projected=True)
        self.assertTrue(balances.accounts)
        self.assertFalse({row.account_id for row in balances.accounts} & own['accounts'])
        self.assertEqual({row.account_id for row in balances.accounts},
                         set(self.other.bank_accounts.values_list('pk', flat=True)))
        invoices = other.invoices(open_only=False)
        self.assertEqual({row.invoice_id for row in invoices.rows},
                         set(CardInvoice.objects.filter(user=self.other).values_list('pk', flat=True)))
        self.assertFalse({row.invoice_id for row in invoices.rows} & own['invoices'])
        self.assertFalse({row.card_id for row in other.card_debt().rows} & own['cards'])
        commitments = other.commitments(COMMITMENT_START, basis=Basis.STATEMENT)
        self.assertTrue(commitments.rows)
        self.assertEqual({row.key.split(':')[0] for row in commitments.rows}, {'transaction'})
        self.assertLessEqual({int(row.key.split(':')[1]) for row in commitments.rows},
                             set(Transaction.objects.filter(user=self.other).values_list('pk', flat=True)))
        forecast = other.forecast(6, basis=Basis.STATEMENT)
        main_forecast = main.forecast(6, basis=Basis.STATEMENT)
        for month, main_month in zip(forecast.months, main_forecast.months):
            self.assertEqual(month.closing, other.balances(month_end(month.month), projected=True).total)
            self.assertNotEqual(month.spending, main_month.spending)
