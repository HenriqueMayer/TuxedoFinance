# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The runtime write guard: only plain SELECT statements run while a tool runs."""
from dataclasses import replace
import json
import sqlite3

from django.contrib.auth import get_user_model
from django.db import connection, transaction
from django.test import TestCase

from assistant import guard, tools
from assistant.models import AssistantSettings
from categories.models import Category


class StatementRuleTests(TestCase):
    def test_only_a_plain_select_passes(self):
        self.assertTrue(guard.is_plain_select('SELECT "x" FROM "t" WHERE "id" = %s'))
        self.assertTrue(guard.is_plain_select('select\n1 from t'))
        self.assertTrue(guard.is_plain_select('SELECT(1)'))
        for sql in (' SELECT 1', '\nSELECT 1', '/* x */ SELECT 1', '-- x\nSELECT 1', 'SELECTX 1',
                    'WITH t AS (SELECT 1) DELETE FROM x', 'PRAGMA query_only = OFF', 'PRAGMA user_version = 3',
                    "ATTACH DATABASE 'x.db' AS x", 'INSERT INTO t SELECT * FROM u', 'SELECT 1; DELETE FROM t',
                    'UPDATE t SET a = 1', 'DELETE FROM t', 'BEGIN', 'SAVEPOINT s1', 'VACUUM', '', None):
            with self.subTest(sql=sql):
                self.assertFalse(guard.is_plain_select(sql))


class GuardTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = get_user_model().objects.create_user('guard-owner')

    def test_reads_run_and_writes_are_refused_before_they_reach_the_database(self):
        before = Category.objects.count()
        # The savepoint keeps the refused writes from breaking the test transaction.
        with transaction.atomic(), guard.read_only() as state:
            self.assertEqual(Category.objects.count(), before)
            with self.assertRaises(guard.WriteRefused):
                Category.objects.create(user=self.user, name='Written', transaction_type='EXPENSE')
            with self.assertRaises(guard.WriteRefused):
                Category.objects.filter(user=self.user).update(name='Changed')
            with self.assertRaises(guard.WriteRefused):
                with connection.cursor() as cursor:
                    cursor.execute('PRAGMA query_only = OFF')
            with self.assertRaises(guard.WriteRefused):
                with connection.cursor() as cursor:
                    cursor.executemany('SELECT 1', [()])
        self.assertTrue(state.refused)
        self.assertEqual(Category.objects.count(), before)

    def test_an_atomic_block_is_refused(self):
        with transaction.atomic(), guard.read_only():
            with self.assertRaises(guard.WriteRefused):
                with transaction.atomic():
                    pass

    def test_sqlite_refuses_a_write_that_bypasses_the_django_cursor(self):
        connection.ensure_connection()
        with guard.read_only():
            with self.assertRaises(sqlite3.OperationalError):
                connection.connection.execute(
                    "UPDATE auth_user SET username = 'changed' WHERE id = ?", (self.user.pk,))
        self.user.refresh_from_db()
        self.assertEqual(self.user.username, 'guard-owner')

    def test_the_guard_ends_with_its_block(self):
        with guard.read_only():
            pass
        Category.objects.create(user=self.user, name='After the guard', transaction_type='EXPENSE')
        self.assertEqual(connection.connection.execute('PRAGMA query_only').fetchone()[0], 0)


def writing_tool(ctx, args):
    """A faulty tool that tries to write and hides the error."""
    try:
        Category.objects.create(user=ctx.user, name='Smuggled', transaction_type='EXPENSE')
    except Exception:
        pass
    return {'written': True}, 1


class DispatchGuardTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = get_user_model().objects.create_user('dispatch-owner')

    def test_a_tool_that_tries_to_write_is_stopped_and_recorded_as_refused(self):
        tool = replace(tools.REGISTRY['get_portfolio'], handler=writing_tool)
        outcome = tools.dispatch(self.user, AssistantSettings(user=self.user), 'get_portfolio', '{}', tools=(tool,))
        self.assertEqual((outcome.status, outcome.error_code), ('refused', 'write_refused'))
        self.assertEqual(json.loads(outcome.content)['error'], 'write_refused')
        self.assertFalse(Category.objects.filter(name='Smuggled').exists())
