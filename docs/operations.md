# Local operations

Tuxedo Finance is a local Django application with an owner-managed SQLite
database. Configuration and financial data are private runtime files, excluded
from Git. The installation owner chooses backup storage, access permissions,
encryption, and retention.

## Configuration

Settings read the project-root `.env`, unless `TUXEDO_ENV_FILE` selects another
file. Process environment variables always take priority.

| Variable | Purpose | Default |
|---|---|---|
| `SECRET_KEY` | Private Django signing key | Required |
| `DEBUG` | Development debug mode | `True` |
| `ALLOWED_HOSTS` | Comma-separated hostnames | `localhost,127.0.0.1` |
| `HTTPS` | Secure cookies, redirect, HSTS, and trusted proxy HTTPS header | `False` |
| `ALLOW_SIGNUPS` | Permit new public accounts; existing login remains available | `True` |
| `TUXEDO_DATA_DIR` | Directory containing `db.sqlite3`; create the directory before use | Project root |
| `TUXEDO_ENV_FILE` | Environment file path, selected through the process environment | Project-root `.env` |
| `TUXEDO_TIME_ZONE` | IANA time zone name of the [financial calendar](#financial-calendar); an unknown name stops startup | `America/Sao_Paulo` |
| `LOG_LEVEL` | Application log level | `INFO` |
| `TUXEDO_ASSISTANT_ENABLED` | Installation gate of the [assistant](#assistant-data-and-integrations); `false` removes its routes and links for all users | `true` |
| `TUXEDO_ASSISTANT_PROVIDERS` | Comma-separated providers that users can select: `openai`, `anthropic`, `compatible` | All three |
| `TUXEDO_ASSISTANT_COMPATIBLE_ENDPOINTS` | Comma-separated base URLs of OpenAI-compatible endpoints that users can select; HTTPS, or HTTP on a loopback address | Empty (none) |
| `TUXEDO_ASSISTANT_KEY_FILE` | Key file that encrypts the stored API keys | `<data directory>/assistant.key` |
| `TUXEDO_ASSISTANT_MAX_OUTPUT_TOKENS`, `TUXEDO_ASSISTANT_MONTHLY_TOKENS` | Upper limits for the token values of each user; a value that is not a positive whole number stops startup | `4096`, `1000000` |

`DEBUG` and `HTTPS` are enabled only by the exact value `True`.
`ALLOW_SIGNUPS` accepts `1`, `true`, `yes`, or `on`, ignoring case and
surrounding whitespace. Use an absolute path for an
external data directory or environment file. Changing the data directory does
not move an existing database.

Generate a signing key during initial setup as shown in the README; retain it
for subsequent starts. `scripts/init_local.py` creates `.env` exclusively with
mode `0600` and never replaces an existing file or symlink. Native runtime and migration
commands use an owner-only umask for new databases and sidecars; existing file
permissions are unchanged. Protect existing configuration/database files and
their containing directory before sharing access to the host.
Enable `HTTPS` only behind a correctly configured TLS
endpoint. Native local installations use `uv run python manage.py runserver`;
the supported Docker package uses Gunicorn and WhiteNoise. Public hosting and
reverse-proxy provisioning remain outside the supported local configuration.

For Docker installations, use the [Docker operations guide](docker.md) for
volume-aware backup, restore and updates. Keep the Compose project identity and
signing key across container recreation.

<a id="assistant-data-and-integrations"></a>

## Assistant data and key file

The 2.0.0 assistant ([design](v2/assistant.md)) is an active Django app again.
Each user configures a provider, an API key and a model on the Assistant
settings page. The operator limits these choices with the
[configuration variables](#configuration) above. The former `ASSISTANT_*`
variables of version 1 have no effect; leaving them in an existing private
`.env` does not enable anything.

**Key file.** The application encrypts each stored API key with AES-GCM and a
separate key file (`TUXEDO_ASSISTANT_KEY_FILE`, by default `assistant.key` in
the data directory). The file is created on the first save, with owner-only
permissions, and it is never overwritten. Each encrypted value is bound to its
owner and its credential record. Thus:

- A copy of the database alone cannot decrypt the API keys.
- A backup of the complete data directory contains both the database and the
  key file. Protect it as a secret, or move the key file outside the data
  directory and back it up separately.
- If the key file is missing or wrong, the application fails closed: the
  assistant shows that the key must be saved again. It never creates a new key
  over existing ciphertext.
- An operator with access to the file system can decrypt the keys. This is an
  accepted limit of a local installation.

`uv run python manage.py rotate_assistant_key [--dry-run]` adds a new key to
the key file and encrypts every stored API key again. Earlier key ids stay in
the file. The command prints counts only. Run it while nobody uses the
assistant.

**Stored records.** Migration `assistant.0007` adds `AssistantSettings`,
`ProviderCredential` and `ToolInvocation`, and adds nullable fields to
`GenerationRun`. The tables of version 1 stay: `Conversation`, `Message` and
`GenerationRun` are used again, and earlier conversations are visible as
read-only history. `ProviderConnection`, `AuthorizationAttempt` and
`ActionProposal` stay unused; a later major release can remove them after an
owner decision. Deleting a user deletes that user's assistant records.

**Old vault.** No product code opens the version 1 credential vault
(`assistant-private` beside the database, or the path that a previous
installation selected) or uses its tokens. Removal of the version 1 assistant
did not revoke permissions at an external provider; that is the owner's
separate action. Keep the matching vault key, encrypted records and host
identity with a corresponding database recovery point if you preserve that
historical material. The SQLite-only backup below does not copy the vault or the
assistant key file. Do not regenerate keys over old ciphertext, publish retained
records or use an upgrade as an implicit cleanup command.

The fifteen [development-agent roles](development-agents.md) are repository
tooling, separate from the product assistant.

## Read-only Open Finance pilot

The [Meu Pluggy Inter bill pilot](open-finance-pilot.md) is an explicitly invoked
operator command with no settings, migration, scheduler or web route. Its demo
uses synthetic data; live mode requires the owner's official bank/provider setup
and hidden one-shot credentials. It reads only the selected personal proxy/card
and saves a minimized private observation under ignored `.local/open-finance-pilot/`.
It never queries or changes the application database or stores credentials.

Real pilot setup and bank authorization remain paused in the
[roadmap](roadmap.md#personal-open-finance-study); the command's presence does
not enable synchronization in an installation.

The private files contain financial evidence and require owner-only POSIX access.
Decide explicitly whether to retain/encrypt/back up those observations; this is
separate from database or assistant-vault recovery. Reports are not served to
application users or sent to a model provider. No API key, bank password,
MFA code or provider response belongs in logs, chat or versioned documentation.
Consult the owning guide for daily cache, expiry, incomplete coverage and
preservation on failure. There is no automatic collection while the process is off.

## Financial calendar

All financial rules use one time zone, the financial time zone.
`TUXEDO_TIME_ZONE` sets it with an IANA time zone name, for example
`America/Sao_Paulo` or `UTC`. The default is `America/Sao_Paulo`. The value
comes from the process environment or else from the selected environment file,
as for the other settings. An unknown name stops startup with an
`ImproperlyConfigured` error that names the variable. Django uses this zone as
`TIME_ZONE`.

Product code gets today's date from `core.clock.today()` and the date of an
aware timestamp from `core.clock.local_date()`. Both use the financial time
zone. The time zone of the host, of the browser or of a zone that code
activates does not change the result, and the application does not activate a
per-user time zone. Invoice due states, the future-date check of confirmed
payments, current payment totals, ledger synchronization, default cash and
report cutoffs, initial form dates and demo data use this date. The
[clock guard](../tests/tooling/test_financial_clock.py) fails when another
product module calls `timezone.localdate`, `date.today`, `datetime.now`,
`datetime.today` or `datetime.utcnow`, or takes `.date()` directly from
`timezone.now()` or `timezone.localtime()`. It reads call expressions only: a
date taken later from a stored `timezone.now()` value, or a template `{% now %}`
tag, is outside its scope and needs review.

The financial day starts at midnight in the financial time zone. For example,
at 21:30 on 2026-10-18 in São Paulo (00:30 UTC on 2026-10-19), an invoice due
on 2026-10-18 is not overdue. It becomes overdue at 00:00 local time.

Timestamps stay stored in UTC. Pages show them in the financial time zone, and
date lookups on timestamps, such as the creation date of a goal allocation,
use the same zone. Django also sets the time zone of the application process
to it, so application log timestamps use that zone. Stored operation and
payment dates are calendar dates; a change of the time zone does not convert or
rewrite them. Explicit `as_of` and `through_date` arguments remain
authoritative for historical or projected reads. The `paid_at` timestamp of a
manually settled invoice stays at midnight UTC of its last payment date, as in
earlier versions. Demo confirmation guards use the same current day, so a
future demo reference cannot fabricate an already confirmed payment.

### Upgrade from the UTC calendar

Earlier versions always used UTC. In São Paulo (UTC−3), the financial day
therefore changed at 21:00 local time. With the new default, it changes at
local midnight. From 21:00 to 24:00 local time, today's date is now the local
date, one day before the UTC date. Due states, confirmed-payment totals and
default cutoffs change three hours later than before, and log timestamps show
local time instead of UTC. Pages show stored timestamps in local time, and date
lookups on timestamps use the local date: for example, an import batch created
at 22:30 local time (01:30 UTC on the next day) now shows the local date, one
day earlier than before. The upgrade does not convert stored dates or
timestamps. Pages calculate invoice states when they are read, so these
states follow the new calendar at once; the stored derived rows follow it at
the next synchronization. To keep the old calendar, set
`TUXEDO_TIME_ZONE=UTC`.

## Review opening-date conflicts

Validation rejects new or edited operations before a known account opening.
It leaves existing financial history intact. For an explicit read-only owner
review, use the normal installation's Django shell and select the intended user:

```python
from django.contrib.auth import get_user_model
from banking.services import movements_before_opening

owner = get_user_model().objects.get(username="YOUR_USERNAME")
for movement in movements_before_opening(owner):
    print(movement.pk, movement.account_id, movement.effective_date,
          movement.account.opening_date, movement.source_key)
```

This prints identifiers and dates without posting, synchronizing or changing
records. Keep the output private. Review the source and its actual baseline
before deliberately editing either; do not mass-redate sources or invent a date
for unknown legacy openings.

## Repair derived ledger rows

Page loads do not write. Writes, sign-in and `migrate` synchronize the derived
ledger rows of a user (movements and card invoices)
([triggers](apps/transactions.md#triggers)). A change through the application,
the admin or a `save()` or `delete()` in the Django shell synchronizes after its
commit. A change that sends no Django signal does not: a direct database edit,
for example in the `sqlite3` shell, a queryset `update()` or `bulk_create()` in
the Django shell, or a data migration. Before such a change, make a
[backup](#sqlite-backup). After it, run this command from the repository root
with the same environment as the application:

```bash
uv run python manage.py reconcile_ledger
uv run python manage.py reconcile_ledger --user YOUR_USERNAME
```

The command synchronizes the selected users as of today and records their
state. Without `--user`, it selects all users; repeat `--user` to select more
than one user. An unknown username stops the command before any change. For a
Docker installation, run the same `manage.py` command in the `web` container,
as the [routine commands](docker.md#routine-commands) do.

The output contains only counts and, for each failed user, the username and an
error code, for example `projection_limit` for a recurring source that exceeds
the occurrence limit. It never shows amounts or titles. The synchronization of
each user is atomic, so a failure leaves the rows of that user as they were.
The command continues with the next user and exits with status 1 when a user
failed. Correct the reported source in the application, then run the command
again.

<a id="upgrade-to-daily-ledger-synchronization"></a>

### Upgrade to the ledger synchronization state

The upgrade adds the empty `LedgerSyncState` table
(`transactions.0005_ledgersyncstate`). Page loads do not synchronize, so the
first write or sign-in of each user after the upgrade synchronizes once and
records the state. Until then, pages show the stored rows; the invoice status
and the outstanding amounts are calculated when a page is read
([invoice state](apps/banking.md#invoice-state)). In that synchronization, the
automatic settlement movement of each card invoice loses its stored
description, for example "Daily card invoice 2026-10" or "Fatura de Daily card
de 2026-10". This is one write for each such movement, once. Pages show the
same label, now calculated in the active language
([movement labels](apps/banking.md#movement-labels)). Amounts, dates and
identifiers do not change. The synchronization also extends the projection
horizon to the last day of its month ([horizon](apps/transactions.md#horizon)).
To make these writes at once, run `reconcile_ledger` after `migrate`.

The month-end horizon can add one occurrence to a fixed source. A legacy
source that had exactly the
[occurrence limit](apps/transactions.md#recurrence-projection-and-recovery) of
1,200 occurrences through the earlier horizon, the same day twelve months
ahead, then has 1,201. For example, on 2026-11-10 a monthly source on day 28
from 1927-11-28 has 1,200 occurrences through the earlier horizon 2027-11-10
and 1,201 through 2027-11-30. The synchronization of its owner is
then refused with the code `projection_limit`, and `reconcile_ledger`, or
`migrate` for a state of other rules, reports the username with this code. The
financial pages of that user redirect to the recovery list in Transactions
until the owner corrects or deletes the source.

A later release that changes how synchronization derives rows increases
`LEDGER_RULES_VERSION` ([rules version](apps/transactions.md#synchronization-state)).
`migrate` then synchronizes each user whose state records another version and
shows one line with counts, for example "Ledger synchronized for 2 of 2 users
with other ledger rules." A user whose synchronization fails is logged with the
username and an error code; `migrate` still succeeds, and the next write or
sign-in of that user tries again. No operator step is necessary; correct a
reported source in the application, or run `reconcile_ledger` to see the
failures again.

## Updating dependencies

The application version is `[project].version` in `pyproject.toml`, with the
resolved Python dependencies in `uv.lock`. The npm lockfile controls development
tools. Review upstream release notes before changing compatible dependency
ranges; then regenerate the affected lockfile and install its exact contents.

```bash
uv lock
uv sync --locked
```

Follow the complete [development checks](../CONTRIBUTING.md) and
[release workflow](versioning.md) before adopting an update. Keep the previous
code and lockfiles available until the new version passes an isolated restore
rehearsal. Review database compatibility before running migrations on an
installation with existing records.

## Updating a native installation

Stop `runserver` before updating the source checkout. Preserve `.env`, the
signing key and the active database; follow [database discovery](#locate-the-active-database)
and the [backup procedure](#sqlite-backup) before applying schema changes. Run
the update commands from the checkout with the same environment/data directory
used by the application:

```bash
uv sync --locked
uv run python manage.py migrate
uv run python manage.py migrate --check
uv run python manage.py runserver
```

`runserver` does not apply migrations. A new model field such as
`Asset.is_archived` must exist in the active database before the updated code
serves requests. A pending migration can break several pages that share queries:
dashboard, banks, planning and charts all read investment positions. With HTMX,
a failed GET can leave the previous page visible, making navigation appear
unresponsive. Check the server traceback and active migration state instead of
resetting the database. Disposable test databases migrate independently and do
not confirm that the installation in use has been upgraded.

After starting, verify navigation and charts in the existing authenticated
session. Keep browser tests on the [disposable runner](../CONTRIBUTING.md#browser-tests);
do not use the installation's database or server for test fixtures.

## Locate the active database

Run operational commands from the repository root with the same process
variables used to start the application. This resolves `TUXEDO_DATA_DIR` and
`TUXEDO_ENV_FILE`, including values loaded from the selected environment file,
without opening the database:

```bash
database_path=$(uv run python -c 'from pathlib import Path; from core.settings import DATABASES; print(Path(DATABASES["default"]["NAME"]).resolve())')
backup_dir="$HOME/tuxedo-finance-backups"
mkdir -p "$backup_dir"
chmod 700 "$backup_dir"
```

Use these variables in the same shell for the procedures below. Keep the backup
directory outside the checkout. Before a backup or restore, stop `runserver`
and every other process writing to this database.

## SQLite backup

Record the application version and migration state alongside the backup:

```bash
uv run python scripts/check_version.py
uv run python manage.py showmigrations
```

The Python standard library provides SQLite's backup API, including consistent
handling of WAL state. This command opens the source read-only, refuses to
overwrite an existing backup, and prints the created backup path:

```bash
uv run python - "$database_path" "$backup_dir" <<'PY'
from datetime import datetime, timezone
from pathlib import Path
import os
import sqlite3
import sys

source = Path(sys.argv[1]).resolve()
stamp = datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S-%f')
backup = Path(sys.argv[2]) / f'tuxedo-finance-{stamp}.sqlite3'
with sqlite3.connect(source.as_uri() + '?mode=ro', uri=True) as database:
    fd = os.open(backup, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    os.close(fd)
    with sqlite3.connect(backup) as destination:
        database.backup(destination)
        if destination.execute('PRAGMA integrity_check').fetchone() != ('ok',):
            raise SystemExit('Backup integrity check failed; do not use this file.')
print(backup)
PY
```

For sensitive records, encrypt the verified backup with an owner-controlled
tool such as `age` or `gpg`. Keep at least one copy on a separate device and
choose a retention policy appropriate to the data. An integrity check verifies
SQLite structure; rehearse restoration to verify expected application records.

## Restore and validation

With all writers stopped, first run the backup procedure above to preserve the
current database as a rollback copy. Select an existing, verified backup, and
restore it to the resolved active database through the SQLite backup API:

```bash
backup_file="$backup_dir/tuxedo-finance-YYYYMMDD-HHMMSS-MICROSECONDS.sqlite3"
uv run python - "$backup_file" "$database_path" <<'PY'
from pathlib import Path
import os
import sqlite3
import sys

source = Path(sys.argv[1]).resolve()
target = Path(sys.argv[2]).resolve()
if source == target:
    raise SystemExit('The backup and active database must be different files.')
with sqlite3.connect(source.as_uri() + '?mode=ro', uri=True) as backup:
    if backup.execute('PRAGMA integrity_check').fetchone() != ('ok',):
        raise SystemExit('Backup integrity check failed; restoration cancelled.')
    os.umask(0o077)
    with sqlite3.connect(target) as database:
        backup.backup(database)
        if database.execute('PRAGMA integrity_check').fetchone() != ('ok',):
            raise SystemExit('Restored database integrity check failed.')
    target.chmod(0o600)
print('Restored database integrity: ok')
PY
```

Use code and lockfiles compatible with the backup's schema. Apply the committed incremental migrations for a supported release upgrade;
never regenerate initial migrations or reset a released installation. The
[historical pre-release reset](data-model.md#breaking-release) concerned only
unsupported legacy schemas.
Then run `manage.py check`, inspect `showmigrations`, and start the application.
Verify representative balances, transactions, invoices, and investments before
resuming normal writes.

## Restore rehearsals

Rehearse on a separate temporary installation with its own `TUXEDO_DATA_DIR`.
Record the date, exact code revision and lockfile, source migration state,
backup and restore results, integrity check, and representative record checks.
Never use the active installation as the rehearsal destination.
