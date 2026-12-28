# 0012. Calculate what changed, in place of a cache or another database

[Documentation](../README.md) / [Decisions](README.md) / 0012

- Status: proposed. Postponed on 2026-12-28: with two years of records an entry
  is saved in 0.22 s, and 3.0 starts with an empty database
- Date: 2026-12-27

## Context

Measured on a laptop, with invented records (95% of the calls are faster than
the value):

| Action | 2 years (2,484 entries) | 10 years (14,975 entries) |
|---|---|---|
| Home | 0.46 s | 1.6 s |
| Net worth | 0.50 s | 2.7 s |
| The longest analysis | 1.5 s | 13 s |
| Save an entry | 0.22 s | 1.8 s |
| Confirm an import of 300 rows | up to 4.8 s | up to 7.1 s |

In November 2026 the owner accepted the cost of the synchronization for 2.0.
This record proposes to end it. The time grows with the history, not with the
question. Saving one entry
derives every movement and invoice again. The net worth replays every card
purchase for each month end. SQL is 3% to 13% of the time in the five slowest
screens, so an index or another database does not solve it.

## Options

- **A. Keep results in a cache.** Fast on the second time. A total that is old
  and looks right is the worst defect of this application.
- **B. Tables of totals for each month.** Fast reads; each write must keep them
  true, forever.
- **C. Derive only what the change touches, and read each source once.** No new
  copy of the truth. The rules stay, and their order of work changes.
- **D. Another language or database.** Pays for a rewrite of the rules, and
  leaves the same algorithm.

## Decision

C. First the writes (an entry derives its own movements and invoices), then the
card debt in one pass over the months, then the reads that load the whole
history for one page, then the import in groups. A full derivation stays as the
command `reconcile_ledger` and as the proof: a test compares its result with
the result of the small steps.

## Consequences

- The targets are checked by a test that counts
  queries and rows, because times change with the computer.
- The write lock is held for less time, so two writes at once stop failing.
- B returns to the table only if C misses the targets with ten years of
  records.
