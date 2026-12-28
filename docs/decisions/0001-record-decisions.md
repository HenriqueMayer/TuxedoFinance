# 0001. Decisions, plans and current behavior have separate places

[Documentation](../README.md) / [Decisions](README.md) / 0001

- Status: accepted
- Date: 2026-12-27, accepted on 2026-12-28

## Context

The documentation of 1.x mixed how the application works with reviews, plans
and process notes. The rewrite of 2.0 removed all of it and forbade plans in
the repository. That kept the pages true, and lost the reasons: nothing says
why React was chosen, and the reason that the assistant of 1.x left (the owner
wanted a simple application) is only in an old commit. The next major version
needs a plan and several choices.

## Options

- **A. As today.** Only the current behavior. Reasons and plans stay outside.
- **B. Plans in GitHub issues.** Good for tasks. A reason is hard to find
  later, and an agent does not read it with the code.
- **C. Three places in `docs/`.** Behavior by subject, decisions in
  `decisions/`, and one plan in `planning/`.

## Decision

C, with limits that keep what the rewrite won: behavior pages describe only
what the code does; a plan lives only in `planning/`; no dated review, scan
result or process note anywhere. The format is a short form of
[MADR](https://adr.github.io/madr/), because it has a place for the options.

## Consequences

- `AGENTS.md` changes: "no plans" becomes "plans only in `docs/planning/`".
- After a release, what was built moves from the requirements to the page of
  its subject, and the requirements of that version are deleted.
- If the three places start to repeat each other, this decision failed.
