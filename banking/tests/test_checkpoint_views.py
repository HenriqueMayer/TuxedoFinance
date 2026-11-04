# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Balance check pages: ownership, CSRF, PRG, forms and account cards (R8)."""
from datetime import date
from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.db import connection
from django.test import Client, TestCase
from django.template.defaultfilters import floatformat
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from banking.models import BalanceCheckpoint, BankMovement
from banking.reconciliation import record_adjustment, save_checkpoint
from banking.services import create_movement
from banking.tests.factories import make_account


TODAY = date(2026, 11, 3)
HUGE = 2 ** 63
D = Decimal


def money(value):
    """Return an amount as the active number format shows it."""
    return floatformat(D(value), 2)


class CheckpointViewCase(TestCase):
    def setUp(self):
        clock = patch('django.utils.timezone.localdate', return_value=TODAY)
        clock.start()
        self.addCleanup(clock.stop)
        self.user = get_user_model().objects.create_user('checkpoint-views')
        self.account = make_account(self.user, opening='1000.00')
        self.account.opening_date = date(2026, 10, 1)
        self.account.save()
        create_movement(user=self.user, account=self.account, direction='DEBIT', kind='EXPENSE',
                        amount=D('200.00'), effective_date=date(2026, 10, 5))
        self.client.force_login(self.user)

    def check(self, on=date(2026, 10, 31), balance='780.00', note=''):
        return save_checkpoint(user=self.user, account=self.account, date=on, statement_balance=D(balance), note=note)

    def adjustments(self):
        return BankMovement.objects.filter(kind=BankMovement.Kind.ADJUSTMENT).count()

    def form_data(self, **values):
        return {'date': '31/10/2026', 'statement_balance': '780.00', 'note': '', **values}


class CheckpointRouteTests(CheckpointViewCase):
    def routes(self, checkpoint, adjusted):
        return [
            ('banking:account_reconciliation', self.account.pk), ('banking:checkpoint_create', self.account.pk),
            ('banking:checkpoint_update', checkpoint.pk), ('banking:checkpoint_delete', checkpoint.pk),
            ('banking:checkpoint_adjustment', checkpoint.pk), ('banking:checkpoint_adjustment_remove', adjusted.pk),
        ]

    def test_every_route_answers_the_owner_without_writes(self):
        checkpoint = self.check(balance='770.00')
        adjusted = self.check(on=date(2026, 10, 20), balance='790.00')
        record_adjustment(user=self.user, checkpoint_id=adjusted.pk, expected_difference=D('-10.00'))
        for name, pk in self.routes(checkpoint, adjusted):
            with self.subTest(route=name), CaptureQueriesContext(connection) as queries:
                response = self.client.get(reverse(name, args=[pk]))
                self.assertEqual(response.status_code, 200)
                writes = [query['sql'] for query in queries
                          if query['sql'].lstrip().upper().startswith(('INSERT', 'UPDATE', 'DELETE'))
                          and 'django_session' not in query['sql']]
                self.assertEqual(writes, [])

    def test_another_owner_and_huge_ids_get_404_without_writes(self):
        checkpoint = self.check(balance='770.00')
        adjusted = self.check(on=date(2026, 10, 20), balance='790.00')
        record_adjustment(user=self.user, checkpoint_id=adjusted.pk, expected_difference=D('-10.00'))
        intruder = get_user_model().objects.create_user('checkpoint-views-intruder')
        make_account(intruder, bank_name='Intruder bank')
        client = Client()
        client.force_login(intruder)
        before = (list(BalanceCheckpoint.objects.order_by('pk').values()), list(BankMovement.objects.values()))
        for name, pk in self.routes(checkpoint, adjusted):
            for target in (pk, HUGE):
                for method in (client.get, client.post):
                    with self.subTest(route=name, pk=target, method=method.__name__):
                        data = {**self.form_data(), 'expected_difference': '-10.00'} if method == client.post else None
                        expected = 405 if (name, method) == ('banking:account_reconciliation', client.post) else 404
                        self.assertEqual(method(reverse(name, args=[target]), data).status_code, expected)
        self.assertEqual((list(BalanceCheckpoint.objects.order_by('pk').values()),
                          list(BankMovement.objects.values())), before)

    def test_post_without_csrf_token_is_refused(self):
        checkpoint = self.check(balance='770.00')
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.user)
        for name, pk, data in (
            ('banking:checkpoint_create', self.account.pk, self.form_data(date='30/10/2026')),
            ('banking:checkpoint_adjustment', checkpoint.pk, {'expected_difference': '-10.00'}),
            ('banking:checkpoint_delete', checkpoint.pk, {}),
        ):
            with self.subTest(route=name):
                self.assertEqual(client.post(reverse(name, args=[pk]), data).status_code, 403)
        self.assertEqual(BalanceCheckpoint.objects.count(), 1)
        self.assertEqual(self.adjustments(), 0)

    def test_anonymous_requests_redirect_to_login(self):
        checkpoint = self.check()
        anonymous = Client()
        for name, pk in self.routes(checkpoint, checkpoint):
            with self.subTest(route=name):
                response = anonymous.get(reverse(name, args=[pk]))
                self.assertEqual(response.status_code, 302)
                self.assertIn(reverse('accounts:login'), response['Location'])


