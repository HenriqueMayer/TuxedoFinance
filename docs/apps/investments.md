# `investments`

The investments app remains a separate position ledger. It reuses `banking.Bank`
and `BankAccount` for providers and cash legs, but investment operations do not
become ordinary categorized transactions.

## Python responsibilities

Public form and view imports remain available through `investments.forms` and
`investments.views`; URL names and callable names are unchanged. Their packages
separate configuration from operation entry and read-only consultation:

| Module | Responsibility |
|---|---|
| `forms/operations.py` | Operation fields, funding selection and monetary-yield input validation. |
| `forms/setup.py` | Guided holdings, investment products and asset configuration. |
| `forms/filters.py` | Read-only chart, operation and observed-price criteria. |
| `forms/prices.py` | Dated local price registration. |
| `views/portfolio.py` | Current position lists/details and historical chart presentation. |
| `views/operations.py` | Operation history, create/update/delete and non-persistent yield/effect previews. |
| `views/setup.py` | Guided registration and the product/asset configuration lifecycle. |
| `views/prices.py` | Owned local price consultation and editing. |
| `services.py` | Atomic investment/banking synchronization, yield calculations, aggregation entry points and the planning participation flag (`set_position_planning`). |
| `positions.py` | Ordered position replay, weighted cost and dated portfolio valuation. |

Keep financial writes in the existing service boundary and owner validation in
the forms, models and views. The form package shares field styling internally;
it does not introduce another record picker. Configuration readiness is shared
by the portfolio, operation history and settings views. The deferred imports
between position valuation and services remain deliberate, avoiding eager
circular initialization. Tests belong to this app's `tests/` package and follow
the same domain responsibilities.

`investments.views` and `investments.urls` are request handlers in layer 7 of
the [target layers](../v2/architecture.md#target-layers) (`MODULE_LAYERS` in
`tests/tooling/test_import_layers.py`). The portfolio charts use the chart and
selection helpers of `dashboard`, and a legacy route uses the Analytics
redirect. The other investments modules stay in layer 5.

## Domain

```text
Bank
└── InvestmentProduct
    └── Investment ── Asset
                     └── PriceObservation (local, dated)

Asset = name + code + asset class + currency + valuation mode
```

`Institution` is removed. A product belongs to one owned `Bank`; a bank may hold
bank accounts, investment products, or both. `Asset.asset_class` and currency
are mandatory and immutable after use because changing either would reinterpret
historical positions.

## Valuation modes

Assets use one immutable valuation mode after their first operation:

| Mode | Use case | Operation value |
|---|---|---|
| `MONETARY` | Savings pots and cash-like balances. | `amount` in the asset currency. Quantity and unit price are not used. |
| `UNITS` | Traded assets such as shares, funds and crypto. | `quantity * unit_price`. |

A monetary asset may have an `opening_balance` and its holding product: money already held before the first recorded operation. It appears in the position balance but does not create a bank movement, income, expense, deposit or withdrawal. It can only be changed before the asset has investment operations. Unit-based assets always have an opening balance of zero.

Unit assets instead support an opening quantity and declared unit cost in one
opening product. New nonzero openings require `Asset.opening_date`; the date
cannot follow an existing operation. A dated opening is included only on and
after that date. Incremental migration leaves older unknown dates null rather
than inventing acquisition history. Those openings remain visible with an
unknown-baseline warning; a chart fallback date is presentation context, not
evidence of an acquisition date.

## Operations

Every operation records product, asset, kind, currency, date and optional notes.
An operation with a bank cash endpoint cannot precede that account's known
opening date. Validation runs before the atomic source/ledger save; unknown
legacy opening dates are not inferred and historical conflicts are not rewritten.
Monetary assets use an operation amount; unit-based assets use quantity and unit
price. There is no `title`.

