# Operations

[Documentation](../README.md) / Operations

How to run an installation: its settings, its address and its commands. The
installation itself is in [Getting started](../getting-started.md), and the
data in [Backup and update](backup-and-update.md).

## Settings

With Docker, settings are lines of the `.env` file beside `compose.yaml`; run
`docker compose up -d` after a change. From the source, they come from the
environment, or from the file named by `TUXEDO_ENV_FILE` (default:
`backend/.env`). A process variable wins over the file.

| Variable | Default | Meaning | In the Docker `.env` |
|---|---|---|---|
| `SECRET_KEY` | none, required | Signs sessions. Generate once and keep it | Yes |
| `ALLOW_SIGNUPS` | empty | Empty: only the first user can be created. `True` keeps sign-up open, `False` closes it | Yes |
| `ALLOWED_HOSTS` | `localhost,127.0.0.1` | Host names that the server answers | Yes |
| `HTTPS` | `False` | `True` when a TLS proxy serves the installation: secure cookies, redirect, HSTS | Yes |
| `TUXEDO_TIME_ZONE` | `America/Sao_Paulo` | The financial time zone: it decides which day is today | Yes |
| `LOG_LEVEL` | `INFO` | Level of the console log | Yes |
| `TUXEDO_PORT` | `8000` | The port on this computer | Docker only |
| `TUXEDO_IMAGE` | none, required | The released image and its version | Docker only |
| `DEBUG` | `False` | `True` shows error pages and serves a new client build without a restart. For development only | No |
| `TUXEDO_DATA_DIR` | `backend/var` | Folder of the database | No, it is the volume `/data` |
| `TUXEDO_KEY_FILE` | `backend/keys/secrets.key` | The key of the stored secrets. Keep it out of the data folder | No, it is in the volume `/keys` |
| `TUXEDO_BACKUP_DIR` | `backend/backup-files` | The folder of the backups | No, it is in the volume `/backups`. `TUXEDO_BACKUPS` in `.env` gives another volume or a folder of the computer |
| `TUXEDO_CLIENT_DIR` | `web/dist` | Folder of the built client | No, it is in the image |
| `TUXEDO_AUTH_THROTTLE` | `10/m` | Failed sign-ins, and sign-ups, for each address | Yes |
| `TUXEDO_REQUIRE_SECOND_FACTOR` | The value of `HTTPS` | `True`: a user without a second factor reaches nothing until it is on, and nobody turns it off | Yes |
| `TUXEDO_PROXIES` | `1` with `HTTPS=True`, else `0` | How many proxies are in front. The address of a visitor is the one that the first of them saw | Yes |
| `TUXEDO_BANK_SERVICES` | empty | The bank services that this installation uses, separated by commas. Empty: no connection and no outside call. `pluggy` is [Pluggy Passport](../integrations/open-finance/activation.md#pluggy-passport-recommended-r-0). `invented` is a bank that does not exist, to try the screens | Yes |

Generate a key:

```bash
python -c "import secrets; print(secrets.token_urlsafe(50))"
```

## Access from another device

The container publishes its port on `127.0.0.1` only, so no other device
reaches it. Access from a phone or from another computer needs a proxy that
adds TLS in front of the application, and these settings:

| Need | Setting |
|---|---|
| Secure cookies and the redirect to `https` | `HTTPS=True` |
| The public name | `ALLOWED_HOSTS` with that name |
| No new users | `ALLOW_SIGNUPS` empty, or `False` |
| The proxy says that the request was `https` | It sends the header `X-Forwarded-Proto: https` |
| The proxy says who asks | It sends the header `X-Forwarded-For`. With more than one proxy, set `TUXEDO_PROXIES` |

- With `HTTPS=True` the application answers only through the proxy, also on
  the computer that runs it.
- Do not open the port to the internet, and do not send it through a router.
  The [security page](../security/README.md) says what is missing for that.

The [roadmap](../planning/roadmap.md) has a tested guide for a phone, over a
private network.

## Commands

With Docker, write `docker compose exec web` before the command. From the
source, run it in `backend/` with `uv run`.

| Command | Use |
|---|---|
| `python manage.py changepassword NAME` | Gives a user a new password. It ends the open sessions of that user |
| `python manage.py remove_second_factor NAME` | For a user who lost the phone and the recovery codes, or an installation that lost the key. The password stays, and the sessions end |
| `python manage.py backup` | Makes a backup now. See [Backup and update](backup-and-update.md) |
| `python manage.py restore FILE` | Puts a backup in this installation. It asks for the code |
| `python manage.py run_due` | Does the work of the day that is still missing. The service `daily` runs it every five minutes |
| `python manage.py replace_key` | Writes a new key and encrypts the stored secrets again |
| `python manage.py reconcile_ledger` | Derives account movements and invoices again from the recorded entries, for example after a direct edit of the database. `--user NAME` does it for one user |
| `python manage.py migrate` | Updates the database after an update from the source. The container does it at each start |

`docker compose logs web` shows the log. An error of the server leaves its
trace there.
