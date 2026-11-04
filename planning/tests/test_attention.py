# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Attention items and the Home summary (``planning.attention``) on data set S.

The clock is fixed on 2026-11-10. The tests cover each kind, the key rule,
the owner's decisions, the settings, the one-time notice and the summary
that package 4.4 shows on Home. A read writes nothing.
"""
from datetime import date
from decimal import Decimal

from django.test import TestCase
from django.urls import reverse

from planning.attention import (
    BUDGET_OVERSPEND, EXPECTED_AWAITING, FUTURE_CASH_SHORTAGE, GOAL_BEHIND, LIMITS_NOTICE_KEY,
    attention_items, home_summary, signal_key,
)
from planning.models import CategoryBudget, FinancialGoal, SignalDecision, SignalSettings
from planning.tests.plan_fixtures import NOVEMBER, PlanSetMixin, record_counts
from queries.tests.fixtures import read_only
from transactions.models import Transaction
from transactions.services import sync_user_ledger


D = Decimal


class AttentionTests(PlanSetMixin, TestCase):
    def attention(self, **values):
        reader = self.reader()
        return attention_items(self.s.user, reader, NOVEMBER, **values)

    def kinds(self, attention):
        return [item.kind for item in attention.items]

    def test_data_set_s_needs_no_attention(self):
        attention = self.attention()
        self.assertEqual((attention.month, attention.as_of, attention.items, attention.notices),
                         (NOVEMBER, self.TODAY, (), ()))

    def test_j3_a_limit_over_its_amount(self):
        budget = CategoryBudget.objects.create(user=self.s.user, category=self.s.restaurants, month=NOVEMBER,
                                               currency='BRL', amount=D('600.00'))
        [item] = self.attention().items
        self.assertEqual(item.kind, BUDGET_OVERSPEND)
        # The key format and the evidence list of the old Alerts page (removed in package 4.5).
        self.assertEqual(item.key, signal_key(BUDGET_OVERSPEND, [budget.pk, budget.updated_at, D('640.00'), D('640.00'), []]))
        self.assertEqual(item.title, 'Recorded spending exceeds budget')
        self.assertIn('Restaurants: paid BRL 640.00 so far', item.explanation)
        self.assertEqual([source.url for source in item.sources], [
            reverse('planning:index') + '?month=2026-11',
            reverse('transactions:list') + f'?category={self.s.restaurants.pk}'])
        self.assertFalse(item.partial)

    def test_a_limit_forecast_over_its_amount(self):
        CategoryBudget.objects.create(user=self.s.user, category=self.s.housing, month=NOVEMBER, amount=D('1000.00'))
        [item] = self.attention().items
        self.assertEqual((item.kind, item.title), (BUDGET_OVERSPEND, 'Forecast spending exceeds budget'))

    def test_the_one_time_notice_and_its_dismissal(self):
        CategoryBudget.objects.create(user=self.s.user, category=self.s.groceries, month=NOVEMBER, amount=D('5000'))
        [notice] = self.attention().notices
        self.assertEqual(notice.key, LIMITS_NOTICE_KEY)
        SignalDecision.objects.create(user=self.s.user, key=LIMITS_NOTICE_KEY, action=SignalDecision.Action.DISMISSED)
        self.assertEqual(self.attention().notices, ())

    def test_a_projected_shortage_of_one_account(self):
        # After the rent on 20 Nov, Checking has 1,000.00.
        self.s.expense('1100.00', date(2026, 11, 25), title='Large repair')
        [item] = self.attention().items
        self.assertEqual((item.kind, item.title), (FUTURE_CASH_SHORTAGE, 'Projected bank cash shortage'))
        self.assertIn('Checking reaches BRL -100.00 on 2026-11-25', item.explanation)
        self.assertEqual([source.url for source in item.sources], [reverse('banking:detail', args=[self.s.bank.pk])])
        self.assertEqual(item.key, self.attention().items[0].key)

    def test_a_goal_behind_plan(self):
        FinancialGoal.objects.filter(pk=self.s.goal.pk).update(monthly_contribution=D('400.00'))
        [item] = self.attention().items
        self.assertEqual((item.kind, item.title), (GOAL_BEHIND, 'Goal behind plan'))
        self.assertIn('the goal is reached in 2028-01, 3 months after the target month', item.explanation)
        self.assertEqual([source.url for source in item.sources],
                         [reverse('planning:goal_detail', args=[self.s.goal.pk])])
        settings = SignalSettings(user=self.s.user, goalbehind_enabled=False)
        self.assertEqual(self.attention(settings=settings).items, ())

    def test_an_occurrence_awaiting_confirmation_is_always_shown(self):
        Transaction.objects.filter(pk=self.s.salary.pk).update(requires_confirmation=True, confirmation_start=NOVEMBER)
        sync_user_ledger(self.s.user)
        settings = SignalSettings(user=self.s.user, budgetoverspend_enabled=False, futurecashshortage_enabled=False,
                                  goalbehind_enabled=False)
        [item] = self.attention(settings=settings).items
        self.assertEqual((item.kind, item.title), (EXPECTED_AWAITING, 'Waiting for confirmation'))
        self.assertIn('Salary of 2026-11-05 (BRL 6000.00) waits for its confirmation', item.explanation)
        self.assertEqual([source.url for source in item.sources],
                         [reverse('transactions:schedule', args=[self.s.salary.pk])])

    def test_decisions_close_items(self):
        FinancialGoal.objects.filter(pk=self.s.goal.pk).update(monthly_contribution=D('400.00'))
        [item] = self.attention().items
        decision = SignalDecision.objects.create(user=self.s.user, key=item.key, action=SignalDecision.Action.ACKNOWLEDGED)
        attention = self.attention()
        self.assertEqual(attention.items[0].decision, decision)
        self.assertEqual(attention.open_items, ())

    def test_disabled_kinds(self):
        CategoryBudget.objects.create(user=self.s.user, category=self.s.restaurants, month=NOVEMBER, amount=D('600'))
        self.s.expense('1100.00', date(2026, 11, 25))
        self.assertEqual(sorted(self.kinds(self.attention())), [BUDGET_OVERSPEND, FUTURE_CASH_SHORTAGE])
        settings = SignalSettings(user=self.s.user, budgetoverspend_enabled=False, futurecashshortage_enabled=False)
        self.assertEqual(self.attention(settings=settings).items, ())

    def test_a_reader_of_another_user_is_refused(self):
        from django.contrib.auth import get_user_model
        other = get_user_model().objects.create_user('attention-other')
        with self.assertRaises(ValueError):
            attention_items(other, self.reader(), NOVEMBER)


class HomeSummaryTests(PlanSetMixin, TestCase):
    def test_the_summary_of_the_current_month(self):
        CategoryBudget.objects.create(user=self.s.user, category=self.s.restaurants, month=NOVEMBER, amount=D('600'))
        FinancialGoal.objects.filter(pk=self.s.goal.pk).update(monthly_contribution=D('400.00'))
        self.s.expense('100.00', date(2026, 11, 25))
        before = record_counts()
        with read_only():
            summary = home_summary(self.s.user, self.reader())
        self.assertEqual(record_counts(), before)
        self.assertEqual(summary.plan.month, NOVEMBER)
        # Plan: 5,000 - 1,700 - 3,100 = 200. Cash: 600 on 25 Nov - 400 unreserved = 200.
        self.assertEqual((summary.plan.left_to_spend.amount, summary.plan.limited_by), (D('200.00'), 'cash'))
        self.assertEqual(summary.open_count, 2)
        self.assertEqual([item.kind for item in summary.items], [BUDGET_OVERSPEND, GOAL_BEHIND])
        self.assertTrue(summary.has_bank_account)

    def test_without_limits_home_reads_no_category_breakdown(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext
        with CaptureQueriesContext(connection) as queries:
            summary = home_summary(self.s.user, self.reader())
        self.assertEqual(summary.plan.limits, ())
        self.assertFalse(any('transactions_transactionsplit' in query['sql'] for query in queries.captured_queries))
