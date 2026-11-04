# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
from datetime import UTC, date, datetime
from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.db import connection
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from accounts.models import UserPreference
from banking.models import Bank, BankAccount, CardInvoice, CreditCard
from categories.models import Category
from dashboard.services import add_months
from dashboard.tests.fixtures import DashboardFixture
from dashboard.views import _is_offset_window_safe, _is_projectable
from transactions.models import LedgerSyncState, Transaction
from transactions.projection import last_forecast_month
from transactions.services import _sync_user_ledger, sync_user_ledger
from transactions.tests.queries import writes


@patch('django.utils.timezone.localdate', return_value=date(2026, 9, 20))
class ForecastWindowTests(DashboardFixture):
    def setUp(self):
        super().setUp()
        self.transaction(date=date(2026, 9, 28), is_fixed=True)

    def test_reports_last_window_includes_late_month_cash_settlements(self, localdate):
        response = self.client.get(reverse('analytics:index'), {'charts_offset': 5})

        self.assertEqual(response.context['charts_offset'], 5)
        self.assertTrue(response.context['has_previous_window'])
        self.assertFalse(response.context['has_next_window'])
        last = response.context['evolution']['months'][-1]
        self.assertEqual(last['date'], date(2027, 8, 1))
        self.assertEqual(last['expenses'], Decimal('100.00'))
        self.assertEqual(last['closing_balance'], Decimal('-200.00'))
        self.assertContains(response, 'aria-disabled="true" aria-label="Forecast limit"', count=2)
        self.assertContains(response, '<span class="subtle-copy mr-auto">Forecast limit</span>', count=2, html=True)
        self.assertNotContains(response, 'aria-label="Next window"')

    def test_reports_reject_partial_horizon_month_and_later_requests(self, localdate):
        for offset in (6, 24):
            with self.subTest(offset=offset):
                response = self.client.get(
                    reverse('analytics:index'), {'charts_offset': offset},
                    HTTP_HX_REQUEST='true', HTTP_HX_TARGET='reports-charts',
                )
                self.assertEqual(response.context['charts_offset'], 0)
                self.assertTrue(response.context['has_next_window'])
                self.assertEqual(
                    response.context['evolution']['months'][-1]['date'],
                    date(2027, 3, 1),
                )

    def test_reports_allow_past_windows_and_require_representable_opening(self, localdate):
        response = self.client.get(reverse('analytics:index'), {'charts_offset': -24})

        self.assertEqual(response.context['charts_offset'], -24)
        self.assertTrue(response.context['has_previous_window'])
        self.assertTrue(response.context['has_next_window'])
        self.assertFalse(_is_offset_window_safe(1, 6))
        self.assertTrue(_is_offset_window_safe(1, 7))

    def test_dashboard_last_outlook_includes_late_month_cash_settlements(self, localdate):
        response = self.client.get(reverse('dashboard:index'), {'month': '2027-03'})

        self.assertEqual(response.context['selected_month_param'], '2027-03')
        self.assertFalse(response.context['has_next_month'])
        self.assertContains(response, 'aria-disabled="true" aria-label="Forecast limit"', count=1)
        self.assertContains(response, '<span class="subtle-copy mr-auto">Forecast limit</span>', count=1, html=True)
        # Since package 2.2 the outlook is only in the monthly Analytics island.
        monthly = self.client.get(reverse('analytics:index'), {'month': '2027-03'},
                                  HTTP_HX_REQUEST='true', HTTP_HX_TARGET='finance-monthly-analysis')
        self.assertFalse(monthly.context['has_next_month'])
        last = monthly.context['outlook'][-1]
        self.assertEqual(last['date'], date(2027, 8, 1))
        self.assertEqual(last['expenses'], Decimal('100.00'))
        self.assertEqual(last['projected_balance'], Decimal('-200.00'))

        outside = self.client.get(reverse('dashboard:index'), {'month': '2027-04'})
        self.assertEqual(outside.context['selected_month_param'], '2026-09')
        self.assertTrue(outside.context['has_next_month'])


