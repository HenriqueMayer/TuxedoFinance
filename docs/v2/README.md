# Tuxedo Finance 2.0.0 plan

**Status:** Planned on 2026-11-01. Owner decisions are recorded below. Phase 0
added test guards without product changes
([review](../reviews/v2-phase0-2026-11-01.md)). Phase 1 started on 2026-11-01
at the owner's request; its status is in the [delivery plan](delivery.md#phase-1-engine-and-synchronization-m).
On 2026-11-02 the owner accepted assumptions A1–A20 as written and authorized
phases 2 to 4, with one local commit per phase after its gate, on this branch.
Phases 1 to 4 are complete ([phase 1](../reviews/v2-phase1-2026-11-02.md),
[phase 2](../reviews/v2-phase2-2026-11-02.md),
[phase 3](../reviews/v2-phase3-2026-11-03.md),
[phase 4](../reviews/v2-phase4-2026-11-04.md)). On 2026-11-05 the owner
accepted checkpoint C1 as delivered, kept the current synchronization cost as a
recorded deviation and authorized phase 5 without the live provider probes,
which keep checkpoint C2. Phase 5 packages 5.1–5.5 are complete
([phase 5](../reviews/v2-phase5-2026-11-05.md)). The work stopped after phase 2
at the owner's request; on 2026-11-03 the owner asked for phase 3 and then
phase 4, each with a local commit after its gate. This plan itself does not authorize commit,
push, merge, release or publication.

