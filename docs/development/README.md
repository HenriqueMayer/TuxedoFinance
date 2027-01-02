# Development

[Documentation](../README.md) / Development

How to run the code and change it. The other pages of this folder are
[Checks](checks.md), [Release](release.md) and the
[readiness checklist](readiness-checklist.md). The steps of a pull request are
in [CONTRIBUTING.md](../../CONTRIBUTING.md).

## Requirements

Python 3.12 with [uv](https://docs.astral.sh/uv/), and Node.js 22 with npm.
`gettext` is needed only to compile translations.

## First run

```bash
cd backend
cp .env.example .env        # then set SECRET_KEY, and DEBUG=True to see errors
uv sync
uv run python manage.py migrate
uv run python manage.py runserver
```

In a second terminal:

```bash
cd web
npm ci
npm run dev
```

Open http://localhost:5173 and create a user. The client sends `/api` to the
backend on port 8000.

To run it as one server, build the client (`npx vite build` in `web/`) and
open http://127.0.0.1:8000.

To run it as the released image does, build it and start it with Compose:

```bash
docker build -t tuxedo-finance:local .
cp .env.docker.example .env      # set TUXEDO_IMAGE=tuxedo-finance:local and SECRET_KEY
docker compose up -d
```

## One database for every branch

The default database is in `backend/var/`. To keep your own records outside the
repository, and use them on any branch, put the settings in a file of another folder
and name it with `TUXEDO_ENV_FILE`:

```bash
TUXEDO_ENV_FILE=~/my-tuxedo/env uv run python manage.py runserver
```

That file sets `SECRET_KEY`, `TUXEDO_DATA_DIR`, `TUXEDO_KEY_FILE` and
`TUXEDO_BACKUP_DIR`. Before a branch with new migrations, copy the database: a branch
without them cannot use it afterwards. Tests and journeys never use this file.

## Where a change goes

| Change | Place | Also |
|---|---|---|
| A financial rule | The model or service of its application | A domain test |
| An operation | The `api.py` of its application | Tests of the session and of the owner; the API types |
| A screen or a window | `web/src/routes/`, `web/src/windows/` | Both languages; the recorded answers in `backend/reports/demo.py` |
| A shared control | `web/src/ui/` | `web/DESIGN.md` |
| Text | `web/src/i18n/en.ts` and `pt-BR.ts` | |
| What the product does | The page of the subject in `docs/` | `CHANGELOG.md`, when an owner can notice it |

## After a change of the API

```bash
cd web
npm run api:types
```

This writes `src/api/schema.json` and `src/api/schema.d.ts`. Commit both. CI
fails when they differ from the backend.

## Translations

Interface text is in `web/src/i18n/`. `en.ts` defines the keys and
`pt-BR.ts` must have the same ones; the type check enforces it.

Messages of the backend (validation) are in
`backend/locale/pt_BR/LC_MESSAGES/django.po`. After a new or changed
message, update the file, translate the new entries, and compile:

```bash
cd backend
uv run python manage.py makemessages -l pt_BR --ignore=.venv --ignore=var --no-obsolete --no-location
uv run python manage.py compilemessages --ignore=.venv
```

Commit `django.po` and `django.mo`. An entry marked `fuzzy` is not used:
translate it and remove the mark.

## Conventions

- Code and documentation are in English. Interface text has English and
  Brazilian Portuguese.
- A test is written before the behavior that it proves, and it must fail
  first.
- A comment states a reason or a rule that the code cannot show.
- A choice that is hard to undo gets a [decision record](../decisions/README.md).