The create/update form progressively reveals the valuation fields from the
selected asset: monetary assets show an amount labeled for the selected operation, while unit-based
assets show quantity and unit price. Deposit, withdrawal and yield labels also describe acquired, withdrawn or earned
quantities, their unit prices and the actual account debit/credit. Bound forms
render the same labels on the server; client transitions update labels and help
names without changing accounting semantics. The selected operation kind similarly
reveals the applicable funding source or withdrawal destination. JavaScript
only enhances disclosure; without it, all fields remain available and the same
server-side ownership and financial validation remains authoritative.

The native **Review financial effect** submit validates the complete operation
and shows its asset value separately from the actual account cash leg or points
consumed. It does not persist the operation, FX evidence, bank movement or
loyalty entry. Save recalculates and revalidates under the normal atomic write
boundary. A preview remains an unsaved operation for departure warnings. The
post-save message links to the current saved effect on the existing editor;
that explanation is not an immutable audit snapshot. Yield explicitly has no
bank movement and fee allocation never changes the shown cash amount.
`tests/test_financial_effect.py` covers the no-write boundary and saved review.

| Kind | Banking requirement | Position effect |
|---|---|---|
| `DEPOSIT` | Exactly one source account or loyalty program; creates a linked bank movement or points debit. | Adds acquired quantity/cost basis. |
| `WITHDRAWAL` | Destination `BankAccount` required; creates linked credit movement. | Removes quantity and records proceeds. |
| `YIELD` | No source or destination account. | Internal growth only. |

A deposit requires exactly one funding source: a `BankAccount`, or a
`LoyaltyProgram` with a positive points amount. A withdrawal always requires a
destination account. Cross-currency operations retain their native cash and
asset amounts and the applied FX snapshot when conversion is available. Missing
rates preserve native data and mark conversion incomplete. The operation and
its required bank or points ledger entry are posted atomically.

Yield is internal: it changes the product's position/value without creating a
bank movement. Remunerated cash contributes to planning availability while held
in the pot; paying a bill from a bank account still requires an explicit
withdrawal to that account. Long-term investment holdings stay outside planning
availability.

For monetary assets, such as savings pots, a yield can be entered either as the
yield amount or as the new total balance. When the total balance is entered, the
application calculates and stores only the difference from the position that
existed immediately before the operation. The form previews the previous
balance, calculated yield and resulting balance before saving. Operations on the
same date use their registration order; no bank movement is created.

Automatic monthly and annual yield calculations are not implemented. Yield
is entered manually; the total-balance option derives the operation amount
from the supplied balance without introducing automatic accrual.

For unit assets, a yield adds the quantity and the value declared at its own
entry price. Replay does not replace that historical value with a later market
price. `cash_amount` always remains the actual bank debit or credit entered by
the owner; position cost calculations never silently change it.

## Weighted cost and editable history

`investments.positions.replay_positions` rebuilds each product/asset position
in `(date, created_at, pk)` order. Unit deposits and unit yields increase
quantity and remaining cost. A withdrawal removes cost at the weighted average
immediately before that withdrawal and records realized proceeds minus removed
cost. A full disposal clears quantity and cost exactly. The same asset in two
products has two independent cost pools; this is a personal accounting model,
not a tax-lot or tax-reporting service.

Unit operations may explicitly mark `fees_in_asset_currency`. This unchecked
choice permits known asset-currency fees to increase acquisition cost or reduce
disposal proceeds. Existing and unmarked fees remain recorded metadata, outside
cost and realized-result calculations, because their currency is unknown. The
interface discloses unapplied fees. Monetary operations cannot apply the
unit-cost fee declaration. Neither choice reinterprets the bank cash
leg or creates a separate fee transaction.

Creation, edits and deletion validate the entire affected chronological replay,
including the old and new product/asset pairs when a record moves. A change that
would leave any later quantity or monetary position negative is rejected. This
protects earlier acquisitions used by later withdrawals and permits valid
out-of-order edits. Invalid legacy sequences produce explicit history errors
rather than invented holdings or returns.

## Valuation

