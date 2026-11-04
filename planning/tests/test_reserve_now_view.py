# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Reserve now (``planning:goal_reserve_now``) on data set S: J5 and decision D4-25.

The clock is fixed on 2026-11-10. The GET only redirects to the reservation
editor with the default values; the editor POST saves the allocation and
the reserve memo.
"""
from datetime import date
from decimal import Decimal
from urllib.parse import parse_qs, urlsplit

from django.test import TestCase
from django.urls import reverse

from banking.models import BankAccount
from planning.models import FinancialGoal, GoalAllocation
from planning.services import save_allocation
from planning.tests.plan_fixtures import DECEMBER, NOVEMBER, PlanSetMixin, record_counts
from planning.tests.plan_views import no_writes
from transactions.services import sync_user_ledger


D = Decimal


class ReserveNowViewTests(PlanSetMixin, TestCase):
    def setUp(self):
        self.client.force_login(self.s.user)

    def open_editor(self, **query):
        with no_writes(self):
            response = self.client.get(reverse('planning:goal_reserve_now', args=[self.s.goal.pk]), query)
        self.assertEqual(response.status_code, 302)
        return response['Location']

    def test_j5_the_editor_opens_with_checking_and_800(self):
        before = record_counts()
        location = self.open_editor(next='/planning/')
        self.assertEqual(record_counts(), before)
        parts = urlsplit(location)
        self.assertEqual(parts.path, reverse('planning:allocation_update', args=[self.s.goal.pk, self.s.allocation.pk]))
        self.assertEqual(parse_qs(parts.query), {'reserve_month': ['2026-11'], 'amount': ['800.00'],
                                                 'next': ['/planning/']})
        with no_writes(self):
            editor = self.client.get(location)
        form = editor.context['form']
        self.assertEqual((form['source'].value(), form['amount'].value()),
                         (f'account:{self.s.checking.pk}', D('800.00')))
        self.assertContains(editor, 'name="reserve_month" value="2026-11"')
        self.assertContains(editor, 'BRL 500,00 planned, 0,00 reserved so far')
        self.assertEqual(editor.context['cancel_url'], '/planning/')

    def test_j5_save_keeps_left_to_spend_and_moves_the_first_month(self):
        location = self.open_editor()
        response = self.client.post(urlsplit(location).path, {
            'source': f'account:{self.s.checking.pk}', 'amount': '800.00', 'reserve_month': '2026-11'})
        self.assertEqual(response.status_code, 302)
        goal = FinancialGoal.objects.get(pk=self.s.goal.pk)
        self.assertEqual((goal.reserved_month, goal.reserved_in_month), (NOVEMBER, D('500.00')))
        self.assertEqual(GoalAllocation.objects.get(pk=self.s.allocation.pk).amount, D('800.00'))
        plan = self.client.get(reverse('planning:index')).context['plan']
        self.assertEqual((plan.available_now.amount, plan.left_to_spend.amount), (D('3200.00'), D('200.00')))
        [row] = self.client.get(reverse('planning:goals')).context['rows']
        self.assertEqual((row.first_month, row.projected_month), (DECEMBER, date(2027, 10, 1)))
        self.assertNotContains(self.client.get(reverse('planning:index')), 'data-plan-reserve-now')

    def test_j5_an_amount_above_the_balance_is_refused_and_changes_nothing(self):
        before = record_counts()
        path = urlsplit(self.open_editor()).path
        response = self.client.post(path, {'source': f'account:{self.s.checking.pk}', 'amount': '4000.01',
                                           'reserve_month': '2026-11'})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'The reservation exceeds the positive balance')
        self.assertContains(response, 'value="4000.01"')
        self.assertEqual(record_counts(), before)
        goal = FinancialGoal.objects.get(pk=self.s.goal.pk)
        self.assertEqual((goal.reserved_month, goal.reserved_in_month), (None, D('0.00')))

    def test_j5_cancel_changes_nothing(self):
        before = record_counts()
        location = self.open_editor(next='/planning/')
        editor = self.client.get(location)
        self.assertContains(editor, 'href="/planning/"')
        self.assertEqual(record_counts(), before)
        self.assertEqual(GoalAllocation.objects.get(pk=self.s.allocation.pk).amount, D('300.00'))

    def test_without_an_allocation_the_largest_planning_account_is_the_source(self):
        GoalAllocation.objects.filter(pk=self.s.allocation.pk).delete()
        parts = urlsplit(self.open_editor())
        self.assertEqual(parts.path, reverse('planning:allocation_create', args=[self.s.goal.pk]))
        self.assertEqual(parse_qs(parts.query), {'reserve_month': ['2026-11'], 'amount': ['500.00'],
                                                 'source': [f'account:{self.s.checking.pk}']})
        editor = self.client.get(f'{parts.path}?{parts.query}')
        self.assertEqual(editor.context['form']['source'].value(), f'account:{self.s.checking.pk}')

    def test_a_stale_reserve_month_is_refused(self):
        path = urlsplit(self.open_editor()).path
        response = self.client.post(path, {'source': f'account:{self.s.checking.pk}', 'amount': '800.00',
                                           'reserve_month': '2026-10'})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Reserve now applies to the current month only.')
        self.assertEqual(GoalAllocation.objects.get(pk=self.s.allocation.pk).amount, D('300.00'))

    def test_an_ordinary_edit_writes_no_memo(self):
        response = self.client.post(reverse('planning:allocation_update', args=[self.s.goal.pk, self.s.allocation.pk]),
                                    {'source': f'account:{self.s.checking.pk}', 'amount': '800.00'})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(FinancialGoal.objects.get(pk=self.s.goal.pk).reserved_month, None)

    def test_invalid_query_values_are_ignored(self):
        url = reverse('planning:allocation_update', args=[self.s.goal.pk, self.s.allocation.pk])
        editor = self.client.get(url, {'reserve_month': '2026-11', 'amount': 'NaN'})
        self.assertEqual(editor.context['form']['amount'].value(), D('300.00'))

    def test_another_owner_and_archived_goals_get_404(self):
        from django.contrib.auth import get_user_model
        other = get_user_model().objects.create_user('reserve-other', password='Isolated-plan-test-password-43')
        self.client.force_login(other)
        self.assertEqual(self.client.get(reverse('planning:goal_reserve_now', args=[self.s.goal.pk])).status_code, 404)
        self.client.force_login(self.s.user)
        FinancialGoal.objects.filter(pk=self.s.goal.pk).update(is_archived=True)
        self.assertEqual(self.client.get(reverse('planning:goal_reserve_now', args=[self.s.goal.pk])).status_code, 404)
        self.assertEqual(self.client.post(reverse('planning:goal_reserve_now', args=[self.s.goal.pk])).status_code, 405)


class ReserveNowSourceTests(PlanSetMixin, TestCase):
    """Decision D4-25: the largest allocation, else the planning account with the most available money."""

    def setUp(self):
        self.client.force_login(self.s.user)
        self.savings = BankAccount.objects.create(
            user=self.s.user, bank=self.s.bank, name='Savings', currency='BRL', opening_balance=D('9000.00'),
            opening_date=date(2026, 10, 1))
        sync_user_ledger(self.s.user)

    def target(self):
        response = self.client.get(reverse('planning:goal_reserve_now', args=[self.s.goal.pk]))
        parts = urlsplit(response['Location'])
        return parts.path, parse_qs(parts.query)

    def test_the_largest_allocation_is_the_source(self):
        larger = save_allocation(GoalAllocation(user=self.s.user, goal=self.s.goal, bank_account=self.savings,
                                                amount=D('700.00')))
        path, query = self.target()
        self.assertEqual(path, reverse('planning:allocation_update', args=[self.s.goal.pk, larger.pk]))
        self.assertEqual(query['amount'], ['1200.00'])

    def test_without_an_allocation_the_account_with_most_available_money_is_the_source(self):
        GoalAllocation.objects.filter(pk=self.s.allocation.pk).delete()
        path, query = self.target()
        self.assertEqual(path, reverse('planning:allocation_create', args=[self.s.goal.pk]))
        self.assertEqual(query['source'], [f'account:{self.savings.pk}'])
