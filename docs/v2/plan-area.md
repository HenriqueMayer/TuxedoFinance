# Plan area in 2.0.0

**Status:** Design record. The concept is owner decision D2 in the [2.0.0 plan](README.md).
Assumptions A1–A10 apply. The current behavior is in the
[Planning guide](../apps/planning.md).

**Change on 2026-11-09:** The owner asked for a simpler Plan. The Sheet tab
replaced Next months, the saved-scenario list, Compare with current data and the
salary calculator. This month no longer has the Monthly spending and Goals this
month blocks. The sections below on those screens record the earlier design.

## Questions the area answers

1. How much can I still spend this month?
2. Am I within my category limits?
3. How much do I save for each goal, and when do I reach it?
4. What happens in the next months, and what if something changes?

## Terms

- **Bank cash:** the opening balance of an account plus its effective movements.
- **Earmark:** money that is marked for a purpose but does not move. A goal
  allocation and a manual account reserve are earmarks. On one account, the two
  overlap: the larger amount counts, not the sum.
- **Available money:** bank cash of the accounts that take part in planning,
  minus earmarks. Earmarks are limited to the positive balance. Cash pots show
  separately as money that can be redeemed (A4).
- **Monthly spending:** the card invoices paid in the month plus the spending
  paid without a card (D1). This is the payment basis.
- **Spending target:** the monthly spending that the owner plans. It repeats
  every month until the owner changes it (A2).
- **Category limit:** the maximum spending for a category in a month, on the
  payment basis. It includes subcategories. It repeats until changed (A2).
- **Plan remainder:** spending target − spending paid so far in the month −
  spending still due in the month.
- **Cash remainder:** the lowest projected available money from today to the
  end of the month, after the planned goal contributions that are not yet
  reserved.
- **Left to spend:** the lower of the plan remainder and the cash remainder.
  Without a spending target, it is the cash remainder (A1).
- **Goal contribution:** the amount that the owner plans to earmark for a goal
  every month (A3).
- **Baseline:** the projection from recorded and recurring sources only.
- **What-if change:** a hypothetical change on top of the baseline. It never
  creates financial records.
- **Attention item:** a condition that needs a decision, for example a category
  over its limit, a goal behind plan or a projected cash shortage.

## Routes

| Route | Screen | Methods |
|---|---|---|
| `/planning/` with optional `?month=YYYY-MM` | This month | GET |
| `/planning/edit/?month=YYYY-MM` | Edit plan: spending target, category limits, goal contributions | GET, POST |
| `/planning/sheet/` | Sheet: month-by-month simulation on live data, saved sheets | GET, POST |
| `/planning/months/scenarios/<id>/` | Read-only archive of earlier drafts | GET, POST (delete) |
| `/planning/goals/` and the current goal routes | Goals | GET, POST |
| `/planning/calculators/yield/` | Yield calculator | GET, POST |
| `/planning/attention/settings/` | Thresholds for attention items | GET, POST |

Section tabs: This month, Sheet, Goals. The yield calculator has no tab.

Old routes redirect and keep their query:

| Old route | New route |
|---|---|
| `/planning/budgets/` | `/planning/` |
| `/planning/cash/<id>/` | `/planning/months/scenarios/<id>/` |
| `/sandbox/` | `/planning/sheet/` |
| `/sandbox/simulation/` | `/planning/calculators/yield/` |
| `/sandbox/drafts/` | `/planning/sheet/` |
| `/planning/signals/` | `/planning/` |
| `/planning/tools/` | `/planning/sheet/` |
| `/planning/months/`, `/planning/calculators/salary/` | `/planning/sheet/` |

Duplicate and price-increase checks move to a review list in Transactions (A6).

## Screens

