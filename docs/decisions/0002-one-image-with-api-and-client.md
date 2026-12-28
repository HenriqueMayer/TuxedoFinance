# 0002. One image serves an API and a React client

[Documentation](../README.md) / [Decisions](README.md) / 0002

- Status: accepted
- Date: 2026-11-10 (recorded on 2026-12-27 from the code and the history)

## Context

Version 1.x rendered its pages on the server with Django templates and HTMX.
Version 2.0 started on 2026-11-10 with an API and a separate client. The
history has the change, and **no written reason for it or for the choice of
React**. The reasons below are the ones that the code shows today.

## Options

- **A. Pages on the server** (1.x). One language, one build.
- **B. An API and a client, in two containers.** Each one can be replaced
  alone; the owner of an installation runs and updates two.
- **C. An API and a client, in one image.** Django serves both.

## Decision

C. One container is the simplest thing that an owner can run. The client uses
types that are generated from the API, so the two cannot drift, and the public
demonstration is the same client with recorded answers.

## Consequences

- One origin: the session cookie and the content security policy stay strict,
  and no CORS is necessary.
- An operation and its screen change in one commit. The API makes no promise to
  other programs.
- Two languages and two sets of dependencies to keep.
- A new interface can replace `web/` without a change of the financial rules.
