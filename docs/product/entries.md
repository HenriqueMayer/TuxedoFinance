# Entries, categories and months

[Documentation](../README.md) / [Product](README.md) / Entries

## Entries

- Add is on every screen. The key N opens it.
- A new entry needs an amount, a description, an account or card, and a
  category. The date is today unless changed. A description has at most 150
  characters.
- The category has the type of the entry (expense or income) or no type.
- A description that was used before fills the category and the account or
  card of that earlier entry.
- The amount is written with its separators while it is typed: 2000 is
  2.000, and 2.000,00 when the field is left. Every field for an amount of
  money does the same. See [formats](README.md#languages-and-formats).
- The account or card and the category are chosen from a list; a list of
  eight or more has a search box. The date is chosen in a calendar.
- The options are in view under the date: repeat every month, pay in
  installments or a refund (for a credit card) and a note. Each one shows its field when
  it is on.

**Installments.** A credit-card purchase can be paid in 2 to 48 installments.
Each installment counts in the month of its statement. The first one takes the
cents that the division leaves.

**Refunds.** An expense on a credit card can be marked as a refund. It lowers the
invoice and the spending of its category in the month of its statement, and it is not
income. When the refunds of an invoice are more than its purchases, nothing is paid and
the rest goes to the next invoice of the card.

**Repeating entries.** An entry can repeat every month, with an optional last
month. A repeating entry on an account can ask for a confirmation of each
month; an unconfirmed month does not change the account balance. In the
monthly schedule, the owner confirms, skips or restores one month, or changes
the amount from a month on. Past months stay as they were.

An income that arrives every month, such as a salary, has its own form: see
[recurring income](plan.md#recurring-income).

## Categories

A category has a name, an optional type (expense or income) and an optional
parent. Settings and the menu of Transactions open the list.

The list is exported to a CSV file and imported from one, with the columns
`name`, `transaction_type` and `parent_category`. An import creates the names
that the owner does not have and changes nothing else, so the export of one
installation is the import of another. A file has at most 2 MiB and 500 rows,
and a name at most 100 characters.

A new user starts with nine categories. The folder
[`categories/`](../categories/) has a fuller set to import, in English and in
Portuguese.

- A category with entries is not deleted.
- Deleting a parent category keeps its subcategories, without a parent.
- Deleting a category deletes its budgets.

## Months

A month groups entries by *billed month*:

| Entry | Its month |
|---|---|
| Purchase on a credit card | The month of the statement |
| Receipt of a recurring income | The month of its date, or the one before when the owner chose it |
| Everything else | The month of its date |

Transactions, Home, Plan, the analysis and the invoices use this one rule, so
their totals agree. The balance of an account and its movements follow the
date of the cash.
