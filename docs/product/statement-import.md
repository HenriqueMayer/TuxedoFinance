# Statement import

[Documentation](../README.md) / [Product](README.md) / Statement import

The menu of Transactions ("More actions") has **Import statement**, for an OFX
or CSV file of one account or of one credit card. Which bank exports which file is in
[Open Finance](../integrations/open-finance/README.md#files-that-the-banks-export).

## What a file can have

| | OFX (`.ofx`, `.qfx`) | CSV |
|---|---|---|
| Size | At most 1.8 MiB and 500 rows | The same, and at most 40 columns |
| Text | With an SGML header in Windows-1252, or UTF-8 | UTF-8 or Windows-1252; a comma, a semicolon or a tab; lines before the header are allowed |
| Amount | With a decimal point or comma | One column with a sign, or one column for debits and one for credits |
| Date | As the format defines | `2026-12-31`, `31/12/2026` or `12/31/2026` |
| Currency | Brazilian reais; a file in another currency is refused | Read as reais |

A bank sends one row for each installment, and the application has one record
for the whole purchase. A new purchase that arrives at the installment 3 of 10
is recorded with the eight that are left: the ones before it belong to invoices
that the file does not show. An older file can add them later.

In the file of a card, a purchase counts as an expense. Many banks write it in
a CSV file with a positive amount: the application sees that in the rows, and
the owner can change it with the columns.

## Rows of a connection

A [bank connection](../integrations/open-finance/design.md) fills the same
review, without a file: **Settings, Bank connections** shows when an installation
uses a service. The review stays open and receives the new rows of each read. A row
that the bank did not post yet is counted there and is not in the review.

A new entry of these rows can have a suggested category, and the row says where it
came from. The first answer wins:

1. the category of the last entry with the same description;
2. the category that the bank gives;
3. a word of the description that says one thing only, such as "supermercado".

The name must be one of the categories of the owner, without letter case and accents. When only its parent
exists, the parent is suggested. A general answer, such as a transfer, an investment or
"other", suggests nothing. A suggestion here creates no category: **New category**, at the end
of the list, creates one for the row. A decision of the owner stays when the
bank changes its category later.

### One review of every bank

**Review all N rows**, on Home and in the bank connections, and **Bank review**, in the menu of
Transactions, open the waiting rows of every bank in one window. It has three steps, and the
owner can go to any of them:

1. **Check.** What only moves: a transfer between two accounts, the payment of an invoice, and
   the purchases before the first day that was read. A transfer or a payment that is refused
   goes to the next step and is not proposed again. A refused difference of an invoice is
   remembered only while the window is open.
2. **Places.** A sheet with one line for each place, with its rows of every bank. What needs the
   owner comes first. Numbers and marks in a description do not make another place, and the
   installments of a purchase are a line of their own. A choice holds for the whole line and is
   also its **OK**; opening the line shows each row, which can have another category or any
   decision of the normal review. **OK** says that the owner looked: it stops no approval, and
   the bank does not change a row that has it. Rows that are left out, or recorded already, are
   together at the end and apart from their place, so a choice for a place never records one twice.
3. **Approve.** The months, the accounts beside the balance of the bank, the categories that will
   be created, and how many rows stay out. The server calculates it by recording everything and
   taking it back. Approval waits until every row has a choice.

A category of the bank that the owner does not have is proposed as *new*. It is created at the
approval, with its parent, and only when a row uses it. When the name is in use for something
else, nothing is proposed.

Each choice is saved at once, so closing the window loses nothing. One button records all the
reviews, or none. **Undo everything**, in the result, removes them all. The created categories
stay, and the next read of the bank brings the rows back. Later, each import has its own undo.

## The steps

1. **Read.** The owner chooses the account or the card, and the file. Nothing is recorded.
   The same file for the same account or card opens the same import again.
2. **Columns** (CSV only). The application proposes the columns of date,
   description and amount from the names in the file, with the date format
   and the decimal mark. The owner confirms or changes them.
3. **Review.** Each row needs one decision:

   | Decision | Effect at the confirmation |
   |---|---|
   | Create an entry | An income or an expense on the account, or a purchase of the card, with the chosen category |
   | Create the purchase in installments | A purchase of the card with this installment and the ones that are left. Only for a row that says its number, as in "3/10" |
   | Same purchase as another row | Nothing more: a row of the same file with an earlier installment creates the purchase |
   | Replace an expected month | That month of a repeating entry takes the amount and the date of the row. The other months stay as they were |
   | Already recorded | Nothing. The row is tied to a record with the same amount and direction, at most five days away. The record keeps its own date |
   | Payment of a card invoice | A confirmed payment of an invoice that waits for one. Not in the file of a card |
   | Transfer between my accounts | A transfer with the other account. Not in the file of a card |
   | Skip | Nothing |

   A first decision is already chosen where the records give one:

   - A row of an earlier import is skipped, also when it was skipped there or
     when its entry was deleted later. The bank identifier proves it. In a file
     without identifiers, the date, the amount and the description do.
   - A row that equals one record of the same day is matched. A record of
     another day is only shown, unless it has the same name.
   - An installment is matched with the purchase that has the same number of
     installments, the same amount and the same last month. A purchase that was
     recorded in the middle is found too.
   - A row at most ten days from the day of a repeating entry with a similar
     name takes the place of that month, with any amount. With another name,
     the amount must be equal and the date at most five days away.
   - A debit of the account with the open value of an invoice, and with a word such as
     "pagamento" or "fatura", pays that invoice. It is for a card with confirmed payments.
   - A description that was recorded before gets the category of that entry.

   The owner can change it. Two rows can only be skipped: one with a future
   date, which comes back when the bank posts it, and one before the opening
   balance, which already has it.

   A credit on a card is a [refund](entries.md#entries). A credit that reads like the
   payment of the invoice is skipped at first, because the payment comes from
   the account.
4. **Confirm.** Every reviewed row is recorded at once, or none is. With a
   balance of the statement, the result says whether the records of the account agree.
5. **Undo.** A confirmed import can be undone while its records are
   unchanged and no other import points to them.

An account with an opening balance needs the date of that balance before the
review: without it, an imported row could count an amount twice. The date is
typed in "Edit account".

## What stays

The text of a file does not stay. An OFX file is read once. The text of a CSV
file is kept while its columns can change, and leaves with the confirmation or
when the review is discarded. The import keeps the date, the amount, the
description and the bank identifier of each row, with the decision: they show
what was imported, find a repeated row and make the undo possible.
