# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Authenticated cash-plan review, persistence and source-refresh boundaries."""
from copy import deepcopy
from datetime import date, timedelta
from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.db import connection
from django.test import Client, TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from accounts.models import UserPreference
from banking.models import Bank, BankAccount, BankMovement, CardInvoice
from categories.models import Category
from planning.cash_forms import CashIncomeForm
from planning.tests.test_navigation import NavigationParser
from sandbox.cash_captures import load_capture
from sandbox.models import CashCapture, ScenarioDraft
from transactions.models import Transaction


CUTOFF = date(2026, 10, 15)


class CashWorkspaceTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = get_user_model().objects.create_user('cash-workspace-owner')
        cls.other = get_user_model().objects.create_user('cash-workspace-other')
        UserPreference.objects.create(user=cls.user, base_currency='BRL', date_format='DMY')
        UserPreference.objects.create(user=cls.other, base_currency='BRL', date_format='DMY')
        cls.bank = Bank.objects.create(user=cls.user, name='Owned bank')
        cls.account = BankAccount.objects.create(user=cls.user, bank=cls.bank, name='Owned account', currency='BRL',
                                                opening_balance='1000', opening_date=date(2026, 1, 1))
        cls.category = Category.objects.create(user=cls.user, name='Owned category')

    def setUp(self):
        self.client.force_login(self.user)
        self.clock = patch('django.utils.timezone.localdate', return_value=CUTOFF)
        self.clock.start()
        self.addCleanup(self.clock.stop)

    def open(self, client=None, **query):
        response = (client or self.client).get(reverse('planning:index'), query or {'new': '1'})
        self.assertEqual(response.status_code, 200)
        return response

    def data(self, response=None, **values):
        response = response or self.open()
        data = response.context['form'].data.copy()
        data['snapshot'] = response.context['snapshot_token']
        data['action'] = 'calculate'
        if response.context.get('draft'):
            data['draft_id'] = str(response.context['draft'].pk)
            data['version'] = response.context['version']
        data.update(values)
        return data

    def add_income(self, data, **values):
        defaults = {'id': 'salary', 'label': 'Pay', 'amount': '2000', 'date': '2026-10-25', 'recurrence': 'monthly'}
        defaults.update(values)
        for name, value in defaults.items():
            if isinstance(value, list):
                data.setlist('incomes-0-' + name, value)
            else:
                data['incomes-0-' + name] = value
        return data

    def saved(self, **values):
        data = self.add_income(self.data(action='save', name='Cash plan'))
        data.update(values)
        response = self.client.post(reverse('planning:index'), data)
        self.assertEqual(response.status_code, 302)
        return ScenarioDraft.objects.latest('pk')

    def source(self, **values):
        data = dict(user=self.user, title='Recorded salary', amount=Decimal('1500'), date=date(2026, 10, 25),
                    transaction_type='INCOME', category=self.category, payment_channel='ACCOUNT', bank_account=self.account)
        data.update(values)
        return Transaction.objects.create(**data)

    def assertOnlyCaptureWrites(self, queries):
        # The private capture row is the only permitted write: no financial
        # record, projection, preference or draft is created by opening a plan.
        writes = [item['sql'] for item in queries if not item['sql'].lstrip().upper().startswith('SELECT')]
        self.assertTrue(all('sandbox_cashcapture' in sql for sql in writes), writes)

    def test_new_get_has_result_without_saving_or_projecting_financial_rows(self):
        self.source(transaction_type='EXPENSE', amount=Decimal('100'))
        with CaptureQueriesContext(connection) as queries:
            response = self.open()
        self.assertIsNotNone(response.context['result'])
        self.assertEqual(response.context['result']['months'][0]['closing'], Decimal('900'))
        self.assertOnlyCaptureWrites(queries)
        self.assertFalse(BankMovement.objects.exists())
        self.assertFalse(CardInvoice.objects.exists())
        self.assertFalse(ScenarioDraft.objects.exists())
        self.assertEqual(CashCapture.objects.filter(user=self.user).count(), 1)
        # The form carries a small reference, not the serialized source snapshot.
        self.assertLess(len(response.context['snapshot_token']), 200)

    def test_budget_month_bookmarks_open_budgets_and_new_plan_does_not(self):
        response = self.client.get(reverse('planning:index'), {'new': '1', 'month': '2026-09'})
        self.assertRedirects(response, reverse('planning:budgets') + '?new=1&month=2026-09', fetch_redirect_response=False)
        plan = self.open(new='1')
        self.assertEqual(plan.context['snapshot']['cutoff'], CUTOFF.isoformat())
        self.assertNotContains(plan, 'id="month-filters"')
        self.assertContains(plan, reverse('planning:budgets'))

    def test_preview_cannot_save_even_if_post_action_requests_save(self):
        data = self.add_income(self.data(action='save', name='Must not persist'))
        with CaptureQueriesContext(connection) as queries:
            response = self.client.post(reverse('planning:index'), data, HTTP_X_CASH_PREVIEW='1')
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()['valid'])
        self.assertIn('html', response.json())
        self.assertFalse(ScenarioDraft.objects.exists())
        self.assertTrue(all(item['sql'].lstrip().upper().startswith('SELECT') for item in queries))

    def test_draft_identifiers_are_bounded_before_database_lookup(self):
        data = self.data()
        for identifier in ('9' * 5000, '9223372036854775808', '-1', '0', '١', '1.0'):
            with self.subTest(identifier=identifier[:25]):
                data['draft_id'] = identifier
                response = self.client.post(reverse('planning:index'), data, HTTP_X_CASH_PREVIEW='1')
                self.assertEqual(response.status_code, 400)
        self.assertFalse(ScenarioDraft.objects.exists())

    def test_missing_preferences_use_read_only_presentation_defaults(self):
        UserPreference.objects.filter(user=self.user).delete()
        with CaptureQueriesContext(connection) as queries:
            response = self.open()
            data = self.add_income(self.data(response))
            preview = self.client.post(reverse('planning:index'), data, HTTP_X_CASH_PREVIEW='1')
        self.assertTrue(preview.json()['valid'])
        self.assertFalse(UserPreference.objects.filter(user=self.user).exists())
        self.assertOnlyCaptureWrites(queries)

    def test_tampered_signed_snapshot_is_rejected_without_exposing_sources(self):
        data = self.data()
        data['snapshot'] = data['snapshot'][:-1] + ('a' if data['snapshot'][-1] != 'a' else 'b')
        response = self.client.post(reverse('planning:index'), data, HTTP_X_CASH_PREVIEW='1')
        self.assertEqual(response.status_code, 400)
        self.assertFalse(response.json()['valid'])
        self.assertNotIn('Owned account', response.content.decode())
        self.assertFalse(ScenarioDraft.objects.exists())

    def test_signed_snapshot_and_draft_are_scoped_to_the_owner(self):
        data = self.data(action='save', name='Foreign attempt')
        draft = self.saved()
        self.client.force_login(self.other)
        response = self.client.post(reverse('planning:index'), data, HTTP_X_CASH_PREVIEW='1')
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.client.get(reverse('planning:cash_draft', args=[draft.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse('sandbox:draft_detail', args=[draft.pk])).status_code, 404)
        self.assertEqual(self.client.post(reverse('sandbox:draft_duplicate', args=[draft.pk])).status_code, 404)
        self.assertEqual(self.client.post(reverse('sandbox:draft_delete', args=[draft.pk])).status_code, 404)

    def test_csrf_is_required_for_preview_and_save(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.user)
        opened = self.open(client)
        data = self.add_income(self.data(opened, action='save', name='CSRF plan'))
        for preview in (False, True):
            response = client.post(reverse('planning:index'), data, **({'HTTP_X_CASH_PREVIEW': '1'} if preview else {}))
            self.assertEqual(response.status_code, 403)
        data['csrfmiddlewaretoken'] = client.cookies['csrftoken'].value
        response = client.post(reverse('planning:index'), data)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(ScenarioDraft.objects.count(), 1)

    def test_save_persists_only_draft_and_reopen_preserves_sources_and_timestamp(self):
        draft = self.saved()
        captured = deepcopy(draft.payload)
        timestamp = draft.updated_at
        self.source(amount=Decimal('9999'))
        response = self.client.get(reverse('planning:index'))
        self.assertEqual(response.context['draft'].pk, draft.pk)
        self.assertEqual(response.context['result']['months'][0]['income'], Decimal('2000'))
        draft.refresh_from_db()
        self.assertEqual((draft.payload, draft.updated_at), (captured, timestamp))
        self.assertFalse(BankMovement.objects.exists())
        self.assertFalse(CardInvoice.objects.exists())
        self.assertIsNone(self.open().context['draft'])

    def test_latest_explicitly_saved_cash_plan_reopens_while_old_kinds_remain_accessible(self):
        first = self.saved(name='First')
        second = self.saved(name='Second')
        legacy_budget = ScenarioDraft.objects.create(user=self.user, name='Old budget', kind='budget', payload={
            'schema_version': 1, 'calculation_version': 1, 'inputs': {'gross_salary': ['5000'], 'planning_month': ['2026-10']}})
        legacy_yield = ScenarioDraft.objects.create(user=self.user, name='Old yield', kind='yield', payload={
            'schema_version': 1, 'calculation_version': 1, 'inputs': {'currency': ['BRL'], 'initial_balance': ['100'],
                'start_month': ['2026-10'], 'months': ['2'], 'rate': ['0'], 'rate_period': ['monthly'], 'contribution': ['0'], 'withdrawal': ['0']}})
        response = self.client.get(reverse('planning:index'))
        self.assertEqual(response.context['draft'].pk, second.pk)
        for old in (legacy_budget, legacy_yield):
            self.assertEqual(self.client.get(reverse('sandbox:draft_detail', args=[old.pk])).status_code, 200)
        delegated = self.client.get(reverse('sandbox:draft_detail', args=[first.pk]))
        self.assertEqual(delegated.context['draft'].pk, first.pk)
        self.client.post(reverse('sandbox:draft_delete', args=[second.pk]))
        self.assertEqual(self.client.get(reverse('planning:index')).context['draft'].pk, first.pk)

    def test_saved_capture_survives_account_deletion_until_scope_is_reviewed(self):
        draft = self.saved()
        frozen = deepcopy(draft.payload['snapshot'])
        self.account.delete()
        opened = self.client.get(reverse('planning:cash_draft', args=[draft.pk]))
        self.assertEqual(opened.status_code, 200)
        self.assertTrue(opened.context['valid'], opened.context['errors'])
        self.assertEqual(opened.context['snapshot'], frozen)
        self.assertEqual(opened.context['result']['months'][0]['closing'], Decimal('3000'))
        data = self.data(opened, action='refresh')
        unresolved = self.client.post(reverse('planning:cash_draft', args=[draft.pk]), data)
        self.assertFalse(unresolved.context['valid'])
        self.assertEqual(unresolved.context['snapshot'], frozen)
        data.setlist('accounts', [])
        reviewed = self.client.post(reverse('planning:cash_draft', args=[draft.pk]), data)
        self.assertTrue(reviewed.context['pending_snapshot'])
        data['action'] = 'apply_refresh'
        data['pending_snapshot'] = reviewed.context['pending_snapshot']
        applied = self.client.post(reverse('planning:cash_draft', args=[draft.pk]), data)
        self.assertTrue(applied.context['valid'], applied.context['errors'])
        self.assertEqual(applied.context['snapshot']['account_ids'], [])
        self.assertEqual(applied.context['result']['months'][0]['closing'], Decimal('2000'))
        draft.refresh_from_db()
        self.assertEqual(draft.payload['snapshot'], frozen)

    def test_saved_cash_plan_alias_has_only_its_cash_flow_navigation_active(self):
        draft = self.saved()
        response = self.client.get(reverse('sandbox:draft_detail', args=[draft.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context['valid'])
        navigation = NavigationParser()
        navigation.feed(response.content.decode())
        active = [link['href'] for link in navigation.groups['data-planning-navigation'][0]
                  if link.get('aria-current') == 'page']
        self.assertEqual(active, [reverse('planning:index')])

    def test_stale_saved_version_returns_conflict_and_retains_unsent_inputs(self):
        draft = self.saved()
        opened = self.client.get(reverse('planning:cash_draft', args=[draft.pk]))
        data = self.data(opened, action='save', name='Stale tab edits')
        ScenarioDraft.objects.filter(pk=draft.pk).update(name='Newer tab', updated_at=timezone.now() + timedelta(seconds=1))
        response = self.client.post(reverse('planning:cash_draft', args=[draft.pk]), data)
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.context['form'].data['name'], 'Stale tab edits')
        draft.refresh_from_db()
        self.assertEqual(draft.name, 'Newer tab')

    def test_deleted_draft_returns_recoverable_conflict_with_signed_inputs(self):
        draft = self.saved()
        opened = self.client.get(reverse('planning:cash_draft', args=[draft.pk]))
        data = self.data(opened, action='save', name='Keep my edits')
        draft.delete()
        response = self.client.post(reverse('planning:index'), data)
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.context['form'].data['name'], 'Keep my edits')
        self.assertFalse(ScenarioDraft.objects.exists())

    def test_refresh_is_reviewed_and_preserves_targets_and_income_replacements(self):
        income = self.source()
        opened = self.open()
        key = f'transaction:{income.pk}:2026-10'
        data = self.add_income(self.data(opened, action='refresh', target_2026_10='0'), replace_source_keys=[key])
        income.amount = Decimal('1700')
        income.save()
        refreshed = self.client.post(reverse('planning:index'), data)
        self.assertEqual(refreshed.status_code, 200)
        self.assertTrue(refreshed.context['comparison']['has_changes'])
        self.assertEqual(refreshed.context['snapshot']['events'][0]['amount'], '1500.00')
        self.assertEqual(refreshed.context['form'].data['target_2026_10'], '0')
        data['action'] = 'apply_refresh'
        data['pending_snapshot'] = refreshed.context['pending_snapshot']
        applied = self.client.post(reverse('planning:index'), data)
        self.assertEqual(applied.status_code, 200)
        self.assertEqual(applied.context['snapshot']['events'][0]['amount'], '1700.00')
        self.assertEqual(applied.context['result']['months'][0]['income'], Decimal('2000'))
        self.assertEqual(applied.context['result']['months'][0]['consumption'], Decimal('0'))
        self.assertFalse(ScenarioDraft.objects.exists())

    def test_removed_replacement_requires_deliberate_release_before_apply(self):
        income = self.source()
        opened = self.open()
        key = f'transaction:{income.pk}:2026-10'
        data = self.add_income(self.data(opened, action='refresh'), replace_source_keys=[key])
        income.delete()
        refreshed = self.client.post(reverse('planning:index'), data)
        data['pending_snapshot'] = refreshed.context['pending_snapshot']
        data['action'] = 'apply_refresh'
        rejected = self.client.post(reverse('planning:index'), data)
        self.assertFalse(rejected.context['valid'])
        self.assertEqual(rejected.context['snapshot']['events'][0]['source_key'], key)
        data['resolve_removed'] = 'on'
        applied = self.client.post(reverse('planning:index'), data)
        self.assertTrue(applied.context['valid'])
        self.assertEqual(applied.context['snapshot']['events'], [])
        self.assertEqual(applied.context['form'].data.getlist('incomes-0-replace_source_keys'), [])

    def test_new_plan_without_assumptions_recaptures_changed_scope(self):
        data = self.data(months='2')
        response = self.client.post(reverse('planning:index'), data, HTTP_X_CASH_PREVIEW='1')
        payload = response.json()
        self.assertTrue(payload['valid'])
        self.assertIn('targets_html', payload)
        self.assertIn('sources_html', payload)
        self.assertEqual(load_capture(payload['snapshot'], self.user)['months'], 2)
        self.assertFalse(ScenarioDraft.objects.exists())

    def test_scope_change_with_assumptions_requires_review_not_silent_recapture(self):
        data = self.add_income(self.data(months='2'))
        response = self.client.post(reverse('planning:index'), data)
        self.assertFalse(response.context['valid'])
        self.assertEqual(response.context['snapshot']['months'], 6)
        self.assertFalse(ScenarioDraft.objects.exists())

    def test_saved_plan_scope_change_requires_review_even_without_assumptions(self):
        draft = self.saved()
        opened = self.client.get(reverse('planning:cash_draft', args=[draft.pk]))
        data = self.data(opened, months='2')
        for key in [key for key in data if key.startswith('incomes-0-')]:
            del data[key]
        response = self.client.post(reverse('planning:cash_draft', args=[draft.pk]), data)
        self.assertFalse(response.context['valid'])
        self.assertEqual(response.context['snapshot']['months'], 6)

    def test_removed_source_on_deleted_income_does_not_block_refresh(self):
        income = self.source()
        opened = self.open()
        key = f'transaction:{income.pk}:2026-10'
        data = self.add_income(self.data(opened, action='refresh'), replace_source_keys=[key])
        data['incomes-0-DELETE'] = 'on'
        income.delete()
        refreshed = self.client.post(reverse('planning:index'), data)
        self.assertEqual(refreshed.context['orphaned'], [])
        data['pending_snapshot'] = refreshed.context['pending_snapshot']
        data['action'] = 'apply_refresh'
        applied = self.client.post(reverse('planning:index'), data)
        self.assertTrue(applied.context['valid'])
        self.assertEqual(applied.context['snapshot']['events'], [])
        self.assertEqual(applied.context['result']['months'][0]['income'], Decimal('0'))
        self.assertFalse(ScenarioDraft.objects.exists())

    def test_income_advance_and_remainder_sum_to_net_income(self):
        data = self.add_income(self.data(), amount='4973.39', advance_amount='2400',
                               advance_date='2026-10-20', date='2026-10-30')
        response = self.client.post(reverse('planning:index'), data)
        self.assertTrue(response.context['valid'])
        self.assertEqual(response.context['result']['months'][0]['income'], Decimal('4973.39'))
        self.assertEqual([row['amount'] for row in response.context['result']['daily'][:2]], [Decimal('2400'), Decimal('2573.39')])

    def test_shortened_period_requires_release_of_explicit_zero_target(self):
        data = self.data(action='refresh', months='2', target_2026_12='0', target_2026_10='200')
        refreshed = self.client.post(reverse('planning:index'), data)
        self.assertEqual(refreshed.status_code, 200)
        self.assertEqual(refreshed.context['outside_targets'], [{'month': '2026-12', 'amount': '0'}])
        data['action'] = 'apply_refresh'
        data['pending_snapshot'] = refreshed.context['pending_snapshot']
        rejected = self.client.post(reverse('planning:index'), data)
        self.assertFalse(rejected.context['valid'])
        self.assertEqual(rejected.context['snapshot']['months'], 6)
        self.assertEqual(rejected.context['form'].data['target_2026_12'], '0')
        data['resolve_targets'] = 'on'
        applied = self.client.post(reverse('planning:index'), data)
        self.assertTrue(applied.context['valid'], applied.context['errors'])
        self.assertEqual(applied.context['snapshot']['months'], 2)
        self.assertNotIn('target_2026_12', applied.context['form'].data)
        self.assertEqual(applied.context['form'].data['target_2026_10'], '200')
        self.assertEqual(applied.context['result']['months'][0]['consumption'], Decimal('200'))

    def test_partial_month_salary_skips_advance_already_in_opening_balance(self):
        data = self.add_income(self.data(), amount='5000', advance_amount='2000',
                               advance_date='2026-10-10', date='2026-10-25')
        response = self.client.post(reverse('planning:index'), data)
        self.assertTrue(response.context['valid'], response.context['errors'])
        self.assertEqual([row['income'] for row in response.context['result']['months'][:2]],
                         [Decimal('3000'), Decimal('5000')])

    def test_one_time_partial_salary_keeps_replacement_on_future_remainder(self):
        income = self.source()
        key = f'transaction:{income.pk}:2026-10'
        data = self.add_income(self.data(), amount='5000', advance_amount='2000', recurrence='once',
                               advance_date='2026-10-10', date='2026-10-25', replace_source_keys=[key])
        response = self.client.post(reverse('planning:index'), data)
        self.assertTrue(response.context['valid'], response.context['errors'])
        self.assertEqual([row['income'] for row in response.context['result']['months'][:2]],
                         [Decimal('3000'), Decimal('0')])
        self.assertEqual(response.context['result']['excluded_source_keys'], [key])
        self.assertEqual(response.context['form'].data['incomes-0-amount'], '5000')
        self.assertEqual(response.context['result']['daily'][0]['date'], '2026-10-25')

    def test_invalid_advance_amount_or_date_remains_recoverable(self):
        for values in ({'advance_amount': '3000', 'amount': '2000', 'advance_date': '2026-10-20'},
                       {'advance_amount': '1000', 'advance_date': '2026-11-20'},
                       {'advance_amount': '1000', 'advance_date': '2026-10-30'}):
            with self.subTest(values=values):
                data = self.add_income(self.data(), **values)
                response = self.client.post(reverse('planning:index'), data)
                self.assertFalse(response.context['valid'])
                self.assertEqual(response.context['form'].data['incomes-0-advance_amount'], values['advance_amount'])

    def test_maximum_description_remains_valid_with_generated_advance_labels(self):
        snapshot = self.open().context['snapshot']
        maximum = CashIncomeForm.base_fields['label'].max_length
        data = self.add_income(self.data(), label='L' * maximum, advance_amount='1000', advance_date='2026-10-20')
        response = self.client.post(reverse('planning:index'), data)
        self.assertTrue(response.context['valid'], response.context['errors'])
        self.assertEqual(snapshot['currency'], 'BRL')

    def test_unknown_prefixed_fields_do_not_enter_saved_payload(self):
        data = self.add_income(self.data(action='save', name='Allowlisted'))
        data['incomes-0-raw-secret-field'] = 'do-not-persist'
        data['expenses-unexpected'] = 'do-not-persist'
        response = self.client.post(reverse('planning:index'), data)
        self.assertEqual(response.status_code, 302)
        payload = ScenarioDraft.objects.get().payload
        self.assertNotIn('incomes-0-raw-secret-field', payload['inputs'])
        self.assertNotIn('expenses-unexpected', payload['inputs'])

    def test_empty_added_rows_and_invalid_amount_do_not_save(self):
        data = self.data(action='add_incomes')
        response = self.client.post(reverse('planning:index'), data)
        self.assertEqual(response.context['form'].data['incomes-TOTAL_FORMS'], '2')
        self.assertTrue(response.context['valid'], response.context['errors'])
        bad = self.add_income(self.data(), amount='not-a-number')
        response = self.client.post(reverse('planning:index'), bad, HTTP_X_CASH_PREVIEW='1')
        self.assertFalse(response.json()['valid'])
        self.assertFalse(ScenarioDraft.objects.exists())
