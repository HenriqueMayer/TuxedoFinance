# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Goals list and goal detail on data set S: J4 (Per month, Projected and Status).

The clock is fixed on 2026-11-10.
"""
from decimal import Decimal
from unittest import mock

from django.test import TestCase
from django.urls import reverse

from planning.models import FinancialGoal
from transactions.services import read_ledger_state
from planning.tests.plan_fixtures import PlanSetMixin, record_counts
from planning.tests.plan_views import no_writes, text_of


D = Decimal


class GoalsViewTests(PlanSetMixin, TestCase):
    def setUp(self):
        self.client.force_login(self.s.user)

    def get(self, name, *args, **query):
        with no_writes(self):
            response = self.client.get(reverse(name, args=args), query)
        self.assertEqual(response.status_code, 200)
        return response

    def test_j4_list_shows_per_month_projected_and_on_time(self):
        before = record_counts()
        response = self.get('planning:goals')
        self.assertEqual(record_counts(), before)
        [row] = response.context['rows']
        self.assertEqual((row.backed.amount, row.required_monthly.amount, row.projected_month.isoformat(),
                          row.status), (D('300.00'), D('475.00'), '2027-10-01', 'on_time'))
        text = text_of(response.content.decode())
        self.assertIn('BRL 300,00 / 6.000,00', text)
        self.assertIn('Per month', text)
        self.assertIn('Needs 475,00', text)
        self.assertIn('October 2027', text)
        self.assertIn('On time', text)
        self.assertContains(response, 'data-goal-per-month>500,00<')

    def test_j4_a_lower_contribution_makes_the_goal_three_months_late(self):
        response = self.client.post(reverse('planning:goal_update', args=[self.s.goal.pk]), {
            'name': 'Emergency fund', 'target_amount': '6000.00', 'currency': 'BRL', 'target_date': '2027-10-31',
            'monthly_contribution': '400.00'})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(FinancialGoal.objects.get(pk=self.s.goal.pk).monthly_contribution, D('400.00'))
        response = self.get('planning:goals')
        [row] = response.context['rows']
        self.assertEqual((row.months_needed, row.projected_month.isoformat(), row.status, row.months_late),
                         (15, '2028-01-01', 'late', 3))
        text = text_of(response.content.decode())
        self.assertIn('January 2028', text)
        self.assertIn('3 months late', text)

    def test_the_detail_shows_the_required_amount_projection_and_reserve_now(self):
        response = self.get('planning:goal_detail', self.s.goal.pk)
        text = text_of(response.content.decode())
        self.assertContains(response, 'data-goal-required>BRL 475,00<')
        self.assertContains(response, 'data-goal-contribution>BRL 500,00<')
        self.assertIn('October 2027', text)
        self.assertIn('Reserve now (BRL 500,00)', text)
        self.assertContains(response, reverse('planning:goal_reserve_now', args=[self.s.goal.pk]))
        self.assertIn('12 months from November 2026 to the target month, both included.', text)

    def test_goal_without_a_contribution_has_no_plan_and_no_reserve_now(self):
        FinancialGoal.objects.filter(pk=self.s.goal.pk).update(monthly_contribution=None)
        response = self.get('planning:goal_detail', self.s.goal.pk)
        self.assertContains(response, 'data-goal-status="no_plan"')
        self.assertNotContains(response, 'data-plan-reserve-now')
        listing = self.get('planning:goals')
        self.assertContains(listing, 'data-goal-projected>—<')

    def test_the_goal_form_saves_and_validates_the_contribution(self):
        response = self.client.post(reverse('planning:goal_create'), {
            'name': 'Trip', 'target_amount': '3000', 'currency': 'BRL', 'target_date': '', 'monthly_contribution': '0'})
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context['form'].errors['monthly_contribution'])
        response = self.client.post(reverse('planning:goal_create'), {
            'name': 'Trip', 'target_amount': '3000', 'currency': 'BRL', 'target_date': '', 'monthly_contribution': '250'})
        self.assertEqual(response.status_code, 302)
        goal = FinancialGoal.objects.get(user=self.s.user, name='Trip')
        self.assertEqual(goal.monthly_contribution, D('250.00'))
        self.assertContains(self.get('planning:goal_detail', goal.pk), 'data-goal-status="no_date"')

    def test_search_filters_goals_by_name(self):
        self.assertEqual(len(self.get('planning:goals', q='emergency').context['rows']), 1)
        self.assertEqual(self.get('planning:goals', q='trip').context['rows'], [])


class PlanReadPagesLedgerStateTests(PlanSetMixin, TestCase):
    """Design section 4.3: each Plan read page reads the ledger state once before its FinanceReader."""

    def setUp(self):
        self.client.force_login(self.s.user)

    def test_each_read_page_reads_the_ledger_state_once(self):
        pages = [
            ('planning.views.goals', reverse('planning:goals')),
            ('planning.views.goals', reverse('planning:goal_detail', args=[self.s.goal.pk])),
            ('planning.views.goals', reverse('planning:goal_reserve_now', args=[self.s.goal.pk])),
            ('planning.views.edit', reverse('planning:edit')),
            ('planning.views.this_month', reverse('planning:index')),
        ]
        for module, url in pages:
            with self.subTest(url=url), mock.patch(f'{module}.read_ledger_state', wraps=read_ledger_state) as read:
                self.assertIn(self.client.get(url).status_code, (200, 302))
                read.assert_called_once_with(self.s.user)
