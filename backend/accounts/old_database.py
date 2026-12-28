"""Refuse a database of version 2 before ``migrate`` changes it.

Version 3 has new initial migrations. Django would try to create tables that
an older database already has, and stop with an error that does not say why.
"""

from django.core.management.base import CommandError
from django.db import connections
from django.db.migrations.recorder import MigrationRecorder

# Every database of version 2 has this migration, and version 3 has no
# migration of its own with this name.
VERSION_2 = ("banking", "0001_initial")


def refuse_version_2(sender, *, using, **kwargs):
    """Receive ``pre_migrate``, which comes before the first change."""
    if VERSION_2 in MigrationRecorder(connections[using]).applied_migrations():
        raise CommandError(
            "This database is from Tuxedo Finance version 2, and version 3 starts with a new "
            "one. Nothing was changed. Go back to the image of version 2 to read these "
            "records, or install version 3 in another folder."
        )
