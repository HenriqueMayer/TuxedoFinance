# Delivery plan for 2.0.0

**Status:** Phase 0 complete on 2026-11-01 ([review](../reviews/v2-phase0-2026-11-01.md)).
Phase 1 complete on 2026-11-02 ([review](../reviews/v2-phase1-2026-11-02.md)).
Phase 2 complete on 2026-11-02 ([review](../reviews/v2-phase2-2026-11-02.md)).
Phase 3 complete on 2026-11-03 ([review](../reviews/v2-phase3-2026-11-03.md)).
Phase 4 complete on 2026-11-04 ([review](../reviews/v2-phase4-2026-11-04.md)); the owner
accepted checkpoint C1 on 2026-11-05. Phase 5 packages 5.1–5.5 complete on
2026-11-05 ([review](../reviews/v2-phase5-2026-11-05.md)); package 5.6 waits for
checkpoint C2. This plan orders the work of the
[2.0.0 plan](README.md). It authorizes no commit, push, merge, release or
publication. Effort classes
are estimates from the architecture audit: S is up to one week, M is one to
three weeks and L is more than three weeks of one implementer with review.
They depend on the number of changed modules and call sites, data migration and
interface work. There are no dates.

## Method

- The main session is the orchestrator ([role](../development-agents.md#orchestrator)).
  It splits each phase into work packages, starts agents, checks evidence and
  integrates the result.
- Each work package has one implementation owner and a fixed list of editable
  paths. Two agents never edit the same file at the same time. Packages run in
  parallel only when their paths are disjoint.
- The orchestrator is the only writer of shared files: `locale/`,
  `static/css/app.css`, `CHANGELOG.md`, `docs/README.md` and the
  [2.0.0 plan](README.md) documents.
- Agents work in the main working tree. Worktree isolation is not used, because
  combining worktrees needs Git merges, and Git writes need an explicit owner
  request.
- Each brief contains: role, goal, editable paths, references, acceptance
  criteria, verification commands with isolated settings, the writing rules,
  and these prohibitions: no Git writes, no installation database or server, no
  external network calls (except the owner-authorized live probes of phase 5).
- After implementation, separate agents verify the package: QA always, Finance
  for financial meaning, Security for authentication, ownership, keys and
  external calls. The implementation agent does not verify its own work.
- Phase 5 changes this cadence at the owner's request on 2026-11-05, because one
  package took about 50 minutes of chained agents. An agent now verifies a
  package only when its risk needs an independent reader: keys, external calls
  and financial meaning. For the other packages the implementer delivers the
  tests that fail before its change, and the orchestrator runs the automated
  checks between packages. One consolidated security and QA pass runs at the end
  of the phase. The complete browser catalogue and the benchmark run at the
  phase gate, not per package.
- At the end of each phase, the orchestrator runs the complete Django suite and
  the affected browser specs, repeats the benchmark when performance can
  change, writes a dated review and reports to the owner.

## Owner checkpoints

| Checkpoint | When | Owner action |
|---|---|---|
| C0 | Before phase 0 | Commit the current working tree and start the v2 branch from the updated `main`. Change or accept assumptions A1–A20. |
| C1 | End of phase 4 | Review the new Plan area: screenshots in both themes, desktop and phone, and the acceptance journeys. Accept or request changes. Accepted on 2026-11-05. |
| C2 | Phase 5, before live probes | Provide API keys in a local settings page and authorize one synthetic probe for each provider. |
| C3 | End of phase 6 | Decide about release and publication. |

Other phases continue when their gate is green. The owner can stop the work at
any time.

## Phases and work packages

### Phase 0: baseline and guards (S)

| WP | Role | Editable paths | Acceptance |
|---|---|---|---|
| 0.1 | QA with Backend domain | New `transactions/tests/test_schedule_characterization.py` | Characterization tests record the current expansion results for the matrix in [R1](architecture.md#r1-one-occurrence-engine). |
| 0.2 | Tech lead | New `tests/tooling/test_import_layers.py` | The layer test passes with an allowlist of the current violations. |
| 0.3 | QA | New `core/tests/test_get_writes.py` | The test lists the GET views that write today, as an allowlist. |
| 0.4 | Performance | `.local/` results only | Benchmark baseline for Home, Analytics and the Plan page at 1,000 and 10,000 sources. |

Gate: all new tests pass; no product behavior changes.

Result on 2026-11-01: gate passed. The guards are
`transactions/tests/test_schedule_characterization.py` with its snapshot in
`transactions/tests/data/`, `tests/tooling/test_import_layers.py` and
`core/tests/test_get_writes.py`. The [phase 0 review](../reviews/v2-phase0-2026-11-01.md)
lists the paths that the snapshot does not cover yet; each package that moves
one of these callers first adds its characterization.

### Phase 1: engine and synchronization (M)

| WP | Role | Editable paths | Depends on | Acceptance |
|---|---|---|---|---|
| 1.1a | QA with Backend domain | `transactions/tests/test_schedule_characterization.py` and its snapshot | 0.1 | The paths that phase 0 did not characterize get sections: transaction consultation, invoice detail, instrument breakdowns, bank transfers, legacy reward IOF (card and account, on and before closing and cutoff days) and the bank detail list. Each section fails for a probe of the code that it reads. |
| 1.1b | Backend domain | `transactions/schedule.py` (new), `banking/card_calendar.py` (new), `transactions/projection_plan.py`, `transactions/projection.py`, the expansion helpers in `transactions/models.py` and `banking/models.py` (kept as thin wrappers), transactions views | 1.1a, 1.2 | R1 engine with unit tests. Synchronization and transactions readers use it. Characterization results are identical, including the exact decimal strings. Synchronization time stays within 10% of the phase 0 base. |
| 1.1c | Backend domain (two owners with disjoint paths) | Group D: `dashboard/services.py`, `dashboard/details.py`, `dashboard/wealth.py`, chart services. Group P: `planning/services.py`, `sandbox/planning.py`, `sandbox/cash_flow.py`, banking views through the wrappers | 1.1b | The remaining readers use the engine. `transactions/schedule.py` is read-only for both groups. Characterization results are identical. |
| 1.2 | Backend web | `transactions/services.py` (synchronization entry points), the 8 GET views that synchronize, new `LedgerSyncState` migration, new `reconcile_ledger` command, `core/tests/test_get_writes.py`, the display sites of movement labels | 0.3 | R3 step A complete. The GET-write audit gets a pass on a later day with its own allowlist: the first GET of a day synchronizes, later GETs of that day do not write. Derived labels are stored without language. A change of derivation rules increases `LEDGER_RULES_VERSION`. |
| 1.3 | Backend web | `core/settings.py` (time zone), the "today" helper and its callers | — | R10 complete. Tests use a fixed clock. |

The owner's order is 1.3 with 1.1a (disjoint paths), then 1.2, then 1.1b and
1.1c. The label work moved from 1.1 to 1.2, because the label is read where
the GET views synchronize.

Result on 2026-11-02: gate passed ([review](../reviews/v2-phase1-2026-11-02.md)).
All five packages are integrated, each with independent QA. The orchestrator
committed the phase locally at the owner's request; nothing was pushed.

Gate: Django suite; characterization tests; benchmark compared with an archive of
the phase 0 base in the same session ([performance checks](architecture.md#performance-checks)).

### Phase 2: read layer and spending basis (M–L)

| WP | Role | Editable paths | Depends on | Acceptance |
|---|---|---|---|---|
| 2.1 | Tech lead with Backend domain | New `queries/` app | 1.1 | R2 core: `balances`, `availability`, `spending`, `invoices`, `card_debt`, `commitments`, `forecast`. Equality tests on the demo and benchmark fixtures. |
| 2.2 | Backend web with Frontend and Charts | `dashboard/` views and services, Analytics templates | 2.1 | Home and Analytics read through R2. R9: payment basis by default; Analytics option for the statement basis. |
| 2.3 | Backend domain | `banking/settlements.py`, invoice views, synchronization | 2.1, 1.2 | R3 step B: financial GETs issue no writes, also on a later day. The GET-write allowlist keeps only the private cash-plan captures of the current Plan. A `LEDGER_RULES_VERSION` change gets a trigger that is not a page load, for example `reconcile_ledger` after `migrate`. |
| 2.4 | Tech lead | Moves listed in [R7](architecture.md#r7-app-boundaries) | 2.1 | The import-layer allowlist gets smaller. The pairs that R7 does not list get a decision: move, keep with a reason, or change the layer map. |

Gate: Django suite; equality tests; no-write test; benchmark; affected browser
specs for Home and Analytics.

Result on 2026-11-02: gate passed ([review](../reviews/v2-phase2-2026-11-02.md)).
All four packages are integrated, each with independent QA. The orchestrator
committed the phase locally at the owner's request; nothing was pushed.

### Phase 3: recurring commitments and reconciliation (L)

| WP | Role | Editable paths | Depends on | Acceptance |
|---|---|---|---|---|
| 3.1 | Backend domain with Finance | `transactions/models.py`, migrations, `transactions/schedule.py`, services | 1.1 | R4 models and engine. Results without new rows are identical. `ScheduleAmount` and `OccurrenceOverride` join `transactions.ledger_state.WATCHED_MODELS`, with save and delete cases in the ledger-state tests. |
| 3.2 | Frontend with JavaScript and UX | Transaction templates, forms and views for the new actions | 3.1 | Change amount from a month, skip, adjust and confirm, with keyboard browser tests and native fallbacks. |
| 3.3 | Backend domain with Frontend; Security review | `banking/` models, services, views and templates for checkpoints | 2.1 | R8: checkpoint, difference, confirmed adjustment, removal. No automatic adjustment. |

Gate: migrations check; Django suite; browser specs; Finance review of worked
examples.

Result on 2026-11-03: gate passed ([review](../reviews/v2-phase3-2026-11-03.md)).
All three packages are integrated, each with independent QA. The orchestrator
committed the phase locally at the owner's request; nothing was pushed.

### Phase 4: Plan area (L)

| WP | Role | Editable paths | Depends on | Acceptance |
|---|---|---|---|---|
| 4.1 | Backend domain with Finance | `planning/models.py`, migrations, `planning/services.py`, `queries` (`plan_month`, `goals`) | 2.1, 3.1 | R5 models and services. Results match journeys J1–J5. |
| 4.2 | Backend domain | `sandbox/models.py`, migrations, `sandbox/scenarios/`, `planning/` (cash engine) | 2.1 | R6 registry and archive; fixtures for every payload version. Move the cash engine (`sandbox/cash_flow.py`: `capture_snapshot`, `calculate_cash_flow`, `compare_snapshots`, `plan_start`, `snapshot_start`, `plan_months`, `_owned_sources`) to `planning/`, for example `planning/cash_engine.py`, and replace `_owned_sources` with `queries.sources`. Keep `sandbox/cash_flow.py` as a re-export of the names that `scripts/benchmark_reporting.py` and the R1 snapshot keys use, until the phase-gate benchmark no longer runs on `d46f6bd`. The tests stay in `sandbox/tests/`. |
| 4.3 | Frontend with JavaScript, UX and Charts | `planning/` views, URLs, forms and templates; Plan CSS and JavaScript | 4.1, 4.2 | This month, Edit plan, Next months, Goals, calculators, attention settings and redirects as in [Plan area](plan-area.md). Journeys J1–J8 pass as browser tests. |
| 4.4 | Backend web with Frontend | Transactions review list; Home summary | 2.2, 4.1 | Duplicate and price-increase checks in Transactions; Left to spend and attention summary on Home. |
| 4.5 | Backend web | Old Plan and sandbox views and templates | 4.3 | Old code paths removed; every old route redirects. The GET-write allowlist is empty. |

Gate: Django suite; journeys J1–J8; complete Plan and Home browser specs;
checkpoint C1.

Result on 2026-11-04: gate passed ([review](../reviews/v2-phase4-2026-11-04.md)).
All five packages are integrated. On 2026-11-05 the owner accepted checkpoint C1
with the defaults D4-01 to D4-26 and kept the current synchronization cost as a
recorded deviation from the 10% budget of package 1.1b.

### Phase 5: assistant (L)

| WP | Role | Editable paths | Depends on | Acceptance |
|---|---|---|---|---|
| 5.1 | Security with Backend web | `assistant/` models, migrations `0007`+, settings views, key storage, `accounts` settings link | — | Settings and key storage as specified. The key appears in no output. |
| 5.2 | Integrations | `assistant/providers/` | 5.1 | Gateway and three adapters pass the conformance suite. The Anthropic adapter work loads the `claude-api` skill first. |
| 5.3 | Integrations with Security and Finance | `assistant/tools.py`, orchestrator, prompts v7 | 2.1, 4.1, 5.2 | Read-only tools, write guard, audit records and persona v7. |
| 5.4 | Frontend with JavaScript | `assistant/` views, templates, JavaScript and CSS | 5.3 | Full page, streaming, no-JavaScript path, history, export and entry points. |
| 5.5 | Security with QA | Tests only | 5.1–5.4 | Threat-model regressions pass. |
| 5.6 | Integrations | `.local/` evidence only | 5.5, C2 | One synthetic live probe for each provider; offline-case evaluation in a dated review. |

Gate: conformance suite; security regressions; live probes; checkpoint C2.

### Phase 6: documentation and release preparation (M)

| WP | Role | Editable paths | Acceptance |
|---|---|---|---|
| 6.1 | Documentation with UX | Requirements, interface map, operation catalogue, app guides, frontend guides, Design Lab, static preview | The documentation describes 2.0.0 behavior. `scripts/check_docs.py` passes. |
| 6.2 | Orchestrator | `locale/`, `static/css/app.css` | Brazilian Portuguese catalogue complete; CSS built. |
| 6.3 | QA with Operations and Performance | `.local/` evidence; Docker fixture and upgrade baselines | Complete Django suite with coverage; complete browser catalogue; preview tests; Docker build and upgrade from v1.0.0; benchmark; dated review. |
| 6.4 | Operations | `pyproject.toml`, `uv.lock`, README badges, `CHANGELOG.md` | Version 2.0.0 prepared and `scripts/check_version.py` passes. Publication only after checkpoint C3. |

## Risks

| Risk | Control |
|---|---|
| Financial numbers change without intent | Characterization and equality tests before each caller moves; Finance review of worked examples. |
| Agents edit the same file | Fixed editable paths; the orchestrator owns shared files. |
| Scope growth | Work only inside the confirmed decisions; new ideas go to the 2.x list. |
| Slower pages | Benchmark at each phase against an archive of the phase 0 base, measured in the same session; SQL and write counts first. |
| Provider API changes | Conformance suite with synthetic transcripts; live probes before release. |
| Loss of user data on upgrade | Additive migrations; Docker upgrade test from v1.0.0; backup before upgrade in the release notes. |
| Cost of agent runs | Small briefs; agents read only their scope; the orchestrator reuses audit results. |
| Base is not committed | Checkpoint C0 before phase 0. |
