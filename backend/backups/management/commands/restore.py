"""Put the records of a backup in this installation."""

import contextlib
import getpass
import os
import sqlite3
import sys
from pathlib import Path

from allauth.mfa.models import Authenticator
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.db import connection
from django.db.migrations.loader import MigrationLoader

from accounts.adapters import SECOND_FACTOR
from backups import archive, services
from config import secret_box


class Command(BaseCommand):
    help = (
        "Restore a backup. It asks for the code, and changes nothing when the backup does not open."
    )

    def add_arguments(self, parser):
        parser.add_argument("file", type=Path)
        parser.add_argument(
            "--replace",
            action="store_true",
            help="Replace the records of this installation. They stay in before-restore.sqlite3.",
        )

    def handle(self, *args, file, replace, **options):
        try:
            content = file.read_bytes()
        except OSError as error:
            raise CommandError(f"The file cannot be read: {error}") from error
        # Never an argument: the list of processes and the history of the shell keep those.
        code = getpass.getpass("Code: ") if sys.stdin.isatty() else sys.stdin.readline()
        try:
            database = archive.unpack(content, code)
        except archive.WrongCode:
            raise CommandError("The code has a wrong or a missing character.") from None
        except archive.NotABackup as error:
            raise CommandError(str(error)) from None

        with contextlib.closing(archive.in_memory(database)) as restored:
            try:
                services.check(restored)
            except sqlite3.Error as error:
                raise CommandError(str(error)) from error
            self._refuse_other_version(restored)
            path = services.database_path()
            connection.close()
            with contextlib.closing(sqlite3.connect(path)) as live:
                try:
                    self._keep_current(live, replace)
                    services.copy(restored, live)
                except services.DatabaseBusy as error:
                    raise CommandError(f"{error} Stop the application first.") from None

        call_command("migrate", interactive=False, verbosity=0)
        if services.read_public() is None:
            # The next backups open with the code that opened this one.
            services.write_public(archive.public_key(code))
        users = get_user_model().objects.count()
        self.stdout.write(f"Restored: {file.name}. Users: {users}. Everybody signs in again.")
        for name in self._without_key():
            self.stdout.write(
                f"The second factor of {name} does not work here, because its key is not in a "
                f"backup. Run: python manage.py remove_second_factor {name}"
            )

    def _refuse_other_version(self, restored):
        """Refuse a backup with a change that this version does not know."""
        known = MigrationLoader(None).disk_migrations
        ours = {app for app, _ in known}
        try:
            applied = restored.execute("SELECT app, name FROM django_migrations").fetchall()
        except sqlite3.Error as error:
            raise CommandError("This is not a database of Tuxedo Finance.") from error
        if any(app in ours and (app, name) not in known for app, name in applied):
            raise CommandError(
                "This backup is from another version. Install that version, or a newer one."
            )

    def _keep_current(self, live, replace):
        """Copy the records of now to a file, when there are any."""
        try:
            has_users = live.execute("SELECT 1 FROM auth_user LIMIT 1").fetchone()
        except sqlite3.OperationalError:
            return  # A new installation: no tables yet.
        if not has_users:
            return
        if not replace:
            raise CommandError(
                "This installation has records. Add --replace to put the backup in their place."
            )
        kept = Path(settings.DATA_DIR) / "before-restore.sqlite3"
        kept.unlink(missing_ok=True)
        os.close(os.open(kept, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
        with contextlib.closing(sqlite3.connect(kept)) as target:
            services.copy(live, target)
        self.stdout.write(
            f"The records of before are in {kept}, not encrypted. Delete it when all is well."
        )

    def _without_key(self):
        for item in Authenticator.objects.filter(type=Authenticator.Type.TOTP).select_related(
            "user"
        ):
            try:
                secret_box.unseal(item.data["secret"], SECOND_FACTOR)
            except secret_box.SecretLost:
                yield item.user.username
