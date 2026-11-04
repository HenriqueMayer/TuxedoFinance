# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Plan settings (``planning.plan_settings``): model rules, range overlap, both scopes and the category hook.

The scope rules are decision D4-03. J3 (design-4 section 4) checks that a
change "from December on" leaves November unchanged. A record snapshot
shows that the services write no financial rows.
"""
from datetime import date
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase

from categories.models import Category
from planning.models import CategoryBudget, FinancialGoal, SignalSettings, SpendingTarget
from planning.plan_settings import (
    LimitChange, effective_limits, effective_target, save_month_plan, set_category_limit,
    set_goal_contribution, set_spending_target,
)
from planning.tests.plan_fixtures import DECEMBER, NOVEMBER, PlanSetMixin, build_plan_set, record_counts


D = Decimal
OCTOBER = date(2026, 10, 1)
JANUARY = date(2027, 1, 1)
FEBRUARY = date(2027, 2, 1)


def ranges(rows):
    return [(getattr(row, 'start_month', None) or row.month, row.end_month, row.amount) for row in rows]


class ModelRuleTests(PlanSetMixin, TestCase):
    def test_database_constraints(self):
        with transaction.atomic(), self.assertRaises(IntegrityError):
            CategoryBudget.objects.create(user=self.s.user, category=self.s.groceries, month=DECEMBER,
                                          end_month=NOVEMBER, amount=D('1'))
        with transaction.atomic(), self.assertRaises(IntegrityError):
            SpendingTarget.objects.create(user=self.s.user, start_month=NOVEMBER, amount=D('1'))
        with transaction.atomic(), self.assertRaises(IntegrityError):
            SpendingTarget.objects.create(user=self.s.user, start_month=JANUARY, amount=D('0'))
        with transaction.atomic(), self.assertRaises(IntegrityError):
            FinancialGoal.objects.filter(pk=self.s.goal.pk).update(monthly_contribution=D('0'))

    def test_months_are_first_days_and_ranges_are_ordered(self):
        target = SpendingTarget(user=self.s.user, start_month=date(2027, 1, 2), amount=D('1'))
        with self.assertRaises(ValidationError) as error:
            target.full_clean()
        self.assertIn('start_month', error.exception.message_dict)
        budget = CategoryBudget(user=self.s.user, category=self.s.groceries, month=DECEMBER, end_month=NOVEMBER,
                                amount=D('1'))
        with self.assertRaises(ValidationError) as error:
            budget.full_clean()
        self.assertIn('end_month', error.exception.message_dict)

    def test_target_ranges_do_not_overlap_in_any_currency(self):
        later = SpendingTarget(user=self.s.user, start_month=FEBRUARY, currency='USD', amount=D('1'))
        with self.assertRaises(ValidationError) as error:
            later.full_clean()
        self.assertIn('start_month', error.exception.message_dict)
        earlier = SpendingTarget(user=self.s.user, start_month=OCTOBER, end_month=OCTOBER, amount=D('1'))
        earlier.full_clean()

    def test_limit_ranges_of_a_category_family_do_not_overlap(self):
        CategoryBudget.objects.create(user=self.s.user, category=self.s.restaurants, month=NOVEMBER, amount=D('600'))
        child = Category.objects.create(user=self.s.user, name='Delivery', transaction_type='EXPENSE',
                                        parent_category=self.s.restaurants)
        # The open November limit of the parent covers 2027 too.
        for month, end in [(FEBRUARY, None), (OCTOBER, NOVEMBER), (OCTOBER, None)]:
            with self.assertRaises(ValidationError):
                CategoryBudget(user=self.s.user, category=child, month=month, end_month=end, amount=D('1')).full_clean()
        CategoryBudget(user=self.s.user, category=child, month=OCTOBER, end_month=OCTOBER, amount=D('1')).full_clean()
        CategoryBudget(user=self.s.user, category=child, month=FEBRUARY, currency='USD', amount=D('1')).full_clean()

    def test_effective_rows(self):
        self.assertEqual(effective_target(self.s.user, DECEMBER), self.s.target)
        self.assertIsNone(effective_target(self.s.user, OCTOBER))
        budget = CategoryBudget.objects.create(user=self.s.user, category=self.s.groceries, month=NOVEMBER,
                                               end_month=DECEMBER, amount=D('1000'))
        self.assertEqual(effective_limits(self.s.user, date(2026, 12, 15)), [budget])
        self.assertEqual(effective_limits(self.s.user, JANUARY), [])

    def test_goalbehind_is_on_by_default(self):
        self.assertTrue(SignalSettings(user=self.s.user).goalbehind_enabled)


class ForwardScopeTests(PlanSetMixin, TestCase):
    def targets(self):
        return ranges(SpendingTarget.objects.filter(user=self.s.user))

    def test_a_change_from_a_later_month_closes_the_current_row(self):
        self.assertTrue(set_spending_target(self.s.user, JANUARY, D('4000'), scope='forward'))
        self.assertEqual(self.targets(), [(NOVEMBER, DECEMBER, D('5000.00')), (JANUARY, None, D('4000'))])
        self.assertEqual(effective_target(self.s.user, DECEMBER).amount, D('5000.00'))

    def test_a_change_in_the_first_month_updates_the_row_and_deletes_later_rows(self):
        set_spending_target(self.s.user, FEBRUARY, D('4000'), scope='forward')
        set_spending_target(self.s.user, NOVEMBER, D('4500'), scope='forward')
        self.assertEqual(self.targets(), [(NOVEMBER, None, D('4500'))])

    def test_none_removes_from_the_month_on(self):
        set_spending_target(self.s.user, JANUARY, None, scope='forward')
        self.assertEqual(self.targets(), [(NOVEMBER, DECEMBER, D('5000.00'))])
        set_spending_target(self.s.user, NOVEMBER, None, scope='forward')
        self.assertEqual(self.targets(), [])

    def test_an_equal_value_writes_nothing(self):
        before = SpendingTarget.objects.get(pk=self.s.target.pk).updated_at
        self.assertFalse(set_spending_target(self.s.user, DECEMBER, D('5000.00'), currency='BRL', scope='forward'))
        self.assertEqual(SpendingTarget.objects.get(pk=self.s.target.pk).updated_at, before)

    def test_a_new_currency_is_a_new_value(self):
        self.assertTrue(set_spending_target(self.s.user, DECEMBER, D('5000.00'), currency='USD', scope='forward'))
        self.assertEqual(effective_target(self.s.user, DECEMBER).currency, 'USD')
        self.assertEqual(effective_target(self.s.user, NOVEMBER).currency, 'BRL')

    def test_the_default_currency_is_the_base_currency(self):
        set_spending_target(self.s.user, JANUARY, D('10'), scope='forward')
        self.assertEqual(effective_target(self.s.user, JANUARY).currency, 'BRL')


class MonthScopeTests(PlanSetMixin, TestCase):
    def targets(self):
        return ranges(SpendingTarget.objects.filter(user=self.s.user))

    def test_only_this_month_splits_the_row(self):
        self.assertTrue(set_spending_target(self.s.user, DECEMBER, D('7000'), scope='month'))
        self.assertEqual(self.targets(), [
            (NOVEMBER, NOVEMBER, D('5000.00')), (DECEMBER, DECEMBER, D('7000')), (JANUARY, None, D('5000.00'))])
        for month, amount in [(NOVEMBER, D('5000.00')), (DECEMBER, D('7000')), (date(2030, 1, 1), D('5000.00'))]:
            self.assertEqual(effective_target(self.s.user, month).amount, amount)

    def test_only_the_first_month_keeps_the_row_and_adds_a_tail(self):
        set_spending_target(self.s.user, NOVEMBER, D('6000'), scope='month')
        self.assertEqual(self.targets(), [(NOVEMBER, NOVEMBER, D('6000')), (DECEMBER, None, D('5000.00'))])

    def test_none_leaves_a_gap(self):
        set_spending_target(self.s.user, DECEMBER, None, scope='month')
        self.assertEqual(self.targets(), [(NOVEMBER, NOVEMBER, D('5000.00')), (JANUARY, None, D('5000.00'))])
        self.assertIsNone(effective_target(self.s.user, DECEMBER))

    def test_a_month_without_a_row_gets_a_row_of_one_month(self):
        set_spending_target(self.s.user, OCTOBER, D('100'), scope='month')
        self.assertEqual(self.targets()[0], (OCTOBER, OCTOBER, D('100')))
        self.assertFalse(set_spending_target(self.s.user, date(2026, 9, 1), None, scope='month'))

    def test_an_unknown_scope_is_refused(self):
        with self.assertRaises(ValueError):
            set_spending_target(self.s.user, DECEMBER, D('1'), scope='always')

    def test_an_equal_value_in_one_month_writes_nothing(self):
        budget = CategoryBudget.objects.create(user=self.s.user, category=self.s.restaurants, month=NOVEMBER,
                                               currency='BRL', amount=D('600.00'))
        before = CategoryBudget.objects.get(pk=budget.pk).updated_at
        self.assertFalse(set_category_limit(self.s.user, self.s.restaurants, 'BRL', DECEMBER, D('600.00'), scope='month'))
        self.assertEqual(ranges(CategoryBudget.objects.filter(user=self.s.user)), [(NOVEMBER, None, D('600.00'))])
        self.assertEqual(CategoryBudget.objects.get(pk=budget.pk).updated_at, before)
        self.assertFalse(set_spending_target(self.s.user, DECEMBER, D('5000.00'), currency='BRL', scope='month'))
        self.assertEqual(self.targets(), [(NOVEMBER, None, D('5000.00'))])


class J3LimitSettingsTests(PlanSetMixin, TestCase):
    def limits(self):
        return ranges(CategoryBudget.objects.filter(user=self.s.user, category=self.s.restaurants))

    def test_from_december_on_leaves_november_unchanged(self):
        set_category_limit(self.s.user, self.s.restaurants, 'BRL', NOVEMBER, D('600.00'), scope='forward')
        [november] = effective_limits(self.s.user, NOVEMBER)
        self.assertEqual(effective_limits(self.s.user, DECEMBER), [november])
        self.assertEqual(CategoryBudget.objects.filter(user=self.s.user).count(), 1)
        before = self.reader().plan_month().limits
        set_category_limit(self.s.user, self.s.restaurants, 'BRL', DECEMBER, D('700.00'), scope='forward')
        self.assertEqual(self.limits(), [(NOVEMBER, NOVEMBER, D('600.00')), (DECEMBER, None, D('700.00'))])
        self.assertEqual(self.reader().plan_month().limits[0].to_json() | {'end_month': None},
                         before[0].to_json() | {'end_month': None})
        self.assertEqual(effective_limits(self.s.user, DECEMBER)[0].amount, D('700.00'))

    def test_a_limit_of_another_owners_category_is_refused(self):
        other = build_plan_set('plan-settings-other')
        with self.assertRaises(ValidationError):
            set_category_limit(self.s.user, other.restaurants, 'BRL', NOVEMBER, D('1'), scope='forward')
        self.assertFalse(CategoryBudget.objects.exists())

    def test_a_family_overlap_is_refused(self):
        child = Category.objects.create(user=self.s.user, name='Delivery', transaction_type='EXPENSE',
                                        parent_category=self.s.restaurants)
        set_category_limit(self.s.user, self.s.restaurants, 'BRL', DECEMBER, D('600.00'), scope='forward')
        with self.assertRaises(ValidationError):
            set_category_limit(self.s.user, child, 'BRL', FEBRUARY, D('100.00'), scope='month')
        set_category_limit(self.s.user, child, 'BRL', NOVEMBER, D('100.00'), scope='month')
        self.assertEqual(CategoryBudget.objects.filter(category=child).count(), 1)


class SaveMonthPlanTests(PlanSetMixin, TestCase):
    def test_one_save_writes_plan_settings_only(self):
        before = record_counts()
        save_month_plan(
            self.s.user, DECEMBER, target=D('4800.00'), target_scope='forward',
            limits=[LimitChange(self.s.restaurants, 'BRL', D('600.00')), LimitChange(self.s.groceries, 'BRL', D('900'))],
            limit_scope='month', contributions={self.s.goal.pk: D('400.00')})
        self.assertEqual(record_counts(), before)
        self.assertEqual(effective_target(self.s.user, DECEMBER).amount, D('4800.00'))
        self.assertEqual(effective_target(self.s.user, NOVEMBER).amount, D('5000.00'))
        self.assertEqual(sorted(row.amount for row in effective_limits(self.s.user, DECEMBER)), [D('600.00'), D('900')])
        self.assertEqual(effective_limits(self.s.user, JANUARY), [])
        self.assertEqual(FinancialGoal.objects.get(pk=self.s.goal.pk).monthly_contribution, D('400.00'))

    def test_an_invalid_row_rolls_back_the_whole_save(self):
        other = build_plan_set('plan-save-other')
        with self.assertRaises(ValidationError):
            save_month_plan(
                self.s.user, DECEMBER, target=D('1.00'), target_scope='forward',
                limits=[LimitChange(self.s.restaurants, 'BRL', D('600.00'))], limit_scope='forward',
                contributions={other.goal.pk: D('1.00')})
        self.assertEqual(effective_target(self.s.user, DECEMBER).amount, D('5000.00'))
        self.assertFalse(CategoryBudget.objects.filter(user=self.s.user).exists())

    def test_contributions(self):
        self.assertFalse(set_goal_contribution(self.s.goal, D('500.00')))
        self.assertTrue(set_goal_contribution(self.s.goal, None))
        self.assertIsNone(FinancialGoal.objects.get(pk=self.s.goal.pk).monthly_contribution)
        with self.assertRaises(ValidationError):
            set_goal_contribution(self.s.goal, D('-1'))


class CategoryHookTests(PlanSetMixin, TestCase):
    """``Category.clean`` calls the budget check through ``categories.hierarchy`` (decision D4-17)."""

    def test_a_move_into_an_overlapping_range_is_refused(self):
        CategoryBudget.objects.create(user=self.s.user, category=self.s.restaurants, month=NOVEMBER, amount=D('600'))
        CategoryBudget.objects.create(user=self.s.user, category=self.s.groceries, month=FEBRUARY, amount=D('600'))
        self.s.groceries.parent_category = self.s.restaurants
        with self.assertRaises(ValidationError) as error:
            self.s.groceries.full_clean()
        self.assertIn('parent_category', error.exception.message_dict)

    def test_a_move_beside_a_closed_range_is_allowed(self):
        CategoryBudget.objects.create(user=self.s.user, category=self.s.restaurants, month=NOVEMBER,
                                      end_month=DECEMBER, amount=D('600'))
        CategoryBudget.objects.create(user=self.s.user, category=self.s.groceries, month=FEBRUARY, amount=D('600'))
        self.s.groceries.parent_category = self.s.restaurants
        self.s.groceries.full_clean()

    def test_income_reclassification_is_refused(self):
        CategoryBudget.objects.create(user=self.s.user, category=self.s.restaurants, month=NOVEMBER, amount=D('600'))
        self.s.restaurants.transaction_type = 'INCOME'
        with self.assertRaises(ValidationError) as error:
            self.s.restaurants.full_clean()
        self.assertIn('transaction_type', error.exception.message_dict)

    def test_the_hook_is_registered_once(self):
        from categories import hierarchy
        from planning.services import validate_budget_category_change
        self.assertEqual(hierarchy._change_validators.count(validate_budget_category_change), 1)
        hierarchy.register_change_validator(validate_budget_category_change)
        self.assertEqual(hierarchy._change_validators.count(validate_budget_category_change), 1)
