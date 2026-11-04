# `queries`

The `queries` app is the typed, owner-scoped read layer of 2.0.0
([R2](../v2/architecture.md#r2-typed-read-layer)). It has no models and no
migrations. It reads the records of one owner and returns frozen result
values. It never writes and never synchronizes the ledger.

## Purpose

- `queries` is layer 6 of `tests/tooling/test_import_layers.py`. It imports
  only layers 1 to 6, and only public names of other apps. It imports no
  sandbox, dashboard or assistant module, and from `planning` only
  `planning.models`, which `MODULE_LAYERS` places in layer 5: the plan records
  import only `core` and `categories`.
- `queries/__init__.py` imports nothing, so Django can load the app list.
  Callers import `queries.reader` and `queries.types`.
- Since package 2.2, Home, both Analytics islands, the chart composition and
  the wealth read model read through one `FinanceReader` for each request.
  The dashboard functions are adapters over it
  ([occurrence readers](dashboard.md#occurrence-readers)). Since package 2.4,
  the planning availability rules are in `queries.availability`
  ([planning availability](#planning-availability)). The planning and sandbox
  readers keep their own implementations until later packages (see
  [Limits](#limits)).

## FinanceReader

`queries.reader.FinanceReader(user, *, today=None, base_currency=None)` is the
entry point.

- `user` must be saved and authenticated. Otherwise the constructor raises
  `ValueError`.
- `today` is the financial date of all reads. It sets every realized cutoff
  and rate date. It defaults to `core.clock.today()`; another type than
  `date` raises `TypeError`.
- `base_currency` is the currency of converted values. An unsupported code
  raises `ValueError`. Without it, the reader reads the preference with one
  SELECT and uses `DEFAULT_CURRENCY` when there is no preference. It never
  calls `UserPreference.for_user`, because that method creates a row.
- `conversion` is one `banking.services.ConversionContext` for the reader.
  Each conversion gives its rate date, so the date of the context is not used.

**Request scope.** A reader belongs to one request and one user. Do not share
it across users or requests. After a write, create a new reader: the reader
keeps each collection that it loaded, and each engine source keeps the values
that its transaction had.

**Lazy loading.** `reader.sources` is a `queries.sources.OwnedSources`. Each of
its collections loads with one SQL query when a read first needs it, and is
then kept. The invoices with their payments use two queries.

| Collection | Content |
|---|---|
| `accounts`, `accounts_by_id`, `account_ids`, `banks` | Bank accounts in model order, with their banks |
| `debit_cards`, `credit_cards`, `categories` | Dictionaries by primary key; each card has its owned account |
| `transactions` | Transactions in model order (`-date, -created_at`), with category, account and cards attached; `load_splits()` adds the split rows with one more query. The R4 rows (amount changes and month overrides) are attached too: the `with_schedule_flags` annotation is in the same SELECT, and the rows of flagged transactions add at most two queries ([recurring commitments](transactions.md#recurring-commitments)) |
| `confirmation_sources` | The transactions that require confirmation of each month (R4). A filter of `transactions` when that collection is loaded; otherwise one `EXISTS` query first, so an owner without such a source does not load the transactions |
| `credits`, `report_items` | Invoice credits; the transactions followed by one `InvoiceCreditOccurrence` for each credit |
| `loyalty_purchases`, `reward_iof` | Points purchases in any direction; reward redemptions with IOF, with `has_iof_transaction` |
| `investment_cash_legs` | Deposits and withdrawals of investment products |
| `invoices` | Card invoices with settlement movement and payments |

A read filters these supersets in Python with its own predicate. A filter of a
loaded tuple keeps the SQL order.

`reader.report_sources` is a `queries.occurrences.ReportSources` over
`report_items`. It builds the engine source of each transaction once. It also
keeps a *month cache*: the occurrences of each reference month that a read
already expanded, and the category allocations of each occurrence already
read. A later read expands only the reference months that are not cached.
`reader.daily_balances` holds the daily movement totals of the accounts and
the manual obligations of each date.

**No writes and no synchronization.** Some results read derived rows:
`balances`, `availability`, `invoices`, `card_debt` and the closings of
`forecast`. Page loads call the read-only
`transactions.services.read_ledger_state`, and the triggers of
`transactions.ledger_state` keep the rows current
([synchronization boundary](../architecture.md#request-time-synchronization)). `spending`, `income` and `commitments` read only the engine and
the stored sources.

**Results.** Each result is a frozen dataclass. It contains only ids, codes,
dates, `Money`, `RecordText`, `Completeness`, `Period` and tuples of other
results. It never contains a model instance, so reading a result never runs
a query. `to_json()` returns the fields in order.

## Types

`queries/types.py` imports only the standard library and `core.currencies`.

**`Money(amount, currency)`.** An exact amount in one currency.

- `amount` must be a finite `Decimal`, and `currency` a supported code.
  Floats, integers and strings raise `TypeError`, so no value is converted
  silently.
- The read layer never quantizes. Stored amounts have two decimal places, and
  sums start at `Decimal('0.00')`. A value converted with a direct rate is
  `amount × rate`, with an 8-place rate. A value converted with an inverse
  rate is `amount / rate`, which can have 28 significant digits or a positive
  exponent, for example `Decimal('4E+2')`. Some banking values are already
  rounded to cents: availability and commitment values.
- `==` compares values, so `Money(Decimal('1.0'), 'BRL')` equals
  `Money(Decimal('1.00'), 'BRL')`. Exact tests compare `(str(amount), currency)`.
- `+`, `-` and unary `-` work only within one currency; another currency
  raises `ValueError`. `rounded(places=2)` rounds half up, for display only.
- `to_json()` is `{'amount': str(amount), 'currency': currency}`. `str()` keeps
  the exponent, so `Money.from_json()` gives the same `as_tuple()`.
  `format(d, 'f')` would change `4E+2` to `400` and `0E-10` to `0.0000000000`.

**`RecordText(value)`.** Text from a record, such as a category, bank, card or
program name. R2 marks it as untrusted, because a user typed it. `str()` gives
a plain string, so templates escape it. `to_json()` is
`{'record_text': value}`.

**`Period(months)`.** The months of a read, as first days, in addition order:
1 to 1200 unique months. `Period.month(year, month)` has one month.
`Period.window(first, count)` is ascending, as dashboard `_window`.
`Period.trailing(last, count)` is descending from `last`, as the rolling-year
reads. `first` and `last` are the earliest and the latest month. The order is
part of the value: a converted value can have 28 digits, the Decimal context
rounds each sum, and another order can change the last digit.

**`Completeness`.** The evidence that a result lacks. Each field is a sorted
tuple without repeated values.

- `missing_currencies`: currency codes without an exchange rate. An amount
  without a rate is None, never zero.
- `unknown_opening_accounts`: ids of accounts with a nonzero opening balance
  and no opening date.
- `partial_months`: months after the end of stored projections
  (`transactions.projection.projection_horizon`).
- `complete` is true when all fields are empty; `merge()` returns the union.

**Other types.** `Basis` (`payment`, `statement`) and `Breakdown` (`category`,
`instrument`, `recurrence`) are `StrEnum` values. `OwnershipError` is a
`ValueError` with one constant message (see [Ownership](#ownership)).
`Result.to_json()` changes a Decimal to its `str()`, a date to ISO text, an
enumeration to its value and a tuple to a list. Another type raises
`TypeError`. A field with the `JSON_OMIT_DEFAULT` metadata is left out when
its value equals its default. Fields added to existing results use it, so the
JSON of a result without the new data does not change: `AccountBalance.expected`
and `CommitmentRow.status` (R4). The reader snapshot therefore stays the same
for owners without R4 rows.

## Spending bases

Terms:

- The *reference month* of an occurrence is the month that receives it on the
  statement basis (`schedule.Occurrence.reference_month`): the statement month
  for a credit card, the event month otherwise.
- The *payment month* is the month of its cash payment: the month of the due
  date of its statement for a credit-card item, and the reference month for
  another item (`queries.occurrences.payment_month`).
- The *realized date* of a payment-basis item is the later of its cash date
  and its economic date (`queries.occurrences.realized_date`).

`Basis.STATEMENT` is the current rule of Home and Analytics. `Basis.PAYMENT`
applies D1 and A8 of the [owner decisions](../v2/README.md#confirmed-owner-decisions)
and [assumptions](../v2/README.md#working-assumptions). D1 defines monthly
spending as the card invoices paid in the month plus the spending paid without
a card. The payment basis reads "paid in the month" as "due in the month" (A8,
Q1): a card statement counts in the month of its due date, also when the owner
pays it late or in parts, and also when a credit is posted after the due date.
The cash that moved is in `invoices()`: `paid` and `remaining`. The plan
remainder of package 4.1 takes its "paid so far" part from these fields
([calculation rules](../v2/plan-area.md#calculation-rules)).

| Item | Statement basis | Payment basis |
|---|---|---|
| Account, PIX or debit-card item | Month of its cash date | The same month |
| Card purchase, installment, fixed card item | Statement month | Month of the statement due date |
| Invoice credit (negative) | `CardInvoiceCredit.reference_month` | Due month of that statement |
| Points purchase or legacy reward IOF on a card | `CreditCard.statement_month(date)` | Due month of that statement |
| Points purchase or legacy reward IOF on an account | Month of its date | The same month |

**Realized through `through`.** On the statement basis an item counts when its
economic date is on or before `through`; an invoice credit has its posting
date. On the payment basis it counts when its realized date is on or before
`through` (Q2). A current-bill choice can put a due date before the purchase,
so the due date alone is not sufficient.

**Rate date.** `queries.valuation.rate_date(month, event, today, through)`
replaces the deleted dashboard `_activity_rate_date`. `month` is the basis
month. `event` is the economic date on the statement basis and the realized
date on the payment basis (Q3). With `through`, the date is the earlier of
the month end and `through`. Without it, a realized amount of a started month
uses the earlier of the month end and today, and other amounts use the month
end.

**Bank costs.** Points purchases (direction credit, with a cash amount) and the
IOF of reward redemptions without a generated IOF transaction. They are part of
`total` but never of a breakdown row
([coverage of expense breakdowns](dashboard.md#coverage-of-expense-breakdowns)).

**Rules for edge cases.**

- A manual-settlement card counts its whole statement in the due month, in
  either settlement mode (Q1). `invoices()` shows the confirmed `paid` and the
  `remaining` amount.
- A statement whose credits exceed its purchases keeps the signed sum in its
  due month (Q4).
- A legacy installment row on an account has the source date as its cash date
  for every installment. The payment basis uses its reference months, so both
  bases count one installment in each month (Q5).
- A December 9999 statement that is due in January 10000 has no payment month.
  It is left out of the payment basis without a completeness flag (Q6).
- Without card sources, both bases give the same result.

**Worked example** (synthetic; a card that closes on the 25th and is due on
the 5th of the next month; BRL):

| Input | Statement basis | Payment basis |
|---|---|---|
| Card purchase on 10 October, 100.00, Food; PIX on 12 October, 30.00, Transport; card purchase on 27 October, 50.00, Food | October 130.00 (Food 100.00, Transport 30.00); November 50.00 | October 30.00; November 100.00 (Food); December 50.00 (Food) |
| The same input, read through 4 November and through 5 November | — | November 0.00, then 100.00 |
| Card purchase on 10 October, 100.00, Food; credit of 20.00 for October, posted on 30 October; points purchase on the card on 15 October, 40.00 | October: Food 80.00, bank costs 40.00, total 120.00 | November: Food 80.00, bank costs 40.00, total 120.00 |
| 100.00 in 3 installments on 10 October | October 33.34, November 33.33, December 33.33 | November 33.34, December 33.33, January 33.33 |

## Methods

The methods of `FinanceReader`. "Equals" means equal `str()` of each Decimal
and equal row order on the demo, benchmark and R1 matrix fixtures, unless the
row says otherwise. The dashboard names are those of package 2.1, when the
dashboard had its own copies. Package 2.2 recorded the reads of the demo and
the benchmark in a JSON snapshot before it deleted those copies
(`queries/tests/test_reader_snapshot.py`, `queries/tests/data/reader_snapshot.json`);
the snapshot test now replaces those comparisons. Package 2.4 removed the
comparisons of `queries/tests/test_cash_equality.py` with the dashboard
adapters (balances, open invoices, card debt and the two forecasts), because
each compared a read with an adapter over the same read. The recent card purchases of
the benchmark owner with a card due on the 5th were added after the deletion,
so that its recorded months differ between the bases; a test checks their
monthly totals against amounts calculated by hand.

| Method | Result | Equals |
|---|---|---|
| `spending(period, basis=Basis.PAYMENT, by=None, *, through=None)` | `Spending`: `sources_total`, `bank_costs`, `total`, `rows`, `rows_total`, `completeness` | Statement basis: the `performance` expenses of `get_dashboard_summary` (full month and through the cutoff); the summary category rows; `expenses_by_category` of `get_account_evolution`; `get_expenses_by_instrument` for one month and the rolling year; the expense side of `get_instrument_activity`; `get_expenses_by_recurrence`. Payment basis: see below |
| `income(period, by=None, *, through=None)` | `Income` | The `performance` income; `get_income_by_account`; the income side of `get_instrument_activity` |
| `balances(as_of=None, *, projected=False)` | `Balances` with `AccountBalance`, `InvoiceObligation` and `ExpectedOccurrence` rows | `get_ledger_snapshot(user, as_of, projected=..., forecast_from=today)` for owners without [expected occurrences](#expected-occurrences) |
| `expected(as_of=None)` | `ExpectedOccurrences` with `ExpectedOccurrence` rows | New in package 3.1; see [expected occurrences](#expected-occurrences) |
| `availability(as_of=None)` | `Availability` with `AvailableAccount` and `CashPot` rows | `queries.availability.get_planning_availability`; `available_total == available_bank + redeemable_pots` (A4) |
| `invoices(*, open_only=True, card_id=None)` | `Invoices` with `InvoiceRow` rows | The `open_invoices` of the summary; with `open_only=False`, the order of `InvoiceListView` |
| `card_debt(as_of=None)` | `CardDebt` with `CardDebtRow` rows | `dashboard.wealth.card_debt`; the `debt_total` and `card_credits` of `wealth_snapshot` |
| `commitments(start_month=None, months=12, *, basis=Basis.PAYMENT)` | `Commitments` with `CommitmentRow` rows; `status` is the occurrence status of a transaction row | The rows of `sandbox.planning.commitment_snapshot`, in any base currency |
| `forecast(months=6, *, start=None, accounts=None, adjustments=(), basis=Basis.PAYMENT)` | `Forecast` with `ForecastMonth` rows | On the statement basis: the `outlook` of the summary and the months of `get_account_evolution` |
| `plan_month(month=None)` | `PlanMonth` with `GoalContribution`, `DueItem`, `LimitRow` and `NextInvoice` rows | New in package 4.1; see [month plan](#month-plan). `paid + due` equals the payment-basis expenses of the Home month (R9) |
| `goals(*, include_archived=False)` | `GoalPlans` with `GoalPlan` and `GoalSource` rows | New in package 4.1; see [goal plans](#goal-plans). `backed`, `declared` and `remaining` equal `planning.services.goal_progress` |
| `account_paths(start, end)` | `AccountPaths` with `AccountPath`, `PathPoint` and `DayAvailable` rows | New in package 4.1; see [month plan](#month-plan) |
| `for_currency(currency)` | Another `FinanceReader` with that base currency | It shares `sources`, `report_sources` and `daily_balances`, so it adds only exchange-rate reads |

Other public reads of `queries.spending` and `queries.forecast`:

- `month_flows(reader, month, basis, *, through=None)` returns the income and
  expenses of one month in the loop order of the old dashboard
  `_monthly_totals`. `forecast` and the dashboard month rows use it.
- `investment_flows(reader, months, missing, *, through=None)` returns the
  investment deposits and withdrawals of the months as Decimals.
- `instrument_activity(reader, period, basis=Basis.PAYMENT)` returns
  `InstrumentActivity`: the expenses and income of each account or card
  (`ActivityRow`), in *first-touch order*, the order of the first item with a
  nonzero amount across expense and income items. Ranked rows of `spending`
  and `income` cannot give this order, and it decides the ties of the
  Analytics ranking. Bank costs are not in these rows.
- `bank_cost_sources(reader, month, basis, missing, *, through=None)` returns
  the `BankCostSource` rows of one month: each points purchase or legacy IOF
  that `bank_costs` adds, with its model name, id, program name, date and
  value. The chart composition lists them as Bank costs.
- `instrument_key(item, *, income)` returns the row key of an item.

### Expected occurrences

An *expected occurrence* is an occurrence with status `EXPECTED`: a month of a
recurring source that requires confirmation and has no confirmation yet
([R4](transactions.md#recurring-commitments)). The status does not depend on
the date. Synchronization never posts it, so it never changes recorded cash.
An expected occurrence is *awaiting confirmation* when its cash date is before
the `today` of the reader.

- `reader.expected(as_of=None)` returns `ExpectedOccurrences(as_of, rows,
  completeness)`: the expected occurrences with a cash date on or before
  `as_of` (today by default), in transaction order and then month order. Each
  `ExpectedOccurrence` has `transaction_id`, `key`, `account_id`, `title`
  (`RecordText`), `flow`, `reference_month`, `cash_date`, `native` (a positive
  amount in the account currency) and `awaiting`. The amounts are native, so
  `completeness` is complete. The transaction-list notice, phase 4 attention
  items and the checkpoint warning of R8 read it.
- `balances(as_of, projected=True)` with `as_of` on or after today adds each
  expected income and subtracts each expected expense when
  `max(today, cash_date) <= as_of`, as it does for a manual obligation. The
  applied rows are in `AccountBalance.expected`; `recorded_native` does not
  include them. A recorded balance (`projected=False`) never includes them.
  Overdue expected income therefore also counts from today
  (design 3.1, risk 1; package 4.1 can exclude it from the cash remainder).
- In `spending`, `income` and `month_flows`, an expected occurrence counts in
  its basis month as scheduled. With `through`, it is never realized:
  `queries.occurrences.realized_by` is False for it, whatever its date.
- `commitments` rows keep their key, `transaction:{id}:recurring:YYYY-MM` of
  the economic month, and carry `status`.
- `DailyBalances.expected_occurrences(through_month)` expands each source of
  `OwnedSources.confirmation_sources` over
  `Window.months(confirmation_start, through_month)` once for each month and
  keeps only the `EXPECTED` occurrences.

`InvoiceObligation.reference_month` is the statement month of a manual
obligation. The chart composition labels an obligation as `CardInvoice` does:
`<card name> - YYYY-MM`.

Breakdown rows (`BreakdownRow`) have the key `category:{id}`, `cc:{id}` (credit
card), `dc:{id}` (debit card), `account:{id}` or a recurrence bucket:
`installment`, `fixed` or `one_off`. A result has all rows: shares, the top
rows, "Other categories" and translated bucket names stay in the dashboard.
`rows_total` keeps the sum order of the reader that it copies: categories in
ranked order, instruments in the order of their first item, buckets in the
order installment, fixed, one-off.

**Payment basis.** Home and the default Analytics view read this basis since
package 2.2. It equals:

- `snapshot_total(commitment_snapshot(user, start, month_basis='payment_date'), month)`
  when every row is in BRL, because the snapshot converts each row at today's
  rate and rounds it to cents. The benchmark (both card variants), the demo from
  its own month and a BRL owner with credits, points purchases and IOF are
  tested.
- The cash-plan consumption of
  `calculate_cash_flow(capture_snapshot(user, cutoff, months, currency='BRL'))`
  after the cutoff: the full month for later months, and the full month less
  the part realized through the cutoff for the cutoff month. This holds only
  for automatic cards whose statements are not negative and whose credits are
  all posted on or before the due date (see the next list).

**Differences that stay.** The tests record these differences:

- The commitment snapshot converts foreign rows at today's rate. On the R1
  matrix, the USD fixed source gives a difference of 5.00 in each month.
- The commitment snapshot puts all installments of a legacy account row on the
  source date (Q5).
- The cash plan floors a negative statement at zero (Q4). It moves the
  remaining amount of an overdue manual invoice to its first month, without a
  date; the payment basis counts that statement in its due month (A8).
- The planned settlement of the cash plan subtracts only the invoice credits
  posted on or before the due date. The payment basis counts every credit of
  the statement in the due month, and realizes a later credit on its posting
  date.
- The stored `budget_progress` results
  (`queries/tests/data/budget_progress_reference.json`, captured before
  package 4.5 removed the function) are not on the payment basis. They are a
  statement-basis cross-check: the rows of the budget's category family,
  rounded to cents, equal `actual` (through today) and `forecast` for a budget
  in the base currency. In a future month `actual` is 0 by rule.

## Month plan

`queries.plan` answers "How much can I still spend this month?" of the
[Plan area](../v2/plan-area.md#calculation-rules). The terms are those of the
[Plan area terms](../v2/plan-area.md#terms). `FinanceReader.plan_month(month)`
returns a `PlanMonth`; amounts are in the base currency, except `target`
(its own currency) and the limit rows (the limit currency).

- `paid` is `spending(Period(month), PAYMENT, through=min(today, month end)).total`.
  `due` is the rest of the month's payment-basis spending. In the current
  month, `due` also contains the remainder of manual invoices due before the
  month (invariant 3, decision D4-10) and the expected expenses of earlier
  months that wait for confirmation (decision D4-09).
- `due_items` are the unrealized occurrences of the month: card occurrences
  grouped by card and payment date into one `invoice` row, other items as
  `expense`, `expected` or `awaiting` rows, plus `overdue_invoice` and
  `bank_costs` rows without a date. Their sum equals `due`.
- `plan_remainder` is the target (converted on the earlier of today and the
  month end) minus `paid` minus `due`.
- `account_paths(start, end)` gives, for each bank account, the projected
  balance (`balances(day, projected=True)`) on each date of
  `queries.ledger.change_dates(reader, start, end)`: the start and every date
  on which a projected balance can change. The earmark of a day is
  `min(requested, max(balance, 0))`, where `requested` is the larger of the
  manual reserve and the active goal allocations; an account outside planning
  earmarks all of its positive balance, as in
  [planning availability](#planning-availability). `days` holds the sum of the
  available money of all accounts. `daily_complete` is False when an overdue
  manual obligation or an occurrence that waits for confirmation has no real
  payment date in the path.
- `cash_remainder` is the lowest available money from today (a future month:
  its first day) to the month end, minus `earlier_contributions` and
  `unreserved_contributions`. When the path is not complete, it uses the
  month-end value and `lowest_point` is None.
- `unreserved_contributions` holds the unreserved planned contributions of
  the month. For the current month, each goal gives
  `GoalPlan.unreserved_this_month`. For a future month, the plan earmarks the
  contributions cumulatively, as decision D4-07 does for the Next months
  baseline: through month *n* months after the current month, a goal earmarks
  `min(unreserved_this_month + n × contribution, remaining)`.
  `earlier_contributions` is the part of that amount for the months before
  the month (zero for the current month); the rest is the month's
  contribution. This rule is a deviation of the fix round of package 4.1;
  the design did not state it.
- `left_to_spend` is the lower of the two remainders; `limited_by` is `cash`
  or `plan` (`cash` on a tie). Without a target it is the cash remainder (A1).
  With a target that needs a missing rate, the plan remainder is None, so
  `left_to_spend` and `limited_by` are None too.
  A past month has no cash values and no Left to spend (decision D4-21).
- `limits` use one reader in the limit currency (`for_currency`, decision
  D4-16) and the payment-basis category breakdown, summed over the category
  and its descendants: `used` through today, `due` for the rest of the month
  (decision D4-01). The breakdown is read only when a limit applies.
- `next_invoices` holds, for each card, the first open invoice due after the
  month: `so_far` is its stored amount and `counts_in` the month of its due
  date (A8).
- A value that needs a missing rate is None, never zero, and the currency is
  in `completeness`.

## Goal plans

`queries.goals` holds the goal backing rules that package 4.1 moved from
`planning.services` (`goal_sources`, `goal_backing`; the planning names stay
as adapters) and the typed `FinanceReader.goals()` read. A `GoalPlan` has the
amounts in the goal currency:

- `backed`: the allocations that the positive source balances cover;
  `remaining = max(0, target − backed)`.
- `reserved_this_month`: `min(reserve memo, backed)` when the memo month is
  the current month (decision D4-02), otherwise zero.
- `first_month`: the current month while `reserved_this_month` is less than
  the contribution, otherwise the next month.
- `months_until_target`: the months from `first_month` to the target month,
  both included; `required_monthly = remaining / months_until_target`,
  rounded up to the cent (decision D4-20).
- `months_needed = ceil(remaining / contribution)`;
  `projected_month = first_month + months_needed − 1`.
- `status`: `reached`, `on_time`, `late` (with `months_late`), `no_plan`
  (no contribution), `no_date` (no target date) or `partial` (a source
  without an exchange rate; the plan values are then None).

`GoalPlan.unreserved_this_month` is the contribution minus
`reserved_this_month`, at least zero and at most `remaining`. The reader keeps
the result of each `include_archived` value, and reads the source balances
from `availability()`.

## Planning availability

`queries.availability` holds the planning availability rules. Package 2.4 (R7)
moved them there: `get_planning_availability` from `banking.services` and
`reserved_by_source` from `planning.services`. The names and results did not
change. The module gives one calculation in two forms:

- `get_planning_availability(user, as_of=None, *, conversion=None)` returns a
  dict whose rows contain model instances. The bank pages and
  `planning.monthly` render these rows. `reserved_by_source(user, as_of=None)`
  returns the named goal reserves that it applies.
- `FinanceReader.availability()` returns the typed `Availability` result.
  New callers use this form.

The rules are in [banking availability](banking.md#monthly-planning-availability)
and [goals](planning.md#financial-goals-and-existing-cash).

## Query budgets

SQL queries of a fresh reader with `base_currency` given, on the benchmark
fixture (BRL, one account, one automatic card, no splits, credits, loyalty,
investments or manual invoices):

| Call | Queries | Loads |
|---|---|---|
| `spending(...)` with `by` None, `INSTRUMENT` or `RECURRENCE`, either basis, any period | 8 | accounts, debit cards, credit cards, categories, transactions, credits, points purchases, IOF |
| `spending(..., by=CATEGORY)` | 9 | + split rows |
| `income(...)` | 6 | the first six loads |
| `month_flows(...)` | 8 | as `spending` |
| `balances(as_of)` | 3 | accounts, daily totals, the movement owner check (Q13) |
| `balances(as_of, projected=True)` with `as_of` on or after today | 6 | + the payment check of manual invoices, manual obligations, the `EXISTS` check of `confirmation_sources` (R4) |
| `availability()` | 8 | the movement owner check, then 7 of `get_planning_availability` |
| `invoices()` | 4 | accounts, credit cards, invoices, payments |
| `card_debt(as_of)` | 9 | the first five loads, points purchases, credits, invoices, payments |
| `commitments(start)` | 8 | as `spending` |
| `forecast(6)` | 13 | the spending loads, investment legs, daily totals, the movement owner check, the payment check, obligations |
| The Home sequence on one reader | 23 | spending (full, through and categories), income, `balances(today)`, `forecast(6)`, `invoices()`, `availability()` |
| `plan_month()` on data set S of the Plan area, with one limit | 27 | the spending loads, split rows, availability, goals, the paths, the target, the limits and invoices; at most 35 (design-4 of package 4.1) |

The pages of package 2.2 have exact budgets on the benchmark with a card due
in the next month (`dashboard/tests/test_basis_query_budgets.py`): Home 28
queries, Analytics 19 on both bases, the monthly part 19 and the reports part
18. These numbers include the session, the user, the ledger state and the
template context.

- Without `base_currency`, add one query for the preference.
- Each exchange-rate lookup adds one or two queries for each distinct
  `(currency, rate date)`, because `ConversionContext` caches each lookup.
- A second call on the same reader issues no query for spending, income,
  balances, `availability` on the same date, invoices, card debt, commitments
  and forecasts.
- The movement owner check runs once for each reader. `balances` and
  `availability` share it, so the Home sequence needs 7 queries for
  `availability` after `balances`.
- The budgets do not grow from 60 to 240 benchmark sources.
- R4 rows cost no query without rows: the `with_schedule_flags` annotation
  is in the transaction SELECT. Transactions with amount changes or overrides
  add at most two queries for the whole collection. The `EXISTS` check of
  `confirmation_sources` runs only when a projected balance needs it before
  the transactions are loaded; on Home, Analytics and in `forecast` the
  transactions are already loaded, so their budgets do not change.
- After `spending(Period.window(month, 6))`, each read of a month inside that
  window calls `schedule.expand` 0 times. A payment-basis read also needs the
  reference month before its first month.

`queries/tests/test_spending_equality.py` and
`queries/tests/test_cash_equality.py` fix these numbers. An increase needs a
reason in the test.

## Ownership

Each collection of `OwnedSources` checks its links when it loads. A link to a
record of another owner raises `OwnershipError`, and the whole read fails. The
message is constant and contains no id, title or amount.

The checked links are:

- transaction → account, debit card, credit card and category; split →
  category; card → account; account → bank;
- amount change and month override (R4) → owner: a row whose `user` differs
  from the owner of its transaction or from the reader's user;
- invoice credit → card and category;
- invoice → card; payment → account and user; settlement movement → account
  and user;
- points purchase → program, funding account and funding card; a points
  purchase with a cash amount and no funding instrument;
- redemption → IOF account and IOF card;
- investment → source account and destination account;
- a movement of the owner on an account of another owner, and a movement of
  another user on an owned account (Q13). `balances`, `forecast` and
  `availability` refuse them;
- a manual obligation on a card of another owner, and a payment of a manual
  invoice of the owner with another user or on an account of another owner.
  Projected `balances` and `forecast` check all these payments, also the
  payments that settle a whole invoice.

An argument that names a record that the owner does not own also raises
`OwnershipError`: `invoices(card_id=...)` and `forecast(accounts=...)`.

## Limits

- Package 2.2 deleted the dashboard copies of these rules (`_ReportItems`,
  `_ReportSources`, `_transactions`, `_CreditMonth`, the valuation helpers,
  `_monthly_totals`, `_banking_expenses_for_month`, the breakdown helpers,
  `_investment_cash_flows`, the computation of `get_ledger_snapshot` and
  `dashboard.ledger_read.LedgerReadContext`) and the private alias
  `_opening_balance_as_of` of `banking.services`. `dashboard/tests/test_read_layer_adapters.py`
  fails when one of them comes back.
- The dashboard adapters default to `Basis.STATEMENT`, the basis of their
  callers before package 2.2; the views always give the basis.
- `InvoiceRow.status` is calculated as of the reader's today with
  `banking.settlements.invoice_state`, not read from the stored column
  ([invoice state](banking.md#invoice-state)). A selection with a manual
  invoice adds one query for the owner's future credits.
- `availability` maps the dict of `get_planning_availability` in the same
  module. The bank pages and the Budgets outlook still read that dict.
- Category rows are the categories as allocated, without a roll-up to parent
  categories (Q17). Package 4.1 adds families for limits.
- A nonempty `forecast(adjustments=...)` raises `ValueError`. Package 4.2 (R6)
  defines adjustments.
- Row order depends on unique `(date, created_at)` values of transactions
  (Q12). A later package can add `-pk` as a tie-breaker.
- A card points purchase dated in December 9999 on or after the closing day
  raises `ValueError` from `CreditCard.statement_month`, as in the dashboard.
- `commitments` selects payment-basis rows by the month of the cash date, as
  the snapshot does. For a legacy installment row on an account this differs
  from `spending` on the payment basis (Q5).
