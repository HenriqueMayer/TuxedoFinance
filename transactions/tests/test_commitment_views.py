# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Monthly schedule pages of recurring sources (R4, package 3.2).

The fixture is ``CommitmentFixture``: ``TODAY`` is 2026-10-20; ``rent`` is an
account expense of 100.00 from 2026-01-10; ``gym`` is a card purchase of
50.00 whose first statement is 2026-02 (closing day 10, due day 17).
"""
from datetime import date
from decimal import Decimal
from unittest.mock import patch
from urllib.parse import quote

from django.contrib.messages import get_messages
from django.template.defaultfilters import floatformat
from django.test import Client, RequestFactory
from django.urls import reverse

from banking.models import BankMovement, LoyaltyProgram, RewardRedemption
from banking.services import sync_redemption_iof_transaction
from core.tests.test_get_writes import counted_writes, recorded_statements
from transactions import commitments
from transactions.models import OccurrenceOverride, ScheduleAmount, Transaction, TransactionSplit
from transactions.services import sync_user_ledger
from transactions.tests.commitment_fixtures import CommitmentFixture
from transactions.views.consultation import TransactionListView


D = Decimal


class CommitmentViewFixture(CommitmentFixture):
    def setUp(self):
        sync_user_ledger(self.user)
        self.client.force_login(self.user)

    def url(self, name, item, *path, **query):
        url = reverse(f'transactions:{name}', args=[item.pk, *path])
        if query:
            url += '?' + '&'.join(f'{key}={quote(str(value), safe="")}' for key, value in query.items())
        return url

    def messages(self, response):
        return [str(message) for message in get_messages(response.wsgi_request)]

    def movement(self, item, month):
        row = BankMovement.objects.filter(source_key=f'transaction:{item.pk}:{month}').first()
        return (str(row.amount), row.effective_date) if row else None

    def get_routes(self):
        """GET pages of the schedule, each with its expected status."""
        return (
            self.url('schedule', self.rent),
            self.url('schedule', self.rent, **{'from': '2026-01'}),
            self.url('schedule_amount', self.rent),
            self.url('schedule_amount', self.rent, month='2026-12'),
            self.url('occurrence_skip', self.rent, '2026-03'),
            self.url('occurrence_adjust', self.rent, '2026-03'),
            self.url('occurrence_adjust', self.gym, '2026-03'),
        )

    def legacy_and_redemption_sources(self):
        """Return a legacy fixed row with installments and a fixed reward-redemption row; validation now refuses both."""
        legacy = Transaction.objects.create(
            user=self.user, title='Legacy fixed plan', amount=D('40.00'), transaction_type='EXPENSE',
            category=self.expense, payment_channel='ACCOUNT', bank_account=self.account,
            date=date(2026, 2, 3), is_fixed=True, installments=2)
        program = LoyaltyProgram.objects.create(user=self.user, name='Miles')
        redemption = RewardRedemption.objects.create(
            user=self.user, program=program, points=D('100.00'), target_account=self.account,
            target_amount=D('10.00'), iof_amount=D('1.50'), iof_account=self.account, date=date(2026, 3, 4))
        sync_redemption_iof_transaction(redemption)
        iof = Transaction.objects.get(reward_redemption=redemption)
        Transaction.objects.filter(pk=iof.pk).update(is_fixed=True)
        return legacy, iof


class ScheduleAccessTests(CommitmentViewFixture):
    def test_other_owners_and_non_recurring_sources_get_404(self):
        one_off = self.source('Lunch', '30.00', 'ACCOUNT', date(2026, 10, 1), is_fixed=False)
        installments = self.source('Phone', '600.00', 'CREDIT_CARD', date(2026, 5, 20), is_fixed=False,
                                   installments=6)
        names = ('schedule', 'schedule_amount')
        month_names = ('occurrence_skip', 'occurrence_adjust', 'occurrence_confirm')
        for item in (self.foreign, one_off, installments):
            for name in names:
                with self.subTest(item=item.title, name=name):
                    self.assertEqual(self.client.get(self.url(name, item)).status_code, 404)
            for name in month_names:
                with self.subTest(item=item.title, name=name):
                    self.assertEqual(self.client.get(self.url(name, item, '2026-03')).status_code, 404)
                    self.assertEqual(self.client.post(self.url(name, item, '2026-03')).status_code, 404)
            for name in ('occurrence_restore', 'schedule_amount_remove'):
                with self.subTest(item=item.title, name=name):
                    self.assertEqual(self.client.post(self.url(name, item, '2026-03')).status_code, 404)

    def test_fixed_rows_with_installments_or_a_reward_redemption_get_404(self):
        for item in self.legacy_and_redemption_sources():
            for name in ('schedule', 'schedule_amount'):
                with self.subTest(item=item.title, name=name):
                    self.assertEqual(self.client.get(self.url(name, item)).status_code, 404)
            with self.subTest(item=item.title, name='occurrence_skip'):
                self.assertEqual(self.client.post(self.url('occurrence_skip', item, '2026-04')).status_code, 404)
        self.assertFalse(OccurrenceOverride.objects.exists())

    def test_anonymous_requests_go_to_sign_in(self):
        anonymous = Client()
        response = anonymous.get(self.url('schedule', self.rent))
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse('accounts:login'), response['Location'])
        self.assertEqual(anonymous.post(self.url('occurrence_skip', self.rent, '2026-03')).status_code, 302)
        self.assertFalse(OccurrenceOverride.objects.exists())

    def test_post_only_routes_refuse_get_and_the_schedule_refuses_post(self):
        for url in (self.url('occurrence_restore', self.rent, '2026-03'),
                    self.url('schedule_amount_remove', self.rent, '2026-03')):
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 405)
        self.assertEqual(self.client.post(self.url('schedule', self.rent)).status_code, 405)

    def test_invalid_months_in_paths_get_404(self):
        for month in ('2026-13', '1900-01', '2026-1x'):
            with self.subTest(month=month):
                response = self.client.get(f'/transactions/{self.rent.pk}/schedule/{month}/skip/')
                self.assertEqual(response.status_code, 404)

    def test_month_without_an_occurrence_gets_404_also_for_a_crafted_post(self):
        for month in ('2025-12', '2025-01'):
            with self.subTest(month=month):
                self.assertEqual(self.client.get(self.url('occurrence_skip', self.rent, month)).status_code, 404)
                self.assertEqual(self.client.post(self.url('occurrence_skip', self.rent, month)).status_code, 404)
                self.assertEqual(self.client.post(self.url('occurrence_adjust', self.rent, month),
                                                  {'amount': '5.00', 'date': '2025-12-02'}).status_code, 404)
        self.assertFalse(OccurrenceOverride.objects.exists())

    def test_get_and_head_never_write_or_synchronize(self):
        commitments.adjust_occurrence(self.rent, date(2026, 4, 1), user=self.user, amount=D('110.00'))
        commitments.set_confirmation(self.salary, True, date(2026, 9, 1), user=self.user)
        urls = (*self.get_routes(), self.url('occurrence_confirm', self.salary, '2026-09'),
                self.url('schedule', self.salary), reverse('transactions:list'),
                reverse('transactions:effect', args=[self.rent.pk]),
                reverse('transactions:update', args=[self.rent.pk]))
        with patch('transactions.services._sync_user_ledger') as spy:
            for url in urls:
                for method in ('get', 'head'):
                    with self.subTest(url=url, method=method), recorded_statements() as statements:
                        response = getattr(self.client, method)(url)
                        self.assertEqual(response.status_code, 200)
                        self.assertEqual(counted_writes(statements), [])
        spy.assert_not_called()

    def test_posts_need_a_csrf_token(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.user)
        for url, data in ((self.url('occurrence_skip', self.rent, '2026-03'), {}),
                          (self.url('schedule_amount', self.rent), {'month': '2026-06', 'amount': '120.00'}),
                          (self.url('occurrence_restore', self.rent, '2026-03'), {})):
            with self.subTest(url=url):
                self.assertEqual(client.post(url, data).status_code, 403)
        self.assertFalse(OccurrenceOverride.objects.exists())
        self.assertFalse(ScheduleAmount.objects.exists())


class SchedulePageTests(CommitmentViewFixture):
    def test_page_lists_the_window_with_statuses_amount_changes_and_actions(self):
        commitments.change_amount_from(self.rent, date(2026, 6, 1), D('120.00'), user=self.user)
        commitments.skip_occurrence(self.rent, date(2026, 8, 1), user=self.user)
        commitments.adjust_occurrence(self.rent, date(2026, 9, 1), user=self.user, amount=D('125.00'))
        response = self.client.get(self.url('schedule', self.rent))
        self.assertEqual(response.status_code, 200)
        rows = {entry['param']: entry for entry in response.context['rows']}
        # 3 past months, the current month and 11 later months.
        self.assertEqual(list(rows)[0], '2026-07')
        self.assertEqual(list(rows)[-1], '2027-09')
        self.assertEqual(len(rows), 15)
        self.assertEqual(rows['2026-08']['row'].status, 'SKIPPED')
        self.assertEqual(str(rows['2026-08']['label']), 'Skipped')
        # A skipped month shows no "was" amount.
        self.assertFalse(rows['2026-08']['changed'])
        self.assertEqual((str(rows['2026-09']['label']), rows['2026-09']['changed']), ('Adjusted', True))
        self.assertEqual(str(rows['2026-10']['label']), 'Scheduled')
        self.assertContains(response, 'id="month-2026-08"')
        self.assertContains(response, 'name="schedule-month-actions"')
        self.assertContains(response, f'was {floatformat(D("120.00"), 2)}')
        self.assertContains(response, 'Undo month change')
        self.assertContains(response, 'schedule-status-help')
        self.assertContains(response, reverse('transactions:schedule_amount_remove', args=[self.rent.pk, '2026-06']))
        self.assertEqual(response.context['current_amount'], D('120.00'))
        self.assertEqual([month for month, _amount in response.context['amount_changes']], [date(2026, 6, 1)])

    def test_window_navigation_is_clipped_to_the_schedule(self):
        response = self.client.get(self.url('schedule', self.rent, **{'from': '2025-01'}))
        self.assertEqual(response.context['window_start'], date(2026, 1, 1))
        self.assertEqual(response.context['previous_from'], '')
        self.assertEqual(response.context['next_from'], '2027-04')
        later = self.client.get(self.url('schedule', self.rent, **{'from': '2027-04'}))
        self.assertEqual(later.context['previous_from'], '2026-01')
        self.assertTrue(later.context['show_reset'])
        ended = self.source('Course', '80.00', 'ACCOUNT', date(2026, 9, 5), fixed_until=date(2026, 12, 5))
        response = self.client.get(self.url('schedule', ended))
        self.assertEqual([entry['param'] for entry in response.context['rows']],
                         ['2026-09', '2026-10', '2026-11', '2026-12'])
        self.assertEqual((response.context['previous_from'], response.context['next_from']), ('', ''))

    def test_card_months_show_the_statement_and_its_due_date(self):
        response = self.client.get(self.url('schedule', self.gym, **{'from': '2026-02'}))
        self.assertContains(response, 'Statement Feb 2026 · due 17 Feb')
        self.assertNotContains(response, 'data-schedule-confirmation')

    def test_awaiting_months_show_a_visible_confirm_link(self):
        commitments.set_confirmation(self.rent, True, date(2026, 9, 1), user=self.user)
        response = self.client.get(self.url('schedule', self.rent))
        rows = {entry['param']: entry for entry in response.context['rows']}
        self.assertEqual(str(rows['2026-09']['label']), 'Waiting for confirmation')
        self.assertEqual(str(rows['2026-10']['label']), 'Waiting for confirmation')
        self.assertEqual(str(rows['2026-11']['label']), 'Expected')
        self.assertContains(response, 'data-schedule-confirm>', count=2)
        self.assertContains(response, 'On from September 2026')


class ActionTests(CommitmentViewFixture):
    def origin(self):
        return self.url('schedule', self.rent, **{'from': '2026-03', 'next': '/transactions/?q=Rent'})

    def test_change_amount_from_month_redirects_to_the_origin_with_the_month_anchor(self):
        response = self.client.get(self.url('schedule_amount', self.rent, month='2026-12', next=self.origin()))
        self.assertEqual(response.context['form']['month'].value(), '2026-12')
        self.assertEqual(response.context['form']['amount'].value(), D('100.00'))
        response = self.client.post(self.url('schedule_amount', self.rent),
                                    {'month': '2026-12', 'amount': '130.00', 'next': self.origin()})
        self.assertRedirects(response, self.origin() + '#month-2026-12', fetch_redirect_response=False)
        self.assertEqual(self.messages(response), ['Amount changed from December 2026 on.'])
        self.assertEqual(self.movement(self.rent, '2026-11'), ('100.00', date(2026, 11, 10)))
        self.assertEqual(self.movement(self.rent, '2026-12'), ('130.00', date(2026, 12, 10)))

    def test_default_month_is_the_next_occurrence(self):
        response = self.client.get(self.url('schedule_amount', self.rent))
        self.assertEqual(response.context['form']['month'].value(), '2026-11')

    def test_invalid_amount_changes_keep_the_values_and_the_departure_warning(self):
        cases = (
            ({'month': '2026-01', 'amount': '130.00'}, 'month',
             'Choose a month after the first month of this schedule. To change every month, edit the transaction.'),
            ({'month': '2026-12', 'amount': '0.00'}, 'amount', 'Ensure this value is greater than or equal to 0.01.'),
            ({'month': '2026-12', 'amount': '100.00'}, 'amount', 'This amount already applies from that month.'),
            ({'month': 'Dec 2026', 'amount': '130.00'}, 'month', 'Enter a month as YYYY-MM, between 1901 and 9988.'),
        )
        for data, field, message in cases:
            with self.subTest(data=data):
                response = self.client.post(self.url('schedule_amount', self.rent), {**data, 'next': self.origin()})
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.context['form'].errors[field], [message])
                self.assertContains(response, 'data-unsaved-preview')
                self.assertContains(response, f'value="{data[field]}"')
                if data[field] == 'Dec 2026':
                    # A native month input would drop text that it cannot parse.
                    self.assertContains(response, 'type="text" name="month"')
                self.assertContains(response, f'href="{self.origin()}"'.replace('&', '&amp;'))
        self.assertFalse(ScheduleAmount.objects.exists())

    def test_remove_amount_change_is_a_post(self):
        commitments.change_amount_from(self.rent, date(2026, 6, 1), D('120.00'), user=self.user)
        response = self.client.post(self.url('schedule_amount_remove', self.rent, '2026-06'), {'next': self.origin()})
        self.assertRedirects(response, self.origin(), fetch_redirect_response=False)
        self.assertEqual(self.messages(response), ['Amount change from June 2026 removed.'])
        self.assertFalse(ScheduleAmount.objects.exists())
        response = self.client.post(self.url('schedule_amount_remove', self.rent, '2026-06'))
        self.assertEqual(self.messages(response)[-1], 'This month has no amount change.')

    def test_skip_and_restore(self):
        page = self.client.get(self.url('occurrence_skip', self.rent, '2026-03', next=self.origin()))
        self.assertContains(page, 'Skip March 2026?')
        form = page.content.decode().split('data-occurrence-skip', 1)[1].split('</form>', 1)[0]
        self.assertNotIn('autofocus', form)
        self.assertLess(form.index('Skip this month</button>'), form.index('Cancel'))
        response = self.client.post(self.url('occurrence_skip', self.rent, '2026-03'), {'next': self.origin()})
        self.assertRedirects(response, self.origin() + '#month-2026-03', fetch_redirect_response=False)
        self.assertEqual(self.messages(response), ['Occurrence of March 2026 skipped.'])
        self.assertIsNone(self.movement(self.rent, '2026-03'))
        # A skipped month has no skip page; undo restores it.
        self.assertEqual(self.client.get(self.url('occurrence_skip', self.rent, '2026-03')).status_code, 404)
        response = self.client.post(self.url('occurrence_restore', self.rent, '2026-03'), {'next': self.origin()})
        self.assertRedirects(response, self.origin() + '#month-2026-03', fetch_redirect_response=False)
        self.assertEqual(self.messages(response)[-1], 'Scheduled values of March 2026 restored.')
        self.assertEqual(self.movement(self.rent, '2026-03'), ('100.00', date(2026, 3, 10)))
        response = self.client.post(self.url('occurrence_restore', self.rent, '2026-03'))
        self.assertEqual(self.messages(response)[-1], 'This month has no change to undo.')

    def test_adjust_an_account_month(self):
        page = self.client.get(self.url('occurrence_adjust', self.rent, '2026-04'))
        self.assertEqual(page.context['form']['amount'].value(), D('100.00'))
        self.assertEqual(page.context['form']['date'].value(), date(2026, 4, 10))
        response = self.client.post(self.url('occurrence_adjust', self.rent, '2026-04'),
                                    {'amount': '100.00', 'date': '05/04/2026', 'next': self.origin()})
        self.assertRedirects(response, self.origin() + '#month-2026-04', fetch_redirect_response=False)
        self.assertEqual(self.messages(response), ['Occurrence of April 2026 adjusted.'])
        self.assertEqual(self.movement(self.rent, '2026-04'), ('100.00', date(2026, 4, 5)))

    def test_invalid_adjustments(self):
        cases = (
            ({'amount': '100.00', 'date': '10/04/2026'}, 'amount', 'Change the amount or the date, or cancel.'),
            ({'amount': '100.00', 'date': '02/05/2026'}, 'date', 'The date must be in April 2026.'),
            ({'amount': '0', 'date': '10/04/2026'}, 'amount', 'Ensure this value is greater than or equal to 0.01.'),
        )
        for data, field, message in cases:
            with self.subTest(data=data):
                response = self.client.post(self.url('occurrence_adjust', self.rent, '2026-04'), data)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.context['form'].errors[field], [message])
                self.assertContains(response, 'data-unsaved-preview')
        self.assertFalse(OccurrenceOverride.objects.exists())

    def test_a_card_adjustment_has_no_date_and_warns_about_a_due_statement(self):
        page = self.client.get(self.url('occurrence_adjust', self.gym, '2026-03'))
        self.assertNotIn('date', page.context['form'].fields)
        self.assertNotContains(page, 'name="date"')
        self.assertContains(page, 'The statement of March 2026 was due on 17/03/2026. Its recorded settlement changes too.')
        response = self.client.post(self.url('occurrence_adjust', self.gym, '2026-03'),
                                    {'amount': '45.00', 'date': '2026-03-01'})
        self.assertEqual(response.status_code, 302)
        override = OccurrenceOverride.objects.get()
        self.assertEqual((override.amount, override.date), (D('45.00'), None))

    def test_confirm_a_month(self):
        commitments.set_confirmation(self.rent, True, date(2026, 9, 1), user=self.user)
        self.assertIsNone(self.movement(self.rent, '2026-09'))
        page = self.client.get(self.url('occurrence_confirm', self.rent, '2026-09'))
        self.assertEqual(page.context['form']['date'].value(), date(2026, 9, 10))
        response = self.client.post(self.url('occurrence_confirm', self.rent, '2026-09'),
                                    {'amount': '104.50', 'date': '12/09/2026', 'next': self.origin()})
        self.assertRedirects(response, self.origin() + '#month-2026-09', fetch_redirect_response=False)
        self.assertEqual(self.messages(response), ['Occurrence of September 2026 confirmed.'])
        self.assertEqual(self.movement(self.rent, '2026-09'), ('104.50', date(2026, 9, 12)))

    def test_a_crafted_adjustment_of_a_skipped_month_is_refused(self):
        commitments.skip_occurrence(self.rent, date(2026, 5, 1), user=self.user)
        self.assertEqual(self.client.get(self.url('occurrence_adjust', self.rent, '2026-05')).status_code, 404)
        response = self.client.post(self.url('occurrence_adjust', self.rent, '2026-05'),
                                    {'amount': '90.00', 'date': '10/05/2026'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['form'].non_field_errors(),
                         ['This month is skipped. Choose Undo month change before you adjust it.'])
        self.assertEqual(OccurrenceOverride.objects.get().status, OccurrenceOverride.Status.SKIPPED)
        self.assertIsNone(self.movement(self.rent, '2026-05'))

    def test_confirm_default_date_is_today_when_the_cash_date_is_later(self):
        water = self.source('Water', '60.00', 'ACCOUNT', date(2026, 1, 25))
        commitments.set_confirmation(water, True, date(2026, 10, 1), user=self.user)
        page = self.client.get(self.url('occurrence_confirm', water, '2026-10'))
        self.assertEqual(page.status_code, 200)
        # The cash date 2026-10-25 is after today (2026-10-20): a confirmation cannot be in the future.
        self.assertEqual(page.context['form']['date'].value(), date(2026, 10, 20))
        response = self.client.post(self.url('occurrence_confirm', water, '2026-10'),
                                    {'amount': '60.00', 'date': '20/10/2026'})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.movement(water, '2026-10'), ('60.00', date(2026, 10, 20)))

    def test_invalid_confirmations(self):
        commitments.set_confirmation(self.rent, True, date(2026, 9, 1), user=self.user)
        cases = (
            ('2026-09', {'amount': '100.00', 'date': '21/10/2026'}, 'date', 'A confirmation date cannot be in the future.'),
            ('2026-09', {'amount': '100.00', 'date': '31/08/2026'}, 'date',
             'The confirmation date cannot precede September 2026.'),
        )
        for month, data, field, message in cases:
            with self.subTest(data=data):
                response = self.client.post(self.url('occurrence_confirm', self.rent, month), data)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.context['form'].errors[field], [message])
        # A month before the start of confirmation has no confirm page; a crafted POST is refused.
        self.assertEqual(self.client.get(self.url('occurrence_confirm', self.rent, '2026-08')).status_code, 404)
        response = self.client.post(self.url('occurrence_confirm', self.rent, '2026-08'),
                                    {'amount': '100.00', 'date': '10/08/2026'})
        self.assertEqual(response.context['form'].non_field_errors(), ['This month is before the first month to confirm.'])
        self.assertEqual(self.client.get(self.url('occurrence_confirm', self.salary, '2026-09')).status_code, 404)
        response = self.client.post(self.url('occurrence_confirm', self.salary, '2026-09'),
                                    {'amount': '1000.00', 'date': '05/09/2026'})
        self.assertEqual(response.context['form'].non_field_errors(), ['This transaction does not ask for confirmation.'])
        self.assertFalse(OccurrenceOverride.objects.exists())

    def test_unsafe_next_values_fall_back_to_the_schedule(self):
        response = self.client.post(self.url('occurrence_skip', self.rent, '2026-03'), {'next': 'https://example.com/'})
        self.assertRedirects(response, self.url('schedule', self.rent) + '#month-2026-03',
                             fetch_redirect_response=False)


class EditFormTests(CommitmentViewFixture):
    def data(self, item, **changes):
        values = {
            'title': item.title, 'amount': str(item.amount), 'transaction_type': item.transaction_type,
            'category': str(item.category_id), 'payment_channel': item.payment_channel,
            'bank_account': str(item.bank_account_id or ''), 'credit_card': str(item.credit_card_id or ''),
            'date': item.date.isoformat(), 'is_fixed': 'on', 'installments': '1', 'installment_start': '1',
            'notes': '', 'confirmation_setting_present': '1', 'next': '/transactions/',
        }
        values.update(changes)
        return {key: value for key, value in values.items() if value is not None}

    def edit(self, item, **changes):
        return self.client.post(reverse('transactions:update', args=[item.pk]), self.data(item, **changes))

    def test_the_scope_choice_is_rendered_for_a_recurring_source_with_past_months(self):
        page = self.client.get(reverse('transactions:update', args=[self.rent.pk]))
        self.assertContains(page, 'id="amount-scope-fields"')
        self.assertContains(page, 'amount-scope-help')
        self.assertContains(page, 'name="amount_scope_month" value="2026-11"')
        future = self.source('Future fee', '10.00', 'ACCOUNT', date(2026, 12, 3))
        self.assertNotContains(self.client.get(reverse('transactions:update', args=[future.pk])),
                               'id="amount-scope-fields"')
        self.assertNotContains(self.client.get(reverse('transactions:create')), 'id="amount-scope-fields"')

    def test_no_scope_choice_for_a_schedule_that_starts_this_month(self):
        current = self.source('New fee', '10.00', 'ACCOUNT', date(2026, 10, 3))
        page = self.client.get(reverse('transactions:update', args=[current.pk]))
        self.assertEqual(page.status_code, 200)
        self.assertNotContains(page, 'id="amount-scope-fields"')

    def test_effect_review_with_from_month_shows_the_stored_amount_and_the_pending_change(self):
        commitments.change_amount_from(self.rent, date(2027, 1, 1), D('125.00'), user=self.user)
        data = self.data(self.rent, amount='130.00', amount_scope='from_month', amount_scope_month='2026-11')
        url = reverse('transactions:update', args=[self.rent.pk])
        expected = ((date(2026, 11, 1), D('130.00')), (date(2027, 1, 1), D('125.00')))
        for label, response in (
                ('review', self.client.post(url, {**data, 'review_effect': '1'})),
                ('preview', self.client.post(url, data, HTTP_X_EFFECT_PREVIEW='1'))):
            with self.subTest(label):
                self.assertEqual(response.status_code, 200)
                effect = response.context['effect']
                self.assertEqual(effect['amount'], D('100.00'))
                self.assertEqual(tuple(effect['amount_changes']), expected)
                self.assertContains(response, f'BRL {floatformat(D("100.00"), 2)}</dd>')
                self.assertContains(response, f'from November 2026, BRL {floatformat(D("130.00"), 2)}')
        # A pending change in the month of a stored change replaces it, as Save does.
        response = self.client.post(url, {**data, 'amount_scope_month': '2027-01', 'review_effect': '1'})
        self.assertEqual(tuple(response.context['effect']['amount_changes']), ((date(2027, 1, 1), D('130.00')),))
        # The review keeps the submitted amount in the form and writes nothing.
        self.assertContains(response, 'value="130.00"')
        self.rent.refresh_from_db()
        self.assertEqual(self.rent.amount, D('100.00'))
        self.assertEqual(list(ScheduleAmount.objects.values_list('effective_month', 'amount')),
                         [(date(2027, 1, 1), D('125.00'))])

    def test_from_month_keeps_the_stored_amount_and_adds_an_amount_change(self):
        response = self.edit(self.rent, amount='130.00', amount_scope='from_month', amount_scope_month='2026-11')
        self.assertEqual(response.status_code, 302)
        self.rent.refresh_from_db()
        self.assertEqual(self.rent.amount, D('100.00'))
        self.assertEqual(list(ScheduleAmount.objects.values_list('effective_month', 'amount')),
                         [(date(2026, 11, 1), D('130.00'))])
        self.assertEqual(self.movement(self.rent, '2026-10'), ('100.00', date(2026, 10, 10)))
        self.assertEqual(self.movement(self.rent, '2026-11'), ('130.00', date(2026, 11, 10)))
        [message] = self.messages(response)
        self.assertIn('updated. Amount changed from November 2026 on.', message)

    def test_every_month_and_old_clients_change_the_stored_amount(self):
        for scope in ('every_month', None):
            with self.subTest(scope=scope):
                amount = '140.00' if scope else '150.00'
                response = self.edit(self.rent, amount=amount, amount_scope=scope, amount_scope_month='2026-11')
                self.assertEqual(response.status_code, 302)
                self.rent.refresh_from_db()
                self.assertEqual(self.rent.amount, D(amount))
                self.assertEqual(self.movement(self.rent, '2026-02'), (amount, date(2026, 2, 10)))
        self.assertFalse(ScheduleAmount.objects.exists())

    def test_a_source_that_stops_repeating_changes_its_stored_amount(self):
        # The scope applies only while the source repeats monthly; is_fixed is off in this POST.
        response = self.edit(self.rent, amount='130.00', is_fixed=None, amount_scope='from_month',
                             amount_scope_month='2026-11')
        self.assertEqual(response.status_code, 302)
        self.rent.refresh_from_db()
        self.assertEqual((self.rent.is_fixed, self.rent.amount), (False, D('130.00')))
        self.assertFalse(ScheduleAmount.objects.exists())

    def test_refused_amount_changes_roll_the_save_back(self):
        response = self.edit(self.rent, title='Renamed', amount='130.00', amount_scope='from_month',
                             amount_scope_month='2026-01')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['form'].errors['amount_scope_month'], [
            'Choose a month after the first month of this schedule. To change every month, edit the transaction.'])
        self.assertContains(response, 'value="130.00"')
        self.assertContains(response, 'data-amount-scope-open="true"')
        self.rent.refresh_from_db()
        self.assertEqual((self.rent.title, self.rent.amount), ('Rent', D('100.00')))
        response = self.edit(self.rent, amount='130.00', amount_scope='from_month', amount_scope_month='')
        self.assertEqual(response.context['form'].errors['amount_scope_month'],
                         ['Choose the first month of the new amount.'])
        self.assertFalse(ScheduleAmount.objects.exists())

    def test_a_split_source_cannot_change_from_a_month(self):
        TransactionSplit.objects.create(transaction=self.rent, category=self.expense, amount=D('60.00'))
        TransactionSplit.objects.create(transaction=self.rent, category=self.leisure, amount=D('40.00'))
        response = self.edit(self.rent, amount='130.00', amount_scope='from_month', amount_scope_month='2026-11')
        self.assertEqual(response.status_code, 200)
        self.assertIn('With a category split, an amount change applies to every month. Choose Every month, '
                      'or use Change amount from month… on the monthly schedule.',
                      response.context['form'].errors['amount_scope'])
        self.assertFalse(ScheduleAmount.objects.exists())

    def test_confirmation_setting_and_the_old_client_marker(self):
        page = self.client.get(reverse('transactions:update', args=[self.rent.pk]))
        self.assertContains(page, 'name="confirmation_setting_present"')
        self.assertContains(page, 'confirmation-help')
        self.assertContains(page, 'name="confirmation_start" value="2026-10"')
        self.assertContains(page, 'data-inactive-value="2026-10"')
        response = self.edit(self.rent, requires_confirmation='on', confirmation_start='2026-09')
        self.assertEqual(response.status_code, 302)
        item = Transaction.objects.get(pk=self.rent.pk)
        self.assertEqual((item.requires_confirmation, item.confirmation_start), (True, date(2026, 9, 1)))
        self.assertIsNone(self.movement(self.rent, '2026-09'))
        self.assertEqual(self.movement(self.rent, '2026-08'), ('100.00', date(2026, 8, 10)))
        # Without the marker, the stored setting stays.
        self.assertEqual(self.edit(self.rent, title='Rent 2', confirmation_setting_present=None).status_code, 302)
        item.refresh_from_db()
        self.assertEqual((item.title, item.requires_confirmation, item.confirmation_start),
                         ('Rent 2', True, date(2026, 9, 1)))
        # With the marker and no checkbox, the setting is off.
        self.assertEqual(self.edit(item, title='Rent 2').status_code, 302)
        item.refresh_from_db()
        self.assertEqual((item.requires_confirmation, item.confirmation_start), (False, None))
        self.assertEqual(self.movement(self.rent, '2026-09'), ('100.00', date(2026, 9, 10)))

    def test_card_sources_cannot_require_confirmation(self):
        response = self.edit(self.gym, bank_account=None, requires_confirmation='on', confirmation_start='2026-10')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['form'].errors['requires_confirmation'], [
            'Confirmation is available only for monthly recurring transactions paid from an account, '
            'by PIX or by debit card.'])
        self.assertFalse(Transaction.objects.get(pk=self.gym.pk).requires_confirmation)

    def test_invalid_start_month_keeps_the_text(self):
        response = self.edit(self.rent, requires_confirmation='on', confirmation_start='09/2026')
        self.assertEqual(response.context['form'].errors['confirmation_start'],
                         ['Enter a month as YYYY-MM, between 1901 and 9988.'])
        self.assertContains(response, 'value="09/2026"')
        self.assertNotContains(response, 'type="month" name="confirmation_start"')


class ListAndEffectTests(CommitmentViewFixture):
    def test_list_shows_the_schedule_item_the_current_amount_and_the_notice(self):
        commitments.change_amount_from(self.rent, date(2026, 6, 1), D('120.00'), user=self.user)
        commitments.set_confirmation(self.salary, True, date(2026, 9, 1), user=self.user)
        response = self.client.get(reverse('transactions:list'))
        self.assertContains(response, reverse('transactions:schedule', args=[self.rent.pk]))
        self.assertContains(response, f'-BRL {floatformat(D("120.00"), 2)}')
        self.assertContains(response, 'from Jun 2026')
        notice = response.context['awaiting_confirmation']
        # September and October of the salary: both cash dates (day 5) are before today.
        self.assertEqual(notice['count'], 2)
        self.assertEqual([(entry['transaction_id'], entry['month'], entry['count']) for entry in notice['sources']],
                         [(self.salary.pk, date(2026, 9, 1), 2)])
        self.assertContains(response, '2 months wait for confirmation')
        self.assertContains(response, '#month-2026-09')

    def test_current_amount_ignores_a_later_amount_change(self):
        commitments.change_amount_from(self.rent, date(2026, 6, 1), D('120.00'), user=self.user)
        commitments.change_amount_from(self.rent, date(2027, 1, 1), D('125.00'), user=self.user)
        commitments.change_amount_from(self.salary, date(2027, 1, 1), D('1100.00'), user=self.user)
        response = self.client.get(reverse('transactions:list'))
        items = {item.pk: item for item in response.context['transactions']}
        self.assertEqual((items[self.rent.pk].current_amount, items[self.rent.pk].current_amount_from),
                         (D('120.00'), date(2026, 6, 1)))
        # Only a later change: the stored amount is in effect, without "from".
        self.assertFalse(hasattr(items[self.salary.pk], 'current_amount'))
        self.assertNotContains(response, 'from Jan 2027')

    def test_notice_counts_only_months_whose_cash_date_has_passed(self):
        for title, day in (('Water', 20), ('Power', 25)):
            item = self.source(title, '60.00', 'ACCOUNT', date(2026, 1, day))
            commitments.set_confirmation(item, True, date(2026, 10, 1), user=self.user)
        response = self.client.get(reverse('transactions:list'))
        # The October months are expected today (day 20) and later (day 25): they do not wait yet.
        self.assertEqual(response.context['awaiting_confirmation'], {'count': 0, 'sources': []})
        self.assertNotContains(response, 'data-confirmation-notice')

    def test_notice_links_open_a_window_that_contains_the_first_awaiting_month(self):
        commitments.set_confirmation(self.salary, True, date(2026, 3, 1), user=self.user)
        response = self.client.get(reverse('transactions:list'))
        [entry] = response.context['awaiting_confirmation']['sources']
        self.assertEqual(entry['schedule_url'], self.url('schedule', self.salary, **{'from': '2026-03'}))
        self.assertContains(response, f"{entry['schedule_url']}&amp;next=")
        # The default window starts in July 2026; the link opens a window with March.
        self.assertNotContains(self.client.get(self.url('schedule', self.salary)), 'id="month-2026-03"')
        self.assertContains(self.client.get(entry['schedule_url']), 'id="month-2026-03"')

    def test_list_menu_has_no_schedule_item_for_a_reward_redemption_row(self):
        _legacy, iof = self.legacy_and_redemption_sources()
        response = self.client.get(reverse('transactions:list'))
        self.assertIn(iof.pk, [item.pk for item in response.context['transactions']])
        self.assertNotContains(response, reverse('transactions:schedule', args=[iof.pk]))
        self.assertContains(response, reverse('transactions:schedule', args=[self.rent.pk]))

    def test_notice_reads_the_confirmation_sources_with_one_query_without_rows(self):
        commitments.set_confirmation(self.salary, True, date(2026, 9, 1), user=self.user)
        view = TransactionListView()
        view.request = RequestFactory().get(reverse('transactions:list'))
        view.request.user = self.user
        with self.assertNumQueries(1):
            notice = view._awaiting_confirmation()
        self.assertEqual(notice['count'], 2)

    def test_list_without_awaiting_months_has_no_notice(self):
        response = self.client.get(reverse('transactions:list'))
        self.assertEqual(response.context['awaiting_confirmation']['count'], 0)
        self.assertNotContains(response, 'data-confirmation-notice')

    def test_effect_page_links_the_schedule_and_names_the_changes(self):
        commitments.change_amount_from(self.rent, date(2026, 6, 1), D('120.00'), user=self.user)
        commitments.set_confirmation(self.rent, True, date(2026, 9, 1), user=self.user)
        response = self.client.get(reverse('transactions:effect', args=[self.rent.pk]))
        self.assertContains(response, reverse('transactions:schedule', args=[self.rent.pk]))
        self.assertContains(response, f'from June 2026, BRL {floatformat(D("120.00"), 2)}')
        self.assertContains(response, 'Each month from September 2026 waits for your confirmation')
        one_off = self.source('Lunch', '30.00', 'ACCOUNT', date(2026, 10, 1), is_fixed=False)
        response = self.client.get(reverse('transactions:effect', args=[one_off.pk]))
        self.assertNotContains(response, '/schedule/')
