import shutil
import sqlite3
import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest import mock

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import override_settings
from django.utils import timezone

from accounts.models import SecurityEvent
from backups import archive, services
from backups.management.commands import backup as backup_command
from backups.models import DailyWork
from config.testing import PASSWORD, ApiTestCase


class BackupCase(ApiTestCase):
    """A small database in a file stands for the one of the installation."""

    def setUp(self):
        super().setUp()
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder)
        settings = override_settings(
            KEY_FILE=folder / "keys" / "secrets.key", BACKUP_DIR=folder / "backups"
        )
        settings.enable()
        self.addCleanup(settings.disable)
        self.database = folder / "db.sqlite3"
        with sqlite3.connect(self.database) as live:
            live.execute("PRAGMA journal_mode=WAL")
            live.execute("CREATE TABLE note (text)")
            live.execute("INSERT INTO note VALUES ('rent')")
            live.execute("CREATE TABLE django_session (session_key)")
            live.execute("INSERT INTO django_session VALUES ('open-session')")
        live.close()
        patch = mock.patch.object(services, "database_path", return_value=self.database)
        patch.start()
        self.addCleanup(patch.stop)


class ServiceTests(BackupCase):
    def at(self, moment):
        return mock.patch("django.utils.timezone.now", return_value=moment)

    def test_a_backup_has_the_records_and_no_open_session(self):
        code = services.new_code()
        path = services.make(services.DAILY)
        content = archive.unpack(path.read_bytes(), code)
        self.assertNotIn(b"open-session", content)
        restored = archive.in_memory(content)
        self.assertEqual(restored.execute("SELECT text FROM note").fetchall(), [("rent",)])
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertEqual([row.name for row in services.backups()], [path.name])

    def test_the_installation_does_not_keep_the_code(self):
        code = services.new_code()
        kept = b"".join(file.read_bytes() for file in services._public_file().parent.iterdir())
        self.assertNotIn(code.encode(), kept)
        with self.assertRaises(archive.WrongCode):
            archive.private_key(kept.decode())

    def test_a_backup_is_made_while_somebody_writes(self):
        services.new_code()
        with sqlite3.connect(self.database) as writer:
            writer.execute("BEGIN IMMEDIATE")
            writer.execute("INSERT INTO note VALUES ('not saved')")
            services.make(services.DAILY)
        writer.close()

    def test_a_database_that_stays_busy_gives_an_error_and_not_a_wait_without_end(self):
        with sqlite3.connect(self.database) as writer, mock.patch.object(services, "PATIENCE", 0.1):
            writer.execute("BEGIN IMMEDIATE")
            target = sqlite3.connect(self.database, timeout=0)
            with self.assertRaises(services.DatabaseBusy):
                services.copy(archive.in_memory(services._snapshot()), target)
            target.close()
        writer.close()

    def test_a_damaged_database_does_not_become_a_backup(self):
        services.new_code()
        content = bytearray(self.database.read_bytes())
        content[4096:4200] = b"\xff" * 104
        self.database.write_bytes(content)
        with self.assertRaises(sqlite3.DatabaseError):
            services.make(services.DAILY)
        self.assertEqual(services.backups(), [])

    def test_each_day_has_one_backup(self):
        self.assertFalse(services.run_due())  # No code yet.
        services.new_code()
        day = datetime(2026, 12, 28, 15, tzinfo=UTC)
        for moment, made in ((day, True), (day + timedelta(hours=3), False)):
            with self.at(moment):
                self.assertIs(services.run_due(), made)
        # A computer that was off for a week makes one, not seven.
        with self.at(day + timedelta(days=7)):
            self.assertTrue(services.run_due())
            self.assertFalse(services.run_due())
        self.assertEqual(len(services.backups()), 2)

    def test_a_new_code_makes_the_backup_of_the_day_again(self):
        services.new_code()
        self.assertTrue(services.run_due())
        services.new_code()
        self.assertTrue(services.run_due())

    def test_two_processes_do_not_make_it_together_and_an_interrupted_one_does_not_block(self):
        services.new_code()
        row = DailyWork.objects.create(name=DailyWork.BACKUP, started_at=timezone.now())
        self.assertFalse(services.run_backup())
        row.started_at -= services.INTERRUPTED + timedelta(seconds=1)
        row.save()
        self.assertTrue(services.run_backup())

    def test_a_failure_is_kept_until_the_next_good_one(self):
        services.new_code()
        with (
            mock.patch.object(services, "_write", side_effect=OSError("No space left on device")),
            self.assertRaises(OSError),
        ):
            services.run_due()
        self.assertIn("No space", services.state()["error"])
        self.assertTrue(services.run_due())
        self.assertEqual(services.state()["error"], "")

    def test_the_old_ones_leave_and_each_month_keeps_one(self):
        services.new_code()
        services.folder().mkdir(parents=True)
        day = datetime(2026, 12, 28, 12, tzinfo=UTC)
        for days in range(1, 500):
            stamp = (day - timedelta(days=days)).strftime(services.STAMP)
            (services.folder() / f"tuxedo-{stamp}-daily.backup").touch()
        other = services.folder() / "my-own-file.backup"
        other.touch()
        with self.at(day):
            services.make(services.DAILY)
        names = [row.name for row in services.backups()]
        self.assertEqual(len(names), 14 + 11)
        self.assertEqual(len({name[7:13] for name in names}), 12)
        self.assertTrue(other.exists())

    def test_many_backups_in_one_day_do_not_push_out_the_other_days(self):
        services.new_code()
        services.folder().mkdir(parents=True)
        day = datetime(2026, 12, 28, 12, tzinfo=UTC)
        moments = [day - timedelta(days=days) for days in range(1, 10)]
        moments += [day - timedelta(minutes=minutes) for minutes in range(1, 30)]
        for moment in moments:
            stamp = moment.strftime(services.STAMP)
            (services.folder() / f"tuxedo-{stamp}-daily.backup").touch()
        with self.at(day):
            services.make(services.DAILY)
        self.assertEqual(len({row.name[7:15] for row in services.backups()}), 10)
        self.assertEqual(len(services.backups()), 14 + 9)

    def test_the_screen_says_when_the_last_one_is_old(self):
        services.new_code()
        services.run_due()
        self.assertFalse(services.state()["late"])
        with self.at(timezone.now() + timedelta(days=3)):
            self.assertTrue(services.state()["late"])

    def test_before_an_update_a_backup_is_made_only_when_something_changes(self):
        services.new_code()
        call_command("backup", "--before-update")
        self.assertEqual(services.backups(), [])
        with mock.patch.object(backup_command, "update_is_waiting", return_value=True):
            call_command("backup", "--before-update")
            self.assertEqual([row.kind for row in services.backups()], ["update"])
            # An update without its backup does not go on.
            with (
                mock.patch.object(services, "_write", side_effect=OSError("full")),
                self.assertRaises(CommandError),
            ):
                call_command("backup", "--before-update")


