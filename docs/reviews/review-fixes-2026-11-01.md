# Review fixes for planning and recording — 2026-11-01

This working-tree change follows a read-only review of
`feat/planning-and-project-evolution` at HEAD `7d09d22`. The owner authorized
the corrections on this branch without commit, push or publication. The
personal database, environment files, credentials and backups were not used
or changed. All validation used disposable installations and synthetic data.

The owner confirmed the monthly spending definition: card invoices paid in the
month plus spending paid without a card. The calculation already used this
cash-payment definition, so only its label and explanation changed.

## Changed behavior

### Cash plan calculation and storage

- Capture loads each owned account, bank and card once and attaches them to
  sources. Category and instrument ownership is checked against owned ID sets.
  Editor URLs are resolved only for events that stay inside the plan. Invoice
  history of unselected accounts and incurred amounts of settled history are no
  longer calculated.
- Forms submit a signed, owner-bound reference to a `CashCapture` row instead of
  the serialized snapshot. Each owner keeps at most 30 rows, none older than
  seven days. Saved drafts keep their own snapshot; pruning never changes them.
  Migration `sandbox.0003_cashcapture` is additive.
- **Contract change:** opening a plan now stores or reuses one private capture
  row. Before this change, the plan GET and preview issued only `SELECT`
  statements. Tests now assert that the only write is to
  `sandbox_cashcapture`; no financial record, preference or draft is written.
- A month-end cutoff starts the plan with the following month. Snapshots
  without `start_month` keep their original layout. An overdue invoice without
  a payment day belongs to the first planned month.
- A new, unsaved plan without hypotheses recaptures a changed date, month count
  or account selection directly. Plans with hypotheses and saved plans still
  require Update sources and Apply reviewed sources.
- `planning/cash_views.py` separates load, row addition, source review,
  calculation, save and context building into named functions.

### Cash plan interface

- Results open with a summary: available money and closing cash at the plan
  end, lowest known daily cash, first projected shortage and months needing
  attention. When a month has no daily dates, the lowest-cash label says that
  it covers only months with dates.
- The month table is the primary result, with localized month names. Phones
  show each month as a labelled card and omit zero secondary flows. The month
  selector was removed. Month-end bars replace the dashed lines.
- The monthly target is labelled Monthly spending. Its help popover explains
  the card-invoice and non-card definition.
- A saved plan captured before today shows its capture date and a Check for
  changes action.
- Category budgets are only in the Budgets section. Older
  `/planning/?month=YYYY-MM#budgets` bookmarks redirect there.
- Plan section tabs wrap below 480px. Before, the fifth tab stayed outside a
  320px viewport after keyboard focus.

### Transaction recording

- One success message per save carries the effect-review link.
- Review financial effect follows Save, Save and record another, Cancel and Add
  category, so Enter in a field still saves.
- Duplicating a split transaction states that the copy uses only the main
  category.
- Credit-card purchases, installment plans and monthly recurrences show their
  effect automatically. The bound form is posted with `X-Effect-Preview: 1`;
  the server returns only the effect section and never saves through that
  header. Account and PIX entries keep the static explanation, and the native
  submit remains the no-JavaScript path.

## Validation

### Performance

`scripts/benchmark_reporting.py` gained two operations: `cash_capture` (the
pure capture function) and `cash_plan` (`GET /planning/?new=1`, rolled back
after each sample). The baseline ran the same harness against an extracted copy
of the pre-fix working tree; the implementation ran on the changed tree. Both
used ten warm serial samples per operation on the synthetic five-year fixture.
Times are milliseconds.

| Sources | Operation | Median | p95 | SQL | Writes |
|---:|---|---:|---:|---:|---:|
| 1,000 | Capture | 164.4 → 112.7 | 209.2 → 153.0 | 12 → 16 | 0 → 0 |
| 1,000 | Plan page | 242.1 → 316.8 | 329.4 → 389.8 | 26 → 32 | — → 2 |
| 10,000 | Capture | 1,442.7 → 700.2 | 1,515.9 → 708.1 | 12 → 16 | 0 → 0 |
| 10,000 | Plan page | 1,598.2 → 835.6 | 1,823.6 → 849.6 | 26 → 32 | — → 2 |

At 10,000 sources, the median capture fell 51% and the plan page 48%. The
1,000-source plan-page value was an outlier: two repeated runs with twenty
samples measured medians of 232.0 and 249.5 ms, close to the 242.1 ms baseline.
The page cost beyond capture rose from about 78 ms to about 120–135 ms at that
size, from capture storage and the new results layout. The two plan-page writes
are the private capture insert and its retention update; baseline write counts
were not recorded. The baseline JSON was in a temporary directory that was
cleared before this record was written; its values above were copied from the
session output. The final JSON is under ignored
`.local/reviews/2026-11-01-review-fixes/`.

### Checks

- Django: the complete isolated suite passed 1,010 tests in 543.5 seconds; aggregate line/branch coverage was 95%, above the 70% gate. The four automatic-preview regressions were added afterwards; the `transactions` app suite then passed 120 tests.
- `manage.py check`, `makemigrations --check`, Ruff F rules excluding F401,
  `git diff --check`, 16 JavaScript unit tests and the documentation checker
  (108 documents, 1,035 references, none unresolved) passed. CSS was rebuilt.
  The PT-BR catalogue has no untranslated or fuzzy active entries and compiled
  with format checks.
- Browser: 176 passed and 2 skipped in the Planning, Transactions, retired
  features, Planning catalogue, investment effect-preview and chart-evidence
  specs (178 cases). The cash-plan spec includes a new case for direct
  recapture and keyboard focus. After the automatic effect preview was added,
  the three transaction specs passed again (24 cases, including two new
  light/dark cases that assert no save request is sent). Desktop and 390px phone screenshots in both
  themes were inspected.

### Browser tests corrected

The first broad run had 26 failures. Some came from these changes: an exact
success-message match, a removed Plan month view and a budget bookmark origin.
Others also failed on the pre-fix tree, confirmed by running the same specs
there: Plan navigation expected four tabs instead of five, a recurrence test
did not expect Save and record another, and a goal test matched both the shared
error summary and the field error. These tests were updated. The fifth Plan
tab outside a 320px viewport was a real defect and was fixed with wrapping tabs.

## Limits

- Performance numbers are synthetic, serial, warm samples on one machine; they
  are not latency guarantees or a production load test.
- The full repository browser catalogue was not run; the scoped browser lots
  are listed above.
- Future-dated account entries do not trigger the automatic effect preview;
  their effect is the date already shown in the form.
- OAuth grant revocation and removal of the retired assistant vault remain the
  owner's decision. A final migration that drops the retired assistant tables
  remains future work.
- No commit, push, merge, release or remote CI is part of this delivery.
