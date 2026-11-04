# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""J5 at the service level: "Reserve now" and the reserve memo (decision D4-02).

The clock is fixed on 2026-11-10 (data set S). The view and its default
values are tested by package 4.3 (``test_reserve_now_view.py``).
"""
from datetime import date
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.test import TestCase

from planning.models import FinancialGoal, GoalAllocation
from planning.services import save_allocation
from planning.tests.plan_fixtures import DECEMBER, NOVEMBER, PlanSetMixin, record_counts
from queries.tests.fixtures import exact


D = Decimal


def brl(value):
    return (value, 'BRL')


class ReserveNowTests(PlanSetMixin, TestCase):
    def reserve_now(self, amount, month=NOVEMBER):
        allocation = GoalAllocation.objects.get(pk=self.s.allocation.pk)
        allocation.amount = D(amount)
        return save_allocation(allocation, reserve_month=month)

    def test_reserve_now_keeps_left_to_spend(self):
        self.reserve_now('800.00')
        goal = FinancialGoal.objects.get(pk=self.s.goal.pk)
        self.assertEqual((goal.reserved_month, goal.reserved_in_month), (NOVEMBER, D('500.00')))
        self.assertEqual(GoalAllocation.objects.get(pk=self.s.allocation.pk).amount, D('800.00'))
        reader = self.reader()
        plan = reader.plan_month()
        self.assertEqual(exact(plan.available_now), brl('3200.00'))
        paths = reader.account_paths(self.TODAY, date(2026, 11, 30))
        self.assertEqual([exact(day.available) for day in paths.days],
                         [brl('3200.00'), brl('1400.00'), brl('200.00')])
        self.assertEqual(exact(plan.unreserved_contributions), brl('0.00'))
        self.assertEqual(exact(plan.left_to_spend), brl('200.00'))
        [contribution] = plan.contributions
        self.assertEqual((exact(contribution.reserved), exact(contribution.unreserved)), (brl('500.00'), brl('0.00')))
        [goal_plan] = reader.goals().rows
        self.assertEqual((goal_plan.first_month, goal_plan.projected_month), (DECEMBER, date(2027, 10, 1)))

    def test_an_amount_above_the_balance_is_refused_and_changes_nothing(self):
        before = record_counts()
        with self.assertRaises(ValidationError) as refused:
            self.reserve_now('4000.01')
        self.assertIn('The reservation exceeds the positive balance', str(refused.exception))
        goal = FinancialGoal.objects.get(pk=self.s.goal.pk)
        self.assertEqual((goal.reserved_month, goal.reserved_in_month), (None, D('0.00')))
        self.assertEqual(GoalAllocation.objects.get(pk=self.s.allocation.pk).amount, D('300.00'))
        self.assertEqual(record_counts(), before)

    def test_the_memo_adds_increases_and_restarts_in_another_month(self):
        self.reserve_now('500.00')
        self.reserve_now('450.00')
        self.reserve_now('600.00')
        goal = FinancialGoal.objects.get(pk=self.s.goal.pk)
        # +200, then a decrease (no change), then +150.
        self.assertEqual(goal.reserved_in_month, D('350.00'))
        self.reserve_now('700.00', month=DECEMBER)
        goal.refresh_from_db()
        self.assertEqual((goal.reserved_month, goal.reserved_in_month), (DECEMBER, D('100.00')))

    def test_an_ordinary_save_does_not_write_the_memo(self):
        allocation = GoalAllocation.objects.get(pk=self.s.allocation.pk)
        allocation.amount = D('800.00')
        save_allocation(allocation)
        goal = FinancialGoal.objects.get(pk=self.s.goal.pk)
        self.assertEqual((goal.reserved_month, goal.reserved_in_month), (None, D('0.00')))
        [goal_plan] = self.reader().goals().rows
        self.assertEqual(goal_plan.first_month, NOVEMBER)

    def test_a_memo_of_last_month_does_not_count(self):
        FinancialGoal.objects.filter(pk=self.s.goal.pk).update(reserved_month=date(2026, 10, 1),
                                                                reserved_in_month=D('500.00'))
        [goal_plan] = self.reader().goals().rows
        self.assertEqual((exact(goal_plan.reserved_this_month), goal_plan.first_month), (brl('0.00'), NOVEMBER))

    def test_a_new_allocation_counts_its_whole_amount(self):
        goal = FinancialGoal.objects.create(user=self.s.user, name='Second', target_amount=D('1000.00'),
                                            monthly_contribution=D('100.00'))
        save_allocation(GoalAllocation(user=self.s.user, goal=goal, bank_account=self.s.checking, amount=D('100.00')),
                        reserve_month=NOVEMBER)
        goal.refresh_from_db()
        self.assertEqual(goal.reserved_in_month, D('100.00'))
