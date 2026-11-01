# Planning and project evolution — 2026-10-31

This working-tree implementation starts at `7d09d22` on
`feat/planning-and-project-evolution`. It preserves that commit's Node security
update. No commit, push, merge, release or publication is part of this delivery.
The developer's database, environment, credentials and backups are not reset;
validation uses disposable installations. The supplied spreadsheet image is a
workflow reference, not a tax-calculation source or imported financial record.

## Delivered behavior

- Plan opens a captured bank-cash projection or the latest explicitly saved
  cash plan. Monthly consumption targets, net-income installments, extra
  expenses and reserve additions are editable without posting real operations.
  Explicit source refresh, source identity conflicts and version-checked saving
  protect saved assumptions. The existing monthly budget workspace remains
  available with its reference-month semantics.
- Historical goal details honor creation cutoffs. Financial Admin paths without
  canonical operations are inspection-only. Transfer corrections reconcile two
  legs atomically and retain notes-only FX evidence; imported/reconciled sources
  cannot be silently rewritten.
- Transaction continuation/duplication, field-linked error summaries, native
  operation-effect previews and setup guidance reduce entry and recovery work.
  Charts disclose composition controls, positive-category shares/remainders,
  equivalent data tables and recorded/projected status.
- Financial projection is shared by normal synchronization and cash capture.
  Analytics partials calculate their own region. Ledger reads and asset hashes
  are request-owned; authenticated scripts are separated from public assets.
- The [operation catalogue](../operation-catalog.md) and
  [development-agent catalogue](../development-agents.md) define implementation,
  correction and ownership boundaries. Fifteen local adapters inherit model and
  permissions; fresh-session evidence distinguishes discovery from execution.

## Financial interpretation

Cash is the combined value of selected bank accounts. A positive consolidated
amount does not guarantee that each paying account has funds; an actual
transfer may still be required. Hypothetical reserves do not create real goal
allocations. Cross-currency internal transfers remain outside income/consumption;
a difference between captured and reference FX is explained within other flows,
without a third movement or duplicate addition.

The opening includes movements through its explicit cutoff. Paid installments
are not repeated. Only future occurrences of a recurring schedule enter the
plan. Monthly targets have no invented payment dates, even when the target
equals the original total. Daily amounts mean end-of-day cash, not an invented
intraday ordering. Debt at a historical horizon remains visible when its known
payment is later. Missing FX and unknown dated openings remain explicit limits.

## Validation record

Validation uses isolated temporary installations through the repository's npm
and Python entry points. No personal database or existing developer server is
used. The final Django run passed 1,364 tests in 364.343 seconds. Its aggregate
branch-coverage gate passed at 95.35%; the separately enumerated application-only
diagnostic was 91.21% combined, 93.12% statement and 85.34% branch coverage across
194 files. Python hashes stayed unchanged during the run, and the diagnostic
copy preserved the original measurement. See [coverage policy and evidence](../coverage-baseline.md).

The final ancillary checks passed: 45 Python tooling tests, 26 JavaScript unit
tests, Django system checks, migration drift check, version consistency and
Ruff F-rule checks excluding F401. CSS was rebuilt; the PT-BR catalogue was
extracted and compiled with format checks and no untranslated or fuzzy active
entries.
The final documentation check covered 106 documents and 1,061 local references
with none unresolved. `git diff --check` passed. HEAD remains `7d09d22`; all
delivery changes are uncommitted and unstaged on the requested feature branch.

Browser checks cover ten distinct cash-plan cases (including the
additional dark-theme invalid-response case) and forty Analytics/runtime/history
cases. They exercise the arithmetic acceptance example, explicit save/reopen,
source review, blank versus zero, stale-response rejection, keyboard recovery,
native submissions, logout and Back/Forward without POST replay. The final
cash-error rerun verified that a keyboard error link opens its collapsed section
and focuses the actual input. The independent budget month filter no longer
produces a required-field error merely because `?new=1` is present.
The final history regression also checks that a debounced preview from a removed
form cannot send a POST after departure. Its focused rerun passed three times,
followed by a complete ten-case cash-plan pass. The delayed preview was read-only;
the correction prevents the obsolete request itself, rather than merely
discarding its response.

