# Architecture

The current architecture for Tuxedo Finance uses Django's full-stack delivery
model and explicit banking and ledger domain concepts.
This guide describes the checked-in implementation. The current version comes
from [pyproject.toml](../pyproject.toml), and branch changes under Unreleased do
not imply publication.

## Stack

| Layer | Technology |
|---|---|
| Language | Python 3.12 |
| Framework | Django 6 full stack |
| Frontend | Django Template Language + TailwindCSS |
| Database | SQLite |
| Authentication | Native `django.contrib.auth` |
| Dependency management | `uv` |
| Views | Class-based views plus focused function views for imports, exports, and bulk actions |
| Supported runtime | Native `runserver`; Docker with Gunicorn and WhiteNoise |
| Localization | Django gettext (`en`, `pt-br`) |

Public registration is a deployment-level policy, not a separate account model:
`ALLOW_SIGNUPS` is read from the process environment (default `True`). The
accounts signup view enforces it on every request, while public templates merely
mirror the state by showing or hiding signup calls to action. Existing login
flows are independent of this switch.

Docker uses one non-root web container with a local named SQLite volume and
loopback-only port publication by default. Static assets are collected at build
time; migrations run before the single server starts. See [Docker operations](docker.md).

## Domain apps

```text
core/          # settings, root URLs, currency registry and shared formatting
pages/         # public landing page
accounts/      # authentication and presentation preferences
categories/    # income and expense classification
banking/       # banks, accounts, movements, PIX, cards, invoices and loyalty
transactions/  # categorized economic events and recurrence schedules
dashboard/     # ledger, cash-flow, invoice and net-worth read models
investments/   # products, assets, position operations and valuation
planning/      # category budgets, existing-cash goals and local review signals
ingestion/     # explicitly reviewed local statements and guarded import undo
queries/       # typed owner-scoped reads (R2); no models, no writes
sandbox/       # private planning drafts and isolated simulations
demo/          # fictional demonstration profiles (insert_demo); no models
assistant/     # retired schema compatibility only: six models and historical migrations
```

`banking/` owns every settlement instrument and the account ledger. `Bank` is
shared with `investments`.

## Python module ownership

The [operation catalogue](operation-catalog.md) maps user workflows to these
owners. The [development role catalogue](development-agents.md) defines task
delegation and review responsibilities without adding application services.

App packages, model labels and migration paths are stable. Split a Python
module when it contains distinct workflows; cohesive modules do not need a
package solely to reduce line counts.

- `banking.forms` and `banking.views` expose explicit public imports, with
  implementations for accounts/cards, invoices, loyalty, transfers, exchange
  rates and shared form/workspace behavior.
- `investments.forms` and `investments.views` separate portfolio consultation,
  operations, product/asset configuration and local prices. Position replay and
  financial synchronization retain their existing service modules.
