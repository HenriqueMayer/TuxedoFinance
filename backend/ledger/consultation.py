"""Reads for consulting transactions: the billed month of a source."""

from datetime import date, timedelta
from functools import lru_cache

from django.db.models import Q

from config.limits import FIRST_DAY, LAST_DAY
from ledger import schedule


def may_bill_between(first, last):
    """Return the filter of the transactions that can have an amount from ``first`` to ``last``.

    Both are first days of months. A repeating entry and an installment plan
    can reach any later month, so they always pass. A single entry counts in
    the month of its date or, on a credit card, in the month after it
    (``banking.card_calendar.statement_month``). The filter is wider than the
    answer; the occurrence engine decides.
    """
    earliest = schedule.offset_month(first, -1)
    latest = schedule.offset_month(last, 1) - timedelta(days=1)
    return Q(is_fixed=True) | Q(installments__gt=1) | Q(date__range=(earliest, latest))


def requested_billed_month(raw_month):
    """Return a valid ``(year, month)`` pair or ``None`` for no filter."""
    if len(raw_month) != 7:
        return None
    try:
        parsed = date.fromisoformat(raw_month + "-01")
    except ValueError:
        return None
    if parsed.isoformat()[:7] != raw_month or not FIRST_DAY <= parsed <= LAST_DAY:
        return None
    return parsed.year, parsed.month


@lru_cache(maxsize=32)
def _billed_month_window(year, month_number):
    return schedule.Window.months(date(year, month_number, 1))


def billed_month_occurrence(item, year, month_number):
    """Return the occurrence of a transaction in a billed month, or None when that month has no amount.

    The billed month is the statement month for a credit card, the month that
    the owner chose for a receipt, and the occurrence month otherwise (``ledger.schedule``).
    """
    occurrences = schedule.expand(
        (item.schedule_source(),), _billed_month_window(year, month_number)
    )
    return occurrences[0] if occurrences else None
