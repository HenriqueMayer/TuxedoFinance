# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Edit plan (``planning:edit``) on data set S: J3, both scopes, recovery and the native POST.

The clock is fixed on 2026-11-10. Every POST is a plain form submission,
as a browser without JavaScript sends it.
"""
from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from categories.models import Category
from planning.models import CategoryBudget, FinancialGoal, SpendingTarget
from planning.plan_settings import effective_limits, effective_target
from planning.tests.plan_fixtures import DECEMBER, NOVEMBER, PlanSetMixin, record_counts
from planning.tests.plan_views import no_writes


D = Decimal


class EditPlanPosts(PlanSetMixin):
    """Data set S, a signed-in owner and the native POST of Edit plan."""

    def setUp(self):
        self.client.force_login(self.s.user)

    def form_data(self, month='2026-11', *, target='5000.00', target_scope='forward', limit_scope='forward',
                  limits=(), saved=(), contributions=None, **extra):
        """Return the POST of the form as the page renders it; ``limits`` are new rows (category, amount)."""
        data = {'month': month, 'target_amount': target, 'target_currency': 'BRL', 'target_scope': target_scope,
                'limit_scope': limit_scope, 'save': '1'}
        # A saved row posts the version key that the page rendered (the current limits by position).
        keys = self.limit_keys(month)
        saved = [{'key': keys[index] if index < len(keys) else '', **row} for index, row in enumerate(saved)]
        rows = list(saved) + [{'category': category.pk, 'currency': 'BRL', 'amount': amount}
                              for category, amount in limits]
        rows.append({'category': '', 'currency': 'BRL', 'amount': ''})
        data.update({'limits-TOTAL_FORMS': str(len(rows)), 'limits-INITIAL_FORMS': str(len(saved)),
                     'limits-MIN_NUM_FORMS': '0', 'limits-MAX_NUM_FORMS': '60'})
        for index, row in enumerate(rows):
            data.update({f'limits-{index}-{name}': value for name, value in row.items()})
        goals = contributions if contributions is not None else {self.s.goal.pk: '500.00'}
        data.update({'contributions-TOTAL_FORMS': str(len(goals)), 'contributions-INITIAL_FORMS': str(len(goals)),
                     'contributions-MIN_NUM_FORMS': '0', 'contributions-MAX_NUM_FORMS': '200'})
        for index, (goal_id, amount) in enumerate(goals.items()):
            data.update({f'contributions-{index}-goal': str(goal_id), f'contributions-{index}-amount': amount})
        data.update(extra)
        return data

    def limit_keys(self, month):
        """Return the hidden limit keys that Edit plan renders for ``month``, in row order."""
        response = self.client.get(reverse('planning:edit'), {'month': month})
        return [form['key'].value() for form in response.context['limit_forms'].initial_forms]

    def post(self, data, **query):
        url = reverse('planning:edit') + ('?' + '&'.join(f'{k}={v}' for k, v in query.items()) if query else '')
        return self.client.post(url, data)


class EditPlanViewTests(EditPlanPosts, TestCase):
    def test_get_shows_the_current_plan_and_writes_nothing(self):
        before = record_counts()
        with no_writes(self):
            response = self.client.get(reverse('planning:edit'), {'month': '2026-11'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(record_counts(), before)
        self.assertEqual(response.context['form']['target_amount'].value(), D('5000.00'))
        self.assertContains(response, 'Plan for November 2026')
        self.assertContains(response, 'name="target_scope" value="forward"')
        self.assertContains(response, 'name="month" value="2026-11"')
        self.assertContains(response, 'Emergency fund, BRL per month')
        self.assertContains(response, 'novalidate')
        self.assertContains(response, 'autocomplete="off"')
        # The empty limit row has its own stable search input identity.
        self.assertContains(response, 'data-search-id="limits-0-category-search"')

    def test_j3_a_forward_limit_applies_in_december_without_a_copy(self):
        response = self.post(self.form_data(limits=[(self.s.restaurants, '600.00')]))
        self.assertRedirects(response, reverse('planning:index') + '?month=2026-11', fetch_redirect_response=False)
        [row] = CategoryBudget.objects.filter(user=self.s.user)
        self.assertEqual((row.month, row.end_month, row.amount), (NOVEMBER, None, D('600.00')))
        self.assertEqual([budget.pk for budget in effective_limits(self.s.user, DECEMBER)], [row.pk])
        page = self.client.get(reverse('planning:index'))
        [limit] = page.context['plan'].limits
        self.assertEqual((limit.used.amount, limit.remaining.amount, limit.over), (D('640.00'), D('-40.00'), True))

    def test_j3_a_change_from_december_on_leaves_november_unchanged(self):
        budget = CategoryBudget.objects.create(user=self.s.user, category=self.s.restaurants, month=NOVEMBER,
                                               currency='BRL', amount=D('600.00'))
        saved = [{'amount': '700.00'}]
        response = self.post(self.form_data('2026-12', saved=saved))
        self.assertEqual(response.status_code, 302, response.context and response.context['form'].errors)
        budget.refresh_from_db()
        self.assertEqual((budget.month, budget.end_month, budget.amount), (NOVEMBER, NOVEMBER, D('600.00')))
        [december] = effective_limits(self.s.user, DECEMBER)
        self.assertEqual((december.month, december.end_month, december.amount), (DECEMBER, None, D('700.00')))
        november = self.client.get(reverse('planning:index')).context['plan']
        self.assertEqual(november.limits[0].limit.amount, D('600.00'))

    def test_only_this_month_splits_the_target(self):
        response = self.post(self.form_data('2026-12', target='4000.00', target_scope='month'))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(effective_target(self.s.user, NOVEMBER).amount, D('5000.00'))
        self.assertEqual(effective_target(self.s.user, DECEMBER).amount, D('4000.00'))
        self.assertEqual(effective_target(self.s.user, date(2027, 1, 1)).amount, D('5000.00'))

    def test_an_empty_target_removes_it_from_the_month_on(self):
        self.post(self.form_data('2026-12', target=''))
        self.assertEqual(effective_target(self.s.user, NOVEMBER).amount, D('5000.00'))
        self.assertIsNone(effective_target(self.s.user, DECEMBER))

    def test_an_unchanged_target_keeps_later_target_rows(self):
        # A limit-only save must not apply the forward scope to the target.
        SpendingTarget.objects.filter(user=self.s.user).update(end_month=NOVEMBER)
        later = SpendingTarget.objects.create(user=self.s.user, start_month=date(2027, 1, 1), currency='BRL',
                                              amount=D('4500.00'))
        self.post(self.form_data(limits=[(self.s.groceries, '1000.00')]))
        self.assertTrue(SpendingTarget.objects.filter(pk=later.pk).exists())
        self.assertEqual(effective_target(self.s.user, NOVEMBER).amount, D('5000.00'))

    def test_removing_a_saved_limit_with_the_month_scope_leaves_a_gap(self):
        CategoryBudget.objects.create(user=self.s.user, category=self.s.restaurants, month=NOVEMBER,
                                      currency='BRL', amount=D('600.00'))
        self.post(self.form_data('2026-12', limit_scope='month', saved=[{'amount': '600.00', 'remove': 'on'}]))
        self.assertEqual(effective_limits(self.s.user, DECEMBER), [])
        self.assertEqual(len(effective_limits(self.s.user, NOVEMBER)), 1)
        self.assertEqual(len(effective_limits(self.s.user, date(2027, 1, 1))), 1)

    def test_a_contribution_change_has_no_scope(self):
        self.post(self.form_data(contributions={self.s.goal.pk: '400.00'}))
        self.assertEqual(FinancialGoal.objects.get(pk=self.s.goal.pk).monthly_contribution, D('400.00'))
        self.post(self.form_data(contributions={self.s.goal.pk: ''}))
        self.assertIsNone(FinancialGoal.objects.get(pk=self.s.goal.pk).monthly_contribution)

    def test_save_writes_plan_settings_only(self):
        before = record_counts()
        self.post(self.form_data(target='4800.00', limits=[(self.s.restaurants, '600.00')],
                                 contributions={self.s.goal.pk: '450.00'}))
        self.assertEqual(record_counts(), before)

    def test_invalid_values_render_errors_and_keep_the_posted_values(self):
        response = self.post(self.form_data(target='-1', limits=[(self.s.restaurants, '')]))
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context['form'].errors['target_amount'])
        self.assertTrue(response.context['limit_forms'].forms[0].errors['amount'])
        self.assertContains(response, 'value="-1"')
        self.assertContains(response, 'Emergency fund, BRL per month')
        self.assertContains(response, 'aria-invalid="true"')
        self.assertEqual(effective_target(self.s.user, NOVEMBER).amount, D('5000.00'))
        self.assertFalse(CategoryBudget.objects.exists())

    def test_overlapping_family_limits_roll_back_the_whole_save(self):
        child = Category.objects.create(user=self.s.user, name='Lunch', transaction_type='EXPENSE',
                                        parent_category=self.s.restaurants)
        response = self.post(self.form_data(target='4000.00', limits=[(self.s.restaurants, '600.00'),
                                                                       (child, '100.00')]))
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context['form'].non_field_errors())
        self.assertFalse(CategoryBudget.objects.exists())
        self.assertEqual(effective_target(self.s.user, NOVEMBER).amount, D('5000.00'))

    def test_a_repeated_category_is_refused(self):
        response = self.post(self.form_data(limits=[(self.s.restaurants, '600.00'), (self.s.restaurants, '50.00')]))
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context['limit_forms'].forms[1].errors['category'])

    def test_add_another_limit_renders_one_more_row_without_saving(self):
        data = self.form_data(target='4000.00', add_limit='1')
        data.pop('save')
        response = self.post(data)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.context['limit_forms'].forms), 2)
        self.assertEqual(effective_target(self.s.user, NOVEMBER).amount, D('5000.00'))
        self.assertContains(response, 'value="4000.00"')

    def test_another_owner_cannot_use_my_category_or_goal(self):
        other = get_user_model().objects.create_user('plan-intruder', password='Isolated-plan-test-password-43')
        self.client.force_login(other)
        response = self.post(self.form_data(limits=[(self.s.restaurants, '600.00')],
                                            contributions={self.s.goal.pk: '1.00'}))
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context['limit_forms'].forms[0].errors['category'])
        self.assertTrue(response.context['contribution_forms'].non_form_errors())
        self.assertEqual(FinancialGoal.objects.get(pk=self.s.goal.pk).monthly_contribution, D('500.00'))
        self.assertFalse(CategoryBudget.objects.exists())
        self.assertFalse(SpendingTarget.objects.filter(user=other).exists())

    def test_a_tampered_month_is_refused(self):
        response = self.post(self.form_data('2026-13'))
        self.assertEqual(response.status_code, 400)
        self.assertEqual(effective_target(self.s.user, NOVEMBER).amount, D('5000.00'))

    def test_save_and_cancel_keep_a_validated_local_origin(self):
        response = self.post(self.form_data(target='4900.00', next='/planning/?month=2026-11'))
        self.assertEqual(response['Location'], '/planning/?month=2026-11')
        response = self.post(self.form_data(target='4800.00', next='https://example.test/'))
        self.assertEqual(response['Location'], reverse('planning:index') + '?month=2026-11')
        page = self.client.get(reverse('planning:edit') + '?month=2026-12&next=/planning/goals/')
        self.assertEqual(page.context['cancel_url'], '/planning/goals/')


class EditPlanConcurrencyTests(EditPlanPosts, TestCase):
    """Saved rows match the current limits only through their posted version keys."""

    def setUp(self):
        super().setUp()
        self.groceries = CategoryBudget.objects.create(user=self.s.user, category=self.s.groceries, month=NOVEMBER,
                                                       currency='BRL', amount=D('1000.00'))
        self.restaurants = CategoryBudget.objects.create(user=self.s.user, category=self.s.restaurants,
                                                         month=NOVEMBER, currency='BRL', amount=D('600.00'))

    def limits(self, month=NOVEMBER):
        return {(row.category.name, row.amount) for row in effective_limits(self.s.user, month)}

    def test_a_stale_form_is_refused_and_writes_nothing(self):
        # The page shows Groceries 1000 and Restaurants 600; then another tab adds Other 300.
        keys = self.limit_keys('2026-11')
        CategoryBudget.objects.create(user=self.s.user, category=self.s.other, month=NOVEMBER, currency='BRL',
                                      amount=D('300.00'))
        data = self.form_data(target='4000.00', limits=[(self.s.shopping, '50.00')],
                              saved=[{'amount': '1000.00', 'key': keys[0]}, {'amount': '600.00', 'key': keys[1]}])
        response = self.post(data)
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context['limits_stale'])
        self.assertContains(response, 'data-plan-limits-stale')
        self.assertContains(response, 'data-unsaved-preview')
        self.assertEqual(self.limits(), {('Groceries', D('1000.00')), ('Other', D('300.00')),
                                         ('Restaurants', D('600.00'))})
        self.assertEqual(effective_target(self.s.user, NOVEMBER).amount, D('5000.00'))
        # The current limits render with their current keys; the posted target stays in the form.
        self.assertEqual(len(response.context['limit_forms'].initial_forms), 3)
        self.assertContains(response, 'value="4000.00"')

    def test_a_limit_changed_elsewhere_is_refused(self):
        keys = self.limit_keys('2026-11')
        CategoryBudget.objects.filter(pk=self.restaurants.pk).update(amount=D('650.00'))
        response = self.post(self.form_data(saved=[{'amount': '1000.00', 'key': keys[0]},
                                                   {'amount': '600.00', 'key': keys[1]}]))
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context['limits_stale'])
        self.assertEqual(CategoryBudget.objects.get(pk=self.restaurants.pk).amount, D('650.00'))

    def test_a_current_form_saves_by_its_keys(self):
        response = self.post(self.form_data(saved=[{'amount': '900.00'}, {'amount': '600.00'}]))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.limits(), {('Groceries', D('900.00')), ('Restaurants', D('600.00'))})

    def test_an_unchanged_limit_keeps_later_limit_rows(self):
        # Restaurants: 600 in November and December, 800 from January on.
        CategoryBudget.objects.filter(pk=self.restaurants.pk).update(end_month=DECEMBER)
        later = CategoryBudget.objects.create(user=self.s.user, category=self.s.restaurants,
                                              month=date(2027, 1, 1), currency='BRL', amount=D('800.00'))
        # A December save that changes only the target posts the unchanged limit rows.
        response = self.post(self.form_data('2026-12', target='4000.00',
                                            saved=[{'amount': '1000.00'}, {'amount': '600.00'}]))
        self.assertEqual(response.status_code, 302)
        self.restaurants.refresh_from_db()
        self.assertEqual((self.restaurants.month, self.restaurants.end_month, self.restaurants.amount),
                         (NOVEMBER, DECEMBER, D('600.00')))
        self.assertTrue(CategoryBudget.objects.filter(pk=later.pk, amount=D('800.00')).exists())
        self.assertEqual(CategoryBudget.objects.filter(user=self.s.user).count(), 3)

    def test_a_rendered_post_keeps_the_departure_warning(self):
        page = self.client.get(reverse('planning:edit'), {'month': '2026-11'})
        self.assertNotContains(page, 'data-unsaved-preview')
        data = self.form_data(target='4321.00', add_limit='1')
        data.pop('save')
        response = self.post(data)
        self.assertContains(response, 'data-unsaved-preview')
        self.assertContains(response, 'value="4321.00"')
        invalid = self.post(self.form_data(target='-1', saved=[{'amount': '1000.00'}, {'amount': '600.00'}]))
        self.assertFalse(invalid.context['limits_stale'])
        self.assertEqual(invalid.status_code, 200)
        self.assertNotContains(invalid, 'data-unsaved-preview')
