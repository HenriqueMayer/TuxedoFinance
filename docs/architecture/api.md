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
- **Errors.** A refused value (400 or 422) and a conflict (409) answer
  `{"detail": ..., "errors": {field: [messages]}}`. Keys follow the request
  fields; a message without a field uses the key `__all__`. The answers 401,
  403, 404 and 429 have only `detail`. The message is in the language of
  `Accept-Language`, and in plain words: `config.api.plain_message` replaces
  the technical text of the schema library.
- **Values.** Amounts travel as decimal strings. Calendar dates travel as ISO
  strings.

## One action, one record

- **A key for each action.** A request that writes can have the header
  `Idempotency-Key`. The answer of a request that worked is stored with its
  key, in the transaction that wrote the records (`config.once`). The same
  request again gets the stored answer and writes nothing. The same key with
  other values answers 409. A refused request leaves its key free. An answer
  is kept for one day.
- **A version for each record.** A record with a form has a `version`,
  calculated from the values that the form shows (`config.versions`). A change
  that sends it in `If-Match` answers 409 when the record is not that version
  any more. A request without the header is not checked.

The client does both in `web/src/data/save.ts`: `useSave` holds the key of the
form until a save works, and the version that the form opened with. A new hook
that writes uses it. The import of a statement does not: a batch has a state,
and each of its steps works once. A limit and a reservation are one value, so
the last one holds.

A new operation has two tests besides its rule: without a session, and with a
record of another user.

## Groups

The routers are mounted in `backend/config/api.py`.

| Mount | Operations | Subject |
|---|---|---|
| `/api/session` | 5 | The session, sign in, sign up, sign out, preferences |
| `/api/banking` | 18 | Accounts, credit and debit cards, invoices and their payments, transfers, the Wallet read, the instruments of an entry |
| `/api/ledger` | 16 | Transactions, the suggestion for a title, the monthly schedule of a repeating entry, categories with their CSV export and import |
| `/api/imports` | 8 | Statement import: upload, columns, decisions, confirmation, undo, discard |
| `/api/incomes` | 5 | Recurring incomes with their receipts |
| `/api/investments` | 8 | Positions, their value and their operations |
| `/api/plan` | 20 | The month plan, the limit and budgets, the saving rule, goals, the forecast and the parts of its values, the sheet and saved sheets, the calculators |
| `/api/reports` | 8 | `home`, `month`, `net-worth`, `analysis`, `analysis/month`, `items/{investment,account,card}/{id}` |
| `/api/health` | 1 | Says that the server answers, and its version. The container health check reads it |

After a change of an operation, write the types again:
[Development](../development/README.md#after-a-change-of-the-api).
