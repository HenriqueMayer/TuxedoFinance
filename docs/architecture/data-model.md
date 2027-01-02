# Data model

[Documentation](../README.md) / [Architecture](README.md) / Data model

Every record belongs to one user, directly or through another record.
`accounts.records` finds them in the models, for the export and for the deletion
of a user, so a new model needs no change there. This file names the records and the rules
that connect them. The detailed rule of a calculation is in the docstring of
its module.

## Sources and derived rows

A **transaction** is a source: what the owner recorded. Account **movements**
and card **invoices** are derived from transactions by the ledger
synchronization (`ledger.services.sync_user_ledger`). Product code does not
write a derived row directly.

- Saving or deleting a source marks the ledger of its owner as stale and
  synchronizes after the commit (`ledger.ledger_state`).
- A ledger that is not current, for example when a new month starts, is
  synchronized by sign-in and by the reads of the Wallet, the months ahead
  and the sheet. The reads of `reports` never do it.
- `migrate` synchronizes the owners whose rows an older version of the rules
  wrote.
- `manage.py reconcile_ledger` synchronizes after a change that sends no
  signal, for example a direct database edit.

## Access

| Record | Meaning |
|---|---|
| `UserPreference` | How dates and numbers are shown, and the blocks of Home |
| `SecurityEvent` | A sign-in, a wrong password or code, a change of the access. The latest 200 of a user |
| `Authenticator` (allauth) | The second factor and the recovery codes, encrypted |
| `UserSession` (allauth) | The device of an open session |

- `DailyWork` has the last run of the work of each day, such as the backup. It
  belongs to the installation and not to a user.
- The cookie of a session holds a random token, and the database only its
  digest (`config.sessions`). A session ends after 24 hours without a request
  and 14 days after the sign-in.
- A secret that the application must read again is encrypted with a key that is
  not in the data folder (`config.secret_box`). The value is tied to its use:
  in another field it does not open. allauth does not tell the adapter the user
  of a value, so the second factor is tied to its use and not to the user.

## Banking

| Record | Meaning |
|---|---|
| `Bank` | A named group of accounts |
| `BankAccount` | An account with an opening balance |
| `DebitCard`, `CreditCard` | A card of an account. A credit card has a closing day and a due day |
| `CardInvoice` | The statement of a card for one reference month. Derived |
| `InvoicePayment` | A payment that the owner confirmed for an invoice |
| `BankTransfer` | A movement of an amount between two accounts |
| `BankMovement` | One credit or debit of an account. Derived, or written by a service |

Rules:

- The balance of an account is its opening balance plus its movements up to a
  date (`banking.services.account_balance`).
- The statement month of a purchase follows the closing day
  (`banking.card_calendar`).
- An invoice has two settlement modes (`banking.settlements`). Automatic: the
  invoice is paid from the account on its due date. Confirmed: it stays open
  until confirmed payments cover it. Confirmed payments apply to the invoices
  due on or after the first day of the month in which they were turned on. An
  invoice that uses confirmed payments keeps that mode when the card changes.
- An invoice is never negative. `CardInvoice.credit` is what its refunds leave
  to the next invoice of the card (`ledger.schedule.carry_credits`).
- The state of an invoice (scheduled, partly paid, overdue, paid) depends on
  the date and is calculated when it is read.
- A transfer has one amount: what leaves one account arrives in the other.
- Every amount is in Brazilian reais. No record has a currency.

## Ledger

| Record | Meaning |
|---|---|
| `Category` | A name for classifying entries, with an optional type and parent |
| `Transaction` | An income or an expense on an account, a debit card or a credit card |
| `RecurringIncome` | An income of every month. Its receipts are repeating income entries (`Transaction.recurring_income`), which it changes and deletes. The rules are in `ledger.incomes` |
| `ScheduleAmount` | A new amount of a repeating entry from a month |
| `OccurrenceOverride` | A change of one month of a repeating entry: skipped, or confirmed by the owner or by a bank row |
| `LedgerSyncState` | The last synchronization of a user |
| `ImportBatch`, `ImportedRow`, `ExternalStatementIdentity` | Statement import |