**Base:** commit `d46f6bd` on branch `feat/planning-and-project-evolution`. The
owner committed the 2026-11-01 working tree (assistant removal, captured cash
planning and review fixes) and asked for phase 0 on this branch. See
[Prerequisites](#prerequisites).

## Purpose

Version 2.0.0 is a major release with four parts:

1. Replace the Plan area with a new concept and a new interface.
2. Change the domain model and architecture where this makes daily use more
   reliable and the code easier to change.
3. Make sure that the changes in item 2 are sufficient, and name the gaps that
   remain.
4. Bring back the assistant "Tuxedo". It has a persona, knows the user's
   financial data and reads it safely. Each user configures the provider, the
   API key and the model in Settings.

## Documents

| Document | Contents |
|---|---|
| [Plan area](plan-area.md) | New concept, terms, routes, screens, calculation rules, invariants, data migration and acceptance journeys. |
| [Architecture](architecture.md) | Occurrence engine, read layer, writes on page load, recurring commitments, reconciliation, plan models, scenarios, app boundaries and compatibility. |
| [Assistant](assistant.md) | Settings, key storage, provider gateway, read-only tools, safety controls, persona, interface, tests and threat model. |
| [Delivery](delivery.md) | Phases, work packages, agent roles, file ownership, verification gates, release preparation and risks. |

## Evidence

Three read-only audits ran on 2026-11-01 with the roles in the
[development role catalogue](../development-agents.md): UX with Finance,
Tech lead with Backend domain, and Integrations with Security. The main
observations:

- The Plan area has 5 section tabs and 3 simulation sub-tabs. It shows
  5 different "available" amounts and runs 4 separate cash forecasts. No screen
  answers "how much can I still spend this month".
- The app uses 3 spending bases. Plan uses the payment basis. Budgets, the
  salary calculator, Home and Analytics use the invoice reference month or the
  statement month. Category limits therefore cannot add up to monthly spending.
- "Reserve" names 5 different mechanisms. In Brazilian Portuguese, two different
  actions have the same label, "Reservar saldo".
- Goals have no time dimension: no monthly contribution and no projected
  completion month.
- The expansion of recurring and installment sources into months and card
  statements exists in about 7 modules (estimate: about 500 overlapping lines).
- 8 page GETs run a full ledger synchronization inside the SQLite write lock.
  With 10,000 synthetic sources, synchronization took 703 ms of the 1,459 ms
  median Home request ([performance review](../reviews/performance-evolution-2026-10-31.md)).
- Recurrence is a set of flags on `Transaction`. A changed amount also changes
  past months. One occurrence cannot be skipped, adjusted or confirmed.
- The removed assistant had 5,881 lines of application code. 26% of these lines
  served the ChatGPT subscription OAuth flow and its credential vault. The
  owner-scoped reads, the monthly simulation, the run lifecycle, the safe
  Markdown renderer and the exports do not depend on one provider.

## Confirmed owner decisions

The owner made these decisions on 2026-11-01.

| ID | Decision |
|---|---|
| D1 | Monthly spending is the card invoices paid in the month plus the spending paid without a card (payment basis). |
| D2 | The Plan area becomes a monthly plan with three sections: This month, Next months and Goals. It must answer: how much can I still spend; am I within my category limits; how much to save for each goal and when it is reached; what happens in the next months and what if. |
| D3 | The payment basis applies in the whole application: Home, Plan and category limits. Analytics adds an option to show the purchase or statement month. |
| D4 | The assistant supports three providers in 2.0.0: the OpenAI API, the Anthropic API and endpoints compatible with the OpenAI API (for example a local server). |
| D5 | The assistant reads and simulates only. It never writes financial data. |
| D6 | Each user configures their own provider, API key and model. The assistant reads only the data of that user. |
| D7 | The 2.0.0 domain scope includes recurring commitments (amount changes from a month, skipped or adjusted occurrences, optional confirmation) and reconciliation with the bank balance. |
| D8 | Faster entry suggestions and statement imports are not in 2.0.0. They are candidates for 2.x. |

## Working assumptions

These defaults come from the audits. The owner accepted all of them as written
on 2026-11-02. The owner can still change one before its work package starts.

| ID | Assumption | Source |
|---|---|---|
| A1 | Left to spend is the lower of the plan remainder and the cash remainder. The screen names the limiting value. | Plan audit |
| A2 | Category limits and the spending target repeat every month until the owner changes them from a given month. Existing budget rows keep their single-month meaning. | Plan and architecture audits |
| A3 | A goal gets an optional planned monthly contribution. The projected completion month is calculated. Goal allocations keep their meaning. There is no dated contribution log in 2.0.0. | Plan audit |
| A4 | Available money is the bank cash of accounts that take part in planning, minus earmarks. Cash pots show separately as money that can be redeemed. | Plan audit |
| A5 | Expected income comes only from recorded and recurring sources. There is no separate planned-income field. | Plan audit |
| A6 | Duplicate and price-increase checks move to a review list in Transactions. Plan attention keeps limits, goals and cash shortages. Home shows Left to spend and an attention summary. | Plan audit |
| A7 | The salary and yield calculators open from context, not from a tab. Saved salary and yield drafts become a read-only archive. Saved cash-flow drafts open as saved what-if scenarios. | Plan audit |
| A8 | On the payment basis, the categories of a card invoice count in the month in which the invoice is due. | Plan audit |
| A9 | An amount change on a recurring source applies from a selected month onward by default. Confirmation of occurrences is an opt-in setting for each recurring source. | Architecture audit |
| A10 | Next months uses live data by default. A saved scenario keeps its frozen capture and offers a comparison with current data. | Plan and architecture audits |
| A11 | The financial calendar uses a configurable time zone, `TUXEDO_TIME_ZONE`, with the default `America/Sao_Paulo`. | Architecture audit |
| A12 | Page GETs synchronize at most once each day per user (step A). Later, page GETs write nothing (step B). A management command repairs derived rows after direct database edits. | Architecture audit |
| A13 | The assistant is not a seventh primary destination. It opens from the top bar and from contextual "Ask Tuxedo" links, on a full page at `/assistant/`. | Assistant audit |
| A14 | A dedicated key file encrypts API keys. Its default location is the data directory, and an environment variable can change the path. | Assistant audit |
| A15 | The assistant replies in the interface language. Transaction notes are not sent by default. Conversations stay until the user deletes them. Cost is shown as tokens; prices are optional user input. | Assistant audit |
| A16 | v2 reuses the retained `Conversation`, `Message` and `GenerationRun` tables. `ProviderConnection`, `AuthorizationAttempt` and `ActionProposal` stay unused. v2 never reads the old credential vault. | Assistant audit |
| A17 | All migrations stay in the chain, without squashing. The Docker upgrade test adds v1.0.0 as a baseline. | Architecture audit |
| A18 | A reconciliation adjustment exists only after explicit owner confirmation. It is a separate ledger movement that the owner can remove. Statement imports keep their rule that closing discrepancies never create an adjustment. | Delivery plan |
| A19 | The installation gate `TUXEDO_ASSISTANT_ENABLED` is on by default. No data goes to a provider before a user saves a key and acknowledges the privacy notice. The operator can turn the gate off. The audit proposed off by default; the plan changes this because each user already opts in explicitly. | Delivery plan |
| A20 | A compatible endpoint can be used only when the operator adds its base URL to `TUXEDO_ASSISTANT_COMPATIBLE_ENDPOINTS`. The default list is empty. This prevents requests to internal addresses chosen by a user. | Assistant audit |

## Out of scope for 2.0.0

- Category and account suggestions during entry (D8).
- Statement imports (D8). The import gate stays closed.
- Write proposals from the assistant (D5).
- Remote or phone access as a supported deployment.
- Scheduled notifications and automatic backups.
- Cadences other than monthly for recurring sources.

## Prerequisites

1. The owner commits the current working tree. The current changes and the v2
   changes must not mix in one review. The agent does not commit or create
   branches without an explicit request. Done on 2026-11-01 (`d46f6bd`).
2. The v2 work starts on a branch from the updated `main`, as the
   [release workflow](../versioning.md#preparing-a-release) requires. Decided
   on 2026-11-02: the work continues on `feat/planning-and-project-evolution`.
   That branch starts from the `main` tip `f534cb4`. The commits stay local
   until the owner reviews them; nothing is pushed or merged.
3. The owner revokes the old ChatGPT authorization and then decides what to do
   with the retained vault directory. v2 never opens it.
