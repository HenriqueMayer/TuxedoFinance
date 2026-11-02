# `planning`

This app owns the cash-planning interface, operational category budgets,
financial goals, reservations and deterministic local review signals. The
cash engine and private draft model live in `sandbox`; hypothetical plans do
not become real budgets or ledger postings. Package 4.2 of the 2.0.0 plan
moves the cash engine (`sandbox/cash_flow.py`) to the planning layer (R7). Current product metadata is 1.0.0;
this working-tree evolution is unreleased.

## Cash planning

`/planning/` opens the latest explicitly saved `ScenarioDraft.Kind.CASH_FLOW`
(or a fresh, unsaved capture when none exists). `?new=1` starts a new capture;
`/planning/cash/<id>/` opens one owned draft. The six primary destinations stay
unchanged. Plan's section tabs are Cash flow, Budgets, Goals, Simulations and
Alerts. Category budgets live only in `/planning/budgets/`, which owns the
previous monthly outlook. Older `/planning/?month=YYYY-MM#budgets` bookmarks
redirect there with their query; the Budgets section tab is the only link.

`planning/cash_forms.py` validates a 1–12 month horizon (default six), a dated
bank-cash opening and explicit owned-account selection. The first planned month
is the first month containing a day after the cutoff: a month-end cutoff
starts with the following month instead of an empty partial month. Snapshots
without `start_month` keep their original cutoff-month layout. Month fields
keep stable ISO names (`target_YYYY_MM`) and show localized month labels. All bank accounts,
including negative balances, start selected independently of the older
monthly-planning include flag. Pots, investments and loyalty balances are not
bank cash. Manual and named real reservations use the greater amount per
account, so naming an existing reserve does not count it twice.

The read-only `sandbox/cash_flow.py` capture reuses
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
Results open with a summary: available money and closing cash at the end of
the plan, the lowest known daily cash, the first projected shortage and the
months that need attention (negative available money, uncovered invoices or
uncovered reserves). The month table is the primary result. Phones read each
row as a labelled card without horizontal scrolling. Per-month reconciliations
are in one disclosure. Month-end bars show cash and available money; they do
not suggest a daily path, and the table is the equivalent accessible evidence.

### Calculation and persistence

Cash-plan preview is an explicit exception to the default form contract:
authenticated CSRF-protected POST recalculates after 350 ms of editing, with
request cancellation and a response-generation guard. Only results/status
change; inputs, caret, open controls and scroll stay mounted. Incomplete or
failed inputs mark output stale. History restoration rebuilds only bounded
formset structure and visible inputs, never financial HTML or hidden identities.
It marks results stale without replaying a POST; a changed capture fingerprint or saved version blocks restoring old fields
over the fresh authorized document and explains why. Native Recalculate and all row/refresh/save
actions work without JavaScript. Calculations are not saved automatically.

