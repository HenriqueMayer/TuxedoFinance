# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Build ledger targets without saving sources, invoices or movements.

The synchronizer applies these targets atomically; read-only scenarios consume
the same schedule and settlement rules. Callers supply owned, related sources
and prefetch existing invoice payments. No input object is changed.
"""
from calendar import monthrange
from collections import defaultdict
from copy import copy
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.utils.translation import gettext as _

from banking.models import BankMovement, CardInvoice
from banking.settlements import invoice_projection
from transactions.models import Transaction
from transactions.projection import occurrence_months, validate_occurrences


ZERO = Decimal('0.00')


def build_projection_plan(transactions, loyalty_purchases, invoice_credits,
                          existing_invoices, through_date, horizon, *, max_targets=None):
    transactions = list(transactions)
    loyalty_purchases = list(loyalty_purchases)
    invoice_credits = list(invoice_credits)
    existing_invoices = list(existing_invoices)
    movements = {}
    for item in transactions:
        validate_occurrences(item, horizon)
        if item.is_credit_card or item.reward_redemption_id:
            continue
        occurrences = occurrence_months(item, horizon) if item.is_fixed else [item.date]
        for occurrence in occurrences:
            amount = item.amount_for_month(occurrence.year, occurrence.month)
            if not amount:
                continue
            effective = item.date if not item.is_fixed else occurrence.replace(
                day=min(item.date.day, monthrange(occurrence.year, occurrence.month)[1]))
            if effective > horizon:
                continue
            income = item.transaction_type == Transaction.TransactionType.INCOME
            movements[f'transaction:{item.pk}:{occurrence:%Y-%m}'] = {
                'account_id': item.payment_account.pk,
                'direction': BankMovement.Direction.CREDIT if income else BankMovement.Direction.DEBIT,
                'kind': BankMovement.Kind.INCOME if income else BankMovement.Kind.EXPENSE,
                'amount': amount, 'effective_date': effective, 'description': item.title,
                'invoice_id': None, 'transfer_id': None,
            }
            if max_targets is not None and len(movements) > max_targets:
                raise ValidationError(_('This plan has too many cash events. Reduce its accounts or duration.'))

    credit_transactions = [item for item in transactions if item.is_credit_card]
    credits_by_key = {}
    credit_sources = defaultdict(list)
    transactions_by_card = defaultdict(list)
    purchases_by_card = defaultdict(list)
    for item in credit_transactions:
        transactions_by_card[item.credit_card_id].append(item)
    for entry in loyalty_purchases:
        purchases_by_card[entry.funding_credit_card_id].append(entry)
    for credit in invoice_credits:
        key = (credit.card_id, credit.reference_month)
        credits_by_key[key] = credits_by_key.get(key, ZERO) + credit.amount
        credit_sources[key].append(credit)
    computed = {}
    for item in credit_transactions:
        for reference in occurrence_months(item, horizon):
            amount = item.amount_for_month(reference.year, reference.month)
            if amount:
                key = (item.credit_card_id, reference)
                computed[key] = computed.get(key, ZERO) + amount
                if max_targets is not None and len(movements) + len(computed) > max_targets:
                    raise ValidationError(_('This plan has too many cash events. Reduce its accounts or duration.'))
    for entry in loyalty_purchases:
        reference = entry.funding_credit_card.statement_month(entry.date)
        if reference <= horizon:
            key = (entry.funding_credit_card_id, reference)
            computed[key] = computed.get(key, ZERO) + entry.cash_amount
    for key in credits_by_key:
        if key[1] <= horizon:
            computed.setdefault(key, ZERO)
    cards = {item.credit_card_id: item.credit_card for item in credit_transactions}
    cards.update({item.funding_credit_card_id: item.funding_credit_card for item in loyalty_purchases})
    cards.update({credit.card_id: credit.card for credit in invoice_credits})
    cards.update({invoice.card_id: invoice.card for invoice in existing_invoices})
    existing_by_key = {(invoice.card_id, invoice.reference_month): invoice for invoice in existing_invoices}
    for key, invoice in existing_by_key.items():
        if key in computed or not invoice.payments.all():
            continue
        card_id, reference = key
        computed[key] = sum((item.amount_for_month(reference.year, reference.month)
                             for item in transactions_by_card[card_id]), ZERO) + sum((
            entry.cash_amount for entry in purchases_by_card[card_id]
            if entry.funding_credit_card.statement_month(entry.date) == reference), ZERO)
    invoices = {}
    for key, gross in computed.items():
        card_id, reference = key
        card = cards[card_id]
        due = card.due_date_for(reference)
        amount = max(ZERO, gross - credits_by_key.get(key, ZERO))
        stored = existing_by_key.get(key)
        invoice = copy(stored) if stored is not None else CardInvoice(
            user_id=card.user_id, card=card, reference_month=reference)
        invoice.amount, invoice.due_date = amount, due
        credits_at_cutoff = sum((credit.amount for credit in credit_sources[key]
                                 if credit.date <= through_date), ZERO)
        statement = max(ZERO, gross - credits_at_cutoff)
        projection = invoice_projection(invoice, through_date, statement_amount=statement)
        if not projection['manual_settlement']:
            credits_at_due = sum((credit.amount for credit in credit_sources[key]
                                  if credit.date <= due), ZERO)
            projection['movement_amount'] = max(ZERO, gross - credits_at_due)
        values = {'due_date': due, 'amount': amount, **{
            field: projection[field] for field in ('status', 'paid_at', 'manual_settlement')}}
        movement = None
        if projection['movement_amount'] is not None and projection['movement_amount'] > ZERO:
            movement = {'account_id': card.account_id, 'direction': BankMovement.Direction.DEBIT,
                        'kind': BankMovement.Kind.INVOICE, 'amount': projection['movement_amount'],
                        'effective_date': due, 'description': _('%(card_name)s invoice %(reference_month)s') % {
                            'card_name': card.name, 'reference_month': reference.strftime('%Y-%m')},
                        'transfer_id': None}
        invoices[key] = {'card': card, 'invoice': stored, 'values': values,
                         'movement_values': movement, 'statement_at_cutoff': statement,
                         'gross_amount': gross}
    return {'transaction_movements': movements, 'invoices': invoices,
            'retained_invoice_keys': set(invoices)}
