# `transactions`

`transactions` records categorized economic events. It no longer owns or
derives the account balance; settlement
is expressed through owned banking accounts, cards, invoices, and movements.

## Responsibilities

- CRUD, search and filtering for `INCOME` and `EXPENSE` events.
- Category assignment and optional exact category allocations for income/expense.
- Amount, event date, recurrence and notes; consolidated reporting uses the
  authenticated user's base currency while native amounts remain unchanged.
- Selection of PIX, debit card, credit card, or direct account as the settlement
  path. Own transfers are recorded separately in Banking.
- Atomic synchronization of derived `BankMovement` and `CardInvoice` rows
  through this app's `sync_user_ledger` service, the
  [synchronization state](#synchronization-state), and the
  [triggers](#triggers) that keep the rows current without page loads.

`INVESTMENT` is removed from `TransactionType`. Investment deposits and
withdrawals belong to the investments workflow and create banking movements
without becoming income or expense.

## Review list

The review list is a **Review** section tab of Transactions at
`/transactions/review/` (decision D4-14). Its code is in `planning/review.py`,
`planning/review_views.py` and `planning/review_forms.py`, so
`transactions.urls` is in layer 7 (`MODULE_LAYERS`).

A *review item* is a pattern in recorded expenses that the owner must check.
It never proves an error. The kinds are:

- `duplicates`: two expenses with the same description, payment instrument,
  currency and amount within the duplicate window (days).
- `subscriptionincrease`: two similar expenses 20 to 45 days apart, the later
  one at least the minimum increase (%) higher.
- `priceincrease`: an amount change of a recurring expense
  (`ScheduleAmount`) at least the minimum increase higher than the amount
  before it. The amount before the first change is `Transaction.amount`.
  A change counts when its month is on or after the first month of the
  date 90 days before today, also when it is a planned change in a later
  month. Example: on 10 November 2026 the window starts on 1 August 2026.
  The item text shows the month name and the numbers in the active
  language; the key does not depend on the language.

The first two kinds copy the rules, evidence lists and texts of the old
`planning.services.local_signals` (removed in package 4.5; stored fixtures in
`planning/tests/data/review_keys.json` keep the comparison). Their keys (`kind:sha256(evidence)`) are
byte-identical, so decisions from the old Alerts page stay valid. The switch
"Possible subscription increases" controls both increase kinds. The list
reads at most 1,000 expenses of the last 90 days and shows at most 100 items.

| Route | Name | Methods |
|---|---|---|
| `review/` | `transactions:review` | GET (live filter: `kind`, `reviewed=1`; `part=count` returns only the open-count badge) |
| `review/decision/` | `transactions:review_decision` | POST (`key`, `action` = `ACK`, `DISMISS` or `REOPEN`, `next`) |
| `review/settings/` | `transactions:review_settings` | GET, POST |

- **Filters:** the check kind is a native segmented radio group, always
  visible, and "Include reviewed items" is a checkbox. Both apply live
  through `static/js/live-filters.js`; Clear has a stable slot; the Filter
  button submits the same GET without JavaScript. An unknown `kind` applies
  no filter.
- **Decisions:** a POST is accepted only for a current item of the owner
  (otherwise 404). It changes only the `SignalDecision` of the key and
  returns to the validated `next` origin.
- **Settings:** the form changes only `duplicates_enabled`, `duplicate_days`,
  `subscriptionincrease_enabled` and `subscription_increase_percent`. Other
  `SignalSettings` fields keep their stored values. A GET creates no row.
- **Transactions list link:** the list header has a **Review transactions**
  link. Its open-count badge loads after the list response from
  `transactions:review` with `?part=count` (HTMX `load` trigger), so the list
  request does not run the review checks. The badge is empty without open
  items. Without JavaScript the link shows no count.
- **Writes:** no GET writes. No review action changes a financial record.

## Module ownership

`models.py` owns transaction validation, calendar attribution and exact category
allocations; `forms.py` owns user-scoped input and split formsets. The `views/`
package separates read-only consultation and CSV export in `consultation.py`
from create/update/delete and split submissions in `editing.py`. Its explicit
public exports keep the existing `transactions.views` imports and URL names.
The month-filter helpers belong to `views.consultation`; tests should import
them there rather than depending on incidental exports. `schedule.py` is the
[occurrence engine](#occurrence-engine): the schedule rules, occurrence
windows and statement totals, without database access. `projection.py` adds
the synchronization horizon, the forward limit of pages and the translated
occurrence limit; `projection_plan.py` builds the ledger targets from engine
occurrences. `services.py` retains the financial ledger synchronization
boundary, the current-state check of the triggers and the read-only check of
page loads. `commitments.py` holds the write services and the read model of
[recurring commitments](#recurring-commitments) (R4).
`ledger_state.py` marks the ledger stale when a ledger input changes and
holds the synchronization triggers, and
`management/commands/reconcile_ledger.py` repairs derived rows after changes
that send no signal. `middleware.py` recovers refused projections through the
authorized transaction list.

## Settlement behavior

### Opening installment purchases

`installment_start` defaults to 1 and identifies the first installment tracked
locally. An existing purchase can therefore retain its original date, full
purchase total and installment count while omitting installments settled before
the local opening import. For example, starting at 9 of 12 projects installments
9–12 only; it never creates the eight earlier invoices or cash debits.
The source amount remains the original total, including original cent rounding.
The remaining opening balance is not presented as a known card debt before its
first tracked reference month.

The optional **Already paying this purchase?** disclosure uses the shared
integer field and appears only for an eligible installment purchase. Server
validation requires `1 <= installment_start <= installments` and rejects a
later start for recurring or non-credit sources. Bound errors stay recoverable
and older POST clients that omit the field preserve an edited record's start.
Monthly filtering, budgets, projections and debt use only tracked installments;
category allocation still replays original capacities for correct cents.

| Path | Transaction classification | Cash effect |
|---|---|---|
| External PIX received | `INCOME` | Immediate account credit. |
| External PIX sent | `EXPENSE` | Immediate account debit. |
| Direct account | `INCOME` or `EXPENSE` | Effective-date movement. |
| Debit card | `EXPENSE` | Effective-date movement. |
| Credit card | `EXPENSE` | Added to `CardInvoice`; no purchase-date account movement. |
| Own-account transfer | Banking transfer | Paired debit/credit movements; excluded from income/expense. |

PIX is therefore a settlement capability, not a transaction type. A PIX to or
from another person remains a normal categorized transaction.

## Form and validation

### Repeated entry, duplication and effect review

**Save and record another** is an explicit create action. It saves once and opens
a fresh form with only compatible owned category, type and payment context.
Title, amount and date are blank; recurrence, installments, allocations and
provenance do not carry over. The validated local `next` origin remains intact.

The deliberate row menu exposes **Duplicate** and **Financial effect**. Duplication
opens a new unsaved source with title, amount, type, category and notes only.
The user must explicitly provide its date and payment instrument. It never
copies invoice payments, import/reward links, derived movements or category
splits. When the original is split, the form states that the copy uses only its
main category. Generated reward expenses cannot be duplicated through this route.

**Review financial effect** is a secondary native submit placed after Save,
Save and record another, Cancel and Add category, so Enter in a field still
saves. With JavaScript, `static/js/effect-preview.js` shows the effect
automatically for credit-card purchases, installment plans and monthly
recurrences, whose billed month, due date or repetition is not visible from the
fields. It posts the bound form with `X-Effect-Preview: 1` after 450 ms of
editing; the server validates it and returns only the effect section. This
header never reaches the save path, including with Save and record another or
Add category. Incomplete input shows a neutral prompt instead of errors.
Account and PIX entries keep the static explanation. It uses the normal bound form and split validation but
does not save or synchronize the ledger. The explanation distinguishes account
cash from credit-card spending and later settlement, and identifies recurrence
and installment scope. For an opening installment purchase, the displayed
reference month and due date begin at the first locally tracked installment,
while the purchase date stays original. Save validates again. The bound preview retains the
unsaved-operation departure warning. After save, one success message carries
the effect link (no second notice per entry), and the row menu also opens the
owner-scoped GET `/transactions/<id>/effect/`; this reconstructs the
current saved source and is not a historical audit snapshot or bank confirmation.

Shared error summaries link to native field anchors; JavaScript focuses the
corresponding enhanced picker and opens containing disclosures. The create
screen and Home show only missing bank/account/category setup steps. Those
links do not create example records. Browser and no-JavaScript regressions live
in `tests/e2e/transactions/recording-flow.spec.js`; financial isolation lives in
`transactions/tests/test_recording_flow.py`.

### Entry and settlement fields

The default form captures title, positive amount, type, category, event date and
payment channel. It progressively reveals only the matching settlement fields:

| Channel | Available fields | Server rule |
|---|---|---|
| Bank account | Owned bank account | Valid for income and expense. |
| PIX | PIX-enabled owned bank account | Valid for income and expense. |
| Debit card | Owned debit card and its account context | Expense only. |
| Credit card | Owned credit card, installments and bill choice | Expense only. |

Changing channel clears controls that no longer apply in the enhanced browser
experience. The no-JavaScript fallback keeps the normal selects available, and
the server rejects incompatible direct submissions. Recurrence and notes are
kept under optional advanced options. Category selection is enhanced as an
accessible, accent-insensitive search over the category and parent name; it
immediately excludes categories explicitly classified for the other transaction
type. Reaching a record search with Tab or opening its results scrolls just enough
to show the input and list below the sticky header, while preserving keyboard
focus. This also applies to the credit-card selector revealed by the payment
channel. Its native select remains the no-JavaScript fallback. Unclassified legacy
categories intentionally remain available for both types. Choices are limited to
the user's banks, accounts, cards and categories. Validation enforces:

- category required for every transaction;
- an income-only or expense-only category can only classify its matching type;
- PIX only on an account with `pix_enabled=True`;
- owned instruments that match the selected settlement path;
- installments only for credit cards and assigned across invoices without
  creating account movements for individual installments.

Positive reward-redemption IOF appears as a generated expense in its funding
currency, with a unique `reward_redemption` link. Transaction lists mark it as
**Managed by reward redemption** and link to bank redemption history. Direct
edit/delete routes and admin actions reject that expense; its inline source form
reconciles the charge and invoice. Generated titles display and search in the
active language, including migrated sources. Billed-month filters, CSV and
instrument/category reports include the expense normally. Account IOF retains
its original redemption movement; card IOF joins the aggregate invoice once.

Synchronization and the monthly scenario use the pure
`transactions.projection_plan.build_projection_plan` to derive the same
occurrence and settlement plan. Building this plan does not write records.
Synchronization retains the atomic/preflight write boundary; simulations do
not call it.

Synchronization derives recurrence and installment amounts from the original
transaction without inserting recurrence or installment `Transaction` rows.
An older positive IOF source missing its expense is materialized once before
synchronization; the migration already backfills existing redemptions. It creates or updates
movements and invoices through a projection horizon, normally the last day of
the month twelve months after the synchronization date
([horizon](#horizon)). Future-effective rows may exist in the database, but balance
queries exclude them until their effective date. See
[request-time synchronization](../architecture.md#request-time-synchronization).

Reconciliation compares projected values to existing rows and saves only actual
changes. Unchanged rows retain their identifiers and timestamps; source keys
prevent duplicate movements. Manual invoice payments are confirmed evidence,
not disposable projections, and remain protected when a source or forecast
horizon changes. Atomic synchronization still uses SQLite's serialized writer
behavior; skipping unchanged writes does not provide concurrent row locks.

The automatic settlement movement of an invoice is stored without a
description. Pages show its label in the active language
([movement labels](banking.md#movement-labels)), so a synchronization in
another language does not rewrite it.

## Synchronization state

`LedgerSyncState` has one row for each user. `synced_on` is the financial date
of the last synchronization as of that date, and `horizon_end` is the last date
that it projected. `rules_version` is the `LEDGER_RULES_VERSION` of the code
that synchronized. `sync_user_ledger` writes the row as its last step, inside
its atomic block and after the derived rows:

- A synchronization as of today (`core.clock.today()`) sets `synced_on` to
  today.
- A synchronization as of another date, for example demo seeding with
  `--as-of`, sets `synced_on` to null. The next [trigger](#triggers) then
  synchronizes as of today.
- The row is written only when its values change, so a repeated synchronization
  still issues no write.

A missing row, or a null `synced_on`, means that the ledger is stale. Deleting
a user deletes its row.

**Rules version.** `transactions.services.LEDGER_RULES_VERSION` is an integer.
Increase it in a change that makes synchronization derive other rows from
unchanged inputs, for example a new due-date, settlement or label rule. The
characterization snapshot
(`transactions/tests/test_schedule_characterization.py`) shows such a change
as a difference in the derived rows. After the deployment, each state recorded
by other rules is outdated: `migrate` synchronizes each such user once
([triggers](#triggers)). Version 2 (release 2.0.0) ends the
[horizon](#horizon) on the last day of its month.

### Horizon

`projection_horizon(reference, months=12)` returns the last day of the month
`months` after the month of `reference`. For example, 2026-11-02 gives
2027-11-30, and 2026-01-31 with one month gives 2026-02-28. Synchronization
projects through this date and the [occurrence limit](#recurrence-projection-and-recovery)
counts through it. Card statements are in the window through the horizon
month, so a month-end horizon changes only the non-card occurrences of that
month. The horizon changes once each month, not each day.

Pages forecast at most through the current month plus eleven months. They read
stored rows, so a month also needs complete rows: its last day must be on or
before the recorded `horizon_end`. `last_forecast_month(covered_through, today)`
returns the earlier of these two months; `covered_through` comes from
`read_ledger_state` (see [page loads](#page-loads)). A user who saves a change
or signs in at least once a month always has the full window. Budgets
([planning](planning.md#daily-monthly-workspace)), Home and Analytics
([dashboard](dashboard.md#reports)) apply this limit.

### Page loads

Every page that reads derived rows calls
`transactions.services.read_ledger_state(user)` for GET and HEAD: the bank
list and bank detail, both invoice lists, invoice detail, Budgets, Home,
Analytics with its HTMX parts and wealth. It reads the state with one SELECT
and never writes. It returns a `LedgerReadState`:

- `covered_through` is the recorded `horizon_end` when the state has the
  current `LEDGER_RULES_VERSION`, otherwise None (no known limit);
- `stale` is true when the state row is missing, `synced_on` is null or
  `rules_version` is not current.

When the state is stale, the function also runs the read-only occurrence-limit
check of `sync_user_ledger`. A source that the next synchronization would
refuse raises `ProjectionLimitExceeded`, and the page redirects to the
[recovery list](#recurrence-projection-and-recovery). A stale ledger is not
synchronized by a page load: the page shows the stored rows, and the
[triggers](#triggers) synchronize. The invoice status and outstanding amounts
that depend on the date are calculated when the page is read
([invoice state](banking.md#invoice-state)), so a later day needs no write.

Other request methods of these views, for example the payment POST of invoice
detail and the POST of Budgets or wealth, keep the full synchronization. Write
views keep their explicit `sync_user_ledger` calls. The
[GET-write audit](../../core/tests/test_get_writes.py) checks GET and HEAD
after an ORM change, and GET on a later day in a later month and with outdated
rules: no page load writes (package 4.5 removed the last exception, the
private cash-plan captures).

### Triggers

`transactions.ledger_state` synchronizes the ledger at these events. The
commit and sign-in triggers call `transactions.services.ensure_ledger_current(user)`.
It reads the state with one SELECT and calls `sync_user_ledger(user)` only
when one of these is true:

- the state row is missing;
- `synced_on` is null (the ledger is stale);
- `rules_version` is not the current `LEDGER_RULES_VERSION`;
- `horizon_end` is before `projection_horizon(today)`.

The day of `synced_on` is not a condition. No stored value that a page reads
depends on it, and the horizon ends on a month end, so a ledger whose inputs do
not change needs one synchronization each month, at the first write or sign-in
of that month. The `migrate` trigger calls `sync_user_ledger`, because a state
with another rules version is never current.

- **After the commit of a ledger-input change.** The receivers of
  [invalidation](#invalidation) register `synchronize_after_commit` with
  `transaction.on_commit(..., robust=True)`. When a view synchronized
  explicitly, the callback finds the ledger current and costs one SELECT. A
  shell, script or admin save is synchronized this way. In autocommit mode,
  for example a script without `transaction.atomic`, Django runs the callback
  at once, so each watched save synchronizes. `TestCase` does not run
  on-commit callbacks; tests synchronize their fixtures explicitly or use
  `captureOnCommitCallbacks(execute=True)`.
- **At sign-in** (`user_logged_in`). Django sessions last two weeks by
  default (`SESSION_COOKIE_AGE`), so each active user signs in at least that
  often. `Client.force_login` in tests sends this signal too.
- **After `migrate`** (`post_migrate`). The receiver calls `sync_user_ledger`,
  in user order, for each user whose state has another `rules_version`, older
  or newer.
  A missing state is not selected; the first write or sign-in synchronizes
  it. The receiver does nothing for `flush` (no migration plan), for another
  database, before the state table exists and while migrations remain
  unapplied. With verbosity 1 or more, `migrate` shows one line with counts.

A trigger never raises, because the change, the sign-in or the migration has
already succeeded. When the occurrence limit refuses the synchronization, the
trigger marks the ledger stale, so page loads redirect to recovery. The log
shows only error codes (`transactions.ledger_state.error_code`) and, for
`migrate`, usernames; never amounts or titles. A save whose `update_fields`
contain only fields that synchronization does not read, for example the
planning toggle of an account, neither marks nor synchronizes
(`UNREAD_UPDATE_FIELDS`).

### Invalidation

Because page loads do not repair the ledger, each saved or deleted row of a
ledger input must make the ledger stale and synchronize it.
`transactions.ledger_state` connects `post_save` and `post_delete` receivers
in `TransactionsConfig.ready()`. Each receiver calls
`mark_ledger_stale(instance.user_id)`. This is one UPDATE that sets `synced_on`
to null. It runs in the database transaction of the change, so a rolled-back
change leaves the state as it was. The receiver then registers the on-commit
[trigger](#triggers).

| Watched model | What synchronization reads |
|---|---|
| `Transaction` | Owner, title (the description of its movements), amount, type, payment channel and instrument, date, recurrence fields, installments, `installment_start`, bill choice, the reward-redemption link, `requires_confirmation` and `confirmation_start`. |
| `ScheduleAmount` | Transaction, effective month and amount: the amount changes of a recurring source (R4). |
| `OccurrenceOverride` | Transaction, month, status, amount and date: the skipped, adjusted and confirmed months of a recurring source (R4). |
| `CreditCard` | Account, closing day, due day and `manual_settlement_from`. The card name appears only in the displayed invoice label. |
| `DebitCard` | Account. |
| `BankAccount` | The identity of the settlement account. The opening date and the owner validate an IOF expense that synchronization backfills. Other fields do not change derived rows; the receiver marks the ledger stale as a precaution. |
| `CardInvoiceCredit` | Card, amount, date and reference month. |
| `LoyaltyEntry` | Kind, funding credit card, cash amount and date of points purchases. |
| `RewardRedemption` | IOF amount, IOF account or card, date and notes, for the IOF expense that synchronization backfills. |
| `InvoicePayment` | Invoice, amount and date. They set the status of manual invoices and keep invoices that have payments. |

`BankMovement` and `CardInvoice` are not watched, because synchronization
writes them. Other services also write movements: transfers, rewards, points
purchases, investments and confirmed payments. Synchronization does not read
those movements. The payment services also refresh the status of a manual
invoice; they save an `InvoicePayment` first, and that save marks the ledger
stale.

Limits:

- Queryset `update()`, `bulk_create()`, `bulk_update()`, raw SQL, historical
  models in data migrations and direct database edits send no signal. Product
  code does not write a watched model in these ways. After such a change, run
  [`reconcile_ledger`](../operations.md#repair-derived-ledger-rows).
- A receiver marks the owner of the changed row. A legacy row that refers to
  an instrument of another user does not mark that user.
- A new model that synchronization reads must be added to `WATCHED_MODELS`,
  with a save and a delete case in `LedgerSyncStateFixture.changes()`
  (`transactions/tests/ledger_fixtures.py`). The test compares only its own
  list of cases with `WATCHED_MODELS`; it cannot find an input model that
  neither lists.
- The marks are conservative: a change that does not alter derived rows, such
  as a renamed account, also causes one synchronization after its commit.
- SQLite's `IMMEDIATE` transaction serializes the synchronization and the
  state write. Other databases are not supported.

### Repair command

`python manage.py reconcile_ledger` synchronizes every user as of today and
records the state. `--user USERNAME` selects one user; repeat it for more
users. An unknown username stops the command before any synchronization. A
failed user does not stop the command: the command reports the username and an
error code, continues with the next user and exits with a non-zero status. The
output contains only counts, usernames and error codes, never amounts or
titles. See [operations](../operations.md#repair-derived-ledger-rows).

## Occurrence engine

`transactions/schedule.py` is the one implementation of the schedule rules
([R1](../v2/architecture.md#r1-one-occurrence-engine)). These terms apply:

- A **source** is a recorded event with a schedule: a single event, a fixed
  (recurring) schedule or an installment plan. The engine reads it as a frozen
  `ScheduleSource`. `Transaction.schedule_source()` builds one from a
  transaction, and `projection_plan.loyalty_purchase_source(entry)` builds one
  from a points purchase that a credit card paid.
- An **occurrence** is one dated amount of a source in one month, a frozen
  `Occurrence`.
- An **offset** counts months from the first month of a schedule. Offset 0 is
  the statement month of the source date for a credit card, and the month of
  the date otherwise.

The module imports only the standard library and `banking.card_calendar`. It
reads no model, database, setting, translation or clock, so callers supply the
horizon or the months. Its unit tests (`transactions/tests/test_schedule.py`)
run without a database.

**Functions.** `expand(sources, window, overrides=())` returns the
occurrences in a deterministic order: sources in the given order, then months.
A month without an amount has no occurrence. `allocations=True` adds the
category allocations; the sources then need their split rows
(`schedule_source(splits=True)`). `include_skipped=True` also returns each
skipped month with status `SKIPPED` and its scheduled values; only the monthly
schedule read model uses it. The R4 rows of a source are fields of
`ScheduleSource` ([recurring commitments](#recurring-commitments)); the
`overrides` argument stays reserved and must be empty.
`statement_totals(occurrences)` adds the credit-card occurrences into gross
statement totals by card and reference month; each total starts at `0.00`.
Skipped occurrences are not added. `amount_steps(source)` returns the
scheduled amount steps, `((first month, amount), (month, amount), ...)`, and
`scheduled_amount(source, month)` the step amount of one month.
`occurrence_window(source, horizon)` returns the first month and the count that
the 1,200 limit applies to.

**Windows.** `Window.through(horizon)` is the synchronization window: the
occurrence window of each source through the horizon. A credit-card occurrence
is in it when its statement month is not after the horizon month, also when the
statement is due later. A fixed occurrence without a card is in it when its
cash date is on or before the horizon. A source without recurrence and without
a card has one occurrence in it, on its date, when that date is on or before
the horizon; see the limit for legacy installment rows.
`Window.months(first, last)` contains the occurrences whose reference month is
from the month of `first` through the month of `last`; the transaction list
and its CSV export read one month.

**Occurrence fields.**

| Field | Value |
|---|---|
| `key` | `transaction:{id}:{YYYY-MM}` with the reference month, so movement source keys do not change. None for an unsaved source. A points purchase has `loyalty_purchase:{id}:{YYYY-MM}`. |
| `reference_month` | The first day of the month that receives the amount: the statement month for a credit card, the occurrence month otherwise. |
| `amount` | The amount of that month, never zero. A single or fixed source has its stored amount. An installment is the total divided by the count, rounded down to the cent; the first installment receives the rounding remainder. Each value equals `amount_for_month` for that month, also in its number of decimal places, as `str()` shows it. |
| `economic_date` | The source date for a single source and for installments. For a fixed source, the source day in its event month (the reference month minus the billing offset), clamped to the month length. |
| `cash_date` | For a credit card, the due date of the statement, or None when that date is after 31 December 9999 (see the limits). For a fixed source without a card, the source day in the reference month, clamped. Otherwise the source date. |
| `allocations` | `(category_id, amount)` pairs that add up to the amount, or None. Installments replay the earlier installments against the remaining split capacities. A legacy fixed row with installments is the exception; see the limits. |
| `installment` | `(number, count)` for an installment plan: a source that is not fixed and has more than one installment. Numbering keeps `installment_start`. None for other sources. |
| `status` | `SCHEDULED`, or for a [recurring commitment](#recurring-commitments) `ADJUSTED`, `EXPECTED`, `CONFIRMED` or `SKIPPED`. The key and the reference month never change with the status. |

**Callers.** Synchronization (`build_projection_plan`) gets the movement
targets and all gross statement totals from the engine, also for a stored
statement with confirmed payments outside the horizon. It never posts an
`EXPECTED` occurrence: the plan returns it in `expected_occurrences`, which
synchronization ignores and cash capture shows. Points purchases are
engine sources for this reason. Invoice credits are not occurrences: the plan
builder subtracts them from the gross totals. The effect preview, the billed
month filter of the list and the CSV export also use the engine. The readers
of Home and Analytics ([dashboard](dashboard.md#occurrence-readers)), budget
progress ([planning](planning.md)), the commitment snapshot and the incurred
card statements of cash capture ([sandbox](sandbox.md)) read amounts, dates
and allocations from `expand`. The schedule helpers of `Transaction`
(`amount_for_month`, `billed_month`, `category_allocations_for_month` and the
others) and the calendar methods of `CreditCard` are thin wrappers over the
same rule functions. Each one calculates one month directly, without a visit
to the earlier months. The exception is `category_allocations_for_month`: for
a split installment plan it replays the split of each earlier installment, so
its cost grows with the installment number, to at most 47 earlier
installments; for a legacy fixed row with installments it replays once per
month of the offset. The wrappers stay for the banking views, for invoice
credits, points purchases and legacy IOF rows, which are not transaction
sources, and for card-debt due dates.

**Limits.**

- Dates end on 31 December 9999 (`date.max`). A credit-card purchase with a
  statement month after December 9999 raises `ValueError`, as before the
  engine. When a card is due in the month after the statement month, its
  December 9999 statement is due after `date.max`: `CreditCard.due_date_for`
  raises `ValueError`, and the engine gives that occurrence no cash date. The
  list and the CSV export can read that month, as before the engine. The
  effect preview of a purchase in that statement shows no due date; before the
  engine it returned an error.
- Model validation allows installments only on a credit card. For a legacy row
  with installments on an account, readers see each installment in its month
  with the source date as cash date, and synchronization posts only the first
  installment, as before the engine.
- Model validation also rejects a fixed source with more than one installment.
  For such a legacy row, the amounts follow the fixed rule, the economic date
  is the source date and split allocations replay the installment split, as
  the readers did before the engine. The pairs then add up to the installment
  amount, or to 0.00 after the split capacities are used up, not to the
  occurrence amount. Its occurrences have no installment number.
- `CardInvoice.clean` requires the first day of a month as reference month. A
  legacy stored invoice can have another day. When it has confirmed payments
  and no computed statement, its gross total keeps the rule from before the
  engine: transactions count by month, and points purchases do not count,
  because that rule compared the exact date.
- A points purchase source has an empty currency unless the caller gives the
  currency of the funding card account. Synchronization does not load that
  account, because statement totals do not need it.
- Some inputs give other results than before the engine. The database
  constraints and the current callers exclude these inputs: an unsaved source
  without a card has the movement key None in the plan builder, a points
  purchase with a zero cash amount adds no statement, and a credit-card
  transaction without a card shows no due date in the effect preview instead
  of an error.

## Recurring commitments

R4 ([architecture](../v2/architecture.md#r4-recurring-commitments)) adds
amount changes, month overrides and confirmation to a *commitment source*: a
fixed transaction with one installment. The engine ignores the rows of an
installment plan and of a legacy fixed row with installments, and the services
reject those sources. The *month* of a row is the reference month of the
occurrence key `transaction:{id}:{YYYY-MM}`: the statement month for a credit
card, the occurrence month otherwise.

**Data.** Migration `0006_recurring_commitments` is additive.

| Model or field | Meaning |
|---|---|
| `ScheduleAmount(user, transaction, effective_month, amount)` | The amount from `effective_month` until the next row. `Transaction.amount` applies before the first row. One row for each month; the amount is positive. |
| `OccurrenceOverride(user, transaction, month, status, amount, date)` | One row for each month. `SKIPPED` removes the month and has no amount or date. `ADJUSTED` replaces the amount or the date (at least one of them); the date stays in the month. `CONFIRMED` records the actual amount and date of a month of a source that requires confirmation; the date can be in a later month, not after today. A card source has no date: its statement and due date do not move. |
| `Transaction.requires_confirmation`, `confirmation_start` | Each month from `confirmation_start` (the first day of a month) is `EXPECTED` until a `CONFIRMED` override exists. Only commitment sources paid from an account, by PIX or by debit card can require it; card statements have their own manual settlement. The months before the start month keep their status, so turning confirmation on does not make past months expected. |

The database checks the constraints (unique months, positive amounts, valid
statuses, SKIPPED without values, ADJUSTED with a value, a start month for
confirmation and its scope). The first day of a month is checked only in
`clean()` and in the services: on SQLite such a check needs a Python function
outside Django connections, the precedent of `CardInvoice.reference_month`.
`clean()` also checks the owner, the source, that the month has an occurrence
without its own override, that an amount change is after the first month, not
after the end of the schedule and differs from the amount in effect, and the
date rules above, including the account opening date. The `user` field
repeats the owner of the transaction, so the ledger-input receivers and the
owner checks can read it. Rows follow their transaction and owner on delete
(CASCADE). A source that stops being fixed or ends earlier keeps its rows; the
engine ignores rows outside the active schedule, and they apply again when the
schedule returns. The admin shows both models read-only.

**Engine rules.** `expand` takes the existing loop (the fast path) for every
source without rows and confirmation, so results without R4 rows do not
change. A commitment source with rows takes `_expand_commitments`. For each
occurrence of reference month `r`:

1. The scheduled amount is the last amount step at or before `r`, or the
   source amount before the first step.
2. A `SKIPPED` override removes the occurrence. `ADJUSTED` and `CONFIRMED`
   replace the amount when it is set, and without a card set the economic and
   the cash date to the override date.
3. The status is `CONFIRMED` with a confirmation, otherwise `EXPECTED` when the
   source requires confirmation from a month at or before `r` (never for a
   card), otherwise `ADJUSTED` with an adjustment, otherwise `SCHEDULED`.
   An adjusted month of a source that requires confirmation is `EXPECTED`
   with the adjusted values.
4. Category allocations split the final amount in proportion with
   `split_amount`, the fixed-source rule.
5. In `Window.through(horizon)`, an occurrence without a card is included when
   its final cash date is on or before the horizon.

The key and the reference month never change, so a confirmation dated in a
later month keeps the month in its own month for keys, the list filter and
the statement basis; only the cash date moves. The 1,200 occurrence limit
still counts the schedule window, so a skip does not raise it.
`LEDGER_RULES_VERSION` stays 2: unchanged inputs give unchanged rows.

**Effects.**

- Synchronization posts movements with the final amounts and dates. A skipped
  month has no movement. An `EXPECTED` occurrence is never posted, whatever
  its date; a movement of a month that becomes expected or skipped is deleted
  as a stale movement. A `CONFIRMED` month is posted on its confirmed date.
- Card statements add the final amounts and drop skipped months. A change of a
  card month changes the gross total of its statement at the next
  synchronization, also for a statement already due: its automatic settlement
  changes, as for an edit of a past card purchase.
- Readers count an expected occurrence as described in
  [expected occurrences](queries.md#expected-occurrences): never in recorded
  cash, in projected balances from `max(today, cash_date)`, in full-month
  flows as scheduled and never as realized. Budget progress counts it as
  forecast, not as actual. The cash-shortage signal of planning counts it on
  its cash date, not before the cutoff. Cash capture shows it as an event
  with `evidence_kind` `expected`; a cash date on or before the cutoff
  belongs to the first planned month without a day.

**Row loading.** `Transaction.objects.with_schedule_flags()` annotates one
integer, `schedule_row_flags`, in the same SELECT: bit `AMOUNT_ROWS_FLAG` (1)
when the transaction has amount changes and bit `OVERRIDE_ROWS_FLAG` (2) when
it has month overrides. Two `Exists` probes calculate the bits, and only for a
commitment source. `attach_schedule_rows(items, *, user_id=None, error=None)`
then loads the rows of the flagged items with at most two queries (none when
no item is flagged) and checks that each row has the owner of its transaction
and `user_id`. `Transaction.schedule_source()` reads the attached rows. Without
attached rows, a saved commitment source loads its rows with up to two
queries, once for each instance, so single-object pages stay correct. This
fallback also refuses a row of another owner with a `ValidationError`. These
callers attach rows: synchronization, `OwnedSources.transactions`, cash
capture, the commitment snapshot, budget progress, the billed-month list
filter and the CSV export, the invoice gross amount and the invoice detail.
The month helpers (`amount_for_month`, `amount_through_month`,
`category_allocations_for_month`) keep their arithmetic for a source without
rows and read the engine otherwise.

**Services** (`transactions/commitments.py`). Each write runs in one atomic
block, locks the source, checks the owner and the source, validates with
`full_clean` and calls `sync_user_ledger(user)` unless `synchronize=False`.
A `ValidationError` has the keys `month`, `amount`, `date` or `__all__`. A
`ProjectionLimitExceeded` rolls the write back and propagates.

| Service | Effect |
|---|---|
| `change_amount_from(item, month, amount, *, user, synchronize=True)` | Creates or updates the `ScheduleAmount` of `month`. |
| `remove_amount_change(item, effective_month, *, user, synchronize=True)` | Deletes it. |
| `skip_occurrence(item, month, *, user, synchronize=True)` | Stores a `SKIPPED` override; it replaces another override of the month. |
| `adjust_occurrence(item, month, *, user, amount=None, date=None, synchronize=True)` | Stores an `ADJUSTED` override. A value equal to the scheduled value is not stored; nothing else to change is an error. |
| `confirm_occurrence(item, month, *, user, amount=None, date=None, today=None, synchronize=True)` | Stores a `CONFIRMED` override. The defaults are the amount of the occurrence and the earlier of its cash date and today. |
| `restore_occurrence(item, month, *, user, synchronize=True)` | Deletes the override: the month has its scheduled values again. |
| `set_confirmation(item, enabled, start_month, *, user, synchronize=True)` | Turns confirmation on from `start_month`, or off (the start month is cleared; confirmed months keep their values). |
| `default_change_month(item, today)` | The month of the next occurrence with a cash or due date on or after `today`, at least the month after the first month. |
| `schedule_months(item, first, last, *, today)` | The `MonthRow` read model of the monthly schedule page; it never writes. |

<a id="recurring-commitments-interface"></a>

### Interface (package 3.2)

`transactions/views/commitments.py` serves the monthly schedule of a
commitment source; `transactions/commitment_forms.py` parses its input. The
views contain no schedule rule: they read `schedule_months` and call the
services above. Every route needs the owner and a fixed source with one
installment that no reward redemption manages; other sources and other owners
get 404. A `<month>` path segment is `YYYY-MM` (the `month` converter of
`transactions/urls.py`, `core.dates.parse_month`) and names the reference
month, the statement month for a card.

| Route | Methods | Purpose |
|---|---|---|
| `transactions:schedule` `/<pk>/schedule/?from=YYYY-MM` | GET, HEAD | The schedule page. A window of 15 months (3 past months, the current month, 11 later months), clipped to the schedule; previous and next move by one window. A schedule without an end stops the next link 60 months after the current month. |
| `transactions:schedule_amount` `/<pk>/schedule/amount/?month=` | GET, POST | Change amount from month. Defaults: `default_change_month` (or `?month=`) and the amount in effect in that month. |
| `transactions:schedule_amount_remove` `/<pk>/schedule/amount/<month>/remove/` | POST | Remove an amount change. |
| `transactions:occurrence_skip` `/<pk>/schedule/<month>/skip/` | GET, POST | Skip confirmation page and write. |
| `transactions:occurrence_adjust` `/<pk>/schedule/<month>/adjust/` | GET, POST | Amount and date of one month. A card month has no date field. |
| `transactions:occurrence_confirm` `/<pk>/schedule/<month>/confirm/` | GET, POST | Actual amount and payment date. Defaults: the expected amount and the earlier of the cash date and today. |
| `transactions:occurrence_restore` `/<pk>/schedule/<month>/restore/` | POST | Undo month change. |

- A month without an occurrence gives 404, also for a crafted POST. The GET
  pages give 404 when the month does not allow the action (`can_skip`,
  `can_adjust`, a source without confirmation); a POST always reaches the
  service, which explains a refusal on the form. The exception is an
  adjustment POST for a skipped month: the view refuses it on the form,
  because the service would replace the skip. Undo month change restores a
  skipped month.
- GET and HEAD never write and never synchronize. Each write service
  synchronizes the ledger; a `ProjectionLimitExceeded` shows on the form.
- Each action page keeps its explicit origin (`next`), normally the schedule
  page with its own origin and window. Success returns there with the anchor
  `#month-YYYY-MM` and one message; Cancel returns without the anchor.
- Status labels use the context `occurrence status`: Scheduled, Adjusted,
  Skipped, Expected, Waiting for confirmation (an expected month whose cash
  date is before today) and Confirmed. The row menu shows only the actions
  that the `MonthRow` flags allow. An awaiting month also has a visible
  Confirm link.
- A card month whose statement is already due shows that its recorded
  settlement changes too (adjust, skip and amount pages).

Other screens:

- **Transaction list.** A recurring source has Monthly schedule in its row
  menu. Its amount is the amount in effect this month, with "from Mon YYYY"
  when an amount change gives another amount. The list query has the
  `with_schedule_flags` annotation, so rows load only for sources that have
  them. A read-only notice counts the months that wait for confirmation
  (`MonthRow.awaiting` of `schedule_months`, the same months as
  `FinanceReader.expected()` with `awaiting`) and links each source to its
  first awaiting month. The link sets `?from=` to that month, so that the
  window contains its `#month-YYYY-MM` anchor also when the month is before
  the default window. The view does not import `queries`, which is a higher
  layer.
- **Financial effect.** A Monthly schedule link, and lines that name the amount
  changes and the confirmation setting.
- **Edit form.** Ask me to confirm each month and Confirm from (default: the
  current month, or the first month of a later schedule), hidden for a credit
  card and for a source that does not repeat monthly. The server rejects the
  setting for a card. The Apply the new amount choice applies A9; see the
  [forms guide](../frontend/forms.md#amount-scope-fieldset). A note appears
  when the source has schedule rows, because they apply only while it repeats
  monthly with one installment. With From month, the effect preview and
  Review financial effect show the values that Save records: the stored
  amount, and the pending change among the amount changes.
- **Balance check adjustment (R8).** The confirmation page lists the expected
  occurrences of the account with a cash date on or before the check date
  (`reader.expected(as_of=check date)`): an adjustment recorded before their
  confirmation would count them twice. Each link sets `?from=` to the month
  of the occurrence, as the list notice does.

Tests: `transactions/tests/test_commitment_views.py`,
`banking/tests/test_checkpoint_expected_warning.py`, the GET-write audit and
`tests/e2e/transactions/recurring-commitments.spec.js`.

## Recurrence projection and recovery

The [occurrence engine](#occurrence-engine) calculates each source's first
applicable month and occurrence count arithmetically, then visits only that
source's actual schedule. It does
not scan empty calendar gaps between an old transaction and the projection
horizon. One-off purchases and installments retain their bounded source
windows. Ended fixed schedules remain valid even when their dates are ancient;
their actual occurrence count controls validation. Credit-card billing offsets
also shift the final billed month of an ended schedule. Projection preserves
installment cents, effective dates and confirmed invoice payments.

A fixed transaction may project at most **1,200 monthly occurrences** through
the synchronization [horizon](#horizon). Exactly
1,200 is accepted; 1,201 is rejected. This is a per-source bound on applicable
effective or billed occurrences, not a minimum start date, an aggregate limit
for the user, or permission to truncate a longer schedule. Model validation
attaches the error to the event date, and synchronization also guards legacy
or direct-ORM sources. See the
[synchronization boundary](../architecture.md#request-time-synchronization)
for preflight, locked revalidation and rollback behavior.

When an excessive existing source blocks a financial GET, recovery returns to
Transactions with an explanatory message, including a full navigation for HTMX.
A refused synchronization records no [state](#synchronization-state) and a
refused [trigger](#triggers) marks the ledger stale, so each later financial
page load runs the read-only check again until the owner repairs the source.
The ordinary transaction list does not synchronize and remains available for
review and editing. Ordinary source writes that fail the guard roll back;
transaction forms retain their bound values and errors.

An owner may explicitly correct an excessive source to a valid schedule or
delete it while other excessive sources still remain. Each such repair is
saved individually with a warning; derived movements and invoices remain
unchanged while synchronization is stopped. Financial consultation that
requires synchronization remains blocked rather than displaying the stale
projection. After the final blocker is repaired, full reconciliation resumes.
The guard never automatically changes existing dates, truncates occurrences
or alters financial history; only the owner's explicit source correction or
deletion changes that source.

## Category splits

`TransactionSplit` optionally allocates a source transaction to two or more
owned compatible categories. The positive, distinct category amounts must sum
exactly to the source amount; the form supports at most twenty rows. The parent
category stays required as a legacy/fallback field. When splits exist, reports
use the allocations instead of adding that parent category again.

Splits do not create transactions, installments, movements or invoices. They
therefore cannot change the transaction's cash or statement total. Editing an
amount or type must keep its allocations valid. Generated redemption IOF remains
managed from its source and cannot be split through the ordinary transaction
editor.

`category_allocations_for_month` and the engine allocations distribute
installment cents proportionally over the remaining category capacities. They
round each share down to the cent, give the remaining cents to the largest
rounded-off remainders, with equal remainders in split order, and carry the
unallocated capacity to the next installment.
Each monthly split equals that installment exactly, no allocation becomes
negative, and the full plan reproduces the original category totals. Fixed
recurrences reuse their source allocations for each occurrence without copying
source records.

## Listing and reporting semantics

The list opens on the full history. Search covers title, notes, category and split
category, bank, account and card labels. The compact consultation bar keeps search,
billed month and the **All**, **Income** and **Expenses** choices visible. A single
native **More filters** disclosure contains event date, recurrence and ordering
on one compact row where space permits, wrapping at narrower widths. Category
lookup uses the general search instead of a second category picker. Its badge
counts additional criteria; Clear stays
next to the controls whenever any filter or nondefault ordering is active.
Applied additional criteria and invalid dates open the disclosure on a fresh GET.
Live updates preserve its mounted controls and the user's disclosure choice.
At each responsive breakpoint the bar uses fixed grid tracks for its primary
controls and action slots: one rail on wide desktop viewports, two rows on
smaller desktops, and explicit stacked tracks on mobile. An empty Clear slot
remains reserved when its link is
absent; there is no inactive control or extra keyboard stop. Month captions and
count badges cannot resize the search or move the type choices. The disclosure
summary stays in its action slot while its native content expands below the
toolbar; the native Apply fallback has its own row. Only the transaction
workspace reserves the viewport's scrollbar gutter, so shorter filtered lists
do not change the available horizontal space. Other workspaces retain their
existing layout.
All controls work through ordinary GET requests, including without JavaScript.
Enhanced filtering, card/recurrence
selection, sorting and pagination preserve viewport position and keyboard focus
through the [shared navigation contract](../frontend/navigation.md#preserve-the-users-location).

**All**, **Income** and **Expenses** use equal compact cells in a single horizontal
row. On smaller screens, labels and counts stack inside the same 44px target
instead of changing the row's geometry as values change. They count records
matching search, billed
month and exact date, before category and recurrence refinements. A fixed
transaction or installment plan counts once, not once per occurrence. Cards do
not total monetary amounts.

Existing `category=<id>` URLs retain their exact owned parent/fallback or
allocated-category meaning, without including descendants. The GET form carries
that criterion as an unlocalized hidden identifier and names the active category
inside the disclosure, with an individual Clear action. This preserves old links,
pagination and editor return context without an invisible restriction or a second
search widget. Other institution/product selectors in the application remain
available because exact record identity differs from matching text. Recurrence shortcuts
are All, Fixed (`is_fixed=True`), Installments (`is_fixed=False`, `installments>1`)
and One-off (`is_fixed=False`, `installments=1`). Income hides Installments and
clears an incompatible installment selection.

The list accepts `category=<id>` and `recurrence=fixed|installment|oneoff` alongside
`q`, `month=YYYY-MM`, `date=YYYY-MM-DD`, `type=INCOME|EXPENSE` and the existing
`sort` values. Invalid, unavailable or incompatible selections are ignored and
are not carried into navigation. Changing type or recurrence clears category;
filter changes reset pagination. With JavaScript, typing/deleting search text,
confirmed choices and dates apply dynamically through the shared live-filter
helper. **Apply filters** remains outside the disclosure as the complete native
GET fallback. Sorting and pagination preserve applied filters. Empty installations invite the
first transaction; empty filtered results offer filter recovery.

Billed month uses the [occurrence engine](#occurrence-engine): a record
appears in a month when it has an occurrence with that reference month. Credit
purchases follow their statement cycle, while fixed and installment records
appear in every applicable month. Fixed includes ended recurrences when no month is selected. Month-based
filtering calculates eligibility once and reuses it for counts, categories and
results; without a month, filtering and aggregation stay in SQL.

The shared month filter retains its canonical `YYYY-MM` input without JavaScript.
Its enhanced panel offers a year and a searchable localized month name; confirming
a unique month match with Enter changes the billed month. Ambiguous names still
require an explicit selection. This month-only shortcut does not change financial
record pickers, and a category-name query does not automatically include that
category's descendants.

Authenticated users may export all their transactions or the active billed
month as UTF-8 CSV. Full exports download as `transactions.csv`; a monthly
export uses `transactions-YYYY-MM.csv`. The header is
`transaction_date,billed_month,title,transaction_type,category,payment_channel,bank,account,credit_card,currency,amount,total_amount,installments,is_fixed,fixed_until,notes,category_splits,installment_start`.
For monthly exports, `amount` is the amount charged in that month while
`total_amount` retains the original transaction amount.

`installment_start` is additive source metadata; it prevents an opening import
from silently restarting a partially settled plan. Separately recorded
[invoice credits](banking.md#invoice-credits) are not transaction CSV rows.

`category_splits` is empty for unsplit records or contains JSON objects with
`category_id`, `category` and native `amount`. A monthly export includes that
month's allocated cents, not the full source allocations. The ordinary export
preserves text verbatim. The deliberate `format=spreadsheet` variant adds
`-spreadsheet` to the filename and prefixes formula-like text with an apostrophe
while retaining numeric cells. It is a spreadsheet presentation format, not a
lossless interchange format; importers must not automatically strip that prefix.
These transaction reports are not cash statements and are rejected by the
[statement importer](ingestion.md) to avoid occurrence/settlement duplication.

Own transfers are visibly neutral and never receive income/expense colors or
category totals.

Transactions are editable and deletable by their owner. The transaction synchronization
service keeps banking movements and invoices coherent; audit-grade reversals are out
of scope.

## Quick add

The transaction list has a short form: type, title, amount, date, category, and
one account-or-card choice. `QuickTransactionForm` (`transactions/quick.py`)
translates that choice into the channel and instrument fields before
`TransactionForm` validates, so a quick entry follows the rules of the full form.
The last used instrument is preselected. Income does not offer cards.

`static/js/quick-transaction.js` posts with `X-Quick-Add: 1`. The server answers
the partial form, with a Saved line or field errors, and the results refresh.
Without JavaScript the form posts natively: a valid entry returns to the list
and an invalid entry opens the full form with the typed values. More options
opens the unbound full form with those values and saves nothing.

## Row edit

Edit in a list row replaces the row with title, amount, date and category
(`transactions:row_edit`). The link keeps the full-form address as its native
fallback. A POST merges the stored values of every other field and saves through
`TransactionForm` and `save_with_ledger`, in one transaction. The server ignores
a locked field:

- The amount of a recurring source with past months needs a scope.
- The amount and category of a split must keep the sum of its allocations.
- Reward IOF rows return 404 and stay locked.

Escape and Cancel restore the row and return focus to Edit. More options opens
the full form.

## Form keyboard behavior

Categories now wait for the transaction type and use the shared searchable choice. Down/Up visibly navigate; Enter confirms; Escape/Tab cancel unconfirmed search text. Credit-card details wait for a specific card; recurrence dates wait for the checkbox. Advanced options are operable with Enter/Space.

Category splitting begins unchecked and reveals allocation rows only when
selected. Split choices share the same type compatibility, owned selectors,
bound-error recovery and complete native submission as the parent form.

With JavaScript, the allocation editor distributes exact integer cents across
automatic rows. Editing an amount fixes that row; clearing it makes it automatic
again. The remaining total is shared among automatic rows, with indivisible
cents assigned in row order. Adding/removing a category or changing the total
recalculates only automatic amounts. Existing allocations and bound POST values
are preserved until the user deliberately changes them. Limits/errors prevent
over-allocation without silently truncating entered values; each active category
still requires at least one cent. Remove category changes the formset DELETE
control rather than deleting a transaction. Without JavaScript, the labelled
DELETE checkbox and Add category submission retain the complete server path.
Classification still conserves one transaction, one payment and installment
category cents. The automatic/fixed UI state is not a financial source of truth.

Follow the [mandatory shared form contract](../frontend/forms.md#keyboard-and-choice-contract).

## Contextual transaction entry

An explicit owned account/card shortcut selects its compatible funding context.
The originating URL, including its filters, is carried through an encoded local
`next` field and server validation. Save/Cancel return to that origin; the normal
ledger remains the fallback. Generated operations retain their edit locks.

The ordinary create/edit form includes an optional category-split checkbox and
the existing allocation formset. New splits start unchecked. A submitted total,
type and allocations are validated and saved together atomically; errors retain
the bound rows. With allocations selected, the first compatible category is the
structural parent category, while reports continue using the actual allocations.
The standalone split editor and legacy submissions remain available. No extra
bank movement is created by classification.

Save is the first native submit button in the server HTML. Enter from an ordinary
text/amount field therefore validates and saves, even when category splitting
is active or its controls are hidden. The native Add category fallback follows
the primary actions and requires explicit activation; it adds a bound row without saving the parent.
Its wrapper follows the same type/split visibility and error-recovery rules as
the allocation rows. Both actions remain native submissions without JavaScript;
searchable-choice Enter still only confirms the highlighted choice.
With JavaScript, Add category becomes a non-submit action immediately after the
allocation rows, before payment controls, in both visual and keyboard order.
