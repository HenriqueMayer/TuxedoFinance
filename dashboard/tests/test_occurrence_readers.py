"""Dashboard reads that use the occurrence engine (docs/apps/dashboard.md#occurrence-readers).

Since package 2.2 the dashboard functions are adapters over
``queries.reader.FinanceReader``. The schedule characterization
(transactions/tests/test_schedule_characterization.py) records their results.
These tests cover rules that its fixture cannot show:

- Sum order. Each read adds sources in list order and months in window
  order. The characterization rates give exact sums, so its results do not
  depend on that order. An inverse exchange rate gives 28-digit values, and
  the Decimal context then rounds each sum.
- The category residual: with such values, the converted parts of a split
  do not add up to the converted occurrence, and the last category receives
  the difference.
- The rate date of split category values. The split sources of the
  characterization are in BRL, so its results do not depend on that date.
- A read window that reaches year 0.
- The engine sources that one reader keeps for the reads of a request.
- Card debt: the statement order and the event dates of legacy rows.
"""
from datetime import date
from decimal import Decimal
from unittest import mock

from django.contrib.auth import get_user_model
from django.test import TestCase

from banking.models import Bank, BankAccount, CreditCard, ExchangeRate
from banking.services import ConversionContext
from categories.models import Category
from dashboard import services
from dashboard.details import composition
from dashboard.wealth import card_debt
from queries.reader import FinanceReader
from queries.spending import month_flows
from queries.types import Basis, Breakdown, Period
from queries.valuation import month_end
from transactions.models import Transaction
from transactions.services import sync_user_ledger


ZERO = Decimal('0.00')
TODAY = date(2025, 6, 15)
STATEMENT = Basis.STATEMENT


def _in_order(values):
    total = ZERO
    for value in values:
        total += value
    return total


def _report_values(name, result):
    """Return the amounts of a report result, without objects whose repr has an address."""
    if name == 'evolution':
        return [result['months'], result['expenses_by_category'], result['missing_currencies']]
    if name == 'activity':
        return [result['instruments'], result['expense_total'], result['income_total']]
    if name == 'recurrence':
        return [[(row['tone'], row['value'], row['share']) for row in result['slices']], result['total']]
    return [result['performance'], result['outlook'], result['expense_categories'], result['missing_currencies']]


