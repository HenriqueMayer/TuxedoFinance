# Tuxedo Finance Documentation

Technical and product documentation for the current source checkout. The
canonical application version is in [`pyproject.toml`](../pyproject.toml);
dated release and validation evidence belongs in the [review archive](reviews/README.md).
Technical guides are maintained in English;
the root README is available in [English](../README.md) and
[Português (Brasil)](../README.pt-BR.md).

[Docker installation and operations](docker.md) covers local images, published
releases, persistent volumes and isolated restore rehearsals.

## Where to start

| Doc | Covers |
|---|---|
| [Contributing](../CONTRIBUTING.md) | Canonical developer setup, checks, translations, browser isolation, and documentation conventions. |
| [Interface preview](https://henriquemayer.github.io/TuxedoFinance/) | Bilingual static tour of the application using synthetic financial data. |
| [demo-data.md](demo-data.md) | Explicit creation of separate English and Portuguese demo accounts, date options and a presentation walkthrough. |
| [Preview maintenance](preview.md) | Interactive product presentation, fictional workspace examples, capture isolation and static verification. |
| [product-requirements.md](product-requirements.md) | Approved scope, requirements, acceptance criteria and release compatibility. |
| [Operation catalogue](operation-catalog.md) | User operations, availability, financial effects, owning guides and test families. |
| [Development agents](development-agents.md) | Single-writer rule, fifteen development roles used as review checklists, and read-only Codex consultation adapters. |
| [branch-testing.md](branch-testing.md) | Owner walkthrough using an isolated disposable copy; computer/phone acceptance and native fallbacks. |
| [roadmap.md](roadmap.md) | Paused interfaces and future studies; no implied availability or scheduled release. |
| [2.0.0 plan](v2/README.md) | Major release in progress: new Plan area, architecture changes and the returning assistant. Owner decisions, assumptions, phases, checkpoints and phase reviews. |
| [Personal Open Finance study](reviews/open-finance-personal-study-2026-10-18.md) | Dated PF coverage, eligibility, cadence/cost limitations and reconciliation design for Nubank, Inter and Mercado Pago; no enabled bank connection. |
| [Intraday Open Finance alternatives](reviews/open-finance-intraday-study-2026-10-19.md) | Follow-up retaining the 6–8-hour requirement, personal REST/MCP candidates and outstanding provider/resource/local-delivery evidence. |
| [Meu Pluggy bill pilot](open-finance-pilot.md) | Operator-only free personal Inter bill probe, offline preparation, hidden credential setup, daily observation reuse and preserved ledger/import gates. |
| [Retired financial premises](assistant/financial-premises.md) | Historical assistant reasoning and research boundaries; no active product integration. |
| [Retired assistant actions](assistant/actions.md) | Former review/confirmation design, preserved as historical reference. |
| [Retired assistant consultations](assistant/consultation.md) | Former evidence and simulation protocol; unavailable in the current product. |
| [architecture.md](architecture.md) | Domain boundaries, posting workflows and sources of truth. |
| [data-model.md](data-model.md) | Models, relationships, accounting rules, FX and migration compatibility. |
| [frontend.md](frontend.md) | Entry index for the responsibility-specific frontend contracts: runtime, presentation, forms, catalogue, navigation, charts, consultation and workspace compositions. Earlier section URLs remain available. |
| [interface-map.md](interface-map.md) | Application routes, screen/form/filter/action families, shared components, financial presentation exceptions and paused-feature boundaries for consistent design adoption. |
| [design-system.html](design-system.html) | Visual catalogue with the approved tokens, Paper Layers homepage, one workspace shell and compact editorial component specimens; application adoption is tracked in the interface map. |
| [operations.md](operations.md) | Native source/dependency updates, required migrations and owner-managed SQLite backup, restore, retention and rehearsal procedures. |
| [versioning.md](versioning.md) | Semantic versioning policy, automated consistency checks and release workflow. |
| [coverage-baseline.md](coverage-baseline.md) | Dated measurements, 70% combined line/branch floor, and report artifacts. |
| [Review and validation archive](reviews/README.md) | Dated investigations, delivery evidence, measured baselines and superseded interface iterations with current pointers. |

## Current checkout and feature status

The [PRD delivery-status table](product-requirements.md#current-delivery-status)
distinguishes implemented interfaces, paused workflows and removed features. The six primary destinations are Home, Transactions, Accounts,
Investments, Plan and Analytics. Their current sections and actions belong in
the [interface map](interface-map.md), with shared title/summary geometry in the
[compact workspace density contract](frontend/catalogue.md#compact-workspace-density).

| Boundary | Current reference |
|---|---|
| Local financial workspaces | Owning app guides and [operation catalogue](operation-catalog.md); source behavior, exact-revision validation and published distribution are separate states. |
| Paused statement operations and net-worth interface | [Roadmap](roadmap.md) and [code-level review gates](../core/features.py); retained calculations and owned posted-import provenance do not reopen these screens. |
| Assistant (2.0.0, phase 5) | [Design](v2/assistant.md) and [assistant data and key file](operations.md#assistant-data-and-integrations). Per-user provider keys, read-only tools and the chat at `/assistant/`; the version 1 OAuth and subscription inference stay removed. The [version 1 guide](apps/assistant.md) is historical. |
| Paused real Open Finance pilot | [Operator guide](open-finance-pilot.md) and [roadmap decision](roadmap.md#personal-open-finance-study); read-only command preparation does not connect the application or write its ledger. |

## Per-app reference

- [apps/core.md](apps/core.md) — project settings, currency registry and formatting.
- [apps/pages.md](apps/pages.md) — public landing page.
- [apps/accounts.md](apps/accounts.md) — native Django authentication and presentation preferences.
- [apps/categories.md](apps/categories.md) — income/expense categories.
- [apps/banking.md](apps/banking.md) — banks, accounts, movements, PIX, cards,
  native invoice credits, automatic/confirmed payments, loyalty and historical
  FX; Accounts, Invoices, Loyalty and Exchange rates have explicit sections.
- [apps/transactions.md](apps/transactions.md) — categorized economic events, progressive list
  filters and settlement behavior.
- [apps/demo.md](apps/demo.md) — the optional `insert_demo` command and its fictional-profile
  generator; no models or routes.
- [apps/queries.md](apps/queries.md) — typed, owner-scoped financial reads (2.0.0 R2):
  balances, availability, spending on the payment and statement bases, invoices,
  card debt, commitments and forecasts; no models and no writes.
- [apps/dashboard.md](apps/dashboard.md) — cash, cash-flow, liabilities,
  investments and net-worth read models; the net-worth interface is paused.
- [apps/analytics.md](apps/analytics.md) — the shared financial/investment analysis
  workspace and compatible chart routes, reusing existing financial services.
- [apps/investments.md](apps/investments.md) — separate position ledger using
  banks/accounts for provider and cash endpoints, with asset lifecycle and
  archived-position visibility rules, weighted cost and local dated quotes.
  My investments, History, Prices and Setup expose the existing flows; an
  independent curated emoji is a cosmetic product/asset-position preference.
- [apps/planning.md](apps/planning.md) — category budgets, goals backed by
  existing cash, reservations and deterministic local review signals. Cash flow,
  Budgets, Goals, Simulations and Alerts keep recorded money and scenarios distinct.
- [apps/ingestion.md](apps/ingestion.md) — paused local CSV/OFX operations,
  retained underlying services and available owned read-only posted history.
- [apps/sandbox.md](apps/sandbox.md) — private planning drafts, salary/budget
  scenarios, commitment snapshots and contribution/yield simulations.
- [apps/assistant.md](apps/assistant.md) — version 1 reference, historical.
  The 2.0.0 assistant is specified in [v2/assistant.md](v2/assistant.md): key
  storage, settings page, provider gateway, read-only tools, write guard, reply
  runner and chat interface. Version 1 vault files remain private installation
  data that v2 never opens. The [development profiles](development-agents.md)
  remain separate.

## Repository layout

The repository follows Django conventions, with frontend tooling shared by the
application and static preview:

| Path | Responsibility |
|---|---|
| Django app directories | Domain code and migrations, with focused Python tests in each app's `tests/` package. Views/forms with distinct responsibilities use packages with explicit public exports. |
| `assets/` | Tailwind configuration and CSS source input; compiled rather than served directly. |
| `static/` | Versioned assets served by Django, including compiled CSS, JavaScript and brand files. |
| `tests/` | Explicit Playwright configurations, application specs grouped by domain, preview browser tests and repository-tool/JavaScript unit tests; Django tests stay in their apps. |
| `preview/` | Self-contained bilingual static tour published by GitHub Pages. |
| `.github/` | Workflows and repository rules; local preview tooling belongs to `scripts/preview/`. |
| `scripts/` | Small repository-wide maintenance and validation commands, including isolated preview capture in `scripts/preview/`. |
| `docs/` | Product, architecture, data, operations and frontend documentation. |
| `docs/frontend/` | Canonical interaction and presentation guides, reached through `docs/frontend.md`; app guides retain financial rules and deliberate domain exceptions. |
| `.agents/agents/` | Project-scoped read-only role adapters referencing the portable [development catalogue](development-agents.md); no global configuration or product runtime agents. |
| `.local/` (ignored) | New disposable test runtime, diagnostics, browser reports, coverage and lint caches. Never installation data. |

Root entries retain Django's launcher, dependency manifests/lockfiles,
Docker/Compose and project policies. Tailwind configuration is explicitly loaded
from `assets/tailwind.config.js`; the disposable browser runner explicitly loads
`tests/playwright.config.js`. Preview tests use their own configuration under
`tests/preview/`. The application and preview share the same locked frontend
toolchain. Existing root artifacts, environments, databases and backups are
preserved when new tool outputs move to `.local/`.

## Canonical references

Keep each rule with its owner instead of copying the same instructions into
every guide:

| Question | Source of truth |
|---|---|
| How do I install this version? | The matching release's root README and [operations](operations.md)/[Docker guide](docker.md). |
| How do I contribute or validate a change? | [Contributing](../CONTRIBUTING.md); [AGENTS.md](../AGENTS.md) adds the agent-facing entry contract. |
| How should a control look and behave? | [Visual catalogue](design-system.html), [frontend contracts](frontend.md) and [route/component map](interface-map.md). |
| Which financial rules and service boundaries apply? | [Architecture](architecture.md), [data model](data-model.md) and the owning app guide. |
| Is an interface available or paused? | [Roadmap](roadmap.md), the owning app guide and its code-level feature gate. |
| What was measured or approved in an earlier iteration? | The [dated archive](reviews/README.md); its test counts and screenshots do not certify the present checkout. |

When changing a workflow, update its owning guide and link the shared contract.
Keep historical reports dated and clearly labelled, with pointers to the current
guide. Do not turn local logs, copied credentials, database contents or transient
preview paths into installation instructions.

## Documentation status

These documents describe the source checkout; the [version contract](versioning.md#source-of-truth)
identifies its application version. Earlier release authorization and exact-revision
checks remain dated evidence, not authorization for a new change or proof of
current publication, manual acceptance or optional-provider eligibility. Supported
released installations use the committed incremental migrations and preserve
existing records. The historical clean reset applied only to pre-release legacy
schemas; it is not an instruction to reset a released installation. See
[Docker updates](docker.md#update) before upgrading.

The repository does not include a runtime demo database, shared account or fixed
credential. Normal new accounts receive only the approved default categories.
The optional [`insert_demo` command](demo-data.md) creates a new, separate account
with synthetic financial records only when explicitly run; it is not part of
setup, migrations or signup. The developer-only preview capture command creates
disposable synthetic records in a guarded temporary database, deletes that
database after capture, and commits only screenshots.

Dependency maintenance and local database operations are documented in
[operations.md](operations.md). The database owner is responsible for choosing
backup storage, permissions, encryption and retention, and for rehearsing a
restore before relying on a backup.

The installation database, `.env` and any retained historical
`assistant-private` vault are private files/directories ignored by Git. A clean
clone creates its database with `manage.py migrate`, including empty historical
compatibility tables, without creating a vault. Installation owners choose how
to protect and back up existing files. A database-only backup does not include
old vault material; follow the
[retained-data boundary](operations.md#assistant-data-and-integrations).
