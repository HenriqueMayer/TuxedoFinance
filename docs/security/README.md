# Security and privacy

[Documentation](../README.md) / Security and privacy

What the application keeps, who can reach it, what protects it and what does
not exist yet. To report a problem, see [SECURITY.md](../../SECURITY.md).

## Where the data is

Everything is in one SQLite file on the computer that runs the application.
The application makes no outside call: no bank, no
tracker, no update check, no e-mail. The only copies are the ones that the
owner makes.

| Data | Kept | Removed by |
|---|---|---|
| Accounts, entries, cards, investments, goals | Until the owner deletes them | Each window |
| The text of a CSV statement | Until the confirmation | The confirmation, or discarding the review |
| The rows of an imported statement: date, amount, description, bank identifier | With the import, also after the undo | No screen |
| Username, e-mail, password | The password only as a hash (PBKDF2) | No screen. The e-mail is not used |
| The answers of the last saves, to not repeat a record | One day | The first save after it |
| Open sessions | Up to 14 days after the sign-in | Signing out, a new password, or a new `SECRET_KEY` |
| Language and theme | In the browser | Clearing the data of the site |

The database and a backup are **not encrypted**. Who can read the file can
read every record.

## What protects it

- **Isolation.** Every operation checks the session and the owner. A record of
  another user answers as if it did not exist.
- **Sessions.** The session cookie is not readable by scripts. Every operation
  that changes data checks a CSRF token. Signing out ends the session on the
  server.
- **Browser.** The content security policy allows scripts from the
  installation only, and no other page can embed the application. The browser
  is told to keep no answer with records, and a sign-out closes every tab.
- **Sign-in.** The number of attempts to sign in and to sign up is limited for
  each address, in the whole installation.
- **Files.** A statement is read as text, never kept as a file and never
  executed.
- **Container.** It runs as a user without privileges, without Linux
  capabilities, and its port is published on `127.0.0.1` only.

## Who can reach it

| The application answers on | Who can try | Advice |
|---|---|---|
| This computer only (the default) | Who uses this computer | Enough for daily use, with an encrypted disk and a screen lock |
| A private network between your devices | Your devices | The next step for a phone, with [TLS](../operations/README.md#access-from-another-device) |
| The network of the house | Everybody on it | Only with TLS and with sign-up closed |
| The internet | Everybody | **Not yet.** It waits for the second factor and the limits of the [roadmap](../planning/roadmap.md) |

## What the owner does

- Generate a `SECRET_KEY` and keep it private and stable. The application does
  not start with an example.
- Set `ALLOW_SIGNUPS=False` after creating the intended users.
- Use a long password that no other site has.
- Encrypt the disk of the computer, and keep backups encrypted.
- On a computer that other people use, open the application in a private
  window: a browser can keep pages that it showed.
- Update when a release has a security fix.

## What does not exist yet

These are known, and each one is in the [roadmap](../planning/roadmap.md):

- a second factor (a code of an application) and the change of a password on
  the screen;
- the list of open sessions, and a limit for a session without use;
- an encrypted backup made by the application;
- a record of sign-ins and other security events;
- the export of every record, and the deletion of a user with all records.
