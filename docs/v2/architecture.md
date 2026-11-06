# Architecture changes in 2.0.0

**Status:** Planned. Decisions D1, D3, D6 and D7 and assumptions A2, A9–A12,
A17 and A18 of the [2.0.0 plan](README.md) apply. The current architecture is in
[architecture.md](../architecture.md) and [data-model.md](../data-model.md).

## Current problems

The 2026-11-01 architecture audit found these problems. File references are
from that date.

| Problem | Evidence | Effect |
|---|---|---|
| Page GETs write | `sync_user_ledger` is atomic (`transactions/services.py`) and the database uses `transaction_mode: IMMEDIATE` (`core/settings.py`). 8 GET views synchronize. | At 10,000 synthetic sources, synchronization took 703 ms of the 1,459 ms Home median. Reads of all users wait for the write lock. |
| Duplicated schedule expansion | Separate expansions in `transactions/projection_plan.py`, `dashboard/services.py`, `planning/services.py`, `sandbox/planning.py`, `sandbox/cash_flow.py`, `dashboard/wealth.py` and `banking/credits.py`. | About 500 overlapping lines (estimate). A schedule rule needs about 7 edits. |
| Recurrence as flags | `is_fixed` and `fixed_until` on `Transaction`; every month uses the current `amount`. | An amount change also changes past months. No skip, adjustment or confirmation for one month. |
| Several spending bases and forecasts | Home uses the statement month; Plan uses the payment basis. Home, Budgets, Plan and Signals each build a forecast. | The same month shows different totals on different screens. |
| Stored state that depends on date and language | Invoice status is stored. Invoice movement descriptions are translated during synchronization. | Writes on the first page load of a day. A language change rewrites movements (not tested). |
| Untyped reads | `get_dashboard_summary` returns a dictionary with 35 keys. The removed assistant re-implemented reads in about 966 lines. | Templates and tools have no contract. |
| Untyped scenarios | `ScenarioDraft.payload` is JSON with ad hoc versions. Salary drafts are fixed to BRL. | No schema contract; wrong currency for other base currencies. |
| Imports across layers | Private names imported across apps; lower apps import higher apps inside functions. | Hidden import cycles; risky refactoring. |
| UTC financial calendar | `TIME_ZONE = 'UTC'`. | In Brazil, "today" changes at 21:00 local time. |
| No reconciliation | No balance checkpoint; the `ADJUSTMENT` movement kind is not used. | The tracked balance can drift from the bank balance without a repair path. |

## Target layers

Lowest layer first. A module imports only from its own layer or a lower layer.
A tooling test enforces this rule (R7).

1. `core`, `pages`
2. `accounts`, `categories`
3. `banking`
4. `transactions` (including the occurrence engine)
5. `investments`, `ingestion`
6. `queries` (read layer, no models)
7. `planning`, `sandbox`, `dashboard`, `demo`, `assistant`

`pages` holds the public landing page and the shared form template tags, and
imports no other first-party app. `ingestion` uses `banking` and
`transactions`, and `dashboard` reads its import batches. Layer 5 lets it use
the ledger layers and stops `banking` and `transactions` from importing it.
The placement was made in phase 0 ([review](../reviews/v2-phase0-2026-11-01.md)).

`demo` creates fictional owners for `insert_demo` through the services of
every app; no app imports it. `MODULE_LAYERS` in
`tests/tooling/test_import_layers.py` places some modules in another layer
than their app. A placement covers the module and its submodules, and the test
then also checks imports inside the app for that module. Each entry needs a
row here.

| Module | Layer | Reason |
|---|---|---|
| `core.context_processors`, `core.dates` | 2 | They apply the currency and date-format preferences of `accounts`. |
| `core.onboarding` | 3 | The first-run setup links check for a bank, a bank account and a category. |
| `planning.models` | 5 | The plan records import only `core` and `categories`; `queries` reads goals, allocations and budgets (R2, R5). |
| `banking.views`, `banking.urls` | 7 | Request handlers. The bank pages show `queries` availability and investment cash pots, and their non-GET requests synchronize the ledger. |
| `investments.views`, `investments.urls` | 7 | Request handlers. The investment pages use the chart and selection helpers of `dashboard`. |
| `transactions.urls` | 7 | The Transactions review list routes use `planning.review_views` (decision D4-14). |

