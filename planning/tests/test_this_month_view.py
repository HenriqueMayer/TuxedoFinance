# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""This month (``planning:index``) on data set S: J1, J2 and J8 rendered values, empty states and months.

The clock is fixed on 2026-11-10. The exact amounts come from
``queries/tests/test_plan_month.py``; these tests check that the page shows
them and that a GET writes nothing.
"""
from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
# Amounts render with the application number format (core/formats/en): 3.700,00.
from django.urls import reverse
from django.utils import translation

from planning.models import CategoryBudget, FinancialGoal, SignalDecision, SpendingTarget
from categories.models import Category
from planning.attention import LIMITS_NOTICE_KEY
from planning.plan_settings import effective_limits
from planning.tests.plan_fixtures import DECEMBER, NOVEMBER, PlanSetMixin, record_counts
from planning.tests.plan_views import block_order, no_writes, text_of
from planning.views.this_month import shift_month


D = Decimal
# The phone reading order of docs/v2/plan-area.md#this-month (J8).
READING_ORDER = ['month', 'left-to-spend', 'still-due', 'limits']


class ThisMonthViewTests(PlanSetMixin, TestCase):
    def setUp(self):
        self.client.force_login(self.s.user)

    def page(self, **query):
        with no_writes(self):
            response = self.client.get(reverse('planning:index'), query)
        self.assertEqual(response.status_code, 200)
        return response

    def test_j1_shows_left_to_spend_limited_by_cash_and_writes_nothing(self):
        before = record_counts()
        response = self.page()
        self.assertEqual(record_counts(), before)
        text = text_of(response.content.decode())
        self.assertEqual(response.context['plan'].left_to_spend.amount, D('200.00'))
        self.assertIn('Left to spend in November', text)
        self.assertIn('BRL 200,00', text)
        self.assertIn('Limited by cash. The plan allows BRL 300,00.', text)
        self.assertIn('Lowest point after planned contributions: BRL 200,00 on', text)
        self.assertIn('Projection', text)
        self.assertContains(response, 'data-plan-available-now>BRL 3.700,00<', html=False)
        self.assertContains(response, 'data-plan-due-total>BRL 3.000,00<', html=False)
        self.assertIn('Card A invoice', text)
        self.assertIn('Rent', text)
        self.assertIn('BRL 1.800,00', text)
        self.assertIn('BRL 1.200,00', text)
        self.assertEqual(response.context['month_state'], 'current')

    def test_j2_pix_expense_lowers_left_to_spend_and_a_card_purchase_does_not(self):
        self.s.expense('100.00', self.TODAY)
        response = self.page()
        self.assertEqual(response.context['plan'].left_to_spend.amount, D('100.00'))
        self.assertIn('BRL 100,00', text_of(response.content.decode()))
        self.s.expense('100.00', self.TODAY, channel='CREDIT_CARD')
        response = self.page()
        self.assertEqual(response.context['plan'].left_to_spend.amount, D('100.00'))

    def test_j8_blocks_follow_the_phone_reading_order(self):
        blocks = block_order(self.page().content.decode())
        self.assertEqual(blocks, READING_ORDER)

    def test_j3_an_over_limit_shows_over_and_an_attention_item_with_sources(self):
        CategoryBudget.objects.create(user=self.s.user, category=self.s.restaurants, month=NOVEMBER, currency='BRL',
                                      amount=D('600.00'))
        response = self.page()
        text = text_of(response.content.decode())
        self.assertIn('Restaurants', text)
        self.assertIn('BRL 640,00 / 600,00', text)
        self.assertIn('40,00 over', text)
        self.assertContains(response, 'data-plan-attention-item="budgetoverspend"')
        self.assertContains(response, f'href="/transactions/?category={self.s.restaurants.pk}"')
        # The one-time notice explains the new spending basis.
        self.assertContains(response, 'data-plan-notice')
        december = self.page(month='2026-12')
        self.assertIn('Restaurants', text_of(december.content.decode()))
        self.assertEqual(CategoryBudget.objects.filter(user=self.s.user).count(), 1)

    def test_a_dismissed_notice_does_not_show(self):
        CategoryBudget.objects.create(user=self.s.user, category=self.s.restaurants, month=NOVEMBER, currency='BRL',
                                      amount=D('600.00'))
        SignalDecision.objects.create(user=self.s.user, key=LIMITS_NOTICE_KEY, action='DISMISS')
        self.assertNotContains(self.page(), 'data-plan-notice')

    def test_without_a_target_left_to_spend_uses_cash_and_offers_a_target(self):
        SpendingTarget.objects.filter(user=self.s.user).delete()
        response = self.page()
        text = text_of(response.content.decode())
        self.assertIn('Limited by cash. No spending target applies to this month.', text)
        self.assertIn('Set a spending target', text)
        self.assertContains(response, 'data-plan-no-target')
        self.assertContains(response, 'href="/planning/edit/?month=2026-11&amp;next=%2Fplanning%2F"')

    def test_without_limits_one_line_offers_a_limit(self):
        response = self.page()
        self.assertContains(response, 'data-plan-limits-empty')
        self.assertIn('No category limits for this month. Add a limit', text_of(response.content.decode()))

    def test_without_a_bank_account_only_the_setup_step_renders(self):
        user = get_user_model().objects.create_user('plan-empty', password='Isolated-plan-test-password-43')
        self.client.force_login(user)
        response = self.page()
        self.assertContains(response, 'Add a bank account to plan your month')
        self.assertContains(response, reverse('banking:account_create'))
        self.assertEqual(block_order(response.content.decode()), ['month', 'setup'])
        self.assertNotIn('plan', response.context)

    def test_a_past_month_shows_paid_without_left_to_spend(self):
        response = self.page(month='2026-10')
        self.assertEqual(response.context['month_state'], 'past')
        self.assertIsNone(response.context['plan'].left_to_spend)
        text = text_of(response.content.decode())
        self.assertIn('Spending in October', text)
        self.assertNotIn('Left to spend in October', text)
        self.assertIn('Completed month', text)

    def test_a_future_month_shows_a_projection_and_navigation_stops_at_the_coverage(self):
        response = self.page(month='2026-12')
        self.assertEqual(response.context['month_state'], 'future')
        self.assertEqual(response.context['plan'].month, DECEMBER)
        self.assertIn('Left to spend in December', text_of(response.content.decode()))
        self.assertEqual(response.context['previous_month'], NOVEMBER)
        last = response.context['last_month']
        response = self.page(month=f'{last:%Y-%m}')
        self.assertIsNone(response.context['next_month'])
        self.assertContains(response, 'Projection limit')
        self.assertContains(response, 'Back to this month')

    def test_an_invalid_or_unavailable_month_shows_the_current_month_with_a_notice(self):
        for value in ('2026-13', 'next', '2099-01'):
            with self.subTest(value=value):
                response = self.page(month=value)
                self.assertEqual(response.context['month'], NOVEMBER)
                self.assertContains(response, 'data-plan-month-notice')

    def test_month_links_are_plain_get_links_with_the_month_query(self):
        response = self.page()
        self.assertContains(response, 'href="/planning/?month=2026-10"')
        self.assertContains(response, 'href="/planning/?month=2026-12"')
        self.assertNotContains(response, 'Back to this month')

    def test_the_page_answers_head_and_refuses_post(self):
        self.assertEqual(self.client.head(reverse('planning:index')).status_code, 200)
        self.assertEqual(self.client.post(reverse('planning:index')).status_code, 405)

    def test_another_owner_never_sees_these_amounts(self):
        other = get_user_model().objects.create_user('plan-other', password='Isolated-plan-test-password-43')
        self.client.force_login(other)
        response = self.page()
        self.assertNotContains(response, 'Emergency fund')
        self.assertNotContains(response, 'Card A')

    def test_brazilian_portuguese_keeps_the_reading_order(self):
        with translation.override('pt-br'):
            self.client.cookies['django_language'] = 'pt-br'
            response = self.page()
        self.assertEqual(block_order(response.content.decode()), READING_ORDER)

    def test_anonymous_visitors_sign_in_first(self):
        self.client.logout()
        response = self.client.get(reverse('planning:index'))
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse('accounts:login'), response['Location'])


class ThisMonthBoundTests(PlanSetMixin, TestCase):
    def setUp(self):
        self.client.force_login(self.s.user)

    def test_the_month_before_the_projection_limit_keeps_the_next_arrow(self):
        last = self.client.get(reverse('planning:index')).context['last_month']
        response = self.client.get(reverse('planning:index'), {'month': f'{shift_month(last, -1):%Y-%m}'})
        self.assertEqual(response.context['next_month'], last)
        self.assertContains(response, f'href="/planning/?month={last:%Y-%m}"')
        self.assertNotContains(response, 'Projection limit')


class InlineLimitTests(PlanSetMixin, TestCase):
    """A category limit changes on its own row, from the shown month forward."""

    def setUp(self):
        self.client.force_login(self.s.user)
        self.limit = CategoryBudget.objects.create(user=self.s.user, category=self.s.restaurants, month=NOVEMBER,
                                                   currency='BRL', amount=D('600.00'))
        self.url = reverse('planning:limit_update')

    def data(self, amount='750,50'):
        return {'month': '2026-11', 'category': self.s.restaurants.pk, 'currency': 'BRL', 'amount': amount}

    def value(self, month=NOVEMBER):
        return next(row.amount for row in effective_limits(self.s.user, month))

    def test_the_row_offers_the_limit_as_a_field(self):
        response = self.client.get(reverse('planning:index'))
        self.assertContains(response, f'id="limit-amount-{self.s.restaurants.pk}-BRL"')
        self.assertContains(response, 'value="600,00"')

    def test_a_past_month_has_no_field(self):
        response = self.client.get(reverse('planning:index'), {'month': '2026-10'})
        self.assertNotContains(response, 'id="limit-amount-')

    def test_a_native_save_changes_this_and_later_months_only(self):
        before = record_counts()
        response = self.client.post(self.url, self.data())
        self.assertRedirects(response, reverse('planning:index') + '?month=2026-11', fetch_redirect_response=False)
        self.assertEqual(self.value(), D('750.50'))
        self.assertEqual(self.value(date(2027, 1, 1)), D('750.50'))
        self.assertEqual(record_counts(), before)

    def test_an_htmx_save_answers_the_limits_block(self):
        response = self.client.post(self.url, self.data(), headers={'HX-Request': 'true'})
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'planning/_limits.html')
        self.assertTemplateNotUsed(response, 'base.html')
        self.assertContains(response, 'value="750,50"')

    def test_invalid_amounts_keep_the_text_and_save_nothing(self):
        for amount in ('', '0', '-3', 'abc'):
            for headers in ({}, {'HX-Request': 'true'}):
                with self.subTest(amount=amount, headers=headers):
                    response = self.client.post(self.url, self.data(amount), headers=headers)
                    self.assertEqual(response.status_code, 200)
                    self.assertContains(response, 'Enter a limit greater than zero')
                    self.assertContains(response, 'aria-invalid="true"')
                    self.assertEqual(self.value(), D('600.00'))

    def test_a_category_without_a_limit_or_of_another_owner_is_refused(self):
        other = get_user_model().objects.create_user('limit-other')
        foreign = Category.objects.create(user=other, name='Foreign')
        for category in (foreign.pk, 999999):
            with self.subTest(category=category):
                response = self.client.post(self.url, {**self.data(), 'category': category})
                self.assertEqual(response.status_code, 404)
        self.assertEqual(self.client.get(self.url).status_code, 405)