- `transactions.views` separates consultation/export from editing and split
  controls. `transactions.schedule` is the pure
  [occurrence engine](apps/transactions.md#occurrence-engine) for schedule
  rules, occurrence windows and statement totals; `banking.card_calendar`
  holds the statement month and due date of credit cards.
  `transactions.projection` adds the synchronization horizon and the
  translated occurrence limit; its middleware handles refused-projection
  recovery.
  `categories.importing` owns bounded CSV parsing and atomic hierarchy
  imports; category views retain HTTP, messages and response handling.
  `categories.hierarchy` reads the category tree for the budget overlap rule.
- `queries.availability` owns the planning availability rules
  (`get_planning_availability`, `reserved_by_source`), and
  `investments.services.set_position_planning` owns the cash-pot participation
  flag. `core.dates.parse_month` parses the `YYYY-MM` month values of invoice,
  planning and simulation forms.
- `demo` owns the `insert_demo` command and its fictional-profile generator
  ([apps/demo.md](apps/demo.md)).
- `assistant.apps.RetiredAssistantConfig` retains the historical `assistant`
  label, six declarative models and six migrations. It has no routes, provider,
  context collector, financial tools or token access. This compatibility bridge
  preserves existing tables and Django user-deletion relationships.

- Each app owns `tests/test_*.py` and the support modules it needs. Test package
  initializers do not reexport test classes. The [test index](../tests/README.md)
  explains discovery, fixture imports and isolated execution.

Public package initializers provide compatibility imports, not proxy globals.
Implementation modules import their direct dependencies; they do not import
their partially initialized package. Existing optional cross-domain imports
remain deferred where required to avoid cycles. See each owning app guide for
the detailed file map.

## Dependency direction

```text
dashboard views ──> transactions synchronization ──> banking models
       │
       └──> queries (FinanceReader) ──> banking / transactions / investments
transactions models ──> banking / categories
investments ──> banking
queries ──> banking / transactions / investments / categories / accounts / planning models (read only)
planning models ──> categories hierarchy
banking views ──> transactions synchronization / queries availability / investments
demo ──> the models and services of every app

Arrows mean "calls or imports", not ownership.
```

- `banking` owns settlement truth and can exist without categorized transactions.
- `transactions` references banking instruments to describe how an economic
  event settles; it does not calculate account balances.
- `investments` reuses `Bank` and `BankAccount` for providers and cash legs, but
  keeps its position ledger independent from `Transaction`.
- `planning` owns limits, earmarks and review decisions, reading existing
  transactions and cash sources without posting financial activity.
- `ingestion` owns statement evidence and import decisions. Only explicit
  confirmation calls canonical transaction, payment or transfer services;
  matching an existing movement does not create a second source.
- The retired `assistant` compatibility app declares historical user-related
  records only. It does not read financial workspaces or call domain services.
- `demo` creates fictional owners through the models and services of the other
  apps. No app imports it.

- `dashboard` query services compose the ledgers without posting records. Its
  views call the read-only `read_ledger_state` and never synchronize or write.
  The app owns no financial model.
- `queries` composes owner-scoped reads from the lower layers
  ([apps/queries.md](apps/queries.md)). It imports no sandbox, dashboard or
  assistant module, and from `planning` only the plan records in
  `planning.models` (`tests/tooling/test_import_layers.py`). It
  does not synchronize; it reads the rows that the triggers keep current.

Imports must avoid a model cycle. Cross-domain optional links that would create
one use string model references or a dedicated service boundary; posting an
event and its movements runs in one database transaction.

### Layer order

The [target layers](v2/architecture.md#target-layers) order the apps from
layer 1 (`core`, `pages`) to layer 7 (`planning`, `sandbox`, `dashboard`,
`demo`, `assistant`). A module imports only from its own layer or a lower
layer. `tests/tooling/test_import_layers.py` enforces this rule (R7) for the
imports at module level and the imports inside functions.

`MODULE_LAYERS` in that test places some modules in another layer than their
app. A placement covers the module and its submodules, and the test then also
checks the imports inside the app for that module.

| Module | Layer | Reason |
|---|---|---|
| `core.context_processors`, `core.dates` | 2 | They apply the currency and date-format preferences of `accounts`. |
| `core.onboarding` | 3 | The first-run setup links check for a bank, a bank account and a category. |
| `planning.models` | 5 | The plan records import only `core` and `categories`; `queries` reads goals, allocations and budgets. |
| `banking.views`, `banking.urls` | 7 | Request handlers. The bank pages show the availability of `queries` and the investment cash pots, and their non-GET requests synchronize the ledger. |
| `investments.views`, `investments.urls` | 7 | Request handlers. The investment pages use the chart and selection helpers of `dashboard`. |

`LAYER_ALLOWLIST` keeps four older violations, each with a reason in the test.
A violation outside it fails, and an entry that no longer occurs fails, so
the list can only get smaller:

- `categories.models` → `planning.services`: `Category.clean` rejects a change
  that would invalidate budgets. Package 4.1 (R5) rewrites the budget overlap
  rule and decides where the check lives.
- `banking.credits` → `transactions.models` and `transactions.services`, and
  `banking.services` → `transactions.models`: banking writes keep the derived
  ledger current in the same atomic write (invoice credits, invoice gross
  amounts, the IOF expense of a redemption). `transactions` imports `banking`,
  so a fix changes the write path.

`tests/tooling/test_docker_context.py` checks that `.dockerignore` allows each
first-party package into the Docker build context.

## Sources of truth

| Question | Source |
|---|---|
| What cash is available? | The applicable dated `BankAccount` opening + signed `BankMovement` amounts effective through the requested date. |
| What was income or expense? | Categorized `Transaction`, with exact `TransactionSplit` allocations when present. |
| What is billed on credit cards? | Derived `CardInvoice` totals; default automatic due-date movements or explicitly confirmed manual `InvoicePayment` rows. |
| What card debt is incurred at a date? | Purchase and realized recurrence sources through that date, including future installments, less effective settlements; excess payment remains card credit. |
| What investment quantity and cost are held? | Dated opening plus chronological `Investment` replay per product/asset; unit disposals remove weighted cost, not signed proceeds. |
| What is a position worth at a date? | Remaining quantity × latest local `PriceObservation` by that date, or disclosed remaining-cost fallback; monetary positions use their balance. |
| What is reserved for a goal? | `GoalAllocation` backed by existing positive account/cash-pot balances; no new financial asset is created. |
| What did an imported statement establish? | Owned `ImportBatch`/`ImportedRow` evidence and explicit source links, not a replacement bank ledger. |
| What do retained assistant rows establish? | Historical local records only. The product assistant is removed; old text is not a current financial source or execution instruction. |
| How many loyalty points exist? | Signed `LoyaltyEntry` rows. |
| What was a transfer or investment worth historically? | Its persisted FX snapshot, including source/target currencies, rate, effective date, and status. |
| What is another amount worth now? | User's `UserPreference.base_currency` plus a current `ExchangeRate`, shown as a labeled current valuation. |

This separation prevents credit purchases from reducing cash before the invoice
is paid and prevents the later invoice debit from counting the same spending a
second time.

## Request-time synchronization

`transactions.services.sync_user_ledger` owns the idempotent projection of
transactions into banking movements and card invoices. Transaction mutations
call it within an atomic save/delete workflow, as do relevant loyalty, credit,
card and import operations. It also records `LedgerSyncState`: the financial
date and horizon of the synchronization.

Every page load that reads derived rows calls
`transactions.services.read_ledger_state` for GET and HEAD (R3 step B): the
bank list and bank detail, the invoice lists, invoice detail, Budgets, Home,
Analytics with its HTMX parts and wealth. It reads one state row and never
writes; for a stale state it also runs the read-only occurrence-limit
preflight. Values that depend on the financial date are calculated on read:
the [invoice state](apps/banking.md#invoice-state) and the forward limit of
forecasts (`transactions.projection.last_forecast_month`), which Budgets, Home
and Analytics apply to the recorded coverage. Only the private cash-plan
captures of the Plan area still write on GET.

These non-GET triggers synchronize instead ([triggers](apps/transactions.md#triggers)):
`post_save` and `post_delete` receivers on the ledger inputs mark the state
stale in the transaction of each change and synchronize after its commit;
sign-in synchronizes a ledger that is not current; and `migrate` synchronizes
the states of other ledger rules. A trigger never raises. Changes that send no
signal need `manage.py reconcile_ledger`. `ensure_ledger_current` treats a
ledger as current when its state is not stale, has the current rules version
and reaches `projection_horizon(today)`. The day of the last synchronization
is not a condition, so a ledger whose inputs do not change is synchronized
once each month. The
[Transactions guide](apps/transactions.md#synchronization-state) lists the
watched models and the limits.

The default projection horizon ends on the last day of the month twelve months
after the synchronization date ([horizon](apps/transactions.md#horizon)). Future-effective
movements may already exist in storage; balance queries filter by effective
date so they do not become realized cash early. Recurrences derive movements
and invoice amounts from their source transaction, without creating additional
`Transaction` rows. Default automatic invoice status is derived from the due
date and the date of the page read, not confirmation from an external bank;
synchronization stores the same value as a cache.
Cards may opt into manual settlement from a due-date boundary; those invoices
have no projected settlement movement and derive status from explicit payments.
Manual mode is sticky per invoice so later settings changes do not erase
confirmed evidence. Payment-bearing invoices survive source/horizon cleanup.

Projection calculates each source's actual monthly window arithmetically,
preserving sparse ancient schedules without traversing empty calendar gaps.
Existing installment cents, billing offsets and effective-date attribution
remain authoritative. Each fixed transaction is limited to 1,200 applicable
monthly occurrences through the requested horizon. Model validation rejects
an excessive schedule, and the service repeats a read-only preflight before
entering its own atomic block and acquiring SQLite's writer. It then reloads
and revalidates source state under the transaction before any projection write,
including legacy IOF backfill. A caller may already own an atomic source
mutation; guard failure rolls that ordinary workflow back.

`transactions.middleware.LedgerProjectionMiddleware` recovers guard failures
through the authorized Transactions list, using a full redirect for HTMX.
Financial GETs run the preflight for a stale ledger, so they cannot present
stale balances after a refused projection. The ordinary list remains available for
source review. Explicit correction or deletion of an excessive source may be
saved individually while other excessive sources remain; a warning explains
that the derived ledger stays unchanged and synchronized financial consultation
remains blocked. The final repair permits full reconciliation. No automated
date change, history alteration or schedule truncation resolves the guard.
The [Transactions guide](apps/transactions.md#recurrence-projection-and-recovery)
owns the limit and recovery workflow.

The projection compares existing movements and invoices to their desired
fields, saving only changed values and deleting only stale derived rows.
Repeated unchanged synchronization retains identifiers and timestamps and
does not repeat unchanged writes. It still reads and folds source history;
this is diff reconciliation, not incremental event processing or a persisted
cache. Atomic workflows and `select_for_update` support row locking where the
database provides it. SQLite serializes writers; neither that call nor fewer
writes makes concurrent SQLite writers independent.

This keeps a local installation synchronized without a scheduler. The daily
state is a record of the last synchronization, not a cache of derived values:
reads still use the stored movements and invoices. As records and recurrence
history grow, measure request latency, query counts, and SQLite write-lock time
before changing the synchronization boundary. No asynchronous worker, cache, or
extra service is required by the current repository structure.

`transactions.projection_plan.build_projection_plan` is the shared pure source
projection used by synchronization and monthly cash-plan capture. It returns
desired effects without writing them; the synchronization caller still owns
preflight and atomic persistence. Cash-plan capture therefore does not require
a prior financial GET or synchronize on a preview POST.

`queries.ledger.DailyBalances` loads owned accounts and cumulative daily
movement totals once for each `FinanceReader`, with manual invoice obligations
keyed by forecast start. Since package 2.2 Home and Analytics create one reader
for each request, so the report windows reuse these totals instead of
repeating balance queries for each month. It is not a persisted cache: create
a new reader after writes and never share it across users or requests.
Package 2.2 deleted the dashboard copy, `dashboard.ledger_read.LedgerReadContext`.

<a id="assistant-and-integration-boundary"></a>

## Removed assistant and integration boundary

The product assistant is removed, including chat UI/routes, provider transport,
OAuth, subscription inference, consultations and financial proposals. The
minimal compatibility app preserves its label, models and migration history;
it exposes no product workflow or activation setting. Existing rows and private
vault files remain untouched, and no external permission is revoked by this
code change. See [retained data](operations.md#assistant-data-and-integrations).

The explicit [Inter bill pilot](open-finance-pilot.md) remains an operator-only
ingestion command outside web routes. Its fixed-origin client and private
artifact store perform no database queries or ledger writes. One-shot hidden
credentials are separate from retained assistant-vault material. The personal
proxy's original bank remains operator-attested. The
[personal Open Finance study](reviews/open-finance-personal-study-2026-10-18.md)
records an unresolved PF/cadence feasibility gate; research does not enable the
paused ingestion interface. The fifteen development-agent profiles are
repository tools, not components of this application runtime.

## Posting workflows

Services, rather than views or templates, own atomic posting:

1. **PIX/debit/account transaction:** validate ownership and currency; save
   the categorized transaction and synchronize its effective-date movement atomically.
2. **Credit transaction:** save the source transaction and synchronize invoice
   totals plus automatic due-date movements where applicable; create no
   purchase-date account debit.
3. **Invoice settlement:** default automatic mode creates one due-date debit.
   Optional manual confirmation atomically saves `InvoicePayment` and its
   actual-date debit, with a unique confirmation UUID preventing repeat posting.
   Partial payment changes settlement evidence, not the source purchase amount.
4. **Own transfer:** create two movements sharing a transfer identifier. The
   movements use kind `TRANSFER`, not income/expense; cross-currency pairs retain both
   native amounts and their persisted FX snapshot when conversion is available.
5. **Investment deposit/withdrawal:** create the `Investment` and its required
   account movement or points-ledger entry atomically. Deposits accept exactly
   one account or loyalty-program source; withdrawals require a destination
   account. Yield remains internal.
6. **Loyalty redemption:** create a `RewardRedemption`, its points debit and the
   target-account reward credit atomically. Account-funded IOF posts immediately;
   credit-card IOF enters the invoice synchronization path.
7. **Statement import:** stage and review bounded local evidence without
   financial mutation; confirm all explicit decisions atomically through these
   same source services and synchronize once. Matching posts nothing. Guarded
   undo deletes only unchanged sources created by that import.
8. **Budget/goal/quote:** save owned limits, reservations or local prices without
   a cash posting. A quote changes valuation evidence; a goal names a portion of
   existing cash. Neither is income or an additional bank movement.

Personal financial entries are editable; audit-grade reversal workflows are out
of scope.

## Multicurrency

`accounts.UserPreference.base_currency` selects the reporting currency for the
authenticated user. The preference is initialized to BRL for new and existing
users and is changed through the authenticated Settings route. Accounts and
events retain native currencies and amounts; changing the preference affects
presentation totals only. Services return native totals plus converted totals
and explicit missing-rate metadata. They never add unlike currencies directly.
Bank transfers and investment operations that require conversion persist an FX
snapshot. Missing rates preserve native data and produce an explicit incomplete
status. Existing transfers and investments are reconstructed only where an
authoritative rate provides evidence; otherwise no rate is invented. Other
financial entities use labeled read-time conversion, at the current or selected
cutoff date, until a future scope extends captured snapshot coverage. Editing
amount, currency, fees, or date refreshes the snapshot; descriptive edits preserve it.

`banking.services.ConversionContext` caches pair/date lookup results within one
owned request, including missing evidence, and rejects reuse for another user.
Dashboard composition and portfolio series can share it. It is not a global
rate cache and cannot replace an operation's captured FX evidence. Dated account,
card and quote valuations request the cutoff rate; cost-based historical
investment components retain their operation evidence. Missing valuation or
performance evidence is carried separately rather than silently summed away.

Report chart islands also reuse a single request-local list of categorized
sources and prefetched splits. Services reject shared lists containing another
user's records. Each island still applies its own month/window filters; this is
read reuse, not an authoritative or persisted financial cache. The
[project health review](reviews/project-health-2026-10-16.md#reproducible-reporting-measurements)
records the measured cost and limits.

New nonzero account and asset openings require dates. Incremental migrations
leave older unknown opening dates null, retaining current holdings with an
explicit incomplete-baseline warning. Replay and derived read models are
editable reconstructions, not immutable statement snapshots; they do not infer
annualized or cash-flow-adjusted returns.

## Routes

The route namespaces remain domain-based:

| Prefix | App | Scope |
|---|---|---|
| `/accounts/` | `accounts` | signup, login, POST logout, and authenticated preferences |
| `/dashboard/` | `dashboard` | operational Home and chart detail reads; dated-wealth interface paused; legacy reports redirect to Analytics |
| `/analytics/` | `dashboard` (namespace `analytics`) | financial and investment analysis using existing read models; not a separate Django app |
| `/transactions/` | `transactions` | categorized event CRUD/search |
| `/categories/` | `categories` | category CRUD |
| `/banking/` | `banking` | banks, accounts, ledger, PIX, cards, invoices, loyalty |
| `/investments/` | `investments` | portfolio, products, assets, operations and local prices; legacy charts redirect to Analytics |
| `/planning/` | `planning` | operational budgets, backed goals, reservations and local signals |
| `/imports/` | `ingestion` | paused CSV/OFX operations; owned posted history remains read-only |
| `/sandbox/` | `sandbox` | authenticated planning workspace and explicit draft persistence |
| `/i18n/setlang/` | Django i18n | persist the selected interface language and redirect back |

All authenticated CBVs constrain root querysets to `request.user`; forms also
scope every foreign-key choice. Ownership is revalidated in posting services,
not assumed from browser options.

`core.features.review_gate` checks paused operation routes on GET and POST;
hiding a navigation link is not the gate. Current default settings keep imports
and the net-worth interface paused, while their financial sources and read
models remain intact. Follow the [roadmap](roadmap.md) and owning app guides
for availability; do not infer it from a model or URL pattern alone.

## Localization request flow

`SessionMiddleware` runs before `LocaleMiddleware`. The locale middleware uses
Django's native language cookie when present, otherwise negotiates the initial
supported language from the browser and falls back to English. It activates the
language before URL resolution and view/template rendering, including HTMX
fragment requests. The URLconf deliberately does not use `i18n_patterns()`, so
all domain URLs remain stable across languages.

Translation concerns stop at fixed interface and system copy. Python uses
`gettext_lazy` for deferred declarations and `gettext` at runtime; templates
use `translate` and `blocktranslate`. The project-level Portuguese catalog is
`locale/pt_BR/LC_MESSAGES/django.po`/`django.mo`. The nine default category
names are resolved once through gettext in the language active when the account
is created, then stored as ordinary user-owned data. Existing and user-entered
categories are never translated automatically. Currency is a separate axis:
parallel `core.formats.en` and
`core.formats.pt_BR` modules both resolve separators from currency metadata.

## Delivery and compatibility

Settings, middleware, authentication, precompiled Tailwind delivery and the
server-rendered request flow remain deliberately small and local-first. The
browser receives a versioned static stylesheet and never compiles utility
classes during navigation.
Public HTML omits authenticated interaction scripts. The response's
`X-Tuxedo-Shell` public/private identity forces a complete authorized GET when
an HTMX navigation crosses the authentication boundary, so the correct head
assets are installed. Asset hashes are computed lazily within the request;
there is no process-persistent hash cache that can hide source changes.
Custom `fetch` clients that receive HTML must send both `X-Tuxedo-Assets` and
`X-Tuxedo-Shell` and honor `HX-Redirect`. HTMX hooks do not attach headers to
those requests. Missing shell identity causes a full navigation and breaks
stable live-filter controls; JSON responses do not use this HTML guard.
Released installations use incremental migrations that preserve their records.
The original pre-release clean reset is historical and does not apply to ordinary
updates. See [release compatibility](data-model.md#release-compatibility).
