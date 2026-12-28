# 0006. Open Finance by exchangeable adapters, Pluggy Passport first

[Documentation](../README.md) / [Decisions](README.md) / 0006

- Status: accepted
- Date: 2026-12-27, accepted on 2026-12-28

## Context

Typing entries and downloading statement files is the largest work of an owner.
A person cannot join Open Finance; the data must come through a company. The
[study](../integrations/open-finance/README.md) found one free service that
allows a self-hosted application in writing (Pluggy Passport), four paid ones,
and rules of the Central Bank that are changing. Services close addresses,
change prices and disappear.

## Options

- **A. Files only.** Nothing to build, no secret to keep, no dependency.
- **B. One service, built into the application.** The least code today, and a
  rewrite when the service changes.
- **C. Adapters inside the application**, one for each service, that fill the
  existing import review.
- **D. A separate importer container**, as Firefly III has. The keys are apart
  from the records; the owner runs a second program with its own schedule and
  its own access to the API.

## Decision

C, with A as the base that always works. The first adapter is Pluggy Passport,
with the keys of each user. The list of adapters is empty by default: without
a choice of the owner there is no menu, no call and no secret.

## Consequences

- Two libraries more (HTTP and encryption), three tables, one extra key.
- The promise "no bank connection" becomes "none, unless you turn one on", in
  the README, on the public page and in the interface.
- It waits for [0008](0008-second-factor-with-allauth.md) and
  [0009](0009-separate-key-for-stored-secrets.md): no bank secret is stored
  before them.
- Stop or change the service if Pluggy does not give API access to a common
  account, or if the rule of October 2026 closes the personal route.
- The documentation separates the ways that are free, the paid ones and the ones
  without Open Finance.
- It is done when one person used it for 30 days beside the files, without a
  double or a lost record.
