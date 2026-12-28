# 0004. Money is calculated on the server only

[Documentation](../README.md) / [Decisions](README.md) / 0004

- Status: accepted
- Date: 2026-11-10 (recorded on 2026-12-27 from the code and the history)

## Context

The same total appears on Home, in Transactions, in an invoice and in the
analysis. Two places that calculate it will disagree one day. JavaScript
numbers are binary fractions, and `0.1 + 0.2` is not `0.3`.

## Options

- **A. The client adds what it has.** Fast, and wrong as soon as a page has
  only a part of the rows.
- **B. The server calculates, the client shows.** Every figure needs a request.

## Decision

B. Amounts are decimals in Python and text on the way to the client. Rules live
in models and services; an operation calls them; the client writes them on the
screen. The only arithmetic of the client is the length of a bar.

## Consequences

- One rule, one test, for every screen and for the demonstration.
- A figure under the pointer or a selected period comes from the server too.
- The speed of a screen is the speed of the server:
  [0012](0012-calculate-only-what-changed.md).
