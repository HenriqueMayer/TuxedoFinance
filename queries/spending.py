# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Spending and income on the payment and statement bases (docs/apps/queries.md#spending-bases).

These reads are the aggregation rules of the dashboard reports. Before
package 2.2 the dashboard had its own copies (``_monthly_totals``,
``_banking_expenses_for_month``, ``_expenses_by_category``,
``_instrument_breakdown``, ``get_instrument_activity`` and
``get_expenses_by_recurrence``); on ``Basis.STATEMENT`` these reads give the
same Decimal strings in the same row order. Since package 2.2 the dashboard
functions are adapters over these reads. Presentation (shares, bar widths,
the top rows, translated bucket names) stays in the dashboard.

Sum order. Converted values can have many digits, and the Decimal context
rounds each sum. So each total keeps the order of the read that it copies:

- ``sources_total``: for each item in list order, the sum of its months in
  period order (``valuation.occurrences_total``); then the sum of the items.
  For one month this equals the per-month loop of ``_monthly_totals``.
- ``bank_costs``: for each month in period order, the points purchases and
  then the legacy reward IOF of that month.
- ``rows_total``: categories in ranked order, instruments in the order of
  their first item, recurrence buckets in the order installment, fixed,
  one-off.
- ``instrument_activity``: for each item in list order, the sum of its
  months in period order, added to the expense or income side of its row and
  of the result.

