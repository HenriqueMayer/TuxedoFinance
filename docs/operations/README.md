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
| `ALLOW_SIGNUPS` | `True` | `False` closes registration | Yes |
| `ALLOWED_HOSTS` | `localhost,127.0.0.1` | Host names that the server answers | Yes |
| `HTTPS` | `False` | `True` when a TLS proxy serves the installation: secure cookies, redirect, HSTS | Yes |
| `TUXEDO_TIME_ZONE` | `America/Sao_Paulo` | The financial time zone: it decides which day is today | Yes |
| `LOG_LEVEL` | `INFO` | Level of the console log | Yes |
| `TUXEDO_PORT` | `8000` | The port on this computer | Docker only |
| `TUXEDO_IMAGE` | none, required | The released image and its version | Docker only |
| `DEBUG` | `False` | `True` shows error pages and serves a new client build without a restart. For development only | No |
| `TUXEDO_DATA_DIR` | `backend/var` | Folder of the database | No, it is the volume `/data` |
| `TUXEDO_CLIENT_DIR` | `web/dist` | Folder of the built client | No, it is in the image |
| `TUXEDO_AUTH_THROTTLE` | `10/m` | Attempts to sign in or sign up, for each address and each server process. The image has two processes | No |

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
| No new users | `ALLOW_SIGNUPS=False` |
| The proxy says that the request was `https` | It sends the header `X-Forwarded-Proto: https` |
| The proxy says who asks | It **replaces** the header `X-Forwarded-For`, and does not add to it |

- With `HTTPS=True` the application answers only through the proxy, also on
  the computer that runs it.
- With `HTTPS=True`, version 2.0.0 shows the container as `unhealthy` while it
  works. Nothing restarts it for that reason.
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
| `python manage.py reconcile_ledger` | Derives account movements and invoices again from the recorded entries, for example after a direct edit of the database. `--user NAME` does it for one user |
| `python manage.py migrate` | Updates the database after an update from the source. The container does it at each start |

`docker compose logs web` shows the log. An error of the server leaves its
trace there.