class ApiTests(BackupCase):
    PATHS = (("get", ""), ("post", "/code"), ("post", "/run"), ("get", "/files/a"))

    def confirm(self):
        self.post("/api/auth/confirm-password", {"password": PASSWORD})

    def test_nobody_without_a_session_reaches_them(self):
        self.client.logout()
        for method, path in self.PATHS:
            with self.subTest(path):
                self.assertEqual(getattr(self, method)(f"/api/backups{path}").status_code, 401)

    def test_only_the_first_user_reaches_them(self):
        self.client.force_login(self.other)
        self.confirm()
        for method, path in self.PATHS:
            with self.subTest(path):
                self.assertEqual(getattr(self, method)(f"/api/backups{path}").status_code, 404)
        self.assertFalse(self.get("/api/session").json()["manages_backups"])
        self.assertIsNone(services.read_public())

    def test_the_code_needs_the_password_and_is_recorded(self):
        later = timezone.now().timestamp() + 3600
        with mock.patch("time.time", return_value=later):
            self.assertEqual(self.post("/api/backups/code").status_code, 403)
        self.confirm()
        code = self.post("/api/backups/code").json()["code"]
        self.assertEqual(archive.public_key(code), services.read_public())
        self.assertEqual(
            SecurityEvent.objects.filter(user=self.user).first().kind, "NEW_BACKUP_CODE"
        )

    def test_a_backup_is_made_listed_and_downloaded(self):
        self.assert_errors(self.post("/api/backups/run"), 400, "__all__")
        code = services.new_code()
        state = self.post("/api/backups/run").json()
        self.assertEqual(len(state["files"]), 1)
        self.assertEqual(state, self.get("/api/backups").json())
        answer = self.get(f"/api/backups/files/{state['files'][0]['name']}")
        self.assertIn("attachment", answer.headers["Content-Disposition"])
        archive.unpack(b"".join(answer.streaming_content), code)

    def test_only_a_backup_is_downloaded(self):
        services.new_code()
        for name in ("..%2Fkeys%2Fbackup.pub", "backup.pub", "tuxedo-20260101-000000-daily.backup"):
            with self.subTest(name):
                self.assertEqual(self.get(f"/api/backups/files/{name}").status_code, 404)

    def test_a_failure_is_in_the_answer(self):
        services.new_code()
        with (
            mock.patch.object(services, "_write", side_effect=OSError("No space left")),
            self.assertLogs(services.logger, "ERROR"),
        ):
            answer = self.post("/api/backups/run")
        self.assertEqual((answer.status_code, answer.json()["error"]), (200, "No space left"))
