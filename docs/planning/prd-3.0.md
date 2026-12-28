# Requirements of 3.0

[Documentation](../README.md) / Planning / Requirements of 3.0

- **Status:** accepted by the owner of the project on 2026-12-28.

This page says what the next major version must be and how to see it. The order
of the work is in the [roadmap](roadmap.md), and the choices are in the
[decisions](../decisions/README.md). It describes **only the difference from
today**; what exists now is in [Product](../product/README.md). When 3.0 is
released, each rule moves to the page of its subject and this page is deleted.

## Why

For the question that matters most, **how much is left in each of the next
months?**, a spreadsheet is still easier than version 2.0. It has one row for the salary, one for the invoice of each card,
one for what is planned, and the balance under them.

| Problem of 2.0 | Consequence |
|---|---|
| Home answers how this month is; the months ahead are a window inside Plan | The first question of the owner is three presses away |
| An invoice exists only when each purchase was typed | Without the discipline to type, categories and invoices stay empty |
| A salary that is paid in two parts falls in two months | The month of the application is not the month of the owner |
| Some actions can record a wrong amount, or the same entry twice | The total is not trusted |
| It works on one computer, with one lock and no backup by itself | It cannot be the only place of the records |
| Many features, some without a screen | More to protect, test and draw again |

## Who it is for

One person who runs it for their own money, in Brazil: salary, credit cards with
installments, Open Finance. Anybody can install the public code for themselves.
It is not a service for other people: that brings the duties of the data
protection law and a contract with a commercial provider.

When two needs compete, the daily use of the owner wins over the public page.

## What must not change

1. The data is a file on a computer of the owner, and the application works
   without the internet.
2. Nothing leaves that computer, unless the owner turns on a connection.
3. The server calculates the money; the client shows it.
4. A row of a bank becomes a record only after a review.
5. An installation is one image and one volume.
6. English and Brazilian Portuguese, a light and a dark theme, a desktop and a
   phone.
7. A single purchase with its category is the base of every reading. A total
   that is typed lives in a simulation, and never replaces it.

## Requirements

Each one has a check of the
[readiness checklist](../development/readiness-checklist.md), or says how it is
seen.

### The months ahead

| ID | Requirement | How it is seen |
|---|---|---|
| F1 | The first screen shows the current month and the eleven after it: income, each card, what is planned, what is saved, and the balance at the end of each month | The rows of a spreadsheet of the owner fit in it, without a window |
| F2 | Each value opens what it is made of, down to the purchase, and the parts add up to it | The invoice of one card in one month: its purchases have the same total |
| F3 | A **simulation** is a separate area: typed totals (such as the invoice of a card), added rows and changed cells, for up to 12 months, saved with a name. It changes no record, and it says so | A simulation with only typed totals works in a new, empty installation |
| F4 | An amount that the owner saves every month is a row of the plan, before what is left to spend, with its part of the income in percent | Income 1,000 and 250 saved: 25%, and 750 to spend |

### The month

The rule is in [decision 0013](../decisions/0013-the-month-of-an-amount.md).

| ID | Requirement | How it is seen |
|---|---|---|
| T1 | A receipt of a recurring income can belong to the month before its date | An advance on 20 December and the rest on 5 January: both are of December |
| T2 | A purchase on a card counts in the month of its statement; every other expense in the month of its date | Paid from the account on 10 January: January |
| T3 | Every screen uses the same month, the months ahead too | One amount, the same month on Home, in Transactions and in the months ahead |

### Money and records

| ID | Requirement | Check |
|---|---|---|
| M1 | One action makes one record, also when the answer is lost or the button is pressed twice | A3 |
| M2 | A change made in another tab is not overwritten in silence | A3 |
| M3 | The application has one currency, the real | I1 |
| M4 | A new owner starts with the number format of their language, and an amount that the format cannot mean is refused | I1 |
| M5 | An amount that is accepted opens on every screen | I1 |
| M6 | A form with text asks before it closes, and survives an ended session | E1 |

### Bank connection