Analytics exposes the exact Decimal-derived monthly values in native tables
beside the charts. Balance/performance rows distinguish historical
reconstruction from the current month and future-dated recorded evidence;
flow rows describe recorded operations, without implying forecast yield.
These tables preserve the charts' scope, period and completeness indicators.

`PriceObservation` stores one positive unit price per owned asset/date, with an
optional local source label. It is available only for unit-priced assets. The
Observed prices screen provides create, edit and confirmed delete actions; existing
quotes for archived assets remain editable, while new choices exclude them.
Quotes do not post bank movements, investment operations or FX evidence, and no
external price feed is contacted.

Valuation uses the latest recorded price on or before its cutoff and multiplies
it by the remaining quantity. Without a usable quote, remaining cost is shown
as an explicit fallback and unrealized gain is unknown. Monetary positions use
their native balance. Cost, local valuation, realized results, recorded yields
and unrealized results are separate amounts. Recorded yields remain part of the
position; they must not be added to valuation a second time.

Portfolio totals are grouped by bank, product, asset class, asset and currency.
Historical operation flows and cost components use captured and reconstructed
FX snapshots; local price valuations use cutoff-date rates. Descriptive
edits retain the snapshot; amount, asset, fee, or date edits refresh it.
Changing the reporting currency does not chain a mutable rate onto historical
evidence; snapshots targeting another base are reported as incomplete.
Current portfolio reads may use a current rate but must label the valuation
date and source.
Missing rates remain explicit and never cause unlike currencies to be summed
directly.

Current portfolio reads are separate from historical charts. A missing opening
rate at the start of a chart window must not mark a currently convertible
portfolio incomplete. Current screens display native currency subtotals, the
conversion date and applied rate/effective date; a partial total is labeled as
such. Zero positions require no FX. Monetary foreign positions also show their
base amount, without replacing the native value.

Chart conversion details identify each opening/operation and the required date.
Rate-registration links preselect the pair/date, never the price. Unknown
operation evidence can be captured explicitly with an unchecked editor choice
after a dated rate exists; it cannot replace captured evidence. Historical
target mismatches explain which reporting currency owns the saved conversion.
Native values need no FX when they already match the selected reporting currency.

`get_portfolio_valuation(user, as_of=None, purpose=None, base_currency=None, *, historical=False, opening_fallback_date=None, conversion=None)` returns
positions and totals with missing-price, missing-FX, unknown-baseline,
unapplied-fee and history-error metadata.
`get_portfolio_series(user, base_currency, periods, purpose=None, *, conversion=None)`
produces dated snapshots for supplied `(year, month)` periods and accepts the
same shared conversion context. `get_portfolio_groups(..., snapshot=None)`
preserves the existing
bank/product/asset grouping interface: unit `balance` is remaining cost, while
`valuation` and `base_value` are explicit valuation fields. Consumers must not
sum signed withdrawal proceeds to infer a remaining position.

Historical cost components consume persisted operation FX evidence. Known
opening dates and dated price valuations use rates available at their requested
date. Native realized gains use disposal-date conversion; the result is not an
attribution of exchange-rate gains across currencies. The shared
`banking.services.ConversionContext` reuses rate lookups within one request;
it does not overwrite captured evidence. Unknown baselines, missing quotes or
conversion evidence prevent a complete performance claim. The application does
not infer percentage, annualized, time-weighted or money-weighted returns from
these amounts.

## Settings and integrity

Investment Settings manages products and assets; bank management links to the
canonical banking screen instead of duplicating it. Referenced banks, products
and assets cannot be deleted. Personal operations remain editable; audit-grade
reversal workflows are out of scope.

The complete catalogue separates products grouped by institution from active and
archived assets. Saved bank colors remain identity markers. Edit and asset
Archive/Restore stay direct actions; less frequent price and deletion actions
use deliberate compact menus. Archiving preserves the stable action identifier
and focus instead of moving the user into a menu after each update.
Institution and position names wrap even without spaces. Catalogue actions
align to the right on phones so their anchored menus stay in view; full record
labels wrap within the opening-product picker. User-facing setup instructions
name the actual Accounts destination rather than the former Banking label.

