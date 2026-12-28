# Backup and update

[Documentation](../README.md) / [Operations](README.md) / Backup and update

All data is in one SQLite file, `db.sqlite3`. With Docker it is in the volume
`data`; from the source it is in `backend/var/`. It uses WAL mode, so two more
files (`-wal`, `-shm`) can exist beside it: never copy the file alone while
the server runs. The commands below are safe while it runs.

Nothing makes a backup by itself. The file is not encrypted and has every
record, so keep it on an encrypted disk or in an encrypted archive.

## Back up

**With Docker**, in the folder of `compose.yaml`:

```bash
docker compose exec web python -c "import sqlite3; sqlite3.connect('/data/db.sqlite3').backup(sqlite3.connect('/data/backup.sqlite3'))"
docker compose cp web:/data/backup.sqlite3 "./tuxedo-$(date +%F).sqlite3"
docker compose exec web rm /data/backup.sqlite3
```

**From the source**, with the `sqlite3` program:

```bash
sqlite3 backend/var/db.sqlite3 ".backup 'tuxedo-backup.sqlite3'"
```

Keep `.env` too. Without the same `SECRET_KEY`, open sessions end; the data is
not affected. The copy does not have the key of the stored secrets, on purpose:
on another computer, `remove_second_factor` lets a user in with the password.

## Restore

**With Docker.** Give the name of the copy in the second command:

```bash
docker compose stop web
docker compose run --rm -v "$PWD/tuxedo-2026-12-27.sqlite3:/restore.sqlite3:ro" web python -c "import sqlite3; sqlite3.connect('file:/restore.sqlite3?immutable=1', uri=True).backup(sqlite3.connect('/data/db.sqlite3'))"
docker compose start web
```

**From the source.** Stop the server, replace `db.sqlite3` with the copy,
remove the `-wal` and `-shm` files, and start the server.

Nobody signs in with what is in a copy. The sessions that were open when it was
made work again in their browsers; a new `SECRET_KEY` ends every session.

**Check the result.** The first command must end with `ok`. Then compare the
balances of the Wallet with the ones that you know.

```bash
docker compose exec web python manage.py shell -c "from django.db import connection; print(connection.cursor().execute('pragma integrity_check').fetchone()[0])"
docker compose exec web python manage.py reconcile_ledger
```

A backup that was never restored is a hope. Do it once in an empty folder with
another port (`TUXEDO_PORT`), and again after an update.

## Update

The container changes the database when it starts, so make the backup first.

1. Read the [changelog](../../CHANGELOG.md) from your version to the new one.
2. Make a backup.
3. In `.env`, write the new version in `TUXEDO_IMAGE`, for example
   `ghcr.io/henriquemayer/tuxedofinance:v2.1.0`. There is no `latest` tag, so
   an installation never changes its version by itself.
4. `docker compose pull && docker compose up -d`
5. Open the application and compare the balances.

From the source: `git pull`, then the steps of
[First run](../development/README.md#first-run) without the key.

**To go back**, write the old version in `TUXEDO_IMAGE` and restore the copy
of step 2. An older version does not read a database that a newer one changed.

There is no update from 1.x to 2.x, or from 2.x to 3.0: each has a new database
and starts empty. Version 3.0 refuses to start on a database of 2.x and does not
change it. Install it in another folder, and keep the old one to read the
records.
