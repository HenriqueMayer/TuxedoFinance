# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Report occurrences of transactions and invoice credits on the two bases.

``ReportSources`` is the public port of ``dashboard.services._ReportSources``,
which package 2.2 deleted (docs/apps/dashboard.md#occurrence-readers). It adds
the payment basis (docs/apps/queries.md#spending-bases) and a month cache, so
that the reads of one request expand each source at most once for each month.

Terms:

- The *reference month* of an occurrence is the month that receives its
  amount on the statement basis (``schedule.Occurrence.reference_month``).
- The *payment month* is the month of its cash payment: the month of the due
  date of the statement for a credit-card item, and the reference month for
  other items (``payment_month``).
- The *basis month* is the reference month on ``Basis.STATEMENT`` and the
  payment month on ``Basis.PAYMENT``.
"""
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from banking.credit_reporting import InvoiceCreditOccurrence
from transactions import schedule

from queries.types import Basis


# The month index of January of year 1. An engine window cannot start before it.
FIRST_MONTH_INDEX = schedule.month_index(date(1, 1, 1))


def card_instrument(card):
    """Return the engine instrument of a credit card (``schedule.Instrument``)."""
    return schedule.instrument(schedule.CREDIT_CARD, card.id, card.account_id, card.closing_day, card.due_day)


@dataclass(frozen=True, slots=True)
class CreditMonth:
    """The one report occurrence of an invoice credit.

    An invoice credit is not an engine source. It is a negative expense in
    its statement month (``InvoiceCreditOccurrence.amount_for_month``), dated
    on its posting date. ``cash_date`` is the due date of that statement, or
    None for a due date after 31 December 9999 (``schedule.statement_due_date``).
    The fields have the names of the ``schedule.Occurrence`` fields, so the
    functions of this module read both types.
    """

    amount: Decimal
    economic_date: date
    reference_month: date
    cash_date: date | None
    instrument: schedule.Instrument


def credit_month(item):
    """Return the ``CreditMonth`` of an ``InvoiceCreditOccurrence``, or None when its amount is zero."""
    reference = item.credit.reference_month.replace(day=1)
    amount = item.amount_for_month(reference.year, reference.month)
    if not amount:
        return None
    instrument = card_instrument(item.credit.card)
    return CreditMonth(amount, item.date, reference, schedule.statement_due_date(instrument, reference), instrument)


def payment_month(occurrence):
    """Return the first day of the payment month of an occurrence, or None.

    A credit-card item has the month of ``cash_date``, the due date of its
    statement. It has no payment month when that due date is after
    31 December 9999 (Q6). Another item has its reference month. For these
    items that is the month of ``cash_date``, except for a legacy installment
    row on an account, whose cash date is always the source date (Q5).
    """
    if occurrence.instrument.is_credit_card:
        cash = occurrence.cash_date
        return None if cash is None else cash.replace(day=1)
    return occurrence.reference_month


def realized_date(occurrence):
    """Return the date from which a payment-basis occurrence is realized (Q2).

    This is the later of its cash date and its economic date: an explicit
    current-bill choice can put a due date before the purchase date. Return
    None when the occurrence has no cash date.
    """
    cash = occurrence.cash_date
    return None if cash is None else max(cash, occurrence.economic_date)


def basis_month(occurrence, basis):
    """Return the basis month of an occurrence: its reference month or its payment month."""
    return occurrence.reference_month if basis == Basis.STATEMENT else payment_month(occurrence)


def event_date(occurrence, basis):
    """Return the date that sets the realized cutoff and the rate date of an occurrence.

    It is the economic date on the statement basis and the realized date on
    the payment basis (Q3).
    """
    return occurrence.economic_date if basis == Basis.STATEMENT else realized_date(occurrence)


def realized_by(occurrence, basis, through):
    """Return whether an occurrence counts in a read limited to realized amounts through ``through``.

    Without ``through`` every occurrence counts. Otherwise the event date of
    the basis must be on or before ``through``. An ``EXPECTED`` occurrence (R4:
    a month without its confirmation) is never realized, whatever its date:
    it counts only in full-month reads, as a scheduled amount. An invoice
    credit (``CreditMonth``) has no status.
    """
    if through is None:
        return True
    if getattr(occurrence, 'status', None) == schedule.EXPECTED:
        return False
    return not event_date(occurrence, basis) > through


class ReportSources:
    """The engine sources and occurrences of the report items of one reader.

    ``items`` are transactions and invoice credits (``InvoiceCreditOccurrence``)
    in report order (``OwnedSources.report_items``). Occurrences are indexed
    by the position of their item, not by the source id. The reads keep their
    loops over items and then months, so sums keep their order.

    The value caches:

    - the engine source of each transaction (``Transaction.schedule_source``)
      and its source with split rows (``schedule_source(splits=True)``);
    - the occurrences of each reference month already expanded. A call
      expands only the reference months that are not in the cache, with one
      ``schedule.expand`` call for each transaction over that span;
    - the category allocations of each occurrence already read with
      ``allocations=True``. Only items with an amount in the requested
      months are expanded again with their split rows.

    ``load_splits`` is called once before the first read of allocations
    (``OwnedSources.load_splits``). The items must not change while the value
    is in use: a cached source keeps the values that its item had.
    """

    __slots__ = ('items', 'load_splits', '_credit', '_sources', '_split_sources', '_categories',
                 '_by_reference', '_expanded', '_allocations')

    def __init__(self, items, *, load_splits=None):
        # A snapshot, so that each position keeps its item and engine source.
        self.items = tuple(items)
        self.load_splits = load_splits
        count = len(self.items)
        self._credit = [isinstance(item, InvoiceCreditOccurrence) for item in self.items]
        self._sources = [None] * count
        self._split_sources = [None] * count
        self._categories = [None] * count
        self._by_reference = [None] * count
        self._expanded = set()
        self._allocations = [None] * count
        for position, item in enumerate(self.items):
            if self._credit[position]:
                occurrence = credit_month(item)
                if occurrence is not None:
                    self._by_reference[position] = {occurrence.reference_month: occurrence}

    def source(self, position):
        """Return the engine source of the transaction at ``position`` (built once)."""
        source = self._sources[position]
        if source is None:
            source = self._sources[position] = self.items[position].schedule_source()
        return source

    def _expand(self, references):
        """Add the occurrences of the reference months (month indices) that are not cached."""
        missing = references - self._expanded
        if not missing:
            return
        low, high = min(missing), max(missing)
        window = schedule.Window.months(schedule.month_at(low), schedule.month_at(high))
        expanded = self._expanded
        for position in range(len(self.items)):
            if self._credit[position]:
                continue
            found = schedule.expand((self.source(position),), window)
            if not found:
                continue
            by_reference = self._by_reference[position]
            if by_reference is None:
                by_reference = self._by_reference[position] = {}
            for occurrence in found:
                reference = occurrence.reference_month
                # A month cached by an earlier call keeps its occurrence object.
                if schedule.month_index(reference) not in expanded:
                    by_reference[reference] = occurrence
        expanded.update(range(low, high + 1))

    def _lookups(self, months, basis):
        """Return ``(month, references)`` for each month: the reference months that can pay in it."""
        if basis == Basis.STATEMENT:
            return [(month, (month,)) for month in months]
        lookups = []
        for month in months:
            index = schedule.month_index(month)
            # A statement is due in its own month or in the next month
            # (banking.card_calendar.due_month_offset).
            previous = (schedule.month_at(index - 1),) if index > FIRST_MONTH_INDEX else ()
            lookups.append((month, (month, *previous)))
        return lookups

    def occurrences(self, months, basis=Basis.STATEMENT, *, include=None, allocations=False):
        """Return the report occurrences of the items in ``months`` on ``basis``.

        ``months`` are first days of months, for example ``Period.months``.
        ``include`` selects the items to read. On ``Basis.PAYMENT`` the engine
        reads the reference months from the month before the first month
        through the last month, because a statement is due in its own month
        or in the next month.

        The result maps the position of each item that has an amount in
        ``months`` to ``(item, {month: (occurrence, allocations)})``, in
        position order; each inner dictionary has the months in the order of
        ``months``. ``occurrence`` is a ``schedule.Occurrence`` or a
        ``CreditMonth``. ``allocations`` is a tuple of ``(Category, amount)``
        pairs in split order when ``allocations=True``, and None otherwise.
        """
        basis = Basis(basis)
        payment = basis == Basis.PAYMENT
        lookups = self._lookups(tuple(months), basis)
        self._expand({schedule.month_index(reference) for _month, references in lookups for reference in references})
        result = {}
        for position, item in enumerate(self.items):
            by_reference = self._by_reference[position]
            if not by_reference:
                continue
            if include is not None and not include(item):
                continue
            months_of_item = None
            for month, references in lookups:
                for reference in references:
                    occurrence = by_reference.get(reference)
                    if occurrence is not None and (not payment or payment_month(occurrence) == month):
                        break
                else:
                    continue
                if months_of_item is None:
                    months_of_item = result[position] = (item, {})
                months_of_item[1][month] = occurrence
        if allocations:
            for position, (item, months_of_item) in result.items():
                cache = self._allocations_of(position, {occurrence.reference_month for occurrence in months_of_item.values()})
                for month, occurrence in months_of_item.items():
                    months_of_item[month] = (occurrence, cache[occurrence.reference_month])
        else:
            for _item, months_of_item in result.values():
                for month, occurrence in months_of_item.items():
                    months_of_item[month] = (occurrence, None)
        return result

    def _allocations_of(self, position, references):
        """Return the allocation cache of one item after it holds ``references``."""
        cache = self._allocations[position]
        if cache is None:
            cache = self._allocations[position] = {}
        missing = sorted(reference for reference in references if reference not in cache)
        if not missing:
            return cache
        item = self.items[position]
        if self._credit[position]:
            for reference in missing:
                cache[reference] = tuple(item.category_allocations_for_month(reference.year, reference.month))
            return cache
        if self.load_splits is not None:
            self.load_splits()
        source = self._split_sources[position]
        if source is None:
            source = self._split_sources[position] = item.schedule_source(splits=True)
            # The allocations are in split order, as the rows are.
            self._categories[position] = (
                tuple(row.category for row in item.splits.all()) if source.splits else (item.category,)
            )
        categories = self._categories[position]
        wanted = set(missing)
        for occurrence in schedule.expand(
            (source,), schedule.Window.months(missing[0], missing[-1]), allocations=True,
        ):
            if occurrence.reference_month in wanted:
                cache[occurrence.reference_month] = tuple(
                    (category, value) for category, (_category_id, value) in zip(categories, occurrence.allocations)
                )
        return cache
