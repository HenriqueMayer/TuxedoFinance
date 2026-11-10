# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Old Plan route names redirect to their new routes with the query (decision D4-13).

The redirects are 302 for every method; the browser then sends a GET, which
never writes. ``sandbox/tests/test_redirects.py`` covers the old
Simulations routes.
"""
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from planning.tests.plan_fixtures import record_counts

# Old route name, its arguments and its new route (with the same arguments when it keeps them).
OLD_ROUTES = [
    ('planning:budgets', (), 'planning:index', ()),
    ('planning:budget_create', (), 'planning:edit', ()),
    ('planning:budget_update', (7,), 'planning:edit', ()),
    ('planning:budget_delete', (7,), 'planning:edit', ()),
    ('planning:budget_copy', (), 'planning:edit', ()),
    ('planning:cash_draft', (41,), 'planning:scenario_detail', (41,)),
    ('planning:tools', (), 'planning:sheet', ()),
    ('planning:months', (), 'planning:sheet', ()),
    ('planning:scenarios', (), 'planning:sheet', ()),
    ('planning:scenario_compare', (41,), 'planning:sheet', ()),
    ('planning:salary', (), 'planning:sheet', ()),
    ('planning:signals', (), 'planning:index', ()),
    ('planning:signals_settings', (), 'planning:attention_settings', ()),
    ('planning:signal_decision', (), 'planning:index', ()),
]


class PlanningRedirectTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = get_user_model().objects.create_user('plan-redirects', password='Isolated-plan-test-password-43')

    def setUp(self):
        self.client.force_login(self.user)

    def test_old_routes_redirect_with_their_query(self):
        before = record_counts()
        for name, args, new, new_args in OLD_ROUTES:
            expected = reverse(new, args=new_args)
            for method in ('get', 'post', 'head'):
                with self.subTest(route=name, method=method):
                    response = getattr(self.client, method)(reverse(name, args=args) + '?month=2026-11&reviewed=1')
                    self.assertEqual(response.status_code, 302)
                    self.assertEqual(response['Location'], f'{expected}?month=2026-11&reviewed=1')
        self.assertEqual(record_counts(), before)

    def test_a_redirect_without_a_query_has_no_question_mark(self):
        response = self.client.get(reverse('planning:budgets'))
        self.assertEqual(response['Location'], reverse('planning:index'))

    def test_anonymous_visitors_go_to_the_new_route_which_asks_them_to_sign_in(self):
        self.client.logout()
        response = self.client.get(reverse('planning:budgets') + '?month=2026-11')
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response['Location'], reverse('planning:index') + '?month=2026-11')
        target = self.client.get(response['Location'])
        self.assertEqual(target.status_code, 302)
        self.assertTrue(target['Location'].startswith(reverse('accounts:login')))
