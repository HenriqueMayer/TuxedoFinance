# 0014. A smaller base, with a new database

[Documentation](../README.md) / [Decisions](README.md) / 0014

- Status: accepted
- Date: 2026-12-28

## Context

Version 2.0 kept the financial rules of 1.x and added screens for most of them.
The owner wants a simple application, and has no record in 2.0 that must be
kept.
Each feature that stays must be drawn again, tested, translated and protected.

## Options

- **A. Keep everything**, and update 2.x with its records. No loss, and the
  largest work of the next versions goes to features that nobody uses.
- **B. Remove what is not used, keep the tested rules, and start with an empty
  database.**
- **C. Write the application again.** The rules of invoices, installments and
  salary have hundreds of tests; a new version would learn the same defects
  again.

## Decision

B. These parts leave:

| Part | Why |
|---|---|
| Points and miles | No use in the plan of a month |
| Month closing | The review area of the bank takes its place |
| Other currencies and exchange rates | One currency removes a class of wrong totals |
| Rules of 1.x without a screen (splits, IOF of a redemption, invoice credits, investment fees and others) | Code that nobody can use |

The parts that stay are separate Django applications with their own rules, so a
part can return later without a change of the others.

## Consequences

- **3.0 does not update a 2.x installation.** The release says it first, as 2.0
  did about 1.x. The 2.x images stay available.
- The migrations start again from one initial state. From 3.0 on, an update
  keeps the records.
- An investment in another currency is recorded by its value in reais.
- Bringing back another currency later is a large change. That is the price of
  this choice.
- It is done when each part has left the code, the API, the client, the
  demonstration, the texts and the documentation.
