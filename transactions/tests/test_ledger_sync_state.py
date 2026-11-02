# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The synchronization state, page loads and the repair command (R3 steps A and B).

``transactions.services.ensure_ledger_current`` reads ``LedgerSyncState`` and
synchronizes only a ledger that is not current; writes, sign-in and
``migrate`` call it (``transactions/tests/test_ledger_triggers.py``). Every
page load that reads the derived ledger calls ``read_ledger_state`` instead
and never synchronizes: the bank, invoice, Budgets, Home, Analytics and
wealth pages. The receivers of ``transactions.ledger_state`` mark the ledger
stale when a ledger input changes through the ORM; the ``reconcile_ledger``
command repairs changes that send no signal. The clock is fixed: ``NOW`` is
12:00 in the default financial time zone (America/Sao_Paulo).
"""
from datetime import date, timedelta
from decimal import Decimal
from io import StringIO
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.management import CommandError, call_command
from django.db import connection, transaction
from django.test import override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import translation

from banking.models import Bank, BankAccount, BankMovement
from categories.models import Category
from core import clock
from sandbox.cash_flow import capture_snapshot
from transactions import ledger_state
from transactions.management.commands.reconcile_ledger import error_code
from transactions.models import LedgerSyncState, Transaction
from transactions.projection import last_forecast_month, projection_horizon
from transactions.services import (
    LEDGER_RULES_VERSION, LedgerReadState, _sync_user_ledger, ensure_ledger_current, mark_ledger_stale,
    read_ledger_state, sync_user_ledger,
)
from transactions.tests.ledger_fixtures import NOW, STATE_TABLE, TODAY, LedgerSyncStateFixture
from transactions.tests.queries import writes


class HorizonRuleTests(LedgerSyncStateFixture):
    def test_horizon_ends_on_the_last_day_of_its_month(self):
        for reference, months, expected in (
            (date(2026, 11, 2), 12, date(2027, 11, 30)),
            (date(2026, 1, 31), 1, date(2026, 2, 28)),
            (date(2028, 1, 31), 1, date(2028, 2, 29)),
            (date(2026, 11, 2), 0, date(2026, 11, 30)),
            (date(2026, 12, 31), 12, date(2027, 12, 31)),
        ):
            with self.subTest(reference=reference, months=months):
                self.assertEqual(projection_horizon(reference, months), expected)
        self.assertEqual(projection_horizon(), date(2027, 10, 31))

    def test_rules_version_2_makes_a_version_1_state_outdated(self):
        self.assertEqual(LEDGER_RULES_VERSION, 2)
        LedgerSyncState.objects.filter(user=self.user).update(rules_version=1)
        self.assertEqual(read_ledger_state(self.user), LedgerReadState(covered_through=None, stale=True))
        self.assertTrue(ensure_ledger_current(self.user))
        self.assertEqual(LedgerSyncState.objects.get(user=self.user).rules_version, 2)

    def test_last_forecast_month_is_the_earlier_of_the_window_and_the_covered_months(self):
        for covered_through, today, expected in (
            (None, date(2026, 12, 5), date(2027, 11, 1)),
            (date(2027, 10, 31), date(2026, 12, 5), date(2027, 10, 1)),
            (date(2027, 11, 30), date(2026, 11, 2), date(2027, 10, 1)),
            (date(2027, 11, 30), date(2026, 12, 5), date(2027, 11, 1)),
            # A partly covered month (an old to-the-day horizon) does not count.
            (date(2027, 11, 10), date(2026, 12, 5), date(2027, 10, 1)),
        ):
            with self.subTest(covered_through=covered_through, today=today):
                self.assertEqual(last_forecast_month(covered_through, today), expected)


# The wealth page is behind its review gate.
@override_settings(REVIEWED_FEATURES=frozenset({'wealth'}))
class DailySynchronizationTests(LedgerSyncStateFixture):
    def read_routes(self):
        """Page loads that read the derived ledger; they only read its state (R3 step B)."""
        return [
            reverse('banking:list'),
            reverse('banking:detail', args=[self.bank.pk]),
            reverse('banking:invoices'),
            reverse('banking:card_invoices', args=[self.card.pk]),
            reverse('banking:invoice_detail', args=[self.invoice.pk]),
            reverse('planning:budgets'),
            reverse('dashboard:index'),
            reverse('analytics:index'),
            reverse('dashboard:wealth'),
        ]

    def test_fixture_state_is_current(self):
        self.assertEqual(self.state(), (TODAY, projection_horizon(TODAY)))

    def test_current_ledger_issues_no_write_on_get(self):
        for url in self.read_routes():
            with self.subTest(url=url):
                response, statements, synchronizations = self.get_counting(url)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(statements, [])
                self.assertEqual(synchronizations, 0)

    def test_current_ledger_check_is_one_select(self):
        for check in (ensure_ledger_current, read_ledger_state):
            with self.subTest(check=check.__name__), CaptureQueriesContext(connection) as queries:
                check(self.user)
            self.assertEqual(len(queries), 1)
            self.assertIn(f'FROM {STATE_TABLE}', queries[0]['sql'])
        self.assertEqual(read_ledger_state(self.user),
                         LedgerReadState(covered_through=projection_horizon(TODAY), stale=False))

    def test_page_loads_never_synchronize(self):
        def stale():
            Transaction.objects.create(
                user=self.user, title='Unsynchronized purchase', amount=Decimal('10.00'),
                transaction_type='EXPENSE', category=self.expense, payment_channel='ACCOUNT',
                bank_account=self.account, date=TODAY)

        def outdated_rules():
            LedgerSyncState.objects.filter(user=self.user).update(rules_version=LEDGER_RULES_VERSION - 1)

        def missing_state():
            LedgerSyncState.objects.filter(user=self.user).delete()

        cases = {
            'stale': (stale, NOW), 'outdated rules': (outdated_rules, NOW), 'missing state': (missing_state, NOW),
            'later day': (None, NOW + timedelta(days=1)), 'later month': (None, NOW + timedelta(days=45)),
        }
        # The setUp session must stay valid on the later dates; a new sign-in
        # would synchronize and hide a page load that synchronizes.
        with override_settings(SESSION_COOKIE_AGE=60 * 24 * 60 * 60):
            self.client.force_login(self.user)
            for label, (change, moment) in cases.items():
                for method in ('get', 'head'):
                    with self.subTest(case=label, method=method), transaction.atomic():
                        if change:
                            change()
                        before = self.state()
                        with patch('django.utils.timezone.now', return_value=moment):
                            for url in self.read_routes():
                                response, statements, synchronizations = self.get_counting(url, method=method)
                                self.assertEqual((url, response.status_code, statements, synchronizations),
                                                 (url, 200, [], 0))
                        self.assertEqual(self.state(), before)
                        transaction.set_rollback(True)

    def test_head_reads_only_and_other_methods_synchronize(self):
        url = reverse('planning:budgets')
        response, statements, synchronizations = self.get_counting(url, method='head')
        self.assertEqual((response.status_code, statements, synchronizations), (200, [], 0))
        with patch('planning.views.sync_user_ledger', wraps=sync_user_ledger) as synchronization:
            self.assertEqual(self.client.post(url).status_code, 200)
        self.assertEqual(synchronization.call_count, 1)
        # The POST of a payment form keeps the full synchronization too.
        with patch('banking.views.invoices.sync_user_ledger', wraps=sync_user_ledger) as synchronization:
            self.client.post(reverse('banking:invoice_detail', args=[self.invoice.pk]), {})
        self.assertEqual(synchronization.call_count, 1)
        # So does a POST to the wealth page.
        with patch('transactions.services.sync_user_ledger', wraps=sync_user_ledger) as synchronization:
            self.assertEqual(self.client.post(reverse('dashboard:wealth')).status_code, 200)
        self.assertEqual(synchronization.call_count, 1)

    def test_a_later_day_of_the_same_month_keeps_the_ledger_current(self):
        # The horizon ends on a month end, and no stored value that a page
        # reads depends on the day, so only a later month needs a
        # synchronization.
        for days, synchronizes in ((1, False), (11, False), (12, True)):
            moment = NOW + timedelta(days=days)
            with self.subTest(day=clock.local_date(moment)), transaction.atomic(), patch(
                    'django.utils.timezone.now', return_value=moment):
                self.assertEqual(ensure_ledger_current(self.user), synchronizes)
                horizon = projection_horizon(clock.today() if synchronizes else TODAY)
                self.assertEqual(self.state(), (clock.today() if synchronizes else TODAY, horizon))
                transaction.set_rollback(True)
        # A sign-in on a later day of the same month does not synchronize.
        with patch('django.utils.timezone.now', return_value=NOW + timedelta(days=5)), patch(
                'transactions.services._sync_user_ledger', wraps=_sync_user_ledger) as synchronization:
            self.client.force_login(self.user)
        self.assertEqual(synchronization.call_count, 0)
        self.assertEqual(self.state(), (TODAY, projection_horizon(TODAY)))

    def test_sync_as_of_another_date_leaves_the_ledger_stale(self):
        earlier = TODAY - timedelta(days=30)
        sync_user_ledger(self.user, through_date=earlier)
        self.assertEqual(self.state(), (None, projection_horizon(earlier)))
        self.assertTrue(ensure_ledger_current(self.user))
        self.assertEqual(self.state(), (TODAY, projection_horizon(TODAY)))

    def test_short_horizon_synchronizes(self):
        sync_user_ledger(self.user, projection_months=0)
        self.assertEqual(self.state(), (TODAY, date(2026, 10, 31)))
        self.assertTrue(ensure_ledger_current(self.user))
        self.assertEqual(self.state(), (TODAY, projection_horizon(TODAY)))
        self.assertFalse(ensure_ledger_current(self.user))

    def test_missing_state_synchronizes_and_unchanged_sync_writes_nothing(self):
        LedgerSyncState.objects.filter(user=self.user).delete()
        mark_ledger_stale(self.user.pk)  # No row: no error and no row.
        self.assertIsNone(self.state())
        self.assertEqual(read_ledger_state(self.user), LedgerReadState(covered_through=None, stale=True))
        self.assertTrue(ensure_ledger_current(self.user))
        self.assertEqual(self.state(), (TODAY, projection_horizon(TODAY)))
        with CaptureQueriesContext(connection) as queries:
            sync_user_ledger(self.user)
        self.assertEqual(writes(queries), [])

    def test_older_rules_version_is_synchronized_by_a_post_not_by_a_page_load(self):
        # A release that derives other rows from unchanged inputs increases
        # LEDGER_RULES_VERSION; a state of the earlier rules is not current.
        LedgerSyncState.objects.filter(user=self.user).update(rules_version=LEDGER_RULES_VERSION - 1)
        response, statements, synchronizations = self.get_counting(reverse('dashboard:index'))
        self.assertEqual((response.status_code, statements, synchronizations), (200, [], 0))
        self.assertEqual(LedgerSyncState.objects.get(user=self.user).rules_version, LEDGER_RULES_VERSION - 1)
        response, statements, synchronizations = self.get_counting(reverse('planning:budgets'), method='post')
        self.assertEqual((response.status_code, synchronizations), (200, 1))
        self.assertTrue(any(STATE_TABLE in sql for sql in statements), statements)
        self.assertEqual(LedgerSyncState.objects.get(user=self.user).rules_version, LEDGER_RULES_VERSION)

    def test_user_deletion_removes_the_state(self):
        # Financial rows protect their owner from deletion, so this user has
        # only the state row of its first synchronization.
        owner = get_user_model().objects.create_user('ledger-state-deleted')
        self.assertTrue(ensure_ledger_current(owner))
        self.assertEqual(self.state(owner), (TODAY, projection_horizon(TODAY)))
        owner.delete()
        self.assertEqual(list(LedgerSyncState.objects.values_list('user_id', flat=True)), [self.user.pk])


class LedgerInputInvalidationTests(LedgerSyncStateFixture):
    def test_changes_cover_every_watched_model(self):
        self.assertEqual({model for model, _change in self.changes().values()}, set(ledger_state.WATCHED_MODELS))

    def test_orm_change_of_each_watched_model_makes_the_ledger_stale_without_a_page_load_synchronization(self):
        url = reverse('banking:list')
        for label, (_model, change) in self.changes().items():
            with self.subTest(change=label), transaction.atomic():
                change()
                self.assertEqual(self.state(), (None, projection_horizon(TODAY)))
                self.assertTrue(read_ledger_state(self.user).stale)
                response, statements, synchronizations = self.get_counting(url)
                self.assertEqual((response.status_code, statements, synchronizations), (200, [], 0))
                self.assertEqual(self.state(), (None, projection_horizon(TODAY)))
                transaction.set_rollback(True)

    def test_rolled_back_change_keeps_the_ledger_current(self):
        with transaction.atomic():
            self.purchase.save()
            transaction.set_rollback(True)
        self.assertEqual(self.state(), (TODAY, projection_horizon(TODAY)))

    def test_derived_rows_written_by_synchronization_do_not_mark(self):
        BankMovement.objects.filter(source_key=f'invoice:{self.invoice.pk}').update(amount=Decimal('1.00'))
        movement = BankMovement.objects.get(source_key=f'invoice:{self.invoice.pk}')
        movement.save()
        self.invoice.save()
        self.assertEqual(self.state(), (TODAY, projection_horizon(TODAY)))


class LanguageIndependentLabelTests(LedgerSyncStateFixture):
    def automatic_movement(self):
        return BankMovement.objects.select_related('invoice__card').get(source_key=f'invoice:{self.invoice.pk}')

    def test_automatic_invoice_movement_is_stored_without_description(self):
        self.assertEqual(self.automatic_movement().description, '')

    def test_language_change_issues_no_write(self):
        with translation.override('pt-br'):
            sync_user_ledger(self.user)
        with translation.override('en'), CaptureQueriesContext(connection) as queries:
            sync_user_ledger(self.user)
        self.assertEqual(writes(queries), [])

    def test_first_sync_after_upgrade_empties_a_stored_label_once(self):
        # Before 2.0.0, synchronization stored the label in the active language.
        BankMovement.objects.filter(source_key=f'invoice:{self.invoice.pk}').update(
            description='Fatura de Automatic card de 2026-10')
        with CaptureQueriesContext(connection) as queries:
            sync_user_ledger(self.user)
        self.assertEqual(len([sql for sql in writes(queries) if '"banking_bankmovement"' in sql]), 1)
        self.assertEqual(self.automatic_movement().description, '')
        with CaptureQueriesContext(connection) as queries:
            sync_user_ledger(self.user)
        self.assertEqual(writes(queries), [])

    def test_label_is_translated_on_display(self):
        movement = self.automatic_movement()
        with translation.override('en'):
            self.assertEqual(movement.label, 'Automatic card invoice 2026-10')
        with translation.override('pt-br'):
            self.assertEqual(movement.label, 'Fatura de Automatic card de 2026-10')
        self.addCleanup(translation.activate, translation.get_language())
        url = reverse('banking:detail', args=[self.bank.pk])
        self.assertContains(self.client.get(url), 'Automatic card invoice 2026-10')
        self.client.cookies[settings.LANGUAGE_COOKIE_NAME] = 'pt-br'
        self.assertContains(self.client.get(url), 'Fatura de Automatic card de 2026-10')

    def test_cash_capture_labels_the_automatic_settlement_like_the_bank_page(self):
        # The projection plan has no label for this event; the capture adds it.
        key = f'card:{self.card.pk}:invoice:2026-11'
        for language, expected in (('en', 'Automatic card invoice 2026-11'),
                                   ('pt-br', 'Fatura de Automatic card de 2026-11')):
            with self.subTest(language=language), translation.override(language):
                events = {event['source_key']: event for event in capture_snapshot(self.user, TODAY)['events']}
                self.assertEqual(events[key]['label'], expected)

    def test_other_movements_show_their_stored_description(self):
        payment_movement = self.payment.movement
        self.assertEqual(payment_movement.label, payment_movement.description)
        self.assertTrue(payment_movement.label)

    def test_bank_page_labels_add_no_query_for_each_movement(self):
        response = self.client.get(reverse('banking:detail', args=[self.bank.pk]))
        movements = list(response.context['movements'])
        self.assertGreaterEqual(sum(1 for item in movements if item.invoice_id), 2)
        with self.assertNumQueries(0):
            labels = [item.label for item in movements]
        self.assertIn('Automatic card invoice 2026-10', labels)


class ReconcileLedgerCommandTests(LedgerSyncStateFixture):
    def run_command(self, *args):
        out, err = StringIO(), StringIO()
        call_command('reconcile_ledger', *args, stdout=out, stderr=err)
        return out.getvalue(), err.getvalue()

    def assert_no_financial_data(self, output):
        for text in ('Groceries', 'Laptop', '80.00', '93.00', '17.23', 'Checking', 'Automatic card', 'Excessive'):
            self.assertNotIn(text, output)

    def movement_amount(self):
        return BankMovement.objects.get(source_key=f'transaction:{self.purchase.pk}:2026-10').amount

    def test_repairs_a_queryset_update_and_prints_no_financial_data(self):
        Transaction.objects.filter(pk=self.purchase.pk).update(amount=Decimal('93.00'))
        # A queryset update sends no signal: the ledger stays current.
        _response, _statements, synchronizations = self.get_counting(reverse('banking:list'))
        self.assertEqual(synchronizations, 0)
        self.assertEqual(self.movement_amount(), Decimal('80.00'))
        out, err = self.run_command()
        self.assertEqual(self.movement_amount(), Decimal('93.00'))
        self.assertEqual(out.strip(), 'Ledger synchronized for 1 of 1 users.')
        self.assertEqual(err, '')
        self.assert_no_financial_data(out + err)

    def test_reports_a_failing_user_and_continues(self):
        failing = get_user_model().objects.create_user('ledger-state-failing')
        bank = Bank.objects.create(user=failing, name='Failing bank')
        account = BankAccount.objects.create(user=failing, bank=bank, name='Failing account', currency='BRL')
        category = Category.objects.create(user=failing, name='Failing expenses')
        # The ORM path of a legacy import: this fixed source exceeds the
        # occurrence limit, so its synchronization fails.
        Transaction(user=failing, title='Excessive legacy schedule', amount=Decimal('17.23'),
                    transaction_type='EXPENSE', category=category, payment_channel='ACCOUNT',
                    bank_account=account, date=date.min, is_fixed=True).save()
        later = get_user_model().objects.create_user('ledger-state-later')
        Transaction.objects.filter(pk=self.purchase.pk).update(amount=Decimal('93.00'))
        out, err = StringIO(), StringIO()
        with self.assertRaisesMessage(CommandError, 'Ledger synchronization failed for 1 of 3 users.'):
            call_command('reconcile_ledger', stdout=out, stderr=err)
        self.assertEqual(err.getvalue().strip(),
                         'Ledger synchronization failed for user ledger-state-failing: projection_limit')
        self.assertEqual(out.getvalue().strip(), 'Ledger synchronized for 2 of 3 users.')
        self.assertEqual(self.movement_amount(), Decimal('93.00'))
        self.assertEqual(self.state(later), (TODAY, projection_horizon(TODAY)))
        self.assertIsNone(self.state(failing))
        self.assert_no_financial_data(out.getvalue() + err.getvalue())

    def test_error_codes_never_include_messages(self):
        for error, code in (
            (ValidationError('Groceries 80.00', code='projection_limit'), 'projection_limit'),
            (ValidationError({'date': [ValidationError('Groceries 80.00', code='opening_date')]}), 'opening_date'),
            (ValidationError(['Groceries 80.00']), 'invalid'),
            (RuntimeError('Groceries 80.00'), 'RuntimeError'),
        ):
            with self.subTest(code=code):
                self.assertEqual(error_code(error), code)

    def test_selected_users_only(self):
        other = get_user_model().objects.create_user('ledger-state-other')
        out, _err = self.run_command('--user', 'ledger-state-other')
        self.assertEqual(out.strip(), 'Ledger synchronized for 1 of 1 users.')
        self.assertEqual(self.state(other), (TODAY, projection_horizon(TODAY)))
        with self.assertRaisesMessage(CommandError, 'Unknown users: missing-user. No ledger was synchronized.'):
            self.run_command('--user', 'ledger-state-other', '--user', 'missing-user')
