# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Monthly cash forecast (docs/apps/queries.md#methods).

A *forecast month* has the flows of the month and the projected balances
at its start and end:

- ``income`` and ``spending`` come from ``queries.spending.month_flows`` on
  the requested basis; spending includes the bank costs.
- ``investments`` and ``withdrawals`` are the cash legs of investment
  deposits and withdrawals dated in the month (``investment_flows``).
- ``result`` is ``income + withdrawals - spending - investments``.
- ``closing`` is the projected balance at the month end
  (``queries.ledger.balances`` with ``projected=True``). ``opening`` is the
  closing of the previous month.

On ``Basis.STATEMENT`` the months equal the dashboard outlook and the months of
``get_account_evolution``, which present this read since package 2.2. The flows are always those of all accounts; the
``accounts`` argument limits only the balances (Q16).

The closings read derived rows. Page loads call
``transactions.services.read_ledger_state``; the triggers of
``transactions.ledger_state`` keep the rows current.
"""
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from investments.models import Investment
from transactions import schedule

from queries.ledger import balances
from queries.occurrences import FIRST_MONTH_INDEX
from queries.spending import month_flows
from queries.types import Basis, Completeness, Money, OwnershipError, Result
from queries.valuation import convert_or_missing, month_end


ZERO = Decimal('0.00')
# The longest forecast: one year.
MAX_MONTHS = 12


@dataclass(frozen=True, slots=True)
class ForecastMonth(Result):
    """One month of a forecast; amounts in the base currency."""

    month: date
    opening: Money
    closing: Money
    income: Money
    spending: Money
    investments: Money
    withdrawals: Money
    result: Money
    completeness: Completeness


@dataclass(frozen=True, slots=True)
class Forecast(Result):
    """The forecast of consecutive months from ``start``.

    ``accounts`` is None for all accounts, or the sorted ids of the accounts
    of the balances. ``completeness`` merges the completeness of the opening
    balance and of each month.
    """

    start: date
    basis: Basis
    accounts: tuple | None
    months: tuple
    completeness: Completeness


def investment_flows(reader, months, missing, *, through=None):
    """Return ``(investments, withdrawals)`` of ``months`` as Decimals in the base currency.

    This replaces the deleted ``dashboard.services._investment_cash_flows`` over
    ``OwnedSources.investment_cash_legs``: deposits from a bank account and
    withdrawals to a bank account of investment products, dated in
    ``months`` (and on or before ``through``), each converted on its own
    date. A leg without a cash amount or an account adds nothing.
    """
    wanted = set(months)
    first = min(months)
    last = month_end(max(months))
    if through is not None:
        last = min(last, through)
    conversion = reader.conversion
    investments = withdrawals = ZERO
    for operation in reader.sources.investment_cash_legs:
        when = operation.date
        if not first <= when <= last or when.replace(day=1) not in wanted:
            continue
        if operation.kind == Investment.Kind.DEPOSIT:
            if not operation.cash_amount or not operation.source_account_id:
                continue
            value = convert_or_missing(conversion, operation.cash_amount, operation.source_account.currency,
                                       when, missing)
            if value is not None:
                investments += value
            continue
        if not operation.cash_amount or not operation.destination_account_id:
            continue
        value = convert_or_missing(conversion, operation.cash_amount, operation.destination_account.currency,
                                   when, missing)
        if value is not None:
            withdrawals += value
    return investments, withdrawals


def _accounts(reader, accounts):
    if accounts is None:
        return None
    if isinstance(accounts, (str, bytes, int)):
        raise TypeError('accounts is a collection of account ids.')
    selected = frozenset(accounts)
    if not all(type(pk) is int for pk in selected):
        raise TypeError('accounts is a collection of account ids.')
    if not selected <= reader.sources.account_ids:
        raise OwnershipError()
    return selected


def forecast(reader, months=6, *, start=None, accounts=None, adjustments=(), basis=Basis.PAYMENT):
    """Return the ``Forecast`` of ``months`` months (1 to ``MAX_MONTHS``) from ``start``.

    ``start`` is the first day of a month; the month of today by default.
    ``accounts`` limits the balances to these owned account ids; an id that
    is not owned raises ``OwnershipError``. ``adjustments`` is reserved for
    hypothetical changes (package 4.2, R6); a nonempty value raises
    ``ValueError``.
    """
    if adjustments:
        raise ValueError('Forecast adjustments are not supported yet.')
    basis = Basis(basis)
    if type(months) is not int or not 1 <= months <= MAX_MONTHS:
        raise ValueError('months is an integer from 1 to %d.' % MAX_MONTHS)
    today = reader.today
    start = today.replace(day=1) if start is None else start
    if type(start) is not date or start.day != 1:
        raise ValueError('start is the first day of a month.')
    first = schedule.month_index(start)
    if first == FIRST_MONTH_INDEX or first + months - 1 > schedule.LAST_MONTH_INDEX:
        raise ValueError('A forecast needs the month before start and ends in December 9999 at the latest.')
    selected = _accounts(reader, accounts)
    currency = reader.base_currency
    previous_end = month_end(schedule.month_at(first - 1))
    opening = balances(reader, previous_end, projected=True, accounts=selected)
    completeness = opening.completeness
    rows = []
    for step in range(months):
        month = schedule.month_at(first + step)
        flows = month_flows(reader, month, basis)
        missing = set(flows.missing)
        invested, withdrawn = investment_flows(reader, (month,), missing)
        closing = balances(reader, month_end(month), projected=True, accounts=selected)
        income, spending = flows.income, flows.expenses
        invested, withdrawn = Money(invested, currency), Money(withdrawn, currency)
        # The closing completeness has the partial month (queries.ledger.partial_months).
        month_completeness = Completeness(missing).merge(closing.completeness)
        rows.append(ForecastMonth(
            month, opening.total, closing.total, income, spending, invested, withdrawn,
            income + withdrawn - spending - invested, month_completeness,
        ))
        completeness = completeness.merge(month_completeness)
        opening = closing
    return Forecast(start, basis, None if selected is None else tuple(sorted(selected)), tuple(rows), completeness)
