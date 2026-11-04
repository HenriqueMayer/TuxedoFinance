# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Attention review and settings views (decision D4-15) on data set S.

The clock is fixed on 2026-11-10. A review POST changes only the owner's
decision; a settings save changes only the Plan attention rules.
"""
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from planning.attention import LIMITS_NOTICE_KEY
from planning.models import CategoryBudget, SignalDecision, SignalSettings
from planning.tests.plan_fixtures import NOVEMBER, PlanSetMixin, record_counts
from planning.tests.plan_views import no_writes


D = Decimal


class AttentionViewTests(PlanSetMixin, TestCase):
    def setUp(self):
        self.client.force_login(self.s.user)
        CategoryBudget.objects.create(user=self.s.user, category=self.s.restaurants, month=NOVEMBER, currency='BRL',
                                      amount=D('600.00'))

    def item_key(self):
        [item] = self.client.get(reverse('planning:index')).context['attention'].items
        return item.key

    def review(self, action, key, **values):
        return self.client.post(reverse('planning:attention_review'),
                                {'action': action, 'key': key, 'month': '2026-11', **values})

    def test_acknowledge_dismiss_and_reopen_change_only_the_decision(self):
        key = self.item_key()
        before = record_counts()
        response = self.review('ACK', key, next='/planning/?month=2026-11')
        self.assertEqual(response['Location'], '/planning/?month=2026-11')
        self.assertEqual(SignalDecision.objects.get(user=self.s.user, key=key).action, 'ACK')
        page = self.client.get(reverse('planning:index'))
        self.assertEqual(page.context['open_items'], ())
        self.assertContains(page, 'data-plan-reviewed')
        self.review('DISMISS', key)
        self.assertEqual(SignalDecision.objects.get(user=self.s.user, key=key).action, 'DISMISS')
        self.review('REOPEN', key)
        self.assertFalse(SignalDecision.objects.filter(user=self.s.user, key=key).exists())
        self.assertEqual(record_counts(), before)

    def test_the_notice_is_dismissed_by_post_only(self):
        with no_writes(self):
            self.client.get(reverse('planning:index'))
        self.assertFalse(SignalDecision.objects.filter(key=LIMITS_NOTICE_KEY).exists())
        self.assertEqual(self.review('DISMISS', LIMITS_NOTICE_KEY).status_code, 302)
        self.assertTrue(SignalDecision.objects.filter(user=self.s.user, key=LIMITS_NOTICE_KEY).exists())
        self.assertEqual(self.review('REOPEN', LIMITS_NOTICE_KEY).status_code, 400)

    def test_the_notice_cannot_be_acknowledged(self):
        # D4-15: a notice has only Dismiss.
        self.assertEqual(self.review('ACK', LIMITS_NOTICE_KEY).status_code, 400)
        self.assertFalse(SignalDecision.objects.filter(key=LIMITS_NOTICE_KEY).exists())

    def test_unknown_keys_actions_and_other_owners_are_refused(self):
        key = self.item_key()
        self.assertEqual(self.review('ACK', 'budgetoverspend:unknown').status_code, 404)
        self.assertEqual(self.review('DELETE', key).status_code, 400)
        self.assertEqual(self.client.get(reverse('planning:attention_review')).status_code, 405)
        other = get_user_model().objects.create_user('attention-other', password='Isolated-plan-test-password-43')
        self.client.force_login(other)
        self.assertEqual(self.review('ACK', key).status_code, 404)
        self.assertFalse(SignalDecision.objects.exists())

    def test_an_external_next_is_ignored(self):
        response = self.review('ACK', self.item_key(), next='https://example.test/')
        self.assertEqual(response['Location'], reverse('planning:index') + '?month=2026-11')

    def test_settings_get_writes_nothing_and_post_keeps_the_review_list_settings(self):
        with no_writes(self):
            response = self.client.get(reverse('planning:attention_settings'))
        self.assertEqual(response.status_code, 200)
        self.assertFalse(SignalSettings.objects.filter(user=self.s.user).exists())
        self.assertContains(response, 'name="goalbehind_enabled"')
        self.assertNotContains(response, 'name="duplicates_enabled"')
        SignalSettings.objects.create(user=self.s.user, duplicates_enabled=False, duplicate_days=7)
        response = self.client.post(reverse('planning:attention_settings'), {
            'futurecashshortage_enabled': 'on', 'forecast_days': '45', 'next': '/planning/'})
        self.assertEqual(response['Location'], '/planning/')
        settings = SignalSettings.objects.get(user=self.s.user)
        self.assertEqual((settings.budgetoverspend_enabled, settings.futurecashshortage_enabled,
                          settings.goalbehind_enabled, settings.forecast_days, settings.duplicates_enabled,
                          settings.duplicate_days), (False, True, False, 45, False, 7))
        self.assertEqual(self.client.get(reverse('planning:index')).context['attention'].items, ())

    def test_an_invalid_horizon_renders_its_error_and_keeps_the_values(self):
        response = self.client.post(reverse('planning:attention_settings'), {
            'budgetoverspend_enabled': 'on', 'forecast_days': '400'})
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context['form'].errors['forecast_days'])
        self.assertContains(response, 'value="400"')
        self.assertFalse(SignalSettings.objects.filter(user=self.s.user).exists())
