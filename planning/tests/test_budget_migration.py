# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Migrations 0002 and 0003 (R5): every existing category limit keeps its single-month meaning.

The test migrates back to 0001, creates limits in consecutive months and a
parent/child pair in different months, and migrates forward to 0003. Each
row ends with ``end_month == month`` and its amount unchanged, and the rows
pass the new range-overlap validation (design-4 section 5). The reverse
migration to 0001 removes the new columns and keeps the rows.
"""
from datetime import date
from decimal import Decimal

from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase


BEFORE = [('planning', '0001_initial')]
AFTER = [('planning', '0003_budget_end_month')]


class BudgetEndMonthMigrationTests(TransactionTestCase):
    def test_existing_limits_end_in_their_month_and_the_migration_reverses(self):
        executor = MigrationExecutor(connection)
        latest = executor.loader.graph.leaf_nodes()
        try:
            executor.migrate(BEFORE)
            old = executor.loader.project_state(BEFORE).apps
            user = old.get_model('auth', 'User').objects.create(username='before-r5')
            Category = old.get_model('categories', 'Category')
            parent = Category.objects.create(user=user, name='Food', transaction_type='EXPENSE')
            child = Category.objects.create(user=user, name='Lunch', transaction_type='EXPENSE', parent_category=parent)
            expected = {}
            for category, month, amount in [
                (parent, date(2026, 9, 1), '950.00'), (parent, date(2026, 10, 1), '800.00'),
                (parent, date(2026, 11, 1), '810.55'), (child, date(2026, 12, 1), '120.00'),
            ]:
                row = old.get_model('planning', 'CategoryBudget').objects.create(
                    user=user, category=category, month=month, currency='BRL', amount=Decimal(amount))
                expected[row.pk] = (month, month, Decimal(amount))
            executor = MigrationExecutor(connection)
            executor.migrate(AFTER)
            current = executor.loader.project_state(AFTER).apps
            rows = current.get_model('planning', 'CategoryBudget').objects.filter(user_id=user.pk)
            self.assertEqual({row.pk: (row.month, row.end_month, row.amount) for row in rows}, expected)
            self.assertEqual(current.get_model('planning', 'SpendingTarget').objects.count(), 0)
            goal = current.get_model('planning', 'FinancialGoal').objects.create(
                user_id=user.pk, name='Goal', target_amount='10.00')
            self.assertEqual((goal.monthly_contribution, goal.reserved_month, goal.reserved_in_month),
                             (None, None, Decimal('0.00')))
            current.get_model('planning', 'FinancialGoal').objects.filter(pk=goal.pk).delete()
            executor = MigrationExecutor(connection)
            executor.migrate(latest)
            # The migrated rows satisfy the range-overlap rule of the current model.
            from planning.models import CategoryBudget
            for row in CategoryBudget.objects.filter(user_id=user.pk):
                row.full_clean()
            executor = MigrationExecutor(connection)
            executor.migrate(BEFORE)
            self.assertNotIn('planning_spendingtarget', connection.introspection.table_names())
            with connection.cursor() as cursor:
                columns = {column.name for column in connection.introspection.get_table_description(
                    cursor, 'planning_categorybudget')}
            self.assertNotIn('end_month', columns)
            self.assertEqual(old.get_model('planning', 'CategoryBudget').objects.filter(user=user).count(), 4)
        finally:
            MigrationExecutor(connection).migrate(latest)