## R1. One occurrence engine

**Purpose:** one place expands recurring, installment and single sources into
dated occurrences and card statements.

- New pure module `transactions/schedule.py`. It does not read or write the
  database.
- `Occurrence` is a frozen dataclass with these fields: `key`, `source_type`,
  `source_id`, `economic_date`, `reference_month`, `cash_date`, `amount`,
  `currency`, `flow`, `instrument`, `allocations`, `installment`, `status`.
- `expand(sources, window, overrides=())` returns occurrences.
  `statement_totals(occurrences)` groups card occurrences into statements.
- Keys keep the current format `transaction:{pk}:{YYYY-MM}`, so ledger movement
  identities do not change.
- `build_projection_plan` and every reader call the engine. Old helpers become
  thin wrappers and are then removed.
- Migration: none.
- Tests: before each caller moves, characterization tests compare old and new
  results over a matrix: payment channel; fixed, installment or single; billing
  override; due day before closing day; days 29–31; invoice credits, loyalty
  purchases and IOF.

## R2. Typed read layer

**Purpose:** one owner-scoped read API for Home, Analytics, Plan and the
assistant tools.

- New Django app `queries` without models.
- `queries/types.py`: `Money`, `Basis` (`PAYMENT`, `STATEMENT`) and
  `Completeness` (missing exchange rates, unknown opening dates, partial months).
- `FinanceReader(user, *, today=None, base_currency=None)` loads the owner's
  sources once and checks ownership once. It generalizes `_owned_sources` in
  `sandbox/cash_flow.py`.
- Methods: `balances`, `availability`, `spending(period, basis, by)`, `income`,
  `invoices`, `card_debt`, `commitments`, `forecast(months, accounts, adjustments)`,
  `plan_month(month)`, `goals`, `portfolio`, `checkpoints`.
- Results are frozen dataclasses with `to_json()`. Decimals become strings.
  Text from records is marked as untrusted for the assistant.
- The public functions in `dashboard.services` stay as adapters until their
  callers move.
- Migration: none.
- Tests: equal results on the demo and benchmark fixtures; query counts with
  `assertNumQueries`; refusal of rows that belong to another user.

## R3. Page loads without writes

**Step A (synchronize at most once each day).**

- New table `LedgerSyncState(user, synced_on, horizon_end, rules_version)`.
- GET views call `ensure_ledger_current(user)`. It synchronizes only when
  `synced_on` is not today in the financial time zone, the horizon is short or
  the state comes from another `LEDGER_RULES_VERSION`. Saves and deletes of
  ledger inputs mark the state stale through signals. Writes still
  synchronize as now.
- New management command `reconcile_ledger` repairs derived rows after direct
  database edits.
- Derived movement labels are stored without language. The interface translates
  them on display.

**Step B (no writes on GET).**

- Invoice status and outstanding amounts are calculated on read with the
  existing pure `invoice_projection`.
- Forecasts come from R1 through R2.
- Financial GETs then issue no INSERT, UPDATE or DELETE. The forward navigation
  limits of Home and Budgets become a product choice.

**Tests:** `core/tests/test_get_writes.py` (phase 0) requests every named route
and fails when the set of writing GETs differs from its allowlist. The
allowlist has two groups with different end points:

- Ledger synchronization on GET: allowed until step B (package 2.3).
- The private cash-plan capture row of the current Plan: allowed until the old
  Plan views are removed (package 4.5). The new Plan freezes a capture only
  through an explicit POST (A10).

After package 4.5, the allowlist is empty. Evidence for step A and step B
also needs requests on a later day than the last synchronization, because the
first GET of a day can still synchronize after step A.

## R4. Recurring commitments

**Purpose:** realistic recurring income and bills (D7).

- New table `ScheduleAmount(transaction, effective_month, amount)`: the amount
  from a month onward. The original amount applies before the first row.
- New table `OccurrenceOverride(transaction, month, status, amount, date)` with
  status `SKIPPED`, `ADJUSTED` or `CONFIRMED`.
- New field `Transaction.requires_confirmation` (default `False`). With `True`,
  an occurrence after its date and without confirmation is "expected". It does
  not change bank cash. It stays in the forecast as still due and shows as an
  attention item. This follows the manual settlement mode of credit cards.
- The engine (R1) applies amount rows and overrides in one place. The
  price-increase check reads real amount history.
