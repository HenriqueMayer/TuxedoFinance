# Requirements of 3.0

[Documentation](../README.md) / Planning / Requirements of 3.0

- **Status:** draft. It becomes the plan when the owner of the project accepts
  it.
- **Date:** 2026-12-27

This page says what the next major version must be and how to see it. The order
of the work is in the [roadmap](roadmap.md), and the choices are in the
[decisions](../decisions/README.md). It describes **only the difference from
today**; what exists now is in [Product](../product/README.md). When 3.0 is
released, each rule moves to the page of its subject and this page is deleted.

## Why

Version 2.0 has the right rules. It is not yet something to trust with ten
years of a life, on any device, without a second thought:

| Problem | Seen on 2026-12-27 |
|---|---|
| Some actions can record a wrong amount or the same entry twice | A lost answer and a second press make two entries. A total adds reais and dollars |
| It gets slow with the years | With ten years of records, saving an entry takes 1.8 s and the longest analysis 13 s |
| The data depends on the memory of the owner | No automatic backup, and the update changes the database without one |
| Access has one lock | No second factor and no change of the password on the screen |
| Recording is manual work | Each statement is a file to download and send |
| It works on one computer only | No supported way from a phone |

## Who it is for

One person, or the people of one home, who run it on their own computer. In
Brazil first: reais, credit cards with installments, CLT salary, Open Finance.

*Assumption to confirm.* A service for other people is another product: it
brings the duties of the data protection law and a contract with a commercial
provider.

## What must not change

1. The data is a file that the owner has, and the application works without the
   internet.
2. Nothing leaves the computer, unless the owner turns on a connection.
3. The server calculates the money; the client shows it.
4. A row of a bank becomes a record only after a review.
5. An installation is one image and one volume. No second program is required.
6. English and Brazilian Portuguese, a light and a dark theme, a desktop and a
   phone.
7. A 2.x installation updates to 3.0 with its records.

## Goals

The times are p95: 95% of the calls are faster. Ten years are 15,000 entries,
measured on one laptop.

| Goal | Today | Target |
|---|---|---|
| Home, with ten years | 1.6 s | 0.3 s |
| The slowest screen, with ten years | 13 s | 1 s |
| Save an entry, with ten years | 1.8 s | 0.15 s |
| Each step of an import of 300 rows | 7.1 s | 1.5 s |
| First opening of the page, data to load | 750 kB | 200 kB |
| Start of the server with data | 6.2 s | 2.5 s |
| Memory after use | 324 MB | 200 MB |
| P0 checks of the [readiness checklist](../development/readiness-checklist.md) | Not all pass | All pass |
| Statement rows of a connected bank that the owner types or downloads | All | None |
| From the download to the first entry, following the guide | Not measured | 10 minutes |

## Requirements

Each one has a check of the readiness checklist, or says how it is seen.

### Money and records

| ID | Requirement | Check |
|---|---|---|
| M1 | One action makes one record, also when the answer is lost or the button is pressed twice | A3 |
| M2 | A change made in another tab is not overwritten in silence | A3 |
| M3 | Amounts of two currencies are never added without a rate, and a missing rate is named | I1 |
| M4 | A new owner starts with the number format of their language, and an amount that the format cannot mean is refused | I1 |
| M5 | An amount that is accepted opens on every screen | I1 |
| M6 | A form with text asks before it closes, and survives an ended session | E1 |

### Speed

| ID | Requirement | Check |
|---|---|---|
| P1 | The targets of the goals, with a test that counts queries and rows | E4 |
| P2 | The time of a screen does not grow with the years that it does not show | E4 |
| P3 | 200 writes, 20 at a time, are all stored and synchronized | E4 |

### Data safety

| ID | Requirement | Check |
|---|---|---|
| D1 | A backup before each change of the database and once a day, encrypted, with the last one shown on the screen | F3 |
| D2 | A restore by one command, proved by a test | F3 |
| D3 | An update has a way back, proved from the version before | I3 |
| D4 | The owner takes out every record, in an open format, and can delete a user with all records | D2 |
| D5 | The text of a statement leaves after the confirmation, or when the owner says so | D2 |

### Access

| ID | Requirement | Check |
|---|---|---|
| S1 | The owner changes the password on the screen, and gets back in without e-mail | C1 |
| S2 | A second factor with recovery codes; passkeys as an extra | C3 |
| S3 | A list of open sessions, each with its end; a limit without use | C1 |
| S4 | Limits hold with every server process, behind a proxy, and for a file | C3, C5 |
| S5 | A tested guide for a phone, without opening a port to the internet | F1 |
| S6 | An installation refuses to start with the example key, and closes sign-up after the first user unless told otherwise | F1 |

### Bank connection

| ID | Requirement | Check |
|---|---|---|
| B1 | Optional: without it nothing loads, no call leaves and no text promises it | I4 |
| B2 | Rows fill the existing review; the rules of the [design](../integrations/open-finance/design.md#rules) hold | I4 |
| B3 | The screen shows the last good read, and says that a consent ended | I4 |
| B4 | The keys are encrypted with a separate key, and never shown again | I4 |
| B5 | A second service can replace the first without a change of the review | A test with an invented service |

### Interface

The owner of the project will bring the drawing. Until then only the frame is
fixed:

| ID | Requirement | Check |
|---|---|---|
| U1 | Everything in the [inventory](../architecture/interface.md) stays possible, or its removal is a decision | The inventory |
| U2 | Recording an entry takes no more presses than today, on a phone too | Counted on both |
| U3 | WCAG 2.2 AA, both themes, both languages, long names, 320 px | B1, B4 |
| U4 | A failure says what happened and what to do | E2 |

### Project and GitHub page

| ID | Requirement | How it is seen |
|---|---|---|
| G1 | A visitor sees the product and understands it in the first screen of the README | A person who does not know it says what it is |
| G2 | One index leads to every page, and no link is broken | A check in CI |
| G3 | The repository has no unused module, stale rule file or old public branch | The list of phase 1 in the [roadmap](roadmap.md) |
| G4 | Dependencies and actions are pinned and update by pull request | I5 |

## Not in this version

- Payments or transfers at a bank.
- An assistant with an AI model. The owner of the project removed it on
  2026-11-08, for a simple application.
- A hosted service, accounts for other people, and a wallet shared by two
  users.
- Applications for a store. The page works on a phone.
- E-mail and push messages.

## Risks

| Risk | What we do |
|---|---|
| The free service closes, changes its price or does not give access | Files stay complete; adapters can be exchanged; ask before the code |
| The faster calculation gives another result | The full calculation stays, and a test compares both |
| The new interface arrives late | Phases 1 to 4 do not depend on it, and each one is a release |
| A new sign-in locks the owner out | Recovery codes, and a command on the computer |
| Too much for one person | Each phase has its own value; the project can stop after any of them |

## Open questions

Without an answer, the default holds.

| Question | Default |
|---|---|
| Is it for you and your home only? | Yes |
| May the first bank connection be Pluggy Passport? | Yes, after its answer about access |
| Where does the second copy of the backup go? | A folder that the owner chooses, such as an external disk |
| Do the records of a 2.x installation have to move to 3.0? | Yes |
| May 3.0 leave a feature of 2.x out? | Only by a decision record |
