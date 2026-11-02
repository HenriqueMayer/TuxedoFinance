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
"""
from bisect import bisect_right
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from django.db.models import Case, DecimalField, F, Q, Sum, When

from banking.models import BankMovement, InvoicePayment
from banking.services import MissingExchangeRate, opening_balance_as_of
from banking.settlements import manual_invoice_obligations
from transactions.projection import projection_horizon

from queries.types import Completeness, Money, OwnershipError, RecordText, Result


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
      obligations of a projected read.
    - ``recorded_native``: the recorded balance, before those obligations.
    - ``value`` and ``recorded_value``: the same in the base currency, or
      None without a rate.
    - ``opening_date_unknown``: the account has a nonzero opening balance
      without an opening date, so its balance on a date can be wrong.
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
    today that are due on or before ``as_of`` reduce the native balance.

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
    if projected and as_of >= today:
        for invoice in daily.manual_obligations(today):
            if max(today, invoice.due_date) <= as_of:
                obligations.setdefault(invoice.card.account_id, []).append(invoice)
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
        # A zero net balance can still contain recorded cash and a manual
        # obligation; these values still need a rate.
        if not (native or recorded_native or account_obligations):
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
        ))
    return Balances(
        as_of, bool(projected), Money(total, currency), tuple(rows),
        Completeness(missing, unknown, partial_months(today, as_of)),
    )