class CheckpointFormTests(CheckpointViewCase):
    def test_create_redirects_to_the_new_row_and_ignores_owner_fields(self):
        other = get_user_model().objects.create_user('checkpoint-views-other')
        foreign = make_account(other, bank_name='Other')
        response = self.client.post(reverse('banking:checkpoint_create', args=[self.account.pk]), self.form_data(
            note='From the app', account=foreign.pk, user=other.pk, adjustment='1'))
        checkpoint = BalanceCheckpoint.objects.get()
        self.assertRedirects(response, reverse('banking:account_reconciliation', args=[self.account.pk])
                             + f'#checkpoint-{checkpoint.pk}', fetch_redirect_response=False)
        self.assertEqual((checkpoint.user, checkpoint.account, checkpoint.adjustment_id, checkpoint.note),
                         (self.user, self.account, None, 'From the app'))
        self.assertEqual(checkpoint.checked_difference, D('-20.00'))
        self.assertEqual(self.adjustments(), 0)

    def test_validated_next_is_used_and_external_next_is_ignored(self):
        bank_url = reverse('banking:detail', args=[self.account.bank_id])
        url = reverse('banking:checkpoint_create', args=[self.account.pk])
        response = self.client.post(url, self.form_data(next=bank_url))
        self.assertRedirects(response, bank_url, fetch_redirect_response=False)
        response = self.client.post(url, self.form_data(date='30/10/2026', next='https://example.com/'))
        self.assertTrue(response['Location'].startswith(reverse('banking:account_reconciliation',
                                                                args=[self.account.pk])))

    def test_invalid_input_rerenders_with_values(self):
        self.check()
        url = reverse('banking:checkpoint_create', args=[self.account.pk])
        cases = {
            'future date': ({'date': '04/11/2026'}, 'date', 'The check date cannot be after today.'),
            'before opening': ({'date': '30/09/2026'}, 'date',
                               'The check cannot precede the account opening balance date.'),
            'duplicate': ({}, 'date', 'This account already has a balance check on this date.'),
            'three decimals': ({'date': '30/10/2026', 'statement_balance': '12.345'}, 'statement_balance', None),
            'text': ({'date': '30/10/2026', 'statement_balance': 'abc'}, 'statement_balance', None),
            'empty': ({'date': '30/10/2026', 'statement_balance': ''}, 'statement_balance', None),
        }
        for label, (values, field, message) in cases.items():
            with self.subTest(case=label):
                response = self.client.post(url, self.form_data(note='Keep this note', **values))
                self.assertEqual(response.status_code, 200)
                form = response.context['form']
                self.assertIn(field, form.errors)
                if message:
                    self.assertEqual(form.errors[field], [message])
                self.assertContains(response, 'value="Keep this note"')
                if 'statement_balance' in values and values['statement_balance']:
                    self.assertContains(response, f'value="{values["statement_balance"]}"')
        self.assertEqual(BalanceCheckpoint.objects.count(), 1)

    def test_form_markup_uses_shared_controls(self):
        response = self.client.get(reverse('banking:checkpoint_create', args=[self.account.pk]))
        self.assertContains(response, 'autocomplete="off"')
        self.assertContains(response, 'novalidate')
        self.assertContains(response, 'data-date-picker="true"')
        self.assertContains(response, 'data-money-input')
        self.assertContains(response, 'data-checkpoint-account')
        self.assertNotContains(response, 'name="account"')
        markup = str(response.context['form']['statement_balance'])
        self.assertNotIn('min=', markup)
        self.assertIn('step="0.01"', markup)

    def test_date_and_balance_are_disabled_while_adjusted(self):
        checkpoint = self.check()
        record_adjustment(user=self.user, checkpoint_id=checkpoint.pk, expected_difference=D('-20.00'))
        url = reverse('banking:checkpoint_update', args=[checkpoint.pk])
        form = self.client.get(url).context['form']
        self.assertTrue(form.fields['date'].disabled)
        self.assertTrue(form.fields['statement_balance'].disabled)
        self.assertFalse(form.fields['note'].disabled)
        response = self.client.post(url, self.form_data(date='30/10/2026', statement_balance='1.00', note='Kept'))
        self.assertEqual(response.status_code, 302)
        checkpoint.refresh_from_db()
        self.assertEqual((checkpoint.date, checkpoint.statement_balance, checkpoint.note),
                         (date(2026, 10, 31), D('780.00'), 'Kept'))


