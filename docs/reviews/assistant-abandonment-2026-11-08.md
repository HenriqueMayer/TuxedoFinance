# Assistant abandonment and repository cleanup — 2026-11-08

The owner abandoned the product assistant and asked for a simple application.
The owner kept the v2 branch as the base. This record lists the changes in the
working tree of `feat/planning-and-project-evolution`. Nothing was committed.
The removed tracked files stay available at commit `89d28b3`.

## Assistant

- Removed the views, provider adapters, tools, prompts, settings page, chat
  templates, styles, script, tests and browser specs.
- Removed the settings, routes, the top-bar action, the Settings link and the
  `cryptography` dependency.
- `assistant/` now holds only `apps.py` and its migrations, because published
  releases created these tables.
- Migration `assistant.0008_remove_assistant_tables` drops the nine tables. It
  permanently deletes conversations, settings and encrypted API keys when an
  installation runs `migrate`. This review did not open or migrate the
  installation database.

## Agents and local credentials

- Removed the 15 `.agents/agents/tuxedo_*.toml` profiles, the role catalogue and
  its review. `AGENTS.md` stays, with the single-writer rule.
- Deleted the ignored directories `assistant-private/` and `.local/c2/`. This
  does not revoke a key at a provider.

## Documents and repository

- Removed the assistant guides and design, 16 assistant reviews, and the phase 5
  and C2 reviews. Git history keeps them.
- Updated the maintained guides, the 2.0.0 plan and the changelog.
- Removed obsolete catalogue entries from the Brazilian Portuguese translations
  and rebuilt the compiled catalogue and CSS.
- Simplified `.gitignore`: removed rules for absent files and added `.env.*`
  with exceptions for the two example files.
- Deleted the old output folders `playwright-report/`, `test-results/`,
  `.ruff_cache/` and `.coverage`. New outputs go to `.local/`.

## Kept on purpose

- The redirects from old `/sandbox/` and Plan addresses keep bookmarks from
  version 1.0.0 working.
- `sandbox/cash_flow.py` re-exports the cash engine for the benchmark on
  `d46f6bd`.
- The test tools still strip `ASSISTANT_*` variables, so old private values
  cannot enter a disposable run.
- `.local/` and the private notes in `.agents/` were not changed.

## Validation

All checks used isolated settings and a disposable database.

| Check | Result |
|---|---|
| Removal regression, before the change | Failed, as expected |
| Django system check and migration drift | Passed; no changes detected |
| Complete Django suite | 1,767 tests passed, 1 skipped |
| Tooling tests | 84 passed |
| JavaScript unit tests | 16 passed |
| Browser specs in `tests/e2e/shared` | 196 passed |
| Version, lock and translation format checks | Passed |

## Limits

- The complete browser catalogue and the preview tests did not run.
- No Docker build or upgrade from v1.0.0 ran.
- The rendered screens were not inspected by hand. The navigation bar and the
  Settings page returned to the versions that the owner accepted at checkpoint
  C1.
- The `.venv` still holds `cryptography` and its dependencies until the next
  environment sync removes them.