- Interface: on a recurring source, "Change amount from month…", "Skip this
  month", "Adjust this month" and "Confirm". The default scope of an amount
  change is "from the selected month on" (A9).
- Migration: additive. Without new rows, results are identical to the current
  ones. Existing fields do not change, so the Docker field comparison still
  passes.
- Risks: category splits with amount changes, card statements and the limit of
  1,200 occurrences.
- Tests: identical results without new rows; migration tests; browser tests for
  each new action.
- As built in phase 3 (2026-11-03): only fixed sources with one installment are
  eligible. Confirmation applies only to sources without a credit card, and it
  starts at the month in `Transaction.confirmation_start`, so earlier months
  stay posted. An expected occurrence is never posted by synchronization;
  projected balances count it from `max(today, cash_date)`. The ledger rules
  version stays 2. Rules: [recurring commitments](../apps/transactions.md#recurring-commitments).

## R5. Plan settings

**Purpose:** persistent values for the monthly plan (D2, A2, A3).

- `CategoryBudget` gets a nullable `end_month`. A data migration sets
  `end_month = month` on existing rows. New limits are open-ended. A change
  "from month M on" closes the current row at M−1 and starts a new row at M.
- New model `SpendingTarget(user, start_month, end_month, currency, amount)` with
  the same scope rules.
- `FinancialGoal` gets a nullable `monthly_contribution`.
- `planning.services` reads the effective values for a month through R2.
- No persisted plan lines: commitments come from recurring sources (R4) and
  income from recorded and recurring sources (A5).
- Tests: model invariants, range overlap validation, migration of existing
  budgets, and results of `plan_month` for the journeys in
  [Plan area](plan-area.md#acceptance-journeys).
- As built in phase 4 (2026-11-04): `planning.plan_settings` is the only
  writer of targets and limits. "Only this month" splits a row around the
  month. The goal also stores a one-month Reserve now memo (`reserved_month`,
  `reserved_in_month`, decision D4-02), because A3 excludes a contribution log.
  A future month sets aside the planned contributions of the earlier months
  that are not reserved yet. Rules: [plan settings](../apps/planning.md#plan-settings).

## R6. One scenario model

- `ScenarioDraft` keeps its table and app label. New fields: `schema_version`
  (copied from the payload, which does not change), integer `revision` for the
  overwrite check, and nullable `base_month`.
- A registry in `sandbox/scenarios/` gives each kind `load`, `upgrade` and
  `calculate`. All kinds return one `ScenarioResult` per month: opening, inflow,
  outflow, closing, available and completeness.
- A what-if scenario is a list of typed adjustments on top of the live baseline,
  or on a capture that the owner froze explicitly.
- Salary drafts lose the fixed BRL currency. Older salary and yield drafts stay
  readable in the archive (A7).
- Tests: fixtures for every historical payload version.
- As built in phase 4 (2026-11-04): the cash engine is in
  `planning/cash_engine.py` with `account_checks`; `sandbox/cash_flow.py`
  re-exports it. Next months captures the live baseline in memory on every
  request and stores no `CashCapture` row (decision D4-08). Save checks a
  fingerprint of the sources and goal earmarks; a saved scenario checks its
  `revision` (decision D4-24). Rules: [scenario registry](../apps/sandbox.md#scenario-registry).

## R7. App boundaries

- Move `get_planning_availability` into `queries`. Make the opening balance
  helper public.
- Move the cash engine code to the planning layer. The models keep the
  `sandbox` label.
- Move demo seeding out of `accounts`.
- Add a test in `tests/tooling` that parses imports and enforces the layer
  order. It starts with an allowlist of current violations and the allowlist
  only gets smaller.

Status after package 2.4 (2026-11-02):

- `get_planning_availability` and `reserved_by_source` are in
  `queries.availability`; `set_position_planning` is in `investments.services`.
- The opening-balance helper is public (`opening_balance_as_of`, packages 2.1
  and 2.2).
- Demo seeding is in the new `demo` app; the `insert_demo` command and its
  output do not change.
- `parse_month` is in `core.dates`; the category tree reads are in
  `categories.hierarchy`.
- `LAYER_ALLOWLIST` went from 38 entries to 4, and `PRIVATE_NAME_ALLOWLIST` is
  empty.
- The cash engine move is deferred to package 4.2.

## R8. Reconciliation with the bank balance

**Purpose:** the owner compares the tracked balance with the bank balance and
repairs a difference only by explicit confirmation (D7, A18).

- New model `BalanceCheckpoint(user, account, date, statement_balance, note,
  adjustment)`. `adjustment` is a nullable link to a `BankMovement`.
- The difference is `statement_balance − tracked balance at the end of date`.
  It is calculated on read, so later edits update it.
- "Record adjustment" is a separate POST with confirmation. It creates one
  `BankMovement` of kind `ADJUSTMENT` with source key `checkpoint:{id}`, effective
  on the checkpoint date, for the difference at that moment. It never happens
  automatically.
- Removing the adjustment deletes that movement only. Deleting the checkpoint
  removes its adjustment.
- The account detail shows the last checkpoint, its difference and when the
  difference changed after the checkpoint.
- Statement imports keep their rule: closing discrepancies never create an
  adjustment ([data-model](../data-model.md)).
- Tests: difference calculation, confirmation, removal, ownership, currency of
  the account, and no automatic adjustment.

## R9. One spending basis

- `Basis.PAYMENT` is the default for Home, Plan and category limits (D3).
- Analytics offers `Basis.STATEMENT` as an explicit option. Its label names the
  basis.
- The categories of a card invoice count in its due month on the payment basis
  (A8).
- Tests: the same month gives the same spending total on Home, Plan and the
  category limit totals.

## R10. Financial time zone

- New setting from `TUXEDO_TIME_ZONE`, default `America/Sao_Paulo` (A11).
  Datetimes stay stored in UTC.
- All "today" values come from one helper. Tests use a fixed clock.
- The upgrade notes explain the changed default for existing installations.

## Compatibility and migrations

| App | 2.0.0 schema change | Data migration |
|---|---|---|
| `transactions` | `LedgerSyncState` (phase 1, `0005`), `ScheduleAmount`, `OccurrenceOverride`, `Transaction.requires_confirmation` | None |
| `banking` | `BalanceCheckpoint` | None |
| `planning` | `CategoryBudget.end_month`, `SpendingTarget`, `FinancialGoal.monthly_contribution` | `end_month = month` for existing budgets |
| `sandbox` | `ScenarioDraft.schema_version`, `revision`, `base_month` | Copy versions from payloads |
| `assistant` | New models from migration `0007` ([Assistant](assistant.md#data-compatibility)) | None |

Rules: all changes are additive; no migration deletes data; the migration chain
is not squashed; `makemigrations --check` stays in CI; the Docker upgrade test
adds v1.0.0 as a baseline (A17).

## Performance checks

The [phase 0 review](../reviews/v2-phase0-2026-11-01.md) records the
reference values. On the development computer, the same operation changed by
up to 2.4 times between machine states, so absolute times from another session
are not a valid comparison.

Each phase gate runs `scripts/benchmark_reporting.py` with 1,000 and 10,000
synthetic sources twice in the same session: on a `git archive` of the phase 0
base `d46f6bd` (with `--source-revision`) and on the phase tree. The two runs
follow each other directly, with no other test or heavy workload. The review
records the load average. A phase is accepted when:

- financial GETs have no write statements (after R3 step B);
- SQL and write counts do not grow without a reason;
- the medians of Home, Analytics and the Plan page are not worse than the
  archive run of the same session, or the review explains the difference.

Ledger synchronization has its own budget: 10% of the phase 0 base (package
1.1b). Since phase 3 the cost is at that limit, and the phase 4 benchmark
measured +11.5% and +9.0% at 10,000 sources. At checkpoint C1 on 2026-11-05
the owner kept this cost and asked to record the deviation; an optimization
is a 2.x item. A later phase must not add to this cost.

## Sufficiency

R1–R10 give one set of numbers for the same month, faster pages, realistic
recurring amounts and a way to repair balance drift. With the new Plan area and
the assistant, they cover the four Plan questions.

These gaps stay open after 2.0.0. Each is a 2.x candidate:

- Entry speed: no category or account suggestions (D8).
- Statement imports: the gate stays closed (D8). Imports must match occurrences
  from R1, not derived rows.
- Notifications: attention items appear only when the owner opens a screen.
- Remote or phone access is not a supported deployment.
- Backups are manual.
