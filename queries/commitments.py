# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Expense commitments of a range of months (docs/apps/queries.md#methods).

A *commitment* is one dated expense amount of a source: an occurrence of an
expense transaction, an invoice credit (a reduction), a points purchase or
the IOF of a reward redemption. ``commitments`` generalizes
``sandbox.planning.commitment_snapshot`` to any base currency. Its rows have
the keys, kinds, native amounts, dates, instruments and order of the
snapshot rows. Package 4.2 (R6) makes the snapshot an adapter over this
read; ``MAX_COMMITMENTS`` stays a rule of the sandbox screen.

The rows come from the engine and the stored sources, not from derived
rows, so the read needs no ledger synchronization.

The month of a row is its payment month on ``Basis.PAYMENT`` and its
reference month on ``Basis.STATEMENT``. The *payment date* is the occurrence
cash date: the statement due date for a card item, the event date otherwise.
As in the snapshot, the payment basis selects a row by the month of this
date. For a legacy installment row on an account, whose cash date is always
the source date, this differs from ``spending`` on the payment basis (Q5),
which uses the reference month.
"""
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from banking.models import LoyaltyEntry
from banking.services import MissingExchangeRate
from transactions import schedule
from transactions.models import Transaction

from queries.occurrences import FIRST_MONTH_INDEX, card_instrument
from queries.types import JSON_OMIT_DEFAULT, Basis, Completeness, Money, RecordText, Result


CENT = Decimal('0.01')
ONE = Decimal('1')
EXPENSE = Transaction.TransactionType.EXPENSE
# The longest read: ten years.
MAX_MONTHS = 120


@dataclass(frozen=True, slots=True)
class CommitmentRow(Result):
    """One commitment.

    - ``key``: the snapshot identity, for example
      ``transaction:{id}:installment:{n}``, ``transaction:{id}:recurring:YYYY-MM``,
      ``transaction:{id}:once``, ``invoice-credit:{id}``, ``points:{id}`` or
      ``iof:{id}``.
    - ``kind``: ``installment``, ``recurring``, ``oneoff`` or ``invoice_credit``.
      An invoice credit has a positive ``native`` amount that reduces the
      month.
    - ``label``: the transaction or credit title, or the points program name;
      None for IOF.
    - ``value``: ``native`` at today's rate in the base currency, rounded half
      up to cents; None without a rate.
    - ``payment_date``: the cash date; None for a statement due after
      31 December 9999 on ``Basis.STATEMENT``.
    - ``instrument``: the payment label of a transaction, the card name of a
      credit, or the account name of a points purchase or IOF.
    - ``installment``: ``(number, count)`` of an installment, otherwise None.
    - ``status``: the occurrence status of a transaction row
      (``schedule.SCHEDULED``, ``ADJUSTED``, ``EXPECTED`` or ``CONFIRMED``);
      ``SCHEDULED`` for other rows. ``to_json()`` leaves out ``SCHEDULED``.
    """

    key: str
    kind: str
    label: RecordText | None
    native: Money
    value: Money | None
    payment_date: date | None
    reference_month: date
    instrument: RecordText
    installment: tuple | None
    status: str = field(default=schedule.SCHEDULED, metadata=JSON_OMIT_DEFAULT)


@dataclass(frozen=True, slots=True)
class Commitments(Result):
    """The commitments of ``months`` months from ``start_month`` on ``basis``.

    The rows are sorted by payment date and key, as the snapshot rows.
    """

    start_month: date
    months: int
    basis: Basis
    rows: tuple
    completeness: Completeness


def _installment_number(item, occurrence):
    """Return the installment number of an occurrence of a transaction with more than one installment.

    This copies ``sandbox.planning._installment_number``. A legacy fixed row
    with more than one installment has no ``Occurrence.installment``; its
    number is the number of months from the first month of the schedule,
    plus one.
    """
    if occurrence.installment is not None:
        return occurrence.installment[0]
    reference = occurrence.reference_month
    billing = schedule.billing_offset(item.date, occurrence.instrument.closing_day, item.billing_override)
    return schedule.months_between(item.date, reference.year, reference.month) - billing + 1


def _is_expense_transaction(item):
    # A transaction of a reward redemption is its IOF; the redemption row counts it once.
    return isinstance(item, Transaction) and item.transaction_type == EXPENSE and item.reward_redemption_id is None


def _dated_cost(card, when):
    """Return ``(reference month, payment date)`` of a points purchase or IOF on ``card`` or an account."""
    if card is None:
        return when.replace(day=1), when
    reference = card.statement_month(when)
    return reference, schedule.statement_due_date(card_instrument(card), reference)


def commitments(reader, start_month=None, months=12, *, basis=Basis.PAYMENT):
    """Return the ``Commitments`` of ``months`` months (1 to ``MAX_MONTHS``) from ``start_month``.

    ``start_month`` is the first day of a month; the month of today by
    default. With 12 months and base currency BRL, the rows equal
    ``commitment_snapshot(user, start_month, month_basis=...)``:
    ``payment_date`` on ``Basis.PAYMENT``, ``reference_month`` on
    ``Basis.STATEMENT``.
    """
    basis = Basis(basis)
    start = reader.today.replace(day=1) if start_month is None else start_month
    if type(start) is not date or start.day != 1:
        raise ValueError('start_month is the first day of a month.')
    if type(months) is not int or not 1 <= months <= MAX_MONTHS:
        raise ValueError('months is an integer from 1 to %d.' % MAX_MONTHS)
    first = schedule.month_index(start)
    end = first + months
    if end - 1 > schedule.LAST_MONTH_INDEX:
        raise ValueError('The months of a read end in December 9999 at the latest.')
    payment = basis == Basis.PAYMENT
    conversion, today, currency = reader.conversion, reader.today, reader.base_currency
    rows = []
    rates = {}
    missing = set()

    def append(key, kind, label, amount, native, due, reference, instrument, installment=None,
               status=schedule.SCHEDULED):
        when = due if payment else reference
        if when is None or not first <= schedule.month_index(when) < end:
            return
        if native not in rates:
            try:
                rates[native] = conversion.convert(ONE, native, as_of=today)
            except MissingExchangeRate:
                rates[native] = None
                missing.add(native)
        rate = rates[native]
        value = None if rate is None else Money((amount * rate).quantize(CENT, rounding=ROUND_HALF_UP), currency)
        rows.append(CommitmentRow(
            key, kind, None if label is None else RecordText(label), Money(amount, native), value,
            due, reference, RecordText(instrument), installment, status,
        ))

    sources = reader.sources
    # The reference months from the month before start_month: a card
    # statement of that month can be due in start_month.
    references = tuple(schedule.month_at(index) for index in range(max(first - 1, FIRST_MONTH_INDEX), end))
    found = reader.report_sources.occurrences(references, Basis.STATEMENT, include=_is_expense_transaction)
    for item, months_of_item in found.values():
        for occurrence, _allocations in months_of_item.values():
            if item.is_installment_plan:
                number = _installment_number(item, occurrence)
                identity, kind, installment = f'installment:{number}', 'installment', (number, item.installments)
            elif item.is_fixed:
                identity, kind, installment = f'recurring:{occurrence.economic_date:%Y-%m}', 'recurring', None
            else:
                identity, kind, installment = 'once', 'oneoff', None
            append(f'transaction:{item.pk}:{identity}', kind, item.title, occurrence.amount, occurrence.currency,
                   occurrence.cash_date, occurrence.reference_month, item.payment_label, installment,
                   occurrence.status)
    for credit in sources.credits:
        reference = credit.reference_month
        card = credit.card
        append(f'invoice-credit:{credit.pk}', 'invoice_credit', credit.title, credit.amount, card.account.currency,
               schedule.statement_due_date(card_instrument(card), reference), reference, str(card))
    for entry in sources.loyalty_purchases:
        if entry.direction != LoyaltyEntry.Direction.CREDIT or entry.cash_amount is None or entry.cash_amount <= 0:
            continue
        card = entry.funding_credit_card if entry.funding_credit_card_id else None
        account = entry.funding_account or card.account
        reference, due = _dated_cost(card, entry.date)
        append(f'points:{entry.pk}', 'oneoff', entry.program.name, entry.cash_amount, account.currency,
               due, reference, account.name)
    # All IOF counts here, also with a generated IOF transaction: that
    # transaction has a reward redemption and is not a row above.
    for redemption in sources.reward_iof:
        card = redemption.iof_credit_card if redemption.iof_credit_card_id else None
        account = redemption.iof_account or card.account
        reference, due = _dated_cost(card, redemption.date)
        append(f'iof:{redemption.pk}', 'oneoff', None, redemption.iof_amount, account.currency,
               due, reference, account.name)
    # The snapshot sorts by the ISO text of the date; for these dates the date order is the same.
    rows.sort(key=lambda row: (row.payment_date is None, row.payment_date or date.min, row.key))
    return Commitments(start, months, basis, tuple(rows), Completeness(missing))
