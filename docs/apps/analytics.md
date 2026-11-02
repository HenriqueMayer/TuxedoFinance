# Analytics workspace

Analytics is a primary workspace with Finances at `/analytics/` and Investments
at `/analytics/investments/`. Its orchestration reuses the existing dashboard
and investment read models; it owns no new financial ledger or calculations.

## Financial analysis

Finances gathers categorized expenses, account-balance evolution, monthly cash
flow, fixed/installment/one-off composition, activity by account or card and the
six-month outlook. Home retains live availability, monthly indicators, accounts,
outstanding invoices and financial entry actions. Its analytical shortcut keeps
the selected month.

Category expenses retain the selected month and current-date cutoff. Each
existing report chart keeps its independent period, filter, reset and
composition contract. The six-month table shows activity on the selected
[spending basis](#spending-basis); its projected balance follows bank cash by
payment date. A route change does not reinterpret purchases, card credits, paid
invoices or split-category amounts. The balance-evolution help names the
current month from the financial calendar (`core.clock`) that the view supplies.

The monthly category/outlook block and the report charts are separate HTMX
islands. Each period link owns one query parameter: `month`, `charts_offset`,
`instrument_month` or `installment_month`. The scoped
`static/js/analytics-navigation.js` helper rebases that cursor against the
committed browser location, preserving unrelated filters. Its workspace-local
queue retains rapid independent choices and resolves a live control after a
prior response replaces an island; leaving the workspace discards pending
intentions. Attribute updates preserve untouched help and composition panels.
Native GET links and modified clicks retain complete destinations.

Monthly arrows keep stable control IDs on their unavailable limit placeholders,
so an island refresh can restore keyboard focus without adding a Tab stop. When
the focused month reset disappears, focus moves discreetly to the month caption.
That fallback applies only to the focused reset request: background refreshes
and deliberate focus changes elsewhere retain their active control.

<a id="spending-basis"></a>

### Spending basis

The spending basis selects the month in which an expense counts. It changes
only the month of a card purchase:

- **Payment month** (the default): a card purchase counts in the month its
  invoice is due. Another expense counts in the month of its cash date. Home
  always uses this basis and ignores a `basis` query.
- **Statement month** (`?basis=statement`): a card purchase counts in its
  statement month, before the invoice is due.

Income, withdrawals, investments, balances and the projected balance are the
same on both bases. The basis applies to Expenses by category, the Expenses and
Net activity columns of the six-month outlook, the Monthly result card, the
Expenses series of Monthly cash flow, How much is on installments and the
expense side of Income and expenses by account or card. The category caption
and the help of these charts name the selected basis. Their composition panels
list the sources filed in the same basis month. An invalid value means payment.

The control is a native segmented radio group, **Count expenses by**, in the
Finances header. It is outside both islands, so island swaps never move it.
`live-filters.js` applies a change at once: it fetches the full page and
replaces `#finance-analytics-results`, which contains both islands. Focus stays
on the radio, the scroll position does not change and open chart-data
disclosures stay open. Composition panels of the replaced charts close. The
default value is not added to the URL. There is no Clear action, because one
choice is always checked. A basis change is a GET filter: it does not start a
departure warning.

The live form builds its URL from its own fields. Hidden inputs carry the
island cursors (`month`, `charts_offset`, `instrument_month`,
`installment_month`) of the committed location; a disabled input is an absent
parameter. `analytics-navigation.js` updates these inputs after each island or
live update and after an HTMX history restoration. Island links keep the basis:
the server renders them with `{% querystring %}`, and the helper rebases them on
the current location.

A basis request and an island request do not run at the same time. When a basis
request starts, the island queue pauses. An island request that is in flight is
aborted and queued again; after the basis response, it rebases on the new
location, so one URL keeps both changes. Back/Forward restores the state of each
entry through a fresh authorized GET, for live entries and HTMX entries, and
discards queued island intentions. Without JavaScript, the radios and the Apply
button submit an ordinary GET with the present cursors. The URL is the only
state: the basis is not kept when you open Home or Investments.

See the [dashboard financial rules](dashboard.md#reports) for source attribution,
FX dates, realized/projected boundaries and cash-flow formulas.

## Investment analysis

Investment analysis contains current valuation and evidence warnings, historical
position evolution, deposits/withdrawals/internal yields and the existing
performance detail table. Purpose scope and both chart windows remain
independent. Missing prices, FX and opening dates remain explicit rather than
being converted into zero values or invented returns.

See the [investment chart contract](investments.md#charts) for dated prices,
remaining acquisition cost and financial scope.

## Compatibility and privacy

The former `/dashboard/reports/` and `/investments/charts/` entries redirect to
their canonical analytical destinations with query and fragment context.
Source composition continues through the signed, user-owned
`/dashboard/chart-details/` endpoint. Source editor Save/Cancel retains the
originating analytical filters and chart anchor.

The former assistant integration has been removed. Private history, authorized
Back/Forward GETs,
native filtering and unsaved financial-form protection follow the shared
[frontend navigation contract](../frontend/navigation.md).
