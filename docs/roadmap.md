<a id="features-awaiting-redesign"></a>

# Paused features and planned integrations

Availability follows the current source checkout and its feature gates, indexed
in the [operation catalogue](operation-catalog.md). The application version is
owned by [`pyproject.toml`](../pyproject.toml), not a duplicated roadmap milestone.
Delivered behavior belongs in the
[app guides](README.md#per-app-reference); dated evidence belongs in the
[review index](reviews/README.md).

<a id="current-milestone-validation-hold"></a>

<a id="current-milestone-release-0110"></a>

## Release evidence and current changes

The owner paused broader improvements on **2026-10-19**, then explicitly
authorized committing the completed work, merging into `main` and publishing
the Docker release on **2026-10-21**. The historical
[release PR](https://github.com/HenriqueMayer/TuxedoFinance/pull/36) retains its
exact-revision evidence. That decision does not authorize publication of later
changes, reopen deferred integrations or establish completion of every manual
acceptance item.

The current [project evolution](reviews/project-evolution-2026-10-31.md) adds
captured monthly cash planning, explicit financial correction/review flows,
chart evidence and a repository development-role catalogue. These are
source-checkout changes with their own validation record, not a new publication
authorization. The [operation catalogue](operation-catalog.md) records their
write boundaries and correction paths.

- Complete the applicable [release checks](versioning.md#preparing-a-release),
  including isolated application/browser, preview and Docker validation. Record
  exact-revision results and remaining manual checks before publication;
  historical successes do not establish a later checkout's validation status.
- Preserve installation data and supported upgrades. Record further owner
  testing feedback without marking unperformed walkthrough items complete.
- Resume deferred implementation or real bank setup only after an owner request.
  A bank connection is not a release prerequisite or part of this authorization.

## Paused interfaces

These retained features have no navigation entry and remain gated:

- **Net worth:** redesign the assets/debts presentation and explain what can
  and cannot be inferred from recorded history before exposing it again.
- **CSV/OFX statement imports:** simplify mapping, review and reconciliation
  before reopening upload, confirmation or undo. Existing posted records and
  owned read-only provenance remain inspectable. See the
  [ingestion gate](apps/ingestion.md#interface-review-gate).

Net-worth calculations remain available to other consumers. Old net-worth URLs
return to Dashboard; paused import operations return to Transactions before
executing. These gates preserve financial source records.

<a id="assistant-foundation-and-later-provider"></a>

<a id="assistant-and-optional-provider"></a>

## Removed product assistant

The product assistant was removed on 2026-11-01 at the owner's request. Chat,
the floating control, history/export pages, OAuth settings, subscription inference
and assistant-mediated financial tools are no longer product capabilities.
The [former guide](apps/assistant.md) and dated reviews remain historical
references. [Existing local data](operations.md#assistant-data-and-integrations)
is preserved; removal does not revoke external permissions.

Reintroducing an assistant or another provider connection would require a new
agreed product scope. On 2026-11-01 the owner agreed that scope for 2.0.0: a
read-only assistant with per-user API keys for the OpenAI API, the Anthropic
API and compatible endpoints. The [2.0.0 plan](v2/assistant.md) records the
design. Phase 5 implements it in the source checkout; the live provider probes
wait for checkpoint C2, and no release includes it yet. The fifteen
[development roles](development-agents.md) remain available for maintaining the
repository.

## Financial news and external evidence

Browsing and financial-news retrieval are unavailable. Development-agent plugins
and previously linked external accounts do not grant these tools to the application.
The [financial premises](assistant/financial-premises.md#future-news-consultation-preparation-only)
define future acceptance: provider eligibility, verifiable citations, freshness,
private-query minimization, safe rendering and failure behavior. Keep external
evidence, context consent and financial execution separate. These premises do
not authorize live inference, paid fallback, a new service or a scheduler.

## Personal Open Finance study

The broader target remains **Nubank, Banco Inter and Mercado Pago PF every 6–8
hours**. The [personal study](reviews/open-finance-personal-study-2026-10-18.md)
and [intraday follow-up](reviews/open-finance-intraday-study-2026-10-19.md) do not
establish a complete personal production route meeting it. Resolve eligibility,
cost, per-resource coverage/cadence, history and local recovery before selection;
local API polling is not proof of fresh bank collection.

The owner accepted a separate **free Meu Pluggy, Inter PF card-bill pilot with
daily updates**. This [24-hour exception](reviews/open-finance-intraday-study-2026-10-19.md#daily-card-bill-pilot--subsequent-owner-decision)
does not change the broader target or establish complete proxy bill coverage.
The [operator-only command](open-finance-pilot.md) already supports offline
synthetic evidence and an explicit live read with private daily observation
reuse. It makes no application database queries or financial writes and does not
reopen imports. Inter origin is operator-attested; real consent, bill coverage
and comparison with an actual statement remain unexercised.

**Real setup and pilot continuation are paused.** No bank authorization or
credential collection is pending execution. On a future owner request, first
review receiving institutions, actual permissions, cloud processing and
revocation/deletion through the [consent and privacy guide](open-finance-pilot.md#before-authorizing-real-bank-data).
Then verify free-route availability, daily freshness, historical completeness
and reconciliation against the Inter statement, including existing manual
records, purchases/payment duplication, installments, refunds and changed IDs.

Research does not authorize bank connections, credentials, commercial contact,
payment initiation or automatic ledger confirmation. Cloud hosting remains a
separate privacy and deployment-security study.