Rules:

- The **occurrence engine** (`ledger.schedule`) turns a source into dated
  amounts: one for a single entry, one for each installment, one for each
  month of a repeating entry. Every reader of months uses it.
- An occurrence has a *reference month*, the month that it belongs to: the
  statement month for a credit card, the month before its date for a receipt
  with `month_before`, and the month of its date otherwise
  ([0013](../decisions/0013-the-month-of-an-amount.md)). Its *cash date*, which
  the balance of an account follows, is a separate value.
- `Transaction.clean` holds the rules of an entry: income is received in an
  account, installments need a credit card, a repeating entry has no
  installments, and every referenced record has the same owner.
- A refund is an expense with `is_refund`, only on a credit card
  ([0017](../decisions/0017-a-refund-is-a-credit-on-the-invoice.md)). Its amount is
  positive in the record and negative in its occurrence, so every sum of
  occurrences subtracts it.
- A repeating entry that asks for confirmation changes the account only in
  the months that the owner confirmed (`ledger.commitments`).
- An entry is not before the date of the opening balance of its account. For a purchase on a
  credit card, the date that counts is the one on which its invoice is due.
- A category with records is not deleted.
- A statement is of one account or of one credit card (`ImportBatch.source`).
  `ExternalStatementIdentity` keeps the bank identifier of each reviewed row,
  also of a skipped one, for that account or card. `ledger.import_matches`
  finds the records that a row can be and the rows of earlier imports.
- A bank row meets one month of an entry by `ImportedRow.matched_transaction`
  and `matched_month`: an installment, or a month of a repeating entry. The
  second one becomes a confirmed `OccurrenceOverride`
  (`ledger.commitments.record_statement_month`), also on a credit card and for
  an entry that does not ask for confirmation.
- Statement import has four states: `STAGED` (a CSV file that waits for its
  columns), `READY` (in review), `CONFIRMED` and `UNDONE`.
  `ledger.statement_import` validates each decision, creates the records of a
  confirmation in one database transaction and keeps a snapshot of each
  created record; the undo is refused when a snapshot no longer equals its
  record. The confirmation compares a digest of the review, so a review that
  changed in another window is not confirmed. The text of a CSV file
  (`ImportBatch.raw_text`) is kept until the confirmation, to read its columns
  again; the text of an OFX file is not kept. `ledger.import_review` proposes
  the columns and the first decisions; it creates no financial record.

- The rows of a bank connection are an `ImportBatch` of the format `BANK`
  (`ledger.bank_rows`), with the service in each identifier.
  `ImportedRow.bank_amount` is the amount that the bank changed after the review.

## Bank connections

| Record | Meaning |
|---|---|
| `Connection` | One bank at one service: its encrypted keys, the end of the consent, the last good read and the last problem |
| `LinkedAccount` | One account or card of that bank, the account or card here that it is, and the first day that is read |

- `BankBill` is the total that the bank asks for one invoice of a linked card. It is
  compared and never recorded.
- Each key is encrypted for its user, its connection and its field.
- `connections.services.read` calls the bank outside a transaction. `good_at`
  moves only with a complete read.

## Investments

| Record | Meaning |
|---|---|
| `InvestmentProduct` | A named product at a bank. It holds positions |
| `Asset` | What is held: how it is valued, and the opening position |
| `Investment` | One operation: a deposit, a withdrawal or a yield |
| `PriceObservation` | A unit price that the owner recorded for a date |

Rules:

- A **position** is one asset in one product. The API creates both together
  (`investments.operations.create_position`), so the asset identifies the
  position and `asset.opening_product` is its product.
- An asset is valued as a *monetary* balance or in *units* with a price.
- The **position replay** (`investments.positions.replay_positions`) reads
  the opening position and the operations in date order and gives the
  quantity, the remaining cost and the realized gain. Every reader of
  positions uses it. A write is refused when the replay finds a withdrawal of
  more than the position holds, on any later date too.