SYNCED = datetime(2026, 10, 20, 15, 0, tzinfo=UTC)
READ = datetime(2026, 12, 5, 15, 0, tzinfo=UTC)
LIMIT_MARKER = 'aria-disabled="true" aria-label="Forecast limit"'


@override_settings(SESSION_COOKIE_AGE=90 * 24 * 60 * 60)
class CoverageLimitTests(TestCase):
    """Home and Analytics stop forward navigation at the stored coverage (R3 step B).

    Page loads do not synchronize, so the stored rows can end before the
    forecast window. Here the last synchronization was on 2026-10-20 (horizon
    2027-10-31), and the pages are read on 2026-12-05 in a session that
    started on the day of the synchronization; a new sign-in would
    synchronize. The window of 2026-12 reaches 2027-11, but the last covered
    month is 2027-10. A synchronizing request lifts the limit.
    """

    @classmethod
    def setUpClass(cls):
        clock_patch = patch('django.utils.timezone.now', return_value=READ)
        clock_patch.start()
        cls.addClassCleanup(clock_patch.stop)
        super().setUpClass()

    @classmethod
    def setUpTestData(cls):
        cls.user = get_user_model().objects.create_user('dashboard-coverage-limit')
        UserPreference.objects.create(user=cls.user, base_currency='BRL', date_format='DMY')
        bank = Bank.objects.create(user=cls.user, name='Coverage bank')
        account = BankAccount.objects.create(user=cls.user, bank=bank, name='Checking', currency='BRL',
                                             opening_balance=Decimal('1000.00'), opening_date=date(2026, 1, 1))
        category = Category.objects.create(user=cls.user, name='Coverage income', transaction_type='INCOME')
        Transaction.objects.create(user=cls.user, title='Salary', amount=Decimal('3000.00'), transaction_type='INCOME',
                                   category=category, payment_channel='ACCOUNT', bank_account=account,
                                   date=date(2026, 1, 5), is_fixed=True)
        with patch('django.utils.timezone.now', return_value=SYNCED):
            sync_user_ledger(cls.user)

    def setUp(self):
        with patch('django.utils.timezone.now', return_value=SYNCED):
            self.client.force_login(self.user)
        self.assertEqual(LedgerSyncState.objects.values_list('synced_on', 'horizon_end').get(),
                         (date(2026, 10, 20), date(2027, 10, 31)))

    def request(self, name, query=None, method='get', target=None):
        """Return the response, the counted writes and the synchronizations of one request.

        ``target`` sends the request as the HTMX island of that ID.
        """
        headers = {'HX-Request': 'true', 'HX-Target': target} if target else {}
        with patch('transactions.services._sync_user_ledger', wraps=_sync_user_ledger) as synchronization:
            with CaptureQueriesContext(connection) as queries:
                response = getattr(self.client, method)(reverse(name), query or {}, headers=headers)
        return response, writes(queries), synchronization.call_count

    def test_forward_limit_functions_take_the_stored_coverage(self):
        # The last selectable Home month and the last report-window anchor.
        # Coverage that ends before the windows of the current month limits
        # only forward navigation: those windows and earlier ones stay.
        for covered_through, last_home, last_anchor in (
            (date(2027, 10, 31), (2027, 5), (2027, 4)),
            (None, (2027, 6), (2027, 5)),
            (date(2027, 2, 28), (2026, 12), (2026, 12)),
        ):
            with self.subTest(covered_through=covered_through):
                self.assertTrue(_is_projectable(*last_home, covered_through))
                self.assertFalse(_is_projectable(*add_months(*last_home, 1), covered_through))
                self.assertTrue(_is_projectable(2026, 11, covered_through))
                self.assertTrue(_is_offset_window_safe(*last_anchor, covered_through))
                self.assertFalse(_is_offset_window_safe(*add_months(*last_anchor, 1), covered_through))
                self.assertTrue(_is_offset_window_safe(2026, 11, covered_through))

    def test_home_stops_at_the_last_covered_month(self):
        # A selected month shows six months, so 2027-05 is the last one.
        response, statements, synchronizations = self.request('dashboard:index', {'month': '2027-05'})
        self.assertEqual((response.status_code, statements, synchronizations), (200, [], 0))
        self.assertEqual(response.context['selected_month_param'], '2027-05')
        self.assertFalse(response.context['has_next_month'])
        self.assertContains(response, LIMIT_MARKER, count=1)
        self.assertContains(response, '<span class="subtle-copy mr-auto">Forecast limit</span>', count=1, html=True)
        outside, statements, synchronizations = self.request('dashboard:index', {'month': '2027-06'})
        self.assertEqual((statements, synchronizations), ([], 0))
        self.assertEqual(outside.context['selected_month_param'], '2026-12')
        self.assertTrue(outside.context['has_next_month'])

    def test_analytics_islands_stop_at_the_last_covered_month(self):
        for basis in ('payment', 'statement'):
            with self.subTest(basis=basis):
                response, statements, synchronizations = self.request(
                    'analytics:index', {'month': '2027-05', 'charts_offset': 4, 'basis': basis})
                self.assertEqual((response.status_code, statements, synchronizations), (200, [], 0))
                self.assertEqual(response.context['charts_offset'], 4)
                self.assertFalse(response.context['has_next_window'])
                self.assertEqual(response.context['evolution']['months'][-1]['date'], date(2027, 10, 1))
                self.assertFalse(response.context['has_next_month'])
                # Two report windows and the monthly island.
                self.assertContains(response, LIMIT_MARKER, count=3)
        charts, statements, synchronizations = self.request(
            'analytics:index', {'charts_offset': 5}, target='reports-charts')
        self.assertEqual((statements, synchronizations), ([], 0))
        self.assertEqual(charts.context['charts_offset'], 0)
        monthly, statements, synchronizations = self.request(
            'analytics:index', {'month': '2027-06'}, target='finance-monthly-analysis')
        self.assertEqual((statements, synchronizations), ([], 0))
        self.assertEqual(monthly.context['selected_month_param'], '2026-12')

    def assert_forecast_window(self):
        """Home and Analytics reach the window of 2026-12: months through 2027-11."""
        home, statements, synchronizations = self.request('dashboard:index', {'month': '2027-06'})
        self.assertEqual((statements, synchronizations), ([], 0))
        self.assertEqual(home.context['selected_month_param'], '2027-06')
        self.assertFalse(home.context['has_next_month'])
        reports, statements, synchronizations = self.request('analytics:index', {'charts_offset': 5})
        self.assertEqual((statements, synchronizations), ([], 0))
        self.assertEqual(reports.context['charts_offset'], 5)
        self.assertEqual(reports.context['evolution']['months'][-1]['date'], date(2027, 11, 1))
        self.assertFalse(reports.context['has_next_window'])

    def test_a_synchronizing_post_restores_the_forecast_window(self):
        # The old Budgets POST is a redirect since package 4.3a; the wealth
        # page POST synchronizes as other writing requests do.
        with override_settings(REVIEWED_FEATURES=frozenset({'wealth'})):
            response, _statements, synchronizations = self.request('dashboard:wealth', method='post')
        self.assertEqual((response.status_code, synchronizations), (200, 1))
        self.assertEqual(LedgerSyncState.objects.values_list('synced_on', 'horizon_end').get(),
                         (date(2026, 12, 5), date(2027, 12, 31)))
        self.assert_forecast_window()

    def test_a_sign_in_restores_the_forecast_window(self):
        with patch('transactions.services._sync_user_ledger', wraps=_sync_user_ledger) as synchronization:
            self.client.force_login(self.user)
        self.assertEqual(synchronization.call_count, 1)
        self.assert_forecast_window()


