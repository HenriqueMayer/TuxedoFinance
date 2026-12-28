"""The whole way back, with the real commands on real files: a lost computer and a copy."""

import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase

CREATE = """
from django.contrib.auth import get_user_model
from backups import services
from banking.models import Bank
user = get_user_model().objects.create_user("ana", password="a-long-test-passphrase-42")
Bank.objects.create(user=user, name="Old bank")
print(services.new_code())
"""
READ = """
from django.contrib.auth import authenticate
from banking.models import Bank
print(bool(authenticate(username="ana", password="a-long-test-passphrase-42")),
      *Bank.objects.values_list("name", flat=True))
"""


class RestoreTests(SimpleTestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root)

    def run_on(self, computer, *arguments, typed="", fails=False):
        home = self.root / computer
        result = subprocess.run(
            [sys.executable, "-B", "manage.py", *arguments],
            cwd=settings.BASE_DIR,
            env={
                "PATH": os.environ["PATH"],
                "SECRET_KEY": computer,
                "TUXEDO_ENV_FILE": os.devnull,
                "TUXEDO_DATA_DIR": str(home / "data"),
                "TUXEDO_KEY_FILE": str(home / "keys" / "secrets.key"),
                "TUXEDO_BACKUP_DIR": str(home / "backups"),
                "LOG_LEVEL": "ERROR",
            },
            input=typed,
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode != 0, fails, result.stderr)
        return result.stderr if fails else result.stdout

    def shell(self, computer, code):
        return self.run_on(computer, "shell", "--no-imports", "-c", code).strip()

    def test_a_backup_comes_back_on_another_computer(self):
        self.run_on("old", "migrate", "--verbosity=0")
        code = self.shell("old", CREATE)
        self.run_on("old", "run_due")
        (file,) = (self.root / "old" / "backups").iterdir()

        # A wrong code changes nothing: the new computer has no database yet.
        self.assertIn("wrong", self.run_on("new", "restore", str(file), typed="AAAA", fails=True))
        self.run_on("new", "restore", str(file), typed=code)
        self.assertEqual(self.shell("new", READ), "True Old bank")
        # The next backup opens with the same code.
        self.run_on("new", "run_due")
        (again,) = (self.root / "new" / "backups").iterdir()

        # Records are replaced only on request, and stay in a file.
        self.shell("new", "from banking.models import Bank; Bank.objects.update(name='New bank')")
        error = self.run_on("new", "restore", str(again), typed=code, fails=True)
        self.assertIn("--replace", error)
        self.assertEqual(self.shell("new", READ), "True New bank")
        self.run_on("new", "restore", "--replace", str(again), typed=code)
        self.assertEqual(self.shell("new", READ), "True Old bank")
        kept = self.root / "new" / "data" / "before-restore.sqlite3"
        self.assertEqual(kept.stat().st_mode & 0o777, 0o600)
        with sqlite3.connect(kept) as before:
            self.assertEqual(
                before.execute("SELECT name FROM banking_bank").fetchall(), [("New bank",)]
            )
        before.close()

        # A backup of a newer version is refused.
        with sqlite3.connect(self.root / "old" / "data" / "db.sqlite3") as newer:
            newer.execute(
                "INSERT INTO django_migrations (app, name, applied)"
                " VALUES ('banking', '0999_future', '2030-01-01')"
            )
        newer.close()
        shutil.rmtree(self.root / "old" / "backups")
        self.run_on("old", "backup")
        (future,) = (self.root / "old" / "backups").iterdir()
        error = self.run_on("new", "restore", "--replace", str(future), typed=code, fails=True)
        self.assertIn("another version", error)
        self.assertEqual(self.shell("new", READ), "True Old bank")
