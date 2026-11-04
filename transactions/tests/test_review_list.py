# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Pages of the Transactions review list (package 4.4, decision D4-14).

The list is a live GET filter, a decision is a POST that changes only its
``SignalDecision``, and the settings change only the review fields of
``SignalSettings``. Every GET writes nothing.
"""
from datetime import timedelta
from decimal import Decimal

from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import translation

from planning.models import SignalDecision, SignalSettings
from planning.review import DUPLICATES, PRICE_INCREASE, SUBSCRIPTION_INCREASE, review_items
from planning.tests.fixtures import PlanningFixture
from transactions.commitments import change_amount_from
from transactions.models import Transaction
from transactions.tests.queries import writes

D = Decimal


class ReviewListFixture(PlanningFixture):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        today = cls.today
        values = dict(user=cls.user, category=cls.category, transaction_type='EXPENSE', payment_channel='ACCOUNT',
                      bank_account=cls.account)
        Transaction.objects.create(title='Bakery', amount=D('12.00'), date=today - timedelta(days=1), **values)
        Transaction.objects.create(title='bakery', amount=D('12.00'), date=today, **values)
        Transaction.objects.create(title='Streaming', amount=D('30.00'), date=today - timedelta(days=30), **values)
        Transaction.objects.create(title='Streaming', amount=D('36.00'), date=today, **values)
        cls.gym = Transaction.objects.create(title='Gym', amount=D('100.00'), is_fixed=True,
                                             date=cls.month - timedelta(days=200), **values)
        change_amount_from(cls.gym, cls.month, D('130.00'), user=cls.user, synchronize=False)

    def setUp(self):
        self.client.force_login(self.user)

    def get(self, name='transactions:review', data=None):
        with CaptureQueriesContext(connection) as queries:
            response = self.client.get(reverse(name), data or {})
        self.assertEqual(writes(queries), [])
        return response

    def kinds(self, response):
        return [item.kind for item in response.context['items']]

    def key(self, kind):
        return next(item.key for item in review_items(self.user).items if item.kind == kind)


class ReviewListTests(ReviewListFixture):
    def test_the_list_shows_each_kind_and_writes_nothing(self):
        response = self.get()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(sorted(self.kinds(response)), sorted([DUPLICATES, SUBSCRIPTION_INCREASE, PRICE_INCREASE]))
        self.assertEqual(response.context['open_count'], 3)
        self.assertContains(response, 'id="review-filters"')
        self.assertContains(response, 'data-live-results="review-results"')
        self.assertContains(response, reverse('transactions:schedule', args=[self.gym.pk]))
        self.assertFalse(SignalSettings.objects.filter(user=self.user).exists())

    def test_the_kind_filter_and_the_reviewed_choice(self):
        self.assertEqual(self.kinds(self.get(data={'kind': PRICE_INCREASE})), [PRICE_INCREASE])
        SignalDecision.objects.create(user=self.user, key=self.key(DUPLICATES), action='ACK')
        response = self.get(data={'kind': DUPLICATES})
        self.assertEqual(self.kinds(response), [])
        self.assertContains(response, 'No matching items')
        self.assertContains(response, 'id="review-clear-filters"')
        response = self.get(data={'kind': DUPLICATES, 'reviewed': '1'})
        self.assertEqual(self.kinds(response), [DUPLICATES])
        self.assertContains(response, 'value="REOPEN"')
        self.assertEqual(response.context['open_count'], 2)

    def test_an_unknown_kind_applies_no_filter(self):
        response = self.get(data={'kind': 'budgetoverspend'})
        self.assertEqual(len(self.kinds(response)), 3)
        self.assertFalse(response.context['has_filters'])

    def test_the_review_tab_is_active_in_both_languages(self):
        for language, tab, sections in (('en', 'Review', 'Transaction sections'),
                                        ('pt-br', None, None)):
            with self.subTest(language=language), translation.override(language):
                response = self.get()
                expected_tab = tab or translation.gettext('Review')
                expected_sections = sections or translation.gettext('Transaction sections')
                active = [row for row in response.context['APP_SECTIONS'] if row['active']]
                self.assertEqual([str(row['label']) for row in active], [expected_tab])
                self.assertEqual([row['url'] for row in response.context['APP_SECTIONS']][:2],
                                 [reverse('transactions:list'), reverse('transactions:review')])
                self.assertEqual(str(response.context['APP_SECTION_LABEL']), expected_sections)
                self.assertContains(response, f'aria-current="page">{expected_tab}</a>', html=False)
        response = self.client.get(reverse('transactions:list'))
        active = [str(row['label']) for row in response.context['APP_SECTIONS'] if row['active']]
        self.assertEqual(active, ['Transactions'])

    def test_another_owner_sees_none_of_these_items(self):
        self.client.force_login(self.other)
        self.assertEqual(self.kinds(self.get()), [])

    def test_anonymous_requests_go_to_the_login(self):
        self.client.logout()
        for name in ('transactions:review', 'transactions:review_settings'):
            with self.subTest(name=name):
                self.assertIn('/login/', self.client.get(reverse(name))['Location'])

    def test_the_count_part_returns_only_the_open_count_badge(self):
        response = self.get(data={'part': 'count'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content.decode(),
                         '<span class="status-badge" data-review-open-count>3 open items</span>')
        for kind in (DUPLICATES, SUBSCRIPTION_INCREASE, PRICE_INCREASE):
            SignalDecision.objects.create(user=self.user, key=self.key(kind), action='DISMISS')
        self.assertEqual(self.get(data={'part': 'count'}).content, b'')
        self.client.force_login(self.other)
        self.assertEqual(self.get(data={'part': 'count'}).content, b'')

    def test_the_transactions_list_links_to_the_review_and_loads_the_count_later(self):
        with CaptureQueriesContext(connection) as queries:
            response = self.client.get(reverse('transactions:list'))
        review_url = reverse('transactions:review')
        self.assertContains(response, f'<a href="{review_url}" class="quiet-action inline-flex items-center gap-2" '
                                      'data-review-link>Review transactions <span hx-get="'
                                      f'{review_url}?part=count" hx-trigger="load" hx-target="this"')
        # The list request itself runs no review check: it reads no review settings or decisions.
        self.assertFalse(any(table in query['sql'] for query in queries.captured_queries
                             for table in ('planning_signalsettings', 'planning_signaldecision')))
        self.assertNotIn('data-review-open-count', response.content.decode())

    def test_no_javascript_fallback_keeps_the_submit_button(self):
        response = self.get()
        self.assertContains(response, 'id="review-apply-filters" type="submit" data-live-submit')
        self.assertContains(response, 'name="kind" value=""')


class ReviewDecisionTests(ReviewListFixture):
    def post(self, **data):
        return self.client.post(reverse('transactions:review_decision'), data)

    def test_acknowledge_dismiss_and_reopen(self):
        key = self.key(PRICE_INCREASE)
        before = Transaction.objects.filter(user=self.user).values_list('pk', 'amount', 'updated_at')
        before = sorted(before)
        origin = reverse('transactions:review') + '?kind=priceincrease'
        response = self.post(key=key, action='ACK', next=origin)
        self.assertRedirects(response, origin, fetch_redirect_response=False)
        self.assertEqual(SignalDecision.objects.get(user=self.user, key=key).action, 'ACK')
        self.post(key=key, action='DISMISS')
        self.assertEqual(SignalDecision.objects.get(user=self.user, key=key).action, 'DISMISS')
        response = self.post(key=key, action='REOPEN', next='https://example.test/')
        self.assertRedirects(response, reverse('transactions:review'), fetch_redirect_response=False)
        self.assertFalse(SignalDecision.objects.filter(user=self.user, key=key).exists())
        self.assertEqual(sorted(Transaction.objects.filter(user=self.user).values_list(
            'pk', 'amount', 'updated_at')), before)

    def test_reopen_deletes_only_the_decision_of_the_requester(self):
        key = self.key(PRICE_INCREASE)
        SignalDecision.objects.create(user=self.user, key=key, action='ACK')
        # A row of another user with the same key text must stay.
        SignalDecision.objects.create(user=self.other, key=key, action='DISMISS')
        self.post(key=key, action='REOPEN')
        self.assertFalse(SignalDecision.objects.filter(user=self.user, key=key).exists())
        self.assertEqual(SignalDecision.objects.get(user=self.other, key=key).action, 'DISMISS')

    def test_invalid_actions_unknown_keys_and_get(self):
        key = self.key(DUPLICATES)
        self.assertEqual(self.post(key=key, action='DELETE').status_code, 400)
        self.assertEqual(self.post(key=f'{DUPLICATES}:0', action='ACK').status_code, 404)
        self.assertEqual(self.client.get(reverse('transactions:review_decision')).status_code, 405)
        self.client.force_login(self.other)
        self.assertEqual(self.post(key=key, action='ACK').status_code, 404)
        self.assertFalse(SignalDecision.objects.exists())


class ReviewSettingsTests(ReviewListFixture):
    URL = 'transactions:review_settings'

    def test_get_writes_nothing_and_shows_the_review_fields(self):
        response = self.get(self.URL)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(list(response.context['form'].fields), [
            'duplicates_enabled', 'duplicate_days', 'subscriptionincrease_enabled', 'subscription_increase_percent'])
        self.assertContains(response, 'autocomplete="off"')
        self.assertContains(response, 'novalidate')
        self.assertFalse(SignalSettings.objects.filter(user=self.user).exists())

    def test_a_valid_post_keeps_the_other_settings(self):
        SignalSettings.objects.create(user=self.user, forecast_days=45, goalbehind_enabled=False,
                                      budgetoverspend_enabled=False)
        response = self.client.post(reverse(self.URL), {
            'duplicate_days': '5', 'subscriptionincrease_enabled': 'on', 'subscription_increase_percent': '25',
            'next': reverse('transactions:review') + '?kind=duplicates'})
        self.assertRedirects(response, reverse('transactions:review') + '?kind=duplicates',
                             fetch_redirect_response=False)
        settings = SignalSettings.objects.get(user=self.user)
        self.assertEqual((settings.duplicates_enabled, settings.duplicate_days, settings.subscriptionincrease_enabled,
                          settings.subscription_increase_percent),
                         (False, 5, True, D('25.00')))
        self.assertEqual((settings.forecast_days, settings.goalbehind_enabled, settings.budgetoverspend_enabled),
                         (45, False, False))
        # 130 / 100 is 30%, still above 25%; the 20% streaming increase is not.
        self.assertEqual(sorted(item.kind for item in review_items(self.user).items), [PRICE_INCREASE])

    def test_an_invalid_post_keeps_the_input_and_shows_errors(self):
        response = self.client.post(reverse(self.URL), {
            'duplicates_enabled': 'on', 'duplicate_days': '40', 'subscription_increase_percent': 'abc'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(set(response.context['form'].errors), {'duplicate_days', 'subscription_increase_percent'})
        self.assertContains(response, 'aria-invalid="true"')
        self.assertContains(response, 'value="abc"')
        self.assertFalse(SignalSettings.objects.filter(user=self.user).exists())
