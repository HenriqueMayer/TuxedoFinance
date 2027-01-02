# 0018. The opening balance of a connected account can be proposed

[Documentation](../README.md) / [Decisions](README.md) / 0018

- Status: accepted
- Date: 2027-01-01 (accepted by the owner on the same day)

## Context

The [design](../integrations/open-finance/design.md) said that an opening balance
never comes from the service. A new owner with several banks then had to find, for
each account, the balance of a past day, which no bank shows in its first screen.

## Options

- **A. The owner types it.** Nothing is wrong by calculation, and the first use stops
  at the first account.
- **B. A proposal that the owner checks.** The balance of the bank today, without the
  rows since the first day that is read. The screen says how it was calculated, and
  shows the balance of today beside it.
- **C. The application records it by itself.** Fast, and against
  [0005](0005-review-before-recording.md).

## Decision

B. The owner still decides, and has both numbers to compare with the bank.

## Consequences

- With every row confirmed, the balance here is the one of the bank.
- A service that leaves a row out makes the proposal wrong by that row. The balance
  check of the first review shows the difference.
- A value that the service does not say stays empty and is asked for. The closing day
  of a card is always typed: Open Finance does not give it.
