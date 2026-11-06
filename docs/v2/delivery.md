# Delivery plan for 2.0.0

**Status:** Phase 0 complete on 2026-11-01 ([review](../reviews/v2-phase0-2026-11-01.md)).
Phase 1 complete on 2026-11-02 ([review](../reviews/v2-phase1-2026-11-02.md)).
Phase 2 complete on 2026-11-02 ([review](../reviews/v2-phase2-2026-11-02.md)).
Phase 3 complete on 2026-11-03 ([review](../reviews/v2-phase3-2026-11-03.md)).
Phase 4 complete on 2026-11-04 ([review](../reviews/v2-phase4-2026-11-04.md)); the owner
accepted checkpoint C1 on 2026-11-05. Phase 5 packages 5.1–5.5 complete on
2026-11-05 ([review](../reviews/v2-phase5-2026-11-05.md)); package 5.6 waits for
checkpoint C2. On 2026-11-06 the first C2 probes found and fixed two defects;
the owner then stopped package 5.6 and moved the rest to the
[package 5.6 backlog](#package-56-backlog) ([review](../reviews/v2-c2-probes-2026-11-06.md)). This plan orders the work of the
[2.0.0 plan](README.md). It authorizes no commit, push, merge, release or
publication. Effort classes
are estimates from the architecture audit: S is up to one week, M is one to
three weeks and L is more than three weeks of one implementer with review.
They depend on the number of changed modules and call sites, data migration and
interface work. There are no dates.

## Method

Since 2026-11-06 the plan follows the single-writer rule of the
[development catalogue](../development-agents.md#assignment-and-coordination):

- The main session is the only writer of code, tests and documentation, in the
  main working tree. Work packages are ordered steps of that session, not
  assignments to agents. No tree copies or patch exchange.
- A helper agent may only consult (search, external documentation, a review of
  a diff) and does not edit files, run the full suites or start servers.
- Each behavior change starts with a test that fails before it. After each
  step, the session runs the affected Django tests and browser specs with
  isolated settings.
- Before the gate, the session checks the change against the role checklists
  for the affected areas: Finance for financial meaning, Security for
  authentication, ownership, keys and external calls, QA for browser and
  native-fallback behavior.
- At the gate, the session runs the complete Django suite with coverage and the
  complete browser catalogue once, reads the result as soon as the run ends,
  repeats the benchmark only when a measured path changes, writes a dated
  review and reports to the owner.
- Prohibitions stay: no Git writes without an explicit owner request, no
  installation database or server, no external network calls except the
  owner-authorized live probes of package 5.6.

History: phases 1 to 4 used one implementation agent for each package and
separate QA, Finance and Security agents. Phase 5 (2026-11-05) dropped the
per-package QA agents for one consolidated pass. The owner stopped
multi-agent implementation on 2026-11-06 because the coordination made each
phase take many hours ([phase 5 review](../reviews/v2-phase5-2026-11-05.md#lessons-for-the-next-phases)).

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

#### Package 5.6 backlog

Stopped by the owner on 2026-11-06 after the first probes
([review](../reviews/v2-c2-probes-2026-11-06.md)). Open items:

| Item | State |
|---|---|
| Live probe: OpenAI API | Not started; needs the owner's key. |
| Live probe: Anthropic API | Not started; needs the owner's key. |
| Live probe: Google Gemini (compatible) | Not started; endpoint already allowlisted in the disposable installation; needs the owner's key. |
| Groq (compatible): complete one tool reply | Blocked by the free-tier limit of 8,000 tokens per minute. Options: a paid tier, a slower evaluation outside the product, or an owner decision on a bounded wait after HTTP 429 (adapters do not retry today). |
| Offline-case evaluation | 12 adapted cases and a script ready in ignored `.local/c2/`; not run. |
| Continuation size | Not measured (assistant design: 192 KiB limit). |
| Number format "3.822" in the English chat | Not verified; check the demo user's number-format preference first. |
| Disposable installation `.local/c2/` | Holds the encrypted Groq key; owner decides on deletion and key revocation. |
| Deployment | `compose.yaml` does not pass the assistant variables (phase 6). |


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
| Work stalls in coordination | One writer since 2026-11-06; agents only consult; the full browser catalogue runs once at the gate and its result is read when it ends. |
| Scope growth | Work only inside the confirmed decisions; new ideas go to the 2.x list. |
| Slower pages | Benchmark at each phase against an archive of the phase 0 base, measured in the same session; SQL and write counts first. |
| Provider API changes | Conformance suite with synthetic transcripts; live probes before release. |
| Loss of user data on upgrade | Additive migrations; Docker upgrade test from v1.0.0; backup before upgrade in the release notes. |
| Cost of agent runs | Small briefs; agents read only their scope; the orchestrator reuses audit results. |
| Base is not committed | Checkpoint C0 before phase 0. |
