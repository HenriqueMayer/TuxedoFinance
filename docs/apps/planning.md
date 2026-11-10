# `planning`

This app owns the Plan area (This month, Sheet, Goals and the yield
calculator), category limits, financial goals, reservations, attention items
and the transaction review checks. The cash engine is `planning/cash_engine.py`
(package 4.2, R7); `sandbox/cash_flow.py` re-exports it. The private draft
model (`ScenarioDraft`) and the scenario registry live in `sandbox`;
hypothetical plans do not become real limits or ledger postings. Current
product metadata is 1.0.0; this working-tree evolution is unreleased.

## Cash planning

This section gives the rules of the cash engine (`planning/cash_engine.py`)
that the [Sheet](#sheet) uses. Package 4.5 removed the old cash workspace
(`planning/cash_views.py`); `/planning/cash/<id>/` and the old draft routes
redirect to the saved scenario.

The Sheet shows 3, 6 or 12 months (default six) from live data, and the opening is
always today. The first planned month
is the first month containing a day after the cutoff: a month-end cutoff
starts with the following month instead of an empty partial month. Snapshots
without `start_month` keep their original cutoff-month layout. The accounts
are the accounts in planning (decision D4-05). Pots, investments and loyalty balances are not
bank cash. Manual and named real reservations use the greater amount per
account, so naming an existing reserve does not count it twice.

The read-only capture (`capture_snapshot`) reuses
`transactions/projection_plan.py`, the same pure source projection applied by
the normal ledger synchronizer. A preview never calls the synchronizer and
never creates transactions, invoices, investments, movements or allocations.
Sources through the closing cutoff are in the opening already. Future invoice
settlement includes remaining debt once; purchase and payment are not added
as two expenses. The incurred part of a card statement through a date is the
sum of its transaction and points-purchase occurrences
([occurrence engine](transactions.md#occurrence-engine)) with an economic date
on or before that date, less the credits posted by then.
Same-currency internal selected-account transfers net to zero; flows that
cross the scope and investment cash legs retain their own classification.
Cross-currency internal transfers can change reference-valued cash when their
captured exchange differs from the reporting rate. That difference is disclosed
within other flows, never invented as consumption/income or added a second time.
FX evidence is frozen at the capture cutoff. Missing rates mark partial totals.

Net income may be entered directly, once or monthly. An optional advance is
part of the total, with the remainder computed by subtraction. Monthly schedules
may begin before the cutoff; only later occurrences enter the plan, so an advance
already reflected in opening cash is not received again. Its date must
not follow the remaining payment. Only explicitly selected captured income
identities are replaced. CLT remains an optional existing calculator. Extra
expenses and reserve additions are separate rows. A one-time reserve carries
forward; a monthly addition accumulates. Reserves reduce available money,
not cash, and uncovered amounts/negative balances remain visible. These
hypotheses earmark the selected bank cash collectively and do not change real
goal allocations. Next month's opening is closing cash, never available cash.

**Monthly spending** is the cash leaving for consumption in a month: card
invoices due in that month plus spending paid without a card. A purchase on a
card therefore counts in the month its invoice is paid, not the purchase month.
A monthly amount replaces only still-pending consumption payments.
Blank inherits, zero is an explicit target. Confirmed payments, transfers,
investments, real reserves and extra expenses are not replaced. Original,
adjustment and applied totals reconcile visibly; incurred invoice obligations
and any uncovered gap remain visible even below a target. An undated target
or overdue unpaid invoice has no fabricated payment day. The monthly close
can be calculated, while daily balances are withheld for incomplete months.
Dated cash rows show end-of-day balances, without inventing intraday order.
Known invoice debt at the historical plan end stays visible when its later
confirmed payment falls beyond the horizon; no payment is moved inside it.
The month table of the Sheet is the primary result; on a phone, its first
column stays fixed and the months scroll horizontally.

### Calculation and persistence

The Sheet preview is an explicit exception to the default form contract:
an authenticated CSRF-protected POST recalculates after 350 ms of editing, with
request cancellation and a response-generation guard. Only results and status
change; inputs, caret, open controls and scroll stay mounted. Incomplete or
failed inputs mark the output stale. Native Recalculate and all row and save
actions work without JavaScript. Calculations are never saved automatically.

Each request captures the sources again, in memory; no request stores a
`CashCapture` row (decision D4-08). Save accepts only bounded known fields,
canonicalizes dates and decimals, checks the posted fingerprint of the sources
and earmarks, and writes the draft alone. A saved scenario keeps its frozen
snapshot; its stale-save check and Compare with current data are in
[saved scenarios in the Plan area](sandbox.md#saved-scenarios-in-the-plan-area).

Tests: `sandbox.tests.test_cash_flow`, `planning.tests.test_months_view`,
`planning.tests.test_scenarios_view`, `tests/e2e/planning/plan-next-months.spec.js`
and `plan-scenarios.spec.js`. See the
[operation catalogue](../operation-catalog.md) for correction paths.

## Category budgets

`CategoryBudget` sets a positive native limit for an owned expense-compatible
category and currency, from `month` to an optional `end_month`. Months are
stored on their first day. An empty `end_month` repeats the limit until the
owner changes it (A2 of the [2.0.0 plan](../v2/README.md)); the
`planning_budget_range` constraint keeps `end_month >= month`. Migration
`0003_budget_end_month` set `end_month = month` on each row that existed
before 2.0.0, so those rows keep their single-month meaning. New rows are
open-ended by default.

The category includes its descendants. Two limits *overlap* when their
categories are in one family (the category, its ancestors and its
descendants), they have the same currency and their month ranges share a
month. Overlapping limits are rejected, as is a duplicate category limit
(`planning_unique_category_budget`). Category type/hierarchy edits are also
rejected if they invalidate saved limits or introduce overlapping covered
branches in a shared month range. Both checks read the category tree through
`categories.hierarchy` (`category_family` and `descendants`), so
`planning.models` imports no planning service and stays in layer 5 of the
[target layers](../v2/architecture.md#target-layers). `Category.clean` calls
the hierarchy check through the change-validator hook of `categories.hierarchy`
(`register_change_validator`); `PlanningConfig.ready` registers
`planning.services.validate_budget_category_change`. Thus `categories`
imports no `planning` module (decision D4-17).

`CategoryBudget.objects.effective(user, month)` returns the limits that apply
to a month. Edit plan changes a limit for one month or from a month on
([Edit plan](#edit-plan), decision D4-03); package 4.5 removed the old budget
pages, `budget_progress` and `copy_previous_budgets`.

The Plan area compares each limit with the payment-basis spending of its
category family ([month plan](queries.md#month-plan), decision D4-01). A
limit in another currency is calculated in that currency (decision D4-16).
Missing rates remain explicit and the total is partial; spending is never
treated as zero merely because a conversion is absent. Remaining budget can be
negative. These are spending limits, not account balances, and saving them
creates no movement.

## Plan settings

Package 4.1 (R5) adds the plan settings of the [Plan area](../v2/plan-area.md).
They are plan records only: they never create transactions, movements or
allocations (invariant 11).

- `SpendingTarget`: the planned monthly spending from `start_month` to an
  optional `end_month`, in one currency (the base currency by default,
  decision D4-04). One target applies to a month: the ranges of an owner do
  not overlap in any currency (`clean`), and `(user, start_month)` is unique.
  The amount is positive.
- `FinancialGoal.monthly_contribution`: the amount that the owner plans to
  earmark every month (A3). Empty means no plan.
- `SignalSettings.goalbehind_enabled`: the setting of the `goalbehind`
  [attention items](#attention-items) (default on, decision D4-15).

A *key* identifies the rows that cannot overlap: the owner for a spending
target, and `(owner, category, currency)` for a category limit.
`planning.plan_settings` writes the rows of a key at a month M with one of two
*scopes* (decision D4-03):

| Scope | A new amount | No amount (None) |
|---|---|---|
| `forward` ("From this month on") | The row that applies at M ends at M − 1; later rows of the key are deleted; a new open row starts at M. A row that starts at M gets the new amount instead. | The value is removed from M on. |
| `month` ("Only this month") | The row that applies at M splits into `[start, M − 1]`, `[M, M]` with the new amount and `[M + 1, old end]` with the old amount. A month without a row gets a row of one month. | M is removed and leaves a gap. |

An equal value writes nothing. The functions are `effective_target(user,
month)`, `effective_limits(user, month)`, `set_spending_target`,
`set_category_limit`, `set_goal_contribution` and `save_month_plan`, which
saves one Edit plan form atomically. Each write locks the owner row and
validates each saved row with `full_clean`, so an overlap or another owner's
category raises `ValidationError` and rolls back the save. Goal contributions
have no scope (decision D4-19).

## Financial goals and existing cash

`FinancialGoal` stores a name, positive target amount, target currency, optional
deadline and archive flag. Progress comes only from explicit `GoalAllocation`
rows. An allocation identifies exactly one owned bank account or one
`MONTHLY_CASH` product plus `MONETARY` asset and a positive amount in that
source's currency. A unit asset or long-term investment product cannot be
reserved as spendable goal cash.

`save_allocation` checks all active reservations for the owner against the
source's current positive balance. A source cannot be pledged twice beyond its
available backing. The save is atomic and requests an owner lock on databases
with row-lock support; SQLite still serializes writers. Goal currency is a
reporting denomination, not a currency conversion or transfer of the source.

An allocation is an earmark: it creates no movement, deposit, expense or new
asset. Planning availability (`queries.availability`) sets aside the greater
of an account's manual reserve and its active named reservations
(`reserved_by_source`), rather than adding both claims of the same money. Cash-pot reservations reduce planning availability in their
own currency. Neither reservation reduces net worth.

*Reserve now* (decision D4-02) is an allocation save with
`save_allocation(allocation, reserve_month=month)`. It adds the increase of the
allocation, `max(0, new amount − old amount)` converted to the goal currency,
to a memo of one month on the goal: `reserved_month` and `reserved_in_month`.
A memo of another month restarts at zero. Ordinary allocation saves never
write the memo. The memo is not a contribution log (A3); the
[goal plan](queries.md#goal-plans) reads it only in its month. Without an
exchange rate between the source and the goal currency, the memo does not
change.

`goal_progress(user, *, as_of=None, include_archived=False)` separates declared
reservations from currently backed progress. If cash is subsequently spent or
withdrawn, positive backing is apportioned proportionally in stable order with
cent reconciliation; shortages remain visible. Conversion to the goal currency
uses the requested date and exposes missing currencies. Historical cutoffs
exclude both goals and allocations created later, including detailed and
declared amounts, but use the current saved goal/allocation
definitions: this is not an immutable history of prior target or reserve edits.
Since package 4.1, `goal_sources` and `goal_progress` are adapters over
`queries.goals` (`goal_sources` and `goal_backing`), which also builds the
typed [goal plans](queries.md#goal-plans).

Archiving a goal releases its active reservations without deleting their
meaning. Restoring revalidates backing against other active goals. Accounts,
products and assets remain protected by saved allocations, including archived
ones. Product purpose and asset currency/valuation mode cannot be changed in a
way that reinterprets those reservations.

## Attention items

`planning.attention` gives the attention items of the Plan area (package 4.1).
An *attention item* is a condition that needs a decision of the owner. Its key
is the kind, a colon and the SHA-256 digest of its evidence list, as on the
old Alerts page (removed in package 4.5); a `SignalDecision` with the same key records an
acknowledgement or a dismissal, and changed evidence gives a new key.

| Kind | Condition | Setting |
|---|---|---|
| `budgetoverspend` | A category limit of the month is over (paid above the limit) or forecast over (paid plus due above the limit), on the payment basis. The key format and the evidence list are those of the old Alerts page. | `budgetoverspend_enabled` |
| `futurecashshortage` | The projected balance of an account becomes negative within `forecast_days` days (`FinanceReader.account_paths`). | `futurecashshortage_enabled` |
| `goalbehind` | The planned contribution reaches the goal after its target month. | `goalbehind_enabled` |
| `expectedawaiting` | An occurrence waits for its confirmation and its date is before today (decision D4-09). | Always on |

`attention_items(user, reader, month, *, settings=None, plan=None)` returns an
`Attention` value: the items, the open notices and the settings. A *notice* is
information without a condition. The notice `notice:limits-payment-basis`
shows while the owner has a category limit and no decision with that key; it
says that limits now compare with payment-basis spending, so acknowledged
overspend items can show once more. The dismissal is a POST (package 4.3).
`home_summary(user, reader)` returns the `HomeSummary` of Home (package 4.4):
the current `PlanMonth`, the first three open items and the open count. It
reads the category spending only when a limit applies to the month. These
functions read only; they never save settings or decisions.

<a id="local-signals"></a>

## Transaction review checks

`planning.review.review_items(user, *, as_of=None, settings=None)` gives the
items of the Transactions review list (package 4.4, decision D4-14). There is
no remote service, AI inference, automatic categorization or automatic
correction. `SignalSettings` enables each check and stores its threshold:

- Possible duplicates: equal normalized description, payment instrument,
  currency and amount within a configurable window up to 14 days (default three;
  zero limits matches to the same day).
- Possible subscription increases: two similar recorded expenses 20–45 days
  apart with an increase above the chosen threshold. A pattern does not prove a
  subscription; fixed templates do not preserve a historical price series.
- Price increases: an amount change of a recurring expense
  (`ScheduleAmount`) that is at least the same threshold above the amount
  before it.

Transaction pattern checks are bounded to the latest 1,000 eligible non-fixed,
non-generated expenses in the last 90 days and at most 100 items. The list
discloses these limits. The duplicate and subscription keys are byte-identical
to the keys of the old Alerts page (`local_signals`, removed in package 4.5),
so its decisions stay valid; `planning/tests/data/review_keys.json` holds
keys that it gave. The category limit and cash shortage checks of that page
are [attention items](#attention-items).

Acknowledging or dismissing writes only a `SignalDecision` keyed by the evidence
hash. Source changes produce new evidence rather than silently inheriting a
previous decision. Reading defaults does not persist a settings row, and no
check alters a financial source or ledger.

## Plan area interface

Package 4.3a of the 2.0.0 plan replaced the old Budgets, Alerts and cash-flow
index pages with This month, Edit plan and the attention routes. The Plan
section tabs are This month, Sheet and Goals. The yield calculator has no tab
and opens from Goals; the old `/sandbox/` routes redirect ([old
routes](#old-routes)).

The views are in the package `planning/views/`: `this_month.py`, `edit.py`,
`goals.py` and `attention.py`, and `sheet.py`, `scenarios.py` and
`calculators.py`. The 4.3a read pages (This month, Edit
plan, Goals, the goal detail and Reserve now) read the ledger state once with
`read_ledger_state`, then use one `FinanceReader`. A GET never synchronizes,
never saves settings or decisions and never stores a capture.

### This month

`/planning/` (`planning:index`, GET and HEAD) shows the `PlanMonth` of one
month ([month plan](queries.md#month-plan)). `?month=YYYY-MM` selects the
month (decision D4-21):

- The current month shows Left to spend, its limiting value (cash or plan), the
  lowest point after the planned contributions, available now and the
  contributions that are not reserved.
- A future month shows a projected Left to spend from the available money on
  its first day. It also sets aside the unreserved contributions of the
  earlier months.
- A past month shows the paid amount against the target and the limits. It
  has no Left to spend.
- An invalid month, or a month after `last_forecast_month(covered_through,
  today)`, shows the current month with a notice. The next-month arrow stops
  at that last month, as on Home.

The DOM order is the phone reading order: month, Left to spend (with Edit
plan), Attention, Still due and category limits. Attention appears only with
open items. A limit can change in its own row (`planning:limit_update`) for the
selected month onward; Edit plan keeps the other scope. Each block has a `data-plan-block` attribute. From 1024px the grid shows the blocks in two
columns, one row of blocks at a time. Still due shows three items, and a native
disclosure shows the rest. The planned contributions that are not reserved
follow as their own list; they are not part of the still-due total.

Empty states:

- No bank account: one setup step that opens the account form. The rest of the
  page does not render.
- No spending target: Left to spend is the cash remainder, and the page offers
  "Set a spending target".
- No category limits: one line with "Add a limit".

Month changes are plain GET links in the shared `period-navigation`
component. `static/js/plan-month.js` only returns keyboard focus to the
activated arrow after the boosted page swap. Left to spend has one
question-mark help that uses the shared help contract.

### Edit plan

`/planning/edit/?month=YYYY-MM` (`planning:edit`, GET and POST) is one native
form for the month: the spending target with its currency and scope, the
category limits with one scope, and the contributions of the active goals
(decision D4-19; contributions have no scope). The scope radios are native
`SegmentedChoice` groups: "From this month on" (default) or "Only this month"
(decision D4-03).

- A saved limit keeps its category and currency (disabled fields). To change
  the category, select "Remove this limit" and add a new row.
- Each row posts a hidden version key (category id, currency and amount of the
  limit that the page showed). When the current limits of the month have other
  keys (a change in another tab or device), the save is refused: the page shows
  the current limits with an error and saves nothing, also not the target or
  the contributions. The posted target and contributions stay in the form.
- "Add another limit" is a submit button that renders one more empty row and
  saves nothing. A visually hidden Save button comes first in the form, so
  Enter in a field saves. The page that "Add another limit" or a refused
  stale save renders has `data-unsaved-preview`, so leaving it asks for
  confirmation. An invalid save follows the other entry forms.
- An unchanged saved limit is not written. A forward-scope write of an
  unchanged limit would split its row and delete the later limit rows.
- Each new row uses the shared searchable category choice with its own search
  ID (`limits-<n>-category-search`).
- Save writes only the changed values in one transaction: the target only when
  its amount or currency changed, the changed or removed limits and the changed
  contributions. A forward-scope write of an unchanged target would delete the
  later target rows. A validation error of any row rolls back the whole save
  and shows the error on the form.
- Save never writes transactions, movements or allocations. Save and Cancel
  keep a validated local `next`; the default is This month of the edited month.
- A POST with an invalid month gives HTTP 400 and changes nothing.

### Goals and Reserve now

`/planning/goals/` lists the goal plans (`FinanceReader.goals`): backed amount
and target with progress, Per month, the amount needed for the target date,
the projected month and the status (reached, on time, months late, no plan,
no target date or partial). The goal detail adds the planned and required
amounts, the projected month, the amount reserved this month and Reserve now.
The goal form has the optional planned monthly contribution.

`/planning/goals/<id>/reserve-now/` (`planning:goal_reserve_now`, GET and
HEAD) writes nothing. It redirects to the reservation editor with the
defaults of decision D4-25:

- the goal's allocation with the largest amount (its editor), or else the
  planning account with the most available money (a new reservation);
- the amount: the existing amount plus the unreserved contribution of this
  month, when the source and the goal have the same currency.

The editor carries `reserve_month` as a hidden field. Its POST calls
`save_allocation(allocation, reserve_month=...)`, which writes the reserve memo
(decision D4-02). Only the current month is accepted; another month shows an
error and saves nothing. An amount above the balance shows the existing
validation message. Cancel returns to the origin without a write.

### Attention review and settings

The Attention block of This month lists the open items with their source
links and Acknowledge and Dismiss buttons. Reviewed items are in a native
disclosure with Reopen. The one-time notice has "Dismiss notice".

- `/planning/attention/review/` (`planning:attention_review`, POST only)
  records `ACK` or `DISMISS`, or deletes the decision for `REOPEN`. The key
  must be an item of the posted month, or the notice key (dismiss only).
  Another key gives HTTP 404; another action gives HTTP 400.
- `/planning/attention/settings/` (`planning:attention_settings`) edits
  `budgetoverspend_enabled`, `futurecashshortage_enabled` with
  `forecast_days`, and `goalbehind_enabled`. The duplicate and subscription
  settings belong to the Transactions review list and do not change here.

<a id="next-months-saved-scenarios-and-calculators"></a>

### Sheet

The Sheet tab (`planning:sheet`, `/planning/sheet/`) replaces Next months, the
saved-scenario list and the salary calculator. It has one row for each income
or expense source and one column for each month.

- **Data.** `planning/sheet.py` groups the events of `capture_snapshot` by
  source, one row for each recurring transaction and one for each card. Each
  request captures the sources in memory. A GET or a preview stores nothing.
- **Changes.** A changed cell, a manual row or a CLT salary exists only in the
  simulation. They apply to a copy of the events before `calculate_cash_flow`,
  so the engine does not change. An empty cell uses the live value. An explicit
  0 replaces it. A confirmed payment stays locked.
- **Totals.** The footer shows Opening balance, Income, Expenses and Final
  balance for each month. The final balance carries to the next month.
- **CLT row.** A row panel takes gross salary, dependents and deductions and
  uses `sandbox.services.calculate_clt` for an ordinary month. Each month stays
  adjustable. The 13th salary and vacation are manual rows. Months after the
  last known tax table use that table and show a warning on the row.
- **Saving.** Save writes one `ScenarioDraft` of kind `sheet` with the changes
  only ([registry](sandbox.md#saved-scenarios-in-the-plan-area)). Opening it
  applies them to live data. A change whose source no longer exists is dropped
  with a notice. A stale revision gets HTTP 409 and saves nothing. No action
  changes a financial record.
- **Interaction.** `static/js/sheet.js` gives arrows, Enter and Tab between
  cells, paste from a spreadsheet and "Repeat in following months". A 350 ms
  preview updates only the totals and keeps focus. Without JavaScript, the
  table is native fields with Recalculate. On a phone, the first column stays
  fixed and month buttons scroll the table.

Earlier `cash_flow`, `budget` and `yield` drafts stay readable at
`planning:scenario_detail`, and they can be deleted. The yield calculator
(`planning:yield`) saves nothing.

### Old routes

The old route names stay as 302 redirects that keep the query string, for
every method (decision D4-13). A POST to an old route writes nothing; the
browser follows with a GET.

| Old name | Path | New route |
|---|---|---|
| `budgets` | `/planning/budgets/` | `planning:index` |
| `budget_create`, `budget_update`, `budget_delete`, `budget_copy` | `/planning/budgets/…` | `planning:edit` |
| `cash_draft` | `/planning/cash/<id>/` | `planning:scenario_detail` (same id) |
| `tools` | `/planning/tools/` | `planning:sheet` |
| `months`, `scenarios`, `scenario_compare`, `salary` | `/planning/months/…`, `/planning/calculators/salary/` | `planning:sheet` |
| `signals`, `signal_decision` | `/planning/signals/`, `/planning/signals/review/` | `planning:index` |
| `signals_settings` | `/planning/signals/settings/` | `planning:attention_settings` |
| `sandbox:index` | `/sandbox/` | `planning:sheet` |
| `sandbox:simulation` | `/sandbox/simulation/` | `planning:yield` |
| `sandbox:drafts`, `sandbox:compare` | `/sandbox/drafts/`, `/sandbox/drafts/compare/` | `planning:sheet` |
| `sandbox:draft_detail`, `sandbox:draft_duplicate`, `sandbox:draft_delete` | `/sandbox/drafts/<id>/…` | `planning:scenario_detail` (same id) |

`planning.views.LegacyRedirect` serves every old name, also the `sandbox`
names (`sandbox/views.py`). Tests: `planning/tests/test_redirects.py` and
`sandbox/tests/test_redirects.py`.

Forms use the shared field renderer, `novalidate`, `autocomplete="off"`, Django
error recovery and complete native submissions. Ownership, category
compatibility, source denomination and balance validation stay on the server.
Follow the [shared form contract](../frontend/forms.md#keyboard-and-choice-contract).
See [banking availability](banking.md#monthly-planning-availability),
[category splits](transactions.md#category-splits) and [sandbox](sandbox.md)
for their separate accounting boundaries.

<a id="daily-monthly-workspace"></a>

## Projection window

Package 4.5 removed `planning.monthly.monthly_outlook`, the cash outlook of the
old Budgets page; This month uses `FinanceReader.plan_month`
([month plan](queries.md#month-plan)). Unpaid manual invoices are forecast
evidence, never fabricated bank debits.

Projections cover the current month and the next eleven months, matching the
ledger horizon. Later months still support category limits but show no cash
forecast. The projection reads the stored derived rows, and a page load does
not synchronize them, so a month also needs complete rows:
`last_forecast_month(covered_through, today)` stops the projection at the last
month that the recorded horizon covers ([horizon](transactions.md#horizon)).
When the recorded horizon ends before the window, This month stops its
next-month navigation at the last month with a projection. This
happens only in a session longer than a month without writes, or after a
refused synchronization. This month
reads the ledger state with `read_ledger_state`; the page never writes. Past months show recorded end balances. Availability/reservation flags
and goal definitions are current settings, not an immutable history of past edits.
Budget spending follows invoice reference months while cash follows payments;
these are separate comparisons and budgets are not deducted as reservations.

Saved cash plans of earlier versions remain available as read-only scenarios.
