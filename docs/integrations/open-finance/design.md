# Design of a bank connection

[Documentation](../../README.md) / [Open Finance](README.md) / Design

> [!NOTE]
> **Built up to step 3.** The connection reads Pluggy Passport. Bills and payments
> of a card come next. The choice is in
> [decision 0006](../../decisions/0006-open-finance-by-exchangeable-adapters.md)
> and the order of the work in the [roadmap](../../planning/roadmap.md).

## The idea

A service brings rows. The existing [import review](../../product/statement-import.md)
turns rows into records, and only after the owner confirms. A connection is
one more way to fill that review, not a second way to record.

```mermaid
flowchart LR
  file["Statement file"] --> review
  provider["Service, by an adapter"] -->|"plain rows"| review["Review by the owner"]
  review -->|"confirm"| records["Entries, invoice payments, transfers"]
  provider -->|"balance"| check["Balance check of the account"]
```

## Parts

| Part | Holds |
|---|---|
| Adapter, one for each service | Read-only calls: state, accounts, transactions, bills, positions. It returns plain rows, never a key or an object of the service |
| `Connection` | The service, its encrypted keys, the state of the consent, the last good read, the last error |
| `LinkedAccount` | Which account of the bank is which account or card here, and from which day |
| `ExternalStatementIdentity` | The identifier of each reviewed row and what the owner decided, also when it was skipped or deleted |

They are in `backend/connections/`; `ledger.bank_rows` puts the rows in the review.
The list of adapters (`TUXEDO_BANK_SERVICES`) is empty by default: no menu, no call, no extra library
loaded. A read starts with a button, and once a day by the
[scheduled command](../../decisions/0011-scheduled-work-by-one-command.md). No service needs to call the installation.

## Rules

**The owner decides**

1. A row becomes a record only after the review. Resemblance is a suggestion.
2. One row matches one record, and never two.
3. A row that was skipped or deleted does not come back.
4. When the bank corrects a row later, the application shows it and changes
   nothing by itself.
5. The application only reads. It starts no payment.

**The record stays true**

6. A failed, empty or partial read deletes nothing, sets nothing to zero and
   does not move the date of the last good read.
7. The screen shows the state: when the last good read was, and that a consent
   ended. An ended consent must never look like a month without spending.
8. A pending row of an account is shown and not recorded. On a card, a purchase
   of a bill that is still open is already made, so it goes to the review. The
   installments of the next bills wait.
9. The service never sets an opening balance. A new account gets a proposal that the
   owner checks ([decision 0018](../../decisions/0018-the-opening-balance-can-be-proposed.md)),
   and a later balance of the bank becomes a balance check that the owner accepts.
10. An identifier belongs to a service and an account, because two services
    can use the same one.

**The keys**

11. They are encrypted with a key that is not in the database, not in the
    backup and not `SECRET_KEY`: see
    [decision 0009](../../decisions/0009-separate-key-for-stored-secrets.md).
12. They are never shown again, never in a log and never in an error. Each user
    of an installation has their own.
13. Calls go only to the addresses of the service, without redirects, with a
    time limit, and outside a database transaction.
14. Ending a connection has four separate actions: end the consent, remove the
    keys here, delete the data at the service, delete the records here.

## How a read works

- The bank is called first, outside a transaction, and then everything is
  written at once. A second read of the same bank does not start meanwhile.
- A read asks for every row since the chosen day, so a review that was discarded
  or undone comes back with the next one.
- Each account or card has one open review, or more when one has 500 rows. New
  rows enter it, and the decisions that exist stay. A row that waits takes a
  new value of the bank and is decided again. It leaves when a complete read no
  longer has it.
- An adapter translates the category of its service to a key of `ledger.category_keys`.
  No code of a service goes further. Some services charge for the categories, so a row can come without one.
- A reviewed row never comes back. When its amount changes at the bank, the
  window shows both amounts, and the record stays.
- A bank that had rows and sends none did not work: nothing changes.
- The daily read tries again after three hours when it was not good.
- `connections.setup` proposes the accounts and cards that the banks need here, and
  creates and links the ones that the owner checked, all or none. A link uses the
  identifier of the bank, so another name here does not stop a read.
- Linking an account of the bank to another account here drops its open reviews.
- The installments of the next bills are not read: the purchase, once recorded,
  already has them in the invoices to come.
- A linked card waits for the payment of each invoice due from the chosen day
  on, and the owner cannot turn that off while the link exists. A debit of the
  account with the open value of an invoice, near its due date and with the words
  of a payment, is proposed as its payment.
- The bank gives a bill only after it closes. Its total (`BankBill`) is shown
  beside the invoice and changes nothing. Its month is of the invoice with the nearest
  due date. A row that waits takes the month of its bill.
- Two waiting rows of two accounts, with the same amount, opposite directions and at most
  three days between them, are proposed as one transfer (`ledger.bank_rows.pair_transfers`). The
  first one that is confirmed records it, and the other is tied to the same record.
- `connections.approval` records all the open reviews at once: the cards, then the
  purchases before the first day ([0019](../../decisions/0019-purchases-before-the-first-day.md)),
  then the accounts. Its preview does the same inside a transaction and takes it back, so it
  shows the real months and balances. An approval is undone whole, or not at all.
- `connections.review_lines` groups the rows of the open reviews by place for the window
  `review`, and saves one choice for many rows through `ledger.statement_import`. A proposed
  category is a key on the row (`new_category`) until the approval creates it.
- A failure of the bills is not a failure of the read: the bills of before stay.
- A failure is a code (`connections.adapters`). The text of a service goes
  neither to the screen nor to the log.

## What must change first

| Today | Needed |
|---|---|
| The public page promises no bank connection | It says that a connection is a choice of the owner |

## The steps

1. **Without any service.** Built: the [import](../../product/statement-import.md)
   accepts the file of a card, remembers skipped rows, searches near dates,
   joins installments and replaces the month that a repeating entry expected.
2. **Keys and reads.** Built: encrypted storage, the password before adding or
   removing a connection, the security events, the link of each account, the read
   with a button and once a day, and the state on the screen.
3. **One adapter.** Built for Pluggy Passport, with invented answers in the tests.
   Next, the account of one person for 30 days beside the file import.
4. **Cards.** Built: installments, refunds, the total of each bill and the payment of
   an invoice.
5. **A second adapter**, which proves that they are exchangeable.

## What others learned

From the public code and issues of similar applications, read on 2026-12-27.
Ideas only: some have a license that does not allow copying.

- Matching by amount and near date without a review
  [hid a real payment](https://github.com/actualbudget/actual/issues/9921).
- A cleanup of duplicates [deleted a real transfer](https://github.com/securo-finance/securo/issues/1038).
- Users of an application without a review [ask for one](https://github.com/we-promise/sure/issues/4487).
- An operation without its own check of the user gave a
  [critical failure](https://github.com/actualbudget/actual/security/advisories/GHSA-m2cq-xjgm-f668).
- A service [closed an address early](https://github.com/actualbudget/actual/issues/8087)
  and the reads stopped.
- A renewed consent [may change the identifiers](https://github.com/bangoim/bogle/issues/112).
