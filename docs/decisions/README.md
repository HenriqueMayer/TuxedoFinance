# Decisions

[Documentation](../README.md) / Decisions

One page for each choice that is hard to undo: what was chosen, instead of
what, and what it costs. It answers "why is it like this?" without a search in
the history.

| Number | Decision | Status |
|---|---|---|
| [0001](0001-record-decisions.md) | Decisions, plans and current behavior have separate places | Proposed |
| [0002](0002-one-image-with-api-and-client.md) | One image serves an API and a React client | Accepted |
| [0003](0003-sqlite-in-one-file.md) | All data is in one SQLite file | Accepted |
| [0004](0004-money-is-calculated-on-the-server.md) | Money is calculated on the server only | Accepted |
| [0005](0005-review-before-recording.md) | A row of a bank becomes a record only after a review | Accepted |
| [0006](0006-open-finance-by-exchangeable-adapters.md) | Open Finance by exchangeable adapters, Pluggy Passport first | Proposed |
| [0007](0007-keep-sqlite-with-a-fixed-library.md) | Keep SQLite, with a corrected library and tested backups | Proposed |
| [0008](0008-second-factor-with-allauth.md) | Second factor and sessions with django-allauth | Proposed |
| [0009](0009-separate-key-for-stored-secrets.md) | A separate key encrypts the secrets that are stored | Proposed |
| [0010](0010-private-network-for-a-phone.md) | A phone reaches the application by a private network | Proposed |
| [0011](0011-scheduled-work-by-one-command.md) | Scheduled work is one command that can run again | Proposed |
| [0012](0012-calculate-only-what-changed.md) | Calculate what changed, in place of a cache or another database | Proposed |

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
