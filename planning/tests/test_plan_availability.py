# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Recorded cash for planning and This month bookmarks on the planning fixture.

Package 4.5 removed ``planning.monthly.monthly_outlook``, the cash outlook of
the old Budgets page. Its recorded part was ``get_planning_availability``,
which these cases still read. Its projected part is covered by
``queries/tests/test_plan_month.py`` (the path of available money, overdue
manual invoices and missing rates) and ``queries/tests/test_cash_rules.py``.
"""
from datetime import date
from decimal import Decimal

from django.urls import reverse

from banking.models import BankMovement, CreditCard
from investments.models import Investment, InvestmentProduct, PositionPlanningSetting
from planning.tests.fixtures import PlanningFixture
from queries.availability import get_planning_availability
from transactions.models import Transaction
from transactions.services import sync_user_ledger


class PlanAvailabilityTests(PlanningFixture):
    def test_another_product_opening_does_not_count_as_cash_of_the_pot(self):
        portfolio = InvestmentProduct.objects.create(user=self.user, bank=self.bank,
                                                     name='Different opening product', purpose='INVESTMENT')
        self.asset.opening_balance = Decimal('500')
        self.asset.opening_product = portfolio
        self.asset.save(update_fields=['opening_balance', 'opening_product'])
        Investment.objects.create(user=self.user, product=self.product, asset=self.asset,
                                  kind='YIELD', amount=Decimal('10'), date=self.today)
        recorded = get_planning_availability(self.user, self.today)
        self.assertEqual(recorded['pot_total'], Decimal('10'))
        self.assertFalse(BankMovement.objects.exists())

    def test_an_excluded_reserve_stays_in_the_balance_but_is_not_available(self):
        PositionPlanningSetting.objects.create(user=self.user, product=self.product, asset=self.asset,
                                               planning_enabled=False)
        recorded = get_planning_availability(self.user, self.today)
        self.assertEqual(recorded['bank_total'] + recorded['pot_total'], Decimal('1500'))
        self.assertEqual(recorded['available_total'], Decimal('700'))
        self.assertFalse(BankMovement.objects.exists())

    def test_a_manual_invoice_does_not_invent_a_cash_debit(self):
        self.account.planning_enabled = False
        self.account.save()
        card = CreditCard.objects.create(user=self.user, account=self.account, name='Manual', closing_day=31,
                                         due_day=31, manual_settlement_from=self.month)
        Transaction.objects.create(user=self.user, title='Known bill', category=self.category, amount='400',
                                   transaction_type='EXPENSE', payment_channel='CREDIT_CARD', credit_card=card,
                                   date=self.month)
        sync_user_ledger(self.user)
        self.assertEqual(get_planning_availability(self.user, self.today)['bank_total'], Decimal('1000'))
        self.assertFalse(BankMovement.objects.filter(account=self.account).exists())

    def test_month_bookmarks_open_this_month_and_goal_search_stays_owned(self):
        # The old Budgets page is replaced by This month (package 4.3a); an
        # old bookmark keeps its month.
        self.client.force_login(self.user)
        self.goal(name='Emergency')
        self.goal(name='Travel')
        bookmarked = self.client.get(reverse('planning:budgets') + '?month=2024-02', follow=True)
        self.assertEqual(bookmarked.context['month'], date(2024, 2, 1))
        self.assertEqual(bookmarked.context['month_state'], 'past')
        response = self.client.get(reverse('planning:goals'), {'q': 'emerg'})
        self.assertContains(response, 'Emergency')
        self.assertNotContains(response, 'Travel')
        unsupported = self.client.get(reverse('planning:index'), {'month': '2035-12'})
        self.assertContains(unsupported, 'Projections are available through')
