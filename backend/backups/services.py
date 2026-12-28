"""Make, keep and list the backups, and put one back.

A backup never waits for the owner: it is made once a day (``run_due``) and
before an update changes the database (``backup --before-update``). Its folder
is ``TUXEDO_BACKUP_DIR``. No step writes an open copy to the disk.
"""

import contextlib
import logging
import os
import re
import secrets
import sqlite3
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

from allauth.usersessions.models import UserSession
from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.sessions.models import Session
from django.db.backends.sqlite3._functions import register
from django.db.models import Q
from django.utils import timezone

from backups import archive
from backups.models import DailyWork
from config import clock

logger = logging.getLogger(__name__)

DAILY, UPDATE = "daily", "update"
NAME = re.compile(r"tuxedo-(\d{8}-\d{6})-(daily|update)\.backup")
STAMP = "%Y%m%d-%H%M%S"

#: The newest ones that stay. Of the daily ones, also the newest of each day and month.
KEPT = {DAILY: 14, UPDATE: 5}
KEPT_MONTHS = 12

#: A copy waits this long for a database that somebody else is writing.
PATIENCE = 60
#: Work that started this long ago and did not end was interrupted.
INTERRUPTED = timedelta(minutes=15)
#: Without a good backup for this long, the screen says so.
LATE = timedelta(days=2)


class NoCode(Exception):
    """The owner did not create the code yet, so a backup cannot be encrypted."""


class DatabaseBusy(Exception):
    """Another program is writing in the database for too long."""


@dataclass(frozen=True)
class Backup:
    name: str
    kind: str
    at: datetime
    size: int


# The code


def _public_file():
    return Path(settings.KEY_FILE).with_name("backup.pub")


def read_public():
    try:
        return bytes.fromhex(_public_file().read_text().strip())
    except FileNotFoundError:
        return None


def write_public(public):
    _write(_public_file(), public.hex().encode() + b"\n")


def new_code():
    """Create the code and return it. It is not stored: only its public half is.

    The backups that exist still open with the code of before.
    """
    code = archive.new_code()
    write_public(archive.public_key(code))
    # The backup of today is made again, with the new code.
    DailyWork.objects.filter(name=DailyWork.BACKUP).update(succeeded_at=None)
    return code


def is_owner(user):
    """A backup has the records of everybody, so only the first user manages it."""
    return user.pk == get_user_model().objects.order_by("pk").values_list("pk", flat=True).first()


# Reading and writing


def _write(path, content):
    """Write a file at once and complete, readable by its owner only."""
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    draft = path.with_name(f".{path.name}.{secrets.token_hex(4)}")
    try:
        with os.fdopen(os.open(draft, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as file:
            file.write(content)
            file.flush()
            os.fsync(file.fileno())
        os.replace(draft, path)
    finally:
        draft.unlink(missing_ok=True)


def database_path():
    return Path(settings.DATABASES["default"]["NAME"])


def copy(source, target):
    """Copy a whole database, also while the server runs. Python alone would wait forever."""
    end = time.monotonic() + PATIENCE

    def progress(status, remaining, total):
        nonlocal end
        if status & 0xFF not in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
            end = time.monotonic() + PATIENCE
        elif time.monotonic() > end:
            raise DatabaseBusy("The database is busy. Try again.")

    source.backup(target, pages=1000, progress=progress, sleep=0.05)


def check(connection):
    """Refuse a database with a broken page or a record that points to nothing."""
    register(connection)  # Some rules of the tables use the date functions of Django.
    if connection.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
        raise sqlite3.DatabaseError("The database is damaged.")
    if connection.execute("PRAGMA foreign_key_check").fetchone():
        raise sqlite3.DatabaseError("The database has a record that points to nothing.")


def _snapshot():
    """Return the bytes of the database, checked.

    What belongs to this computer stays out: the open sessions and the daily work.
    """
    with (
        contextlib.closing(
            sqlite3.connect(f"{database_path().as_uri()}?mode=ro", uri=True)
        ) as live,
        contextlib.closing(sqlite3.connect(":memory:")) as snapshot,
    ):
        copy(live, snapshot)
        tables = {row[0] for row in snapshot.execute("SELECT name FROM sqlite_master")}
        with contextlib.closing(archive.in_memory(snapshot.serialize())) as clean:
            clean.execute("PRAGMA secure_delete=ON")
            for model in (UserSession, Session, DailyWork):
                if model._meta.db_table in tables:
                    clean.execute(f'DELETE FROM "{model._meta.db_table}"')
            clean.commit()
            check(clean)
            return clean.serialize()


# The files


def folder():
    return Path(settings.BACKUP_DIR)


def backups():
    """Return the backups of the folder, newest first."""
    rows = []
    with contextlib.suppress(FileNotFoundError):
        for path in folder().iterdir():
            match = NAME.fullmatch(path.name)
            if match:
                at = datetime.strptime(match[1], STAMP).replace(tzinfo=UTC)
                rows.append(Backup(path.name, match[2], at, path.stat().st_size))
    return sorted(rows, key=lambda row: row.name, reverse=True)


def _prune(kind):
    rows = [row for row in backups() if row.kind == kind]
    kept = {row.name for row in rows[: KEPT[kind]]}
    if kind == DAILY:
        # The name has the day (8 digits), and the month is its start.
        for digits, count in ((8, KEPT[DAILY]), (6, KEPT_MONTHS)):
            newest = {}
            for row in rows:
                newest.setdefault(row.name[7 : 7 + digits], row.name)
            kept.update(list(newest.values())[:count])
    for row in rows:
        if row.name not in kept:
            (folder() / row.name).unlink(missing_ok=True)


def make(kind):
    """Write one backup, read it again, and remove the old ones."""
    public = read_public()
    if public is None:
        raise NoCode
    content = archive.pack(_snapshot(), public)
    path = folder() / f"tuxedo-{timezone.now().astimezone(UTC).strftime(STAMP)}-{kind}.backup"
    _write(path, content)
    if path.read_bytes() != content:
        path.unlink()
        raise OSError("The disk did not keep the backup as it was written.")
    _prune(kind)
    logger.info("Backup written: %s", path.name)
    return path


# The daily work


def run_backup():
    """Make the backup of the day now. Return False when another process is making it."""
    now = timezone.now()
    DailyWork.objects.get_or_create(name=DailyWork.BACKUP)
    row = DailyWork.objects.filter(name=DailyWork.BACKUP)
    if not row.filter(Q(started_at=None) | Q(started_at__lt=now - INTERRUPTED)).update(
        started_at=now
    ):
        return False
    try:
        make(DAILY)
    except Exception as error:
        text = str(error) or type(error).__name__
        row.update(started_at=None, failed_at=timezone.now(), error=text[:300])
        raise
    row.update(started_at=None, succeeded_at=timezone.now(), failed_at=None, error="")
    return True


def run_due():
    """Make the backup when today has none. It can run at any time, any number of times."""
    if read_public() is None:
        return False
    row = DailyWork.objects.filter(name=DailyWork.BACKUP).first()
    if row and row.succeeded_at and clock.local_date(row.succeeded_at) >= clock.today():
        return False
    return run_backup()


def state():
    row = DailyWork.objects.filter(name=DailyWork.BACKUP).first()
    has_code = read_public() is not None
    files = backups()
    return {
        "has_code": has_code,
        "files": files,
        "error": row.error if row else "",
        "late": has_code and bool(files) and files[0].at < timezone.now() - LATE,
    }