- A deposit from an account and a withdrawal to an account each own one
  account movement (`investments.services.sync_investment_ledger`). A yield
  moves no money.
- The value of units is the quantity times the last price recorded on or
  before the date. Without a price, the value is the remaining cost.
- A monetary yield can be given as the balance after it; the yield is the
  difference from the balance before (`calculate_monetary_yield`).
- `Asset.in_totals` says if the value counts. `value_positions` gives every
  position with its value, and leaves the others out of the totals.
- An asset with an opening position is not deleted by the ORM
  (`investments.signals`). `delete_position` removes a position that has no
  operation.

## Plan

| Model | Purpose |
|---|---|
| `planning.SpendingLimit` | An amount for each month from `start_month` on. Without a category it is the limit of the month; with one it is the budget of that category |
| `planning.SavingRule` | What each month saves from `start_month` on: a percentage of the income or an amount, never both |
| `planning.FinancialGoal` | A target amount, with an optional date |
| `planning.GoalAllocation` | The part of one balance that a goal reserves: of a bank account or of a monetary asset |

Rules:

- A limit row holds until a later row of the same category. A row with an
  empty amount ends the limit. `limits.set_limit` removes the rows from its
  month on and adds one row only when the value changes, so the months before
  keep their value.
- `limits.month_plan` compares the limits with the expenses of the month. It
  reads the occurrences of `reports.home`. A budget adds the expenses of its category and of every descendant.
- A saving rule holds in the same way. `saving` gives what a month saves: its
  rule, or the investment movements that left an account when they are more.
  Home and the months ahead use it, so both have the same rest.
- `goals.read` is the only reader of goal progress. The backed amount of a
  reservation is limited by the positive balance of its source; reservations
  of one source that ask for more than the balance share it in proportion.
  Reservations of archived goals claim nothing.
- `goals.set_reservation` locks the owner row, so two requests cannot reserve
  the same part of a balance.
- A reserved asset keeps its valuation mode (`Asset.clean`). Deleting an
  account or an asset deletes its reservations.
- These records never create a movement.

`planning.SavedSheet` holds a name, a count of months and the changes of a
sheet as JSON: changed cells by row key and month, and the added rows.

`ahead.read` is the one reading of the months ahead. `ahead.forecast` (Home),
`ahead.parts` (what a value is made of) and `sheet.compose` (a simulation) use
it, so they cannot disagree.

- Each month is whole: it adds the occurrences of `reports.home`, by reference
  month. The accounts today already hold a part of them, so the first month
  starts from `start`: the accounts, plus what earlier months still have open
  (`earlier`), less what these months already moved. An invoice that was paid
  early then stays in its own month.
- `sheet.compose` applies the changes to a copy in memory and returns the rows
  and the totals.
- The API calls `ensure_ledger_current` first, so the balances are of today.

`planning.tools` holds the calculators. `planning.tax_rules` holds one
payroll table for each year, with its review date and sources.

## Net worth

`reports.worth` reads the net worth on a date: account balances, plus the
valuation of the positions, plus the card credits, less the incurred card
debt. The module docstring defines incurred and paid amounts.

## Analysis

The analysis has no model. `reports.analysis` reads a period of whole months
with the rules above: flows by billed month, top-level
categories, the statements of the credit cards
(with what the cards owe today and the statements after the current month),
and the net worth at each month end. It also gives the period
before, of the same length, and every change, average and percentage, so the
client calculates nothing. `reports.analysis.origin` lists what one month is
made of: one row for each entry and top-level category, with the credit card
that bills it, the parts of the net
worth, and the investment operations.

`reports.items` reads twelve months of one investment, account or credit
card, and the item beside every item of its kind.

## Preferences

`accounts.UserPreference` holds the date order, the number
format and the Home blocks. Preferences change how values are shown.
They never change the amount or the date of a record.

## Stored answers

`accounts.SavedAnswer` holds the answer of each action that worked, by the key
of its form, for one day: see [API](api.md#one-action-one-record).