Bank costs (points purchases and legacy reward IOF) are part of ``total``
but never of a breakdown row (docs/apps/dashboard.md#coverage-of-expense-breakdowns).
"""
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from banking.models import LoyaltyEntry
from transactions import schedule
from transactions.models import Transaction

from queries.occurrences import card_instrument, event_date
from queries.types import Basis, Breakdown, Completeness, Money, Period, RecordText, Result
from queries.valuation import (
    category_values,
    convert_or_missing,
    occurrence_value,
    occurrences_total,
    rate_date,
)


ZERO = Decimal('0.00')
EXPENSE = Transaction.TransactionType.EXPENSE
INCOME = Transaction.TransactionType.INCOME
# The recurrence buckets in the order of get_expenses_by_recurrence.
RECURRENCE_KEYS = ('installment', 'fixed', 'one_off')


@dataclass(frozen=True, slots=True)
class BreakdownRow(Result):
    """One row of a breakdown.

    - ``key``: ``category:{id}``, ``cc:{id}`` (credit card), ``dc:{id}``
      (debit card), ``account:{id}``, or a recurrence bucket:
      ``installment``, ``fixed`` or ``one_off``.
    - ``ref_id``: the id in the key, or None for a bucket.
    - ``label``: the category name, or ``Bank > Account`` and
      ``Bank > Account / Card`` for an instrument; None for a bucket.
    - ``short_label``: the account or card name of an instrument.
    - ``group_label``: the bank name of an instrument.
    """

    key: str
    ref_id: int | None
    label: RecordText | None
    short_label: RecordText | None
    group_label: RecordText | None
    total: Money


@dataclass(frozen=True, slots=True)
class Spending(Result):
    """The expenses of a period on one basis.

    ``total`` is ``sources_total + bank_costs``. ``rows`` contains all rows
    of the breakdown ``by`` (empty without a breakdown), and ``rows_total``
    their sum in the order of the read that it copies (None without a
    breakdown). With ``through``, only amounts realized on or before that
    date count: the economic date on the statement basis, the realized date
    on the payment basis.
    """

    period: Period
    basis: Basis
    by: Breakdown | None
    through: date | None
    sources_total: Money
    bank_costs: Money
    total: Money
    rows: tuple
    rows_total: Money | None
    completeness: Completeness


@dataclass(frozen=True, slots=True)
class Income(Result):
    """The income of a period.

    Income is never on a card, so the two bases give the same result.
    ``sources_total`` equals ``total``: income has no bank costs.
    """

    period: Period
    by: Breakdown | None
    through: date | None
    sources_total: Money
    total: Money
    rows: tuple
    rows_total: Money | None
    completeness: Completeness


@dataclass(frozen=True, slots=True)
class MonthFlows(Result):
    """The income and expenses of one month, as the old ``dashboard.services._monthly_totals`` added them.

    ``expenses`` is ``sources_expenses + bank_costs``. ``missing`` contains
    the sorted currency codes without an exchange rate.
    """

    income: Money
    expenses: Money
    sources_expenses: Money
    bank_costs: Money
    missing: tuple


def _check_read(period, basis, by, through):
    if not isinstance(period, Period):
        raise TypeError('A read needs a queries.types.Period.')
    if through is not None and type(through) is not date:
        raise TypeError('through must be a date.')
    return Basis(basis), None if by is None else Breakdown(by)


def _instrument(item, income):
    """Return ``(key, ref_id, label, short_label, group_label)`` of the instrument row of an item."""
    if income:
        # Income is received in a bank account (Transaction.clean).
        account = item.payment_account
        return f'account:{account.pk}', account.pk, f'{account.bank.name} > {account.name}', account.name, account.bank.name
    if item.credit_card_id:
        card, prefix = item.credit_card, 'cc'
    elif item.debit_card_id:
        card, prefix = item.debit_card, 'dc'
    else:
        account = item.bank_account
        return f'account:{account.pk}', account.pk, f'{account.bank.name} > {account.name}', account.name, account.bank.name
    account = card.account
    return (f'{prefix}:{card.pk}', card.pk, f'{account.bank.name} > {account.name} / {card.name}',
            card.name, account.bank.name)


def instrument_key(item, *, income):
    """Return the key of the instrument row of an item: ``cc:{id}``, ``dc:{id}`` or ``account:{id}``.

    ``income`` selects the income rule: income is received in a bank account,
    so its key is always ``account:{id}``.
    """
    return _instrument(item, income)[0]


def _bucket(item):
    if item.is_installment_plan:
        return 'installment'
    if item.is_fixed:
        return 'fixed'
    return 'one_off'


def _row(key, ref_id, label, short_label, group_label, total, currency):
    return BreakdownRow(
        key, ref_id,
        None if label is None else RecordText(label),
        None if short_label is None else RecordText(short_label),
        None if group_label is None else RecordText(group_label),
        Money(total, currency),
    )


def _flow(reader, period, basis, flow, by, through, missing):
    """Return ``(sources_total, rows, rows_total)`` of the items of one flow as Decimals and rows."""
    months = period.months
    currency = reader.base_currency
    occurrences = reader.report_sources.occurrences(
        months, basis, include=lambda item: item.transaction_type == flow, allocations=by == Breakdown.CATEGORY,
    )
    total = ZERO
    rows = {}
    buckets = dict.fromkeys(RECURRENCE_KEYS, ZERO)
    for item, months_of_item in occurrences.values():
        value = occurrences_total(reader, item, months_of_item, months, missing, basis=basis, through=through)
        total += value
        if by == Breakdown.INSTRUMENT:
            # An item without an amount in the period has no row.
            if not value:
                continue
            identity = _instrument(item, flow == INCOME)
            row = rows.setdefault(identity[0], [identity, ZERO])
            row[1] += value
        elif by == Breakdown.RECURRENCE:
            buckets[_bucket(item)] += value
        elif by == Breakdown.CATEGORY:
            for month in months:
                entry = months_of_item.get(month)
                if entry is None:
                    continue
                occurrence, allocations = entry
                if through is not None and event_date(occurrence, basis) > through:
                    continue
                for category, part in category_values(
                    reader, item, occurrence, allocations, month, missing, basis=basis, through=through,
                ):
                    if part:
                        row = rows.setdefault(category.pk, [category, ZERO])
                        row[1] += part
    if by is None:
        return total, (), None
    if by == Breakdown.RECURRENCE:
        result = tuple(_row(key, None, None, None, None, buckets[key], currency) for key in RECURRENCE_KEYS)
        return total, result, Money(sum(buckets.values(), ZERO), currency)
    if by == Breakdown.INSTRUMENT:
        rows_total = sum((value for _identity, value in rows.values()), ZERO)
        ranked = sorted(rows.values(), key=lambda row: row[1], reverse=True)
        result = tuple(_row(*identity, value, currency) for identity, value in ranked)
        return total, result, Money(rows_total, currency)
    ranked = sorted(rows.values(), key=lambda row: row[1], reverse=True)
    rows_total = sum((value for _category, value in ranked), ZERO)
    result = tuple(
        _row(f'category:{category.pk}', category.pk, category.name, None, None, value, currency)
        for category, value in ranked
    )
    return total, result, Money(rows_total, currency)


def _cost_month(card, when, basis):
    """Return ``(basis month, event date)`` of a dated bank cost, or None without a payment month.

    On a card, the statement month is ``CreditCard.statement_month``, the
    calendar rule of the engine; on an account, the month of the date.
    """
    statement = card.statement_month(when) if card is not None else when.replace(day=1)
    if basis == Basis.STATEMENT or card is None:
        return statement, when
    due = schedule.statement_due_date(card_instrument(card), statement)
    if due is None:
        return None
    return due.replace(day=1), max(due, when)


def _bank_cost_sources(reader):
    """Yield ``(record, card or None, account, date, amount)`` of each bank cost: points purchases, then legacy IOF."""
    for entry in reader.sources.loyalty_purchases:
        if entry.direction != LoyaltyEntry.Direction.CREDIT or entry.cash_amount is None:
            continue
        card = entry.funding_credit_card if entry.funding_credit_card_id else None
        yield entry, card, entry.funding_account or card.account, entry.date, entry.cash_amount
    for redemption in reader.sources.reward_iof:
        # A generated IOF transaction already counts this IOF.
        if redemption.has_iof_transaction:
            continue
        card = redemption.iof_credit_card if redemption.iof_credit_card_id else None
        yield redemption, card, redemption.iof_account or card.account, redemption.date, redemption.iof_amount


def _bank_costs_by_month(reader, months, basis, through, missing):
    """Return the bank costs of each month as a Decimal, in one pass over the cost sources."""
    subtotals = dict.fromkeys(months, ZERO)
    conversion, today = reader.conversion, reader.today
    for _record, card, account, when, amount in _bank_cost_sources(reader):
        found = _cost_month(card, when, basis)
        if found is None:
            continue
        month, event = found
        if month not in subtotals or (through is not None and event > through):
            continue
        value = convert_or_missing(conversion, amount, account.currency, rate_date(month, event, today, through), missing)
        if value is not None:
            subtotals[month] += value
    return subtotals


def bank_costs(reader, month, basis, missing, *, through=None):
    """Return the points purchases and legacy reward IOF of one month as a Decimal.

    On the statement basis a cost counts in its statement month (a cost on an
    account: the month of its date). On the payment basis a cost on a card
    counts in the due month of its statement and is realized from the later
    of its due date and its own date.
    """
    return _bank_costs_by_month(reader, (month,), Basis(basis), through, missing)[month]


@dataclass(frozen=True, slots=True)
class BankCostSource(Result):
    """One bank cost of a month, for the chart composition.

    - ``model``: ``loyaltyentry`` (a points purchase) or ``rewardredemption``
      (the legacy IOF of a reward redemption without its generated
      transaction): the model name of the record.
    - ``record_id``: the id of the record.
    - ``program_name``: the loyalty program of a points purchase; None for IOF.
    - ``date``: the date of the record.
    - ``value``: the cost in the base currency.
    """

    model: str
    record_id: int
    program_name: RecordText | None
    date: date
    value: Money


def bank_cost_sources(reader, month, basis, missing, *, through=None):
    """Return the ``BankCostSource`` rows of one month, in the order of ``bank_costs``.

    The rows are the costs that ``bank_costs`` adds for the same arguments,
    without the costs whose value is zero or has no rate. A missing rate adds
    its currency to ``missing``.
    """
    basis = Basis(basis)
    Period((month,))  # validates the month
    conversion, today, currency = reader.conversion, reader.today, reader.base_currency
    found = []
    for record, card, account, when, amount in _bank_cost_sources(reader):
        cost = _cost_month(card, when, basis)
        if cost is None:
            continue
        cost_month, event = cost
        if cost_month != month or (through is not None and event > through):
            continue
        value = convert_or_missing(conversion, amount, account.currency, rate_date(month, event, today, through), missing)
        if not value:
            continue
        program = record.program.name if isinstance(record, LoyaltyEntry) else None
        found.append(BankCostSource(
            record._meta.model_name, record.pk, None if program is None else RecordText(program), when,
            Money(value, currency),
        ))
    return tuple(found)


def spending(reader, period, basis=Basis.PAYMENT, by=None, *, through=None):
    """Return the expenses of ``period`` on ``basis`` (``Spending``)."""
    basis, by = _check_read(period, basis, by, through)
    missing = set()
    sources_total, rows, rows_total = _flow(reader, period, basis, EXPENSE, by, through, missing)
    costs = ZERO
    for value in _bank_costs_by_month(reader, period.months, basis, through, missing).values():
        costs += value
    currency = reader.base_currency
    return Spending(
        period, basis, by, through,
        Money(sources_total, currency), Money(costs, currency), Money(sources_total + costs, currency),
        rows, rows_total, Completeness(missing),
    )


def income(reader, period, by=None, *, through=None):
    """Return the income of ``period`` (``Income``)."""
    _basis, by = _check_read(period, Basis.STATEMENT, by, through)
    missing = set()
    total, rows, rows_total = _flow(reader, period, Basis.STATEMENT, INCOME, by, through, missing)
    currency = reader.base_currency
    return Income(period, by, through, Money(total, currency), Money(total, currency), rows, rows_total,
                  Completeness(missing))


def month_flows(reader, month, basis, *, through=None):
    """Return the ``MonthFlows`` of one month (the first day of the month) on ``basis``.

    The loop is that of the old ``dashboard.services._monthly_totals``: items
    in list order, income and expenses in separate sums, then the bank costs.
    """
    basis = Basis(basis)
    Period((month,))  # validates the month
    missing = set()
    income_total = expenses = ZERO
    for item, months_of_item in reader.report_sources.occurrences((month,), basis).values():
        occurrence = months_of_item[month][0]
        if through is not None and event_date(occurrence, basis) > through:
            continue
        value = occurrence_value(reader, item, occurrence, month, missing, basis=basis, through=through)
        if value is None:
            continue
        if item.transaction_type == INCOME:
            income_total += value
        elif item.transaction_type == EXPENSE:
            expenses += value
    sources_expenses = expenses
    costs = _bank_costs_by_month(reader, (month,), basis, through, missing)[month]
    expenses += costs
    currency = reader.base_currency
    return MonthFlows(
        Money(income_total, currency), Money(expenses, currency), Money(sources_expenses, currency),
        Money(costs, currency), tuple(sorted(missing)),
    )


@dataclass(frozen=True, slots=True)
class ActivityRow(Result):
    """The money that one account or card moved in a period.

    ``key``, ``ref_id``, ``label``, ``short_label`` and ``group_label`` are
    those of the instrument rows of ``spending`` (``BreakdownRow``).
    ``expenses`` and ``income`` exclude bank costs.
    """

    key: str
    ref_id: int
    label: RecordText
    short_label: RecordText
    group_label: RecordText
    expenses: Money
    income: Money


@dataclass(frozen=True, slots=True)
class InstrumentActivity(Result):
    """The expenses and income of each instrument in a period, on one basis.

    ``rows`` are in first-touch order: the order of the first item with a
    nonzero amount, across expense and income items. This order decides the
    ties of a ranking, so a caller sorts the rows with a stable sort.
    ``expenses`` and ``income`` are the sums of the item values, in item order.
    """

    period: Period
    basis: Basis
    rows: tuple
    expenses: Money
    income: Money
    completeness: Completeness


def instrument_activity(reader, period, basis=Basis.PAYMENT):
    """Return the ``InstrumentActivity`` of ``period`` on ``basis``.

    An item whose value in the period is zero adds nothing and makes no row.
    The ranked rows of ``spending(by=INSTRUMENT)`` and ``income(by=INSTRUMENT)``
    cannot give this order, so this read is separate.
    """
    basis, _by = _check_read(period, basis, None, None)
    months = period.months
    currency = reader.base_currency
    missing = set()
    rows = {}
    expenses = income_total = ZERO
    occurrences = reader.report_sources.occurrences(
        months, basis, include=lambda item: item.transaction_type in (EXPENSE, INCOME),
    )
    for item, months_of_item in occurrences.values():
        value = occurrences_total(reader, item, months_of_item, months, missing, basis=basis)
        if not value:
            continue
        is_income = item.transaction_type == INCOME
        identity = _instrument(item, is_income)
        row = rows.setdefault(identity[0], [identity, ZERO, ZERO])
        if is_income:
            row[2] += value
            income_total += value
        else:
            row[1] += value
            expenses += value
    result = tuple(
        ActivityRow(key, ref_id, RecordText(label), RecordText(short_label), RecordText(group_label),
                    Money(spent, currency), Money(earned, currency))
        for (key, ref_id, label, short_label, group_label), spent, earned in rows.values()
    )
    return InstrumentActivity(period, basis, result, Money(expenses, currency), Money(income_total, currency),
                              Completeness(missing))
