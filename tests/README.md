# Test layout

Run commands from the repository root. The [contributor guide](../CONTRIBUTING.md)
owns setup, isolation and validation instructions; this index explains where to
find a case.

| Path | Responsibility |
|---|---|
| `<app>/tests/test_*.py` | Django domain, ownership, model, service and rendered-response checks grouped by responsibility inside the owning app. |
| `<app>/tests/fixtures.py`, `factories.py`, `samples.py`, `snapshots.py`, `queries.py` | Reusable test setup and evidence helpers; only the files needed by each app exist. These modules are not test-discovery entry points. |
| [core/tests/test_retired_assistant.py](../core/tests/test_retired_assistant.py) | Assistant gate: routes exist only while `TUXEDO_ASSISTANT_ENABLED` is on; version 1 routes and modules stay absent; historical schema and user-deletion compatibility; inert version 1 variables and unchanged synthetic vault material. |
| `assistant/tests/test_provider_*.py` | Provider gateway: transport limits and endpoint allowlist, registry, and a conformance table of 20 scenarios for each adapter through an injected transport. |
| `assistant/tests/test_keys.py`, `test_credentials.py`, `test_assistant_models.py`, `test_settings_page.py` | Key file, encryption binding and rotation; models and limits; the Assistant settings page and its POST actions. |
| `assistant/tests/test_tools.py`, `test_tool_ownership.py`, `test_guard.py`, `test_runner.py`, `test_instructions.py` | Read-only tools and foreign ids, the write guard, the reply runner and its budgets, persona version 7. |
| `assistant/tests/test_chat_views.py`, `test_export.py`, `test_markdown.py`; `tests/e2e/assistant/` | Chat routes, streaming and no-JavaScript paths, export, safe Markdown; browser specs against the loopback fake provider. |
| [core/tests/test_get_writes.py](../core/tests/test_get_writes.py) | GET-write audit for the 2.0.0 plan (R3): requests every named route after an input change with GET (`WRITING_ROUTES`) and HEAD (`HEAD_WRITING_ROUTES`), twice on a later day in a later month (`LATER_DAY_FIRST_GET`, `LATER_DAY_SECOND_GET`) and with an outdated rules version (`OUTDATED_RULES_ROUTES`). Since package 4.5 every allowlist is empty: no GET or HEAD may write or synchronize. A writing POST (goal archive) checks that the query log shows writes. |
| [transactions/tests/test_ledger_sync_state.py](../transactions/tests/test_ledger_sync_state.py), [transactions/tests/test_ledger_triggers.py](../transactions/tests/test_ledger_triggers.py) | The synchronization state, the horizon, read-only page loads and the repair command; the synchronization triggers after a commit, at sign-in and after `migrate`. Both use `transactions/tests/ledger_fixtures.py`. |
| [banking/tests/test_invoice_state.py](../banking/tests/test_invoice_state.py), [tooling/test_invoice_status_reads.py](tooling/test_invoice_status_reads.py) | Invoice state calculated on read on each invoice page, the status filter and the admin; the static guard against product reads of the stored status cache. |
| [transactions/tests/test_schedule_characterization.py](../transactions/tests/test_schedule_characterization.py) | Snapshot of every current schedule expansion site for the 2.0.0 occurrence engine (R1). Regenerate `transactions/tests/data/schedule_characterization.json` only for a reviewed, intended change. |
| [transactions/tests/test_schedule.py](../transactions/tests/test_schedule.py), [banking/tests/test_card_calendar.py](../banking/tests/test_card_calendar.py) | Unit tests of the occurrence engine (`transactions.schedule`) and of the card statement calendar (`banking.card_calendar`), including the date limits of R1. |
| [dashboard/tests/test_occurrence_readers.py](../dashboard/tests/test_occurrence_readers.py), [sandbox/tests/test_commitment_occurrences.py](../sandbox/tests/test_commitment_occurrences.py), [sandbox/tests/test_incurred_statements.py](../sandbox/tests/test_incurred_statements.py) | Readers that use the engine: sum order, window order, cutoffs, rate dates and legacy rows that the characterization snapshot does not reach. |
| [queries/tests/](../queries/tests/) | Typed read layer (R2): equality with the planning-availability dict, the invoice list, the sandbox commitment snapshot and budget progress on the demo, benchmark and R1 matrix fixtures; payment-basis worked examples and invariants; query budgets and the month cache; ownership refusal; JSON round trip. `fixtures.py` holds the shared fixtures and is not a test module. |
| [queries/tests/test_reader_snapshot.py](../queries/tests/test_reader_snapshot.py) | JSON snapshot of the reader reads of the demo and two benchmark owners, recorded before package 2.2 deleted the dashboard copies of the rules. The recent card purchases of the benchmark owner with a card due on the 5th were added after the deletion, with monthly totals checked by hand. Regenerate `queries/tests/data/reader_snapshot.json` with `UPDATE_READER_SNAPSHOT=1` only for a reviewed, intended change. |
| [dashboard/tests/test_read_layer_adapters.py](../dashboard/tests/test_read_layer_adapters.py), [dashboard/tests/test_spending_basis.py](../dashboard/tests/test_spending_basis.py), [dashboard/tests/test_basis_query_budgets.py](../dashboard/tests/test_basis_query_budgets.py) | Home and Analytics through the read layer: the deletion gate, adapter equality and one reader for each request; the payment and statement bases, tokens and the R9 legs of package 2.2; the page SQL budgets and engine expansions. |
| [transactions/tests/test_commitment_models.py](../transactions/tests/test_commitment_models.py), [test_commitment_services.py](../transactions/tests/test_commitment_services.py), [test_commitment_migration.py](../transactions/tests/test_commitment_migration.py), [test_commitment_views.py](../transactions/tests/test_commitment_views.py), [queries/tests/test_commitment_reads.py](../queries/tests/test_commitment_reads.py) | Recurring commitments (R4): validation, the `transactions.commitments` services and their ledger effects, the additive migration, the schedule pages and edit-form scope, and the expected occurrences of the read layer. `transactions/tests/commitment_fixtures.py` holds the shared fixtures. |
| [banking/tests/test_checkpoint_model.py](../banking/tests/test_checkpoint_model.py), [test_checkpoint_views.py](../banking/tests/test_checkpoint_views.py), [test_checkpoint_ledger.py](../banking/tests/test_checkpoint_ledger.py), [test_checkpoint_expected_warning.py](../banking/tests/test_checkpoint_expected_warning.py), [test_reconciliation.py](../banking/tests/test_reconciliation.py), [tooling/test_adjustment_writers.py](tooling/test_adjustment_writers.py) | Balance checks (R8): the difference, the confirmed adjustment and its removal, ownership, synchronization that keeps `checkpoint:` movements, the warning about unconfirmed recurring months, and the static guard against other adjustment writers. |
| [tooling/test_import_layers.py](tooling/test_import_layers.py), [tooling/test_docker_context.py](tooling/test_docker_context.py) | Import-layer order (with the `MODULE_LAYERS` placements) and cross-app private names for the 2.0.0 app boundaries (R7); its allowlists only get smaller. Every first-party package is allowed into the Docker build context. |
| [core/tests/test_clock.py](../core/tests/test_clock.py) | `TUXEDO_TIME_ZONE` settings and the financial calendar helpers in `core.clock` (R10), with a fixed clock. |
| [planning/tests/test_plan_settings.py](../planning/tests/test_plan_settings.py), [test_budget_migration.py](../planning/tests/test_budget_migration.py), [test_attention.py](../planning/tests/test_attention.py), [queries/tests/test_plan_month.py](../queries/tests/test_plan_month.py), [test_goal_plans.py](../queries/tests/test_goal_plans.py) | Plan settings and reads (2.0.0 R5, package 4.1): target and limit scopes, the `end_month` migration on existing rows, `plan_month` and goal plans on data set S of [planning/tests/plan_fixtures.py](../planning/tests/plan_fixtures.py) with a fixed clock, and attention items. |
| [sandbox/tests/test_cash_engine_move.py](../sandbox/tests/test_cash_engine_move.py), [test_scenario_registry.py](../sandbox/tests/test_scenario_registry.py), [test_scenario_migration.py](../sandbox/tests/test_scenario_migration.py) | Cash engine move and scenario registry (package 4.2): golden results in `sandbox/tests/data/`. `TUXEDO_UPDATE_CASH_GOLDEN=1` re-records `cash_engine_golden.json`, and `TUXEDO_UPDATE_SCENARIO_GOLDEN=1` re-records the scenario fixtures and `golden_results.json`; use them only after a reviewed, intended change of the engine. |
| [planning/tests/plan_views.py](../planning/tests/plan_views.py), `test_this_month_view.py`, `test_edit_plan_view.py`, `test_goals_view.py`, `test_months_view.py`, `test_scenarios_view.py`, `test_calculators.py`, `test_redirects.py` | Plan area pages (packages 4.3a and 4.3b): journeys J1–J8 with exact amounts, no writes on GET and HEAD, stale saves and old-route redirects. `plan_views.py` holds the view test support (`no_writes`, `block_order`). |
| [transactions/tests/test_review_list.py](../transactions/tests/test_review_list.py), [planning/tests/test_review_keys.py](../planning/tests/test_review_keys.py), [dashboard/tests/test_home_plan_summary.py](../dashboard/tests/test_home_plan_summary.py) | Transactions › Review and the Home plan summary (package 4.4): review keys equal to the keys of the old Alerts page, the price-increase window, and the Home query budget with `assertNumQueries`. |
| [planning/tests/test_redirects.py](../planning/tests/test_redirects.py), [sandbox/tests/test_redirects.py](../sandbox/tests/test_redirects.py), [e2e/planning/plan-redirects.spec.js](e2e/planning/plan-redirects.spec.js) | Every old `/planning/` and `/sandbox/` route name gives 302 to its new Plan page for GET, HEAD and POST and keeps the query. |
| [sandbox/tests/test_salary_rules.py](../sandbox/tests/test_salary_rules.py), [planning/tests/test_plan_availability.py](../planning/tests/test_plan_availability.py) | CLT and deduction rules through the salary calculator; recorded cash of the plan availability (moved from the removed monthly workspace tests). The stored fixtures `planning/tests/data/review_keys.json` and `queries/tests/data/budget_progress_reference.json` keep the comparisons with the functions that package 4.5 removed. |
| [tooling/test_financial_clock.py](tooling/test_financial_clock.py) | Static guard: product code gets today's date only from `core.clock` (R10). |
| `e2e/banking/` | Accounts, cards, invoices, loyalty, exchange rates and internal bank workspaces. |
| `e2e/categories/` | Category forms, filters and hierarchy integrity. |
| `e2e/dashboard/` | Authenticated Home (with the plan summary), reports, period controls and source return context. Exact Left to spend values are asserted in the Django tests. |
| `e2e/investments/` | Setup, positions, operations, prices and investment valuation. |
| `e2e/planning/` | Plan area: This month, Edit plan, Next months, saved scenarios, calculators and goals. [helpers/plan.js](e2e/helpers/plan.js) builds data set S relative to today (UTC) and skips on the first day and the last two days of a month; `PLAN_SHOTS_DIR` saves review screenshots. |
| `e2e/transactions/` | Transaction forms, lists, splits, payment selection, export, the monthly schedule of recurring transactions and the review list. |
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

