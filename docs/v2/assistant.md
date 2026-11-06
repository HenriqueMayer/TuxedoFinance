# Assistant in 2.0.0

**Status:** In implementation (phase 5). Decisions D4–D6 and assumptions
A13–A16 of the [2.0.0 plan](README.md) apply. The removed assistant is
documented in the [historical guide](../apps/assistant.md) and in its code at
commit `7d09d22`. The provider details in the gateway table were checked
against the official provider documentation on 2026-11-05 (package 5.2); On
2026-11-06 the first C2 probes reached Groq through the compatible adapter and
fixed two defects ([review](../reviews/v2-c2-probes-2026-11-06.md)); OpenAI,
Anthropic and Gemini have not received a live request yet.

## Scope

- Persona "Tuxedo, your financial assistant" / "Tuxedo, o seu assistente
  financeiro" with versioned financial premises.
- Reads the owner's financial data through read-only tools and calculates
  simulations. It never writes financial data (D5).
- Each user configures provider, API key and model in Settings (D6).
- Providers in 2.0.0: the OpenAI API, the Anthropic API and endpoints compatible
  with the OpenAI API (D4).

Not in scope: write proposals, the ChatGPT subscription OAuth flow, web search,
attachments and scheduled runs.

## Installation controls

The operator sets these environment variables. They limit what users can
configure.

| Variable | Default | Effect |
|---|---|---|
| `TUXEDO_ASSISTANT_ENABLED` | `true` | `false` removes the assistant routes and entry points for all users. |
| `TUXEDO_ASSISTANT_PROVIDERS` | `openai,anthropic,compatible` | The providers that users can select. |
| `TUXEDO_ASSISTANT_COMPATIBLE_ENDPOINTS` | empty | Allowlist of base URLs for compatible endpoints, for example a local server. Empty means that no compatible endpoint can be used. |
| `TUXEDO_ASSISTANT_KEY_FILE` | `<data directory>/assistant.key` | The key file that encrypts API keys (A14). |
| `TUXEDO_ASSISTANT_MAX_OUTPUT_TOKENS`, `TUXEDO_ASSISTANT_MONTHLY_TOKENS` | Conservative values set in the implementation | Upper limits for the user values. |

The old `ASSISTANT_*` variables have no effect.

## Settings page

A new "Assistant" page links from Settings. `BaseCurrencyForm` does not change.

| Field | Rule |
|---|---|
| Enabled | Requires the installation gate, a saved key (or an allowlisted endpoint that needs no key) and an acknowledged privacy notice. |
| Provider | OpenAI, Anthropic or a compatible endpoint from the allowlist. |
| API key | Password field that can only be replaced. It is never shown again. The page shows the provider, the last four characters and the date saved. |
| Model | Selected after an explicit "Load models" POST, or typed in and validated. |
| Reasoning effort or temperature | "Model default" sends nothing. A provider rejection shows as a field error. There is no silent retry. |
| Output tokens and monthly tokens | User values below the installation limits. |
| Data scope | Notes are excluded by default (A15). The user can exclude data areas. |

Actions: Save, Remove key, Test connection, Load models and Delete all assistant
data. Each action is a POST with CSRF protection. A GET never contacts a
provider. Test connection sends a fixed synthetic prompt without tools and
without financial data. It uses tokens.

## Key storage

- Authenticated encryption with a dedicated random key file (A14). A database
  copy alone does not contain the key. A backup of the full data volume does,
  unless the operator moves the key file.
- The stored value is bound to the user and credential IDs.
- Key IDs allow rotation. A management command encrypts again with a new key.
- A missing or wrong key file fails closed. Users then enter their API keys
  again. A new key file never overwrites existing ciphertext.
- API keys never go into HTML, JSON, the session, the cache, messages or logs.
  Views use `sensitive_post_parameters` and `sensitive_variables`. Logs contain
  fixed codes and redact `Bearer` and `x-api-key` values.
- The `cryptography` package returns as a dependency after a check of its
  current version and advisories.
- Removing a key or deleting the user deletes the ciphertext.

## Provider gateway

Terms:

- An **adapter** converts one model turn for one provider into typed events.
- The **orchestrator** runs the tool loop, the budgets, tool dispatch, the
  audit records and storage.
