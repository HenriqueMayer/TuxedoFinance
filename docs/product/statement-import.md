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

In the file of a card, a purchase counts as an expense. Many banks write it in
a CSV file with a positive amount: the application sees that in the rows, and
the owner can change it with the columns.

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
   - A description that was recorded before gets the category of that entry.

   The owner can change it. Three rows can only be skipped: one with a future
   date, which comes back when the bank posts it; one before the opening
   balance, which already has it; and a credit on a card. The payment of an
   invoice comes from the file of the account, and a refund on a card has no
   record in this version.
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