Assistant browser specs use the loopback fake provider that `scripts/run_e2e.py`
starts; no test contacts a real provider. Browser regressions check that the
version 1 routes and floating controls stay absent. Development-agent profiles
are separate repository tooling.

For Django tests, use the isolated environment in the contributor guide. Within
that environment, `uv run python manage.py test banking` selects an app, and
`uv run python manage.py test banking.tests.test_cards_invoices` selects a
responsibility. Every app's `tests/__init__.py` stays free of test-class exports;
unittest discovers the `test_*.py` modules once. Import fixtures from their
explicit support module rather than importing another test module. Shared
ledger write classification lives in `transactions.tests.queries` and is also
used by dashboard read-model tests.

When code moves, patch the module where the dependency is looked up. For
example, invoice views use `banking.views.invoices.read_ledger_state` for
page loads and `banking.views.invoices.sync_user_ledger` for other methods,
while bank workspaces use the same names in `banking.views.workspace`. To count
every synchronization, wrap `transactions.services._sync_user_ledger`, which
each `sync_user_ledger` call runs.

Page loads never synchronize
([triggers](../docs/apps/transactions.md#triggers)). A test that needs derived
rows after ORM fixture writes calls `sync_user_ledger` explicitly; do not
restore a page-load synchronization; `DashboardFixture.transaction()` does this
after each insert. The demo tests stay in `accounts/tests/`; they patch
`demo.profile.seed_investments_and_drafts` and `demo.profile.date`. `TestCase` does not run on-commit
callbacks, so the synchronization after a commit runs only inside
`captureOnCommitCallbacks(execute=True)`. `Client.force_login` signs in, and
sign-in synchronizes the ledger: sign in before creating ORM rows that
synchronization would remove, for example an invoice without sources. A test
that reads a page on a later day keeps its session valid with
`SESSION_COOKIE_AGE` instead of signing in again. Public view/form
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
