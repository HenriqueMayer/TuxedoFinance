# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Account balances from the stored ledger (docs/apps/queries.md#methods).

``DailyBalances`` replaces ``dashboard.ledger_read.LedgerReadContext``, and
``balances`` the computation of ``dashboard.services.get_ledger_snapshot``: on
the same records it gives the same Decimal strings in the same account order.
Package 2.2 deleted the dashboard copies; ``get_ledger_snapshot`` is now an
adapter over ``balances``.

The ledger rows (``BankMovement``) are derived rows. Page loads call
``transactions.services.read_ledger_state``; the triggers of
``transactions.ledger_state`` keep the rows current. These functions never
synchronize and never write.

Terms:

- The *recorded* balance of an account is its opening balance that applies
  on the date (``banking.services.opening_balance_as_of``) plus its stored
  movements through that date.
- A *manual obligation* is the remaining amount of a manual-settlement card
  invoice (``banking.settlements.manual_invoice_obligations``). A projected
  balance subtracts it on and after its due date, but never before today: an
  overdue bill stays an obligation of the forecast and never becomes a debit
  of today's recorded cash.
- An *expected occurrence* is an occurrence with status ``EXPECTED`` of a
  recurring source that requires confirmation (R4): a month without its
  confirmation. Synchronization never posts it, so it never changes recorded
  cash. A projected balance adds it (income) or subtracts it (expense) on
  and after its cash date, but never before today, as a manual obligation.
  It is *awaiting confirmation* when its cash date is before today.
