# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Incurred credit-card debt on a date (docs/apps/queries.md#methods).

``card_debt`` replaced the body of ``dashboard.wealth.card_debt``, which is
now an adapter over this read; ``wealth_snapshot`` reads its totals.

Terms:

- The *incurred* amount of a card statement on a date is the sum of the
  amounts of its purchases, installments and points purchases dated on or
  before that date, less its invoice credits posted on or before that date.
  A purchase in installments is debt for its full unpaid amount, including
  later installments. A fixed purchase is debt only from the event date of
  each month.
- The *paid* amount is the confirmed payments of a manual statement, or the
  settlement debit of an automatic statement, on or before the date.
- A row is ``incurred - paid`` when it is not zero. A negative row is a card
  credit: an asset, not a debt.
"""
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from transactions import schedule

from queries.types import Completeness, Money, RecordText, Result
from queries.valuation import convert_or_missing


ZERO = Decimal('0.00')
CREDIT_CARD = 'CREDIT_CARD'


def _month(value, offset):
    year, month = divmod(value.year * 12 + value.month - 1 + offset, 12)
    return date(year, month + 1, 1)


@dataclass(frozen=True, slots=True)
class CardDebtRow(Result):
    """The signed unpaid amount of one card statement, in the card account currency.

    ``invoice_id`` is None when the statement has no stored invoice.
    """

    card_id: int
    card_name: RecordText
    invoice_id: int | None
    reference_month: date
    amount: Money


@dataclass(frozen=True, slots=True)
class CardDebt(Result):
    """The card debt on ``as_of``.

    ``debt_total`` is the sum of the positive rows and ``credit_total`` the
    sum of the negative rows as a positive amount, both in the base currency
    on ``as_of``. A row without a rate adds nothing; its currency is in
    ``completeness.missing_currencies``.
    """

    as_of: date
    rows: tuple
    debt_total: Money
    credit_total: Money
    completeness: Completeness


def _statement_amounts(reader, as_of):
    """Return the incurred amount of each ``(card id, statement month)`` and the cards, in first-touch order."""
    sources = reader.sources
    report = reader.report_sources
    amounts = defaultdict(lambda: ZERO)
    cards = {}
    # The transactions are the first report items, so a position is also a
    # position in reader.report_sources.
    for position, item in enumerate(sources.transactions):
        if item.payment_channel != CREDIT_CARD or item.date > as_of:
            continue
        source = report.source(position)
        start = source.date
        # The statement month of the purchase date: offset 0 of the schedule.
        billed = schedule.offset_month(start, schedule.billing_offset(
            start, source.instrument.closing_day, source.billing_override,
        ))
        if item.is_installment_plan and item.installment_start > 1 and _month(
            billed, item.installment_start - 1,
        ) > as_of.replace(day=1):
            # An opening import proves the remaining balance from its first
            # tracked month, not the historical unpaid balance before it.
            continue
        cards[item.credit_card_id] = item.credit_card
        if item.is_fixed:
            final_offset = (as_of.year - start.year) * 12 + as_of.month - start.month
            last_offset = schedule.last_fixed_offset(True, start, source.fixed_until)
            if last_offset is not None:
                final_offset = min(final_offset, last_offset)
            offsets = range(final_offset + 1)
        else:
            offsets = range(item.installments)
        if not offsets:
            continue
        # The loop visits every offset, also one without an amount (an
        # installment before installment_start, or one that rounds to 0.00):
        # it adds 0.00, so the statement keys and their order stay those of
        # the old dashboard.wealth.card_debt.
        statements = {
            occurrence.reference_month: occurrence.amount
            for occurrence in schedule.expand((source,), schedule.Window.months(billed, _month(billed, offsets[-1])))
        }
        for offset in offsets:
            reference = _month(billed, offset)
            # A fixed occurrence is debt from its event date: the source day
            # in the month ``offset`` months after the purchase month.
            if item.is_fixed and schedule.day_in_month(schedule.month_index(start) + offset, start.day) > as_of:
                continue
            amounts[(item.credit_card_id, reference)] += statements.get(reference, ZERO)
    # A points purchase has one date; CreditCard.statement_month applies the
    # calendar rule of the engine. A zero cash amount adds 0.00.
    for entry in sources.loyalty_purchases:
        if entry.funding_credit_card_id is None or entry.date > as_of:
            continue
        card = entry.funding_credit_card
        cards[card.pk] = card
        amounts[(card.pk, card.statement_month(entry.date))] += entry.cash_amount
    for credit in sources.credits:
        if credit.date > as_of:
            continue
        cards[credit.card_id] = credit.card
        amounts[(credit.card_id, credit.reference_month)] -= credit.amount
    return amounts, cards


def card_debt(reader, as_of=None):
    """Return the ``CardDebt`` on ``as_of`` (today by default).

    ``dashboard.wealth.card_debt`` presents these rows in order;
    ``wealth_snapshot`` reads ``debt_total`` and ``credit_total``.
    """
    as_of = reader.today if as_of is None else as_of
    if type(as_of) is not date:
        raise TypeError('as_of must be a date.')
    amounts, cards = _statement_amounts(reader, as_of)
    invoices = reader.sources.invoices
    indexed = {(invoice.card_id, invoice.reference_month): invoice for invoice in invoices}
    for invoice in invoices:
        cards[invoice.card_id] = invoice.card
        # A settled statement keeps its row position even when nothing else touches it.
        if invoice.manual_settlement and any(payment.date <= as_of for payment in invoice.payments.all()):
            amounts.setdefault((invoice.card_id, invoice.reference_month), ZERO)
        elif not invoice.manual_settlement and hasattr(invoice, 'settlement_movement') \
                and invoice.settlement_movement.effective_date <= as_of:
            amounts.setdefault((invoice.card_id, invoice.reference_month), ZERO)
    conversion = reader.conversion
    currency = reader.base_currency
    rows = []
    debt_total = credit_total = ZERO
    missing = set()
    for key, amount in amounts.items():
        card = cards[key[0]]
        invoice = indexed.get(key)
        due = card.due_date_for(key[1])
        manual = (invoice and invoice.manual_settlement) or bool(
            card.manual_settlement_from and due >= card.manual_settlement_from
        )
        if manual:
            paid = sum(
                (payment.amount for payment in invoice.payments.all() if payment.date <= as_of), ZERO,
            ) if invoice else ZERO
        else:
            # The automatic ledger can contain a debit before the purchase
            # date (an explicit current-bill choice). Its amount counts as
            # card credit until the purchase is incurred.
            movement = getattr(invoice, 'settlement_movement', None) if invoice else None
            if movement and movement.effective_date <= as_of:
                paid = movement.amount
            else:
                paid = max(ZERO, amount) if invoice is None and due <= as_of else ZERO
        debt = amount - paid
        if not debt:
            continue
        native = card.account.currency
        rows.append(CardDebtRow(card.pk, RecordText(card.name), None if invoice is None else invoice.pk,
                                key[1], Money(debt, native)))
        value = convert_or_missing(conversion, debt, native, as_of, missing)
        if value is None:
            continue
        if debt > ZERO:
            debt_total += value
        else:
            credit_total -= value
    return CardDebt(as_of, tuple(rows), Money(debt_total, currency), Money(credit_total, currency),
                    Completeness(missing))
