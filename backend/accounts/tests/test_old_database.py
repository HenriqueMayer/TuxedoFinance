"""Version 3 starts with a new database and refuses one of version 2."""

from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection
from django.db.migrations.loader import MigrationLoader
from django.db.migrations.recorder import MigrationRecorder
from django.test import TestCase

APPS = ("accounts", "banking", "investments", "ledger", "planning")


class OldDatabaseTests(TestCase):
    def test_a_database_of_version_2_is_refused_before_any_change(self):
        recorder = MigrationRecorder(connection)
        recorder.record_applied("banking", "0001_initial")
        before = set(recorder.applied_migrations())
        with self.assertRaisesMessage(CommandError, "version 2"):
            call_command("migrate", verbosity=0)
        self.assertEqual(set(recorder.applied_migrations()), before)

    def test_a_database_of_this_version_is_accepted(self):
        call_command("migrate", verbosity=0)

    def test_no_migration_has_a_name_of_version_2(self):
        names = {name for app, name in MigrationLoader(None).disk_migrations if app in APPS}
        self.assertNotIn("0001_initial", names)