All forms and services enforce per-user ownership for bank, account, product and
asset choices. Filters cover bank, product, asset, asset class, currency, kind
and date without changing the unfiltered portfolio totals.

Operation date filters use the shared preferred-date controls and inclusive
bounds. Invalid criteria retain their errors and return no results rather than
silently widening the history. They remain GET forms with native submission and
HTMX/history support. Currency, class and dates use a native More filters
disclosure; active criteria and invalid submissions keep it open. Filter swaps
preserve scroll and focus instead of returning to the top of the form.
Position names open the exact product/asset position, with its contextual
operation history and update actions. Institution markers use the saved bank
color without conveying financial meaning. Product-level New operation links preselect only an owned,
explicitly requested product. Asset and operation type still wait for selection.

For valuation limitations and a dated competitor comparison, see the
[2026-10-09 investment review](../reviews/investments-and-pierre-2026-10-09.md).

## Charts

Analyses at `/analytics/investments/`, reached through the primary Analytics
workspace, uses the existing responsive
SVG charts and exact selection/composition data. Its Overall, Portfolio and
Remunerated cash filter scopes both the historical position curve and monthly
deposits, withdrawals and internal yields. Overall includes both purposes;
opening positions remain visible even without operations. It does not include
ordinary bank cash. The position curve uses the latest local price available at
each cutoff, or remaining cost with a missing-price warning. Its recorded
performance table separates valuation, cost, cumulative realized result and
unrealized result. Monthly operation-flow bars retain recorded deposits,
withdrawals and yields with their historical FX evidence. Position value and
results also appear above the portfolio; Prices is the separate local quote editor.
The legacy `/investments/charts/` route redirects to the canonical analytical
destination with its query and fragment context.

Changing the scope immediately applies the filter while preserving each chart's
month window, focus and scroll. The Filter button is the no-JavaScript fallback.
HTMX updates the chart region, including its scope-dependent current valuation
summary and warnings;
ordinary GETs, browser history, keyboard selection and no-JavaScript filtering
remain available. Missing FX warnings appear inside that same region so filtered
or refreshed charts cannot silently lose their incomplete-conversion warning.

Composition links from a position point to the owned product/asset history
through that plotted month's inclusive last day, rather than including later
operations. Opening balances still explain part of the position without
inventing an acquisition operation. Operation editors opened from analyses
retain the scope, both chart windows and the owning-chart anchor for Save/Cancel.

Portfolio and Remunerated cash retain their position tables and contextual links
to the separate Operations page. Operation search/filter/pagination updates only
`#investment-movements`; charts use their own `#investments-charts` region.

## Form keyboard behavior

Record selectors use the shared keyboard-search component. Values and funding wait for the asset and operation type; monetary yields require an explicit input mode. New asset valuation choices begin empty, and opening-position products wait for an opening balance or quantity. Existing operations and invalid POSTs preserve their values and visible errors.

Guided registration, operations, prices and configuration share the compact
finance-entry sheet. Related values/dates use responsive columns; record choices,
funding disclosures and optional notes retain their native/shared controls.
Contextual price, exchange-rate and configuration actions carry a validated
local origin, including the position or selected consultation filters.
Archived-position configuration shortcuts reveal the exact asset row, including
inside the archived disclosure, rather than returning to the page heading.
Observed-price consultation explicitly names its selected asset and offers a
shared searchable asset criterion and native Clear action; the existing owned
asset filter and exact precision remain.

Complete product and asset registrations group institution/purpose, identity,
valuation and existing holdings under native legends. Guided registration keeps
its atomic setup and the operation editor retains separate value and funding
groups. Opening holdings still describe money or units already held; they never
imply an account debit. Position detail separates the registered-value summary
from cost/price evidence and optional configuration explanations.