class AdjustmentFlowTests(CheckpointViewCase):
    def setUp(self):
        super().setUp()
        self.checkpoint = self.check()
        self.url = reverse('banking:checkpoint_adjustment', args=[self.checkpoint.pk])

    def test_confirmation_page_shows_amount_direction_and_hidden_value(self):
        later = self.check(on=date(2026, 11, 2), balance='780.00')
        response = self.client.get(self.url)
        self.assertContains(response, 'name="expected_difference" value="-20.00"')
        self.assertContains(response, f'Record an adjustment of BRL {money("-20.00")}?')
        self.assertContains(response, 'data-adjustment-direction>Debit<')
        self.assertContains(response, 'Later balance checks of this account change by the same amount.')
        self.assertContains(response, 'hx-boost="false"')
        self.assertContains(response, 'autocomplete="off"')
        self.assertIsNotNone(later)

    def test_record_post_redirects_and_is_idempotent(self):
        response = self.client.post(self.url, {'expected_difference': '-20.00'})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.adjustments(), 1)
        again = self.client.post(self.url, {'expected_difference': '-20.00'}, follow=True)
        self.assertContains(again, 'This balance check already has an adjustment.')
        self.assertEqual(self.adjustments(), 1)
        page = self.client.get(reverse('banking:account_reconciliation', args=[self.account.pk]))
        self.assertContains(page, 'Adjustment recorded:')
        self.assertContains(page, f'data-checkpoint-difference><span class="tabular-nums whitespace-nowrap">BRL {money("0")}')

    def test_stale_value_rerenders_without_writes(self):
        BalanceCheckpoint.objects.filter(pk=self.checkpoint.pk).update(statement_balance=D('770.00'))
        for value in ('-20.00', 'abc', ''):
            with self.subTest(value=value):
                response = self.client.post(self.url, {'expected_difference': value})
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, f'The difference changed to BRL {money("-30.00")}. Review it and confirm again.')
                self.assertContains(response, 'name="expected_difference" value="-30.00"')
        self.assertEqual(self.adjustments(), 0)

    def test_zero_difference_redirects_with_a_message(self):
        zero = self.check(on=date(2026, 10, 30), balance='800.00')
        url = reverse('banking:checkpoint_adjustment', args=[zero.pk])
        self.assertContains(self.client.get(url, follow=True), 'The difference is zero. No adjustment is needed.')
        self.assertContains(self.client.post(url, {'expected_difference': '0'}, follow=True),
                            'The difference is zero. No adjustment is needed.')
        self.assertEqual(self.adjustments(), 0)

    def test_remove_and_delete(self):
        self.client.post(self.url, {'expected_difference': '-20.00'})
        remove = reverse('banking:checkpoint_adjustment_remove', args=[self.checkpoint.pk])
        page = self.client.get(remove)
        self.assertContains(page, f'data-restored-difference><span class="tabular-nums whitespace-nowrap">BRL {money("-20.00")}')
        response = self.client.post(remove, follow=True)
        self.assertContains(response, f'Adjustment removed. The difference is BRL {money("-20.00")} again.')
        self.assertEqual(self.adjustments(), 0)
        self.client.post(self.url, {'expected_difference': '-20.00'})
        delete = reverse('banking:checkpoint_delete', args=[self.checkpoint.pk])
        self.assertContains(self.client.get(delete), 'Deleting this balance check also removes its adjustment movement.')
        response = self.client.post(delete)
        self.assertRedirects(response, reverse('banking:account_reconciliation', args=[self.account.pk]),
                             fetch_redirect_response=False)
        self.assertFalse(BalanceCheckpoint.objects.exists())
        self.assertEqual(self.adjustments(), 0)

    def test_delete_confirmation_form_has_autocomplete_off(self):
        response = self.client.get(reverse('banking:checkpoint_delete', args=[self.checkpoint.pk]))
        self.assertContains(response, 'autocomplete="off"')

    def test_remove_without_adjustment_redirects(self):
        remove = reverse('banking:checkpoint_adjustment_remove', args=[self.checkpoint.pk])
        self.assertEqual(self.client.get(remove).status_code, 302)
        self.assertEqual(self.client.post(remove).status_code, 302)


