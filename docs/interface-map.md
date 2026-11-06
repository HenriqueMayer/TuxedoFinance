# Application interface map

This inventory maps the application routes to their screens, controls and shared
components. It is the checklist for applying the approved
[design catalogue](design-system.html) and the current transaction, card and
category interactions consistently. Detailed interaction rules remain in the
[frontend guide](frontend.md); financial rules remain in the
[data model](data-model.md) and [per-app references](README.md#per-app-reference).

The inventory was checked against the URL configurations, owning forms/views,
shared partials and application templates on 2026-10-17. Related create, edit and
delete routes are grouped below; `<id>` denotes an owned record identifier.
Abbreviated paths in a row retain that row's application prefix.

## Navigation and access

The desktop sidebar and mobile dock have the same six destinations. Secondary
screens belong to their workspace; an editor retains its workspace context.

| Destination | Entry route | Secondary destinations |
|---|---|---|
| Home | `/dashboard/` | Operational dashboard, selected-month indicators, live cash and outstanding invoices. Net worth remains under review. |
| Transactions | `/transactions/` | Transactions and Categories; existing import provenance remains readable. New statement imports remain under review. |
| Accounts | `/banking/` | Accounts, Invoices, Loyalty and Exchange rates. Banks, cards and cash positions keep their existing institution context. |
| Investments | `/investments/` | My investments, History, Prices and Setup. Appearance belongs to each product/asset position. |
| Plan | `/planning/` | This month, Next months and Goals (decision D4-22). The calculators have no Plan tab; they and the saved scenarios belong to Next months. The old `/sandbox/` routes redirect. |
| Analytics | `/analytics/` | Finances and Investments; existing charts and the six-month outlook retain their financial scopes. |

Settings, language, theme, project links and POST logout remain in account or
utility controls. Primary navigation has no hover submenus. Option menus open
deliberately; question-mark help keeps its separate hover/focus behavior.
The former product assistant and its OAuth/subscription settings have been
removed. The six workspaces use native Django authentication and ordinary
application forms for financial operations.

## Screens and route families

### Public pages and authentication

| Routes | Interface and actions | Preserved boundaries |
|---|---|---|
| `/` | Public product cover: identity, factual description, Paper Layers illustration/workspace map, feature rows and login/signup. | Authenticated GET/HEAD redirects to `/dashboard/`; POST logout returns anonymous visitors to this cover. No financial queries on the public page. Signup links follow `ALLOW_SIGNUPS`. Illustration supports pointer, keyboard and touch, with reduced motion. |
| `/accounts/login/` | Username/password, Sign in, conditional signup link, credential and field errors, explicit local destination. | Native authentication autocomplete and no-JavaScript POST remain available. |
| `/accounts/signup/` | Username/email/password confirmation, registration errors, Sign up or closed-registration state, login link. | Signup policy and server validation; no demo financial records are inserted by registration. |
| `/accounts/settings/` | Consolidation currency and complete-date order, contextual help, Save/Cancel; an Assistant section links to the assistant settings while the installation gate is on. | Preferences change presentation; native record currencies and calendar dates retain their meaning. |
| `/assistant/settings/` | Assistant provider, API key (replace only; never shown again), model, effort or temperature, token limits, notes and excluded data areas, versioned privacy notice; Save, Remove key, Test connection, Load models, Delete all assistant data. | Every action is a POST with CSRF; a GET contacts no provider and writes nothing. The compatible-endpoint choice lists only operator-allowed URLs. Absent when `TUXEDO_ASSISTANT_ENABLED` is off. See [assistant design](v2/assistant.md#settings-page). |
| `/accounts/logout/`, `/i18n/setlang/` | Explicit logout and locale submissions. | POST actions, existing session/security behavior and validated destinations. |

<a id="assistant-utility"></a>

### Assistant

The assistant "Tuxedo" ([design](v2/assistant.md)) opens from an Ask Tuxedo
action in the top bar (`#app-toolbar-assistant`, icon only on phones) and from
the Settings page. It is not a seventh primary destination; the six primary
destinations and the mobile bottom navigation do not change (A13). The routes
and the top-bar action exist only while `TUXEDO_ASSISTANT_ENABLED` is on.

| Routes | Interface and actions | Preserved boundaries |
|---|---|---|
| `/assistant/` | Ask Tuxedo composer (POST `new`), or a short explanation with a link to the Assistant settings when the assistant is not ready; conversation list, 20 per page, with a Read-only mark for version 1 conversations. | GET only, private `no-store` cache; another owner's records are never listed. |
| `/assistant/c/<uuid>/` | Title, Export Markdown, New conversation, Rename and Delete disclosures, the thread (safe Markdown with inert links and images, Consulted summary, tokens, stop or error note) and the composer with Send and Stop. | Every action is a POST with CSRF (`send`, `stop`, `rename`, `delete`, `export`); another owner gets 404. With JavaScript the reply streams (`text/event-stream`); without it the server waits and answers 303. |
| `/assistant/settings/` | See [Public pages and authentication](#public-pages-and-authentication). | |

The version 1 subroutes (`connections`, `context`, `models`, `preferences`,
`messages`, proposals) stay unavailable. The [version 1 guide](apps/assistant.md)
is historical.

### Home and reporting

| Routes | Interface and actions | Filters and interaction contracts |
|---|---|---|
| `/dashboard/` | New transaction; Plan summary card (Left to spend, its limiting value and the first open attention items of the current month, decision D4-18) above planning availability; current account balances with bank markers; monthly indicators (expenses by payment month, with the **By payment month** caption) and outstanding invoices; selected-month Analytics shortcut, FX warnings and contextual help. | Month arrows/reset affect their owning period. A `basis` query has no effect. Account shortcuts reveal the exact bank row. Outstanding invoices include overdue obligations independently of that month; All invoices opens the complete card overview. Wide tables scroll locally. |
| `/analytics/` (legacy `/dashboard/reports/` redirects) | **Count expenses by** (Payment month by default, Statement month); current balance, monthly result, twelve-month change; balance/cash-flow, instrument, installment/recurrence and category charts; six-month outlook; legends, notices and source details. | The [spending basis](apps/analytics.md#spending-basis) is a native segmented radio group that `live-filters.js` applies to both islands; the other cursors travel as hidden inputs. Independent window/month/current/Last 12 months controls preserve the other query parameters, including `basis`. The legacy ALL value covers the current month plus eleven prior months. HTMX GET replaces the owning charts and updates history without a POST departure warning. |
| `/dashboard/chart-details/` | Composition amounts, source links and generated-operation context. | Signed/user-owned scope, discreet source disclosures, no arbitrary editor for an aggregate. Expense scopes carry the spending basis. Analytics source links retain query and owning-chart anchor for editor Save/Cancel. Shared chart composition behavior applies. |
| `/dashboard/wealth/` | Dated assets/debt/net-worth metrics, completeness notices and monthly series. | **Paused:** redirects through the review gate; remains absent from product navigation. See [review boundaries](#review-and-framework-boundaries). |

### Transactions and categories

| Routes | Interface and actions | Filters and conditional controls |
|---|---|---|
| `/transactions/` | Source-aware ledger rows, counts, New/Edit/Split/Delete, generated-record links, pagination and deliberate export menu. The header link Review transactions shows an open-count badge that loads after the page (`?part=count`, HTMX load); without JavaScript the link has no count. Recurring sources add Monthly schedule to the row menu and show the amount in effect this month ("from Mon YYYY"). A read-only notice lists the months that wait for confirmation. | Text search includes categories; month and type; compact More filters row for transaction date, recurrence and order. Legacy exact-category URLs show clearable context. Stable Clear/count slots, GET fallback, keyboard focus and location remain. |
| `/transactions/export/` | Raw or spreadsheet-safe CSV and selected-month export. | Read-only GET; retain CSV formula-neutralization choices and billed-month semantics. |
| `/transactions/review/` | Transactions › Review: possible duplicates, subscription increases and price increases of recurring expenses, with source links and Acknowledge/Dismiss/Reopen; Review settings. | Always-visible kind radios and Include reviewed items (live GET, native Filter fallback, stable Clear; see the [consultation exception](frontend/consultation.md#live-consultation-filters)). Decisions are explicit POSTs and change only the review status. `?part=count` returns only the open-count badge. |
| `/transactions/review/settings/` | Review thresholds and switches. | Shared `form_field`, `autocomplete="off"`, `novalidate`; Save/Cancel keep a validated origin. || `/transactions/create/`, `/<id>/edit/` | Type; description/amount/date/category; optional category split; payment channel; persistent account/PIX/debit/credit miniatures and compact shared filter; Save/Cancel. | Blur does not dismiss instruments. Selection stays explicit. Automatic split rows share the remainder around edited amounts; server errors, recurrence, installments, invoice context and validated return filters remain. Recurring sources without a card have Ask me to confirm each month (`confirmation-help`) with Confirm from; a saved recurring source with a past month has the Apply the new amount choice (`amount-scope-help`). |
| `/transactions/<id>/split/` | Automatic/fixed category amounts, Remove category, Add category, Save/Clear/Cancel. | Integer-cent distribution, exact installment conservation, original formset identifiers and server validation; labelled native DELETE/Add fallback without JavaScript. |
| `/transactions/<id>/delete/` | Source summary, destructive confirmation and Cancel. | POST-only financial deletion and generated-operation restrictions. |
| `/transactions/<id>/schedule/` | Monthly schedule of a recurring source: header, current amount, confirmation state, amount changes with POST Remove, Change amount from month…, one window of 15 months in `period-navigation` (`?from=YYYY-MM`) and one row for each month with amount, "was" amount, status badge, visible Confirm for awaiting months and a `details.compact-menu` (`name="schedule-month-actions"`). | Read-only GET without departure warnings; 404 for another owner and for a source that is not fixed with one installment. Row anchors `#month-YYYY-MM`. Status help `schedule-status-help`. See [recurring commitments](apps/transactions.md#recurring-commitments-interface). |
| `/transactions/<id>/schedule/amount/`, `/<id>/schedule/<YYYY-MM>/adjust/`, `/confirm/`, `/skip/` | Change amount from month, Adjust this month, Confirm and the Skip confirmation; Save (or Skip) first, then Cancel. | Explicit POST, `novalidate`, shared error summary, `data-unsaved-preview` after an invalid POST. A card month has no date field and warns when its statement is already due. The explicit origin (`next`) returns with the month anchor. |
| `/transactions/<id>/schedule/amount/<YYYY-MM>/remove/`, `/<id>/schedule/<YYYY-MM>/restore/` | POST buttons on the schedule page (Remove, Undo month change). | POST only (GET answers 405). |
| `/categories/` | Search, hierarchy, native expand/collapse, row menus, counts, New category and deliberate import/export/delete-all options. | Level and Type are always-visible native segmented radios. They combine with text search and stable Clear, preserving GET values and history. |
| `/categories/create/`, `/<id>/edit/` | Name/type/parent, Save/Cancel and errors. | Shared searchable parent, ownership, type compatibility and cycle validation. |
| `/categories/<id>/delete/`, `/delete-all/` | Single/all-category confirmation, Delete/Cancel. | Protected usage and explicit POST; no cascade or hierarchy rule change. |
| `/categories/import/`, `/export/` | Local category CSV upload, structural feedback and raw/safe export. | This active category utility is separate from paused statement ingestion. Byte/row/field limits, parser errors and atomic validation remain. |

### Accounts, banking instruments and invoices

| Routes | Interface and actions | Filters and conditional controls |
|---|---|---|
| `/banking/`, `/<id>/` | Always-visible balance breakdown; bank grid opens one full-width internal workspace. Shared institution artwork replaces its bookmark marker; the title bar and labelled Minimize affordance share one native link. Distinct account surfaces separate name/actions, amounts, cards and footer controls. Accounts/reserves, cash pots, loyalty, activity and inline reward editing remain. | Existing native URLs and Back/Forward identify the selected panel. Only the title bar minimizes; account content retains its own actions. Minimize restores the grid's location/focus so another bank can be opened, including without JavaScript and without an extra keyboard stop. Whole-workspace GET establishes its baseline; inner POSTs preserve errors and edited-state protection. |
| `/banking/create/`, `/<id>/edit/`, `/<id>/color/`, `/<id>/delete/` | Bank name/color/palette, Save/Cancel and protected deletion. | Bank identity color is decorative, independent of financial status. |
| `/banking/accounts/create/`, `accounts/<id>/edit/`, `accounts/<id>/delete/` | Bank/name/currency, opening balance/date, reserve and PIX settings. | Shared owned-bank selector, opening/history checks and native fallback. |
| `/banking/accounts/<id>/reconciliation/` | Balance checks of one account: identity/currency, latest check with statement, tracked balance and difference (shared help), dated rows with adjustment and change state, note, visible Record adjustment and a `checkpoint-actions` row menu. Reached from the account card menu (Check bank balance), the card summary and the Open balance check menu of an adjustment in Recent balance movements. | Read-only GET. Difference is calculated on read. Adjustments exist only after the confirmation page ([R8](apps/banking.md#reconciliation-with-the-bank-balance)). |
| `/banking/accounts/<id>/checkpoints/create/`, `checkpoints/<id>/edit/`, `checkpoints/<id>/delete/` | Shared form with account identity, preferred date, statement balance (opt-in cents entry, negative values) and note; Save/Cancel; confirmed delete. | Account from the owned URL. Date and balance are disabled while an adjustment exists. Server validation of date, opening date and duplicates; deletion also removes the adjustment. |
| `/banking/checkpoints/<id>/adjustment/`, `checkpoints/<id>/adjustment/remove/` | Native confirmation pages: amount, direction, date, effect and the later-check warning; primary or danger action and Cancel. | No dialog. The posted expected difference is compared in the write transaction; a changed value re-renders with HTTP 200 and writes nothing. A second POST is idempotent. |
| `/banking/accounts/<id>/planning/`, `cash-positions/<product>/<asset>/planning/` | Include/exclude balance and reservation controls. | Explicit POST, existing cash/reserve accounting and availability guards. |
| `/banking/debit-cards/...`, `/banking/credit-cards/...` create/edit/delete | Account and nickname, own color presets/custom colors, optional gradient, circular angle control and live miniature; credit closing/due dates and settlement settings. | Native fallback for angle and colors; no autosave. Keep account ownership, invoice-cycle/history checks and color/angle validation. |
| `/banking/transfers/create/`, `/transfers/<id>/edit/`, `/transfers/<id>/delete/` | Source/destination, amounts, date/notes, Save/Cancel. | Same-currency conservation, account ownership and opening-date validation. |
| `/banking/loyalty/` | Owned programs, unit-specific balances, linked banks/cards, live search, pagination and native entry-history disclosures. | Points/miles are never summed across programs or presented as cash. Existing entry/redemption editors retain validated local origins and generated-entry locks. |
| `/banking/loyalty/<id>/entries/` | Owned program identity, unit balance and paginated full points-entry history. | All entry/source links retain ownership and contextual origins; generated redemption entries use their source editor. |
| `/banking/loyalty/...` create/edit/delete | Program/name/bank/unit and a searchable, illustrated multiple-card board with native checkboxes. | Owned compatible records; filtering retains selected cards; no new point valuation rule. |
| `/banking/loyalty-entries/...` create/edit/delete | Program, kind/direction/amount/date/notes; illustrated invoice-award or purchase funding/account/card/cash branches. | New conditional choices start empty; deliberate transitions clear incompatible values; bound errors and financial postings survive. |
| `/banking/rewards/redeem/`, `rewards/<id>/edit/` | Program/points, target account, cash/IOF/fees/date/notes. | Existing generated-operation editing, posting and contextual return rules. |
| `/banking/invoices/`, `credit-cards/<id>/invoices/` | Card/bank/account/currency identity, aligned month/due/status/total/remaining rows, pagination and own-color miniatures. Selected-card history stacks labelled values on phones. | Search and compact exposed month/bank/status criteria, stable Clear and live GET fallback. Automatic and confirmed modes keep their distinct meaning. |
| `/banking/invoices/<id>/` | Readable card/bank/account identity with the existing miniature; due/status/net total, gross charges/credits, confirmed/remaining payments, excess credit, card settings, payment/source links and separate credit rows. | Credits reduce the statement and dated debt; confirmed payments record an actual bank debit. Neither action sends money. |
| `/banking/invoices/<id>/credits/create/`, `invoice-credits/<id>/edit/`, `invoice-credits/<id>/delete/` | Description, positive credit magnitude, posting date, expense category, notes; Save/Cancel or confirmed delete. | Card/reference month fixed by owned server context, UUID retry protection, native date/choice/error recovery and validated origin. |
| `/banking/invoice-payments/<id>/edit/`, `invoice-payments/<id>/delete/` | Payment editing or destructive reversal confirmation. | Original posting/reversal, contextual origin and native POST. |
| `/banking/exchange-rates/` and create/edit/delete | Local dated rates, visible source-unit/target-value explanation, compact exposed currency/date criteria, Clear, pagination and row options. | Historical FX remains user-recorded; Decimal precision and source/destination/date validation remain. |

### Investments

| Routes | Interface and actions | Filters and conditional controls |
|---|---|---|
| `/investments/` | Position/value summary, per-position emojis and textual institution/product identity, contextual history, Add investment and holding actions. | Search and purpose scope (all/investments/remunerated cash), stable Clear and live GET results. Scope also updates the History destination. |
| `/investments/positions/<product>/<asset>/`, `positions/<product>/<asset>/update/` | Per-position emoji and cosmetic Personalization POST; cost, dated price, results, operations/configuration; Contribute, Redeem, Record yield and unit-price actions. | Native curated icon choices with explicit Save, owned position validation and no financial write side effects. Mode-specific actions and archive locks. Dated prices affect valuation, not quantity or bank cash. |
| `/investments/operations/` | Searchable operation history, source/funding information, Edit/Delete and pagination. | Purpose/type/bank/product/asset/currency/class/date criteria; shared record search and live consultation. |
| `/investments/add/` | Guided existing/new institution, name, position emoji, valuation mode, currency/purpose/planning inclusion, opening position and optional code/class. | Monetary versus units branches; opening date reveal; explicit initial choices and nested errors. Opening holdings do not imply a bank debit. |
| `/investments/create/`, `/<id>/edit/`, `/<id>/delete/`, `/yield-preview/` | Product/asset/type/date, monetary amount/yield/final balance or units/unit price; funding/destination/cash/points; advanced fees/reason/notes; optional FX capture; preview and confirmation. | Native yield-mode segments, shared record search, mode-specific fields, deliberate stale-value clearing and nested error recovery. HTMX preview retains the original submitted context. |
| `/investments/settings/`, `/products/...`, `/assets/...` | Compact institution-marked product/asset catalogues; grouped complete registration for identity, purpose, valuation and opening holdings; direct Edit/Archive/Restore and deliberate secondary menus. | Historical opening protection and unavailable-new-operation guards remain; archive preserves balances/history and its stable action focus. |
| `/investments/prices/` and create/edit/delete | Dated unit price/source table, always-available shared asset filter, observation editor, pagination and confirmation. | Invalid/foreign asset criteria return errors and no rows. Exact precision, owned asset and local source; no external quote feed. |
| `/analytics/investments/` | Scope-aligned current valuation summary/warnings, total/flow chart windows, previous/next and composition controls. | Summary and charts refresh together. Position source history stops at the plotted month's end; source-editor returns retain chart scope/windows/anchor. `/investments/charts/` redirects here with its query. Financial calculations remain unchanged. |

### Planning and scenarios

| Routes | Interface and actions | Filters and conditional controls |
|---|---|---|
| `/planning/` (`?month=YYYY-MM`) | This month: period navigation; Left to spend with its limiting value, lowest point, help and Edit plan; Attention with source links, Acknowledge/Dismiss, reviewed disclosure and the one-time notice; Still due (three rows plus a disclosure) and planned contributions; Monthly spending with the next card invoice; category limits as cards; Goals this month with Reserve now; How this is calculated. Empty states: no bank account (one setup step), no target, no limits. | Month links are plain GETs (`plan-month.js` keeps focus); past months show paid against the plan, future months a projection; forward navigation stops at the stored coverage. Review actions are explicit POSTs. The page never writes. |
| `/planning/edit/?month=YYYY-MM` | Edit plan: spending target, currency and scope; category limit rows (saved rows keep category/currency, Remove), Add another limit; limit scope; goal contributions; Save plan/Cancel. | Native POST; scope radios are native segmented groups; new rows use the shared searchable category choice. Only changed values are written in one transaction; errors keep every posted value. |
| `/planning/attention/settings/`, `attention/review/` | Attention settings (category limits, cash shortage with horizon, goals behind plan); review POST for items and the notice. | Disabled rules keep thresholds; a review changes only the decision; Save/Cancel and review keep a validated origin. |
| `/planning/budgets/…`, `/planning/signals/…`, `/planning/tools/`, `/planning/cash/<id>/` | Old routes. | 302 with the query for every method to This month, Edit plan, Attention settings, the salary calculator or the saved scenario (decision D4-13). |
| `/planning/goals/`, `goals/<id>/`, `goals/<id>/reserve-now/` | Goal list with backed/target and progress, Per month (and the amount needed), Projected and Status; detail with backed progress, monthly plan (planned, needed, projected, reserved this month), Reserve now, reserved-source rows with bank identity and shortfall/FX notices; New/Details/Edit, Add/Edit/Release reservation and Archive/Restore. | Preferred dates match the list. Source links open the exact account or cash-pot position. Search, Include archived disclosure and Clear use live GET results. Reserve now redirects to the reservation editor with the default source and amount (decision D4-25) and writes nothing; the editor POST saves the reservation and the month memo. |
| `/planning/months/` | Next months: Months and accounts, month table (Money in, Money out, Earmarks, closing and available money, What-if change, Check) and phone month cards at 640 px and narrower; What if panel with net income, extra expense, monthly spending, earmark additions, Use spending target and Save scenario; Explain each month. | Live baseline captured in memory on every request; no `CashCapture` row. The 350 ms preview (`X-Cash-Preview`) and native Recalculate are read-only; Save checks the fingerprint of the captured sources and the goal earmarks (HTTP 409 with the current projection when they changed). |
| `/planning/months/scenarios/`, `scenarios/<id>/`, `<id>/compare/`, `<id>/delete/` | Saved scenarios list; what-if editor on the saved sources with Use current data; Compare with current data; delete confirmation; salary and yield drafts of earlier versions as read-only archives. | A stale save (revision changed in another tab) gets HTTP 409 and keeps the posted inputs. Compare and Use current data capture again and write nothing. Archives have no departure warning; a POST to them gets 405. |
| `/planning/calculators/salary/`, `calculators/yield/` (`?goal=<id>`) | Salary (CLT net of an ordinary month with your own deductions) and yield calculators. | Stateless: no Save. "Use this amount in Next months" is a GET link that fills one what-if income. A goal of another user gives 404. |
| Goal create/edit/archive and reservation create/edit/delete routes | Compact grouped goal fields; optional reserve-now, then source and amount; Save/Cancel. | Shared source search and remaining-capacity labels, excluding the current reservation on edit; nested errors, deliberate incompatible-value clearing, explicit POST and original target/source currencies. |
| `/sandbox/`, `/sandbox/simulation/` | Old routes of the removed Simulations pages (package 4.5). | 302 with the query for GET, HEAD and POST to the salary and yield calculators (decision D4-13). |
| `/sandbox/drafts/`, `drafts/compare/`, `drafts/<id>/`, `drafts/<id>/duplicate/`, `drafts/<id>/delete/` | Old routes of the removed draft pages (package 4.5). | 302 with the query for GET, HEAD and POST: the list and compare go to the saved scenarios, each draft route to the scenario with the same identifier (decisions D4-12 and D4-13). The scenario page checks the owner. |

## Canonical component checklist

| Component | Shared implementation / presentation | Required behavior |
|---|---|---|
| Shell and sections | `base.html`, sidebar/mobile/navigation partials, `core.workspace_navigation`, `section-nav`. | Six equivalent destinations, active context, fixed-navigation clearance, native links and authorized history restoration. |
| Panels and ledger | `surface-panel`, `stat_card`, `page-title`, `section-title`, `metric-label`, `data-table`, `planning-sheet-input`; authenticated `main.workspace-density` and opt-in `workspace-summary` value/label/caption roles. | [Shared compact density](frontend/catalogue.md#compact-workspace-density) unifies headings, overview spacing and opening summaries across all six areas. Thin dividers, readable status/empty/error states and local overflow retain full content. No fixed/equal summary heights, form/chart compression, calculation changes or smaller action targets. |
| Actions | `action-primary`, `action-link`, `quiet-action`, `action-danger`, `icon-action`, `form-actions`; transaction action equivalents. | Balanced content, stable geometry, visible focus, adequate touch targets, sentence-case labels and reduced-motion support. Destructive actions remain explicit. |
| Ordinary fields | `partials/form_field.html`, `field_label.html`, `form_control`, `entry-input`, `entry-checkbox-choice`, `workspace-form` / `workspace-form-page`. | Native labels/types, single booleans beside their label/help, shared errors, server validation, no-JavaScript submission, preserved identifiers and autocomplete rules. |
| Short choices | Native selects or `SegmentedChoice` / `entry-segment-options`. | Native keyboard/POST semantics. Use segments where approved, without converting long record lists into unsearchable button walls. |
| Record choices | Shared `data-search-select` enhancement, safe native option metadata and `payment-choices.css` miniatures. | Stable IDs, explicit compatible selection, keyboard search/scroll, empty conditional starts and error recovery. Payment filter blur keeps its board/query; multiple cards retain native checkboxes and selections outside the filter. Ordinary choices retain their existing dismissal. Never add an independent picker. |
| Category allocation | Shared allocation row/formset and `category-allocation.js`. | Integer-cent automatic remainder, edited amounts fixed, clear to redistribute, explicit removal, compatible new rows and recoverable server/client limits. Restore only sanitized structure and identity-scoped fields. |
| Dates and months | Preferred-date field and shared calendar engine; `partials/month_filter.html` for month consultation. | Full-date order follows preferences; canonical values remain ISO. Month-only search and reset keep their separate contract. |
| Instrument identity | Bank markers, account/PIX icons, card miniatures, card appearance and angle dial. | Names/context remain readable independently of arbitrary colors. Display identity color separately from income/expense semantics; preserve native color/angle fallback. |
| Consultation | `live-filters.js`, `consultation-bar`, `filter-disclosure`, compact banking criteria, stable Clear/count/result slots. | Debounced text, committed choices/dates, focus/caret/scroll/history preservation and native GET fallback. Category Level/Type and invoice/FX short criteria stay visible. |
| Period navigation | `period-navigation`, dashboard/report period partials, investment charts and catalogue example. | Permanent previous/next slots, visible unavailable bounds and a separate reserved reset row. Preserve original date scopes and other query parameters. |
| Edited-form departure | Shared `departure_confirm.html`, native dialog and `previous-workspace.js`. | Safe initial focus, Stay/Escape/backdrop recovery, approved original link/hash and same-document traversal. Browser-owned cross-document/reload/tab-close warnings remain native. |
| Help and menus | `help_popover.html`, native `details`, `secondary-actions`, `compact-menu`. | Help closes on icon pointer exit; menus require deliberate activation and preserve their outside/Tab/Escape dismissal rules. |
| Charts | `chart_selection.html` and owning signed datasets/details. | Existing selection, Ctrl/touch composition, focus/scroll/close protocol, ownership, generated-edit locks and source precision. |
| Feedback | Shared messages, field/nonfield errors, warnings, badges and empty states. | English/PT copy, semantic color plus text, live announcements only where appropriate, no misleading success or inferred financial state. |

## Numerical and domain exceptions

Visual consistency does not mean identical parsing or forced two-decimal input:

- Only fields explicitly opted into transaction-style amount entry fill cents
  from the right. Pasting a formatted amount, native fallback and server Decimal
  validation retain their existing meaning.
- Quantities, unit prices, rates, FX and loyalty values retain their configured
  precision. A salary calculator deduction may be money **or** a salary percentage.
- An empty monthly override means “use the default”; zero explicitly replaces it.
- Dates are calendar dates, not timestamps. Complete-date preference, ISO
  submission and month-only consultation remain distinct.
- Category splits conserve both the total and category cents across installments.
  Transfer conservation, fee classification, settlement modes, opening dates,
  reserve backing and chart cutoffs are domain rules, not styling decisions.
- Decorative bank/card colors never replace financial semantic colors. Generated
  records and aggregate chart sources retain their existing editing restrictions.

## Review and framework boundaries

`core.settings.REVIEWED_FEATURES` is currently empty. `core.features.review_gate`
protects both GET and POST entry into paused features:

- Net worth (`/dashboard/wealth/`) redirects to Home and remains absent from tabs.
- Statement upload/mapping/review/confirmation/undo (`/imports/` and the
  corresponding `/<id>/...` routes) remain paused and redirect to Transactions.
  Their retained templates describe explicit CSV/OFX upload, column mapping,
  per-row decisions/matches, confirmation, reconciliation and guarded undo; shared
  styling is not authorization to enable that workflow.
- `/imports/history/` and completed `/imports/<id>/` remain authenticated,
  read-only provenance. Search/pagination, hashes, saved decisions, source links
  and reconciliation remain accessible; no undo action is exposed while paused.
- The unavailable investment simulation notice remains explanatory, without
  enabling a separate operation. Existing Sandbox simulations remain available.
- Django `/admin/` is the framework's staff administration interface. Its
  authentication, permissions and native administration are outside the product
  catalogue rollout; mapping it does not enable staff access or restyle it.
- The static preview and Design Lab are reference surfaces, not alternate
  financial applications or runtime data sources.
- The product assistant is removed, including its provider transport and
  financial tools. Historical documentation and preserved installation data do
  not make those interfaces available.
- The [Inter bill pilot](open-finance-pilot.md) is an operator-only management
  command, not a web route, navigation item, form or assistant tool. It does not
  enable the paused statement UI or post financial records.

## Adoption and verification

The application uses the shared editorial components. The
[dated adoption record](reviews/interface-adoption-2026-10-17.md) preserves
previous rollout decisions, observed test runs and their limits; it is not
a statement about the current test status.

When changing a route or shared interaction, update the inventory above and
inspect the affected desktop and phone screens in both themes. Exercise long
labels, invalid POST recovery, conditional transitions, keyboard selection,
live filters, native fallback, wide tables, contextual Save/Cancel and fixed
navigation clearance. Private history must reauthorize without replaying
POSTs or restoring another user's HTML or draft fields. Use the isolated
[browser runner](../CONTRIBUTING.md#browser-tests) for writes, and record
new validation with its date, scope and remaining gaps.