| ID | Requirement | Check |
|---|---|---|
| B1 | Optional: without it nothing loads, no call leaves and no text promises it | I4 |
| B2 | Rows of accounts and cards fill a review area. The bank proposes, the owner confirms; the rules of the [design](../integrations/open-finance/design.md#rules) hold | I4 |
| B3 | A purchase in installments and the rows that the bank sends for each installment meet in one record | A purchase in three parts: one record, three months |
| B9 | A row of the bank takes the place of the month that a repeating entry expects, on an account or a card, so the amount does not count twice. The review proposes the pair and the owner confirms it; the other months stay expected | A subscription of 50 expected on a card, and the bank sends 52: that month has 52, the next one 50 |
| B4 | A connected card is never marked as paid without a payment that the bank shows | I4 |
| B5 | The screen shows the last good read, and says that a consent ended | I4 |
| B6 | The keys are encrypted with a separate key, and never shown again | I4 |
| B7 | A second service can replace the first without a change of the review | A test with an invented service |
| B8 | The documentation separates what is free, what is paid and what does not use Open Finance | A reader finds the free way in the first screen of the page |

### Data safety

| ID | Requirement | Check |
|---|---|---|
| D1 | A backup before each change of the database and once a day, encrypted, with the last one shown on the screen, and a copy outside the computer that runs the application | F3 |
| D2 | A restore by one command, proved by a test | F3 |
| D3 | From 3.0 on, an update keeps the records and has a way back | I3 |
| D4 | The owner takes out every record, in an open format, and can delete a user with all records | D2 |
| D5 | The text of a statement leaves after the confirmation, or when the owner says so | D2 |

### Access

| ID | Requirement | Check |
|---|---|---|
| S1 | The owner changes the password on the screen, and gets back in without e-mail | C1 |
| S2 | A second factor with recovery codes. An installation with a public address requires it | C3 |
| S3 | A list of open sessions, each with its end; a limit without use; a record of sign-ins, new passwords, exports and restores | C1 |
| S4 | Limits hold with every server process, behind a proxy, and for a file | C3, C5 |
| S5 | A tested guide for a computer at home that stays on: first by a private network, then by a domain of the owner | F1 |
| S6 | An installation refuses to start with the example key, and closes sign-up after the first user unless told otherwise | F1 |

### Interface

The owner of the project brings the drawing of the first screen.

| ID | Requirement | Check |
|---|---|---|
| U1 | Everything in the [inventory](../architecture/interface.md) stays possible, except what [decision 0014](../decisions/0014-a-smaller-base-with-a-new-database.md) removes | The inventory |
| U2 | Recording an entry takes no more presses than today, on a phone too | Counted on both |
| U3 | WCAG 2.2 AA, both themes, both languages, long names, 320 px | B1, B4 |
| U4 | A failure says what happened and what to do | E2 |

### Speed

Measured with invented records. The times are p95: 95% of the calls are faster.

| ID | Requirement | Check |
|---|---|---|
| P1 | The [goals](#goals), with a test that counts queries and rows | E4 |

### Project

| ID | Requirement | How it is seen |
|---|---|---|
| G1 | A visitor understands the product in the first screen of the README | A person who does not know it says what it is |
| G2 | One index leads to every page, and no link is broken | A check in CI |
| G3 | No unused module, stale rule file or feature without a screen | The list of phase 1 in the [roadmap](roadmap.md) |
| G4 | Dependencies and actions are pinned and update by pull request | I5 |

## Goals

| Goal | Today | Target |
|---|---|---|
| The first screen, with two years of records | 0.46 s | 0.3 s |
| Save an entry, with two years | 0.22 s | 0.2 s |
| First opening of the page, data to load | 750 kB | 250 kB |
| P0 checks of the readiness checklist | Not all pass | All pass |
| Purchases of a connected card that the owner types | All | None |
| Time of the owner to review a week of purchases | Not measured | 5 minutes |

The speed with ten years of records is measured and not a goal of this version:
see [decision 0012](../decisions/0012-calculate-only-what-changed.md).

## What leaves

Points and miles, the month closing, other currencies and exchange rates, and
the rules of 1.x that have no screen. Each one can return later as a part of
its own. The reasons are in
[decision 0014](../decisions/0014-a-smaller-base-with-a-new-database.md).

## Not in this version

- An update from 2.x with its records.
- Payments or transfers at a bank.
- An assistant with an AI model.
- A hosted service, and a wallet shared by two users.
- Applications for a store. The page works on a phone.
- E-mail and push messages.

## Risks

| Risk | What we do |
|---|---|
| The free service closes, changes its price or does not give access | Files and typing stay complete; adapters can be exchanged; the access is confirmed before the code |
| Categories stay empty because the review takes too long | The time of the review is a goal; the application suggests the category that the owner used before |
| The application is on the internet too early | A public address waits for the end of phase 3 |
| The computer at home breaks or is stolen | An encrypted disk, and the daily copy in another place |
| Too much for one person | 3 to 6 hours a week: small pull requests, one subject each, and each phase is useful by itself |

## Open questions

| Question | Needed for | Default |
|---|---|---|
| Does any card close on the first days of the month in which it is due? | T2 | No. If one does, the card says to which month its invoice belongs |
| Does the personal account of Pluggy Passport give access by API? | Phase 4 | Ask before the code |
| Where does the second copy of the backup go? | D1 | A folder that the owner chooses, such as an external disk |
