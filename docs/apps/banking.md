# `banking`

This app owns banks, currency-specific accounts, the account ledger, PIX, debit
and credit cards, card invoices, and loyalty programs. Per-user base reporting
currency preferences are configured per user in Settings.

## Python module ownership

`banking.forms` and `banking.views` remain the public import paths. Their
`__init__.py` files explicitly export the existing forms and route handlers;
implementations live in the following responsibility-specific modules:

| Responsibility | Forms | Views |
|---|---|---|
| Shared ownership, instrument fields and form lifecycle | `forms/base.py` | `views/base.py` |
| Bank workspace, balances presentation and planning participation | — | `views/workspace.py` |
| Banks and currency-specific accounts | `forms/accounts.py` | `views/accounts.py` |
| Debit/credit settings and card appearance | `forms/cards.py` | `views/cards.py` |
| Invoice consultation and confirmed payments | `forms/invoices.py` | `views/invoices.py` |
| Loyalty programs, points entries and redemptions | `forms/loyalty.py` | `views/loyalty.py` |
| Own-account transfers | `forms/transfers.py` | `views/transfers.py` |
| Exchange-rate evidence and consultation | `forms/exchange_rates.py` | `views/exchange_rates.py` |
| [Balance checks and adjustments](#reconciliation-with-the-bank-balance) | `forms/checkpoints.py` | `views/checkpoints.py` |

Modules inside each package import their sibling implementations directly,
avoiding dependencies on a partially initialized public export module. The URL
names and `banking.urls` remain unchanged. Domain calculations and mutations
continue to live in `banking.services` and `banking.settlements`; this division
does not introduce a second ledger or change transaction boundaries. The
services of balance checks live in `banking.reconciliation` (layer 3).

`banking.views` and `banking.urls` are request handlers in layer 7 of the
[target layers](../v2/architecture.md#target-layers) (`MODULE_LAYERS` in
`tests/tooling/test_import_layers.py`). The bank pages show the planning
availability of `queries.availability` and the investment cash pots, and they
synchronize the ledger after writes. The other banking modules stay in layer 3,
and only `banking.urls` imports `banking.views`.
`banking.card_calendar` holds the pure [statement calendar](#statement-month-and-due-date)
of credit cards.

## Domain

```text
Bank
├── BankAccount (one currency, opening balance)
│   ├── BankMovement (authoritative ledger)
│   ├── PIX capability (enabled by default)
│   ├── DebitCard
│   └── CreditCard
│       └── CardInvoice
└── LoyaltyProgram (optional)
    ├── LoyaltyEntry
    └── RewardRedemption
```

A `Bank` may have any number of `BankAccount` rows, including multiple accounts
in the same currency. Each account has exactly one currency. Its available
balance is its applicable opening balance plus
`sum(BankMovement.signed_amount)`; transaction rows
are never added to that formula independently.

New nonzero openings require `BankAccount.opening_date`. Cutoff reads include a
dated opening only on or after that date, and the date cannot follow an existing
movement. Older openings keep a null date through migration rather than an
invented historical baseline. Current balances retain them, while dated wealth
discloses that their baseline is unknown. Statement confirmation requires the
owner to resolve a nonzero unknown account baseline first.

`BankAccount.predates_opening()` supplies the common date guard for transactions,
confirmed payments, both transfer endpoints, investment cash endpoints, points
funding and redemption/IOF endpoints. New or edited operations cannot precede a
known account opening. Unknown legacy dates stay unknown. Existing conflicts
can be inspected with the owner-scoped, read-only
`banking.services.movements_before_opening(user)` queryset; no migration or
automatic rewrite repairs them. See [local review](../operations.md#review-opening-date-conflicts).

The account editor presents these fields together as **Balance when tracking
starts** and **Start tracking on**, with a visible explanation that the amount
belongs to the start of that date, before its movements. This wording does not
reinterpret an opening as current cash or an income transaction. A new nonzero
baseline still requires a date; existing unknown dates are not inferred.

Bank list and account detail views call `read_ledger_state` before reading
balances. A page load never writes ([page loads](transactions.md#page-loads)):
it reads the synchronization state and, when the state is stale, runs the
read-only occurrence-limit check. Writes, sign-in and `migrate`
synchronize derived transactions and invoices
([triggers](transactions.md#triggers)). The balance helpers themselves only
query the ledger. The synchronization service lives in `transactions`, while
`banking` owns the resulting models.

## Immediate and deferred settlement

- **PIX** is a standard account capability and is enabled by default. The user
  may disable it for an account that does not support PIX.
- **Debit card** and **PIX** settlements create a `BankMovement` on the event
  date and affect the account balance immediately.
- A **credit-card purchase** becomes an invoice item. It affects spending
  reports in the statement month, including the appropriate installment or
  recurrence amount, and does not create a purchase-date account debit.
- By default a `CardInvoice` is projected as paid on its `due_date` by one debit
  movement against the linked account. Optional manual settlement replaces
  that projection with explicitly confirmed payments. Invoice items are not
  debited again, preventing double count.
- An external PIX is an ordinary categorized `INCOME` or `EXPENSE` transaction,
  with its immediate ledger movement. PIX is not synonymous with transfer.

## Transfers

Source and destination amounts must be equal when the accounts use the same
currency. A transfer cannot create an unexplained gain or loss; record fees or
other financial activity separately. Cross-currency amounts and captured FX
evidence retain their existing contract.

A transfer between the user's own accounts produces two linked movements: an
outflow in the source account and an inflow in the destination account. The pair
may carry different native amounts for a cross-currency transfer. The transfer
persists its source and target currencies, applied rate, effective date,
optional source-rate reference, and conversion status. That snapshot preserves
the historical conversion even if the current rate later changes. The transfer
is classified as `TRANSFER`, never as income or expense, and is excluded from
cash-flow KPIs.

### Correcting own transfers

`update_transfer` and `delete_transfer` lock the owned source and both legs and
commit atomically. Editing financial fields revalidates both accounts, dates
and same-currency conservation, updates both movements and replaces FX evidence.
Editing notes alone retains FX evidence. Deletion reverses both movements.
Inconsistent pairs, cross-owner legacy evidence and imported provenance or
matched statement movements block correction; resolve the original import or
reconciliation first. The account movement menu links to explicit edit/delete
pages. A native Preview financial effect shows the two sides without writing;
a successful creation links to its recorded transfer for review.

Financial Admin screens without complete canonical hooks are inspection-only:
add/change/delete permissions and bulk actions are disabled server-side, even
for superusers and crafted POSTs. Invoice credits retain their canonical service,
with immutable existing owner and atomic bulk deletion. Django user/group/
permission administration remains available. Preference ownership is immutable
when editing an existing preference.

## Cards and invoices

Both `DebitCard` and `CreditCard` belong to one `BankAccount`. A credit card also
stores its statement-closing rule and due day. Each invoice stores a reference month, due date and amount; its
native currency comes from the linked card account. Synchronization derives the
total from source records. Automatic mode creates one due-date movement,
including for future invoices; cash includes it only once effective. Automatic
paid status describes the local projection, not bank confirmation. The status
is calculated when a page is read ([invoice state](#invoice-state)).

### Statement month and due date

The **statement month** of a purchase is the month of the invoice that
receives it. The **due date** is the date when that invoice is due.
`banking/card_calendar.py` calculates both from the closing day and the due day
of the card. It imports only the standard library. `CreditCard.statement_month`
and `CreditCard.due_date_for` call it, and so does the
[occurrence engine](transactions.md#occurrence-engine).

- A purchase on or after the closing day goes to the statement of the next
  month. A closing day after the end of the month is the last day of that
  month: a card that closes on the 31st closes on 30 April and on 28 or
  29 February.
- The bill choice of a transaction replaces this rule: **Current bill** keeps
  the purchase month and **Next bill** uses the next month. Another value
  raises `ValueError`.
- A due day before the closing day is in the month after the statement month.
  For example, a card that closes on the 24th and is due on the 1st has its
  August invoice due on 1 September. Otherwise the invoice is due in its
  statement month. `due_month_offset` gives this offset, 1 or 0.
- A due day after the end of its month is the last day of that month.
- Dates end on 31 December 9999. A statement month after December 9999 raises
  `ValueError`, and so does a due date after 31 December 9999: the December
  9999 statement of a card with a due month offset of 1. The occurrence engine
  gives that statement no cash date.

### Optional manual settlement

`CreditCard.manual_settlement_from` is an owner-selected due-date boundary.
Its default is null, preserving automatic behavior for existing and new cards.
Invoices due before the boundary retain their prior behavior. An invoice that
has entered manual mode keeps `CardInvoice.manual_settlement=True`, preserving
confirmed evidence even if the card setting subsequently changes.

Manual invoices have no synthetic due-date debit. `InvoicePayment` records a
positive native amount, actual date, owned funding account, notes and unique
confirmation UUID. The account must have the invoice currency; the payment
cannot be in the future or before its known account opening. Each confirmation
posts exactly one linked debit `BankMovement` on the actual payment date.
Repeating the same UUID with the same payload returns the existing payment;
reuse with different values is rejected. Payments, movements and invoice status
are saved atomically by `banking.settlements.save_invoice_payment`.

Partial payments are supported, and new or edited confirmations cannot exceed
the current invoice total after other payments. Status is scheduled, partial,
overdue or paid according to confirmed payments through the cutoff
([invoice state](#invoice-state)). Editing or
deleting a confirmation updates or removes its own cash movement without
altering purchases. A source purchase correction/deletion does not erase real
payments: excess confirmed payment becomes visible card credit in wealth.
Payment-bearing invoices survive source/horizon reconciliation.

`manual_invoice_obligations(user, as_of)` exposes outstanding manual amounts
for due-date forecasts. These planned obligations do not post cash or count as
another expense. Historical readers filter confirmations by their actual date
and must not use today's paid flag as evidence of an earlier payment.

Invoice properties and payment validation use the same financial day as
settlement and default balance reads: `core.clock.today()` in the financial time
zone. The operating system's local date and a time zone activated with
`django.utils.timezone.override()` must not include a payment, reject its date
or mark an invoice overdue. In tests, change the financial day with the
`TIME_ZONE` setting or a fixed clock. See the shared
[financial calendar](../operations.md#financial-calendar).

### Invoice state

The **state** of an invoice is its status, its `paid_at` value and its
outstanding amounts as of one date. It changes when the date changes, also
without a new record: an automatic invoice becomes Paid on its due date, and
a manual invoice becomes Overdue after its due date. Pages therefore calculate
the state when they are read, as of `core.clock.today()`:

- `banking.settlements.invoice_state(invoice, as_of)` returns an
  `InvoiceState` with `status`, `paid_at`, `manual_settlement`,
  `confirmed_amount`, `remaining_amount`, `overpaid_amount` and `is_overdue`.
  It uses the settlement rule of synchronization, `invoice_projection`.
- `attach_invoice_states(invoices)` calculates the state of the invoices of one
  owner with at most two queries: the payments of manual invoices, when they
  are not prefetched, and the owner's credits dated after the date. An invoice
  with such a credit also calculates its gross statement (three queries).
- `future_credit_keys(user_id, invoices, as_of)` returns the keys of these
  credits for `invoice_state(..., future_credits=...)`, with one query. A
  caller that calculates states as of its own date, not today, uses it with
  `invoice_state`.
- `CardInvoice.current_state`, `current_status` and `status_label` use an
  attached state of today, or calculate one. `is_overdue` and the automatic
  branch of `remaining_amount` use `current_status`.

A credit dated after the date is a forecast, not evidence of settlement:
`statement_amount_at(invoice, as_of)` excludes it. A manual invoice paid in
full before such a credit stays Partially paid until the credit date.

The `status` and `paid_at` columns are a cache: the state as of the last
synchronization (`LedgerSyncState.synced_on`), written by synchronization and
by the payment services. Product code does not read them;
`tests/tooling/test_invoice_status_reads.py` rejects template reads and
invoice queries that filter by them. The columns stay, because 2.0.0
migrations do not delete data and the Docker upgrade check compares every
field. The invoice lists filter the calculated status in Python over the
owner's invoices, then paginate the list and count the matching invoices of
each card by id. The read-only admin shows the calculated status in the list
and in the change view, and has no status filter. It does not show the cached
`status` and `paid_at` columns, so one "Status" label cannot show two values.
To inspect the cache, read these columns in `manage.py shell`;
`reconcile_ledger` writes the state of today to them. Statement import offers
the manual invoices that are not Paid today.

### Invoice credits

`CardInvoiceCredit` records a positive credit magnitude, owned card and expense
category, title, actual posting date, explicit reference month, notes and unique
confirmation UUID. It is a separate source, not income, a purchase with a
negative stored amount, or a payment. The original purchase need not be known;
matching a merchant alone never selects one of several purchases.

From an invoice, **Add invoice credit** opens the shared native entry form.
The invoice context fixes card/month on the server. Edit and confirmed delete
preserve validated local origins, bound errors and the no-JavaScript path.
The invoice shows gross charges, credits, net payable and separate credit rows.

`banking.credits.save_invoice_credit` and `delete_invoice_credit` validate
ownership, category compatibility, opening-date limits and immutable UUIDs,
then reconcile atomically. Identical repeated confirmations return the original
source; conflicting payloads fail. Synchronization never posts an immediate
bank movement for a credit. Net invoice amount is `max(0, gross - credits)`;
excess remains visible as an asset on that card/month, without automatic
carry-forward or manufactured bank income.

Automatic due-date cash uses only credits posted by that due date. A later
credit therefore leaves historical cash intact and becomes card credit rather
than rewriting an earlier settlement. Manual payments also retain their actual
cash evidence. Dated obligations, wealth and realized reports apply posting-date
cutoffs. Expense reports and budgets subtract the credit in its explicit
reference month/category; scenario snapshots carry a distinct credit kind and
subtract a positive override magnitude exactly once. Signed chart values retain
their source links; positive-area composition drawings do not invent negative
areas.

This operator-reviewed source capability does not reopen the paused statement
import interface or connect to a bank. Apply the additive banking/transactions
migrations before starting the updated application.

### Movement labels

Pages and exports show `BankMovement.label`, not the stored `description`.

- **Automatic invoice settlement** (an `INVOICE` movement linked to its
  invoice): synchronization stores an empty description. The label is
  calculated on display from the card name and the reference month, in the
  active language, with the msgid `%(card_name)s invoice %(reference_month)s`
  (for example "Daily card invoice 2026-10", in Brazilian Portuguese "Fatura de
  Daily card de 2026-10"). A synchronization in another language therefore
  writes nothing, and a renamed card shows its new name at once. The cash-plan
  capture uses the same label for these events.
- **Other movements**: the label is the stored description. An explicit action
  wrote it once, in the language of that request, and it does not change with
  a later language choice. This applies to the confirmed manual invoice payment
  (`%(card)s confirmed invoice payment`), the points purchase funded by an
  account (`Points purchase: %(program)s`), the account debit of a redemption
  IOF (`IOF on reward redemption: %(notes)s`), investment cash legs, transfers
  (their notes) and reward credits (the redemption notes). The generated IOF
  expense is a `Transaction`; its stored title is a fixed English value that
  `Transaction.display_title` translates.
- **Balance check adjustment** (an `ADJUSTMENT` movement whose source key
  starts with `checkpoint:`): the stored description is empty. The label is the
  msgid `Balance check adjustment` in the active language ("Ajuste de
  conferência de saldo" in Brazilian Portuguese). See
  [Reconciliation with the bank balance](#reconciliation-with-the-bank-balance).

Load `invoice__card` with `select_related` where movements are listed, so the
label adds no query for each row. The bank detail view, the cash-plan capture
and the statement-import pages do this. The import review also compares the
label, not the stored description, in its similar-description hint. After
the upgrade to the version with this rule, the first
synchronization of each user empties the stored description of its existing
automatic invoice movements once ([upgrade note](../operations.md#upgrade-to-daily-ledger-synchronization)).

## Reconciliation with the bank balance

A balance check (`BalanceCheckpoint`, 2.0.0 plan R8) records the balance that
the bank shows for one account at the end of one day. The owner enters it from
the bank statement or the bank app. A check never changes a balance by itself.

| Field | Meaning |
|---|---|
| `account`, `date` | The account and the day. One check per account and date. The date cannot be after today or before the opening balance date. |
| `statement_balance` | The bank balance in the account currency, two decimals. It can be negative (overdraft). |
| `note` | Optional owner text. |
| `adjustment` | The optional adjustment movement that the owner confirmed. Not a form field. |
| `checked_difference`, `checked_at` | The baseline: the difference when the owner saved the date or balance, or recorded or removed the adjustment. |

**Tracked balance** is `banking.services.account_balance(account, as_of=date)`:
the opening balance that applies on the date plus every movement of the account
dated on or before that day, of every kind. This includes derived transaction
and invoice rows, transfers, confirmed payments, investments, rewards and the
adjustments of all checks. Manual invoice obligations are not subtracted.
**Difference** is statement balance minus tracked balance. It is calculated
each time a page reads it, so a later edit of an earlier movement changes it.
When the difference is not equal to the baseline, the page shows "Changed after
the check" with the baseline value and date, the current value and, when it is
known, the date of the latest changed movement. A deleted movement or a changed
opening balance has no such date. An account with an undated nonzero opening
balance shows a notice, because that balance applies on every date.

Example (synthetic): opening BRL 1,000.00 on 2026-10-01; -200.00 on 10-05;
+3,000.00 on 10-31. A check on 10-31 with 3,780.00 has a tracked balance of
3,800.00 and a difference of -20.00.

**Adjustment** (assumption A18 of the [2.0.0 plan](../v2/README.md)): the owner
can confirm a separate `BankMovement` of kind `ADJUSTMENT` for the difference,
dated on the check date, with the source key `checkpoint:<id>` and no
description. In the example it is a debit of 20.00, and the difference becomes
0.00. It changes the account balance only; it is not income or expense.

- Only `banking.reconciliation.record_adjustment` creates it, after a
  confirmation page. `tests/tooling/test_adjustment_writers.py` keeps other
  writers out. Statement imports show their closing difference and never
  create an adjustment.
- The confirmation posts the difference that the page showed. The POST
  synchronizes the ledger and compares that value with the current difference
  in the same transaction. A different value re-renders the page with the new
  value and writes nothing. A second POST for the same check creates nothing.
- An adjustment also changes the difference of each later check of the
  account, because balances accumulate. The confirmation page says so.
- While a check has an adjustment, only its note can change. Remove the
  adjustment to change the date or the statement balance. Removing it deletes
  the movement and keeps the check. Deleting the check also deletes its
  adjustment. A movement that a statement import matched cannot be removed.
- Ledger synchronization loads and deletes only `transaction:` and `invoice:`
  movements, so it keeps the adjustment. `BalanceCheckpoint` is not a ledger
  input. Every balance reader counts the adjustment, and the cash-plan capture
  shows it in the `adjustment` cash class.
- An account with checks cannot change its currency or bank, and its opening
  date cannot move after its earliest check.

Pages: the account card menu has **Check bank balance**, and the card shows the
latest check and its difference. The account page lists the checks; each row
has Edit, Record or Remove adjustment and Delete. Recent balance movements link
an adjustment to its check. GET requests never write.

## Loyalty

`LoyaltyProgram` belongs to the user and may be independent, linked to a `Bank`,
linked to one or more cards, or use both links. Its `LoyaltyEntry`
ledger supports:

| Kind | Meaning |
|---|---|
| `INVOICE_AWARD` | Points awarded from an eligible card invoice. |
| `PURCHASE` | Points acquired for money. |
| `ADJUSTMENT` | Manual positive or negative correction. |
| `EXPIRATION` | Points removed on expiry. |
| `REDEMPTION` | Points spent for a benefit or monetary target. |

The entry form follows the project-wide progressive-disclosure contract. An
invoice award reveals only its invoice selector; a points purchase reveals only
the account/card funding selectors and cash amount; adjustment, expiration and
redemption entries reveal neither conditional branch. Changing the entry kind
clears values from the branch that became inactive, while server validation
remains authoritative and the no-JavaScript form remains complete.

Instrument choices reuse the illustrated board from Transactions. Linked cards
are a searchable group of native checkboxes with saved card colors/gradients,
nickname, account, institution marker and currency. Filtering does not remove
selected cards from the submission. Points-purchase funding, invoice awards and
redemption/IOF fields use the same account/card identity; an invoice option also
identifies its reference month. This is presentation of the existing owned
choices, not a new eligibility, settlement or points-valuation rule. See the
[shared choice contract](../frontend/forms.md#keyboard-and-choice-contract).

`RewardRedemption` coordinates a redemption rather than replacing the points
ledger. It records the points used, target account and monetary amount, IOF, and
an optional IOF funding instrument. The service links it to a debit
`LoyaltyEntry`, a credit `BankMovement` for the reward, and an IOF movement when
IOF is paid from an account. Credit-card IOF is included in the card's aggregate
invoice by ledger synchronization and settles through the card's automatic or
manual invoice mode. Positive
IOF requires exactly one owned bank account or credit card; zero IOF permits
neither.

After saving, the redemption form opens the receiving bank's **Reward
redemptions** history. Each bank shows its twenty most recent redemptions where
one of its accounts receives the reward or funds the IOF, including via a credit
card. This also exposes existing records and independent-program redemptions.
Each row identifies points, date, native reward currency/account and IOF
currency/instrument. Card-funded IOF identifies its statement month and due
date, including when the card belongs to a different bank. Account-funded IOF
identifies the immediate debit; zero IOF is explicit. **Edit redemption** opens
an inline, bound form in this section; validation errors remain there. The edit
updates its original points debit and reward movement, then reconciles IOF and
invoices atomically. Changing the program checks its available points; editing
the same program restores the old debit before checking the replacement.

Every positive IOF owns one expense `Transaction.reward_redemption` (a nullable,
unique source link), categorized as IOF in its funding currency. The migration
backfills existing positive IOF without changing bank movements. A compatible
IOF category is reused; an income-only name collision uses a numeric suffix.
Transaction amounts support the same 16 digits as redemption amounts. The
expense appears in transaction lists, CSV and instrument/category reports, but
its edit/delete endpoints and admin actions are blocked; its source points entry
is also protected against independent edits/deletion. Manage it from the
redemption section. Account IOF keeps its original immediate movement; card IOF
settles through the aggregate invoice. Ledger, reports and commitment snapshots
count each charge once, preserving existing `iof:<id>` scenario identities.
Setting IOF to zero removes the derived expense and previous IOF funding.
An explicitly selected older redemption remains visible for editing beyond the
usual twenty-row history limit.

An explicit local origin also survives the redemption editor's redirect into
bank history, bound errors and its inline Save/Cancel. A chart source can
therefore return to its original filtered report and anchor. Only the explicit
origin is posted; without one, saving retains the original receiving-bank
fallback, using the updated bank if the receiving account changes. External
origins are rejected and the source record remains owner-scoped.

## Multicurrency

Bank accounts, invoices and investment assets retain their configured native
currency. Consolidated reporting uses the authenticated user's
`UserPreference.base_currency`, which defaults to BRL and is editable in
Settings. Historical transfer reports use each transfer's persisted FX
snapshot and effective evidence date; read-time rates serve explicitly labeled
current or cutoff-date valuations.
Missing rates preserve native amounts and mark the conversion incomplete.
Changing the preference never mutates native amounts. Other banking entities
use read-time conversion rather than captured operation snapshots. Dated wealth
requests cutoff-date rates; current screens request their stated valuation date.

The exchange-rate list provides create, edit and confirmed delete actions for
the signed-in user's rates. Forms and cancellation return to that list. Editing
or deleting a rate can change current valuations or leave a currency without a
rate. Persisted transfer and investment FX snapshots retain their recorded
amounts, currencies, rate and date; deletion clears only the optional source-rate
reference. Currency pairs must differ, rates must be positive, and each pair/date
must be unique per user.

## Integrity

- Every queryset and relationship is scoped to the authenticated user.
- Referenced banks, accounts, cards, invoices, movements, rates, and loyalty
  ledgers are protected from destructive cascade.
- Account currency cannot change while any goal reservation references it,
  including an archived goal, even if no cash movement has yet been recorded.
- Account currency and bank cannot change while the account has
  [balance checks](#reconciliation-with-the-bank-balance).
- Personal ledger and loyalty entries remain editable; audit-grade reversal
  workflows are out of scope.
- Exactly one settlement path applies to an event: immediate account movement or
  deferred invoice settlement, never both.

## Supported upgrades

The schema replacement described in early development notes predates supported
releases. Released installations use the existing migration chain; never delete
or regenerate migrations to upgrade. Follow the [Docker upgrade guide](../docker.md)
for backups, version selection and restoration.

## Form keyboard behavior

Banks, accounts, cards, programs and invoices use shared searchable choices. Multiple eligible cards use searchable checkboxes with Tab/Space and retain selection when filtered. Purchased-points amounts wait for a funding source; IOF sources wait for a positive amount. A deliberate source change clears the incompatible alternative.

Follow the [mandatory shared form contract](../frontend/forms.md#keyboard-and-choice-contract).

## Monthly planning availability

`BankAccount.planning_enabled` defaults to true and `reserved_amount` defaults
to zero. Reservations use the account's native currency and persist until the
owner changes them; they do not create movements or reset each month. An included
account sets aside the greater of its manual reserve and active goal allocations,
capped at its positive balance. An excluded account
sets aside its positive balance. Negative balances remain visible in planning,
and excluded funding never removes an invoice or other obligation.

The account editor groups the inclusion checkbox and manual reserve under the
native **Planning adjustments (optional)** disclosure. The reserve is labelled
**Keep outside monthly planning**, with visible copy distinguishing it from
account cash and explaining that goal reservations are not counted twice.
The disclosure opens for a positive saved/bound reserve, an excluded account or
field errors. Closing it never disables, clears or omits its controls; the same
complete POST works without JavaScript. This is presentation only: the defaults,
native-currency amount, date guards and availability formula remain unchanged.

`queries.availability.get_planning_availability(user, as_of=None)` returns bank
balances, monetary cash pots, set-aside amounts, availability, reserve shortfall
and missing currencies. Package 2.4 (R7) moved it from `banking.services`,
because it reads goal allocations and investment positions; the
[typed result](queries.md#planning-availability) for new callers is
`FinanceReader.availability()`. Positions are calculated by product and asset, with
opening positions counted once. The date cutoff excludes future movements and
operations and openings dated after the cutoff. Active goal allocations also
reserve monetary cash pots; archived goals release availability while retaining
their source references. Shrinking balances show a shortfall instead of
manufacturing backing. This is a funding snapshot before upcoming bills, not a second
ledger or an amount that can be spent without redeeming a cash pot.

The helper accepts an optional request-owned `ConversionContext` for shared FX
lookups. Reservations are earmarks of existing cash, not withdrawals, expenses
or new assets. They do not reduce net worth. See [planning](planning.md).

Bank overviews and account cards consume grouped balances instead of calling an
aggregate for each account. The planning toggle uses an owned, CSRF-protected
POST; the same change works with a normal form submission without JavaScript.
A cash-pot toggle calls `investments.services.set_position_planning`
([per-position participation](investments.md#per-position-planning-participation)).

## Workspace sections

Accounts uses four direct section destinations: **Accounts**, **Invoices**,
**Loyalty** and **Exchange rates**. The shared section rail scrolls horizontally
on small screens without wrapping or widening the document. Editors retain the
active owning section; section navigation never replaces a form's Save/Cancel.

Accounts keeps the consolidated planning-availability snapshot above its
institution index or open bank. The snapshot, the bank's real balances and card
invoice debt retain separate labels and meanings. The existing bank grid and
single internal workspace are preserved; Minimize returns to the institution
index rather than inserting a second bank selector into the title bar.

Invoices starts with the existing card overview, including cards with no
matching invoices, and opens the selected card's history. Card appearance,
closing/due rules and settlement behavior remain local to the existing card.
The selected card and invoice detail reuse its decorative miniature beside a
readable card, bank, account and currency identity. History rows align month/due
date, status, total/remaining and actions on desktop; phones stack the same
labelled amounts. No cross-card or cross-currency aggregate is introduced.

Loyalty has a dedicated consultation at `/banking/loyalty/`. It lists the user's
programs together, including independent programs and programs linked to banks
or cards. Balances retain each program's own points/miles unit; they are not
summed or converted into cash. One live text search and paginated results keep
the consultation usable as the collection grows. Each program exposes linked
cards, existing entry/redemption actions and a deliberate native disclosure of
its ten most recent entries, with a link to the program's paginated full history
at `/banking/loyalty/<id>/entries/`. Entry editing and deletion remain unavailable
for entries owned by a reward redemption; those continue to be managed through
their source.
Explicit local origins keep program and entry editors' Save/Cancel in context.

This reorganization adds read-only presentation and navigation. It does not
change models, migrations, ledger services, funding eligibility, financial
calculation, posting or deletion protection.

## Contextual daily actions

The Accounts overview lists owned institutions as links;
opening one gives each account a card with a visible New transaction shortcut.
The deliberate account menu retains Edit / reserve, own transfer, card creation
and deletion. Validated account shortcuts and explicit local `next` origins
preserve the return destination through Save/Cancel, errors and planning POST
fragments. Credit cards expose a purchase shortcut and scoped invoice list beside
their dated settlement mode. Invoice filters validate ownership and keep the
selection during pagination. Paused imports have no account shortcut.

Home and bank details link directly to an invoice. Its due date, status, native
total, confirmed amount and remaining amount precede payment entry and sources.
Payment entry explicitly records an already completed bank payment. Successful
entry stays beside the invoice result; Cancel returns to the supplied local
origin. Source editors and payment editors return to the same invoice section.


## Bank overview, details and dynamic consultation

The overview shows all owned banks, using one link per institution with its
name, decorative neutral 54 × 36 institution miniature, color marker and
account/card counts. The glyph reuses the shared account-selector artwork; it
is part of the existing link and adds no control or keyboard stop. It has no text filter. Retired overview
`q` parameters are ignored. Bank totals, monetary cash pots and set-aside amounts
stay visible beside the all-bank available-money summary, without a disclosure.
Missing-rate and reserve shortfall warnings remain visible.

Opening an institution replaces the bank grid with one broad internal work
surface while retaining the consolidated summary. Its compact tab bar names
the institution beside the shared miniature instead of a bookmark marker, and
keeps a labelled Minimize action available. The existing native Minimize link
also covers the title bar, so clicking its title or empty space returns to the
overview without adding another keyboard stop. Its hit area ends at the bar;
account content and controls never minimize the workspace. The bar stays within
the workspace's document scroll. The overview remains the complete
colored institution index; minimize the current bank to choose another one.
Forty banks therefore add no rows above the selected bank's accounts.

HTMX replaces only `#banking-workspace` and pushes the existing canonical bank
URL. Opening a bank focuses the surface heading; Minimize restores
the corresponding overview link and, for the same bank, its prior position.
This small location state stays in memory and is scoped to the authenticated
user. Browser Back/Forward keeps the shared authorized-GET history contract.
The existing departure guard still protects edited inline POSTs before
Minimize or other navigation. Overview and Minimize links retain complete
native GET navigation without JavaScript. Legacy owned `?open=` destinations
still redirect to the canonical bank URL. A completed workspace GET updates
the navigation baseline. Inner planning and reward updates retain their
existing fragments and validation contracts.

Each bank page contains the institution's accounts, monetary cash pots, reserves
and loyalty programs. The dedicated Loyalty section also exposes those programs
across institutions. An account card has three distinct layers: its name and
daily actions, a labelled Balance / Set aside / Available grid, then its cards.
Each account has its own bordered surface and a subtly contrasting name/actions
header, with space between accounts. The details and planning controls share
the account footer, apart from its amounts and linked card actions.
The planning participation POST stays outside the amount grid. Account details
contains opening-balance evidence and debit-card administration. Its ellipsis
menu retains editing/reserving, own transfer, both card creation actions and
account deletion. Each credit card appears once, with invoice/purchase links,
closing/due days, settlement mode and deliberate Edit/Delete options.

Participation-excluded accounts and cash positions appear inside Reserves with
explicit include/exclude POST actions. Same-record updates preserve disclosure
state, focus and position. Available money differs from real balances; exclusion
never hides debts or removes financial history. Both full pages and planning
fragments prefetch only the user's cards, including legacy cross-owner links.
Fragment shortcuts retain the submitted validated page origin, never the POST
endpoint. Complete native POSTs remain supported.

Recent activity is a native secondary disclosure containing redemptions,
invoices and ledger movements. Redemption edit/error responses open it; stable
record anchors reveal the appropriate native disclosure after full and boosted
page navigation. Unrelated background updates do not reopen it. The bank header keeps Add account and Invoices
visible, with bank editing, color, loyalty creation and deletion in its menu.

Cash pots use a responsive grid of compact record cards. Asset name, product
and native currency precede Balance and Available; the participation POST stays
below those amounts. A single redemption hint belongs to the group, rather than
every row. Set balance aside explicitly names the action, while Use in planning
restores participation. Reserves, actual balances and existing goals keep the
same calculation and ownership rules.

Invoices opens a paginated card overview. Every owned card remains discoverable
without invoices; the block shows its institution, account, currency and matching
invoice count. Month/status filters require matching invoice evidence, with the
status as of today ([invoice state](#invoice-state)), while
search/bank filters can find empty cards. The count excludes foreign-user legacy
invoice references. A deliberate card link opens its own paginated invoice
history at `/banking/credit-cards/<id>/invoices/`, preserving criteria. Months,
due dates, settlement status, total, remaining amount and payment links stay
available there. Clear retains the owning card and any validated return origin.
Legacy `?card=<id>` links redirect after ownership/canonical-ID validation; invalid
or foreign IDs remain 404s. Card and invoice pagination are independent.

Invoices and local exchange rates retain one primary live search with compact,
always-visible criteria and a reserved Clear area. Invoices shows month, bank
and status; exchange rates shows currencies and date bounds. Active counts
exclude text search. Controls remain mounted while results/status update;
initial errors and bound values stay visible. Card selection is page navigation through the overview, rather than another
record picker in the filter panel. Invoice month uses the shared named-month/year
enhancement over the native ISO field; malformed month text stays recoverable.
Every filter retains native GET submission without JavaScript. On phones the
invoice month occupies a full row, with Bank and Status paired below it; a long
localized month must not make the control taller than its 44px peers.
FX criteria align their labelled controls at the top, so a field error does not
push the neighbouring date/currency control down to the error's baseline.

Banking density is scoped to `.banking-workspace`, including invoice
consultation/payment, exchange rates and form containers/actions. Headings,
separators and record surfaces clarify hierarchy without changing financial
values, native fields or shared searchable-choice behavior. Row menus use
record-specific accessible names and deliberate activation. Touch targets stay
at least 44px for all pointer types. Rate forms retain
Save/Cancel and explicit origins. Local reference rates never rewrite evidence
already stored in financial operations.

Complete account, card, transfer, loyalty, redemption and payment editors reuse
the shared `finance-entry-page` sheet, named native fieldsets and responsive
field grid. Bank/account selectors and descriptions keep the full reading
width; short related fields share rows on desktop and stack on phones. The
appearance editor, gradient handle and conditional funding owners retain their
IDs, input types, precision and server error recovery. Ordinary result labels
wrap their full text in the shared choice list, including names without spaces.
The selected bank's sticky title is limited to two visual lines so it cannot
cover the phone's controls; its full name remains in the accessible heading,
native title and overview.

An invoice retains its explicit consultation origin when opening a purchase or
confirmed-payment editor. The nested editor returns to the invoice section with
that outer origin intact. Payment edit/delete Save/Cancel and invalid responses
validate and retain the explicit local `next`; they never infer it from Referer.
Ownership, overpayment limits and atomic movement reconciliation remain in the
existing server services.

Record deletion also preserves the explicit local origin for Cancel, protected
references and successful removal when that destination survives. Removing an
empty bank returns to the overview rather than its deleted workspace; Cancel
and a protected bank deletion keep the still-existing bank open. FX deletion
keeps its exchange-rate-list fallback. These navigation rules do not bypass
ownership or reference protection.

Exchange-rate labels state the direction explicitly: one unit of the source
currency is worth the entered value in the target currency. A visible example
(`1 USD = 5.12 BRL`) explains the list and editor without requiring a help
popover. Rates retain eight decimal places; transaction cents formatting never
applies to reference prices.

## Accounts in the bank list

The bank list shows each account with its balance and a Check field. The field
posts today and the typed balance to `banking:checkpoint_create` and opens the
reconciliation with the difference. It changes no balance: an adjustment keeps
its own confirmation page. An invalid value or a second check on the same day
opens the full form with its error.