- The **conformance suite** is a set of scenario tests that every adapter must
  pass.

Adapter contract: `capabilities()`, `list_models()` and
`turn(request, cancellation)`. `turn` yields text deltas, one complete batch of
tool calls with an opaque continuation, usage, a final event with the stop
reason, or a normalized error. Adapters do not run tools, do not retry and do
not change the model or the provider. They run outside database transactions.
Tests inject the transport.

| | OpenAI API | Anthropic API | Compatible endpoint |
|---|---|---|---|
| Endpoints | Fixed `/v1/responses` and `/v1/models` | Fixed `/v1/messages` and `/v1/models` | Allowlisted base URL with `/chat/completions` and `/models` |
| Authentication | Bearer key | `x-api-key` and `anthropic-version: 2026-10-21` headers | Bearer key, optional |
| Tool calls | `function_call` and `function_call_output` items | `tool_use` and `tool_result` blocks | Tool-call deltas joined by `index` (the documentation does not state the join rule); an explicit probe checks tool support |
| Continuation | Reasoning items with `encrypted_content`, taken from `response.output_item.done`, with `store: false` | `thinking` and `redacted_thinking` blocks, unchanged and in order | Plain messages |
| Reasoning effort, temperature | Effort `none` to `max` (each model accepts a subset); temperature | Effort `low` to `max` (`output_config.effort`); API version 2026-10-21 refuses temperature | Temperature; usage only with `stream_options.include_usage` |
| End of stream | `response.completed` | `message_stop` (no `[DONE]`) | `[DONE]` |

Limits: connect 10 s, read 15 s, total 90 s (up to 300 s for compatible
endpoints). At most 5 rounds and 10 tool calls per reply. Tool arguments and
results are limited to 16 KiB. One active reply per user and a limit for the
installation. Token usage is stored for each run, and the monthly limit is
checked before Send.

Transport: the standard-library HTTP client, as in the removed adapter. No
redirects and no environment proxies. The official Anthropic SDK retries
timeouts, conflicts, 429 and 5xx answers two times by default, which conflicts
with the no-retry rule.

Endpoint safety: compatible endpoints must be on the operator allowlist. They
use HTTPS, except loopback addresses. The resolved IP address is checked against
the allowlist entry. Accepted limit: the check runs immediately before the
connection, but certificate validation needs the host name, so the socket is not
pinned to the checked address.

Continuation size: the opaque state of one tool batch is limited to 192 KiB, below
the 512 KiB request limit. The first live probe (package 5.6) measures the real
size.

## Tools

