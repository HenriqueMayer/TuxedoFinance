# Design of a bank connection

[Documentation](../../README.md) / [Open Finance](README.md) / Design

> [!NOTE]
> **Accepted, not built.** The choice is in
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
  provider -->|"balance"| check["Balance check of the closing"]
```

## Parts

| Part | Holds |
|---|---|
| Adapter, one for each service | Read-only calls: state, accounts, transactions, bills, positions. It returns plain rows, never a key or an object of the service |
| `Connection` | The service, its encrypted keys, the state of the consent, the last good read, the last error |
| `LinkedAccount` | Which account of the bank is which account or card here, and from which day |
| `ExternalRecord` | The identifier of each row that arrived and what the owner decided, also when it was skipped or deleted |

The list of adapters is empty by default: no menu, no call, no extra library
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
8. A pending row is shown and not recorded.
9. The opening balance never comes from the service. A balance of the bank
   becomes a balance check that the owner accepts.
10. An identifier belongs to a connection and an account, because two services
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

## What must change first

| Today | Needed |
|---|---|
| An import is of an account | Also of a credit card |
| A skipped row leaves no trace | It is remembered |
| A match needs the same date | A window of some days, still as a suggestion |
| An identifier is unique for the bank account | Also for the service |
| A future date can only be skipped | Future installments are shown as expected |
| The month of a statement is calculated | The bill of the bank can say it |
| One entry holds a whole purchase in installments | The bank sends one row for each installment: they must meet |
| A card can pay its invoice by itself on the due date | A connected card needs the payment that the bank shows |
| The texts promise no outside call | They promise it for an installation without a connection |

## The steps

1. **Without any service.** The import accepts the file of a card, remembers
   skipped rows and searches near dates. It is useful by itself.
2. **Keys.** Encrypted storage, a new password to add or remove a connection,
   and the list of security events.
3. **One adapter**, with invented answers in the tests, then with the account of
   one person for 30 days beside the file import.
4. **Cards**: bills, installments and payments.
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