NEXT_MONTH = datetime(2026, 11, 3, 15, 0, tzinfo=UTC)


def statement_months(first, last):
    """Return the first day of each month from ``first`` through ``last``."""
    months = [first]
    while months[-1] < last:
        months.append(date(*add_months(months[-1].year, months[-1].month, 1), 1))
    return months


@override_settings(SESSION_COOKIE_AGE=90 * 24 * 60 * 60)
class OpenInvoiceLimitTests(TestCase):
    """The Home open-invoice list ends at the forecast window of today (R3 step B).

    A synchronization stores the card statements through the month of its
    horizon, one month after the forecast window of its day. Page loads do
    not synchronize, so without a limit the list would change after the first
    synchronization of a month. The last synchronization is on 2026-10-20
    (horizon 2027-10-31), and the session starts on that day; a new sign-in
    would synchronize.
    """

    @classmethod
    def setUpTestData(cls):
        cls.user = get_user_model().objects.create_user('dashboard-open-invoice-limit')
        UserPreference.objects.create(user=cls.user, base_currency='BRL', date_format='DMY')
        bank = Bank.objects.create(user=cls.user, name='Invoice bank')
        account = BankAccount.objects.create(user=cls.user, bank=bank, name='Checking', currency='BRL',
                                             opening_balance=Decimal('1000.00'), opening_date=date(2026, 1, 1))
        card = CreditCard.objects.create(user=cls.user, account=account, name='Monthly card',
                                         closing_day=10, due_day=17)
        category = Category.objects.create(user=cls.user, name='Invoice expenses', transaction_type='EXPENSE')
        Transaction.objects.create(user=cls.user, title='Subscription', amount=Decimal('50.00'),
                                   transaction_type='EXPENSE', category=category, payment_channel='CREDIT_CARD',
                                   credit_card=card, date=date(2026, 1, 25), is_fixed=True)
        with patch('django.utils.timezone.now', return_value=SYNCED):
            sync_user_ledger(cls.user)

    def setUp(self):
        with patch('django.utils.timezone.now', return_value=SYNCED):
            self.client.force_login(self.user)
        self.assertEqual(LedgerSyncState.objects.values_list('synced_on', 'horizon_end').get(),
                         (date(2026, 10, 20), date(2027, 10, 31)))

    def listed(self, moment):
        """Return the statement months of the Home open-invoice list on ``moment``; the GET must not write."""
        with patch('django.utils.timezone.now', return_value=moment):
            with patch('transactions.services._sync_user_ledger', wraps=_sync_user_ledger) as synchronization:
                with CaptureQueriesContext(connection) as queries:
                    response = self.client.get(reverse('dashboard:index'))
        self.assertEqual((response.status_code, writes(queries), synchronization.call_count), (200, [], 0))
        months = [invoice.reference_month for invoice in response.context['open_invoices']]
        preview = response.context['open_invoices_preview']
        self.assertEqual(response.context['open_invoices_hidden'], len(months) - len(preview))
        return months

    def synchronized_on(self, moment):
        with patch('django.utils.timezone.now', return_value=moment):
            sync_user_ledger(self.user)

    def stored_months(self):
        return set(CardInvoice.objects.filter(user=self.user).values_list('reference_month', flat=True))

    def test_the_list_does_not_depend_on_the_month_of_the_last_synchronization(self):
        # On 2026-11-03 the stored statements end at 2027-10, the last month
        # of the window. A synchronization on that day adds 2027-11.
        self.assertEqual(max(self.stored_months()), date(2027, 10, 1))
        expected = statement_months(date(2026, 11, 1), date(2027, 10, 1))
        self.assertEqual(self.listed(NEXT_MONTH), expected)
        self.synchronized_on(NEXT_MONTH)
        self.assertEqual(max(self.stored_months()), date(2027, 11, 1))
        self.assertEqual(self.listed(NEXT_MONTH), expected)

    def test_the_list_ends_at_the_window_also_after_a_synchronization_of_the_day(self):
        # On 2026-12-05 the window ends at 2027-11. The stored rows end at
        # 2027-10 until a synchronization, which stores 2027-12 too.
        self.assertEqual(last_forecast_month(None, date(2026, 12, 5)), date(2027, 11, 1))
        self.assertEqual(self.listed(READ), statement_months(date(2026, 12, 1), date(2027, 10, 1)))
        self.synchronized_on(READ)
        self.assertEqual(max(self.stored_months()), date(2027, 12, 1))
        self.assertEqual(self.listed(READ), statement_months(date(2026, 12, 1), date(2027, 11, 1)))
