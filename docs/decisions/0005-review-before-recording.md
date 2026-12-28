# 0005. A row of a bank becomes a record only after a review

[Documentation](../README.md) / [Decisions](README.md) / 0005

- Status: accepted
- Date: 2026-10 (decision of the owner for 1.x, kept in 2.0; recorded on 2026-12-27)

## Context

A bank statement repeats what the owner already typed: the payment of an
invoice, a transfer between two accounts, an entry of yesterday. A wrong match
hides a real expense or counts one twice, and nobody sees it.

## Options

- **A. Record at once and clean later.** Less work on a good day. Public
  issues of similar applications show the bad day: a real payment that
  disappeared, a real transfer that a cleanup deleted.
- **B. Suggest, and let the owner confirm.** A minute of work for each import.

## Decision

B. The application proposes a decision for each row. The owner confirms all of
them at once, in one transaction, and can undo it while nothing changed.

## Consequences

- An import never surprises. A bank connection must fill the same review:
  [0006](0006-open-finance-by-exchangeable-adapters.md).
- The review must be fast, or the owner stops importing: good suggestions
  matter more than automatic records.
- A failed or empty read never deletes a record or sets an amount to zero.
