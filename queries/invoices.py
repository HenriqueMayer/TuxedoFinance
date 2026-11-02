# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Card invoices with their confirmed payments (docs/apps/queries.md#methods).

An invoice is a derived row. Page loads call
``transactions.services.read_ledger_state``; the triggers of
``transactions.ledger_state`` keep the rows current.

``status`` is calculated as of the reader's today
(``banking.settlements.invoice_state``). The stored ``CardInvoice.status``
column is a cache of the last synchronization (docs/apps/banking.md#invoice-state).
"""
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from banking.models import CardInvoice
from banking.settlements import future_credit_keys, invoice_state

from queries.types import Money, OwnershipError, RecordText, Result


ZERO = Decimal('0.00')
PAID = CardInvoice.Status.PAID


@dataclass(frozen=True, slots=True)
class InvoiceRow(Result):
    """One card invoice.

    - ``amount``: the stored statement amount.
    - ``paid``: the confirmed payments dated on or before the reader's today.
    - ``remaining``: for a manual-settlement invoice, ``amount - paid`` and at
      least zero; for an automatic invoice, zero when the status is paid and
      ``amount`` otherwise (``CardInvoice.remaining_amount``).
    """

    invoice_id: int
    card_id: int
    card_name: RecordText
    account_id: int
    bank_name: RecordText
    reference_month: date
    due_date: date
    status: str
    manual_settlement: bool
    amount: Money
    paid: Money
    remaining: Money


@dataclass(frozen=True, slots=True)
class Invoices(Result):
    """The owner's card invoices, read on ``as_of`` (the reader's today).

    With ``open_only``, the rows are the invoices whose status is not paid,
    ordered by due date and card name, as the Home list. Without it,
    the rows are all invoices in the order of the invoice list: reference
    month descending, then bank name, card name and id. ``card_id`` is None,
    or the one owned card of the rows.
    """

    as_of: date
    open_only: bool
    card_id: int | None
    rows: tuple


def _status(invoice, today, future_credits):
    """Return the ``CardInvoice.Status`` value of an invoice as of ``today``.

    ``future_credits`` holds the keys of the owner's credits dated after
    ``today`` (``banking.settlements.future_credit_keys``): such a credit is
    a forecast, not evidence of settlement.
    """
    return str(invoice_state(invoice, today, future_credits=future_credits).status)


def _row(invoice, status, today):
    card = invoice.card
    currency = card.account.currency
    paid = sum((payment.amount for payment in invoice.payments.all() if payment.date <= today), ZERO)
    if invoice.manual_settlement:
        remaining = max(ZERO, invoice.amount - paid)
    else:
        remaining = ZERO if status == PAID else invoice.amount
    return InvoiceRow(
        invoice.pk, card.pk, RecordText(card.name), card.account_id, RecordText(card.account.bank.name),
        invoice.reference_month, invoice.due_date, status, invoice.manual_settlement,
        Money(invoice.amount, currency), Money(paid, currency), Money(remaining, currency),
    )


def invoices(reader, *, open_only=True, card_id=None):
    """Return the ``Invoices`` of the owner, or of one owned card.

    A ``card_id`` that is not an owned credit card raises ``OwnershipError``.
    """
    sources = reader.sources
    if card_id is not None:
        if type(card_id) is not int:
            raise TypeError('card_id must be an int.')
        if card_id not in sources.credit_cards:
            raise OwnershipError()
    today = reader.today
    selected = [invoice for invoice in sources.invoices if card_id is None or invoice.card_id == card_id]
    # One query, only when a selected invoice is manual.
    future_credits = future_credit_keys(reader.user.pk, selected, today)
    statuses = {invoice.pk: _status(invoice, today, future_credits) for invoice in selected}
    found = [invoice for invoice in selected if not (open_only and statuses[invoice.pk] == PAID)]
    if open_only:
        # The SQL order of the Home list: due_date, card__name.
        found.sort(key=lambda invoice: (invoice.due_date, invoice.card.name))
    else:
        # The SQL order of InvoiceListView: -reference_month, bank name, card name, pk.
        found.sort(key=lambda invoice: (invoice.card.account.bank.name, invoice.card.name, invoice.pk))
        found.sort(key=lambda invoice: invoice.reference_month, reverse=True)
    return Invoices(today, bool(open_only), card_id,
                    tuple(_row(invoice, statuses[invoice.pk], today) for invoice in found))
