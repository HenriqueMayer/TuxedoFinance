# Security and privacy

[Documentation](../README.md) / Security and privacy

What the application keeps, who can reach it, what protects it and how to
leave. To report a problem, see [SECURITY.md](../../SECURITY.md).

## Where the data is

Everything is in one SQLite file on the computer that runs the application.
The application makes no outside call: no tracker, no update check, no e-mail,
and no bank unless `TUXEDO_BANK_SERVICES` names a service. Then it calls only
the address of that service, and the bank data passes through that company. The backups stay in a folder of the same
computer until the owner takes one away.

| Data | Kept | Removed by |
|---|---|---|
| Accounts, entries, cards, investments, goals | Until the owner deletes them | Each window |
| The text of a CSV statement | Until the confirmation | The confirmation, or discarding the review |
| The rows of an imported statement: date, amount, description, bank identifier | With the import, also after the undo | Deleting the user |
| Username, e-mail, password | The password only as a hash (PBKDF2). The e-mail is optional and not used | Deleting the user |
| The key of the second factor and of the recovery codes | Encrypted, with a key that is outside the data | Turning the second factor off |
| The keys of a bank connection | Encrypted, with the same key, and tied to the user and the connection. Never shown again, exported or logged | Removing the connection |
| Sign-ins, wrong passwords and changes of the access, with address and browser | The latest 200 of each user | Deleting the user |
| The answers of the last saves, to not repeat a record | One day | The first save after it |
| Open sessions, as a digest that does not sign in | 24 hours without use, at most 14 days | Signing out, ending it in the Security window, a new password, or a new `SECRET_KEY` |
| Language and theme | In the browser | Clearing the data of the site |

The database is **not encrypted**, except the secrets above. Who can read the
file can read every record, and cannot sign in with it. A backup is encrypted.

## What protects it

- **Isolation.** Every operation checks the session and the owner. A record of
  another user answers as if it did not exist.
- **Sessions.** The session cookie is not readable by scripts. Every operation
  that changes data checks a CSRF token. Signing out ends the session on the
  server.
- **Browser.** The content security policy allows scripts from the
  installation only, and no other page can embed the application. The browser
  is told to keep no answer with records, and a sign-out closes every tab.
- **Sign-in.** Failed attempts are limited for each address and, to 10 in five
  minutes, for each username. The limit is one for the whole installation.
- **Second factor.** A code of an application (TOTP), with ten recovery codes
  that work once each. It is optional on this computer only, and required with
  `HTTPS=True`, when other devices reach the installation. A change of it asks
  for the password.
- **The key of the secrets.** A file in the volume `keys`, not in the data and
  not in a backup. Without it only the second factor and the bank
  connections stop working.
- **Backups.** Encrypted with HPKE (RFC 9180: X25519 and AES-256-GCM) for a code
  that the application shows once and does not keep. The computer makes backups
  and cannot open them. Only the first user sees them, and a new code asks for
  the password.
- **Bank connections.** None by default. Adding or removing one asks for the
  password and is in the list of events. A connection only reads.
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
| The internet | Everybody | **Not yet.** It waits for the rest of the [roadmap](../planning/roadmap.md) |

## What the owner does

- Generate a `SECRET_KEY` and keep it private and stable. The application does
  not start with an example.
- Leave `ALLOW_SIGNUPS` empty: sign-up closes after the first user. After
  creating others with `True`, empty it again.
- Turn on the second factor before other people can reach the application: who
  signs in first with the password chooses it. Keep the recovery codes away from
  the computer.
- Use a long password that no other site has.
- Encrypt the disk of the computer. Create the code of the backups, and keep it
  and one backup away from the computer.
- On a computer that other people use, open the application in a private
  window: a browser can keep pages that it showed.
- Update when a release has a security fix.

## Taking the records out, and leaving

**Settings, Your records** has both, for each user:

- One ZIP file with every record of the user, in CSV and in JSON. It has no
  password, key or session. It is not encrypted.
- The deletion of the user with every record, after the password. The database
  writes over what leaves. The backups that exist still have the records, so
  delete those files too. When the first user leaves, the next one manages the
  backups, and an installation without users opens sign-up again.
