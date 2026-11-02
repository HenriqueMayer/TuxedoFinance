# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The dashboard reads only through ``queries.reader.FinanceReader`` (design 2.2, sections 1.4 and 4.1).

- The deletion gate: the copies of the read rules are gone from
  ``dashboard.services``, ``dashboard.ledger_read`` does not exist, and no
  dashboard module imports the occurrence engine, the invoice-credit
  occurrences or the old ledger read.
- Each adapter equals the reader read that it presents, field by field, on
  the English demo profile and on both bases. ``rows_total`` and ``total``
  differ by the bank costs, so a mapping error between them fails here.
- Each request creates one reader, and each view gives the basis.
- ``get_ledger_snapshot`` with another forecast date reads a reader of that date.

A reader of another user is refused in ``test_reporting_efficiency.py``.
"""
import ast
from datetime import date, timedelta
from decimal import Decimal
import importlib.util
from pathlib import Path
from unittest import mock

from django.test import TestCase
from django.urls import reverse

from dashboard import services, views
from dashboard.wealth import card_debt, wealth_snapshot
from queries.forecast import investment_flows
from queries.reader import FinanceReader
from queries.spending import instrument_activity, month_flows
from queries.tests.fixtures import ClockMixin, DEMO_AS_OF, add_transaction, build_owner, seed_demo
from queries.types import Basis, Breakdown, Period
from queries.valuation import month_end
from banking.models import InvoicePayment
from transactions.services import sync_user_ledger


DASHBOARD = Path(services.__file__).resolve().parent
# The copies of the read rules that package 2.2 deleted (design 2.2, section 1.4).
DELETED = (
    '_ReportItems', '_transactions', '_report_transactions', '_ReportSources', '_report_sources', '_CreditMonth',
    '_credit_month', '_conversion_context', '_convert_or_missing', '_activity_rate_date', '_occurrence_value',
    '_occurrences_total', '_occurrence_category_values', '_monthly_totals', '_banking_expenses_for_month',
    '_investment_cash_flows', '_expenses_by_category', '_instrument', '_instrument_display',
    '_instrument_breakdown', '_categories_for_instrument', '_transaction_occurrence_date', '_month_window', '_window', '_month_end',
    '_is_expense', '_is_flow', '_EXPENSE', '_FLOWS', 'get_expenses_by_category_for_instrument',
    'get_income_by_category_for_account', 'LedgerReadContext',
)
# Modules that no dashboard module imports.
FORBIDDEN_MODULES = ('transactions.schedule', 'banking.credit_reporting', 'dashboard.ledger_read')
BASES = (Basis.PAYMENT, Basis.STATEMENT)


def imported_modules(path):
    """Return the modules that a Python file imports, including ``from x import y`` as ``x.y``."""
    found = set()
    for node in ast.walk(ast.parse(path.read_text(encoding='utf-8'))):
        if isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            found.add(node.module)
            found.update(f'{node.module}.{alias.name}' for alias in node.names)
    return found


def amount(money):
    return None if money is None else money.amount


class DeletionGateTests(TestCase):
    def test_the_deleted_names_are_gone(self):
        self.assertEqual([name for name in DELETED if hasattr(services, name)], [])
        self.assertIsNone(importlib.util.find_spec('dashboard.ledger_read'))

    def test_no_dashboard_module_imports_the_engine_or_the_old_reads(self):
        modules = sorted(DASHBOARD.glob('*.py'))
        self.assertIn(DASHBOARD / 'services.py', modules)
        for path in modules:
            with self.subTest(module=path.name):
                found = imported_modules(path)
                self.assertEqual(sorted(module for module in FORBIDDEN_MODULES if module in found), [])


class AdapterEqualityTests(ClockMixin, TestCase):
    """The adapters on the English demo profile equal the reads that they present."""

    TODAY = DEMO_AS_OF
    MONTHS = (date(2026, 7, 1), date(2026, 9, 1), date(2026, 11, 1))

    @classmethod
    def setUpTestData(cls):
        cls.user = seed_demo()

    def reader(self):
        return FinanceReader(self.user)

    def test_month_reads(self):
        reader = self.reader()
        today = reader.today
        # A month with bank costs, where total and rows_total differ.
        costly = next(month for month in Period.window(date(2025, 10, 1), 15).months
                      if reader.spending(Period((month,)), Basis.STATEMENT).bank_costs.amount)
        bank_costs = False
        for basis in BASES:
            for month in (*self.MONTHS, costly):
                with self.subTest(basis=basis, month=month):
                    summary = services.get_dashboard_summary(self.user, month.year, month.month, basis=basis,
                                                             reader=reader)
                    period = Period((month,))
                    cutoff = summary['period_cutoff']
                    full = summary['performance']['full_month']
                    flows = month_flows(reader, month, basis)
                    spent = reader.spending(period, basis)
                    bank_costs |= bool(spent.bank_costs.amount)
                    missing = set()
                    invested, withdrawn = investment_flows(reader, (month,), missing)
                    self.assertEqual([full[key] for key in ('income', 'expenses', 'investments', 'withdrawals')],
                                     [flows.income.amount, spent.total.amount, invested, withdrawn])
                    if cutoff is not None:
                        self.assertEqual(summary['performance']['through_cutoff']['expenses'],
                                         reader.spending(period, basis, through=cutoff).total.amount)
                    categories = reader.spending(period, basis, Breakdown.CATEGORY, through=cutoff)
                    self.assertEqual([(row['id'], row['name'], row['total']) for row in summary['expense_categories']],
                                     [(row.ref_id, str(row.label), row.total.amount) for row in categories.rows[:6]])
                    self.assertEqual(summary['expense_category_total'], categories.rows_total.amount)
                    forecast = reader.forecast(6, start=month, basis=basis)
                    self.assertEqual(summary['period_opening_balance'], forecast.months[0].opening.amount)
                    self.assertEqual(
                        [(row['date'], row['income'], row['expenses'], row['investments'], row['withdrawals'],
                          row['balance'], row['projected_balance']) for row in summary['outlook']],
                        [(row.month, row.income.amount, row.spending.amount, row.investments.amount,
                          row.withdrawals.amount, row.result.amount, row.closing.amount) for row in forecast.months],
                    )
                    performance = services.month_performance(reader, month.year, month.month, basis=basis)
                    analysis = services.month_analysis(reader, month.year, month.month, basis=basis)
                    self.assertEqual(performance['performance'], summary['performance'])
                    self.assertEqual(analysis['outlook'], summary['outlook'])
                    self.assertEqual(analysis['expense_categories'], summary['expense_categories'])
        self.assertTrue(bank_costs)
        self.assertEqual(today, DEMO_AS_OF)

    def test_report_reads(self):
        reader = self.reader()
        current = reader.today.replace(day=1)
        for basis in BASES:
            with self.subTest(basis=basis):
                evolution = services.get_account_evolution(self.user, basis=basis, reader=reader)
                start = evolution['months'][0]['date']
                forecast = reader.forecast(12, start=start, basis=basis)
                self.assertEqual(
                    [(row['date'], row['expenses'], row['balance'], row['closing_balance']) for row in evolution['months']],
                    [(row.month, row.spending.amount, row.result.amount, row.closing.amount) for row in forecast.months],
                )
                self.assertEqual(evolution['opening_balance'], forecast.months[0].opening.amount)
                self.assertEqual(evolution['balance_today'], reader.balances().total.amount)
                categories = reader.spending(Period.window(start, 12), basis, Breakdown.CATEGORY)
                self.assertEqual([(row['id'], row['total']) for row in evolution['expenses_by_category']],
                                 [(row.ref_id, row.total.amount) for row in categories.rows[:6]])
                self.assertEqual(services.get_account_evolution(self.user, basis=basis, reader=reader,
                                                                categories=False)['expenses_by_category'], [])

                recurrence = services.get_expenses_by_recurrence(self.user, months=12, basis=basis, reader=reader)
                spent = reader.spending(Period.trailing(current, 12), basis, Breakdown.RECURRENCE)
                # rows_total, not total: the buckets exclude the bank costs.
                self.assertEqual(recurrence['total'], spent.rows_total.amount)
                self.assertNotEqual(recurrence['total'], spent.total.amount)
                self.assertEqual([row['value'] for row in recurrence['slices']], [row.total.amount for row in spent.rows])

                activity = services.get_instrument_activity(self.user, months=12, basis=basis, reader=reader)
                found = instrument_activity(reader, Period.trailing(current, 12), basis)
                self.assertEqual((activity['expense_total'], activity['income_total'], activity['used']),
                                 (found.expenses.amount, found.income.amount, len(found.rows)))
                by_key = {row.key: row for row in found.rows}
                self.assertEqual([(row['expense_total'], row['income_total']) for row in activity['instruments']],
                                 [(by_key[row['key']].expenses.amount, by_key[row['key']].income.amount)
                                  for row in activity['instruments']])

                instruments = services.get_expenses_by_instrument(self.user, months=12, basis=basis, reader=reader)
                spent = reader.spending(Period.trailing(current, 12), basis, Breakdown.INSTRUMENT)
                self.assertEqual(instruments['total'], spent.rows_total.amount)
                self.assertEqual([(row['key'], row['total']) for row in instruments['instruments']],
                                 [(row.key, row.total.amount) for row in spent.rows[:8]])
        earned = services.get_income_by_account(self.user, months=12, reader=reader)
        income = reader.income(Period.trailing(current, 12), Breakdown.INSTRUMENT)
        self.assertEqual((earned['total'], earned['used']), (income.rows_total.amount, len(income.rows)))

    def test_live_panels_and_wealth(self):
        reader = self.reader()
        panels = services.live_panels(reader)
        balances = reader.balances()
        self.assertEqual(
            [(row['account'].pk, row['native_balance'], row['converted_balance'], row['recorded_native_balance'],
              [(item['invoice'].pk, item['native_amount']) for item in row['invoice_obligations']])
             for row in panels['account_balances']],
            [(row.account_id, row.native.amount, amount(row.value), row.recorded_native.amount,
              [(item.invoice_id, item.native.amount) for item in row.obligations]) for row in balances.accounts],
        )
        self.assertEqual(panels['current_balance'], balances.total.amount)
        invoices = reader.invoices()
        self.assertTrue(invoices.rows)
        self.assertEqual(
            [(row.pk, row.card.pk, row.due_date, row.status, row.amount, row.remaining_amount)
             for row in panels['open_invoices']],
            [(row.invoice_id, row.card_id, row.due_date, row.status, row.amount.amount, row.remaining.amount)
             for row in invoices.rows],
        )
        availability = reader.availability()
        self.assertEqual(
            {key: panels['planning_availability'][key] for key in ('available_total', 'bank_total', 'reserved_total')},
            {'available_total': availability.available_total.amount, 'bank_total': availability.bank_total.amount,
             'reserved_total': availability.reserved_total.amount},
        )
        debt = reader.card_debt()
        self.assertTrue(debt.rows)
        self.assertEqual([(row['card'].pk, None if row['invoice'] is None else row['invoice'].pk,
                           row['reference_month'], row['amount']) for row in card_debt(self.user, reader.today,
                                                                                         reader=reader)],
                         [(row.card_id, row.invoice_id, row.reference_month, row.amount.amount) for row in debt.rows])
        snapshot = wealth_snapshot(self.user, reader.today, reader=reader)
        self.assertEqual((snapshot['debt_total'], snapshot['card_credits']),
                         (debt.debt_total.amount, debt.credit_total.amount))

    def test_a_wealth_snapshot_reads_the_card_debt_once(self):
        reader = self.reader()
        expected = card_debt(self.user, reader.today, reader=reader)
        self.assertTrue(expected)
        with mock.patch.object(reader, 'card_debt', wraps=reader.card_debt) as read:
            snapshot = wealth_snapshot(self.user, reader.today, reader=reader)
        read.assert_called_once_with(reader.today)
        self.assertEqual([{key: value for key, value in row.items() if key != 'base_value'}
                          for row in snapshot['debts']], expected)


class ReaderPerRequestTests(ClockMixin, TestCase):
    TODAY = date(2026, 11, 10)

    @classmethod
    def setUpTestData(cls):
        cls.owner = owner = build_owner('one-reader-owner')
        add_transaction(owner, '100.00', date(2026, 10, 10), channel='CREDIT_CARD')
        add_transaction(owner, '30.00', date(2026, 10, 12))
        sync_user_ledger(owner.user)

    def setUp(self):
        self.client.force_login(self.owner.user)

    def requests(self):
        index, analytics = reverse('dashboard:index'), reverse('analytics:index')
        return {
            'home': (index, {}, {}),
            'analytics': (analytics, {}, {}),
            'analytics statement': (analytics, {'basis': 'statement'}, {}),
            'monthly part': (analytics, {'basis': 'statement'},
                             {'HTTP_HX_REQUEST': 'true', 'HTTP_HX_TARGET': 'finance-monthly-analysis'}),
            'reports part': (analytics, {}, {'HTTP_HX_REQUEST': 'true', 'HTTP_HX_TARGET': 'reports-charts'}),
        }

    def test_each_request_creates_one_reader(self):
        for name, (path, query, headers) in self.requests().items():
            with self.subTest(request=name):
                with mock.patch('dashboard.views.FinanceReader', wraps=FinanceReader) as created, \
                        mock.patch('dashboard.services.FinanceReader', wraps=FinanceReader) as adapter:
                    self.assertEqual(self.client.get(path, query, **headers).status_code, 200)
                self.assertEqual(created.call_count, 1)
                # No adapter creates a second reader for the request.
                self.assertEqual(adapter.call_count, 0)

    def test_the_composition_endpoint_creates_one_reader(self):
        response = self.client.get(reverse('analytics:index'))
        url = response.context['cashflow_selection']['points'][0]['details'][2]
        with mock.patch('dashboard.services.FinanceReader', wraps=FinanceReader) as created:
            self.assertEqual(self.client.get(url).status_code, 200)
        self.assertEqual(created.call_count, 1)

    def test_home_gives_the_payment_basis_and_ignores_a_basis_query(self):
        with mock.patch('dashboard.views.month_performance', wraps=services.month_performance) as read:
            response = self.client.get(reverse('dashboard:index'), {'basis': 'statement'})
        self.assertEqual(read.call_args.kwargs['basis'], Basis.PAYMENT)
        self.assertEqual(response.context['spending_basis'], 'payment')

    def test_analytics_gives_the_parsed_basis_to_every_read(self):
        names = ('month_analysis', 'get_account_evolution', 'get_instrument_activity', 'get_expenses_by_recurrence')
        for query, basis in (({}, Basis.PAYMENT), ({'basis': 'statement'}, Basis.STATEMENT)):
            with self.subTest(basis=basis):
                patches = {name: mock.patch(f'dashboard.views.{name}', wraps=getattr(views, name)) for name in names}
                started = {name: patch.start() for name, patch in patches.items()}
                try:
                    self.client.get(reverse('analytics:index'), query)
                finally:
                    for patch in patches.values():
                        patch.stop()
                for name, read in started.items():
                    self.assertEqual(read.call_args.kwargs['basis'], basis, name)


class LedgerSnapshotDateTests(ClockMixin, TestCase):
    TODAY = date(2026, 11, 10)

    def test_another_forecast_date_reads_a_reader_of_that_date(self):
        owner = build_owner('snapshot-date-owner')
        card = owner.credit_card
        card.manual_settlement_from = date(2026, 1, 1)
        card.save(update_fields=['manual_settlement_from'])
        add_transaction(owner, '80.00', date(2026, 10, 10), channel='CREDIT_CARD')
        sync_user_ledger(owner.user)
        invoice = card.invoices.get(reference_month=date(2026, 10, 1))
        # A payment after the earlier forecast date: the obligation of that date is the whole amount.
        InvoicePayment.objects.create(user=owner.user, invoice=invoice, account=owner.account,
                                      amount=Decimal('30.00'), date=date(2026, 11, 8))
        sync_user_ledger(owner.user)
        reader = FinanceReader(owner.user)
        earlier = self.TODAY - timedelta(days=5)
        end = month_end(self.TODAY)
        today_read = services.get_ledger_snapshot(owner.user, end, projected=True, reader=reader)
        earlier_read = services.get_ledger_snapshot(owner.user, end, projected=True, forecast_from=earlier,
                                                    reader=reader)
        expected = FinanceReader(owner.user, today=earlier).balances(end, projected=True)
        self.assertEqual(earlier_read['total'], expected.total.amount)
        self.assertNotEqual(earlier_read['total'], today_read['total'])
        self.assertEqual([item['native_amount'] for row in earlier_read['accounts'] for item in row['invoice_obligations']],
                         [Decimal('80.00')])
        self.assertEqual([item['native_amount'] for row in today_read['accounts'] for item in row['invoice_obligations']],
                         [Decimal('50.00')])
        (link,) = [item['invoice'] for row in today_read['accounts'] for item in row['invoice_obligations']]
        self.assertEqual((link.pk, link.due_date, str(link)), (invoice.pk, invoice.due_date, str(invoice)))
        self.assertEqual(reader.today, self.TODAY)