The sketches use synthetic data set S from [Acceptance journeys](#acceptance-journeys).
Values after November are illustrative only.

### This month

```
Plan  [This month]  Next months  Goals        November 2026 < >   [Edit plan]
+-------------------------------------------+------------------------------------+
| LEFT TO SPEND IN NOVEMBER   (projection)  | ATTENTION                          |
| BRL 200.00                                | Restaurants 640.00 of 600.00       |
| Limited by cash. The plan allows 300.00.  |   [Open]  [Acknowledge]            |
| Lowest point: 200.00 on 20 Nov            +------------------------------------+
| [How this is calculated]                  | STILL DUE IN NOVEMBER              |
+-------------------------------------------+ 15 Nov  Card A invoice  1,800.00   |
| MONTHLY SPENDING           plan 5,000.00  | 20 Nov  Rent (PIX)      1,200.00   |
| paid 1,700.00 | due 3,000.00 | left 300.00| --      Emergency fund    500.00   |
| Card A next invoice so far: 650.00        +------------------------------------+
| (due 15 Dec, counts in December)          | GOALS THIS MONTH                   |
+-------------------------------------------+ Emergency fund: 500.00 planned,    |
| CATEGORY LIMITS             used / limit  |   0.00 reserved   [Reserve now]    |
| Groceries      820.00 / 1,000.00  180 left|                    [All goals]     |
| Restaurants    640.00 /   600.00   40 over|                                    |
+-------------------------------------------+------------------------------------+
```

Phone reading order: section tabs, month, Left to spend (with the limiting
value, the lowest point and Edit plan), Attention, Still due (first three
items), Monthly spending with the next card invoice, category limits as cards,
Goals, then the explanation.

Empty states:

- No bank account: one setup step with a link. The rest of the screen does not
  render.
- No spending target: Left to spend uses the cash remainder and offers
  "Set a spending target".
- No category limits: one line with "Add a limit".

### Edit plan

One native form for the selected month:

- Spending target, with "From this month on" (default) or "Only this month".
- Category limits: add, change or remove, with the same choice of scope.
- Goal contributions for active goals.

Save writes plan settings only. It never writes transactions, movements or
allocations.

### Next months

```
Baseline (live data)    What if: none    [Add a change]   [Saved scenarios]
Month       Opening   Income  Spending   Closing   Earmarks  Available  Check
Nov 2026   4,000.00     0.00  3,000.00  1,000.00     800.00     200.00  ok
Dec 2026   1,000.00 6,000.00  4,600.00  2,400.00   1,300.00   1,100.00  ok
```

- The baseline uses live data (A10). The first month starts after the cutoff,
  as in the current cash plan.
- What-if changes: net income, extra expense, monthly spending replacement,
  earmark addition, and replacement of selected recorded income. They use the
  current preview contract: POST, a 350 ms delay and a native Recalculate button.
- The Check column shows per-account shortages. Consolidated cash does not prove
  that each paying account has funds.
- On phones, each month is a card. The what-if panel follows the cards and shows
  one summary line, for example "Available at end of Dec: old → new".
- Save scenario is explicit. A saved scenario keeps its capture date and offers
  "Compare with current data".

### Goals

```
Goal             Backed        Target     Per month   Projected   Status
Emergency fund   300.00   6,000.00 Oct 27   500.00    Oct 2027    on time
Trip               0.00   3,000.00 Jun 27      —        —         no plan
```

The goal detail adds: the required monthly amount for the target date, the
projected month for the planned contribution, the backed sources and
"Reserve now".

### Calculators

- Salary: the current CLT calculation. "Use this amount" opens Next months with
  the net value in a what-if field. Nothing saves automatically.
- Yield: the current yield simulation. From a goal, it opens with the goal's
  target and contribution.

## Calculation rules

All amounts come from the shared engine and read layer in
[Architecture](architecture.md). No screen calculates its own forecast.

1. **Monthly spending (payment basis).** Paid so far: spending without a card
   that is effective from the first day of the month to today, plus invoice
   payments made in the month. Still due: later spending without a card in the
   month, plus unpaid invoices due in the month.
2. **Category spending.** Spending without a card counts in the month of its
   cash date. Card purchases count in the month in which their invoice is due
   (A8). Split allocations keep their exact cents.
3. **Plan remainder** and **cash remainder** as in [Terms](#terms). If a month
   has an undated obligation (for example an overdue invoice), the daily path
   is incomplete. The cash remainder then uses the month-end amount and the
   screen shows a warning.
4. **Goal projection.** Remaining = target − backed amount. With a monthly
   contribution greater than zero, months needed = remaining ÷ contribution,
   rounded up. Required monthly amount = remaining ÷ months until the target
   date. Status is "on time" when the projected month is not later than the
   target month. A missing exchange rate makes the result partial; it is never
   zero.

## Financial invariants

The redesign keeps these rules.

1. Monthly spending stays on the payment basis. A card purchase counts when its
   invoice is paid.
2. Paying an invoice is never a second expense.
3. No invented payment dates. A monthly spending amount has no payment day, so
   daily balances for that month are not shown. An overdue invoice belongs to
   the first planned month.
4. Known invoice debt stays visible above a spending target and at the end of
   the plan.
5. Earmarks reduce available money, not cash. The next month opens with closing
   cash, not with available money.
6. On one account, a manual reserve and goal allocations overlap: the larger
   amount counts. Earmarks are limited to the positive balance. Shortfalls stay
   visible.
7. Goal allocations earmark existing positive balances only. They are validated
   for the owner, released on archive and checked again on restore.
8. Cash pots, investments and loyalty points are not bank cash.
9. Category limits are not reservations. Subcategories are included, category
   branches must not overlap, and transfers are excluded.
10. A missing exchange rate is never zero. Totals show as partial. Saved
    scenarios keep their frozen rates.
11. Planning never writes financial records. Previews, attention items and
    scenarios never post transactions, movements or allocations.
12. A saved scenario changes only through explicit review. A stale save is
    refused with HTTP 409.
13. Internal transfers in the same currency net to zero. Exchange differences
    are shown, not counted.
14. Dates are calendar days in the financial time zone (A11). Balances are end
    of day.
15. Every read is limited to the owner.

## Data migration

| Existing data | 2.0.0 change |
|---|---|
| `CategoryBudget` | New nullable `end_month`. A data migration sets `end_month = month` on every existing row, so each keeps its single-month meaning. New limits are open-ended by default. Overlap validation covers month ranges. A one-time notice says that limits now compare with payment-basis spending. Amounts do not change. |
| Spending target | New model: owner, start month, optional end month, currency, amount. |
| `FinancialGoal` | New nullable `monthly_contribution`. |
| `GoalAllocation` | No change. |
| `ScenarioDraft` | Schema and revision fields (see [Architecture](architecture.md#r6-one-scenario-model)). Cash-flow drafts open as saved what-if scenarios. Salary and yield drafts become a read-only archive. The display label "Monthly plan" becomes "Salary calculation"; the stored kind does not change. |
| `SignalSettings`, `SignalDecision` | Keys do not change. Acknowledged overspend items can show once more because the spending basis changes. |
| `CashCapture` | No change. |

No migration deletes data. The documentation update covers the requirements
FR29, FR31–FR33 and FR42, sections 5.7–5.8 of the
[requirements](../product-requirements.md), the
[interface map](../interface-map.md) and the owning guides.

## Acceptance journeys

**Synthetic data set S.** These values are made up for tests.

- Today is 2026-11-10. The currency is BRL.
- Account "Checking" has 4,000.00. Goal "Emergency fund" (target 6,000.00 by
  2027-10-31) has 300.00 allocated from it. There is no manual reserve.
- Card A closes on day 5 and is due on day 15. Its November invoice of
  1,800.00 is unpaid. Card A purchases since 5 Nov total 650.00.
- Rent of 1,200.00 is paid by PIX on day 20.
- Spending without a card paid since 1 Nov: 1,700.00.
- Salary of 6,000.00 arrives on day 5 of each month.
- Spending target: 5,000.00. Planned goal contribution: 500.00 per month.

| ID | Steps | Expected result |
|---|---|---|
| J1 | Open Plan. | November shows available now 3,700.00, still due 3,000.00, planned contribution 500.00, cash remainder 200.00 (lowest point 20 Nov) and plan remainder 300.00. Left to spend is 200.00, "limited by cash", marked as a projection. No financial or draft row is written. |
| J2 | Record a 100.00 PIX expense today. Then record a 100.00 Card A purchase. | After the PIX expense, Left to spend is 100.00. After the card purchase, November stays 100.00 and the next invoice changes from 650.00 to 750.00, labelled "counts in December". |
| J3 | Add a Restaurants limit of 600.00 "from this month on" with 640.00 spent. Open December. | November shows "40.00 over" and an attention item with source links. December shows the same limit without a copy step. A change "from December on" leaves November unchanged. |
| J4 | Open Goals. Change the contribution from 500.00 to 400.00. | Before: 300.00 of 6,000.00, required 475.00 per month, planned 500.00, projected October 2027, on time. After: projected January 2028, three months late. |
| J5 | Select "Reserve now". Save. Then repeat with an amount above the balance. | The editor opens with Checking and 800.00. After Save, available now is 3,200.00 and Left to spend stays 200.00. The amount above the balance is refused. Cancel changes nothing. |
| J6 | Reproduce the cash-plan example of [project evolution](../reviews/project-evolution-2026-10-31.md). Then add 500.00 spending on 30 Nov, a 900.00 invoice due 1 Dec and the salary on 5 Dec. | First: closing 1,400.00, available 1,200.00, next opening 1,400.00. Then: first shortage on 1 Dec at −400.00, with the account name. |
| J7 | Replace the recorded salary from January 2027 with 6,500.00, with explicit selection. Save the scenario. Reopen it on a later day. | The what-if column shows +500.00 each month. The reopened scenario shows its capture date and "Compare with current data". The baseline does not change. |
| J8 | Use a 390 × 844 viewport in English and Brazilian Portuguese, light and dark themes. Then disable JavaScript. | Left to spend is in the first viewport. The reading order is as specified. There is no horizontal scroll at 320 px. The last action is above the bottom navigation. Without JavaScript, the month change (GET), Edit plan (POST) and Recalculate work. |
