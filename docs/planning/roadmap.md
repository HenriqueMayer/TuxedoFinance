# Roadmap

[Documentation](../README.md) / Planning / Roadmap

The order of the work from 2.0 to 3.0. This is a plan, **not what the
application does today**, and it has no dates. What each item must be is in the
[requirements](prd-3.0.md); the letters and numbers point there and to the
[readiness checklist](../development/readiness-checklist.md).

| Phase | In one line | Release |
|---|---|---|
| [1. Right](#phase-1-right) | Correct what records or shows a wrong amount, and what blocks a release | 2.1 |
| [2. Safe](#phase-2-safe) | Backups by themselves, a second factor, a phone | 2.2 |
| [3. Fast](#phase-3-fast) | The same speed with two and with ten years of records | 2.3 |
| [4. Connected](#phase-4-connected) | The bank fills the review, for whoever wants it | 2.4 |
| [5. New interface](#phase-5-new-interface) | The drawing of the owner, on the same rules | 3.0 |

Each phase is a release with a value of its own. The order matters in three
places: 2 comes before 4, because a bank key needs a safe place; 3 comes before
4, because a connection brings more rows; and 1 comes before everything. The
drawing of phase 5 can start at any time.

Size: **S** is a setting or a few lines, **M** several files, **L** a new part.

## Phase 1. Right

| Item | Size | Serves |
|---|---|---|
| The browser journeys pass on every day of the month (today four fail from day 24 on, and block every pull request) | S | I6 |
| The total of Transactions separates the currencies | S | M3 |
| An operation of an investment uses an account of its currency, and a missing rate is named in place of a cost of zero | M | M3 |
| A new owner starts with the number format of their language; an impossible amount is refused; the largest amount opens everywhere; JPY has no cents | M | M4, M5 |
| One action, one record: a key for each form, and a version of each record | M | M1, M2 |
| A save works without the internet when the server is on the same computer | S | E1 |
| A form asks before it closes with text | S | M6 |
| Long names fit a phone | S | U3 |
| Extreme values, an unknown address, a server that is off and an ended session have a clear message | M | U4 |
| Dates of a CSV that are offered are accepted; the size limit of a statement is one number; the number format holds everywhere | S | I2 |
| Django with the current corrections; the image with a corrected SQLite library ([0007](../decisions/0007-keep-sqlite-with-a-fixed-library.md)); a healthy container with `HTTPS=True` | M | C4, F1 |
| Limits for sign-in and for files, safe defaults, and what a browser keeps | M | S4, S6 |
| Pinned actions, updates by pull request, a check of links, the rule file equal to the real rule | S | G2, G4 |
| Unused modules and messages leave | S | G3 |
| On GitHub, by the owner: private reports on, the text of the About box, the empty wiki off, the old public branches | S | G1, G3 |

**Done when** every P0 check passes except the ones of phase 2 (F3, I3, C1), CI
is green on day 28, and 2.1 is published.

Security corrections are not described here before they are released. The
[changelog](../../CHANGELOG.md) names them with the version.

## Phase 2. Safe

| Item | Size | Serves |
|---|---|---|
| Backup and restore as commands of the application: checked, encrypted, before each change of the database and once a day ([0011](../decisions/0011-scheduled-work-by-one-command.md)) | L | D1, D2 |
| A test that updates the last release with data, and goes back | M | D3 |
| New password on the screen, second factor, recovery codes, list of sessions ([0008](../decisions/0008-second-factor-with-allauth.md)) | L | S1, S2, S3 |
| The key for stored secrets ([0009](../decisions/0009-separate-key-for-stored-secrets.md)) | M | B4 |
| Security events that the owner can read: sign-in, new password, export, restore | M | S3 |
| Export of every record, and deletion of a user | M | D4 |
| The text of a statement leaves after the confirmation | S | D5 |
| The guide for a phone, followed on a real one ([0010](../decisions/0010-private-network-for-a-phone.md)) | M | S5 |

**Done when** every P0 check passes, and an owner who loses the computer and the
phone gets back in with a copy and a recovery code.

## Phase 3. Fast

| Item | Size | Serves |
|---|---|---|
| Measurements with 2 and 10 years of invented records, that anybody can run; limits of queries and rows in the tests | M | P1 |
| Quick wins: compressed and permanent files of the client, compiled Python in the image, one server process with threads, pages of Transactions and invoices that load only their rows | S | P1 |
| An entry derives only its own movements and invoices ([0012](../decisions/0012-calculate-only-what-changed.md)) | L | P1, P3 |
| The card debt in one pass, and one read of the sources for each request | L | P2 |
| An import works in groups, not row by row | M | P1 |
| The client loads a window and a language when they are used | M | P1 |
| CI in less than two minutes | S | G4 |

**Done when** the targets of the [goals](prd-3.0.md#goals) hold with ten years
of records, and the full calculation gives the same amounts as the fast one.

## Phase 4. Connected

| Item | Size | Serves |
|---|---|---|
| The import accepts the file of a card, remembers skipped rows and searches near dates | M | B2 |
| Answers of Pluggy to the [open questions](../integrations/open-finance/README.md#open-questions) | S | B5 |
| Connections, the read with a button and once a day, and the state on the screen ([0006](../decisions/0006-open-finance-by-exchangeable-adapters.md)) | L | B1 to B4 |
| The first adapter, and an invented one for the tests and for the public page | M | B5 |
| Bills, installments and payments of a connected card | L | B2 |
| The guide of activation, with the fields of the application | S | B1 |

**Done when** one person used it for 30 days beside the files, without a double
or a lost record, and removing the connection leaves the records whole.

## Phase 5. New interface

Starts from the drawing of the owner. Before the first line of code:

1. Each screen of the drawing is compared with the
   [inventory](../architecture/interface.md): what stays, what moves, what
   leaves.
2. What leaves, and each new pattern, becomes a [decision](../decisions/README.md).
3. `web/DESIGN.md` is written again, before the screens.
4. One complete task (record an entry) is built and used on a phone. Then the
   rest.

| Item | Size | Serves |
|---|---|---|
| The new interface, screen by screen, with the journeys as the proof | L | U1 to U4 |
| New images, the public page and the picture that GitHub shows with a link | M | G1 |
| Update from 2.x with data, and the [readiness checklist](../development/readiness-checklist.md) in full | M | D3 |

**Done when** the checklist says `GO`, and 3.0 is published.

## Not planned

Payments, an assistant, a hosted service, applications for a store, a wallet
shared by two users. The reasons are in the
[requirements](prd-3.0.md#not-in-this-version).

## How this page changes

An item leaves when its release is published; the changelog keeps it. A new
idea enters with the requirement that it serves. Order changes here, and only
here.
