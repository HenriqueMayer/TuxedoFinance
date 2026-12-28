# Backup and update

[Documentation](../README.md) / [Operations](README.md) / Backup and update

All data is in one SQLite file, `db.sqlite3`. With Docker it is in the volume
`data`; from the source it is in `backend/var/`. It uses WAL mode, so never copy
that file while the server runs. The backups below are safe while it runs.

## Start the backups

Nothing makes a backup before the first user creates the **code**, in
**Settings, Backup**. The code is shown once. Write it down and keep it away from
the computer, with the recovery codes of the second factor.

Only the code opens a backup. The computer keeps a half that makes backups and
cannot open them, so it is no help to find the code again. **Without the code the
backups are lost**, and a new code opens only the ones that come after it.

## What is made

| When | How many stay |
|---|---|
| Once a day, or when the computer is on again | The last 14, and one of each of the last 14 days and 12 months |
| Before an update changes the database | The last 5 |

With Docker, the service `daily` does it. From the source, let the system run
`uv run python manage.py run_due` every hour: it does nothing when the day has its
backup. The window shows the last ones, and says when one failed or is late. An
update does not start when its backup fails.

Each backup is checked before it is written, and has every record of every user.
It does not have the open sessions, nor the key of the stored secrets.

## Keep one in another place

A disk that breaks takes the backups with it. Do one of these:

- Download one in **Settings, Backup**, and keep it on another disk or in a
  cloud. It is encrypted.
- Write every backup to another disk. Give its folder to the user of the image
  and name it in `.env`, then run `docker compose up -d`:

  ```bash
  sudo chown 10001:10001 /mnt/disk/tuxedo
  ```

  ```
  TUXEDO_BACKUPS=/mnt/disk/tuxedo
  ```

Keep `.env` too. Without the same `SECRET_KEY`, open sessions end; the data is
not affected.

## Restore

On a new computer, follow [Getting started](../getting-started.md) until the
application runs, and do not create a user. Then, in the folder of
`compose.yaml`, with the name of your file:

```bash
docker compose stop
docker compose run --rm -v "$PWD/tuxedo.backup:/restore.backup:ro" web python manage.py restore /restore.backup
docker compose up -d
```

It asks for the code. A wrong code, a damaged file or a backup of a newer version
changes nothing. The file must be readable by the user of the image:
`chmod 644 tuxedo.backup`.

- An installation that already has records needs `--replace` at the end. The
  records of before stay in `before-restore.sqlite3`, in the volume `data`. That
  file is not encrypted: delete it when all is well.
- Everybody signs in again, with the password of the backup.
- On a new computer the second factor has no key. The command says so, and
  `remove_second_factor NAME` lets the user in with the password.

From the source: `uv run python manage.py restore FILE`, with the server stopped.

**Check the result**: compare the balances of the Wallet with the ones that you
know. A backup that was never restored is a hope. Do it once in an empty folder
with another port (`TUXEDO_PORT`).

## Update

The container makes a backup and then changes the database when it starts. It needs
the code to exist: without it, there is no backup.

1. Read the [changelog](../../CHANGELOG.md) from your version to the new one.
2. Get the new `compose.yaml` of the release, and make a backup in **Settings, Backup**.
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
