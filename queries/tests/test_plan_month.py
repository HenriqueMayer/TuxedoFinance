# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""``FinanceReader.plan_month`` on data set S (docs/v2/plan-area.md#acceptance-journeys).

The clock is fixed on 2026-11-10 (``PlanSetMixin``). The tests check the
worked numbers of J1, J2 and J3 (design-4 section 4), the overdue invoice
and awaiting income rules, a missing exchange rate, ownership, the query
budget and the equality with the payment-basis total of Home (R9).
"""
from datetime import date
from decimal import Decimal

from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext

from banking.models import BankAccount, BankMovement, CardInvoice, ExchangeRate
from dashboard.services import month_performance
from planning.models import CategoryBudget
from planning.tests.plan_fixtures import DECEMBER, NOVEMBER, PlanSetMixin, build_plan_set, record_counts
from queries import ledger
from queries.tests.fixtures import corrupt, exact, read_only
from queries.types import Basis, OwnershipError
from transactions.models import Transaction
from transactions.services import sync_user_ledger


D = Decimal


def brl(value):
    return (value, 'BRL')


class J1Tests(PlanSetMixin, TestCase):
    """J1: open Plan in November."""

    def test_the_worked_numbers_of_november(self):
        plan = self.reader().plan_month()
        self.assertEqual((plan.month, plan.as_of, plan.state, plan.projection), (NOVEMBER, self.TODAY, 'current', True))
        self.assertEqual(exact(plan.available_now), brl('3700.00'))
        self.assertEqual(exact(plan.paid), brl('1700.00'))
        self.assertEqual(exact(plan.due), brl('3000.00'))
        self.assertEqual(exact(plan.target), brl('5000.00'))
        self.assertEqual(exact(plan.plan_remainder), brl('300.00'))
        self.assertEqual(exact(plan.unreserved_contributions), brl('500.00'))
        self.assertEqual(exact(plan.cash_remainder), brl('200.00'))
        self.assertEqual(plan.lowest_point, date(2026, 11, 20))
        self.assertTrue(plan.daily_complete)
        self.assertEqual(exact(plan.left_to_spend), brl('200.00'))
        self.assertEqual(plan.limited_by, 'cash')
        self.assertTrue(plan.completeness.complete)

    def test_the_due_items_add_up_to_due(self):
        plan = self.reader().plan_month()
        self.assertEqual(
            [(row.date, row.kind, str(row.label), exact(row.amount)) for row in plan.due_items],
            [(date(2026, 11, 15), 'invoice', 'Card A', brl('1800.00')),
             (date(2026, 11, 20), 'expense', 'Rent', brl('1200.00'))])
        self.assertEqual(plan.due_items[0].card_id, self.s.card.pk)
        self.assertEqual(plan.due_items[1].source_id, self.s.rent.pk)
        self.assertEqual(sum((row.amount.amount for row in plan.due_items), D('0')), plan.due.amount)

    def test_the_contribution_and_the_next_invoice(self):
        plan = self.reader().plan_month()
        [contribution] = plan.contributions
        self.assertEqual((contribution.goal_id, str(contribution.name)), (self.s.goal.pk, 'Emergency fund'))
        self.assertEqual([exact(contribution.planned), exact(contribution.reserved), exact(contribution.unreserved)],
                         [brl('500.00'), brl('0.00'), brl('500.00')])
        [invoice] = plan.next_invoices
        self.assertEqual((invoice.card_id, exact(invoice.so_far), invoice.due_date, invoice.counts_in),
                         (self.s.card.pk, brl('650.00'), date(2026, 12, 15), DECEMBER))

    def test_the_path_of_available_money(self):
        paths = self.reader().account_paths(self.TODAY, date(2026, 11, 30))
        self.assertEqual([(day.date, exact(day.available)) for day in paths.days], [
            (self.TODAY, brl('3700.00')), (date(2026, 11, 15), brl('1900.00')), (date(2026, 11, 20), brl('700.00'))])
        [account] = paths.accounts
        self.assertEqual((account.account_id, exact(account.requested), account.first_shortage_date),
                         (self.s.checking.pk, brl('300.00'), None))
        self.assertEqual([exact(point.earmark) for point in account.points], [brl('300.00')] * 3)

    def test_a_read_writes_nothing(self):
        before = record_counts()
        with read_only():
            self.reader().plan_month()
        self.assertEqual(record_counts(), before)

    def test_the_query_budget(self):
        # Design-4 section 4: 35 statements or fewer on data set S, with one limit (27 on 2026-11-04).
        CategoryBudget.objects.create(user=self.s.user, category=self.s.restaurants, month=NOVEMBER,
                                      currency='BRL', amount=D('600.00'))
        reader = self.reader()
        with CaptureQueriesContext(connection) as queries:
            reader.plan_month()
        self.assertLessEqual(len(queries), 35)

    def test_paid_and_due_equal_the_payment_basis_total_of_home(self):
        # R9: Home counts the month on the payment basis.
        plan = self.reader().plan_month()
        performance = month_performance(self.reader(), 2026, 11, basis=Basis.PAYMENT)['performance']
        self.assertEqual(plan.paid.amount + plan.due.amount, performance['full_month']['expenses'])

    def test_a_past_month_shows_paid_without_left_to_spend(self):
        plan = self.reader().plan_month(date(2026, 10, 1))
        self.assertEqual((plan.state, plan.projection, plan.left_to_spend, plan.limited_by), ('past', False, None, None))
        self.assertIsNone(plan.cash_remainder)
        self.assertEqual(plan.contributions, ())
        # October: rent of 1,200.00 by PIX. Card purchases of October are due in November.
        self.assertEqual(exact(plan.paid), brl('1200.00'))
        self.assertEqual(exact(plan.due), brl('0.00'))
        self.assertIsNone(plan.target)

    def test_a_future_month_starts_from_its_first_day(self):
        plan = self.reader().plan_month(DECEMBER)
        self.assertEqual((plan.state, plan.projection), ('future', True))
        self.assertEqual(exact(plan.paid), brl('0.00'))
        # The Card A December invoice (650.00) and the rent (1,200.00).
        self.assertEqual(exact(plan.due), brl('1850.00'))
        self.assertEqual(exact(plan.target), brl('5000.00'))
        self.assertEqual(exact(plan.plan_remainder), brl('3150.00'))
        # 1 Dec: 4,000 - 1,800 - 1,200 = 1,000 cash, 700 available; 5 Dec +6,000;
        # 15 Dec -650; 20 Dec -1,200. The lowest point is 1 Dec. All 500 is unreserved.
        self.assertEqual(plan.lowest_point, DECEMBER)
        # The plan earmarks the contributions cumulatively (as D4-07 does in
        # the Next months baseline): November's unreserved 500 is still in the
        # projected 700, so 700 - 500 (November) - 500 (December) = -300.
        self.assertEqual(exact(plan.earlier_contributions), brl('500.00'))
        self.assertEqual(exact(plan.unreserved_contributions), brl('500.00'))
        self.assertEqual(exact(plan.cash_remainder), brl('-300.00'))
        self.assertEqual((exact(plan.left_to_spend), plan.limited_by), (brl('-300.00'), 'cash'))
        self.assertEqual([exact(row.unreserved) for row in plan.contributions], [brl('500.00')])

    def test_the_current_month_has_no_earlier_contributions(self):
        plan = self.reader().plan_month()
        self.assertEqual(exact(plan.earlier_contributions), brl('0.00'))
        self.assertEqual(exact(plan.unreserved_contributions), brl('500.00'))

    def test_a_later_month_earmarks_every_earlier_contribution(self):
        january = date(2027, 1, 1)
        plan = self.reader().plan_month(january)
        self.assertEqual(exact(plan.earlier_contributions), brl('1000.00'))
        self.assertEqual(exact(plan.unreserved_contributions), brl('500.00'))
        lowest = min(day.available.amount for day in self.reader().account_paths(january, date(2027, 1, 31)).days)
        self.assertEqual(plan.cash_remainder.amount, lowest - D('1500.00'))

    def test_future_contributions_stop_at_the_remaining_amount(self):
        # Remaining 300.00 (600.00 - 300.00 backed): November takes it all.
        from planning.models import FinancialGoal
        FinancialGoal.objects.filter(pk=self.s.goal.pk).update(target_amount=D('600.00'))
        november = self.reader().plan_month()
        self.assertEqual(exact(november.unreserved_contributions), brl('300.00'))
        plan = self.reader().plan_month(DECEMBER)
        self.assertEqual(exact(plan.earlier_contributions), brl('300.00'))
        self.assertEqual(exact(plan.unreserved_contributions), brl('0.00'))
        self.assertEqual([exact(row.unreserved) for row in plan.contributions], [brl('0.00')])
        # 700 on 1 Dec - 300 (November).
        self.assertEqual(exact(plan.cash_remainder), brl('400.00'))
        january = self.reader().plan_month(date(2027, 1, 1))
        self.assertEqual(exact(january.earlier_contributions), brl('300.00'))
        self.assertEqual(exact(january.unreserved_contributions), brl('0.00'))


class J2Tests(PlanSetMixin, TestCase):
    """J2: a PIX expense and then a card purchase today."""

    def test_a_pix_expense_reduces_left_to_spend(self):
        self.s.expense('100.00', self.TODAY)
        plan = self.reader().plan_month()
        self.assertEqual(exact(plan.paid), brl('1800.00'))
        self.assertEqual(exact(plan.plan_remainder), brl('200.00'))
        paths = self.reader().account_paths(self.TODAY, date(2026, 11, 30))
        self.assertEqual([exact(day.available) for day in paths.days],
                         [brl('3600.00'), brl('1800.00'), brl('600.00')])
        self.assertEqual(exact(plan.cash_remainder), brl('100.00'))
        self.assertEqual(exact(plan.left_to_spend), brl('100.00'))

    def test_a_card_purchase_counts_in_december(self):
        self.s.expense('100.00', self.TODAY)
        self.s.expense('100.00', self.TODAY, channel='CREDIT_CARD')
        plan = self.reader().plan_month()
        self.assertEqual(exact(plan.left_to_spend), brl('100.00'))
        [invoice] = plan.next_invoices
        self.assertEqual((exact(invoice.so_far), invoice.due_date, invoice.counts_in),
                         (brl('750.00'), date(2026, 12, 15), DECEMBER))


class J3LimitTests(PlanSetMixin, TestCase):
    """J3: a Restaurants limit of 600.00 with 640.00 paid."""

    def test_a_limit_over_its_amount(self):
        budget = CategoryBudget.objects.create(user=self.s.user, category=self.s.restaurants, month=NOVEMBER,
                                               currency='BRL', amount=D('600.00'))
        [row] = self.reader().plan_month().limits
        self.assertEqual((row.budget_id, row.category_id, str(row.name)), (budget.pk, self.s.restaurants.pk, 'Restaurants'))
        self.assertEqual([exact(row.limit), exact(row.used), exact(row.due), exact(row.remaining)],
                         [brl('600.00'), brl('640.00'), brl('0.00'), brl('-40.00')])
        self.assertEqual((row.over, row.forecast_over), (True, True))
        [december] = self.reader().plan_month(DECEMBER).limits
        self.assertEqual((december.budget_id, exact(december.used)), (budget.pk, brl('0.00')))

    def test_a_limit_includes_subcategories_and_the_rest_of_the_month(self):
        from categories.models import Category
        child = Category.objects.create(user=self.s.user, name='Delivery', transaction_type='EXPENSE',
                                        parent_category=self.s.restaurants)
        self.s.expense('30.00', date(2026, 11, 25), category=child)
        CategoryBudget.objects.create(user=self.s.user, category=self.s.restaurants, month=NOVEMBER,
                                      currency='BRL', amount=D('700.00'))
        [row] = self.reader().plan_month().limits
        self.assertEqual([exact(row.used), exact(row.due), exact(row.remaining)],
                         [brl('640.00'), brl('30.00'), brl('60.00')])
        self.assertEqual((row.over, row.forecast_over), (False, False))

    def test_a_limit_in_another_currency_uses_a_reader_in_that_currency(self):
        ExchangeRate.objects.create(user=self.s.user, from_currency='USD', to_currency='BRL', rate=D('5'),
                                    effective_date=date(2026, 10, 1))
        CategoryBudget.objects.create(user=self.s.user, category=self.s.restaurants, month=NOVEMBER,
                                      currency='USD', amount=D('100.00'))
        [row] = self.reader().plan_month().limits
        self.assertEqual(row.currency, 'USD')
        self.assertEqual(row.used.currency, 'USD')
        self.assertEqual(row.used.rounded().amount, D('128.00'))
        self.assertTrue(row.over)


class DueRuleTests(PlanSetMixin, TestCase):
    """Overdue manual invoices, expected occurrences and missing rates."""

    def test_an_overdue_manual_invoice_counts_as_due_without_a_date(self):
        # The November invoice is in manual settlement from October, due on 15 Oct and unpaid.
        october = CardInvoice.objects.get(card=self.s.card, reference_month=NOVEMBER)
        corrupt(CardInvoice, october.pk, manual_settlement=True, due_date=date(2026, 10, 15),
                reference_month=date(2026, 10, 1))
        plan = self.reader().plan_month()
        overdue = [row for row in plan.due_items if row.kind == 'overdue_invoice']
        self.assertEqual([(row.date, exact(row.amount), row.source_id) for row in overdue],
                         [(None, brl('1800.00'), october.pk)])
        self.assertEqual(sum((row.amount.amount for row in plan.due_items), D('0')), plan.due.amount)
        self.assertFalse(plan.daily_complete)
        self.assertIsNone(plan.lowest_point)

    def test_awaiting_income_makes_the_daily_path_incomplete(self):
        salary = self.s.salary
        Transaction.objects.filter(pk=salary.pk).update(requires_confirmation=True, confirmation_start=NOVEMBER)
        sync_user_ledger(self.s.user)
        reader = self.reader()
        awaiting = [row for row in reader.expected(self.TODAY).rows if row.awaiting]
        self.assertEqual([(row.transaction_id, row.cash_date) for row in awaiting], [(salary.pk, date(2026, 11, 5))])
        plan = reader.plan_month()
        self.assertFalse(plan.daily_complete)
        # Income is not spending: paid and due do not change.
        self.assertEqual((exact(plan.paid), exact(plan.due)), (brl('1700.00'), brl('3000.00')))
        # The month-end value: the salary is not recorded cash yet, so the
        # projection adds it from today: 4,000 - 6,000 + 6,000 - 3,000 - 300 earmark.
        self.assertEqual(exact(plan.cash_remainder), brl('200.00'))

    def test_an_incomplete_path_uses_the_month_end_value(self):
        # An income on 25 Nov puts the month end (1,700) above the lowest
        # point (700 on 20 Nov). Awaiting income makes the path incomplete,
        # so the cash remainder uses the month end: 1,700 - 500 = 1,200.
        Transaction.objects.create(
            user=self.s.user, title='Refund', amount=D('1000.00'), transaction_type='INCOME',
            category=self.s.salary.category, payment_channel='PIX', date=date(2026, 11, 25),
            bank_account=self.s.checking)
        Transaction.objects.filter(pk=self.s.salary.pk).update(requires_confirmation=True, confirmation_start=NOVEMBER)
        sync_user_ledger(self.s.user)
        reader = self.reader()
        paths = reader.account_paths(self.TODAY, date(2026, 11, 30))
        self.assertEqual(exact(paths.days[-1].available), brl('1700.00'))
        self.assertLess(min(day.available.amount for day in paths.days), D('1700.00'))
        plan = reader.plan_month()
        self.assertFalse(plan.daily_complete)
        self.assertIsNone(plan.lowest_point)
        self.assertEqual(exact(plan.cash_remainder), brl('1200.00'))

    def test_the_path_has_a_point_on_each_expected_occurrence_date(self):
        # The rent of 20 Nov waits for its confirmation: it has no stored
        # movement, but the path must still show its dip on that date.
        Transaction.objects.filter(pk=self.s.rent.pk).update(requires_confirmation=True, confirmation_start=NOVEMBER)
        sync_user_ledger(self.s.user)
        reader = self.reader()
        rent_day = date(2026, 11, 20)
        self.assertIn(rent_day, ledger.change_dates(reader, self.TODAY, date(2026, 11, 30)))
        plan = reader.plan_month()
        self.assertTrue(plan.daily_complete)
        self.assertEqual(plan.lowest_point, rent_day)
        self.assertEqual(exact(plan.cash_remainder), brl('200.00'))

    def test_a_manual_invoice_due_today_keeps_the_path_complete(self):
        invoice = CardInvoice.objects.get(card=self.s.card, reference_month=NOVEMBER)
        corrupt(CardInvoice, invoice.pk, manual_settlement=True, due_date=self.TODAY)
        plan = self.reader().plan_month()
        self.assertTrue(plan.daily_complete)
        self.assertIsNotNone(plan.lowest_point)

    def test_a_zero_balance_is_not_a_shortage(self):
        # 1,000 on 20 Nov after the invoice and the rent; 1,000 more on 25 Nov gives 0.
        self.s.expense('1000.00', date(2026, 11, 25))
        [path] = self.reader().account_paths(self.TODAY, date(2026, 11, 30)).accounts
        self.assertEqual(path.points[-1].balance.amount, D('0.00'))
        self.assertIsNone(path.first_shortage_date)
        self.s.expense('0.01', date(2026, 11, 26))
        [path] = self.reader().account_paths(self.TODAY, date(2026, 11, 30)).accounts
        self.assertEqual(path.first_shortage_date, date(2026, 11, 26))

    def test_a_target_without_a_rate_gives_no_left_to_spend(self):
        from planning.models import SpendingTarget
        SpendingTarget.objects.filter(pk=self.s.target.pk).update(currency='USD')
        plan = self.reader().plan_month()
        self.assertIsNone(plan.plan_remainder)
        self.assertIsNotNone(plan.cash_remainder)
        self.assertIsNone(plan.left_to_spend)
        self.assertIsNone(plan.limited_by)
        self.assertIn('USD', plan.completeness.missing_currencies)

    def test_a_missing_rate_gives_none_never_zero(self):
        BankAccount.objects.create(user=self.s.user, bank=self.s.bank, name='Dollars', currency='USD',
                                   opening_balance=D('10.00'), opening_date=date(2026, 10, 1))
        plan = self.reader().plan_month()
        self.assertIn('USD', plan.completeness.missing_currencies)
        self.assertIsNone(plan.cash_remainder)
        self.assertIsNone(plan.left_to_spend)
        self.assertIsNone(plan.limited_by)
        self.assertEqual(exact(plan.plan_remainder), brl('300.00'))

    def test_no_spending_target_uses_the_cash_remainder(self):
        self.s.target.delete()
        plan = self.reader().plan_month()
        self.assertIsNone(plan.target)
        self.assertIsNone(plan.plan_remainder)
        self.assertEqual((exact(plan.left_to_spend), plan.limited_by), (brl('200.00'), 'cash'))


class OwnershipTests(PlanSetMixin, TestCase):
    def test_another_owner_is_not_read(self):
        other = build_plan_set('plan-s-other')
        other.expense('999.00', self.TODAY)
        self.assertEqual(exact(self.reader().plan_month().paid), brl('1700.00'))
        self.assertEqual(exact(self.reader(other.user).plan_month().paid), brl('2699.00'))

    def test_a_movement_on_another_owners_account_is_refused(self):
        other = build_plan_set('plan-s-foreign')
        movement = BankMovement.objects.filter(user=other.user).first()
        corrupt(BankMovement, movement.pk, account=self.s.checking)
        with self.assertRaises(OwnershipError):
            self.reader().plan_month()

    def test_a_limit_on_another_owners_category_is_refused(self):
        other = build_plan_set('plan-s-category')
        corrupt(CategoryBudget, CategoryBudget.objects.create(
            user=self.s.user, category=self.s.restaurants, month=NOVEMBER, currency='BRL', amount=D('1')).pk,
            category=other.restaurants)
        with self.assertRaises(OwnershipError):
            self.reader().plan_month()
