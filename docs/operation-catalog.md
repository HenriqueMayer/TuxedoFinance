# Operation catalogue

This index maps user operations to their implementation and owning guide.
Financial definitions remain in the [data model](data-model.md) and app guides;
screen composition remains in the [interface map](interface-map.md). The
[PRD status table](product-requirements.md#current-delivery-status) and
[review gates](../core/features.py) distinguish retained code from available
product workflows. [Development roles](development-agents.md) describe who
implements and reviews changes, not agents running inside the product.

## Status and effects

- **Active:** the ordinary authenticated workflow is available, subject to its
  validation and ownership rules.
- **Gated:** implementation exists but needs its explicit runtime opt-in.
- **Paused:** the ordinary screen/write is blocked by a review gate; retained
  read models or provenance do not reopen it.
- **Study/preparation:** there is no enabled product workflow.
- **Removed:** the product workflow no longer exists; retained schema or historical
  documentation does not provide an activation path.

An operation's effect matters independently of HTTP method: a calculation POST
need not persist anything, and no page load writes (the old cash workspace that
stored a private capture on GET was removed in package 4.5). No page load synchronizes derived ledger rows; writes,
sign-in and `migrate` do. A scenario,
category budget or earmark is not a bank transfer or payment.

## Identity and classification

| Operation | Status and effect | Owner and verification family |
|---|---|---|
| Sign up | Active when `ALLOW_SIGNUPS`; creates user, preferences and default categories | [Accounts](apps/accounts.md), `accounts` views/forms; [tests](../accounts/tests/) |
| Sign in / sign out | Active; Django session, POST logout | [Accounts](apps/accounts.md), Django auth; [tests](../accounts/tests/) |
| Change reporting currency/date preference | Active; saves presentation preference, never rewrites native amounts | [Accounts](apps/accounts.md); [tests](../accounts/tests/) |
| Create/edit/delete categories and hierarchy | Active; classification changes, with compatibility checks | [Categories](apps/categories.md), `categories` models/forms/views; [tests](../categories/tests/) |
| Import/export categories | Active; bounded CSV hierarchy import or read-only export | [Categories](apps/categories.md), `categories.importing`; [tests](../categories/tests/) |

## Financial records and settlement

| Operation | Status and effect | Owner and verification family |
|---|---|---|
| Record/edit/delete income or expense | Active; economic source plus its canonical settlement effects | [Transactions](apps/transactions.md), `transactions` forms/editing/services; [tests](../transactions/tests/) |
| Record another / duplicate / review financial effect | Active; deliberate new source, safe context reuse, read-only validated preview and saved-source explanation | [Transactions](apps/transactions.md#repeated-entry-duplication-and-effect-review); [regressions](../transactions/tests/test_recording_flow.py), [browser/native](../tests/e2e/transactions/recording-flow.spec.js) |
| Define recurrence/installments | Active; bounded occurrence projection and derived cash/invoice rows | [Transactions](apps/transactions.md), `transactions.projection` and services; [tests](../transactions/tests/) |
| Split categories | Active; exact allocation of one source, no duplicate cash posting | [Transactions](apps/transactions.md#category-splits); [tests](../transactions/tests/) |
| Search/filter/export transactions | Active; consultation and CSV export | [Transactions](apps/transactions.md); [tests](../transactions/tests/) |
| Maintain banks, accounts and dated openings | Active; configuration and authoritative opening evidence | [Banking](apps/banking.md), `banking` models/forms/views; [tests](../banking/tests/) |
| Maintain debit/credit cards | Active; owned payment instruments and invoice rules | [Banking](apps/banking.md); [tests](../banking/tests/) |
| Record external PIX/debit income or expense | Active; transaction with account cash settlement | [Transactions](apps/transactions.md) and [Banking](apps/banking.md); [tests](../transactions/tests/) |
| Create/edit/delete transfers between owned accounts | Active; paired cash legs corrected together, never categorized income/expense; native effect preview has no writes | [Banking](apps/banking.md), `create_transfer` / `update_transfer` / `delete_transfer`; [correction tests](../banking/tests/test_transfer_corrections.py) |
| Review invoices and invoice items | Active; owned consultation of incurred obligations and credits | [Banking](apps/banking.md); [tests](../banking/tests/) |
| Settle invoices automatically / confirm manual payments | Active; derived due-date debit or explicit actual-date payment according to the card's mode | [Banking](apps/banking.md), invoice/payment services; [tests](../banking/tests/) |
| Add/edit/delete native invoice credits | Active; changes invoice obligation without inventing cash income | [Banking](apps/banking.md); [tests](../banking/tests/) |
| Maintain loyalty programs/entries | Active; points ledger and applicable purchase settlement | [Banking](apps/banking.md); [tests](../banking/tests/) |
| Redeem rewards and record IOF | Active; linked points, cash and optional tax expense through canonical services | [Banking](apps/banking.md); [tests](../banking/tests/) |
| Maintain local exchange rates | Active; rate evidence; saved operation FX snapshots retain their meaning | [Banking](apps/banking.md), conversion services; [tests](../banking/tests/) |

## Investments and planning

| Operation | Status and effect | Owner and verification family |
|---|---|---|
| Maintain investment products/assets | Active; position configuration; archive/restore preserves history | [Investments](apps/investments.md); [tests](../investments/tests/) |
| Deposit/withdraw investment funds | Active; separate position ledger and validated cash/loyalty endpoint | [Investments](apps/investments.md), posting services; [tests](../investments/tests/) |
| Record yield / update a monetary position | Active; position change; internal yield is not bank cash | [Investments](apps/investments.md); [tests](../investments/tests/) |
| Maintain local dated prices | Active; valuation evidence, no external price feed | [Investments](apps/investments.md#valuation); [tests](../investments/tests/) |
| Review holdings/history and position appearance | Active; consultation; appearance preferences have no financial effect | [Investments](apps/investments.md); [tests](../investments/tests/) |
| Set category limits for one month or from a month on | Active; spending limits, no cash movement | [Planning](apps/planning.md#category-budgets); [tests](../planning/tests/) |
| Create/edit/archive goals | Active; target definition; archive releases active earmarks | [Planning](apps/planning.md#financial-goals-and-existing-cash); [tests](../planning/tests/) |
| Reserve/release existing money for a goal | Active; backed earmark, no new asset or transfer | [Planning](apps/planning.md#financial-goals-and-existing-cash); [tests](../planning/tests/) |
| Adjust account/cash-pot planning participation | Active; available-money policy, preserving actual balances | [Banking](apps/banking.md#monthly-planning-availability); [tests](../banking/tests/) |
| Review/configure/acknowledge review checks and attention items | Active; heuristic evidence and review state, no automatic correction | [Planning](apps/planning.md#transaction-review-checks), [attention items](apps/planning.md#attention-items); [tests](../planning/tests/) |
| Calculate a CLT salary or a contribution/yield | Active; stateless calculator without financial posting or save | [Planning](apps/planning.md#next-months-saved-scenarios-and-calculators), [Sandbox](apps/sandbox.md); [tests](../planning/tests/test_calculators.py), [CLT rules](../sandbox/tests/test_salary_rules.py) |
| Open/delete saved salary and yield drafts | Active; read-only archive of earlier drafts, explicit delete; no new saves, duplicate or compare (D4-12) | [Sandbox](apps/sandbox.md#drafts-and-privacy); [tests](../planning/tests/test_scenarios_view.py) |
| Calculate Next months from real data and hypothetical adjustments | Active; owner-bound evidence captured in memory on each request, monthly/daily calculation with no financial writes | [Planning](apps/planning.md), `planning.views.months`, `planning.cash_engine`; [calculation tests](../sandbox/tests/test_cash_flow.py), [Next months tests](../planning/tests/test_months_view.py) |
| Save/reopen a Next months scenario, compare it or use current data | Active; explicit `ScenarioDraft.Kind.CASH_FLOW` persistence and reviewed source comparison; automatic recalculation never saves | [Planning](apps/planning.md) and [Sandbox](apps/sandbox.md); [scenario tests](../planning/tests/test_scenarios_view.py) |

## Consultation, assistant and unavailable workflows

| Operation | Status and effect | Owner and verification family |
|---|---|---|
| Review Home indicators/commitments | Active; operational read models; view may reconcile derived ledger rows | [Dashboard](apps/dashboard.md), `dashboard` and transaction projection; [tests](../dashboard/tests/) |
| Analyze finances/investments and inspect composition | Active; dated read models, filters and source inspection | [Analytics](apps/analytics.md), implemented within `dashboard`; [tests](../dashboard/tests/) |
| Consult dated net-worth screen | Paused; calculations retained, old screen redirects to Home | [Dashboard](apps/dashboard.md), `core.features`; [gate tests](../pages/tests/test_roadmap.py) |
| Upload/map/review/confirm/undo financial CSV/OFX statements | Paused on GET/POST; retained services are not an available import journey | [Ingestion](apps/ingestion.md); [gate tests](../pages/tests/test_roadmap.py), [service tests](../ingestion/tests/) |
| Read owned posted/undone import provenance | Active and read-only; does not reopen import/undo actions | [Ingestion](apps/ingestion.md); [gate tests](../pages/tests/test_roadmap.py) |
| Product assistant: chat, history/exports, consultations, proposals, OAuth and inference | Removed; no product route, tool or activation setting. Existing local data remains preserved. | [Retired guide](apps/assistant.md), [compatibility and recovery](operations.md#assistant-data-and-integrations), [retirement regressions](../core/tests/test_retired_assistant.py) |
| Inspect financial records through Django Admin | Active for authorized staff; protected financial models deny add/change/delete and bulk mutations; invoice credits retain service-backed correction | `core.admin.FinancialInspectionAdmin`; [admin boundaries](../banking/tests/test_admin_boundaries.py) |
| Open Finance synchronization, external price/news feeds, unattended execution | Study/preparation; no enabled product workflow | [Roadmap](roadmap.md), [operator-only pilot](open-finance-pilot.md) |

Financial operations formerly offered through assistant proposals remain
available through their owning application forms; the assistant is no longer
an entry point.

## Write owners, derived effects and correction paths

Use the source operation's form/service to correct data. Generated rows are
evidence of a source, not an independent entry surface. The service names below
are implementation entry points; the linked app guides own their invariants.
An available correction still requires the same owner checks and validation as
creation. An error or refused correction must leave the source and derived rows
unchanged.

| Operation family | Source and responsible implementation | Derived effects | Supported correction |
|---|---|---|---|
| Signup/login/settings | `accounts.views` and Django auth; `User`, `UserPreference`, seeded categories | Session and presentation preference, no sample financial history | Settings form; native session/logout flow. Authentication policies remain deployment settings. |
| Category CRUD/import | `categories` forms/views; `categories.importing.import_category_rows` | Classification hierarchy, never bank cash | Edit/delete through compatibility checks; CSV import is atomic. Referenced categories retain model protections. |
| Income/expense create/edit/delete | `transactions.views.editing.TransactionFormMixin` and delete view; `Transaction`, `TransactionSplit` | `sync_user_ledger` reconciles source-keyed movements/invoices atomically | Correct the source; generated reward expenses redirect to their redemption. Confirmed invoice payment evidence is protected. |
| Recurrence/installments | `transactions.projection` validation; `projection_plan.build_projection_plan` and `services.sync_user_ledger` | Bounded dated projections with exact installment cents | Edit the original schedule; excessive schedules require explicit recovery. Never edit synthetic installments individually. |
| Category split | `category_split`, split formset/model validation | Exact classification of one economic amount, no second payment | Edit or clear the split; original installment-cent capacities remain authoritative. |
| Repeated entry/duplicate | `TransactionCreateView`, `TransactionDuplicateView` | One new source only after explicit Save; no inherited settlement/provenance | Review required date and payment instrument, then use ordinary source edit/delete. |
| Transaction/investment/transfer effect preview | Owning bound form and view preview branch; automatic transaction preview through the `X-Effect-Preview` header | Validated explanation only; no source, ledger, FX or payment save | Correct the bound inputs and preview again; Save revalidates. Saved-effect review reconstructs current data. |
| Bank/account/card configuration | `banking.forms` and `banking.views` owned CRUD; dated opening/card models | Opening evidence, settlement configuration and planning policy | Owned editor; opening chronology and protected references can refuse correction/deletion. |
| Own transfer | `banking.services.create_transfer`, `update_transfer`, `delete_transfer`; `BankTransfer` | Paired native-currency debit/credit and captured FX evidence | Edit/delete the transfer, which validates/reconciles both legs atomically and refuses imported/reconciled source links. Never edit a single generated leg. |
| Automatic invoice settlement | Source/card settings plus `transactions.services.sync_user_ledger` | One projected due-date debit per automatic invoice, not external confirmation | Correct the source or permitted card mode/settings, then reconcile. |
| Confirmed invoice payments | `banking.settlements.save_invoice_payment` / `delete_invoice_payment`; `InvoicePayment` | Actual-date payment movement and invoice state | Owned confirmed-payment form/delete; protect idempotency, paid amounts and opening chronology. |
| Invoice credits | `banking.credits.save_invoice_credit` / `delete_invoice_credit`; `CardInvoiceCredit` | Reduced invoice obligation and reconciled projections; no synthetic income | Owned credit form/delete or the same services through Admin; confirmed payment evidence remains. |
| Loyalty entry/purchase | `banking.views.loyalty`, `sync_loyalty_entry_funding`, `cleanup_loyalty_entry_funding`; `LoyaltyEntry` | Points and applicable account/card funding leg | Source edit/delete with balance/ownership validation and ledger reconciliation. |
| Reward redemption/IOF | `create_reward_redemption` / `update_reward_redemption`, `sync_redemption_iof_transaction` | Linked points, cash and optional generated categorized IOF expense/invoice | Edit the redemption source; do not edit its generated tax transaction or isolated movement. |
| Exchange-rate evidence | Owned exchange-rate forms/views; `ExchangeRate`, conversion services | Read-time conversion; persisted historical snapshots are separate | Correct the local rate. Do not silently reinterpret saved operation snapshots; capture missing evidence explicitly where supported. |
| Investment deposit/withdrawal/yield | `InvestmentFormMixin`, `sync_investment_ledger`, `cleanup_investment_ledger`; `Investment` | Position replay; account debit/credit or points consumption where applicable | Owned operation editor/delete validates the entire affected history and atomically reconciles cash/points. Yield has no bank leg. |
| Asset/product/opening/price evidence | Investment setup/price forms/views; `Asset`, `InvestmentProduct`, `PriceObservation` | Dated position/valuation inputs, no external trade/feed | Edit before protected use, archive/restore assets, or correct local price observations. Currency/mode and used openings retain validation restrictions. |
| Category limit | Edit plan (`planning.views.edit`, `planning.plan_settings`); `CategoryBudget` | Spending comparison only | Change or remove a limit for one month or from a month on; no cash posting. |
| Goal creation/archive | `create_goal`, `set_goal_archived`; `FinancialGoal` | Optional initial allocation is atomic with goal creation; archive releases active earmarks | Goal editor/archive/restore through source validation; invalid initial allocation rolls back goal creation. |
| Goal reserve/release | `save_allocation`, allocation views; `GoalAllocation` | Earmarked existing positive money, not a new asset/transfer | Edit/delete allocation; source availability validates the combined active reservations. |
| Planning participation | Owned account settings and `investments.services.set_position_planning` | Availability policy only; actual balances unchanged | Change policy explicitly; manual and goal reserves are not added twice. |
| Attention and review items | `planning.attention`, `planning.review`, decision/settings views | Heuristic evidence and user review state | Correct linked sources or acknowledge/configure the item; no automatic financial correction. |
| Hypothetical monthly cash plan | `planning.cash_engine.capture_snapshot`, `calculate_cash_flow`, `compare_snapshots`, `account_checks` (re-exported by `sandbox.cash_flow`); `planning.views.months` | Owner-bound real-source snapshot captured in memory on each request (no `CashCapture` row), frozen FX evidence, separate monthly cash and available amounts; no financial rows | Adjust assumptions; source refresh presents differences for explicit acceptance. Incomplete FX and undated monthly adjustments remain qualified. |
| Saved scenario | Explicit save branch and `ScenarioDraft`; owned scenario compare/delete (`planning.views.scenarios`) | Private assumptions and captured evidence only | Reopen, compare with current data or explicitly delete. Stale revisions refuse overwrite (HTTP 409); current data never silently replaces the saved snapshot. |
| Analytics/Home consultation | `dashboard.views`, `queries.reader.FinanceReader`, portfolio services | Dated read models; a page load reads the ledger state and never writes or synchronizes | Follow exact contributing-source links. Tables/filters do not mutate source data; Others aggregates have no arbitrary editor shortcut. |
| Financial statement import/undo | Retained `ingestion` services behind `core.features` review gates | Prepared posting/provenance/guarded undo | Paused; normal upload/confirmation/undo routes remain blocked. Posted/undone provenance stays readable. |
| Financial Admin inspection | `core.admin.FinancialInspectionAdmin` | Read-only protected-model inspection | Use application correction workflows. Service-backed invoice-credit Admin is the documented exception, not unrestricted generated-row editing. |

Focused changes are covered by [recording tests](../transactions/tests/test_recording_flow.py),
[investment preview tests](../investments/tests/test_financial_effect.py),
[transfer corrections](../banking/tests/test_transfer_corrections.py),
[atomic goals](../planning/tests/test_goals.py),
[Admin boundaries](../banking/tests/test_admin_boundaries.py),
[cash calculations](../sandbox/tests/test_cash_flow.py),
[Next months](../planning/tests/test_months_view.py) and
[chart evidence](../dashboard/tests/test_chart_evidence.py).
These are test responsibilities, not a claim that every check passed in the
reader's current working tree; dated reviews retain execution evidence.

## Maintaining this index

Update the relevant row when a route, owning service or availability changes.
Keep formulas, form contracts and test results in their existing homes. Domain
tests above establish financial/ownership behavior; changed interactions also
need the appropriate domain specs under [browser tests](../tests/e2e/) and the
[native-fallback contract](frontend/forms.md#keyboard-and-choice-contract).
Run the documentation checker and compare the row against the source; a valid
link alone does not prove the stated behavior.
