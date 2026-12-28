# 0015. One reading of whole months, with the saving first

[Documentation](../README.md) / [Decisions](README.md) / 0015

- Status: proposed
- Date: 2026-12-28

## Context

The months ahead counted only what was still to happen after today. So the
current month had one result there and another on Home, and an invoice lost the
part that was already paid. The amount that the owner saves was in no
calculation, and what was "left to spend" included it.

## Options

- **A. Keep the reading of the future cash**, and explain the difference. Little
  work; two values for the same month.
- **B. Whole months in one reading.** Home, the parts of a value and the
  simulations use it. The starting balance is calculated back from the accounts
  today.

For the saving:

- **C. A repeating expense.** No new model; it counts as spending, and a
  percentage does not follow the income.
- **D. A rule from a month on**, like a limit: a percentage or an amount.

## Decision

B and D. A month has the same values on every screen, and what is saved is
neither an expense nor left to spend.

## Consequences

- The balance before the first month is not a balance that an account had on a
  day. It is the accounts today without what these months already moved.
- Money that goes to an investment counts as saved. A transfer to an account for
  savings does not, because the application does not know which account that is:
  its balance stays in the balance of the months.
- The future months do not guess purchases that were not made. If the owner wants
  that forecast, it is a row of its own, apart from what was bought.
- It is done when the sheet, Home and the parts of a value agree in a test.
