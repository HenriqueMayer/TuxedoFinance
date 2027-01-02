# 0019. Purchases before the first day complete a paid invoice

[Documentation](../README.md) / [Decisions](README.md) / 0019

- Status: accepted
- Date: 2027-01-01 (decision of the owner)

## Context

A connection reads a card from a chosen day. The first invoices have purchases from
before it, which the application does not have. The invoice here is then smaller than
its payment, and a payment cannot be more than its invoice.

## Options

- **A. Leave it to the owner.** Nothing is added, and the first approval stops at each
  of these payments.
- **B. Record the payment as an expense.** The balance is right, and the part of the
  purchases that are here counts twice.
- **C. One purchase with the difference.** The bank says the total of a closed bill. The
  total without what is here is one purchase on that invoice.

## Decision

C, as a proposal that the owner sees and can refuse. The purchase has a category of its own.

## Consequences

- The invoice, its payment and the balance of the account agree with the bank.
- The month of that invoice has an expense without detail.
- Only a bill with days before the first one is completed. Another difference has another
  reason, and stays visible.
- A purchase on a card can be before the date of the opening balance, when its invoice is due
  after it: the money leaves with the invoice.