The form carries a signed, owner-bound reference to a stored `CashCapture`
(see [Sandbox](sandbox.md#captured-cash-flow-plans)), not the serialized
snapshot. Opening a plan stores or reuses one private capture row; this is the
only write of a GET or preview, and it never touches financial records,
preferences or drafts. A plan that is new, unsaved and without hypotheses
recaptures a changed date, month count or account selection directly; the
preview response then also replaces the source summary and the still-empty
month fields. Any plan with hypotheses, and any saved plan, still requires
Update sources and Apply reviewed sources. A saved plan captured before today
shows its capture date and a Check for changes action. Save accepts only
bounded known fields, canonicalizes dates/decimals and writes the draft alone.
A locked version comparison rejects overwrites from another tab (HTTP409).
The saved payload has schema/calculation version1, canonical inputs, the source
snapshot with FX evidence/fingerprint and compiled adjustments. Opening a saved
plan never recaptures current records. Update sources shows added, changed and
removed identities plus cash/reserve/FX/context differences; Apply reviewed
sources changes only the in-form capture. Missing replacement identities need
explicit release; shortening the period also requires explicit removal of any
nonempty monthly targets outside the new period. Other assumptions survive. Save remains separate.

Tests: `sandbox.tests.test_cash_flow`, `planning.tests.test_cash_workspace`,
`tests/e2e/planning/cash-flow.spec.js`. See the
[operation catalogue](../operation-catalog.md) for correction paths.

## Category budgets

`CategoryBudget` sets a positive native limit for an owned expense-compatible
category, currency and calendar month. Months are stored on their first day.
The category includes its descendants. Overlapping ancestor/descendant budgets
in the same month and currency are rejected, as is a duplicate category limit.
Category type/hierarchy edits are also rejected if they invalidate saved limits
or introduce overlapping covered branches.
Both checks read the category tree through `categories.hierarchy`
(`category_family` and `descendants`), so `planning.models` imports no planning
service and stays in layer 5 of the
[target layers](../v2/architecture.md#target-layers).
Copy previous month adds compatible missing limits without overwriting the
destination month's existing settings.

`budget_progress(user, month, *, as_of=None)` returns recorded spending through
the cutoff and a full-month forecast from known source transactions. Economic
spending follows the transaction's reference month, including installments and
fixed recurrences; it does not follow invoice-payment cash dates. Category
splits contribute their exact allocated cents. Investment cash legs and own
transfers are not categorized consumer spending.
The amounts, category allocations and economic dates of transactions come from
one pass of the [occurrence engine](transactions.md#occurrence-engine) over the
month. Spending is recorded when its economic date is on or before the cutoff.
Invoice credits keep their own month methods.

Foreign spending is converted into the budget currency using the available
rate at the requested cutoff, capped at month end. Missing rates remain explicit
and the total is partial; spending is never treated as zero merely because a
conversion is absent. Remaining budget can be negative. These are spending
limits, not account balances, and saving them creates no movement.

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

`goal_progress(user, *, as_of=None, include_archived=False)` separates declared
reservations from currently backed progress. If cash is subsequently spent or
withdrawn, positive backing is apportioned proportionally in stable order with
cent reconciliation; shortages remain visible. Conversion to the goal currency
uses the requested date and exposes missing currencies. Historical cutoffs
exclude both goals and allocations created later, including detailed and
declared amounts, but use the current saved goal/allocation
definitions: this is not an immutable history of prior target or reserve edits.

Archiving a goal releases its active reservations without deleting their
meaning. Restoring revalidates backing against other active goals. Accounts,
products and assets remain protected by saved allocations, including archived
ones. Product purpose and asset currency/valuation mode cannot be changed in a
way that reinterprets those reservations.

## Local signals

`local_signals(user, *, as_of=None)` returns reviewable evidence and contextual
owned-source links. There is no remote service, AI inference, automatic
categorization or automatic correction. `SignalSettings` independently enables
four heuristics and stores their thresholds:

- Possible duplicates: equal normalized description, payment instrument,
  currency and amount within a configurable window up to 14 days (default three;
  zero limits matches to the same day).
- Possible subscription increases: two similar recorded expenses 20–45 days
  apart with an increase above the chosen threshold. A pattern does not prove a
  subscription; fixed templates do not preserve a historical price series.
- Budget overspending: recorded or known month-forecast spending exceeds a
  saved category limit, with incomplete-conversion status retained.
- Future bank cash shortage: current account cash plus dated future recorded
  movements and outstanding manual invoice obligations crosses below zero
  within a configurable 1–90 day horizon.

Transaction pattern checks are bounded to the latest 1,000 eligible non-fixed,
non-generated expenses in the last 90 days and at most 100 transaction
suggestions. The screen discloses these limits. Cash-shortage checks do not
assume unrecorded income, future cash-pot withdrawals or spending of reserved
goals. Manual amounts use the unpaid remainder at the cutoff, once at their due
date or today when overdue. Already confirmed payment movements are included in
current cash and reduce that remainder, preventing a second deduction. For a
historical cutoff, later known payments remain dated cash movements on their
actual paying account and are excluded from the forecast obligation, including
late payments and payments from another owned account. Invoice
obligations remain forecast evidence and never create a synthetic cash debit.
Absence of a warning is not proof that unrecorded obligations are funded.

Acknowledging or dismissing writes only a `SignalDecision` keyed by the evidence
hash. Source changes produce new evidence rather than silently inheriting a
previous decision. Reading defaults does not persist a settings row, and no
signal alters a financial source or ledger.

## Routes, forms and isolation

`/planning/` opens the monthly cash outlook and budgets; `/planning/goals/` and `/planning/signals/` expose
goals and local checks. Budgets and allocations support owned create, edit and
delete flows. Goals support creation/editing and reversible archiving rather
than a destructive delete route; archiving and signal decisions are explicit POSTs.
Settings are saved only through their explicit form.

Month filters use ordinary GETs. Forms use shared field/choice rendering,
`novalidate`, Django error recovery and complete native submissions. Reservation
sources use a stable shared searchable selector, start empty and reveal the
amount only after deliberate selection. Foreign-key ownership, category
compatibility, source denomination and balance validation remain on the server.
Follow the [shared form contract](../frontend/forms.md#keyboard-and-choice-contract).

See [banking availability](banking.md#monthly-planning-availability),
[category splits](transactions.md#category-splits) and
[sandbox](sandbox.md) for their separate accounting boundaries.

## Daily planning workspace

`/planning/` opens the monthly cash outlook and budgets. Four explicit section
links separate This month, Goals, Simulations and Alerts. Simulations opens
`/sandbox/`, with Salary, Yield and Saved drafts as its own secondary navigation.
`/planning/tools/` remains a compatible redirect to that simulation entry.
Budget links preserve the selected month.

The month selector sits beside the page title, using the shared localized-name
picker. A required monthly workspace cannot mean "all months": its explicit
reset returns to the current month, while optional month filters elsewhere keep
their empty reset. Invalid native month values remain editable with server
errors and a complete no-JavaScript GET submission.

The available-money surface keeps its recorded/projected status visible beside
the main amount. Recorded available cash and projected reserves are separately
labelled; unpaid confirmed invoices and calculation explanations are accessible
in a deliberate disclosure. Missing conversions, unknown openings and unsupported
forecast horizons remain visible. Budgets occupy one divided list with aligned
recorded spending, limit, remaining value and Edit action; forecasts and removal
stay with the relevant row. Opening these details does not create a reservation.

Goals use one divided list with aligned identity, backed progress/target and
deadline columns. Phones stack the same values with visible labels; long names
wrap, and archived/shortfall/FX notices remain with their goal. Each progress
value retains its own currency rather than creating a cross-goal total. Search
and the archived criterion use the same stable consultation rail as Investments.
Local signals have their own Alerts section, headed Local alerts; salary, yield and saved drafts
remain ordinary links within Simulations. Form fields, reservations and scenario
calculations retain their existing semantics.
Goal forms and summaries explicitly label the goal amount, avoiding the generic
target/destination terminology used by unrelated financial forms. Reserved/goal
rows still display backed progress, not an unbacked allocation claim.

Goal, budget and reservation editors use the shared compact finance-entry sheet,
with related short values in responsive columns. A separate reservation reveals
its amount only after an explicit source choice, just like the optional initial
reservation. Both selectors show the remaining capacity after other active goal
allocations; editing excludes the current allocation from that comparison.
These labels explain the existing server validation and do not reserve money.
Choice labels start with the account or asset name, followed by distinct product
and institution context, currency and remaining capacity. Repeated pot names
are not duplicated; asset codes distinguish otherwise identical choices.
The full option wraps inside the shared picker, including on short phone screens.
Source links open the exact account row or cash-pot position for consultation;
editing the reservation remains a separate explicit action. Goal detail dates
follow the owner's date preference in the same way as the list.

Local-signal settings and review actions preserve the explicit consultation
origin and reviewed filter. Settings Save/Cancel return to that origin; decisions
still change only review state, never financial records.
Each signal's enable checkbox stays beside its threshold in the complete
settings form. Disabled rules retain and submit their previous thresholds;
switching a review rule off does not erase its configuration. Signal source
dates follow the owner's preference in presentation only, without changing
evidence fingerprints. Editable source links carry the signal consultation as
their explicit return context, including the reviewed filter.

Goal detail leads with backed progress and keeps target, remainder and deadline
beside it. Reserved sources share a divided surface with saved bank markers,
readable account/asset names and separate Edit/Release actions. Initial
reservation guidance uses the shared help beside its checkbox; the source and
amount still follow the same explicit conditional selection and error recovery.
Long goal names wrap within the header while Edit retains a separate action
target; they must not widen the document or expose the off-canvas navigation.

A new goal can optionally reserve an existing bank/cash-pot balance during the
same submission. The checkbox begins unchecked; selecting it reveals an empty
owned source choice, then the amount. New form fields use the shared renderer,
conditional error recovery and a complete native path. Source choice labels
identify the currency and remaining balance after active goal allocations.

`create_goal` serializes by owner and saves the goal and optional allocation
atomically through the existing reservation validation. Invalid or insufficient
backing creates neither record and retains the bound form. This names a portion
of existing cash; it never transfers money or manufactures progress. Goal and
budget editors carry a validated local origin through Save/Cancel and errors.


## Daily monthly workspace

`monthly_outlook(user, month, covered_through=None)` separates recorded available cash at the cutoff
(minimum of today and month end) from projected month-end available cash. It
reuses synchronized bank movements and the existing manual-invoice obligation
calculation; unpaid manual invoices are forecast evidence, never fabricated bank
debits. Reserve backing is capped after obligations, so an excluded positive
account does not produce an invented deficit while real negative cash remains
visible. Monetary cash pots use their per-position participation and named goal
reservations. Conversions are request-owned, Decimal-based and expose missing FX.
Unknown account and monetary cash-pot opening dates remain a visible historical
limitation. A cash-pot opening belongs only to its configured product/asset pair;
zero openings and operations in another product do not create a false warning.

Projections cover the current month and the next eleven months, matching the
ledger horizon. Later months still support category limits but show no cash
forecast. The projection reads the stored derived rows, and a page load does
not synchronize them, so a month also needs complete rows:
`last_forecast_month(covered_through, today)` stops the projection at the last
month that the recorded horizon covers ([horizon](transactions.md#horizon)).
When the recorded horizon ends before the window, Budgets name the last month
with a projection and say that the next saved change or login extends it. This
happens only in a session longer than a month without writes, or after a
refused synchronization. Budgets
read the ledger state with `read_ledger_state`; the page never writes. Past months show recorded end balances. Availability/reservation flags
and goal definitions are current settings, not an immutable history of past edits.
Budget spending follows invoice reference months while cash follows payments;
these are separate comparisons and budgets are not deducted as reservations.

Cash flow, Budgets, Goals, Simulations and Alerts are the five workspace sections.
Section links remain available at phone widths through native horizontal
scrolling, with 44px targets, visible focus and the shared 24px header spacing.
Simulation subpages retain their own active Salary, Yield or Saved drafts link,
with reopened, compared and deleted drafts owned by Saved drafts. Budgets owns
the existing monthly outlook at `/planning/budgets/`; the cash-flow index also
retains the monthly category-budget section. Monthly controls and goal searches use
the shared live-filter contract; native GET fallback and invalid-month recovery
remain available. Simulation calculations and saved drafts do not become
financial postings.

The product assistant and its tools have been removed. Cash plans remain
available through this workspace and its owned draft actions; the former
[assistant integration boundary](../assistant/consultation.md#saved-cash-plan-boundary)
is historical reference only.
