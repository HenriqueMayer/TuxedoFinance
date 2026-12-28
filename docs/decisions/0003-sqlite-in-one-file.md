# 0003. All data is in one SQLite file

[Documentation](../README.md) / [Decisions](README.md) / 0003

- Status: accepted
- Date: 2026-07-26 (recorded on 2026-12-27 from the code and the history)

## Context

The project uses SQLite since its first commit. The original reason is not
written. One person or one home writes a few records a day.

## Options

- **A. SQLite.** No server, no password, one file to copy.
- **B. PostgreSQL.** Many writers and several hosts; a second container, its
  password, its backup and its major updates.

## Decision

A. An owner can see, copy and move the data as a file. Reads do not wait for a
write (WAL mode), and a write transaction starts as a write, so two of them
wait for each other and do not fail half way.

## Consequences

- One writer at a time. A long write makes the others wait, up to 20 seconds.
- The file must be on a disk of the same computer, not on a network drive.
- A copy of the file alone is not a backup while the server runs: see
  [Backup](../operations/backup-and-update.md).
- [0007](0007-keep-sqlite-with-a-fixed-library.md) reviews this choice for the
  next version.
