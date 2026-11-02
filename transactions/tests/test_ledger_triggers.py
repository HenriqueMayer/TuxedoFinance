# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Triggers that synchronize the ledger instead of page loads (R3 step B).

``transactions.ledger_state`` synchronizes after the commit of a watched ORM
change, at sign-in and after ``migrate`` for states of other ledger rules.
A trigger never raises. ``TestCase`` does not run on-commit callbacks, so the
tests capture and run them with ``captureOnCommitCallbacks``.
"""
from datetime import date, timedelta
from decimal import Decimal
from io import StringIO
from unittest.mock import patch

from django.apps import apps
from django.contrib import admin
from django.contrib.auth import get_user_model
from django.contrib.auth.signals import user_logged_in
from django.core.management.sql import emit_post_migrate_signal
from django.db import connection, transaction
from django.db.models.signals import post_migrate
from django.test import RequestFactory
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from banking.models import Bank, BankAccount, BankMovement, CardInvoiceCredit
from categories.models import Category
from transactions import ledger_state
from transactions.models import LedgerSyncState, Transaction
from transactions.projection import projection_horizon
from transactions.services import LEDGER_RULES_VERSION, _sync_user_ledger, sync_user_ledger
from transactions.tests.ledger_fixtures import NOW, STATE_TABLE, TODAY, LedgerSyncStateFixture
from transactions.tests.queries import writes


LOGGER = 'transactions.ledger_state'


def synchronizations():
    """Spy on ``_sync_user_ledger``, which every ``sync_user_ledger`` call runs."""
    return patch('transactions.services._sync_user_ledger', wraps=_sync_user_ledger)


class OnCommitSynchronizationTests(LedgerSyncStateFixture):
    def excessive_source(self, user=None, **values):
        # The ORM path of a legacy import: more than 1,200 monthly occurrences.
        return Transaction(user=user or self.user, title='Excessive legacy schedule', amount=Decimal('17.23'),
                           transaction_type='EXPENSE', category=self.expense, payment_channel='ACCOUNT',
                           bank_account=self.account, date=date.min, is_fixed=True, **values)

    def test_each_watched_change_synchronizes_once_after_its_commit(self):
        for label, (_model, change) in self.changes().items():
            with self.subTest(change=label), transaction.atomic():
                with synchronizations() as synchronization:
                    with self.captureOnCommitCallbacks(execute=True) as callbacks:
                        change()
                        self.assertEqual(self.state(), (None, projection_horizon(TODAY)))
                        self.assertEqual(synchronization.call_count, 0)
                # A delete can cascade to another watched row; the second
                # callback finds the ledger current.
                self.assertGreaterEqual(len(callbacks), 1)
                self.assertEqual(synchronization.call_count, 1)
                self.assertEqual(self.state(), (TODAY, projection_horizon(TODAY)))
                transaction.set_rollback(True)

    def test_the_synchronization_after_commit_derives_the_changed_rows(self):
        with self.captureOnCommitCallbacks(execute=True):
            self.purchase.amount = Decimal('81.00')
            self.purchase.save()
        movement = BankMovement.objects.get(source_key=f'transaction:{self.purchase.pk}:2026-10')
        self.assertEqual(movement.amount, Decimal('81.00'))

    def test_a_rolled_back_change_registers_no_synchronization(self):
        with synchronizations() as synchronization:
            with self.captureOnCommitCallbacks(execute=True) as callbacks:
                with transaction.atomic():
                    self.purchase.save()
                    transaction.set_rollback(True)
        self.assertEqual((callbacks, synchronization.call_count), ([], 0))
        self.assertEqual(self.state(), (TODAY, projection_horizon(TODAY)))

    def test_an_explicit_synchronization_makes_the_callback_one_select(self):
        with synchronizations() as synchronization:
            with self.captureOnCommitCallbacks() as callbacks:
                with transaction.atomic():
                    self.purchase.amount = Decimal('82.00')
                    self.purchase.save()
                    sync_user_ledger(self.user)
            self.assertEqual(len(callbacks), 1)
            with CaptureQueriesContext(connection) as queries:
                callbacks[0]()
        self.assertEqual(synchronization.call_count, 1)
        self.assertEqual(len(queries), 1)
        self.assertIn(f'FROM {STATE_TABLE}', queries[0]['sql'])

    def test_a_refused_synchronization_raises_nothing_and_leaves_the_ledger_stale(self):
        with self.assertLogs(LOGGER, 'WARNING') as logs:
            with self.captureOnCommitCallbacks(execute=True):
                self.excessive_source().save()
        self.assertEqual(self.state(), (None, projection_horizon(TODAY)))
        self.assertEqual(logs.output, [
            f'WARNING:{LOGGER}:Ledger synchronization after a commit was refused: projection_limit'])
        self.assertNotIn('Excessive', ''.join(logs.output))

    def test_another_error_raises_nothing_and_logs_only_its_class(self):
        with patch('transactions.services._sync_user_ledger', side_effect=RuntimeError('Groceries 80.00')):
            with self.assertLogs(LOGGER, 'ERROR') as logs:
                with self.captureOnCommitCallbacks(execute=True):
                    self.purchase.save()
        self.assertEqual(logs.output, [f'ERROR:{LOGGER}:Ledger synchronization after a commit failed: RuntimeError'])

    def test_a_deleted_user_needs_no_synchronization(self):
        owner = get_user_model().objects.create_user('ledger-trigger-deleted')
        bank = Bank.objects.create(user=owner, name='Deleted bank')
        with self.captureOnCommitCallbacks() as callbacks:
            account = BankAccount.objects.create(user=owner, bank=bank, name='Deleted account', currency='BRL')
        account.delete()
        bank.delete()
        owner.delete()
        with synchronizations() as synchronization:
            for callback in callbacks:
                callback()
        self.assertEqual(synchronization.call_count, 0)

    def test_saves_of_fields_that_synchronization_does_not_read_do_not_synchronize(self):
        with self.captureOnCommitCallbacks() as callbacks:
            self.account.planning_enabled = False
            self.account.save(update_fields=['planning_enabled', 'updated_at'])
        self.assertEqual((callbacks, self.state()), ([], (TODAY, projection_horizon(TODAY))))
        with synchronizations() as synchronization:
            response = self.client.post(reverse('banking:account_planning', args=[self.account.pk]), {'enabled': '1'})
        self.assertEqual((response.status_code, synchronization.call_count), (302, 0))
        self.assertEqual(self.state(), (TODAY, projection_horizon(TODAY)))
        with self.captureOnCommitCallbacks() as callbacks:
            self.account.name = 'Renamed checking'
            self.account.save(update_fields=['name', 'updated_at'])
        self.assertEqual((len(callbacks), self.state()), (1, (None, projection_horizon(TODAY))))

    def test_credit_admin_save_synchronizes_once(self):
        owner = admin.site._registry[CardInvoiceCredit]
        request = RequestFactory().post('/admin/')
        request.user = self.user
        self.credit.amount = Decimal('25.00')
        with synchronizations() as synchronization:
            with self.captureOnCommitCallbacks(execute=True) as callbacks:
                owner.save_model(request, self.credit, None, True)
        self.assertGreaterEqual(len(callbacks), 1)
        self.assertEqual(synchronization.call_count, 1)
        self.assertEqual(self.state(), (TODAY, projection_horizon(TODAY)))
        self.invoice.refresh_from_db()
        self.assertEqual(self.invoice.amount, Decimal('305.00'))


class SignInSynchronizationTests(LedgerSyncStateFixture):
    password = 'Ledger-trigger-password-2026!'

    def test_sign_in_on_a_new_month_synchronizes_once(self):
        later = NOW + timedelta(days=40)
        with patch('django.utils.timezone.now', return_value=later), synchronizations() as synchronization:
            self.client.force_login(self.user)
            self.client.force_login(self.user)
            day = TODAY + timedelta(days=40)
            self.assertEqual(self.state(), (day, projection_horizon(day)))
        self.assertEqual(synchronization.call_count, 1)
        self.assertEqual(projection_horizon(day), date(2027, 11, 30))

    def test_a_refused_sign_in_synchronization_still_signs_in(self):
        user = get_user_model().objects.create_user('ledger-trigger-sign-in', password=self.password)
        category = Category.objects.create(user=user, name='Sign-in expenses')
        bank = Bank.objects.create(user=user, name='Sign-in bank')
        account = BankAccount.objects.create(user=user, bank=bank, name='Sign-in account', currency='BRL')
        Transaction(user=user, title='Excessive legacy schedule', amount=Decimal('17.23'), transaction_type='EXPENSE',
                    category=category, payment_channel='ACCOUNT', bank_account=account, date=date.min,
                    is_fixed=True).save()
        self.client.logout()
        with self.assertLogs(LOGGER, 'WARNING') as logs:
            response = self.client.post(reverse('accounts:login'),
                                        {'username': user.username, 'password': self.password})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(int(self.client.session['_auth_user_id']), user.pk)
        self.assertEqual(logs.output, [
            f'WARNING:{LOGGER}:Ledger synchronization after a sign-in was refused: projection_limit'])
        self.assertIsNone(LedgerSyncState.objects.filter(user=user).first())


class OutdatedRulesMigrateTests(LedgerSyncStateFixture):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        # A fixed account source on day 28. The rules of version 1 projected
        # through 2027-10-20, the same day twelve months ahead, so they did
        # not derive the movement of 2027-10-28.
        cls.rent = Transaction.objects.create(
            user=cls.user, title='Rent', amount=Decimal('900.00'), transaction_type='EXPENSE',
            category=cls.expense, payment_channel='ACCOUNT', bank_account=cls.account,
            date=date(2026, 1, 28), is_fixed=True)
        _sync_user_ledger(cls.user, TODAY, date(2027, 10, 20))
        LedgerSyncState.objects.filter(user=cls.user).update(rules_version=1)

    def setUp(self):
        # No sign-in: it would synchronize the outdated state before migrate.
        pass

    def migrate_signal(self, **options):
        options = {'plan': [], 'stdout': StringIO(), **options}
        with synchronizations() as synchronization, CaptureQueriesContext(connection) as queries:
            emit_post_migrate_signal(options.pop('verbosity', 1), False, options.pop('using', 'default'), **options)
        return synchronization.call_count, writes(queries), options['stdout'].getvalue()

    def month_end_movement(self):
        return BankMovement.objects.filter(source_key=f'transaction:{self.rent.pk}:2027-10').first()

    def test_an_outdated_state_is_synchronized_once_and_reports_counts(self):
        self.assertIsNone(self.month_end_movement())
        count, _writes, output = self.migrate_signal()
        self.assertEqual(count, 1)
        self.assertEqual(self.month_end_movement().effective_date, date(2027, 10, 28))
        self.assertEqual(LedgerSyncState.objects.get(user=self.user).rules_version, LEDGER_RULES_VERSION)
        self.assertEqual(self.state(), (TODAY, projection_horizon(TODAY)))
        self.assertEqual(output, 'Ledger synchronized for 1 of 1 users with other ledger rules.\n')
        self.assertEqual(self.migrate_signal()[:2], (0, []))

    def test_current_and_missing_states_cause_no_synchronization_or_write(self):
        sync_user_ledger(self.user)
        get_user_model().objects.create_user('ledger-trigger-without-state')
        self.assertEqual(self.migrate_signal(), (0, [], ''))

    def test_a_newer_rules_version_is_synchronized(self):
        LedgerSyncState.objects.filter(user=self.user).update(rules_version=LEDGER_RULES_VERSION + 1)
        self.assertEqual(self.migrate_signal()[0], 1)
        self.assertEqual(LedgerSyncState.objects.get(user=self.user).rules_version, LEDGER_RULES_VERSION)

    def test_flush_another_database_a_missing_table_and_pending_migrations_do_nothing(self):
        self.assertEqual(self.migrate_signal(plan=None), (0, [], ''))
        with self.assertNumQueries(0):
            ledger_state.synchronize_outdated_rules(apps.get_app_config('transactions'), using='other', plan=[])
        with patch.object(connection.introspection, 'table_names', return_value=[]):
            self.assertEqual(self.migrate_signal()[0], 0)
        with patch('transactions.ledger_state.MigrationExecutor') as executor:
            executor.return_value.migration_plan.return_value = [('transactions', '0099_pending')]
            self.assertEqual(self.migrate_signal()[0], 0)
        self.assertEqual(LedgerSyncState.objects.get(user=self.user).rules_version, 1)

    def test_a_failed_user_is_logged_and_marked_stale_and_the_next_user_is_synchronized(self):
        failing = get_user_model().objects.create_user('ledger-trigger-failing')
        bank = Bank.objects.create(user=failing, name='Failing bank')
        account = BankAccount.objects.create(user=failing, bank=bank, name='Failing account', currency='BRL')
        category = Category.objects.create(user=failing, name='Failing expenses')
        source = Transaction.objects.create(
            user=failing, title='Legacy schedule', amount=Decimal('17.23'), transaction_type='EXPENSE',
            category=category, payment_channel='ACCOUNT', bank_account=account, date=date(2026, 1, 5), is_fixed=True)
        sync_user_ledger(failing)
        LedgerSyncState.objects.filter(user=failing).update(rules_version=1)
        # A queryset update sends no signal and makes the source invalid.
        Transaction.objects.filter(pk=source.pk).update(date=date.min)
        with self.assertLogs(LOGGER, 'WARNING') as logs:
            count, _writes, output = self.migrate_signal()
        self.assertEqual(count, 1)
        self.assertEqual(logs.output, [
            f'WARNING:{LOGGER}:Ledger synchronization after migrate failed for user ledger-trigger-failing: '
            'projection_limit'])
        self.assertEqual(output, 'Ledger synchronized for 1 of 2 users with other ledger rules.\n')
        self.assertEqual(LedgerSyncState.objects.filter(user=failing).values_list('synced_on', 'rules_version').get(),
                         (None, 1))
        self.assertEqual(LedgerSyncState.objects.get(user=self.user).rules_version, LEDGER_RULES_VERSION)

    def test_a_source_at_the_limit_of_the_version_1_horizon_is_refused_after_the_upgrade(self):
        # Version 1 projected through 2027-10-20. A fixed day-28 source from
        # 1927-10-28 then had 1,200 occurrences, the limit. The month-end
        # horizon 2027-10-31 adds 2027-10-28, so version 2 refuses the source
        # (docs/operations.md#upgrade-to-daily-ledger-synchronization).
        owner = get_user_model().objects.create_user('ledger-trigger-boundary')
        bank = Bank.objects.create(user=owner, name='Boundary bank')
        account = BankAccount.objects.create(user=owner, bank=bank, name='Boundary account', currency='BRL')
        category = Category.objects.create(user=owner, name='Boundary expenses')
        Transaction.objects.create(
            user=owner, title='Century rent', amount=Decimal('10.00'), transaction_type='EXPENSE',
            category=category, payment_channel='ACCOUNT', bank_account=account, date=date(1927, 10, 28), is_fixed=True)
        _sync_user_ledger(owner, TODAY, date(2027, 10, 20))
        LedgerSyncState.objects.filter(user=owner).update(rules_version=1)
        with self.assertLogs(LOGGER, 'WARNING') as logs:
            count, _writes, output = self.migrate_signal()
        self.assertEqual(count, 1)
        self.assertEqual(logs.output, [
            f'WARNING:{LOGGER}:Ledger synchronization after migrate failed for user ledger-trigger-boundary: '
            'projection_limit'])
        self.assertEqual(output, 'Ledger synchronized for 1 of 2 users with other ledger rules.\n')
        self.assertEqual(LedgerSyncState.objects.filter(user=owner).values_list('synced_on', 'rules_version').get(),
                         (None, 1))
        # The financial pages of the owner redirect to the recovery list.
        with self.assertLogs(LOGGER, 'WARNING'):
            self.client.force_login(owner)
        response = self.client.get(reverse('banking:list'))
        self.assertRedirects(response, reverse('transactions:list'), fetch_redirect_response=False)

    def test_the_receivers_are_registered_once(self):
        # ready() connects with dispatch_uid values, so a second call adds no receiver.
        apps.get_app_config('transactions').ready()
        for signal, uid in ((post_migrate, 'ledger-outdated-rules'), (user_logged_in, 'ledger-sign-in')):
            with self.subTest(uid=uid):
                self.assertEqual(sum(1 for key, *_receiver in signal.receivers if key[0] == uid), 1)
        count, _writes, output = self.migrate_signal(verbosity=0)
        self.assertEqual((count, output), (1, ''))
