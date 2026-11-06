# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Old Simulations routes redirect to the Plan area with the query (decisions D4-12 and D4-13).

Package 4.5 removed the old pages of ``/sandbox/``. Each old route name
gives a 302 for GET, HEAD and POST, so an old POST writes nothing.
"""
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import get_resolver, reverse

from planning.tests.plan_fixtures import record_counts
from sandbox.models import ScenarioDraft

# Old route name, its arguments and its new route (with the same arguments when it keeps them).
OLD_ROUTES = [
    ('sandbox:index', (), 'planning:salary', ()),
    ('sandbox:simulation', (), 'planning:yield', ()),
    ('sandbox:drafts', (), 'planning:scenarios', ()),
    ('sandbox:compare', (), 'planning:scenarios', ()),
    ('sandbox:draft_detail', (41,), 'planning:scenario_detail', (41,)),
    ('sandbox:draft_duplicate', (41,), 'planning:scenario_detail', (41,)),
    ('sandbox:draft_delete', (41,), 'planning:scenario_detail', (41,)),
]


class SandboxRedirectTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = get_user_model().objects.create_user('sandbox-redirects', password='Isolated-sandbox-test-45')
        cls.draft = ScenarioDraft.objects.create(user=cls.user, kind=ScenarioDraft.Kind.YIELD, name='Kept draft',
                                                 payload={'inputs': {}})

    def setUp(self):
        self.client.force_login(self.user)

    def test_every_old_route_name_is_listed(self):
        names = {f'sandbox:{name}' for name in get_resolver().namespace_dict['sandbox'][1].reverse_dict
                 if isinstance(name, str)}
        self.assertEqual(names, {name for name, *_ in OLD_ROUTES})

    def test_old_routes_redirect_with_their_query_for_every_method(self):
        before = record_counts()
        for name, args, new, new_args in OLD_ROUTES:
            expected = reverse(new, args=new_args)
            for method in ('get', 'post', 'head'):
                with self.subTest(route=name, method=method):
                    response = getattr(self.client, method)(reverse(name, args=args) + '?draft=3&draft=4&x=%C3%A9')
                    self.assertEqual(response.status_code, 302)
                    self.assertEqual(response['Location'], f'{expected}?draft=3&draft=4&x=%C3%A9')
        self.assertEqual(record_counts(), before)

    def test_old_draft_routes_keep_the_draft(self):
        for name in ('sandbox:draft_detail', 'sandbox:draft_duplicate', 'sandbox:draft_delete'):
            with self.subTest(route=name):
                response = self.client.post(reverse(name, args=[self.draft.pk]), {'action': 'save'}, follow=True)
                self.assertEqual(response.redirect_chain,
                                 [(reverse('planning:scenario_detail', args=[self.draft.pk]), 302)])
                self.assertEqual(response.status_code, 200)
        self.assertEqual(list(ScenarioDraft.objects.values_list('pk', flat=True)), [self.draft.pk])

    def test_another_owner_gets_no_draft_through_an_old_route(self):
        other = get_user_model().objects.create_user('sandbox-redirects-other', password='Isolated-sandbox-test-46')
        self.client.force_login(other)
        response = self.client.get(reverse('sandbox:draft_detail', args=[self.draft.pk]), follow=True)
        self.assertEqual(response.status_code, 404)

    def test_a_redirect_without_a_query_has_no_question_mark(self):
        response = self.client.get(reverse('sandbox:index'))
        self.assertEqual(response['Location'], reverse('planning:salary'))

    def test_anonymous_visitors_go_to_the_new_route_which_asks_them_to_sign_in(self):
        self.client.logout()
        response = self.client.get(reverse('sandbox:simulation') + '?month=2026-11')
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response['Location'], reverse('planning:yield') + '?month=2026-11')
        target = self.client.get(response['Location'])
        self.assertEqual(target.status_code, 302)
        self.assertTrue(target['Location'].startswith(reverse('accounts:login')))
