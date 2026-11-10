# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Plan pages, calculators and saved scenarios keep the Plan section tabs and their owner checks."""
from html.parser import HTMLParser
from urllib.parse import urlencode

from django.urls import reverse
from django.utils.translation import override

from banking.models import BankMovement
from planning.tests.fixtures import PlanningFixture
from sandbox.models import ScenarioDraft


class NavigationParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.groups = {}
        self.current = None

    def handle_starttag(self, tag, attributes):
        attrs = dict(attributes)
        if tag == 'nav':
            self.current = next((key for key in ('data-planning-navigation', 'data-simulation-navigation') if key in attrs), None)
            if self.current:
                self.groups.setdefault(self.current, []).append([])
        elif tag == 'a' and self.current:
            self.groups[self.current][-1].append(attrs)

    def handle_endtag(self, tag):
        if tag == 'nav':
            self.current = None


# The Plan section tabs (decision D4-22).
PLAN_TABS = ('planning:index', 'planning:sheet', 'planning:goals')


class PlanningNavigationTests(PlanningFixture):
    def setUp(self):
        self.client.force_login(self.user)
        self.goal_record = self.goal()
        self.draft = ScenarioDraft.objects.create(user=self.user, name='Navigation draft', kind='budget', payload={})

    def navigation(self, route, args=None):
        with override('en'):
            response = self.client.get(reverse(route, args=args))
        self.assertEqual(response.status_code, 200)
        parser = NavigationParser()
        parser.feed(response.content.decode())
        primary = parser.groups['data-planning-navigation']
        self.assertEqual(len(primary), 1)
        self.assertEqual([link['href'] for link in primary[0]], [reverse(name) for name in PLAN_TABS])
        return parser.groups

    def test_month_goal_and_alert_editors_keep_the_owning_primary_destination(self):
        for route, args, active in [
            ('planning:index', None, 'planning:index'),
            ('planning:edit', None, 'planning:index'),
            ('planning:attention_settings', None, 'planning:index'),
            ('planning:goals', None, 'planning:goals'),
            ('planning:goal_create', None, 'planning:goals'),
            ('planning:goal_detail', [self.goal_record.pk], 'planning:goals'),
        ]:
            with self.subTest(route=route):
                groups = self.navigation(route, args)
                self.assertEqual([link['href'] for link in groups['data-planning-navigation'][0]
                                  if link.get('aria-current') == 'page'], [reverse(active)])
                self.assertNotIn('data-simulation-navigation', groups)

    def test_earlier_scenarios_belong_to_the_sheet_and_the_yield_calculator_to_goals(self):
        # The old Simulations pages and their secondary navigation were removed in package 4.5.
        for route, args, active in [
            ('planning:yield', None, 'planning:goals'),
            ('planning:sheet', None, 'planning:sheet'),
            ('planning:scenario_detail', [self.draft.pk], 'planning:sheet'),
            ('planning:scenario_delete', [self.draft.pk], 'planning:sheet'),
        ]:
            with self.subTest(route=route):
                groups = self.navigation(route, args)
                self.assertEqual([link['href'] for link in groups['data-planning-navigation'][0]
                                  if link.get('aria-current') == 'page'], [reverse(active)])
                self.assertNotIn('data-simulation-navigation', groups)
        self.assertEqual(ScenarioDraft.objects.filter(user=self.user).count(), 1)
        self.assertFalse(BankMovement.objects.exists())

    def test_legacy_tools_redirect_is_local_and_preserves_encoded_query_values(self):
        path = reverse('planning:tools')
        sheet = reverse('planning:sheet')
        self.assertRedirects(self.client.get(path), sheet, fetch_redirect_response=False)
        query = urlencode([('month', '2030-03'), ('q', 'A & B'), ('draft', '11'), ('draft', '12')])
        response = self.client.get(f'{path}?{query}')
        self.assertRedirects(response, sheet + '?' + query, fetch_redirect_response=False)
        self.assertEqual(ScenarioDraft.objects.filter(user=self.user).count(), 1)
        self.assertFalse(BankMovement.objects.exists())

    def test_saved_scenarios_and_old_routes_remain_authenticated_and_owned(self):
        self.client.force_login(self.other)
        for route in ('planning:scenario_detail', 'planning:scenario_delete'):
            self.assertEqual(self.client.get(reverse(route, args=[self.draft.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse('sandbox:draft_detail', args=[self.draft.pk]),
                                         follow=True).status_code, 404)
        self.client.logout()
        # Old route names redirect without sign-in; the new pages ask for it.
        for route in ('planning:tools', 'planning:salary', 'sandbox:index', 'sandbox:drafts'):
            response = self.client.get(reverse(route), follow=True)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.redirect_chain[-1][0].split('?')[0], reverse('accounts:login'))