All tools call the read layer `FinanceReader` ([Architecture R2](architecture.md#r2-typed-read-layer)).
The owner comes from the session and is checked again around each call. The
model never supplies a user. Schemas are strict.

| Tool | Read layer | Purpose |
|---|---|---|
| `get_overview(month)` | `availability`, `spending`, `plan_month` | Left to spend, monthly spending and attention items |
| `list_accounts()` | `balances` | Accounts, balances and earmarks |
| `search_transactions(filters)` | sources | Bounded pages of transactions |
| `get_transaction(id)` | sources | One transaction; notes only if enabled |
| `list_invoices(card, months)` | `invoices`, `card_debt` | Card invoices and debt |
| `get_month_plan(month)` | `plan_month` | Spending target, category limits and goal contributions |
| `list_goals()` | `goals` | Goals, backed amounts and projections |
| `get_forecast(months)` | `forecast` | Baseline for the next months |
| `get_portfolio()` | `portfolio` | Investment positions |
| `get_category_report(period, basis)` | `spending` | Spending by category |
| `get_exchange_rates()` | rates | Recorded exchange rates |
| `simulate_month(changes)` | `forecast` with adjustments | What-if calculation without saving |

## Safety controls

- **Runtime write guard.** While a tool runs, the database connection refuses
  every statement except SELECT (for example with `connection.execute_wrapper`;
  verify the SQLite option).
- **Fresh data without writes.** Tools read through R2, which needs no write
  after [R3 step B](architecture.md#r3-page-loads-without-writes). Until then,
  tool results state when derived rows were last synchronized.
- **Minimization.** Pages of at most 20 rows, results of at most 15,000 bytes,
  no bulk export tool, notes only when enabled and asked for. Open Finance pilot
  observations are never sent.
- **Prompt injection.** Prompt injection means instructions hidden in data that
  the model reads, for example in a transaction title. Controls: control and
  bidirectional characters are removed; record text goes only in typed fields
  marked as untrusted; the instructions say that this text is not an
  instruction; there are no network or write tools; links and images in replies
  are inert; the content security policy blocks requests to other hosts; tool
  budgets limit how much the model can read.
- **Audit.** A `ToolInvocation` record stores the run, sequence, tool,
  normalized arguments (limited size), status, row count, bytes and duration.
  It never stores results. Each reply shows "Consulted: …". Audit records are
  deleted with the conversation.

## Persona and instructions

- Version 7 keeps the identity text and the financial premises of version 6.
- It removes the claims about ChatGPT.
- It builds its capability section from the tools that are enabled, so it never
  claims a tool that is not present.
- Each run stores `instructions_version`.
- The reply language is the interface language (A15). Tool values stay in
  canonical form.

## Interface

- Full page at `/assistant/`: conversation list and conversation detail (A13).
  The six primary destinations do not change. Entry points: a top-bar action,
  the Settings page and contextual "Ask Tuxedo" links.
- The composer is a normal form. With JavaScript, the reply streams and a Stop
  action is available. Without JavaScript, the server waits and then redirects.
- Replies use the safe Markdown renderer, a reference footer that the server
  checked, the "Consulted" summary and the tokens used.
- History: pagination, rename, delete, and Markdown export.
- The private-history contract of [AGENTS.md](../../AGENTS.md) applies.
- A versioned privacy notice must be acknowledged before the first use. It lists
  what is sent (the question, up to 19 earlier turns and tool results with names,
  amounts, dates and categories; notes only if enabled), the provider host, the
  fact that provider retention follows the user's provider terms, local storage,
  backups and cost.

## Data compatibility

- The app label `assistant` and migrations `0001`–`0006` stay. An active app
  config replaces `RetiredAssistantConfig`. New migrations start at `0007`.
- Reused tables: `Conversation` and `Message`; legacy conversations are visible
  as read-only. `GenerationRun` gets nullable fields for credential, provider,
  `instructions_version` and token usage.
- Unused tables: `ProviderConnection`, `AuthorizationAttempt` and
  `ActionProposal` (A16). A later major release can remove them after an owner
  decision.
- New models: `AssistantSettings`, `ProviderCredential` and `ToolInvocation`.
  User deletion deletes them.
- v2 never opens the old credential vault directory. The owner revokes the old
  ChatGPT authorization and then decides about the directory.
- The retirement tests change to v2 gate tests. The storage, deletion and
  legacy-variable tests stay.

## Testing

- A synthetic adapter for Django and browser tests. Sockets are blocked in the
  test server, and external hosts are blocked in the browser.
- The conformance suite runs for each adapter with synthetic transcripts: text,
  tool batches, split deltas, an empty final output list, missing usage, end of
  file, oversized events, malformed JSON, duplicate call IDs, unknown tools,
  HTTP 401, 403, 429 and 5xx, timeouts, cancellation and a wrong content type.
- Security regressions: foreign IDs for each tool, the write guard, the key in
  no output (HTML, JSON, logs, debug pages, exports), external calls only from
  POST, the endpoint allowlist, injection fixtures, budget exhaustion and inert
  old variables.
- Live checks: one synthetic probe for each provider with the owner's key and
  explicit owner authorization, then an evaluation with the offline cases. The
  results go into a dated review.

## Threat model

| Asset | Threat | Control |
|---|---|---|
| API key | Shown again in HTML, autofill or history | Never prefilled; `autocomplete="off"`; redirect after save; masked hint only |
| API key | Leak through logs or debug pages | Fixed log codes; sensitive-data decorators; redaction |
| API key | Copy of the database or a backup | Encryption with a separate key file; binding to user and credential IDs |
| API key | Read by another user | Owner filter; no Admin page. Accepted limit: an operator with file system access can decrypt |
| Records | Another user's data through IDs from the model | No user parameter; owner filter; tests for each tool |
| Records | More data than necessary sent | Page and size limits; notes opt-in; 19-turn history; privacy notice |
| Records | Data sent out through prompt injection | No network or write tools; inert output; content security policy; text clean-up; budgets |
| Records | Request to an internal address (server-side request forgery) | Fixed hosts; allowlist; HTTPS except loopback; no redirects or proxies; resolved IP check |
| Ledger | Writes caused by the model | Read-only tools; runtime write guard |
| Conversations | Exposure through history or another session | Private-history contract; session binding; authorization checked between chunks |
| Billing | Unbounded usage | Limits on rounds, calls, time and tokens; one run per user; no automatic retry |
| Availability | All server threads busy | One run per user; installation limit; timeouts |
| State changes | CSRF, or a GET that calls a provider | POST with CSRF only |
| Answers | Invented figures | Figures only from tools; server-checked references; evaluation before release |

## Implementation notes

- The Anthropic adapter work package loads the `claude-api` skill and current
  official documentation before it writes code.
- The OpenAI and compatible adapters use current official documentation
  (Context7 or the provider documentation).
- The removed code at `7d09d22` is a source for the transport, the stream parser,
  the run lifecycle, the safe Markdown renderer, the exports and the prompts.
  Copy only what the conformance suite covers.

## As built in phase 5 (2026-11-05)

Phase 5 implements this design in packages 5.1 to 5.4. These details complete or
change the sections above:

- **Settings page.** One route answers GET and the five POST actions. The
  compatible endpoint is a choice of the operator allowlist, not free text, and
  `compatible` is not offered while the allowlist is empty. Test connection sends
  16 output tokens at most.
- **Tools.** Schemas are strict and flat (for example `search_transactions`
  uses `date_from`, `date_to`, `category_id`, `account_id`, `page`). A missing
  optional value counts as null, because Anthropic and compatible models often
  omit it. Record text goes only into `record_text` fields. Results carry
  `derived_rows` (`stale`, `covered_through`), not the time of the last
  synchronization. Data areas map to tools; an excluded area removes its tools.
  The portfolio and exchange-rate tools read through the owning apps, not
  `FinanceReader`.
- **Write guard.** Two layers: an `execute_wrapper` that accepts only a plain
  `SELECT` statement, and SQLite `PRAGMA query_only` on the connection.
- **Runner.** A reply stops after 300 seconds; a run that stays in the running
  state for 360 seconds no longer blocks the user. Authorization is checked
  again before each round, before each tool call and during streaming. The
  history holds the question and up to 19 earlier turns of completed exchanges
  and always starts with a question. Adapters carry the continuation of the last
  tool batch only, so from the third round the results of earlier rounds return
  inside the first tool result of the round, as `earlier_rounds` with a fixed
  application note (at most 48 KiB); the history never gets an extra user turn.
  The monthly token budget is checked again before each round. Refusal codes
  add `too_long`, `not_found` and `read_only` to the contract.
- **Probes.** Test connection and Load models take one of the active slots (one
  per user, four for the installation). Test connection tokens count toward the
  monthly limit.
- **Data areas.** A tool has areas that remove it and partial areas that remove
  only some fields; a result lists `omitted_for_excluded_areas`.
- **Export.** Links and images become `label (url)` text, raw HTML and autolinks
  are neutralized, and fenced code stays unchanged.
- **Debug pages.** An installation exception reporter filter
  (`assistant.debug.InstallationExceptionReporterFilter`) stays active with
  `DEBUG=True`, and the API key travels in a masked `SecretKey` wrapper until the
  request header is built.
- **Interface.** Server-Sent Events `start`, `text`, `tool`, `usage`, `done` and
  `error`. Markdown renders on the server; links and images show as text.
  Delete uses a native disclosure. Contextual "Ask Tuxedo" links are not
  implemented.
- **Accepted limits.** Deleting conversations, or all assistant data, lowers
  the user's own monthly token count. The installation limit of active runs is a
  constant (4). A slow tool read is not interrupted; its result is discarded. A
  compatible-endpoint key is bound to the provider, not to one base URL. A reply
  that streams can continue for at most 300 seconds after a logout in another
  tab. The write guard covers the connections that exist when a tool starts;
  tools are fixed code and open no other connection.
