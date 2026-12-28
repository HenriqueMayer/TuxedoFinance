# Contributing

Read [Development](docs/development/README.md) for setup and commands, and
[Architecture](docs/architecture/README.md) before adding an operation or a
screen. The [roadmap](docs/planning/roadmap.md) says what is wanted now.

## A change

1. Write the test that proves the behavior. See it fail.
2. Make the change in the folder that owns it (`backend/`, `web/` or `site/`).
3. Run the checks of that folder. They are listed in
   [Checks](docs/development/checks.md).
4. Update the documentation file of the subject in the same change.
5. Add a line to the `Unreleased` section of the [changelog](CHANGELOG.md)
   when the owner of an installation can notice the change.

## What a pull request runs

| Workflow | Runs | Jobs |
|---|---|---|
| `ci.yml` | For every pull request. The jobs of the code are skipped when only pages (`.md`) change | The links between the pages, the backend checks, the client checks and the browser journeys, then `Application and tooling checks`, which passes when all of them passed, or when the links are right and no code changed |
| `docker.yml` | For every pull request | `Validate Linux amd64` and `Validate Linux arm64`: each builds the image and starts it |
| `pages.yml` | For a change in `site/`, `web/` or `backend/` | It builds and checks the public site, and does not publish it |

The rule of the branches `main` and `develop` requires three checks by their
names: `Application and tooling checks`, `Validate Linux amd64` and
`Validate Linux arm64`. Do not rename these jobs, and do not add a path
filter to their workflows: a required check that does not run blocks the
merge.

A pull request can merge by itself when its checks pass:
`gh pr merge --auto --merge`.

## Rules that the checks cannot enforce

- Financial rules live in models and services, never in `api.py` or in the
  client.
- The client does not calculate money.
- Test data is fictional. Never use an installation database in a test.
- Interface text has English and Brazilian Portuguese.
