# Decisions

[Documentation](../README.md) / Decisions

One page for each choice that is hard to undo: what was chosen, instead of
what, and what it costs. It answers "why is it like this?" without a search in
the history.

| Number | Decision | Status |
|---|---|---|
| [0001](0001-record-decisions.md) | Decisions, plans and current behavior have separate places | Accepted |
| [0002](0002-one-image-with-api-and-client.md) | One image serves an API and a React client | Accepted |
| [0003](0003-sqlite-in-one-file.md) | All data is in one SQLite file | Accepted |
| [0004](0004-money-is-calculated-on-the-server.md) | Money is calculated on the server only | Accepted |
| [0005](0005-review-before-recording.md) | A row of a bank becomes a record only after a review | Accepted |
| [0006](0006-open-finance-by-exchangeable-adapters.md) | Open Finance by exchangeable adapters, Pluggy Passport first | Accepted |
| [0007](0007-keep-sqlite-with-a-fixed-library.md) | Keep SQLite, with a corrected library and tested backups | Accepted |
| [0008](0008-second-factor-with-allauth.md) | Second factor and sessions with django-allauth | Accepted |
| [0009](0009-separate-key-for-stored-secrets.md) | A separate key encrypts the secrets that are stored | Accepted |
| [0010](0010-private-network-for-a-phone.md) | A computer at home, by a private network first and a domain later | Accepted |
| [0011](0011-scheduled-work-by-one-command.md) | Scheduled work is one command that can run again | Accepted |
| [0012](0012-calculate-only-what-changed.md) | Calculate what changed, in place of a cache or another database | Proposed, postponed |
| [0013](0013-the-month-of-an-amount.md) | The month of an amount follows the salary that pays it | Accepted |
| [0014](0014-a-smaller-base-with-a-new-database.md) | A smaller base, with a new database | Accepted |
| [0015](0015-one-reading-of-whole-months.md) | One reading of whole months, with the saving first | Accepted |
| [0016](0016-money-set-aside-is-an-investment.md) | Money set aside in a bank is a balance investment | Accepted |
| [0017](0017-a-refund-is-a-credit-on-the-invoice.md) | A refund is a credit on the invoice | Accepted |
| [0018](0018-the-opening-balance-can-be-proposed.md) | The opening balance of a connected account can be proposed | Accepted |
| [0019](0019-purchases-before-the-first-day.md) | Purchases before the first day complete a paid invoice | Accepted |

## Rules

- **Status.** `proposed`, `accepted`, `rejected`, `deprecated`, or
  `superseded by NNNN`. Only the owner of the project changes a proposed
  record to accepted or rejected.
- An accepted record is not rewritten. A new record supersedes it.
- A number is never used twice.
- One or two pages. Start from the [template](template.md), and add the line
  to the table above.
- Write one when the choice is hard to undo, or when somebody will ask why. A
  choice of a few lines of code needs a comment, not a record.
