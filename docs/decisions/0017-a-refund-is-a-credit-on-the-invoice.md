# 0017. A refund is a credit on the invoice

[Documentation](../README.md) / [Decisions](README.md) / 0017

- Status: accepted
- Date: 2026-12-28

## Context

A shop returns the money of a purchase as a credit on the card. The records had
no rule for it: income is received in an account, and a row of a card was a
purchase or was skipped. The invoice here was then higher than the one of the bank.

## Options

- **A. Income.** The month shows money that was never received, and the category
  still shows the whole purchase.
- **B. A credit on the invoice.** An expense that subtracts, in the month of its
  statement.
- **C. A change of the purchase.** The month of the purchase changes later, also
  when its invoice is already paid.

## Decision

B. It is what the bank does, so the two invoices agree.

## Consequences

- The spending of a category can be negative in a month with a refund of an
  earlier purchase.
- An invoice is never negative. What is left pays the next invoice of the card.
- The refund does not point to its purchase.
