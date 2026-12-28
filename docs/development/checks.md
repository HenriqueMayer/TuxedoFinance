# Checks

[Documentation](../README.md) / [Development](README.md) / Checks

Run the checks of the folder that you changed, and read the exit status of
each command.

| Folder | Command | Checks |
|---|---|---|
| `backend/` | `uv run ruff check . && uv run ruff format --check .` | Lint and format |
| `backend/` | `uv run python manage.py test --parallel` | Domain and API tests, in several processes |
| `backend/` | `uv run python manage.py check && uv run python manage.py makemigrations --check --dry-run` | The Django system check, and no missing migration |
| `web/` | `npm run lint && npm run typecheck && npm test` | Lint, types, unit tests. The lint also checks the format of `web/DESIGN.md` |
| `web/` | `npx vite build && npm run journeys` | Browser journeys |
| The root | `python3 .github/check_links.py` | Every link between the pages names a file and a heading that exist |
| `site/` | `npm run build && npm test` | The public site and its demonstration, from static files |

- `npm run format` in `web/` writes the format that `npm run lint` checks.
- Backend commands need `SECRET_KEY`. Without a `.env` file, set it for the
  command: `SECRET_KEY=dev uv run python manage.py test --parallel`.
- The journeys and the site checks need a browser of Playwright once:
  `npx playwright install chromium`, in `web/` and in `site/`.
- Four journeys run at the same time. Each worker has its own backend, on the
  ports 8765 to 8768, with a temporary database. They never use an installation
  database. Every run happens on one
  day, `web/tests/journeys/day.ts`, in the server and in the browser.
- A backend test reads the files of `docs/categories/`.

## What each layer proves

A test exists where a defect would cost money or data. Its cost follows the
size of the change.

| Layer | Proves | Run it after a change of |
|---|---|---|
| Domain tests (`backend/*/tests/`) | Financial rules | `backend/` |
| API tests (`test_api.py` and similar) | Each operation: session, ownership, validation, and the balance or invoice after a write | `backend/` |
| Client unit tests (`web/src/**/*.test.ts`) | Pure logic: amounts and their typing, dates, periods, paths, error messages | `web/` |
| Journeys (`web/tests/journeys/`) | Complete tasks in a browser against the real backend with a temporary database | `web/` or `backend/` |
| [Readiness checklist](readiness-checklist.md) | What no single test shows: recovery, limits, accessibility, an update | Before a release |

A journey creates its own user, so journeys do not depend on each other. The
journeys of the session and of the shell use one shared user, and leave its
preferences as they found them.

## What CI runs

| Workflow | When | Does |
|---|---|---|
| `ci.yml` | Every pull request, and every push to `main`. A change of only pages (`.md`) runs only the check of the links | The checks above for `backend/` and `web/`, and four more: the links between the pages, branch coverage of at least 91%, compiled translations that equal the tracked `django.mo`, and API types that equal the backend |
| `docker.yml` | Every pull request, and a published release | Builds the image for two architectures, starts it, asks for its health, for a compressed file and for compiled code, and restarts it. A release also publishes it |
| `pages.yml` | A change of `site/`, `web/` or `backend/`, and the 19th of each month | Builds and checks the public site. From `main` it also publishes it |

Each action and each base image is pinned to one exact version. Dependabot
(`.github/dependabot.yml`) opens one pull request a month for each part, to
`develop`. It reads that file from `main`, so a change of it starts to count
after a release. `.github/rulesets/` holds a copy of the rule of the branches:
after a change of the rule on GitHub, export it again.

The names of the required checks are in
[CONTRIBUTING.md](../../CONTRIBUTING.md#what-a-pull-request-runs).
