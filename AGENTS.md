# Instructions for coding agents

Read [docs/architecture/README.md](docs/architecture/README.md) and
[docs/development/README.md](docs/development/README.md) first. They are the
contract. Then read the page of the subject:

| The task touches | Read |
|---|---|
| Money, a model or an operation | [Data model](docs/architecture/data-model.md), [API](docs/architecture/api.md) and the page of the area in [Product](docs/product/README.md) |
| A screen or a text | [web/DESIGN.md](web/DESIGN.md) and [Interface](docs/architecture/interface.md) |
| Sign-in, a session, a secret or a file that a user sends | [Security](docs/security/README.md) |
| Settings, the image or a release | [Operations](docs/operations/README.md) and [Release](docs/development/release.md) |
| The public page | [site/README.md](site/README.md) |
| A bank connection | [Design](docs/integrations/open-finance/design.md) |
| What to do next | [Roadmap](docs/planning/roadmap.md) and [Decisions](docs/decisions/README.md) |

## Layout

`backend/` Django API and domain. `web/` React client. `site/` public page
with the demonstration. `docs/` one page for each subject, plus the plan and
the decisions: [index](docs/README.md).

## Commands

| Where | Command |
|---|---|
| `backend/` | `SECRET_KEY=dev uv run python manage.py test --parallel` |
| `backend/` | `uv run ruff check . && uv run ruff format --check .` |
| `web/` | `npm run lint && npm run typecheck && npm test` |
| `web/` | `npx vite build && npm run journeys` |
| `web/` | `npm run api:types` after any change of the API |
| `site/` | `npm run build && npm test` after a change of `site/`, of `web/src/demo/` or of `backend/reports/demo.py` |

## Rules

- One session writes. A helper agent only reads and reports.
- Investigate before asking. Reuse decisions that are already made.
- Write the failing test first. Run the checks of the folder that changed, and
  read the exit status, not only the last line of the output.
- Financial rules live in models and services. An API operation calls them.
  The client does not calculate money.
- Every operation checks the session and the owner. Add both tests with a new
  operation.
- Interface text needs English and Brazilian Portuguese (`web/src/i18n/`).
- A new object opens in the window (`web/src/ui/Window.tsx`). Do not add a
  second pattern. Read `web/DESIGN.md` before a visual change.
- For interface work, look at the rendered screen on a desktop and on a phone,
  in both themes, before reporting it as done. Say what was not checked.
- Update the documentation file of the subject in the same change. It says what
  the code does now. A plan lives only in `docs/planning/`, and a choice only in
  `docs/decisions/`. Write a decision as `proposed`: only the owner accepts it.
  Do not add dated reviews, scan results or process notes to the repository.
- Do not describe an open security problem in a public file. Tell the owner.
- Never use or change an installation database, `.env` file or backup.
- Do not commit, push, merge or publish without an explicit request.
