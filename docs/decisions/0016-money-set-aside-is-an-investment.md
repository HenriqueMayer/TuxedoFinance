# 0016. Money set aside in a bank is a balance investment

[Documentation](../README.md) / [Decisions](README.md) / 0016

- Status: accepted
- Date: 2026-12-28

## Context

Some banks keep money apart inside an account, with its own yield. The bank may
or may not list it in the data that it shares. The records had no rule for it:
as part of the account it looks free to spend, and as a transfer between
accounts it does not count as saved.

## Options

- **A. An account of its own.** It has a balance, but no yield, and a transfer
  to it is not saving.
- **B. An investment of the kind balance.** Deposit, withdrawal and yield
  already exist, and a deposit counts as saved.
- **C. A new kind of record.** More to build and to explain, for the same
  operations.

## Decision

B. The owner can also leave any investment out of the totals: its own card
shows the value, and no total or net worth counts it.

## Consequences

- The balance of the account is without the money that was set aside.
- A deposit to an investment out of the totals lowers the net worth, because the
  money leaves what is counted.
- A bank connection that lists this money proposes the balance of the
  investment. For a bank that does not, the owner types it.
