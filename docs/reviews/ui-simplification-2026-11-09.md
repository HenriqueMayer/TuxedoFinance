# Interface simplification — 2026-11-09

The owner asked for a simple application that is easy to use. This record lists
the changes in the working tree of `feat/planning-and-project-evolution`. Nothing
was committed.

## Changes

- **Navigation.** The order is Home, Analytics, Transactions, Accounts,
  Investments, Plan.
- **Plan.** The tabs are This month, Sheet and Goals. The Sheet replaced Next
  months, the saved-scenario list, Compare with current data and the salary
  calculator. Their addresses redirect. Earlier drafts stay readable.
- **Sheet.** It opens with live data. Cell edits, manual rows and a CLT row are
  simulated. Save writes one `ScenarioDraft` and no financial record.
- **Transactions.** Quick add in the list, and a row edit of title, amount, date
  and category.
- **Investments.** A current-value field in the list. Other operations are in
  the row menu.
- **Accounts.** Accounts show in the bank list, with a balance check in the row.
- **Home.** Month performance moved to Analytics. Available for planning stays
  in Accounts only.

Guides: [planning](../apps/planning.md#sheet),
[transactions](../apps/transactions.md#quick-add),
[investments](../apps/investments.md#direct-value),
[banking](../apps/banking.md#accounts-in-the-bank-list).

## Defect found by the browser catalogue

A long account name without spaces widened the Accounts page to 1,616 px in a
1,280 px window. The preview list had an automatic grid column. It now uses
`minmax(0, 1fr)`, and the name wraps.

## Behavior decisions to review

- A saved sheet follows live data and stores only its changes. A change whose
  source no longer exists is dropped with a notice. This replaces "use current
  data".
- This month no longer has the Monthly spending and Goals this month blocks.
  Reserve now stays on the goal detail.
- A monetary value lower than the balance is refused in the list. The owner
  records a withdrawal instead.

## Validation

All checks used isolated settings and disposable databases. The installation
database and server were not used.

| Check | Result |
|---|---|
| Complete browser catalogue, 704 tests | 660 passed, 38 failed, 6 skipped |
| The 11 specs with those failures, after the fixes | 101 passed |
| Complete Django suite with coverage | 1,769 tests passed, 1 skipped; 96% branch coverage |
| Django system check and migration drift | Passed; no changes detected |
| Tooling tests | 84 Python tests passed |
| Preview tests | 32 passed |
| Documentation links | 97 documents, 0 unresolved references |

Of the 38 failures, 2 came from the Accounts defect above. The other 36 were
specs that expected the earlier interface.

## Limits

- The complete catalogue did not run again after the last fixes. Only the 11
  specs with failures ran again. After that run, the changes were one CSS rule,
  one template class and these specs.
- Screens were inspected on desktop in the light theme and on a phone in the
  dark theme, with disposable demo data. Not every screen was inspected in both
  themes at both widths.
- No Docker build, upgrade from 1.0.0 or `migrate` on a copy of real data ran.
- `static/js/sandbox.js` still holds salary-row code that no template uses.
