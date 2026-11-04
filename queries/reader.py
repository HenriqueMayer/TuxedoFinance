# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""``FinanceReader``: the typed, owner-scoped read API (docs/apps/queries.md#financereader).

A reader belongs to one request and one user. It loads each collection of
the owner's records when a method first needs it, and keeps it for the
other methods. It never writes and never synchronizes the ledger. Some
methods read derived rows (balances, invoices, card debt, availability and
forecast closings): page loads call ``transactions.services.read_ledger_state``,
and the triggers of ``transactions.ledger_state`` keep the rows current.
After a write, the caller creates a new reader.
"""
from datetime import date
from functools import cached_property

from accounts.models import UserPreference
from banking.services import ConversionContext
from core import clock
from core.currencies import CURRENCIES, DEFAULT_CURRENCY

from queries import availability as availability_reads
from queries import commitments as commitment_reads
from queries import debt as debt_reads
from queries import forecast as forecast_reads
from queries import goals as goal_reads
from queries import invoices as invoice_reads
from queries import ledger as ledger_reads
from queries import plan as plan_reads
from queries import spending as spending_reads
from queries.occurrences import ReportSources
from queries.sources import OwnedSources
from queries.types import Basis


class FinanceReader:
    """Typed reads of one user's finances.

    - ``user``: a saved, authenticated user.
    - ``today``: the financial date of the reads; ``core.clock.today()`` by
      default. It governs every realized cutoff and rate date.
    - ``base_currency``: the currency of the converted values. Without it,
      the reader reads the user's preference with one query, and uses
      ``DEFAULT_CURRENCY`` when there is no preference. It never creates a
      preference.
    """

    def __init__(self, user, *, today=None, base_currency=None):
        if user is None or not getattr(user, 'is_authenticated', False) or getattr(user, 'pk', None) is None:
            raise ValueError('A FinanceReader needs a saved, authenticated user.')
        if today is None:
            today = clock.today()
        elif type(today) is not date:
            raise TypeError('today must be a date.')
        if base_currency is not None and base_currency not in CURRENCIES:
            raise ValueError('The base currency must be a supported currency code.')
        self.user = user
        self.today = today
        self._base_currency = base_currency
        self._availability = {}
        self._goals = {}
        self._currency_readers = {}

    @cached_property
    def base_currency(self):
        """The currency code of converted values."""
        if self._base_currency is not None:
            return self._base_currency
        # UserPreference.for_user would write: it calls get_or_create.
        stored = UserPreference.objects.filter(user=self.user).values_list('base_currency', flat=True).first()
        return stored or DEFAULT_CURRENCY

    @cached_property
    def conversion(self):
        """The exchange-rate cache of this reader (``banking.services.ConversionContext``).

        Every conversion passes its rate date, so the date of the context is
        never used.
        """
        return ConversionContext(self.user, base_currency=self.base_currency)

    @cached_property
    def sources(self):
        """The owner-checked record collections (``queries.sources.OwnedSources``)."""
        return OwnedSources(self.user)

    @cached_property
    def report_sources(self):
        """The occurrences of transactions and invoice credits (``queries.occurrences.ReportSources``)."""
        sources = self.sources
        return ReportSources(sources.report_items, load_splits=sources.load_splits)

    @cached_property
    def daily_balances(self):
        """The daily ledger totals of the owner's accounts (``queries.ledger.DailyBalances``)."""
        return ledger_reads.DailyBalances(self.sources)

    def spending(self, period, basis=Basis.PAYMENT, by=None, *, through=None):
        """Return the expenses of ``period`` (``queries.spending.Spending``).

        ``basis`` is ``Basis.PAYMENT`` or ``Basis.STATEMENT``; ``by`` is None
        or a ``Breakdown``; ``through`` limits the read to realized amounts.
        """
        return spending_reads.spending(self, period, basis, by, through=through)

    def income(self, period, by=None, *, through=None):
        """Return the income of ``period`` (``queries.spending.Income``)."""
        return spending_reads.income(self, period, by, through=through)

    def balances(self, as_of=None, *, projected=False):
        """Return the account balances on ``as_of``, today by default (``queries.ledger.Balances``).

        With ``projected`` and ``as_of`` on or after today, the manual card
        obligations due on or before ``as_of`` reduce the balances, and the
        expected occurrences (R4) change them from ``max(today, cash_date)``.
        """
        return ledger_reads.balances(self, as_of, projected=projected)

    def expected(self, as_of=None):
        """Return the occurrences that wait for confirmation, through ``as_of`` (``queries.ledger.ExpectedOccurrences``).

        These are the ``EXPECTED`` occurrences (R4) with a cash date on or
        before ``as_of``, today by default. ``awaiting`` marks a cash date
        before today.
        """
        return ledger_reads.expected(self, as_of)

    def availability(self, as_of=None):
        """Return the cash available for planning on ``as_of`` (``queries.availability.Availability``).

        The reader keeps the result of each date, as it keeps its other loads.
        """
        as_of = self.today if as_of is None else as_of
        if type(as_of) is not date:
            raise TypeError('as_of must be a date.')
        if as_of not in self._availability:
            self._availability[as_of] = availability_reads.availability(self, as_of)
        return self._availability[as_of]

    def invoices(self, *, open_only=True, card_id=None):
        """Return the card invoices (``queries.invoices.Invoices``).

        ``open_only`` keeps the invoices whose status is not paid as of ``today``;
        ``card_id`` keeps the invoices of one owned card.
        """
        return invoice_reads.invoices(self, open_only=open_only, card_id=card_id)

    def card_debt(self, as_of=None):
        """Return the incurred card debt on ``as_of`` (``queries.debt.CardDebt``)."""
        return debt_reads.card_debt(self, as_of)

    def commitments(self, start_month=None, months=12, *, basis=Basis.PAYMENT):
        """Return the expense commitments of ``months`` months (``queries.commitments.Commitments``)."""
        return commitment_reads.commitments(self, start_month, months, basis=basis)

    def forecast(self, months=6, *, start=None, accounts=None, adjustments=(), basis=Basis.PAYMENT):
        """Return the monthly cash forecast (``queries.forecast.Forecast``).

        ``accounts`` limits the balances to owned account ids; the flows are
        those of all accounts.
        """
        return forecast_reads.forecast(self, months, start=start, accounts=accounts,
                                       adjustments=adjustments, basis=basis)

    def for_currency(self, currency):
        """Return a reader of the same owner and today with ``currency`` as its base currency.

        The new reader shares the loaded records of this reader (``sources``,
        ``report_sources`` and ``daily_balances``), so it adds only its
        exchange-rate reads. The result is kept for each currency.
        """
        if currency == self.base_currency:
            return self
        if currency not in self._currency_readers:
            other = FinanceReader(self.user, today=self.today, base_currency=currency)
            for name in ('sources', 'report_sources', 'daily_balances'):
                other.__dict__[name] = getattr(self, name)
            self._currency_readers[currency] = other
        return self._currency_readers[currency]

    def goals(self, *, include_archived=False):
        """Return the goal plans on ``today`` (``queries.goals.GoalPlans``).

        The reader keeps the result of each ``include_archived`` value.
        """
        key = bool(include_archived)
        if key not in self._goals:
            self._goals[key] = goal_reads.goals(self, include_archived=key)
        return self._goals[key]

    def plan_month(self, month=None):
        """Return the plan of ``month``, the current month by default (``queries.plan.PlanMonth``)."""
        return plan_reads.plan_month(self, month)

    def account_paths(self, start, end):
        """Return the projected daily path of each bank account from ``start`` to ``end`` (``queries.plan.AccountPaths``)."""
        return plan_reads.account_paths(self, start, end)
