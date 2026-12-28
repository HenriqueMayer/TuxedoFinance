# 0009. A separate key encrypts the secrets that are stored

[Documentation](../README.md) / [Decisions](README.md) / 0009

- Status: accepted
- Date: 2026-12-27, accepted on 2026-12-28

## Context

A bank connection needs a secret that opens the bank data of a person, and a
second factor needs its seed. The application must read them, so a hash is not
enough. Today the only key is `SECRET_KEY`, and the documentation says to keep
it with the backup and that losing it does no harm.

## Options

- **A. In clear in the database.** Whoever gets a backup gets the bank data.
- **B. Encrypted with `SECRET_KEY`.** No new setting. The key travels with the
  backup, and changing it to end the sessions destroys the connections.
- **C. Encrypted with a key of its own**, in a file outside the data volume.
- **D. A safe for secrets** (Vault, a hardware module). More to run than the
  application itself.

## Decision

C. AES-256-GCM of the library `cryptography`, tied to the user, the connection
and the field, so a value that is moved to another place does not open. The
application creates the key when the first secret is stored, and never writes
it in a backup.

## Consequences

- A stolen database or backup shows the records and not the bank keys. Whoever
  controls the running computer still gets everything.
- If the key is lost, the owner connects the bank again. Nothing else is lost.
- One command replaces the key, with the old one still valid for reading.
- Amounts and descriptions stay readable for the database, which must add and
  search them. An encrypted disk protects them.
