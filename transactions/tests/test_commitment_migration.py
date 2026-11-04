# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Migration 0006 (R4): additive, on existing rows, and reversible."""
from datetime import date

from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase


BEFORE = [('transactions', '0005_ledgersyncstate')]
AFTER = [('transactions', '0006_recurring_commitments')]


class CommitmentMigrationTests(TransactionTestCase):
    def test_existing_rows_get_the_defaults_and_the_migration_reverses(self):
        executor = MigrationExecutor(connection)
        latest = executor.loader.graph.leaf_nodes()
        try:
            executor.migrate(BEFORE)
            old = executor.loader.project_state(BEFORE).apps
            user = old.get_model('auth', 'User').objects.create(username='before-r4')
            bank = old.get_model('banking', 'Bank').objects.create(user=user, name='Bank')
            account = old.get_model('banking', 'BankAccount').objects.create(
                user=user, bank=bank, name='Account', currency='BRL')
            category = old.get_model('categories', 'Category').objects.create(user=user, name='Rent')
            source = old.get_model('transactions', 'Transaction').objects.create(
                user=user, title='Rent', amount='100.00', transaction_type='EXPENSE', category=category,
                payment_channel='ACCOUNT', bank_account=account, date=date(2026, 1, 10), is_fixed=True)
            executor = MigrationExecutor(connection)
            executor.migrate(AFTER)
            current = executor.loader.project_state(AFTER).apps
            item = current.get_model('transactions', 'Transaction').objects.get(pk=source.pk)
            self.assertEqual((item.requires_confirmation, item.confirmation_start), (False, None))
            self.assertEqual(current.get_model('transactions', 'ScheduleAmount').objects.count(), 0)
            self.assertEqual(current.get_model('transactions', 'OccurrenceOverride').objects.count(), 0)
            executor = MigrationExecutor(connection)
            executor.migrate(BEFORE)
            tables = connection.introspection.table_names()
            self.assertNotIn('transactions_scheduleamount', tables)
            self.assertNotIn('transactions_occurrenceoverride', tables)
            with connection.cursor() as cursor:
                columns = {column.name for column in connection.introspection.get_table_description(
                    cursor, 'transactions_transaction')}
            self.assertFalse({'requires_confirmation', 'confirmation_start'} & columns)
            self.assertTrue(old.get_model('transactions', 'Transaction').objects.filter(pk=source.pk).exists())
        finally:
            MigrationExecutor(connection).migrate(latest)
