# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Security regressions of package 5.5: the runtime write guard and the tools.

Threat-model row "Ledger: writes caused by the model". The tests try statement
forms that a simple prefix check could miss, and run every tool for an owner
without the derived rows and preferences that a read could create.
"""
from datetime import date
import json

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.db import connection
from django.test import TestCase, TransactionTestCase

from accounts.models import UserPreference
from assistant import tools
from assistant.guard import WriteRefused, is_plain_select, read_only
from assistant.models import AssistantSettings
from assistant.tests.support_runner import build_finance_owner
from assistant.tests.test_tools import CALLS
from queries.tests.fixtures import ClockMixin

ATTEMPTS = (
    ' SELECT 1',
    '\nSELECT 1',
    '/* SELECT */ DELETE FROM auth_user',
    '-- SELECT\nDELETE FROM auth_user',
    'WITH doomed AS (SELECT id FROM auth_user) DELETE FROM auth_user WHERE id IN (SELECT id FROM doomed)',
    'SELECT 1; DELETE FROM auth_user',
    'SELECT 1;DELETE FROM auth_user',
    'select 1; delete from auth_user',
    'PRAGMA query_only = OFF',
    "ATTACH DATABASE ':memory:' AS other",
    'VACUUM',
    'REPLACE INTO auth_group (id, name) VALUES (9999, \'qa\')',
    'INSERT INTO auth_group (name) SELECT \'qa\'',
    'UPDATE auth_user SET is_superuser = 1',
    'DELETE FROM auth_user',
    'SAVEPOINT qa',
    'BEGIN',
    'SELECTX',
    'SELECT\x0b1',
    'SELECT\r1',
    'ＳＥＬＥＣＴ 1',
)


class StatementFormTests(TestCase):
    def test_every_disguised_write_is_refused_before_the_database(self):
        for sql in ATTEMPTS:
            with self.subTest(sql=sql):
                self.assertFalse(is_plain_select(sql))
                with read_only() as state, connection.cursor() as cursor:
                    with self.assertRaises(WriteRefused):
                        cursor.execute(sql)
                self.assertTrue(state.refused)
        self.assertFalse(Group.objects.filter(name='qa').exists())

    def test_executemany_is_refused_even_for_a_select(self):
        with read_only() as state, connection.cursor() as cursor:
            with self.assertRaises(WriteRefused):
                cursor.executemany('SELECT %s', [(1,), (2,)])
        self.assertTrue(state.refused)

    def test_lower_case_and_parenthesized_reads_still_run(self):
        with read_only() as state, connection.cursor() as cursor:
            cursor.execute('select 1')
            self.assertEqual(cursor.fetchone(), (1,))
            cursor.execute('SELECT(1)')
            self.assertEqual(cursor.fetchone(), (1,))
        self.assertFalse(state.refused)

    def test_the_raw_connection_cannot_write_or_attach_a_file_while_the_guard_runs(self):
        with read_only():
            raw = connection.connection
            for sql in ("INSERT INTO auth_group (name) VALUES ('qa-raw')", 'DELETE FROM auth_group'):
                with self.subTest(sql=sql), self.assertRaises(Exception):
                    raw.execute(sql)

    def test_get_or_create_paths_are_refused_and_write_nothing(self):
        user = get_user_model().objects.create_user('qa-guard-preference')
        with read_only() as state:
            with self.assertRaises(WriteRefused):
                UserPreference.for_user(user)
        self.assertTrue(state.refused)
        self.assertFalse(UserPreference.objects.filter(user=user).exists())


class FreshOwnerToolTests(ClockMixin, TestCase):
    """Every tool answers for an owner without preferences or derived rows.

    A read that needs ``UserPreference.for_user`` or a ledger synchronization
    would write; the guard would then refuse it and the tool would fail.
    """

    TODAY = date(2026, 11, 5)

    def test_every_tool_reads_without_a_write_for_a_new_owner(self):
        user = get_user_model().objects.create_user('qa-fresh-owner')
        self.assertFalse(UserPreference.objects.filter(user=user).exists())
        settings = AssistantSettings(user=user, include_notes=True)
        for name, arguments in CALLS.items():
            with self.subTest(tool=name):
                outcome = tools.dispatch(user, settings, name, json.dumps(arguments))
                self.assertNotEqual(outcome.error_code, 'write_refused', outcome.content)
                if name != 'get_transaction':
                    self.assertEqual(outcome.status, 'ok', outcome.content)
        self.assertFalse(UserPreference.objects.filter(user=user).exists())

    def test_every_tool_reads_without_a_write_for_a_complete_owner(self):
        owner = build_finance_owner('qa-full-owner')
        settings = AssistantSettings(user=owner.user, include_notes=True)
        for name, arguments in CALLS.items():
            if name == 'get_transaction':
                arguments = {'transaction_id': owner.noted.pk, 'include_notes': True}
            with self.subTest(tool=name):
                outcome = tools.dispatch(owner.user, settings, name, json.dumps(arguments))
                self.assertEqual(outcome.status, 'ok', outcome.content)


class ToolThatWritesTests(TransactionTestCase):
    """A tool handler that writes is refused; the row never reaches the database."""

    def test_a_handler_that_creates_a_record_is_refused_and_nothing_is_stored(self):
        user = get_user_model().objects.create_user('qa-writing-tool')

        def writer(ctx, args):
            Group.objects.create(name='qa-written-by-a-tool')
            return {}, 0

        def swallowing_writer(ctx, args):
            try:
                Group.objects.get_or_create(name='qa-swallowed')
            except WriteRefused:
                pass
            return {'looks': 'fine'}, 1

        for handler in (writer, swallowing_writer):
            tool = tools.Tool('qa_tool', 'synthetic', 'synthetic', (), tools._object({}), handler)
            with self.subTest(handler=handler.__name__):
                outcome = tools.dispatch(user, AssistantSettings(user=user), 'qa_tool', '{}', tools=(tool,))
                self.assertEqual((outcome.status, outcome.error_code), ('refused', 'write_refused'))
                self.assertNotIn('looks', outcome.content)
        self.assertFalse(Group.objects.filter(name__startswith='qa-').exists())

    def test_the_guard_ends_after_a_refusal_so_the_runner_can_store_the_audit_row(self):
        user = get_user_model().objects.create_user('qa-guard-ends')

        def writer(ctx, args):
            get_user_model().objects.filter(pk=ctx.user.pk).update(first_name='changed')
            return {}, 0

        tool = tools.Tool('qa_tool', 'synthetic', 'synthetic', (), tools._object({}), writer)
        tools.dispatch(user, AssistantSettings(user=user), 'qa_tool', '{}', tools=(tool,))
        user.refresh_from_db()
        self.assertEqual(user.first_name, '')
        get_user_model().objects.filter(pk=user.pk).update(last_name='after')
        self.assertEqual(connection.execute_wrappers, [])
        with connection.cursor() as cursor:
            cursor.execute('PRAGMA query_only')
            self.assertEqual(cursor.fetchone()[0], 0)
