# 0013. The month of an amount follows the salary that pays it

[Documentation](../README.md) / [Decisions](README.md) / 0013

- Status: accepted
- Date: 2026-12-28

## Context

A salary in Brazil is often paid in two parts: an advance on day 20 and the
rest on day 5 of the next month. For the owner, both are the salary of the
first month, and they pay the invoice that is due on day 7. The application
counts the second part in the next month, so no month closes with the numbers
of the owner. It also has two rules for a card: Home and Transactions use the
month of the statement, and the months ahead use the month of the due date.

## Options

- **A. The date of the cash, always.** One rule. The salary of one month falls
  in two, and an invoice leaves the month of the salary that pays it.
- **B. A month that starts on the day of the salary** (20 to 19). One rule, and
  an expense of 10 January counts in December, which is not how the owner
  thinks.
- **C. The month that the amount belongs to.** A card uses its statement, a
  receipt can belong to the month before its date, and everything else uses its
  date.

## Decision

C, in every screen, the months ahead too.

| Amount | Its month | Example |
|---|---|---|
| Purchase on a card | The month of the statement (the closing day), as today | Closed in December and due on 7 January: December |
| Expense from an account | The month of its date, as today | 10 January: January |
| Receipt of a recurring income | The month that the owner chose for that receipt: the same or the one before | The rest on 5 January: December |

## Consequences

- A receipt gets one more field. The other two rules do not change.
- The balance of a month in the months ahead is what is left after everything
  that belongs to it, also when some of it is paid some days later. The balance
  of an account on a date stays a separate figure, by the date of the cash.
- A card that closes and is due in the same month does not follow the salary of
  the month before. If a card of the owner is like that, the card needs the same
  choice as a receipt.
- It is done when the example of this page is a test, and one amount has the
  same month on every screen.