Deposits first ask whether funding comes from an account or a loyalty program.
Only that record selector is revealed; points wait for a selected program and
unit-asset cash amounts wait for an account. Withdrawals put the destination
before its cash amount. Switching source clears incompatible records and amounts.
The presentation choice is inferred from existing operations and native/legacy
submissions; server validation still requires exactly one valid funding source.
Every error-bearing branch remains available after an invalid POST.
Monetary yield input modes precede their value fields, so Tab proceeds from the
chosen mode to the revealed amount or ending balance and its contextual help.

Optional fees live in Advanced options, which opens for existing fees or errors.
The asset-currency fee checkbox is an explicit declaration and begins unchecked.
For opening unit positions, the unit price waits for a positive quantity and
returns to zero when the quantity is deliberately cleared. Initialization and
browser-history restoration preserve bound values and errors.

Follow the [mandatory shared form contract](../frontend/forms.md#keyboard-and-choice-contract).

## Purpose and cash planning

Products have purpose `INVESTMENT` (the additive migration default) or
`MONTHLY_CASH` (Remunerated cash). Monetary positions in the latter contribute
to planning availability and are shown separately from the investment portfolio.
A monetary asset may occur in different products: purpose belongs to the product,
and the authoritative position is the product/asset pair. A cash product cannot
hold unit-priced assets, including opening positions and historical operations.
Reclassification changes analysis, not the underlying operations or bank ledger.
Product purpose and asset currency/valuation mode cannot change while goal
allocations reference them, including allocations retained by archived goals.
This preserves the denomination and meaning of a saved reservation.

Deposits and withdrawals between an included account and a cash pot are internal
to combined planning resources. They still change the individual bank balance.
Record actual yield as an ordinary yield operation, using an amount or ending
balance. It changes only the pot until redeemed. Historical investment value is
recorded evidence rather than an external live market feed; local observations
and missing-price cost fallbacks identify their date and source explicitly.

Asset deletion is blocked by any nonzero opening-position component or any
operation history, including a fully withdrawn position. The shared deletion
policy covers instance, QuerySet and Admin deletion and rolls back mixed batches.
Products remain protected by operation and opening-position references.

Asset configuration offers Delete for unused assets and Archive for every active
asset. `is_archived` defaults to false for existing and new assets. Archiving is a
reversible, owner-scoped POST that changes catalog and new-operation availability
and hides the asset's current position rows in Portfolio and Remunerated cash.
Empty product and bank groups are omitted from these lists. Opening positions,
operation history, bank/loyalty ledgers, charts and portfolio/planning totals
continue to include the asset. Valuation happens before display filtering, and
the list explains retained totals when archived positions are hidden. Restoring
an asset shows its positions again. Archived assets appear in a native
disclosure with Restore and retain their unique per-user code. Deletion remains
subject to the same protection, including after archiving.

New operation choices and asset shortcuts exclude archived assets. Model
validation rejects creating an operation with an archived asset or changing an
existing operation to a different archived asset. Editing an existing operation
keeps its own archived asset selectable, with its bound values and errors;
historical filters include all assets. Restore before recording any new deposit,
withdrawal or yield. This rule deliberately keeps archiving distinct from
removing holdings or rewriting history.

My investments opens a compact holdings list with registered value and Update.
Positions share one divided surface with aligned name/value/action columns on
desktop and stacked readable rows on phones. Native/base values, valuation
evidence and unknown-opening/history warnings remain associated with each
position. The total is scoped by purpose, before text search; its label and
value details disclose that boundary. Search and the optional purpose filter
reuse the stable consultation rail; History uses the same rail for its existing
criteria. No record fields or financial definitions change with this layout.
Update presents a compact action list with short names and explanatory accessible
descriptions. Save/Cancel retain the existing visible desktop/mobile row anchors.
Cancel links use native navigation so an explicit return fragment is honored
instead of inheriting the boosted shell's heading/top behavior. Native POST
redirects preserve the same validated destination; this does not weaken departure
warnings for edited forms.
Analyses, observations and configuration share the compact presentation but
retain their domain-specific data and form contracts.
The guided Add investment workflow saves an owned institution, product and asset
atomically. It starts purpose and valuation choices empty, asks the user whether
remunerated cash participates in planning, and separates money from units/cost.
The optional classification is chosen before the first operation; the existing
history lock prevents changing it afterward. Unknown classification is stored
as Other and does not invent a financial type. Nonzero opening holdings require
a date and never debit an account. Zero holdings
may retain `opening_product` as their configured placement without an opening
movement or invented cost/date; first-operation actions remain available.

My investments, History, Prices and Setup are direct section tabs. Prices
retains local dated observations, and Setup retains product/asset configuration.
The tabs retain the shared 24px separation from page content and scroll
horizontally on narrow screens without changing native link activation.
Analytics is a separate primary workspace; simulations stay in Plan → Simulations → Yield. The Update
screen chooses contribution, withdrawal, yield or local unit-price observation,
then opens the existing financial form with owned, compatible shortcut context.
Partial valuations, missing prices and unknown opening dates remain visible;
remaining acquisition cost is labelled as cost rather than a market quote.

External market feeds and broker synchronization remain outside the implemented
local scope. Contributions, withdrawals and price updates use ordinary owned
application forms. Local dated quotes and position performance do not turn
simulations into postings.

## Position actions and return context

Position rows/cards expose a value field and a deliberate menu with Contribute,
Redeem, Record yield and View details. The position detail keeps Update, a
contextual chooser that adds Update price for unit positions. Explicit owned product/asset/type shortcuts use
existing server validation and conditional choices. Save/Cancel return to the
originating desktop row or mobile card using its stable anchor, or to the
filtered operation/price history when opened there. Unchanged destinations
without explicit context retain their existing default. Local return URLs never
relax ownership, archived-asset restrictions or generated-operation edit locks.


## Direct value

The value field of a position row posts to `investments:position_value`
(`investments/direct_value.py`). The operation follows the valuation mode:

| Mode | Typed value | Record |
|---|---|---|
| Monetary | New balance | A yield of today for the difference, through the final balance mode of `InvestmentForm`. The same balance records nothing. |
| Units | Unit price | The `PriceObservation` of today. A second value on the same day replaces it. |

A lower monetary balance is refused with the existing message, because a
withdrawal needs its destination account. With HTMX an invalid value stays in
the row with its error, and a saved value refreshes the page through
`position-value-saved`. Without JavaScript the form redirects to the row with a
message.

## Per-position planning participation

`PositionPlanningSetting` stores one owner/product/asset participation flag for
monetary `MONTHLY_CASH` positions. An absent row includes the position, preserving
existing behavior. An excluded positive balance is entirely set aside; its real
balance and operations stay recorded and negative amounts still reduce available
money. The atomic service `investments.services.set_position_planning` validates
owned compatible sources, and changes require a deliberate CSRF-protected POST.
`queries.availability.get_planning_availability` reads the flag. Archiving an asset is a separate visibility
rule and must never be used as an availability exclusion.


## Position appearance

A cosmetic preference belongs to one owned `(user, product, asset)` position,
not to the global asset or to its bank. The same asset can therefore use a
different emoji at another institution. A missing preference displays General
(💰); applying the migration does not backfill or reinterpret financial records.

The guided investment form accepts an optional curated icon. Existing positions
expose Personalization in their detail page, reached by the row icon. The
separate explicit Save POST validates the position, owner and stable icon key;
it does not create operations, change holdings, synchronize cash or alter
planning participation. Native labelled choices remain available without
JavaScript, with selected values and server errors preserved.

The catalogue contains Piggy bank, Emergency reserve, Home, Goal, General,
Investment, Long term, Travel, Education, Vehicle, Vacation and Security.
The label is cosmetic: Emergency reserve does not reserve money, and Home does
not assign a goal. Position identity is consistent in holdings, details,
updates, history and goal sources. Bank headings retain their bank markers.