@mock.patch('django.utils.timezone.localdate', return_value=TODAY)
class OccurrenceReaderTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user('occurrence-readers')
        bank = Bank.objects.create(user=self.user, name='Bank')
        self.account = BankAccount.objects.create(user=self.user, bank=bank, name='Cash', currency='BRL',
                                                  opening_balance=Decimal('1000.00'))
        self.dollar = BankAccount.objects.create(user=self.user, bank=bank, name='Dollar', currency='USD',
                                                 opening_balance=Decimal('0.00'))
        self.category = Category.objects.create(user=self.user, name='Spending', transaction_type='EXPENSE')

    def transaction(self, **values):
        fields = {
            'user': self.user, 'title': 'Source', 'amount': Decimal('10.00'), 'transaction_type': 'EXPENSE',
            'category': self.category, 'payment_channel': 'ACCOUNT', 'bank_account': self.account,
            'date': date(2025, 1, 10),
        }
        fields.update(values)
        return Transaction(**fields)

    def rate(self, effective_date, rate):
        # A BRL to USD rate: USD amounts convert to BRL by division.
        ExchangeRate.objects.create(user=self.user, from_currency='BRL', to_currency='USD', rate=Decimal(rate),
                                    effective_date=effective_date)

    def reader(self):
        return FinanceReader(self.user)

    def test_monthly_totals_add_sources_in_list_order(self, _localdate):
        self.rate(date(2025, 1, 1), '0.13')
        for day, amount in ((10, '155.55'), (11, '650.37'), (12, '998.40')):
            self.transaction(amount=Decimal(amount), bank_account=self.dollar, date=date(2025, 1, day)).save()
        reader = self.reader()
        conversion = ConversionContext(self.user)
        values = [conversion.convert(item.amount, 'USD', as_of=date(2025, 1, 31)) for item in reader.sources.transactions]
        # The test can see a change of order only when the order changes the rounded sum.
        self.assertNotEqual(_in_order(values), _in_order(reversed(values)))
        totals = month_flows(reader, date(2025, 1, 1), STATEMENT)
        self.assertEqual(str(totals.expenses.amount), str(_in_order(values)))
        summary = services.get_dashboard_summary(self.user, 2025, 1, reader=reader)
        self.assertEqual(str(summary['performance']['full_month']['expenses']), str(_in_order(values)))

    def test_activity_adds_the_months_of_a_source_in_window_order(self, _localdate):
        for effective_date, rate in ((date(2025, 1, 1), '0.23'), (date(2025, 2, 1), '0.13'),
                                     (date(2025, 3, 1), '0.11')):
            self.rate(effective_date, rate)
        self.transaction(amount=Decimal('692.57'), bank_account=self.dollar, is_fixed=True).save()
        conversion = ConversionContext(self.user)
        window = [(2025, 1), (2025, 2), (2025, 3)]
        values = [conversion.convert(Decimal('692.57'), 'USD', as_of=month_end(date(*target, 1)))
                  for target in window]
        self.assertNotEqual(_in_order(values), _in_order(reversed(values)))
        activity = services.get_instrument_activity(self.user, window=window, conversion=conversion)
        self.assertEqual(str(activity['expense_total']), str(_in_order(values)))
        reversed_window = services.get_instrument_activity(self.user, window=window[::-1], conversion=conversion)
        self.assertEqual(str(reversed_window['expense_total']), str(_in_order(reversed(values))))

    def test_category_values_add_up_to_the_converted_occurrence(self, _localdate):
        self.rate(date(2025, 1, 1), '0.17')
        other = Category.objects.create(user=self.user, name='Other spending', transaction_type='EXPENSE')
        item = self.transaction(amount=Decimal('458.25'), bank_account=self.dollar)
        item.save()
        item.splits.create(category=self.category, amount=Decimal('426.60'))
        item.splits.create(category=other, amount=Decimal('31.65'))
        reader = self.reader()
        conversion = ConversionContext(self.user)
        parts = [conversion.convert(Decimal(amount), 'USD', as_of=date(2025, 1, 31)) for amount in ('426.60', '31.65')]
        total = month_flows(reader, date(2025, 1, 1), STATEMENT).expenses.amount
        # Each converted part is rounded to 28 digits, so the parts do not add
        # up to the converted total; the last category receives the residual.
        self.assertNotEqual(_in_order(parts), total)
        rows = reader.spending(Period.month(2025, 1), STATEMENT, Breakdown.CATEGORY).rows
        self.assertEqual([row.ref_id for row in rows], [self.category.pk, other.pk])
        self.assertEqual(rows[0].total.amount, parts[0])
        self.assertEqual(str(_in_order(row.total.amount for row in rows)), str(total))

    def test_split_category_values_convert_at_the_rate_date_of_the_economic_date(self, _localdate):
        # In the current month, a full total converts an occurrence after
        # today at the month-end rate. Each split part uses the rate date of
        # the economic date of its occurrence. The residual correction cannot
        # show a wrong rate date for a source without splits, because its only
        # category receives the converted occurrence.
        self.rate(date(2025, 6, 1), '0.20')
        self.rate(date(2025, 6, 20), '0.10')
        other = Category.objects.create(user=self.user, name='Other spending', transaction_type='EXPENSE')
        item = self.transaction(amount=Decimal('100.00'), bank_account=self.dollar, date=date(2025, 6, 25))
        item.save()
        item.splits.create(category=self.category, amount=Decimal('60.00'))
        item.splits.create(category=other, amount=Decimal('40.00'))
        reader = self.reader()
        spent = reader.spending(Period.month(2025, 6), STATEMENT, Breakdown.CATEGORY)
        # 30 June rate: 1 USD = 10 BRL. The 15 June rate (today) would give 300 and 700.
        self.assertEqual([(row.ref_id, row.total.amount) for row in spent.rows],
                         [(self.category.pk, Decimal('600')), (other.pk, Decimal('400'))])
        self.assertEqual(spent.completeness.missing_currencies, ())
        result = composition(self.user, {'scope': 'categories', 'series': 'expenses', 'period': '2025-06'},
                             reader=reader)
        self.assertEqual([(row['label'], row['cents']) for row in result['rows']],
                         [('Other spending', '40000'), ('Spending', '60000')])

    def test_a_window_that_reaches_year_zero_reads_its_other_months(self, _localdate):
        # No occurrence is before year 1. A reader window that reaches year 0
        # gives the amounts of its other months; the engine window starts in year 1.
        self.transaction(date=date(1, 1, 10), is_fixed=True).save()
        activity = services.get_instrument_activity(self.user, window=[(0, 12), (1, 1)])
        self.assertEqual(activity['expense_total'], Decimal('10.00'))
        self.assertEqual([row['expense_total'] for row in activity['instruments']], [Decimal('10.00')])

    def test_one_reader_builds_each_engine_source_once(self, _localdate):
        self.transaction(is_fixed=True).save()
        self.transaction(date=date(2025, 6, 1)).save()
        card = CreditCard.objects.create(user=self.user, account=self.account, name='Card', closing_day=20,
                                         due_day=28)
        self.transaction(payment_channel='CREDIT_CARD', bank_account=None, credit_card=card, installments=4,
                         date=date(2025, 5, 2)).save()
        sync_user_ledger(self.user)
        expected = {
            'evolution': services.get_account_evolution(self.user),
            'activity': services.get_instrument_activity(self.user, 2025, 6),
            'recurrence': services.get_expenses_by_recurrence(self.user, 2025, 6),
            'summary': services.get_dashboard_summary(self.user, 2025, 6),
        }
        reader = self.reader()
        build = Transaction.schedule_source
        with mock.patch.object(Transaction, 'schedule_source', autospec=True, side_effect=build) as built:
            shared = {
                'evolution': services.get_account_evolution(self.user, reader=reader),
                'activity': services.get_instrument_activity(self.user, 2025, 6, reader=reader),
                'recurrence': services.get_expenses_by_recurrence(self.user, 2025, 6, reader=reader),
                'summary': services.get_dashboard_summary(self.user, 2025, 6, reader=reader),
            }
        plain = [call for call in built.call_args_list if not call.kwargs.get('splits')]
        self.assertEqual(len(plain), 3)
        self.assertEqual(len({id(call.args[0]) for call in plain}), 3)
        for name in expected:
            with self.subTest(reader=name):
                self.assertEqual(repr(_report_values(name, shared[name])), repr(_report_values(name, expected[name])))

    def test_legacy_fixed_row_with_installments_keeps_its_source_date(self, _localdate):
        # Manual settlement: without stored invoices, every incurred statement is debt.
        card = CreditCard.objects.create(user=self.user, account=self.account, name='Card', closing_day=20,
                                         due_day=28, manual_settlement_from=date(2024, 1, 1))
        item = self.transaction(payment_channel='CREDIT_CARD', bank_account=None, credit_card=card,
                                date=date(2025, 1, 31), is_fixed=True)
        item.save()
        # Model validation rejects this shape; an old import can contain it.
        Transaction.objects.filter(pk=item.pk).update(installments=3)
        item.refresh_from_db()
        # The fixed rule gives the amounts; the economic date is the source date.
        april = date(2025, 4, 1)
        found = self.reader().report_sources.occurrences((april,), STATEMENT)
        (_item, months_of_item), = found.values()
        self.assertEqual(months_of_item[april][0].economic_date, date(2025, 1, 31))
        # Card debt dates each month on its event day: the March amount (event
        # 31 March) is not debt on 15 March.
        rows = card_debt(self.user, date(2025, 3, 15))
        self.assertEqual([(row['reference_month'], row['amount']) for row in rows],
                         [(date(2025, 2, 1), Decimal('10.00')), (date(2025, 3, 1), Decimal('10.00'))])

    def test_card_debt_keeps_the_statement_order_of_installments_before_the_first_tracked_one(self, _localdate):
        card = CreditCard.objects.create(user=self.user, account=self.account, name='Manual', closing_day=10,
                                         due_day=20, manual_settlement_from=date(2024, 1, 1))
        # Listed first (later date): an opening import of installments 4 to 6,
        # statements January to June. January to March have no amount.
        self.transaction(payment_channel='CREDIT_CARD', bank_account=None, credit_card=card, amount=Decimal('60.00'),
                         date=date(2025, 1, 9), installments=6, installment_start=4).save()
        # Listed second: the February statement (next-bill override).
        self.transaction(payment_channel='CREDIT_CARD', bank_account=None, credit_card=card, amount=Decimal('7.00'),
                         date=date(2025, 1, 5), billing_override=Transaction.BillChoice.NEXT).save()
        rows = card_debt(self.user, date(2025, 4, 15))
        # The opening import visits its February statement before its tracked
        # statements, so February stays first.
        self.assertEqual([(row['reference_month'], row['amount']) for row in rows], [
            (date(2025, 2, 1), Decimal('7.00')),
            (date(2025, 4, 1), Decimal('10.00')),
            (date(2025, 5, 1), Decimal('10.00')),
            (date(2025, 6, 1), Decimal('10.00')),
        ])
