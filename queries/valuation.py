# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Base-currency values of report occurrences (docs/apps/queries.md#spending-bases).

These functions are the valuation rules of the report reads. They replace
the private dashboard copies (``_activity_rate_date``, ``_convert_or_missing``,
``_occurrence_value``, ``_occurrences_total`` and
``_occurrence_category_values``), which package 2.2 deleted.

A missing exchange rate never becomes zero: the value is None and the
currency goes into the ``missing`` set of the caller.
"""
from calendar import monthrange
from datetime import date
from decimal import Decimal

from banking.services import MissingExchangeRate

from queries.occurrences import event_date, realized_by
from queries.types import Basis


ZERO = Decimal('0.00')


def month_end(month):
    """Return the last day of the month of ``month``."""
    return date(month.year, month.month, monthrange(month.year, month.month)[1])


def rate_date(month, event, today, through=None):
    """Return the exchange-rate date of an amount of ``month`` with the event date ``event``.

    ``month`` is the basis month. With ``through``, the date is the earlier of
    the month end and ``through``. Without it, a realized amount of a started
    month uses today's rate, and other amounts use the month-end rate.
    """
    end = month_end(month)
    if through is not None:
        return min(end, through)
    # A full current-month total mixes realized and future occurrences. Keep
    # already-realized values on today's evidence so subtraction cannot turn
    # their FX revaluation into invented "remaining planned" activity.
    if month <= today and event <= today:
        return min(end, today)
    return end


def convert_or_missing(conversion, amount, currency, as_of, missing):
    """Return ``amount`` in the base currency of ``conversion`` on ``as_of``, or None.

    A zero amount gives ``Decimal('0.00')`` without a rate. A missing rate
    gives None and adds ``currency`` to ``missing``.
    """
    if not amount:
        return ZERO
    try:
        return conversion.convert(amount, currency, as_of=as_of)
    except MissingExchangeRate:
        missing.add(currency)
        return None


def occurrence_value(reader, item, occurrence, month, missing, *, basis=Basis.STATEMENT, through=None):
    """Return the base-currency value of one occurrence of ``item`` in its basis month ``month``, or None."""
    amount = occurrence.amount
    account = item.payment_account
    if account is None:
        return amount
    when = rate_date(month, event_date(occurrence, basis), reader.today, through)
    return convert_or_missing(reader.conversion, amount, account.currency, when, missing)


def occurrences_total(reader, item, months_of_item, months, missing, *, basis=Basis.STATEMENT, through=None):
    """Return the base-currency sum of the occurrences of ``item`` in ``months``, in the order of ``months``.

    ``months_of_item`` is the inner mapping of ``ReportSources.occurrences``.
    A month without an occurrence, without a rate or not realized by
    ``through`` (``realized_by``) adds zero, as the per-month sum before the
    engine did.
    """
    total = ZERO
    for month in months:
        entry = months_of_item.get(month)
        value = None
        if entry is not None and realized_by(entry[0], basis, through):
            value = occurrence_value(reader, item, entry[0], month, missing, basis=basis, through=through)
        total += value or ZERO
    return total


def category_values(reader, item, occurrence, allocations, month, missing, *, basis=Basis.STATEMENT, through=None):
    """Return the ``(Category, value)`` pairs of one occurrence in the base currency.

    Allocations classify the existing occurrence; they never add cash. A
    category without a rate is left out.
    """
    account = item.payment_account
    when = rate_date(month, event_date(occurrence, basis), reader.today, through)
    values = []
    for category, amount in allocations:
        value = amount if account is None else convert_or_missing(
            reader.conversion, amount, account.currency, when, missing,
        )
        if value is not None:
            values.append((category, value))
    # Preserve the converted occurrence total even when Decimal division leaves
    # a last-place residual between individually converted category amounts.
    if values:
        total = occurrence_value(reader, item, occurrence, month, missing, basis=basis, through=through)
        category, value = values[-1]
        values[-1] = (category, value + total - sum((part for _, part in values), ZERO))
    return values