Another 82 distinct browser cases cover entry/duplication, native effect review,
chart tables, the existing planning workspaces, report cards and assistant
history/window controls. Across the 132 applicable E2E cases, initial failures
were corrected and the affected cases rerun successfully. This is scoped browser
coverage, not a claim that the entire repository E2E catalogue was executed.

Rendered cash-plan evidence was inspected at desktop and 390px phone widths,
in EN/PT-BR and light/dark themes, including long account names, expanded sources,
invalid income, horizontal tables and final Save controls. Browser assertions
check overflow and focus clearance above fixed navigation. Screenshots and
command logs are under ignored `.local/reviews/2026-10-31-evolution/` and
`.local/test-results/`; they contain synthetic data.

The independent boundary review checked authentication, CSRF, signed capture
ownership, read-only preview, version-checked saves, transfer ownership/rollback
and Admin mutation denial. An excessive draft identifier now receives HTTP400
before integer/ORM conversion; its regression covers oversized, out-of-range,
negative, zero, non-ASCII and fractional values. This was a scoped code/test
review, not a repository-wide security scan or a concurrent load test.

The [performance comparison](performance-evolution-2026-10-31.md) uses twenty
serial samples per operation on synthetic 0/1,000/10,000-source installations.
Its owning review reports methodology, queries, writes, timing and memory;
no exploratory number becomes an SLA.
Application-only coverage is reported separately from the aggregate CI scope.

Agent discovery is documented in the
[fresh-session review](development-agents-2026-10-31.md): fifteen types were
discovered, and one QA profile was invoked successfully. The other fourteen
were not each exercised through a complete assignment.

### Integration limits

Historical note: on 2026-10-31 the assistant's saved-scenario consultation
listed cash-plan metadata only. The product assistant was removed on
2026-11-01 ([removal record](assistant-removal-2026-11-01.md)), so this limit no
longer applies. Later corrections to this delivery are in the
[2026-11-01 review fixes](review-fixes-2026-11-01.md).
No remote CI, release, deployment or production capacity test is claimed.

## Manual acceptance walkthrough

Use the disposable setup described in [Contributing](../../CONTRIBUTING.md).
Use synthetic balances and records, with EN/PT-BR, both themes, desktop and a
phone-sized viewport. Do not enter demonstration values into the personal bank
database merely to exercise these steps.

1. **Record quickly.** Register a transaction, inspect its effect, then Save and
   record another. The prior title/amount/date must be empty; only selected
   classification/instrument context remains. Duplicate a transaction and
   confirm a new date/instrument. Trigger an invalid input and follow its error
   summary link using the keyboard.
2. **Adjust future months.** Open Plan, choose a dated synthetic opening of 1,000
   and a period covering the next two months. Add net income 2,000, consumption
   target 1,500, a dated extra expense 100 and one-time reserve 200. The closing is
   1,400 and available 1,200. The following opening remains 1,400. Switch the
   reserve to monthly and inspect accumulation. Blank and zero targets differ.
3. **Understand the balance.** Inspect the month reconciliation, known invoice
   gap, original sources and dated rows. A monthly target leaves daily cash
   incomplete. Remove it to inspect a real dated shortage before a receipt.
   Test a split salary with an advance already before the cutoff; only future
   installments enter the plan. Verify a partially paid invoice and an internal
   transfer without duplicated consumption.
4. **Save and reopen.** Name and explicitly save the plan. Return through Saved
   drafts and verify the same capture and assumptions. Recalculate should create
   no financial record. Open two tabs, save one, and attempt to save the other;
   the older version must report a conflict and preserve its submitted fields.
5. **Refresh without losing assumptions.** Change a synthetic source elsewhere,
   then Update sources. Inspect added/changed/removed evidence before applying.
   Remove an income that a hypothesis replaced and resolve the missing link
   explicitly. Shorten a period containing a zero target and confirm its removal
   explicitly. Applying sources must not save the draft automatically.
6. **Correct and recover.** Edit a transfer's amount/date and inspect both legs;
   change only notes and verify FX evidence is retained. Attempt a forbidden
   Admin mutation and a correction of an imported/reconciled transfer. Both must
   be rejected without partial writes. Repeat core entry/plan actions with
   JavaScript disabled; verify Cancel/Save and final actions clear fixed mobile
   navigation. Check Back/Forward and logout without replaying POSTs.

These steps are a manual review script, not a claim that the user has accepted
the changed interface or that remote CI/deployment has run.
