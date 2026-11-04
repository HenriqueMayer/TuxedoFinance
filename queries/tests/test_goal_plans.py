# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""``FinanceReader.goals`` (``queries.goals.GoalPlans``) on data set S.

J4 (design-4 section 4) with a fixed clock on 2026-11-10, a partial result
for a missing exchange rate, a reached goal, a goal without a target date,
a goal without a contribution, and the equality of the ``goal_progress``
adapter with the typed read.
"""
from datetime import date
from decimal import Decimal

from django.test import TestCase

from banking.models import BankAccount, ExchangeRate
from planning.models import FinancialGoal, GoalAllocation
from planning.services import goal_progress, save_allocation
from planning.tests.plan_fixtures import NOVEMBER, PlanSetMixin, build_plan_set
from queries.tests.fixtures import corrupt, exact
from queries.types import OwnershipError


D = Decimal


def brl(value):
    return (value, 'BRL')


class J4Tests(PlanSetMixin, TestCase):
    def plan(self):
        [plan] = self.reader().goals().rows
        return plan

    def test_before_the_change(self):
        plan = self.plan()
        self.assertEqual((plan.goal_id, str(plan.name), plan.currency), (self.s.goal.pk, 'Emergency fund', 'BRL'))
        self.assertEqual([exact(plan.backed), exact(plan.target), exact(plan.remaining), exact(plan.contribution)],
                         [brl('300.00'), brl('6000.00'), brl('5700.00'), brl('500.00')])
        self.assertEqual((plan.first_month, plan.months_until_target), (NOVEMBER, 12))
        self.assertEqual(exact(plan.required_monthly), brl('475.00'))
        self.assertEqual((plan.months_needed, plan.projected_month, plan.status, plan.months_late),
                         (12, date(2027, 10, 1), 'on_time', 0))
        self.assertEqual(exact(plan.reserved_this_month), brl('0.00'))
        self.assertEqual(exact(plan.unreserved_this_month), brl('500.00'))
        [source] = plan.sources
        self.assertEqual((source.account_id, exact(source.declared), exact(source.backed)),
                         (self.s.checking.pk, brl('300.00'), brl('300.00')))

    def test_after_the_contribution_changes_to_400(self):
        FinancialGoal.objects.filter(pk=self.s.goal.pk).update(monthly_contribution=D('400.00'))
        plan = self.plan()
        self.assertEqual((plan.months_needed, plan.projected_month, plan.status, plan.months_late),
                         (15, date(2028, 1, 1), 'late', 3))
        self.assertEqual(exact(plan.required_monthly), brl('475.00'))

    def test_required_monthly_rounds_up_to_the_cent(self):
        FinancialGoal.objects.filter(pk=self.s.goal.pk).update(target_amount=D('6000.01'))
        self.assertEqual(exact(self.plan().required_monthly), brl('475.01'))

    def test_the_reserve_memo_counts_only_the_backed_amount(self):
        # D4-02: reserved this month = min(memo, backed). The memo says 500.00,
        # but the sources back only 300.00 (for example, cash was spent after
        # Reserve now), so 200.00 of the contribution is still unreserved.
        FinancialGoal.objects.filter(pk=self.s.goal.pk).update(reserved_month=NOVEMBER, reserved_in_month=D('500.00'))
        plan = self.plan()
        self.assertEqual(exact(plan.backed), brl('300.00'))
        self.assertEqual(exact(plan.reserved_this_month), brl('300.00'))
        self.assertEqual(exact(plan.unreserved_this_month), brl('200.00'))
        self.assertEqual(plan.first_month, NOVEMBER)

    def test_the_adapter_equals_the_typed_read(self):
        [row] = goal_progress(self.s.user)
        plan = self.plan()
        self.assertEqual((row['progress'], row['declared'], row['remaining']),
                         (plan.backed.amount, plan.declared.amount, plan.remaining.amount))


class GoalStatusTests(PlanSetMixin, TestCase):
    def goal(self, **values):
        defaults = {'user': self.s.user, 'name': 'Trip', 'target_amount': D('3000.00'), 'currency': 'BRL',
                    'target_date': date(2027, 6, 30)}
        return FinancialGoal.objects.create(**{**defaults, **values})

    def plans(self):
        return {plan.goal_id: plan for plan in self.reader().goals().rows}

    def test_no_contribution_is_no_plan(self):
        trip = self.goal()
        plan = self.plans()[trip.pk]
        self.assertEqual((plan.status, plan.contribution, plan.projected_month, plan.months_needed),
                         ('no_plan', None, None, None))
        self.assertEqual(exact(plan.required_monthly), brl('375.00'))
        self.assertEqual(exact(plan.unreserved_this_month), brl('0.00'))

    def test_no_target_date(self):
        trip = self.goal(target_date=None, monthly_contribution=D('1000.00'))
        plan = self.plans()[trip.pk]
        self.assertEqual((plan.status, plan.months_needed, plan.projected_month, plan.required_monthly),
                         ('no_date', 3, date(2027, 1, 1), None))

    def test_a_reached_goal(self):
        trip = self.goal(target_amount=D('100.00'), monthly_contribution=D('50.00'))
        save_allocation(GoalAllocation(user=self.s.user, goal=trip, bank_account=self.s.checking, amount=D('100.00')))
        plan = self.plans()[trip.pk]
        self.assertEqual((plan.status, exact(plan.remaining), plan.months_needed), ('reached', brl('0.00'), 0))
        self.assertEqual(exact(plan.unreserved_this_month), brl('0.00'))

    def test_a_missing_rate_is_partial_never_zero(self):
        dollars = BankAccount.objects.create(user=self.s.user, bank=self.s.bank, name='Dollars', currency='USD',
                                             opening_balance=D('100.00'), opening_date=date(2026, 10, 1))
        trip = self.goal(monthly_contribution=D('100.00'))
        rate = ExchangeRate.objects.create(user=self.s.user, from_currency='USD', to_currency='BRL', rate=D('5'),
                                           effective_date=date(2026, 10, 1))
        save_allocation(GoalAllocation(user=self.s.user, goal=trip, bank_account=dollars, amount=D('100.00')))
        self.assertEqual(exact(self.plans()[trip.pk].backed), brl('500.00'))
        rate.delete()
        plan = self.plans()[trip.pk]
        self.assertEqual(plan.status, 'partial')
        self.assertEqual((plan.backed, plan.remaining, plan.required_monthly, plan.projected_month),
                         (None, None, None, None))
        self.assertEqual(plan.completeness.missing_currencies, ('USD',))
        self.assertIn('USD', self.reader().goals().completeness.missing_currencies)

    def test_archived_goals_only_on_request(self):
        trip = self.goal(is_archived=True)
        self.assertNotIn(trip.pk, self.plans())
        self.assertIn(trip.pk, {plan.goal_id for plan in self.reader().goals(include_archived=True).rows})

    def test_an_allocation_of_another_owner_is_not_read(self):
        other = build_plan_set('plan-goal-other')
        corrupt(GoalAllocation, other.allocation.pk, goal=self.s.goal)
        [plan] = self.reader().goals().rows
        self.assertEqual([source.allocation_id for source in plan.sources], [self.s.allocation.pk])

    def test_an_allocation_on_another_owners_account_is_refused(self):
        other = build_plan_set('plan-goal-account')
        corrupt(GoalAllocation, self.s.allocation.pk, bank_account=other.checking)
        with self.assertRaises(OwnershipError):
            self.reader().goals()
