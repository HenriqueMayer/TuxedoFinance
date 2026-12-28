# API

[Documentation](../README.md) / [Architecture](README.md) / API

The API has 103 operations under `/api`. The client is its only supported
consumer, so an operation can change with the client in one commit. The full
reference is the OpenAPI schema: `/api/openapi.json` on a running server, or
`web/src/api/schema.json` in the repository.

## Conventions

- **Session.** Every operation needs the Django session, except four: the
  health read, the session read, sign in and sign up. The schema file is
  public too.
- **CSRF.** Cookie authentication checks the CSRF token on unsafe methods.
  Sign in and sign up change state without a session, so they call
  `config.security.require_csrf`.
- **Owner.** A record of another user answers 404 when it is named in the
  address, and a field error when it is named in the request body
  (`config.ownership`).
- **Errors.** A refused value (400 or 422) answers
  `{"detail": ..., "errors": {field: [messages]}}`. Keys follow the request
  fields; a message without a field uses the key `__all__`. The answers 401,
  403, 404 and 429 have only `detail`. The message is in the language of
  `Accept-Language`.
- **Values.** Amounts travel as decimal strings. Calendar dates travel as ISO
  strings.

A new operation has two tests besides its rule: without a session, and with a
record of another user.

## Groups

The routers are mounted in `backend/config/api.py`.

| Mount | Operations | Subject |
|---|---|---|
| `/api/session` | 5 | The session, sign in, sign up, sign out, preferences |
| `/api/banking` | 21 | Accounts, credit and debit cards, invoices and their payments, transfers, exchange rates, the Wallet read, the instruments of an entry |
| `/api/loyalty` | 8 | Points programs, their entries and redemptions |
| `/api/ledger` | 16 | Transactions, the suggestion for a title, the monthly schedule of a repeating entry, categories with their CSV export and import |
| `/api/imports` | 8 | Statement import: upload, columns, decisions, confirmation, undo, discard |
| `/api/incomes` | 5 | Recurring incomes with their receipts |
| `/api/investments` | 8 | Positions, their value and their operations |
| `/api/plan` | 23 | The month plan, the limit and budgets, goals, the forecast, the sheet and saved sheets, the calculators, the month closing |
| `/api/reports` | 8 | `home`, `month`, `net-worth`, `analysis`, `analysis/month`, `items/{investment,account,card}/{id}` |
| `/api/health` | 1 | Says that the server answers, and its version. The container health check reads it |

After a change of an operation, write the types again:
[Development](../development/README.md#after-a-change-of-the-api).
