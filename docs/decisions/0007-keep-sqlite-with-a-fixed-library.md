# 0007. Keep SQLite, with a corrected library and tested backups

[Documentation](../README.md) / [Decisions](README.md) / 0007

- Status: accepted
- Date: 2026-12-27, accepted on 2026-12-28

## Context

- Is SQLite still right for the next version? In the slowest screens, 87% to
  97% of the time is Python and not SQL (measured with ten years of records).
  Another database would not make them faster.
- The library has a problem. SQLite 3.7.0 to 3.51.2 can, in rare cases, damage
  a database in WAL mode when two connections write or checkpoint at the same
  moment ([description](https://www.sqlite.org/wal.html), section 11). It is
  corrected in 3.51.3. The image of version 2.0.0 has 3.40.1 and runs two
  server processes. Debian 12 and 13 name no correction in their packages.
- Nothing makes a backup by itself, and the container changes the database at
  each start.

## Options

- **A. PostgreSQL.** No such problem; a second container for every owner, with
  its password, backup and major updates.
- **B. SQLite on Debian**, waiting for the package.
- **C. SQLite on an Alpine image.** `python:3.12-alpine3.25` and
  `python:3.14-alpine3.25` have 3.54.1. The 610 tests of the backend pass in
  both (run on 2026-12-27, amd64). The base is 18 MB in place of 45 MB.
- **D. SQLite with the Python that `uv` installs**, on a small Debian image: the
  same interpreter as in development, with SQLite 3.55.0.

## Decision

C, with a check in CI that refuses a library older than 3.51.3. D is the way
back if a dependency has no package for Alpine.

The application also makes the backup: a command that copies the database while
it runs, checks the copy, encrypts it and can restore it. It runs before each
change of the database and once a day.

## Consequences

- The installation stays one container and one file.
- The full suite runs inside the image, not only outside. Still to try: arm64,
  and the browser journeys against the image.
- `synchronous=FULL` is worth a measurement: with today's `NORMAL`, a power cut
  can take back the last recorded entries.
- PostgreSQL returns to the table if the application must run on several
  computers, or for many people who write at the same time.
- It is done when a restored copy has equal counts and balances, in a test.
