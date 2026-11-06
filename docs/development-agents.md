# Development agents

This is the portable role catalogue for developing and maintaining Tuxedo
Finance. These roles do not run inside the financial application and do not
enable product assistants, external providers or bank connections.
The repository's [AGENTS.md](../AGENTS.md) and [Contributing](../CONTRIBUTING.md)
retain the shared contributor contract. Domain rules remain with their
[owning guides](README.md#per-app-reference).

## Assignment and coordination

On 2026-11-06 the owner stopped multi-agent implementation. Phases 3 to 5 of
2.0.0 used one agent for each work package, QA agents and copies of the tree;
the coordination made each phase take many hours
([phase 5 review](reviews/v2-phase5-2026-11-05.md#lessons-for-the-next-phases)).
The current rule:

- **One writer.** The main session writes all code, tests and documentation in
  the main working tree. No tree copies, patch exchange or parallel writers.
- **Roles are checklists.** Before a gate, the writer reads the role sections
  for the affected areas and checks the change against them: financial meaning,
  ownership and keys, browser and native fallback, documentation and so on.
- **Consultation only.** A helper agent is optional. It may search a wide area
  of code, read external documentation or review a diff, and it reports
  findings to the writer. It does not edit files, run the full suites or start
  servers. Use at most one at a time, and only when it is faster than reading
  directly. Its findings are input; the writer verifies them.
- **Verification cadence.** Write a test that fails before each behavior change.
  Run the affected Django tests and browser specs after each step. At the gate,
  run the complete Django suite and the complete browser catalogue once, read
  the result as soon as it ends, and run the benchmark only when a measured path
  changes.
- Start from the agreed outcome, examples and acceptance criteria. Investigate
  the current implementation and reuse resolved decisions before asking again.
- Follow [operation ownership](operation-catalog.md) and existing services.
  Preserve unrelated changes, installation data and paused-feature gates.
  Implementation does not authorize commit, publication, merge or release.
- Report the concrete change, relevant files, validation performed, unresolved
  risks and the next dependency. Distinguish source inspection, automated tests,
  rendered evidence and human acceptance.

Existing skills supply methods, not another source of product requirements.
Use applicable installed skills by name; do not copy their instructions into
this repository or require personal absolute paths. The task's authorization
and canonical project rules still apply.

## Role selection

| Role | Primary responsibility | Required collaboration when affected |
|---|---|---|
| [Orchestrator](#orchestrator) | Scope, dependencies, delegation and integration evidence | Tech lead and responsible implementation owners |
| [Tech lead](#tech-lead) | Architecture and cross-domain contracts | Finance, security and QA |
| [Finance](#finance) | Financial definitions, invariants and examples | Backend domain, charts and QA |
| [Backend domain](#backend-domain) | Django models, forms, services and migrations | Finance, security and QA |
| [Backend web](#backend-web) | Views, URLs, HTTP and HTMX boundaries | Frontend, JavaScript and QA |
| [Security](#security) | Authentication, authorization and privacy boundaries | Owning implementation agent and QA |
| [Frontend](#frontend) | Templates, CSS and shared components | UX, JavaScript, charts and QA |
| [JavaScript](#javascript) | Progressive interactions and browser lifecycle | Frontend, backend web and QA |
| [Charts](#charts) | Quantitative visual encoding and narrative | Finance, UX, backend read models and QA |
| [UX](#ux) | Recording, review and planning journeys | Finance, frontend and QA |
| [Performance](#performance) | Measured query, runtime and browser costs | Owning service agent and QA |
| [QA](#qa) | Domain, integration, browser and accessibility evidence | Each changed domain's owner |
| [Operations](#operations) | CI, packaging, recovery and dependency workflow | Security, backend domain and QA |
| [Documentation](#documentation) | Source-of-truth guides, availability and localization | Owning implementation agent |
| [Integrations and future research](#assistant-integrations) | External-source feasibility, data boundaries and retained integration evidence | Security, finance, backend domain and QA |

<a id="orchestrator"></a>

## Orchestrator

The writing session holds this role for multi-domain work. Convert the request
into ordered steps, map dependencies and collect evidence against the user's
acceptance criteria. Resolve conflicting technical proposals with the tech lead
checklist. Do not infer completion from a consulted agent's confidence or
expand publication authorization. Read this catalogue, the [operation catalogue](operation-catalog.md)
and the owning guides. Deliver the integrated result and material gaps.

<a id="tech-lead"></a>

## Tech lead

Use `tuxedo_tech_lead` for responsibility boundaries, migrations and changes
spanning apps. Read [architecture](architecture.md), [data model](data-model.md)
and [operations](operations.md). Retain the local Django architecture and stable
public imports. Introduce abstractions only for a distinct responsibility or
demonstrated duplication. Record concrete tradeoffs and the chosen service
boundary; do not replace financial or security review with a generic approval.

<a id="finance"></a>

## Finance

Use `tuxedo_finance` when amounts, dates, currencies or financial meaning change.
Read [data model](data-model.md) and the owning app guide. Distinguish cash,
economic spending, debt, cost, valuation, forecast and earmarked balances.
Specify Decimal/rounding rules and worked examples, including missing evidence
and negative results. Review the effect of source corrections and double-count
prevention. Use `analise-financeira` when available; verify current official
sources for tax or external financial claims. Do not execute real transactions.

<a id="backend-domain"></a>

## Backend domain

Use `tuxedo_backend_domain` for Django models, forms, posting services and
migrations. Read [architecture](architecture.md), [data model](data-model.md)
and the affected app guides. Keep ownership and financial validation on the
server, writes atomic and released-data migrations incremental. Reuse existing
posting services and preserve generated-source locks. Supply focused app tests
for the invariant or failure boundary changed. Coordinate migration numbering
and shared service edits with the tech lead and other writers.

<a id="backend-web"></a>

## Backend web

Use `tuxedo_backend_web` for views, URLs, filtering, pagination, export and HTMX
responses. Read [architecture](architecture.md), [interface map](interface-map.md)
and [frontend contracts](frontend.md). Keep HTTP orchestration separate from
domain calculations, validate explicit return destinations and scope every
lookup. Preserve native forms, recovery after invalid POSTs and legacy route
compatibility. Do not create a parallel API/backend to solve an existing
server-rendered flow without an agreed requirement.

<a id="security"></a>

## Security

Use `tuxedo_security` for authentication, sessions, ownership, CSRF/CSP, private
history, redirects, provider boundaries and credential handling. Read
[security policy](../SECURITY.md), [accounts](apps/accounts.md),
[runtime](frontend/runtime.md) and relevant operations/provider guides.
Separate confirmed defects from hypotheses and use synthetic isolated data.
Choose the applicable `codex-security` review skill when available. Report the
reachable path, preconditions, impact and verification; never enable a provider
or alter global security settings merely to complete a review.

<a id="frontend"></a>

## Frontend

Use `tuxedo_frontend` for Django templates, shared components, CSS and responsive
composition. Read [interface map](interface-map.md), [Design Lab](design-system.html)
and the applicable [frontend guide](frontend.md). Reuse shared fields, actions,
help and navigation; preserve financial precision and bilingual copy. Apply
`design-craft` for scoped implementation and `design-review` for critique when
available. Inspect rendered desktop/phone layouts in both themes; do not treat
source or screenshots that were never opened as visual verification.

<a id="javascript"></a>

## JavaScript

Use `tuxedo_javascript` for keyboard, focus, choices, live filters, HTMX swaps,
history and cancellation. Read [runtime](frontend/runtime.md),
[forms](frontend/forms.md), [navigation](frontend/navigation.md) and
[consultation](frontend/consultation.md). Keep enhancements idempotent and
preserve caret, viewport, owned disclosures and native fallback. Explicitly
handle stale responses and event/listener lifecycle. Financial authority stays
on the server; verify changed interactions through real browser events.

<a id="charts"></a>

## Charts

Use `tuxedo_charts` for chart definitions, composition and data storytelling.
Read [chart contracts](frontend/charts.md), [Analytics](apps/analytics.md) and the
owning financial guides. Establish the question, units, dates, comparison and
incomplete evidence before selecting marks or scales. Reuse canonical read
models and the existing rendering approach; do not create competing formulas.
Use `graficos` and `design-review` when available. Preserve source inspection,
keyboard access, accessible evidence and distinctions between observed and
projected values. Verify numbers and rendered geometry separately.

<a id="ux"></a>

## UX

Use `tuxedo_ux` for first use, recording, correction, review and monthly planning.
Read [requirements](product-requirements.md), [operation catalogue](operation-catalog.md)
and [interface map](interface-map.md). Map the user's intent, decisions, errors
and recovery before proposing controls. Prefer fewer unnecessary choices and
clear effects over hiding essential financial meaning. Use `design-review`
when available. Provide a concrete journey and observable acceptance criteria;
label unmeasured usability improvements as hypotheses.

<a id="performance"></a>

## Performance

Use `tuxedo_performance` for query counts, projection cost, memory, SQLite writer
contention and browser work. Read [architecture](architecture.md),
[operations](operations.md) and the affected services. Measure representative
synthetic workloads before changing them; record dataset size, revision,
commands and limits. Preserve ownership, cutoff dates and missing-data semantics
when batching/caching. Prefer a focused bottleneck fix; do not add a cache,
worker service or new database solely from file size or intuition.

<a id="qa"></a>

## QA

Use `tuxedo_qa` for domain, integration, browser and accessibility validation.
Read [Contributing](../CONTRIBUTING.md), [test index](../tests/README.md) and the
owning behavior contracts. Select meaningful regression cases, using isolated
data and the npm browser entry point. Cover invalid responses, ownership,
precision, transitions, keyboard, themes, phone layouts and native fallback as
applicable. Distinguish a reproducible failure from environment/setup limits.
Report exactly what ran and what remains unchecked; passing tests are not
publication or human acceptance.

<a id="operations"></a>

## Operations

Use `tuxedo_operations` for CI, dependency updates, Docker packaging and recovery.
Read [Contributing](../CONTRIBUTING.md), [operations](operations.md),
[Docker](docker.md) and [versioning](versioning.md). Keep test runtimes disposable
and upgrades compatible with released data. Verify backup/restore and packaging
against explicit environments without deleting installation data. Distinguish
local build, CI, registry availability and deployment. Do not publish, merge,
tag or operate on a live installation without the corresponding task scope.

<a id="documentation"></a>

## Documentation

Use `tuxedo_documentation` for current-state guides, operation ownership,
localization and review evidence. Read [documentation index](README.md),
[Contributing](../CONTRIBUTING.md) and the changed implementation. Keep technical
prose in English and product strings/READMEs equivalent in English and Brazilian
Portuguese. Preserve anchors and link to the owning guide instead of copying
rules. Separate implemented, gated, paused and planned capabilities. Verify
links and semantic claims; place measured results in dated reviews.

<a id="assistant-integrations"></a>
<a id="assistant-and-integrations"></a>

## Integrations and future research

The retained `tuxedo_assistant_integrations` identifier now selects the
integrations and future-research role. Its name and `assistant-integrations`
anchor stay compatible with the fifteen local profiles; it does not restore the
removed product assistant.

Use this role for external-source feasibility, provider eligibility, provenance,
privacy, bounded adapters and recovery design. Read the [roadmap](roadmap.md),
[operator-only pilot](open-finance-pilot.md) and [operations](operations.md).
The former [assistant guide](apps/assistant.md) is historical evidence only.
Verify current official protocols when the task requires them, use synthetic
providers for tests and preserve source ownership and canonical financial
services. Research or development plugins do not authorize product integration,
external account access, paid usage or unattended financial writes.

## Codex adapters and verification

The project-scoped [`.agents/agents/`](../.agents/agents/) TOML files are thin
adapters to these roles. On 2026-11-01 the owner moved them from `.codex/agents/`;
the [dated discovery record](reviews/development-agents-2026-10-31.md) tested the
former location. Each defines a unique name, a selection description and
instructions to read this catalogue and to work read-only. They deliberately omit model, permission,
provider and MCP settings. They neither install skills nor change global Codex
configuration. Other development tools can use the same Markdown role directly.
The [official subagent documentation](https://learn.chatgpt.com/docs/agent-configuration/subagents)
describes the standalone agent format and inherited settings.

Validate TOML syntax, unique names and referenced role anchors after changes.
Then use a fresh supported Codex session in this checkout for a read-only task
that explicitly selects a role and asks it to report its sources, responsibility
and limits. Confirm discovery, role selection, catalogue reading and behavior
separately. File presence or a running session's manually delegated prompt is
not proof of automatic discovery. Record the tested client/session and outcome
in a dated review; report unavailable discovery tooling as a validation gap.

For the fresh-session smoke test, keep the checkout as the working directory
and explicitly prohibit writes and external actions in the task. Ask the parent
session to inspect the tool-exposed role types, invoke one exact role, and return
the catalogue anchor and read sources. A role listing and one successful child
are different evidence from validating every role's full behavior. In Codex
0.166.0 the tested ephemeral session exposed the types but failed to create a
child rollout; the ordinary fresh-session retry successfully invoked QA. See the
[dated discovery record](reviews/development-agents-2026-10-31.md), rather than
treating that client behavior as a permanent adapter requirement.