"""
from bisect import bisect_right
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from django.db.models import Case, DecimalField, F, Q, Sum, When

from banking.models import BankMovement, InvoicePayment
from banking.services import MissingExchangeRate, opening_balance_as_of
from banking.settlements import manual_invoice_obligations
from transactions import schedule
from transactions.models import Transaction
from transactions.projection import projection_horizon

from queries.types import JSON_OMIT_DEFAULT, Completeness, Money, OwnershipError, RecordText, Result


ZERO = Decimal('0.00')
CENTS = Decimal('0.01')
ONE = Decimal('1')


class DailyBalances:
    """The cumulative daily movement totals of the owner's accounts.

    The value belongs to one reader. It loads with two queries when a read
    first needs it: the movement totals of each account and day, and the
    movement owner check (Q13, ``check_movement_owners``). The account rows
    come from ``OwnedSources.accounts``. Manual obligations are read once for
    each date, after one check of their payments.

    A movement of the owner on an account of another owner, a movement of
    another user on an owned account, a manual obligation on a card of
    another owner, and a payment of a manual invoice of the owner that has
    another user or an account of another owner raise ``OwnershipError``.
    """

    def __init__(self, sources):
        self.sources = sources
        self.user = sources.user
        self._daily = None
        self._obligations = {}
        self._expected = {}
        self._movement_owners_checked = False
        self._payment_owners_checked = False

    def check_movement_owners(self):
        """Raise ``OwnershipError`` if a stored movement joins the owner to another owner (Q13).

        The two cases are a movement of the owner on an account of another
        owner, and a movement of another user on an owned account. One query,
        once for each reader. ``availability`` also calls it: the banking read
        that it adapts selects only the movements of the user, so it ignores
        these rows instead of refusing them.
        """
        if not self._movement_owners_checked:
            own_user, own_account = Q(user=self.user), Q(account__user=self.user)
            if BankMovement.objects.filter((own_user & ~own_account) | (~own_user & own_account)).exists():
                raise OwnershipError()
            self._movement_owners_checked = True

    def _check_payment_owners(self):
        """Raise ``OwnershipError`` if a payment of a manual invoice of the owner is not the owner's.

        ``manual_invoice_obligations`` subtracts the payments of each manual
        invoice and returns only the invoices that still have a remaining
        amount. A check of the returned rows alone would therefore miss a
        payment of another user, or on an account of another owner, that
        settles a whole invoice. One query, once for each reader.
        """
        if not self._payment_owners_checked:
            user = self.user
            if InvoicePayment.objects.filter(invoice__user=user, invoice__manual_settlement=True).filter(
                ~Q(user=user) | ~Q(account__user=user),
            ).exists():
                raise OwnershipError()
            self._payment_owners_checked = True

    def _load(self):
        account_ids = self.sources.account_ids
        amount = DecimalField(max_digits=20, decimal_places=2)
        rows = BankMovement.objects.filter(user=self.user).order_by('account_id', 'effective_date').values(
            'account_id', 'effective_date',
        ).annotate(total=Sum(Case(
            When(direction=BankMovement.Direction.CREDIT, then=F('amount')),
            default=-F('amount'), output_field=amount,
        )))
        daily = defaultdict(lambda: ([], []))
        for row in rows:
            if row['account_id'] not in account_ids:
                raise OwnershipError()
            dates, totals = daily[row['account_id']]
            dates.append(row['effective_date'])
            # Stored movements are cents. Restore that exact scale after the
            # SQLite sum, before the totals of separate days are added.
            totals.append((totals[-1] if totals else ZERO) + row['total'].quantize(CENTS))
        # A movement that joins the owner to another owner would change a
        # balance without belonging to the owner (sandbox capture rule).
        self.check_movement_owners()
        self._daily = daily

    def account_balances(self, as_of):
        """Return ``(account, recorded balance)`` pairs on ``as_of`` in account order."""
        accounts = self.sources.accounts
        if self._daily is None:
            self._load()
        rows = []
        for account in accounts:
            found = self._daily.get(account.pk)
            movement_total = ZERO
            if found is not None:
                dates, totals = found
                index = bisect_right(dates, as_of) - 1
                if index >= 0:
                    movement_total = totals[index]
            rows.append((account, opening_balance_as_of(account, as_of) + movement_total))
        return rows

    def manual_obligations(self, as_of):
        """Return the manual-settlement invoices with a remaining amount on ``as_of``.

        Each invoice has ``remaining_amount_at_cutoff``. The result is read
        once for each date. The first read also checks the payments of all
        manual invoices of the owner (``_check_payment_owners``).
        """
        if as_of not in self._obligations:
            account_ids = self.sources.account_ids
            self._check_payment_owners()
            invoices = manual_invoice_obligations(self.user, as_of)
            for invoice in invoices:
                card = invoice.card
                if card.user_id != self.user.pk or card.account_id not in account_ids:
                    raise OwnershipError()
            self._obligations[as_of] = invoices
        return self._obligations[as_of]


    def expected_occurrences(self, through_month):
        """Return ``(transaction, occurrence)`` for each expected occurrence through ``through_month``.

        The sources are the transactions that require confirmation and do
        not use a credit card. Each one is expanded over
        ``Window.months(confirmation_start, through_month)``; only the
        ``EXPECTED`` occurrences are kept, in transaction order and then month
        order. The result is kept for each month. The sources come from
        ``OwnedSources.confirmation_sources``: no query when the transactions
        are already loaded, otherwise one ``EXISTS`` query, and the
        transactions load only when such a source exists.
        """
        key = schedule.month_index(through_month)
        if key not in self._expected:
            found = []
            for item in self.sources.confirmation_sources:
                start = item.confirmation_start
                if (start is None or not item.can_require_confirmation or item.reward_redemption_id
                        or schedule.month_index(start) > key):
                    continue
                window = schedule.Window.months(start, schedule.month_at(key))
                found.extend((item, occurrence) for occurrence in schedule.expand((item.schedule_source(),), window)
                             if occurrence.status == schedule.EXPECTED)
            self._expected[key] = tuple(found)
        return self._expected[key]


@dataclass(frozen=True, slots=True)
class ExpectedOccurrence(Result):
    """An occurrence that waits for its confirmation (R4).

    - ``key``: the occurrence key, ``transaction:{id}:{YYYY-MM}``; the month is
      the reference month.
    - ``flow``: ``INCOME`` or ``EXPENSE``.
    - ``native``: the amount in the account currency, positive for both flows.
    - ``awaiting``: the cash date is before the ``today`` of the reader, so
      the owner can confirm the month now.
    """

    transaction_id: int
    key: str
    account_id: int
    title: RecordText
    flow: str
    reference_month: date
    cash_date: date
    native: Money
    awaiting: bool


@dataclass(frozen=True, slots=True)
class ExpectedOccurrences(Result):
    """The expected occurrences with a cash date on or before ``as_of``, in transaction and month order.

    ``completeness`` has no missing evidence today: the amounts are native and
    come from the engine. It is part of the result for the readers that
    convert them.
    """

    as_of: date
    rows: tuple
    completeness: Completeness


def _expected_row(item, occurrence, today):
    account = item.payment_account
    return ExpectedOccurrence(
        item.id, occurrence.key, account.id, RecordText(item.title), item.transaction_type,
        occurrence.reference_month, occurrence.cash_date, Money(occurrence.amount, account.currency),
        occurrence.cash_date < today,
    )


def expected(reader, as_of=None):
    """Return the ``ExpectedOccurrences`` with a cash date on or before ``as_of`` (today by default)."""
    today = reader.today
    as_of = today if as_of is None else as_of
    if type(as_of) is not date:
        raise TypeError('as_of must be a date.')
    rows = tuple(
        _expected_row(item, occurrence, today)
        for item, occurrence in reader.daily_balances.expected_occurrences(as_of.replace(day=1))
        if occurrence.cash_date <= as_of
    )
    return ExpectedOccurrences(as_of, rows, Completeness())


@dataclass(frozen=True, slots=True)
class InvoiceObligation(Result):
    """A manual obligation that a projected balance subtracts.

    ``reference_month`` is the statement month of the invoice (the first day
    of the month). ``native`` is the remaining amount on today in the account
    currency; ``value`` is it in the base currency, or None without a rate.
    """

    invoice_id: int
    card_id: int
    card_name: RecordText
    due_date: date
    reference_month: date
    native: Money
    value: Money | None


@dataclass(frozen=True, slots=True)
class AccountBalance(Result):
    """The balance of one account.

    - ``native``: the balance in the account currency, after the manual
      obligations and the expected occurrences of a projected read.
    - ``recorded_native``: the recorded balance, before those obligations.
    - ``value`` and ``recorded_value``: the same in the base currency, or
      None without a rate.
    - ``opening_date_unknown``: the account has a nonzero opening balance
      without an opening date, so its balance on a date can be wrong.
    - ``expected``: the ``ExpectedOccurrence`` rows that a projected read
      applied. ``to_json()`` leaves the field out when it is empty.
    """

    account_id: int
    bank_id: int
    bank_name: RecordText
    account_name: RecordText
    currency: str
    native: Money
    value: Money | None
    recorded_native: Money
    recorded_value: Money | None
    obligations: tuple
    opening_date_unknown: bool
    planning_enabled: bool
    expected: tuple = field(default=(), metadata=JSON_OMIT_DEFAULT)


@dataclass(frozen=True, slots=True)
class Balances(Result):
    """The balances of the owner's accounts on ``as_of``.

    ``total`` is the sum of the converted balances in the base currency, in
    account order. An account without a rate adds nothing; its currency is
    in ``completeness.missing_currencies``.
    """

    as_of: date
    projected: bool
    total: Money
    accounts: tuple
    completeness: Completeness


def partial_months(today, *dates):
    """Return the first days of the months of ``dates`` after the stored projections.

    Stored projections end on ``transactions.projection.projection_horizon(today)``.
    A balance after that date misses the projected movements of the later days.
    """
    horizon = projection_horizon(today)
    return tuple(when.replace(day=1) for when in dates if when > horizon)


def balances(reader, as_of=None, *, projected=False, accounts=None):
    """Return the ``Balances`` on ``as_of`` (today by default).

    This copies ``dashboard.services.get_ledger_snapshot(user, as_of,
    projected=projected, forecast_from=today)``: one exchange rate for each
    currency on ``as_of``, and ``native × rate`` for each value. With
    ``projected`` and ``as_of`` on or after today, the manual obligations of
    today that are due on or before ``as_of`` reduce the native balance, and
    each expected occurrence with ``max(today, cash_date) <= as_of`` changes
    it: an expense reduces it and an income increases it.

    ``accounts`` is None or a set of account ids that the caller has checked
    against ``OwnedSources.account_ids``; the result then has only these
    accounts.
    """
    today = reader.today
    as_of = today if as_of is None else as_of
    if type(as_of) is not date:
        raise TypeError('as_of must be a date.')
    daily = reader.daily_balances
    conversion = reader.conversion
    currency = reader.base_currency
    obligations = {}
    expected_rows = {}
    if projected and as_of >= today:
        for invoice in daily.manual_obligations(today):
            if max(today, invoice.due_date) <= as_of:
                obligations.setdefault(invoice.card.account_id, []).append(invoice)
        for item, occurrence in daily.expected_occurrences(as_of.replace(day=1)):
            if max(today, occurrence.cash_date) <= as_of:
                expected_rows.setdefault(occurrence.instrument.account_id, []).append((item, occurrence))
    rows = []
    total = ZERO
    missing = set()
    unknown = []
    rates = {}
    for account, native in daily.account_balances(as_of):
        if accounts is not None and account.pk not in accounts:
            continue
        recorded_native = native
        account_obligations = obligations.get(account.pk, [])
        native -= sum((invoice.remaining_amount_at_cutoff for invoice in account_obligations), ZERO)
        account_expected = expected_rows.get(account.pk, ())
        for item, occurrence in account_expected:
            if item.transaction_type == Transaction.TransactionType.INCOME:
                native += occurrence.amount
            else:
                native -= occurrence.amount
        # A zero net balance can still contain recorded cash and a manual
        # obligation; these values still need a rate.
        if not (native or recorded_native or account_obligations or account_expected):
            rate = ONE
        else:
            if account.currency not in rates:
                try:
                    rates[account.currency] = conversion.convert(ONE, account.currency, as_of=as_of)
                except MissingExchangeRate:
                    rates[account.currency] = None
                    missing.add(account.currency)
            rate = rates[account.currency]
        converted = None if rate is None else native * rate
        if converted is not None:
            total += converted
        opening_unknown = account.opening_date is None and bool(account.opening_balance)
        if opening_unknown:
            unknown.append(account.pk)
        rows.append(AccountBalance(
            account.pk, account.bank_id, RecordText(account.bank.name), RecordText(account.name), account.currency,
            Money(native, account.currency),
            None if converted is None else Money(converted, currency),
            Money(recorded_native, account.currency),
            None if rate is None else Money(recorded_native * rate, currency),
            tuple(
                InvoiceObligation(
                    invoice.pk, invoice.card_id, RecordText(invoice.card.name), invoice.due_date,
                    invoice.reference_month, Money(invoice.remaining_amount_at_cutoff, account.currency),
                    None if rate is None else Money(invoice.remaining_amount_at_cutoff * rate, currency),
                )
                for invoice in account_obligations
            ),
            opening_unknown, account.planning_enabled,
            tuple(_expected_row(item, occurrence, today) for item, occurrence in account_expected),
        ))
    return Balances(
        as_of, bool(projected), Money(total, currency), tuple(rows),
        Completeness(missing, unknown, partial_months(today, as_of)),
    )


def change_dates(reader, start, end):
    """Return the sorted dates from ``start`` to ``end`` on which a projected balance can change.

    The result always contains ``start``. The other dates are the dates of
    stored movements, the opening dates of the accounts, and, from today on,
    the dates on which ``balances(projected=True)`` applies a manual
    obligation or an expected occurrence (``max(today, due or cash date)``).
    Between two returned dates, every projected balance is constant, so a
    caller reads ``balances`` only on these dates to find the lowest point.
    The read uses the loads of ``DailyBalances``, which keeps each one for the reader.
    """
    if type(start) is not date or type(end) is not date:
        raise TypeError('start and end must be dates.')
    if end < start:
        raise ValueError('end must not be before start.')
    daily = reader.daily_balances
    if daily._daily is None:
        daily._load()
    today = reader.today
    found = {start}
    for dates, _totals in daily._daily.values():
        found.update(day for day in dates[bisect_right(dates, start):] if day <= end)
    for account in reader.sources.accounts:
        if account.opening_date is not None and start < account.opening_date <= end:
            found.add(account.opening_date)
    if end >= today:
        for invoice in daily.manual_obligations(today):
            found.add(max(today, invoice.due_date))
        for _item, occurrence in daily.expected_occurrences(end.replace(day=1)):
            found.add(max(today, occurrence.cash_date))
    return tuple(sorted(day for day in found if start <= day <= end))
