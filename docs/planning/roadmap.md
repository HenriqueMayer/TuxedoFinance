# Roadmap

[Documentation](../README.md) / Planning / Roadmap

The order of the work from 2.0 to 3.0. This is a plan, **not what the
application does today**, and it has no dates. What each item must be is in the
[requirements](prd-3.0.md); the letters and numbers point there and to the
[readiness checklist](../development/readiness-checklist.md).

| Phase | In one line |
|---|---|
| [0. Release 2.1](#phase-0-release-21) | What is ready, with the security corrections |
| [1. Clean base](#phase-1-clean-base) | Less code, a new database, the month of the owner, right amounts |
| [2. The months ahead](#phase-2-the-months-ahead) | The drawing of the owner, the first screen, the simulation |
| [3. Protected](#phase-3-protected) | Password, second factor, backups, and a computer at home that stays on |
| [4. Connected](#phase-4-connected) | The bank fills a review area |
| [5. Domain and 3.0](#phase-5-domain-and-30) | Reachable from anywhere, and published |

The order matters in three places: 1 comes first, because no screen is drawn
for a feature that leaves; 3 comes before 4, because a bank key needs a safe
place; and a public address waits for 3. Phases 1 to 4 live in `develop`;
nothing is released between 2.1 and 3.0 except a security correction.

Size: **S** is a setting or a few lines, **M** several files, **L** a new part.

## Phase 0. Release 2.1

| Item | Size | Serves |
|---|---|---|
| The browser journeys pass on every day of the month: they run on one fixed day | S | I6 |
| Security corrections, and the image with a corrected SQLite library ([0007](../decisions/0007-keep-sqlite-with-a-fixed-library.md)). The [changelog](../../CHANGELOG.md) names them with the version | M | S4, S6, C4 |
| On GitHub, by the owner: private reports on, the text of the About box, the empty wiki off | S | G1, G3 |

**Done when** 2.1.0 is published and an installation of 2.0.0 updated to it.

## Phase 1. Clean base

| Item | Size | Serves |
|---|---|---|
| Points and miles, the month closing, other currencies and the 1.x rules without a screen leave the code, the API, the client and the demonstration, one pull request each ([0014](../decisions/0014-a-smaller-base-with-a-new-database.md)) | L | G3, M3 |
| New initial migrations and an empty database | M | G3 |
| The month of a receipt, and one month rule for every screen ([0013](../decisions/0013-the-month-of-an-amount.md)) | M | T1 to T3 |
| One action, one record: a key for each form, and a version of each record | M | M1, M2 |
| The number format of the language; an impossible amount is refused; the largest amount opens everywhere | M | M4, M5 |
| A save works without the internet when the server is on the same computer; a form asks before it closes with text | S | E1, M6 |
| Extreme values, an unknown address, a server that is off and an ended session have a clear message; long names fit a phone | M | U3, U4 |
| Compressed files of the client, compiled Python | S | P1 |
| Pinned actions, updates by pull request, a check of links, the rule file equal to the real rule | S | G2, G4 |

**Done when** the checks I1, A3, E1 and I2 pass, and the application has no
feature without a screen.

## Phase 2. The months ahead

Starts from the drawing of the owner, which can be made during phase 1. Before
the first line of code: each screen is compared with the
[inventory](../architecture/interface.md), each new pattern becomes a
[decision](../decisions/README.md), and `web/DESIGN.md` is written again.

| Item | Size | Serves |
|---|---|---|
| The first screen: twelve months, the rows, the balance, and the way down to a purchase | L | F1, F2 |
| Saving as a row of the plan | M | F4 |
| The simulation as an area of its own, with typed totals for each card | M | F3 |
| The other screens on the new language, screen by screen, with the journeys as the proof | L | U1 to U4 |

**Done when** the owner stops using the spreadsheet for one month.

## Phase 3. Protected

| Item | Size | Serves |
|---|---|---|
| New password on the screen, second factor, recovery codes, list of sessions, record of security events ([0008](../decisions/0008-second-factor-with-allauth.md)) | L | S1, S2, S3 |
| Backup and restore as commands: checked, encrypted, before each change of the database and once a day ([0011](../decisions/0011-scheduled-work-by-one-command.md)) | L | D1, D2 |
| The key for stored secrets ([0009](../decisions/0009-separate-key-for-stored-secrets.md)) | M | B6 |
| Export of every record, deletion of a user; the text of a statement leaves after the confirmation | M | D4, D5 |
| The guide for a computer at home with a private network, followed on a real one ([0010](../decisions/0010-private-network-for-a-phone.md)) | M | S5 |

**Done when** every P0 check passes, and an owner who loses the computer and the
phone gets back in with a copy and a recovery code.

## Phase 4. Connected

| Item | Size | Serves |
|---|---|---|
| The review area accepts cards, remembers skipped rows, searches near dates and joins installments | L | B2, B3 |
| Connections, the read with a button and once a day, and the state on the screen ([0006](../decisions/0006-open-finance-by-exchangeable-adapters.md)) | L | B1, B5, B6 |
| The first adapter, and an invented one for the tests and for the public page | M | B7 |
| Bills and payments of a connected card | M | B4 |
| The guide of activation, with the fields of the application, by price | S | B8 |

**Done when** the owner used it for 30 days without a double or a lost record.

## Phase 5. Domain and 3.0

| Item | Size | Serves |
|---|---|---|
| The guide for a domain of the owner, with the second factor required | M | S2, S5 |
| New images, the README and the public page | M | G1 |
| The [readiness checklist](../development/readiness-checklist.md) in full | M | All |

**Done when** the checklist says `GO`, and 3.0 is published.

## Not planned

Payments, an assistant, a hosted service, applications for a store, a wallet
shared by two users. The reasons are in the
[requirements](prd-3.0.md#not-in-this-version). Speed with ten years of records
waits for the need: [0012](../decisions/0012-calculate-only-what-changed.md).

## How this page changes

An item leaves when its release is published; the changelog keeps it. A new
idea enters with the requirement that it serves. Order changes here, and only
here.
