# The first review

[Documentation](../README.md) / Planning / The first review

- **Status:** accepted by the owner on 2027-01-01. The four parts of [the order](#the-order)
  are built. The page stays until the owner tests it with the real banks. The built sheet differs
  in two points: its lines are places, without a group for each category, and a row that is already
  recorded or in the opening balance is in step 2, with what is left out.

When it is built, each rule moves to [Statement import](../product/statement-import.md)
and to the [design of a connection](../integrations/open-finance/design.md), and this
page is deleted.

## Why

A new owner connects the banks and then meets one review for each account and card,
with an empty decision in almost every row. The application suggests only a category
that was used before, and a new owner used none. The first use must go from "connected"
to "my months are right" without one decision for each row.

What the connections of one person showed, counted without reading the content: every
row came with a category of the service, and about 40% of the rows repeat the
description of another one. Whether those categories are good is not known yet.

## Goals

- One screen for all the open reviews of the connected banks, approved once.
- A suggested category or subcategory for most rows, with its origin visible.
- One choice for all the rows of the same place.
- The result is visible before anything is recorded: new categories, and the totals
  of each month.
- The same screen can be opened again later, for the rows that wait then.

## Not in this

- A record without the approval of the owner ([0005](../decisions/0005-review-before-recording.md)).
- A suggestion by an external artificial intelligence. No text of a bank leaves the
  installation.
- A rewrite of records that exist. Opening the screen again shows rows that wait, not
  entries of before.
- Files. A file of one account keeps the review of today.

**It fails if** a wrong suggestion looks certain, if a transfer or an invoice is counted
as spending twice, or if closing the window loses the choices.

## Approaches

| Source of the suggestion | Gives | Costs |
|---|---|---|
| A. Only the service | The least code | Nothing when the service has the categories off: they are a paid option after its trial |
| B. Only rules here, by the name of the place | Works with any bank | A long list to maintain, and no answer for a small shop |
| **C. The service first, short rules here after it** | Good today, and still useful without the option | Two sources to explain |

**C**, chosen by the owner. The rules stay short, because the service answers for
every row today.

## What the owner sees

It opens from Home after the first read, while there is no record, and from Transactions
at any time with a bank row waiting. It is a window, with three steps. The main button
stays in the same place in all of them.

### 1. Check

What is not spending comes first, because it changes every total:

- **Between your accounts.** Two rows of two connected accounts, with opposite signs, the
  same amount and at most three days apart, shown as one line: *Bank A → Bank B, R$ 500*.
- **Payment of an invoice.** The debit and the card that it pays.
- **Already in the opening balance**, or already recorded: a count that opens.

Each line can be refused, and its rows then go to step 2.

### 2. Categories

```
Needs you                                     9 rows
  PIX MARIA S.            3 rows   R$ 240   [Choose    v]
Groceries                                    12 rows   R$ 820
  SUPERMERCADO X          8 rows   R$ 610   [Groceries v]
  PADARIA Y               4 rows   R$ 210   [Groceries v]
```

- The rows are grouped by category, and then by place. **Needs you** is the first group.
- A choice holds for the whole place. Opening the place shows each row, with its date,
  amount and bank, and one row can be different.
- The list of categories has the ones of the owner and the suggested ones, marked
  *new*. A new name can be typed.
- Each choice is saved at once. Closing the window loses nothing.

### 3. Approve

- The categories that will be created, as a tree.
- For each month: income, expenses, and the change that the approval makes.
- For each account: the balance here after the approval, and the balance of the bank.
  A difference is shown with its amount, and does not block.
- How many rows are left out, and why.

One button records everything. The result has **Undo**, for the whole approval.

## Rules

**Suggestion**

1. The order is: the category that the owner used for the same description, the one of
   the service, a rule here. The first answer wins.
2. An adapter translates the category of its service to a short key of this application,
   such as `groceries`. No name or code of a service passes the adapter. A code without a
   translation uses its parent, and without one it gives no answer.
3. The keys are the ones of the sets in [`docs/categories/`](../categories/), in both
   languages.
4. A key becomes a category of the owner when the names agree, without case and accents.
   Otherwise it is proposed as *new*.
5. A general answer, such as "other" or "transfer" without a known other side, is not a
   suggestion. The row needs the owner.
6. Only the categories that are used are created. None of the owner is renamed or deleted.

**Money**

7. Two rows of a transfer make one record. Both rows stay tied to it.
8. The order of the recording is: cards, then invoice payments, then the other rows.
9. An approval is one transaction: all the reviews, or none. Each row passes the same
   checks as in the review of today.
10. Undo removes the whole approval in the opposite order, and is refused when a
    record of it was changed.
11. The balance, the totals and the groups are calculated on the server.

**Purchases before the first day**

An invoice paid in the first month has purchases from before the first day that was read.
They are not here, so the invoice is smaller than its payment.

12. When the closed bill of the bank is bigger than its purchases here, step 1 proposes
    one purchase on that invoice, *Purchases before 2 December*, with the difference.
    The payment then closes the invoice, and the account agrees with the bank.
13. That purchase counts as an expense of the month of its invoice, in a category of
    its own, and can be refused: [0019](../decisions/0019-purchases-before-the-first-day.md).
14. Without the bill of the bank there is no proposal, and the payment needs the owner.

## What changes in the code

| Part | Change |
|---|---|
| `connections.adapters` | A row can carry a category key. Pluggy translates its codes; the invented bank gives some, and some empty |
| `ledger.statements` | A row keeps the key of the bank and the chosen new category; an import keeps the approval that it belongs to. One migration |
| `ledger.bank_rows` | A new key on a row that waits does not clear a decision of the owner. The next read fills the rows that already wait |
| `connections.approval` | The preview, the approval and the undo. It calls the services of today and repeats no financial rule. `connections.review_lines` has the lines of the screen and saves the choices |
| API | Read the screen, save choices, approve, undo. Each with the test of the session and of the owner |
| Client | One window, its texts in two languages, the entrance in Home and in Transactions |

## The order

Each part works and is tested before the next one:

1. The key of the category, from the adapter to the row, and the suggestion in the
   review of today. This already helps without the new screen.
2. Transfers between two reviews, purchases before the first day, and the approval and
   undo of several reviews.
3. The window, seen on a desktop and on a phone, in both themes.
4. The entrance in Home, and the journey from a new owner to the approved months.

## How we know that it works

- With the invented bank, a new owner goes from the connection to the approved months
  without opening one row.
- After the approval, each account has the balance of the bank, or the screen says the
  difference.
- On the banks of the owner, the owner reads the suggestions before approving and says
  how many were wrong. That number decides how many rules are added here.
