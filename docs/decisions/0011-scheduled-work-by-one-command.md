# 0011. Scheduled work is one command that can run again

[Documentation](../README.md) / [Decisions](README.md) / 0011

- Status: proposed
- Date: 2026-12-27

## Context

Two things need to happen without the owner: a daily backup and, later, a
daily read of a bank connection. The computer of an owner is off at night, so
"every day at 3" would never run.

## Options

- **A. A queue** (Celery with Redis, or a queue in the database). Retries and
  parallel work; one or two more programs to run and to watch.
- **B. The clock of the computer** (cron, Task Scheduler). Nothing to build, and
  a different guide for each system.
- **C. One command that asks the database what is due and does it.** A second
  service of the same image runs it every few minutes.
- **D. When the owner opens the application.** No service at all. The first
  screen waits, or a backup is made only on days of use.

## Decision

C for the backup and D for the bank read, which also has a button. The command
can run twice, or after a week without power, and does each thing once.

## Consequences

- `compose.yaml` gets a second service with the same image and volume, and no
  port.
- The last run and the last error of each work are on the screen, because a
  backup that stopped is worse than none.
- A queue returns to the table when a work takes minutes or needs many retries.
