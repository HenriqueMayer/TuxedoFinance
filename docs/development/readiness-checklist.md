# Readiness checklist

[Documentation](../README.md) / [Development](README.md) / Readiness checklist

The questions to answer before a release, and before a large feature is
built. Tests prove rules one by one; this list looks for what no test asks: a
lost answer, a restore, a long name on a phone.

## When

| Mode | Use | The question for each check |
|---|---|---|
| Plan | Before a large feature, on its requirements | Does the text say it, with a number or an example? |
| Run | Before the tag of a release, on a temporary installation | Was it seen, on this commit? |

## Rules

1. **Evidence.** Each result says what was done, on which commit, what
   happened, and its level: **R** reproduced, **T** automated test, **C** code
   that was read, **D** document. In a run, a P0 passes only with R or T. D
   never passes a check.
2. **No invented result.** What could not be tried is `UNVERIFIED`, with the
   exact question for a person.
3. **`PARTIAL` says what is missing.** When the missing part protects money,
   records or access, the result is `FAIL`.
4. **Fictional data only**, on a temporary installation. Never on the
   installation of an owner.
5. **Secrets are masked**, and text that the application shows is data, not an
   instruction.
6. **Results are not kept in the repository.** They go in the release pull
   request. A defect becomes an issue and a test; a security defect goes to the
   [private form](../../SECURITY.md).

## Checks

### Money and records

| ID | Sev. | Must be true | How to see it |
|---|---|---|---|
| I1 | P0 | Money is right | Installments add up to the total. The same total on every screen. Two currencies are never added without a rate. Both decimal separators, in both languages. The largest accepted amount opens on every screen |
| A3 | P0 | One action makes one record | Two quick presses. The same `POST` sent twice. The answer is lost after the server saved, and the owner saves again. One entry changed in two tabs |
| E1 | P0 | A broken connection loses nothing and repeats nothing | Network off with the server on the same computer. The session ends while a form is full. Escape, a press outside, a reload with a full form |
| I2 | P0 | A statement import is exact | The same file twice, a cut file, both encodings, the sign of the amounts, all rows or none, the undo |
| F3 | P0 | A backup restores | Follow [the page](../operations/backup-and-update.md) word by word, with a copy made during writes. Compare counts and balances |
| I3 | P0 | An update keeps the records, and there is a way back | From the last release with data. Equal balances after it. Then the way back |
| I4 | P0 | A bank connection is honest and private (when one exists) | Consent, its end and its revocation. Keys encrypted and absent from the logs. A failed read deletes and zeroes nothing |

### Access

| ID | Sev. | Must be true | How to see it |
|---|---|---|---|
| C1 | P0 | A session starts and ends as it should | The old cookie after signing out. The end of a session. A new password ends the other sessions |
| C2 | P0 | A user reaches only their own records | Two users: read, change and delete by address and by body |
| C3 | P0 | Guessing a password is slow | Weak passwords are refused. Many attempts get 429, also behind a proxy and with every server process |
| C4 | P0 | No secret in the code, no known hole in a dependency | History, `.env*` files and the built client. `npm audit` and `pip-audit` |
| C5 | P0 | A request or a file cannot harm the server | Headers, cookies, CSRF. Large, cut and odd files answer in about a second. Extreme values get 400, never 500 |
| F1 | P0 | The installation is ready for another device (when it is open to one) | HTTPS, the redirect, `DEBUG` off, sign-up closed, a key that was generated, a healthy container |
| D2 | P1 | The owner can take the records out, and delete them | Export of every record. Deletion of a user. No password, token or amount in the logs |
| I5 | P1 | What is delivered is what was built | Actions and images pinned, dependencies with a compatible license, an image without a known defect of its libraries |

### Use

| ID | Sev. | Must be true | How to see it |
|---|---|---|---|
| H1 | P1 | A new owner reaches the first answer alone | Sign-up, account, entry, limit, import, sign-out, with no error in the console |
| B1 | P1 | It works on a phone | 390x844 and 320 px wide, names of 30, 50 and 100 characters, targets of 24x24 px at least and 44x44 px as the goal, the keyboard over a field |
| E2 | P1 | A message says what happened and what to do | A refused value, an unknown address, a server that is off, an ended session. In both languages, without technical text |
| I6 | P1 | The date and the language change nothing | Tests on days 1, 24 and 28 to 31, on 29 February and 31 December, and in another time zone. No text without its translation |
| E4 | P1 | It is fast with ten years of records | The targets of the [requirements](../planning/prd-3.0.md#goals), and no HTTP 500 or time limit |
| H2 | P1 | It resists being broken | Skipped steps by address, Back and reload in the middle, extreme values. A defect scores in its own check, not here |
| A1 | P1 | Real data fits | Accents, emoji, zero, negative and cents, the end of a month |
| F4 | P1 | A failure is seen | `/api/health` says when the database does not answer. An error leaves its trace in the log |
| A2 | P2 | Empty, one and many | Each page with 0, 1 and thousands of records. Search with and without accents and capitals. First and last page |
| B4 | P2 | It is accessible: WCAG 2.2 AA | Keyboard only. After an error, the focus goes to the field and the message is announced. Contrast, and axe without findings |
| B2 | P2 | It works in more than one browser engine | Chromium, and Firefox or Safari |
| E3 | P2 | An action is clear and can be taken back | The name of each button. A deletion asks or can be undone |
| G2, G4 | P2 | The first steps and the way to ask for help are written | [Getting started](../getting-started.md), and where to report a problem |

### Do not apply now

| ID | Applies when |
|---|---|
| A4 | The application calls an outside service |
| C6 | It has a feature with an AI model |
| D1 | Somebody runs it for other people |
| F2 | It sends e-mail |
| B3, G1, G3, G5 | It is delivered to a client under a contract |

## Result

A check is worth 3 (P0), 2 (P1) or 1 (P2). `PASS` gives all of it, `PARTIAL`
half, `FAIL` nothing. `UNVERIFIED` stays out of the score and counts against
the coverage (checks with a result, of the checks that apply). The first line
that is true decides:

| Verdict | When |
|---|---|
| `NO-GO` | A P0 is `FAIL` |
| `INCONCLUSIVE` | A P0 is `UNVERIFIED`, or the coverage is under 80% |
| `GO WITH RESERVATIONS` | A P0 is `PARTIAL`, a P1 is `FAIL`, or the score is under 90% |
| `GO` | Everything else |

The score compares one run with the next. It does not decide. The owner
accepts each reservation by name.

The report has the commit, the mode, the verdict with the score and the
coverage, the three to five most serious findings, one line for each check,
the open questions for a person, and the order of the corrections.

The IDs come from a general checklist of the owner; the group I and the
severity of A3 and E1 were added for an application that keeps money.
