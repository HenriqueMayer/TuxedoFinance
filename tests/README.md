# Test layout

Run commands from the repository root. The [contributor guide](../CONTRIBUTING.md)
owns setup, isolation and validation instructions; this index explains where to
find a case.

| Path | Responsibility |
|---|---|
| `<app>/tests/test_*.py` | Django domain, ownership, model, service and rendered-response checks grouped by responsibility inside the owning app. |
| `<app>/tests/fixtures.py`, `factories.py`, `samples.py`, `snapshots.py`, `queries.py` | Reusable test setup and evidence helpers; only the files needed by each app exist. These modules are not test-discovery entry points. |
| [core/tests/test_retired_assistant.py](../core/tests/test_retired_assistant.py) | Historical schema and user-deletion compatibility; absent product routes/configuration; unchanged synthetic vault and environment material. |
| [core/tests/test_get_writes.py](../core/tests/test_get_writes.py) | GET-write audit for the 2.0.0 plan (R3): requests every named route on the same day after an input change (`WRITING_ROUTES`) and twice on a later day (`LATER_DAY_FIRST_GET`, `LATER_DAY_SECOND_GET`), and counts the ledger synchronizations. The allowlists only get smaller. |
| [transactions/tests/test_schedule_characterization.py](../transactions/tests/test_schedule_characterization.py) | Snapshot of every current schedule expansion site for the 2.0.0 occurrence engine (R1). Regenerate `transactions/tests/data/schedule_characterization.json` only for a reviewed, intended change. |
| [transactions/tests/test_schedule.py](../transactions/tests/test_schedule.py), [banking/tests/test_card_calendar.py](../banking/tests/test_card_calendar.py) | Unit tests of the occurrence engine (`transactions.schedule`) and of the card statement calendar (`banking.card_calendar`), including the date limits of R1. |
| [dashboard/tests/test_occurrence_readers.py](../dashboard/tests/test_occurrence_readers.py), [planning/tests/test_budget_occurrences.py](../planning/tests/test_budget_occurrences.py), [sandbox/tests/test_commitment_occurrences.py](../sandbox/tests/test_commitment_occurrences.py), [sandbox/tests/test_incurred_statements.py](../sandbox/tests/test_incurred_statements.py) | Readers that use the engine: sum order, window order, cutoffs, rate dates and legacy rows that the characterization snapshot does not reach. |
| [tooling/test_import_layers.py](tooling/test_import_layers.py) | Import-layer order and cross-app private names for the 2.0.0 app boundaries (R7); its allowlists only get smaller. |
| [core/tests/test_clock.py](../core/tests/test_clock.py) | `TUXEDO_TIME_ZONE` settings and the financial calendar helpers in `core.clock` (R10), with a fixed clock. |
| [tooling/test_financial_clock.py](tooling/test_financial_clock.py) | Static guard: product code gets today's date only from `core.clock` (R10). |
| `e2e/banking/` | Accounts, cards, invoices, loyalty, exchange rates and internal bank workspaces. |
| `e2e/categories/` | Category forms, filters and hierarchy integrity. |
| `e2e/dashboard/` | Authenticated Home, reports, period controls and source return context. |
| `e2e/investments/` | Setup, positions, operations, prices and investment valuation. |
| `e2e/planning/` | Budgets, goals, planning tools, scenarios and simulations. |
| `e2e/transactions/` | Transaction forms, lists, splits, payment selection and export. |
| `e2e/ingestion/` | Paused-import gates and owned read-only import history. |
| `e2e/catalogue/` | Design Lab components and local interactions using synthetic specimens. |
| `e2e/shared/` | Cross-workspace contracts, authentication/public pages, history, keyboard behavior and shared UI. |
| `e2e/helpers/` | Shared form/navigation actions, repository path resolution and bounded catalogue routing. |
| `preview/` | Static bilingual tour tests and their independent Playwright configuration. |
| `tooling/` | Standard-library Python tests for repository commands and dependency-free JavaScript amount/allocation tests. |

Documentation checks run with `uv run python scripts/check_docs.py` and are
covered by `tooling/test_check_docs.py`. They validate source paths, local
section anchors and legacy links without accessing installation data or the
network.

The explicit application configuration is `tests/playwright.config.js`.
`npm run test:e2e` loads it through the disposable runner, which owns its server
and database. Never substitute a personal installation URL. The separate
`tests/preview/playwright.config.js` serves only the committed static tour.

Examples:

```bash
npm run test:unit
npm run test:e2e -- --list
npm run test:e2e -- tests/e2e/banking
npm run test:e2e -- tests/e2e/catalogue
npm run test:preview
```

The product assistant and guarded provider-fixture mode have been removed.
Compatibility tests retain its historical schema without restoring chat, OAuth
or model requests. Browser regressions check that former routes and floating
controls are absent. Development-agent profiles are separate repository tooling.

For Django tests, use the isolated environment in the contributor guide. Within
that environment, `uv run python manage.py test banking` selects an app, and
`uv run python manage.py test banking.tests.test_cards_invoices` selects a
responsibility. Every app's `tests/__init__.py` stays free of test-class exports;
unittest discovers the `test_*.py` modules once. Import fixtures from their
explicit support module rather than importing another test module. Shared
ledger write classification lives in `transactions.tests.queries` and is also
used by dashboard read-model tests.

When code moves, patch the module where the dependency is looked up. For
example, invoice views use `banking.views.invoices.ensure_ledger_current` for
page loads and `banking.views.invoices.sync_user_ledger` for other methods,
while bank workspaces use the same names in `banking.views.workspace`. To count
every synchronization, wrap `transactions.services._sync_user_ledger`, which
each `sync_user_ledger` call runs. Public view/form
package exports preserve application imports; they do not proxy mutable globals.
Compare discovered app/class/method identities when regrouping tests, preserving
assertions, decorators, native fallback and ownership coverage.

When regrouping specs, preserve the test inventory and assertions, update
relative imports, and use `helpers/paths.js` for repository files. Catalogue
cases reuse `helpers/catalogue.js` rather than adding a private file router.
Native fallback, real keyboard events and invalid-response coverage remain
part of the [form contract](../docs/frontend/forms.md#keyboard-and-choice-contract).

New diagnostics live under ignored `.local/`. Playwright may clear only its
dedicated browser-output directory; active disposable runtime and persistent
server logs remain outside that directory. Existing root artifacts and
installation files are not migration inputs and must not be removed.
