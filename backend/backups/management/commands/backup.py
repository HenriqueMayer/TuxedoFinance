"""Make a backup now, or only when an update is about to change the database."""

from django.core.management.base import BaseCommand, CommandError
from django.db import connection
from django.db.migrations.executor import MigrationExecutor

from backups import services


def update_is_waiting():
    """True when the database has records and ``migrate`` would change it."""
    executor = MigrationExecutor(connection)
    return bool(executor.loader.applied_migrations) and bool(
        executor.migration_plan(executor.loader.graph.leaf_nodes())
    )


class Command(BaseCommand):
    help = "Make an encrypted backup of the database."

    def add_arguments(self, parser):
        parser.add_argument(
            "--before-update",
            action="store_true",
            help="Make it only when migrate would change the database. Without a code, do nothing.",
        )

    def handle(self, *args, before_update, **options):
        if before_update and not update_is_waiting():
            return
        try:
            if before_update:
                name = services.make(services.UPDATE).name
            elif services.run_backup():
                name = services.backups()[0].name
            else:
                raise CommandError("Another process is making a backup now.")
        except services.NoCode:
            text = "There is no code for the backups. Create it in Settings, Backup."
            if before_update:
                self.stderr.write(f"No backup before this update. {text}")
                return
            raise CommandError(text) from None
        except (OSError, services.DatabaseBusy, services.sqlite3.Error) as error:
            raise CommandError(f"The backup failed: {error}") from error
        self.stdout.write(f"Backup written: {name}")
