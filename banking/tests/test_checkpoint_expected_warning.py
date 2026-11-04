# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The adjustment page of a balance check warns about unconfirmed recurring months (R8 with R4).

An expected occurrence is never in the tracked balance. When its cash date is
on or before the check date, the bank balance already contains it, so an
adjustment recorded before its confirmation would count it twice. The fixture
is ``CommitmentFixture`` (``TODAY`` 2026-10-20; ``rent`` 100.00 on day 10).
"""
from datetime import date
from decimal import Decimal

from django.urls import reverse

from banking.models import BankAccount
from banking.reconciliation import save_checkpoint
from transactions import commitments
from transactions.services import sync_user_ledger
from transactions.tests.commitment_fixtures import CommitmentFixture, clean_save


class ExpectedOccurrenceWarningTests(CommitmentFixture):
    def setUp(self):
        commitments.set_confirmation(self.rent, True, date(2026, 9, 1), user=self.user)
        sync_user_ledger(self.user)
        self.client.force_login(self.user)

    def adjustment_page(self, account, day):
        checkpoint = save_checkpoint(user=self.user, account=account, date=day, statement_balance=Decimal('1.00'))
        response = self.client.get(reverse('banking:checkpoint_adjustment', args=[checkpoint.pk]))
        self.assertEqual(response.status_code, 200)
        return response

    def test_expected_months_on_or_before_the_check_date_are_named(self):
        response = self.adjustment_page(self.account, date(2026, 10, 15))
        entries = response.context['expected_occurrences']
        self.assertEqual([(entry['row'].transaction_id, entry['row'].reference_month) for entry in entries],
                         [(self.rent.pk, date(2026, 9, 1)), (self.rent.pk, date(2026, 10, 1))])
        self.assertContains(response, 'data-expected-warning')
        self.assertContains(response, '2 recurring months of this account are not confirmed')
        # Each link opens a schedule window that starts at its month, so that the anchor resolves.
        schedule = reverse('transactions:schedule', args=[self.rent.pk])
        self.assertEqual([entry['schedule_url'] for entry in entries],
                         [f'{schedule}?from=2026-09', f'{schedule}?from=2026-10'])
        self.assertContains(response, f'{schedule}?from=2026-09&amp;next=')
        self.assertContains(response, '#month-2026-09')

    def test_a_link_to_a_month_before_the_default_window_resolves(self):
        commitments.set_confirmation(self.rent, True, date(2026, 3, 1), user=self.user)
        response = self.adjustment_page(self.account, date(2026, 10, 15))
        first = response.context['expected_occurrences'][0]
        self.assertEqual(first['row'].reference_month, date(2026, 3, 1))
        self.assertContains(self.client.get(first['schedule_url']), 'id="month-2026-03"')

    def test_no_warning_before_the_first_expected_date_or_after_confirmation(self):
        response = self.adjustment_page(self.account, date(2026, 9, 5))
        self.assertEqual(response.context['expected_occurrences'], [])
        self.assertNotContains(response, 'data-expected-warning')
        for month in (date(2026, 9, 1), date(2026, 10, 1)):
            commitments.confirm_occurrence(self.rent, month, user=self.user)
        response = self.adjustment_page(self.account, date(2026, 10, 16))
        self.assertEqual(response.context['expected_occurrences'], [])

    def test_expected_months_of_another_account_are_not_named(self):
        savings = clean_save(BankAccount(user=self.user, bank=self.bank, name='Savings', currency='BRL',
                                         opening_balance=Decimal('10.00'), opening_date=date(2026, 1, 1)))
        response = self.adjustment_page(savings, date(2026, 10, 15))
        self.assertEqual(response.context['expected_occurrences'], [])
        self.assertNotContains(response, 'data-expected-warning')
