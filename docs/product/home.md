# Home

[Documentation](../README.md) / [Product](README.md) / Home

Home starts with the months ahead. Below them are the blocks, which the owner
shows, hides and orders.

## Months ahead

A table shows the current month and the eleven after it, and names the month
with the lowest balance.

| Row | What it is |
|---|---|
| Income | What the month receives |
| Saved | The [saving](plan.md#saving) of the month, with its part of the income |
| To spend | Income less saved |
| Each card | The invoice of the month |
| Outside the cards | The other expenses |
| Left of the month | To spend less the cards and the other expenses |
| Back from investments | Shown only when an investment pays into an account. It is not income |
| Balance at the end | The balance of the month before, plus what is left of the month |

- An amount counts in [its month](entries.md#months), as on every other
  screen. Each month is whole: the current one has what already happened and
  what is still expected.
- The balance of a month counts everything that belongs to it, also when some of
  it is paid some days later, such as an invoice that is due in the next month.
  What earlier months still have open is shown above the table and is in the
  balance.
- The balance adds every account, also one that the owner uses to keep savings.
- The future months have only what the records expect: repeating entries,
  installments, entries with a later date. They do not guess the purchases that
  were not made.
- Each value opens what it is made of, and the parts add up to it: the balance
  leads to the accounts, a result to its rows, and an invoice to its purchases,
  with the number of each installment.

## The first steps

An owner without an account sees **New here? Start here**. It opens two steps:

1. Connect the banks, as many as the owner wants. The keys and the password are typed
   once, and **Add another bank** gives a line to each one. A bank that is refused stays in
   the form with its error, and the others are connected.
2. See what will be created: one account or card here for each one of the banks,
   with what the bank says already filled. The owner checks, changes, leaves out or
   fills each one, and only then they are created and linked. Every line starts included:
   **Do not create** takes it out, and only the last button creates.

The opening balance is calculated: the balance of the bank today, without the entries
since the first day that is read. What the bank does not say is asked for, such as
the closing day of a card.

A value that is no longer the one of the bank shows a warning with both values. Another
name changes only the name here. Another balance, closing day or due day is a critical
change: the balances or the invoices here will differ from the ones of the bank.

Without a bank service, the first step is an account typed by hand.

## Banks

Where the installation has a [bank service](../integrations/open-finance/README.md),
**Refresh bank data** reads every connected bank, one after the other. Each bank
shows its last complete read and why a read was not good. While a row waits,
**Review all N rows** opens [one review of every bank](statement-import.md#one-review-of-every-bank).
Nothing is recorded before the owner approves.

A bank that cannot be read does not stop the next one, and the page names it.
When a bank changed an amount that was already reviewed, a link says how many.

The button brings what the service already has. It does not make the service read
the bank again, which happens about once a day. Before an account is
connected, the same place opens the bank connections.

## Blocks

| Block | Shows | Opens |
|---|---|---|
| Left to spend | With a [limit of the month](plan.md#limit-of-the-month): what is left of the limit. Without one: income less what is [saved](plan.md#saving) and the expenses of the month | The month window |
| Where the money went | Expenses by top-level category | The month window |
| Due soon | Invoices and months of repeating expenses that are overdue (from the last 12 months), waiting for confirmation or due within 45 days. A repeating expense on a credit card is part of its invoice | The invoice or the monthly schedule |
| Net worth | The net worth of today and its change since the end of the month before | The net worth window |
| Goals | The active goals with what each one holds and still needs | The goal |

The month window shows a month, the six months that end with it, and the
categories with their subcategories. Its month changes inside the window.

## Net worth

**Net worth** is the balances of the accounts, plus the value of the
investments, plus the credits of the cards, less the card debt. Card debt is
every card purchase made and not paid yet, with its later installments; a
repeating purchase counts from its date in each month. An investment that
the owner keeps [out of the totals](investments.md) does not count.

The net worth window shows these parts and the last twelve month ends.

## The line above the blocks

One line tells the owner about the habit of recording: the records are up to
date on the day of an entry and the day after. From the second day without an
entry, the line says how many days passed and offers Add. The day that counts
is the day of recording, not the date written on the entry.
