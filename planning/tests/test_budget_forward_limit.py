# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""This month forecasts only months that the stored ledger rows cover (R3 step B).

Page loads do not synchronize, so the stored rows can end before the usual
forecast window: here the last synchronization was on 2026-10-20 (horizon
2027-10-31), and the page is read on 2026-12-05 in a session that started
then. This month then stops its navigation at 2027-10 and says why. A
synchronization lifts the limit again.
"""
from datetime import UTC, date, datetime
from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.db import connection
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from accounts.models import UserPreference
from banking.models import Bank, BankAccount
from categories.models import Category
from transactions.models import LedgerSyncState, Transaction
from transactions.services import _sync_user_ledger, sync_user_ledger


SYNCED = datetime(2026, 10, 20, 15, 0, tzinfo=UTC)
NOW = datetime(2026, 12, 5, 15, 0, tzinfo=UTC)
COVERAGE_MESSAGE = 'Projections are available through 2027-10.'


@override_settings(SESSION_COOKIE_AGE=90 * 24 * 60 * 60)
class BudgetForwardLimitTests(TestCase):
    @classmethod
    def setUpClass(cls):
        clock_patch = patch('django.utils.timezone.now', return_value=NOW)
        clock_patch.start()
        cls.addClassCleanup(clock_patch.stop)
        super().setUpClass()

    @classmethod
    def setUpTestData(cls):
        cls.user = get_user_model().objects.create_user('budget-forward-limit')
        UserPreference.objects.create(user=cls.user, base_currency='BRL', date_format='DMY')
        bank = Bank.objects.create(user=cls.user, name='Limit bank')
        cls.account = BankAccount.objects.create(user=cls.user, bank=bank, name='Checking', currency='BRL',
                                                 opening_balance=Decimal('1000.00'), opening_date=date(2026, 1, 1))
        category = Category.objects.create(user=cls.user, name='Limit income', transaction_type='INCOME')
        Transaction.objects.create(user=cls.user, title='Salary', amount=Decimal('3000.00'), transaction_type='INCOME',
                                   category=category, payment_channel='ACCOUNT', bank_account=cls.account,
                                   date=date(2026, 1, 5), is_fixed=True)
        with patch('django.utils.timezone.now', return_value=SYNCED):
            sync_user_ledger(cls.user)

    def setUp(self):
        # The session started on the day of the last synchronization; a new
        # sign-in on NOW would synchronize and lift the limit.
        with patch('django.utils.timezone.now', return_value=SYNCED):
            self.client.force_login(self.user)
        self.assertEqual(LedgerSyncState.objects.values_list('synced_on', 'horizon_end').get(),
                         (date(2026, 10, 20), date(2027, 10, 31)))

    def this_month(self, month):
        with patch('transactions.services._sync_user_ledger', wraps=_sync_user_ledger) as synchronization:
            with CaptureQueriesContext(connection) as queries:
                response = self.client.get(reverse('planning:index') + f'?month={month}')
        statements = [query['sql'] for query in queries
                      if query['sql'].lstrip().upper().startswith(('INSERT', 'UPDATE', 'DELETE'))
                      and '"django_session"' not in query['sql']]
        return response, statements, synchronization.call_count

    def test_page_loads_stop_the_month_navigation_at_the_covered_month(self):
        # This month (package 4.3a) replaces the old Budgets page. A month
        # after the coverage shows the current month with a notice.
        for month, shown, has_next in (('2026-12', date(2026, 12, 1), True), ('2027-09', date(2027, 9, 1), True),
                                       ('2027-10', date(2027, 10, 1), False), ('2027-11', date(2026, 12, 1), True),
                                       ('2027-12', date(2026, 12, 1), True)):
            with self.subTest(month=month):
                response, statements, synchronizations = self.this_month(month)
                self.assertEqual((response.status_code, statements, synchronizations), (200, [], 0))
                self.assertEqual(response.context['month'], shown)
                self.assertEqual(response.context['last_month'], date(2027, 10, 1))
                self.assertEqual(response.context['next_month'] is not None, has_next)
                if shown.isoformat()[:7] != month:
                    self.assertContains(response, COVERAGE_MESSAGE)

    def test_a_synchronization_restores_the_forecast_window(self):
        sync_user_ledger(self.user)
        response, statements, synchronizations = self.this_month('2027-11')
        self.assertEqual((statements, synchronizations), ([], 0))
        self.assertEqual(response.context['month'], date(2027, 11, 1))
        self.assertEqual(response.context['last_month'], date(2027, 11, 1))
