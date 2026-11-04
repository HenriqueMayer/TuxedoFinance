# Planning and saved scenarios

The `sandbox` app holds the calculation rules of the Plan calculators
(`sandbox.services`, `sandbox.forms`, `sandbox.tax_rules`, `sandbox.planning`),
the private draft model (`ScenarioDraft`) and the [scenario
registry](#scenario-registry). Package 4.5 removed the old Simulations pages
of `/sandbox/`. Their route names stay as 302 redirects with the query, for
GET, HEAD and POST (decision D4-13): `/sandbox/` opens the salary calculator,
`/sandbox/simulation/` the yield calculator, `/sandbox/drafts/` and
`drafts/compare/` the saved scenarios, and each old draft route the scenario
with the same identifier ([old routes](planning.md#old-routes)).
Calculations read financial sources without synchronizing or posting ledger
entries. Only an explicit save or delete changes the user's `ScenarioDraft`
records.

## Salary calculator

`/planning/calculators/salary/` gives the CLT net of an ordinary month minus
the owner's own deductions (decision D4-11). It has no expense forecast and no
Save; package 4.5 removed the month field, the month arrows and the default
rows of the old salary workspace.

Enter in a field calculates: a hidden first submit button with the Calculate
action receives implicit submission, so Enter does not add a deduction row.
A visible result is an unsaved simulation result (`data-unsaved-preview`).
Leaving the page opens the shared departure dialog
([navigation guide](../frontend/navigation.md#previous-screen-continuity-and-balance-ranges)).
"Use this amount in Next months" carries the net amount in its URL
(`data-carries-result`), so it opens no dialog.

`commitment_snapshot` (`sandbox/planning.py`) stays as the reference of the
queries equality tests (decision D4-26) and as the stored forecast of archived
budget drafts. New forecasts used the economic reference month, matching the
Report: credit-card installments and recurring expenses belong to their
statement month. It reads the transaction rows from the
[occurrence engine](transactions.md#occurrence-engine) over 13 reference months,
from the month before the selected month. The row keys stay
`transaction:{pk}:installment:N`, `transaction:{pk}:recurring:YYYY-MM` (the
event month) and `transaction:{pk}:once`, because saved drafts and their
overrides use them. Archived drafts keep their captured month basis.

Up to 20 deductions may be added. Each row accepts either BRL or a percentage
(0–100) of the gross monthly salary, not of the remainder after other
deductions. Percentages use Decimal arithmetic and each result is rounded to
cents. The result subtracts those amounts from the ordinary monthly CLT net
salary. Negative remainders stay visible. Invalid rows are
retained for correction, and add/remove controls work through ordinary POSTs
without JavaScript.

CLT deductions are automatic: progressive employee INSS up to its ceiling and
IRRF with the more favorable legal/simplified deduction and the 2026 reduction.
The result displays gross salary, INSS, IRRF and ordinary monthly net salary.
The optional Adjust CLT parameters disclosure accepts dependents, legally
deductible alimony, transport cost (employee deduction capped at 6% of gross),
food, health and other payroll deductions. All default to zero. Alimony reduces
the legal IRRF base and is withheld from net pay exactly once. Food, health and
other deductions only reduce take-home pay, not the monthly IRRF base.
Parameters survive errors and row changes; invalid fields reopen the
disclosure, including without JavaScript.

The tax brackets disclosure below the result shows the tables of the current
inputs; nothing is saved. The INSS highlight is the marginal
gross-salary band (the last band also represents salaries above the ceiling);
lower portions remain taxed progressively. The IRRF highlight uses the calculated
taxable base after the more favorable deduction, not gross salary. A separate
gross-income table explains the 2026 reduction and shows the applied reduction.
Highlights use text as well as color, and official source links are included.
The settings and bracket disclosures retain their state through HTMX updates.
The plan does not add vacation pay, thirteenth salary or employer FGTS to a normal month.
The UI explicitly identifies the 2026 rule set, also when projecting another year;
it does not claim to have that other year's tax table. The source tables are
[INSS](https://www.gov.br/inss/pt-br/direitos-e-deveres/inscricao-e-contribuicao/tabela-de-contribuicao-mensal)
and [Receita Federal](https://www.gov.br/receitafederal/pt-br/assuntos/meu-imposto-de-renda/tabelas/2026),
verified on 2026-09-27.

Budget drafts saved with calculation version 1 retain their gross-based result
in the read-only archive; version 2 drafts use CLT. Percentage expenses use
gross salary in both versions. "Use this amount in Next months" fills one
what-if income; the calculator does not add the hypothetical salary to real
bank balances. Tests: `planning/tests/test_calculators.py` and
`sandbox/tests/test_salary_rules.py`.

## Drafts and privacy

`ScenarioDraft` stores owner, name, kind, input payload, created/updated times
and the version, revision and base month of the [scenario registry](#scenario-registry).
Payloads include schema/calculation versions, original input format,
completion state and an optional dated expense snapshot. Valid values have a
canonical representation; invalid input remains recoverable. Incomplete drafts
are allowed but never display a projected total as if calculation succeeded.

Saved scenarios are listed at `/planning/months/scenarios/`. Only Next months
saves a new draft (kind `cash_flow`); salary and yield drafts of earlier
versions open as read-only archives with Delete only (decision D4-12). Draft
duplicate and compare were removed. All lookups are owner-scoped. There is no
autosave: a calculation never saves. As elsewhere in the app,
shared presentation context may initialize missing user preferences; it does not
create financial records.

## Investment simulation

The simulator accepts currency, opening balance, first month, duration (1–120 full
months), an effective monthly or annual rate and recurring contributions and
withdrawals. A table allows per-month overrides; an empty cell uses the default,
and zero explicitly overrides it.

Inputs are grouped in reading and Tab order: starting balance/currency and
starting month/duration, rate period/rate, then monthly movements. The starting
month uses the native month picker. The rate period precedes the rate, whose
label specifies monthly or annual; changing
it reinterprets the entered effective rate rather than converting it. Monetary
labels reflect the selected currency. Optional keyboard-accessible duration
shortcuts select 6, 12, 24 or 60 months, retain focus and reuse the same validated
1–120 month field and live calculation. Native forms keep all parameters editable.
Duration shortcuts stay beside the starting month and duration fields.
Individual-month overrides remain in a native disclosure, with a visible note
explaining empty cells and explicit zeros. The disclosure opens for saved
overrides, validation errors or a native Update month rows action.
With JavaScript, changing duration updates rows immediately. Temporarily excluded
rows retain edits but are hidden and disabled; extending the duration restores them.
The server still validates and calculates only the submitted duration.

`/planning/calculators/yield/` (`?goal=<id>` fills the inputs from a goal of
the owner) has no Save (decision D4-12). Results lead with totals; the monthly
breakdown is an optional disclosure whose open state survives live
recalculation. Overrides and calculation remain usable without JavaScript.

For each month, yield is calculated on its opening balance and rounded to cents.
Contributions and withdrawals occur at month end, so a contribution earns from
the following month. Annual rates use Decimal compound equivalence,
`monthly = (1 + annual / 100) ** (1 / 12) - 1`. Results show opening and closing
balances, contributions, withdrawals and estimated yield. Non-finite values,
unsupported amounts and withdrawals exceeding available funds are rejected.
Taxes, inflation, CDI and real market returns are not inferred.

JavaScript recalculates only the result region, preserving the active input and
viewport. The Calculate button remains a complete no-JavaScript path. Simulations
never create investment operations, bank movements or categorized transactions.
The simulator does not fetch market prices, apply a real holding's quote history,
run an agent or evaluate free-form formulas. Local dated price observations and
actual position valuation belong to [Investments](investments.md#valuation), not
this hypothetical scenario. External feeds remain outside the approved scope.

## Interaction contracts

The calculators show the Plan section tabs with Next months as their owning
section. Departing a calculator with a result still uses the shared
unsaved-work confirmation; changing pages never saves a scenario.

Forms reuse shared fields, native short choices and help popovers. Dates follow
the user's DMY/MDY preference; month controls display the browser's locale and
submit `YYYY-MM`, independently of that preference. Invalid month text is
rendered as a text field after a rejected submission, so it remains recoverable. ISO dates remain the storage and technical contract.
Salary and yield entry sheets share the compact finance-entry layout, with
related fields in two columns on larger screens and one on phones. Deduction
rows retain their amount-versus-percentage controls and explicit removal.
Override and result tables use labelled keyboard-scrollable regions. Draft
identifiers stay unlocalized above 999.
Follow the [form and keyboard contract](../frontend/forms.md#keyboard-and-choice-contract),
[question-mark help contract](../frontend/navigation.md#question-mark-help), and
[viewport-preservation contract](../frontend/navigation.md#preserve-the-users-location).


## Captured cash-flow plans

`ScenarioDraft.Kind.CASH_FLOW` adds a version1 payload without reinterpreting
older salary/yield payloads. The form is owned by
[Planning](planning.md#cash-planning); the [cash engine](#cash-engine)
(`planning/cash_engine.py`) owns read-only capture, snapshot comparison and
pure cash calculation. Saved scenario listing, comparison and deletion retain
ownership checks. The cash-plan migration only extends choices. No reset or
destructive data migration is required.

`CashCapture` held short-lived, owner-bound copies of captured sources for the
old cash workspace (`sandbox/cash_captures.py`, removed in package 4.5). Next
months captures again on each request, in memory (decision D4-08), so nothing
writes this table now. The model, migration `0003_cashcapture` and old rows
stay; they are not drafts or financial records, and a saved plan keeps its
own snapshot.

## Cash engine

Package 4.2 of the 2.0.0 plan moved the cash engine from `sandbox/cash_flow.py`
to `planning/cash_engine.py`. The engine reads its sources through
`queries.sources.OwnedSources` ([ownership](queries.md#ownership)). A reference to
a record of another owner still rejects the capture with the message "A
financial source has inconsistent ownership. Review it before planning."
`sandbox/cash_flow.py` only re-exports the public names (`capture_snapshot`,
`calculate_cash_flow`, `compare_snapshots`, `plan_months`, `plan_start`,
`snapshot_start`, `MAX_EVENTS`, `MAX_ADJUSTMENTS`). Each name is the same
object as in the engine. The old path stays until the gate benchmark no longer
runs on the d46f6bd archive. New code imports `planning.cash_engine`.

The move did not change a result. `sandbox/tests/test_cash_engine_move.py`
compares the snapshots (without `captured_at`), the `calculate_cash_flow`
results and the `compare_snapshots` results with
`sandbox/tests/data/cash_engine_golden.json`, which was recorded before the
move. The fixtures are the owner of `test_cash_flow.py`, the demo user and the
R1 characterization matrix. `capture_snapshot` stays at 16 SQL statements or
fewer on the benchmark fixture.

`account_checks(snapshot, result, *, default_account_id=None)` is an
addition. It replays a `calculate_cash_flow` result for each account and
returns, for each month (`YYYY-MM`), one `AccountCheck` for each account of
the snapshot:

- `opening`, `closing`: the cash of the account; the closings of all accounts
  add up to the closing of the month.
- `earmark`: `min(requested, max(closing, 0))`, where `requested` is the
  reserve of the account plus the reserve additions of the scenario.
- `available`: `closing - earmark`. The earmark is limited per account and the
  engine limits the reserve against the total cash, so the sum of the account
  amounts can be lower or higher than the engine `available`. Example: account
  A has 100.00 with a 300.00 reserve and account B has 400.00. The engine gives
  500.00 - 300.00 = 200.00; the accounts give (100.00 - 100.00) + 400.00 =
  400.00. No field shows the reserve that an account does not cover.
- `lowest`, `first_shortage_date`, `first_shortage_amount`: from the
  end-of-day cash of the account, or `None` when the daily path of the month
  is incomplete.
- `daily_complete`, `complete`: an account without an exchange rate for its
  opening balance or reserve is incomplete, and its amounts are `None`.

Scenario events and reserve additions have no account. They belong to
`default_account_id`, else to the account with the most cash at the cutoff.
A monthly consumption target replaces the pending consumption in that
account. `calculate_cash_flow` does not change: it still limits the reserve
against the total cash of all accounts, at month end only.

## Scenario registry

`sandbox/scenarios/` reads saved drafts of each kind. `REGISTRY` maps the
stored kind to an object with these operations:

- `load(draft)`: checks the owner and the shape, and returns the upgraded
  payload. A draft that it cannot read raises `ValidationError`, so the caller
  can show it as unsupported instead of a server error.
- `upgrade(payload)`: returns a new payload with the defaults of old shapes.
  It never changes its argument and never saves.
- `calculate(user, payload)`: returns one `ScenarioResult` (`month`, `opening`,
  `inflow`, `outflow`, `closing`, `available`, `currency`, `complete`,
  `missing_currencies`, `checks`) for each month, or an empty tuple when the
  saved input is incomplete.
- `legacy_result(user, payload)`: returns the result in the format of the old
  views, for the read-only archive.

| Kind | Calculation | Rules for old shapes |
|---|---|---|
| `cash_flow` | `calculate_cash_flow` on the frozen snapshot; `available` is the sum of `account_checks` (D4-06) | Missing or `null` adjustments mean no assumptions. A snapshot without `start_month` keeps its cutoff-month layout. The snapshot owner must be the draft owner. |
| `budget` ("Salary calculation") | `calculate_monthly_plan` with the saved expense snapshot | `calculation_version` 1 is the gross-based result. A missing `month_basis` means `payment_date`. An invalid planning month uses the current month for the expense rows and gives no result. The currency is `payload['currency']`, else BRL. A draft without a snapshot has no expense rows; it never reads current records. |
| `yield` | `simulate_yield` with the saved inputs | A negative monthly yield is an outflow. |

The operations never write to the database. The payload fixtures of
`sandbox/tests/data/scenarios/` hold one draft for each old shape, with the
result that the old views gave before the move (package 4.5 removed those
views; the golden results stay as recorded).

`ScenarioDraft` has three more fields. `schema_version` copies the version of
the payload. `revision` starts at 1. The scenario editor of the Plan area
(`planning:scenario_detail`) posts the revision that it opened; a save with
another revision, or with no revision, gets HTTP 409 and keeps the posted
inputs, and a successful save adds 1 (D4-24). No other view reads it.
`base_month` is the first month of the scenario: the
`start_month` of a cash-flow snapshot (the cutoff month when `start_month` is
missing or not valid), the planning month of a salary calculation or the start
month of a yield simulation. It is `None`
when the saved input has no valid month. Migration `0004_scenario_revision`
adds the fields and changes the label of the stored kind `budget` to "Salary
calculation" (the stored value does not change). Migration
`0005_scenario_versions` fills the fields in batches and never changes a
payload or `updated_at`; its reverse operation does nothing.

### Saved scenarios in the Plan area

The Plan area reads saved drafts only through the registry
([Planning guide](planning.md)):

- `/planning/months/scenarios/` lists the drafts of every kind.
- A `cash_flow` draft opens as a what-if scenario on its frozen snapshot.
  Its months and accounts always come from the saved inputs; a posted scope
  does not change them. "Compare with current data" (`planning:scenario_compare`) captures the
  current records in memory and shows `compare_snapshots` and the available
  money of both; it writes nothing. "Use current data" captures again for
  the scenario; only Save stores it.
- A `budget` or `yield` draft opens as a read-only archive with its
  `legacy_result`. It has Delete only (D4-12). A draft that `load` refuses
  shows as unsupported, with Delete. The archive does not include the
  calculator result partial (`planning/calculators/_simulation_result.html`),
  because its identifiers make `previous-workspace.js` ask before departure;
  an archive has nothing to save.
- A new what-if scenario stores the existing payload shape. Its
  `adjustments['reserves']` start with the baseline earmarks of the planned
  goal contributions, whose identifiers start with `plan-goals-`; the
  scenario keeps them frozen. The fingerprint that Save compares covers the
  capture and these earmarks, so a goal change after the page was shown
  also gets the review with HTTP 409.
- The calculators (`/planning/calculators/salary/` and `/yield/`) are
  stateless and save no draft.

The old `/sandbox/` routes redirect to these pages (package 4.5).

The product assistant and its consultation/simulation tools have been removed.
Saved drafts and calculations remain available through their ordinary
application workspaces. The former
[assistant integration boundary](../assistant/consultation.md#saved-cash-plan-boundary)
is retained as historical reference.
