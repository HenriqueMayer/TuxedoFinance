# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Saved scenarios of earlier versions: read-only archive, unsupported payloads and Delete."""
from datetime import date

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from planning.tests.plan_fixtures import record_counts
from queries.tests.fixtures import ClockMixin, read_only
from sandbox.models import CashCapture, ScenarioDraft
from sandbox.tests.test_scenario_registry import FIXTURES, USER_PK, load_fixture


class ArchiveTests(ClockMixin, TestCase):
    """Each payload fixture of package 4.2 opens without a server error (D4-11, D4-12)."""

    TODAY = date(2026, 11, 10)

    def setUp(self):
        self.user = get_user_model().objects.create_user('scenario-owner', pk=USER_PK, password='test')
        self.client.force_login(self.user)
        self.drafts = {name: ScenarioDraft.objects.create(user=self.user, kind=fixture['kind'], name=fixture['name'],
                                                          payload=fixture['payload'])
                       for name, fixture in ((name, load_fixture(name)) for name in FIXTURES)}

    def test_every_fixture_opens_and_writes_nothing(self):
        before = record_counts()
        for name, draft in self.drafts.items():
            with self.subTest(name), read_only():
                response = self.client.get(reverse('planning:scenario_detail', args=[draft.pk]))
                self.assertEqual(response.status_code, 200)
                self.assertTemplateUsed(response, 'planning/scenario_archive.html')
                self.assertNotContains(response, 'name="action" value="save"')
                if draft.kind == 'cash_flow':
                    self.assertTrue(response.context['result']['months'])
        self.assertEqual(record_counts(), before)
        self.assertFalse(CashCapture.objects.exists())

    def test_archive_results_keep_the_saved_rules(self):
        budget = self.client.get(reverse('planning:scenario_detail', args=[self.drafts['budget_s1_c1_payment_date'].pk]))
        self.assertIsNotNone(budget.context['result'])
        self.assertContains(budget, 'Salary calculation')
        self.assertContains(budget, 'Available after expenses')
        invalid = self.client.get(reverse('planning:scenario_detail', args=[self.drafts['budget_s1_c2_invalid_month'].pk]))
        self.assertEqual(invalid.status_code, 200)
        simulation = self.client.get(reverse('planning:scenario_detail', args=[self.drafts['yield_s1_c1_overrides'].pk]))
        self.assertContains(simulation, 'Ending balance')

    def test_the_archive_shows_no_unsaved_result(self):
        # previous-workspace.js asks before departure from a page with these
        # result markers. An archive has nothing to save (D4-12).
        for name in ('budget_s1_c1_payment_date', 'yield_s1_c1_overrides'):
            with self.subTest(name):
                response = self.client.get(reverse('planning:scenario_detail', args=[self.drafts[name].pk]))
                for marker in ('id="scenario-result-title"', 'id="simulation-result"', 'data-unsaved-preview'):
                    self.assertNotContains(response, marker)
                self.assertContains(response, 'data-archive-result')
        simulation = self.client.get(reverse('planning:scenario_detail', args=[self.drafts['yield_s1_c1_overrides'].pk]))
        self.assertNotContains(simulation, 'expenses of its save')
        self.assertContains(simulation, 'This result keeps the rules of its save')

    def test_archive_kinds_are_read_only(self):
        draft = self.drafts['yield_s1_c1_overrides']
        response = self.client.post(reverse('planning:scenario_detail', args=[draft.pk]), {'action': 'save'})
        self.assertEqual(response.status_code, 405)

    def test_an_unsupported_payload_shows_without_a_server_error(self):
        other = get_user_model().objects.create_user('scenario-other')
        payload = load_fixture('cash_flow_s1_c1_start_month')['payload']
        payload['snapshot']['user_id'] = other.pk
        draft = ScenarioDraft.objects.create(user=self.user, kind='cash_flow', name='Foreign snapshot', payload=payload)
        newer = ScenarioDraft.objects.create(user=self.user, kind='yield', name='Newer', payload={'schema_version': 9})
        for item in (draft, newer):
            response = self.client.get(reverse('planning:scenario_detail', args=[item.pk]))
            self.assertEqual(response.status_code, 200)
            self.assertContains(response, 'data-scenario-unsupported')
            self.assertContains(response, reverse('planning:scenario_delete', args=[item.pk]))

    def test_a_saved_sheet_opens_in_the_sheet_tab(self):
        draft = ScenarioDraft.objects.create(user=self.user, kind='sheet', name='Sheet', payload={})
        response = self.client.get(reverse('planning:scenario_detail', args=[draft.pk]))
        self.assertEqual(response['Location'], f"{reverse('planning:sheet')}?draft={draft.pk}")

    def test_delete_returns_to_the_sheet_and_checks_the_owner(self):
        draft = self.drafts['yield_s1_c1_overrides']
        other = get_user_model().objects.create_user('scenario-stranger')
        self.client.force_login(other)
        self.assertEqual(self.client.post(reverse('planning:scenario_delete', args=[draft.pk])).status_code, 404)
        self.client.force_login(self.user)
        response = self.client.post(reverse('planning:scenario_delete', args=[draft.pk]))
        self.assertRedirects(response, reverse('planning:sheet'), fetch_redirect_response=False)
        self.assertFalse(ScenarioDraft.objects.filter(pk=draft.pk).exists())