class AccountCardTests(CheckpointViewCase):
    def detail(self):
        return self.client.get(reverse('banking:detail', args=[self.account.bank_id]))

    def test_card_shows_menu_item_and_summary_only_with_a_check(self):
        response = self.detail()
        self.assertContains(response, 'Check bank balance')
        self.assertContains(response, reverse('banking:account_reconciliation', args=[self.account.pk]))
        self.assertNotContains(response, 'data-checkpoint-summary')
        checkpoint = self.check()
        response = self.detail()
        self.assertContains(response, 'data-checkpoint-summary')
        self.assertContains(response, f'Last check 31/10/2026: difference BRL {money("-20.00")}')
        self.assertContains(response, f'#checkpoint-{checkpoint.pk}')
        self.assertNotContains(response, 'Changed after the check')
        create_movement(user=self.user, account=self.account, direction='DEBIT', kind='EXPENSE',
                        amount=D('5.00'), effective_date=date(2026, 10, 6))
        self.assertContains(self.detail(), 'Changed after the check')

    def test_recent_activity_links_the_adjustment_to_its_check(self):
        checkpoint = self.check()
        record_adjustment(user=self.user, checkpoint_id=checkpoint.pk, expected_difference=D('-20.00'))
        response = self.detail()
        self.assertContains(response, 'Balance check adjustment')
        self.assertContains(response, 'Open balance check')
        self.assertContains(response, reverse('banking:account_reconciliation', args=[self.account.pk])
                            + f'#checkpoint-{checkpoint.pk}')

    def test_planning_row_fragment_keeps_the_summary(self):
        self.check()
        url = reverse('banking:account_planning', args=[self.account.pk])
        with patch('banking.views.workspace.sync_user_ledger'):
            response = self.client.post(url, {'enabled': '0'}, headers={'HX-Request': 'true',
                                                                        'HX-Target': f'account-row-{self.account.pk}'})
            self.assertContains(response, 'data-checkpoint-summary')
            response = self.client.post(url, {'enabled': '1'}, headers={
                'HX-Request': 'true', 'HX-Target': f'bank-positions-{self.account.bank_id}'})
            self.assertContains(response, 'data-checkpoint-summary')

    def test_bank_list_adds_no_queries_and_detail_adds_two_only_with_checks(self):
        def count(url):
            with CaptureQueriesContext(connection) as queries:
                self.assertEqual(self.client.get(url).status_code, 200)
            return len(queries)

        detail = reverse('banking:detail', args=[self.account.bank_id])
        listing = reverse('banking:list')
        before = (count(detail), count(listing))
        self.check()
        after = (count(detail), count(listing))
        # Without checks the detail page does not read them. With checks, one
        # query reads the latest checks and a second their movement totals.
        self.assertEqual(after[0] - before[0], 2)
        self.assertEqual(after[1], before[1])
