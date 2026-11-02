# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Dated net worth from actual balances, local prices and incurred card debt."""
from calendar import monthrange
from collections import defaultdict
from datetime import date
from decimal import Decimal

from django import forms
from django.contrib.auth.decorators import login_required
from django.shortcuts import render
from django.utils.translation import gettext as _

from banking.models import CardInvoice, CardInvoiceCredit, LoyaltyEntry
from banking.services import ConversionContext, MissingExchangeRate, account_balances
from core import clock
from investments.positions import get_portfolio_valuation
from transactions import schedule
from transactions.models import Transaction

ZERO = Decimal('0.00')


def _month(value, offset):
    year, month = divmod(value.year * 12 + value.month - 1 + offset, 12)
    return date(year, month + 1, 1)


def card_debt(user, as_of):
    """Recognize a purchase's full unpaid amount, including future installments.

    Future recurrence templates are not existing debts. Confirmed payments are
    applied to their invoice; a credit after source correction stays visible.
    """
    amounts = defaultdict(lambda: ZERO)
    cards = {}
    items = Transaction.objects.filter(user=user, payment_channel='CREDIT_CARD', date__lte=as_of).select_related('credit_card__account__bank')
    for item in items:
        source = item.schedule_source()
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
        # One expansion gives the amount of each statement month of the
        # offsets. The loop below still visits every offset: an offset without
        # an amount (an installment before installment_start, or one that
        # rounds down to 0.00) adds 0.00 to its statement. The statement keys
        # and their order therefore stay as before the engine, also for a
        # statement that has only a payment.
        statements = {
            occurrence.reference_month: occurrence.amount
            for occurrence in schedule.expand((source,), schedule.Window.months(billed, _month(billed, offsets[-1])))
        }
        for offset in offsets:
            reference = _month(billed, offset)
            # A fixed occurrence is debt from its event date: the source day in
            # the month ``offset`` months after the purchase month.
            # Occurrence.economic_date has this date, except for a legacy fixed
            # row with installments, where it has the source date.
            if item.is_fixed and schedule.day_in_month(schedule.month_index(start) + offset, start.day) > as_of:
                continue
            amounts[(item.credit_card_id, reference)] += statements.get(reference, ZERO)
    # A points purchase has one date. CreditCard.statement_month applies the
    # calendar rule of the engine (banking.card_calendar). An engine source
    # (loyalty_purchase_source) would add no statement for a zero cash amount;
    # this loop adds 0.00 to it, as before.
    for entry in LoyaltyEntry.objects.filter(user=user, funding_credit_card__isnull=False, kind='PURCHASE', date__lte=as_of).select_related('funding_credit_card__account__bank'):
        card = entry.funding_credit_card
        cards[card.pk] = card
        amounts[(card.pk, card.statement_month(entry.date))] += entry.cash_amount
    for credit in CardInvoiceCredit.objects.filter(user=user, date__lte=as_of).select_related('card__account__bank'):
        cards[credit.card_id] = credit.card
        amounts[(credit.card_id, credit.reference_month)] -= credit.amount
    invoices = list(CardInvoice.objects.filter(user=user).select_related('card__account__bank', 'settlement_movement').prefetch_related('payments'))
    indexed = {(invoice.card_id, invoice.reference_month): invoice for invoice in invoices}
    for invoice in invoices:
        cards[invoice.card_id] = invoice.card
        if invoice.manual_settlement and any(payment.date <= as_of for payment in invoice.payments.all()):
            amounts.setdefault((invoice.card_id, invoice.reference_month), ZERO)
        elif not invoice.manual_settlement and hasattr(invoice, 'settlement_movement') and invoice.settlement_movement.effective_date <= as_of:
            amounts.setdefault((invoice.card_id, invoice.reference_month), ZERO)
    rows = []
    for key, amount in amounts.items():
        card = cards[key[0]]
        invoice = indexed.get(key)
        due = card.due_date_for(key[1])
        manual = (invoice and invoice.manual_settlement) or bool(card.manual_settlement_from and due >= card.manual_settlement_from)
        if manual:
            paid = sum((payment.amount for payment in invoice.payments.all() if payment.date <= as_of), ZERO) if invoice else ZERO
        else:
            # The automatic ledger may already contain a debit before the
            # purchase date (an explicit current-bill override). Account for
            # its actual amount as card credit until the purchase is incurred.
            movement = getattr(invoice, 'settlement_movement', None) if invoice else None
            paid = movement.amount if movement and movement.effective_date <= as_of else (max(ZERO, amount) if invoice is None and due <= as_of else ZERO)
        debt = amount - paid
        if debt:
            rows.append({'card': card, 'invoice': invoice, 'reference_month': key[1], 'amount': debt, 'currency': card.account.currency})
    return rows


def wealth_snapshot(user, as_of, *, conversion=None):
    conversion = ConversionContext(user) if conversion is None else conversion.check_user(user)
    missing = set()
    bank_total = debt_total = credits_total = ZERO
    bank_rows = account_balances(user, as_of)
    unknown_banks = []
    for row in bank_rows:
        account = row['account']
        if account.opening_balance and account.opening_date is None:
            unknown_banks.append(account)
        try:
            row['base_value'] = conversion.convert(row['balance'], account.currency, as_of=as_of) if row['balance'] else ZERO
            bank_total += row['base_value']
        except MissingExchangeRate:
            row['base_value'] = None
            missing.add(account.currency)
    valuation = get_portfolio_valuation(user, as_of=as_of, historical=True, conversion=conversion)
    missing.update(valuation['missing_currencies'])
    debts = card_debt(user, as_of)
    for row in debts:
        try:
            row['base_value'] = conversion.convert(row['amount'], row['currency'], as_of=as_of)
            if row['amount'] > ZERO:
                debt_total += row['base_value']
            else:
                credits_total -= row['base_value']
        except MissingExchangeRate:
            row['base_value'] = None
            missing.add(row['currency'])
    complete = not missing and valuation['complete'] and not unknown_banks and not valuation['unknown_baselines']
    assets = bank_total + valuation['total'] + credits_total
    return {'as_of': as_of, 'currency': conversion.base_currency, 'banks': bank_rows, 'bank_total': bank_total,
            'portfolio': valuation, 'debts': debts, 'debt_total': debt_total, 'card_credits': credits_total,
            'assets_total': assets, 'net_worth': assets - debt_total, 'complete': complete,
            'missing_currencies': sorted(missing), 'unknown_banks': unknown_banks}


class WealthRangeForm(forms.Form):
    start_month = forms.DateField(label=_('Start month'), input_formats=['%Y-%m'], widget=forms.DateInput(format='%Y-%m', attrs={'type': 'month', 'class': 'planning-sheet-input'}))

    def clean_start_month(self):
        value = self.cleaned_data['start_month'].replace(day=1)
        today = clock.today()
        if value > today or value < _month(today.replace(day=1), -119):
            raise forms.ValidationError(_('Choose a start month within the last ten years.'))
        return value


@login_required
def wealth_view(request):
    from transactions.services import ensure_ledger_current, sync_user_ledger
    # Page loads synchronize at most once each financial day.
    if request.method in ('GET', 'HEAD'):
        ensure_ledger_current(request.user)
    else:
        sync_user_ledger(request.user)
    today = clock.today()
    default = _month(today.replace(day=1), -11)
    form = WealthRangeForm(request.GET or None, initial={'start_month': default})
    start = form.cleaned_data['start_month'] if form.is_bound and form.is_valid() else default
    conversion = ConversionContext(request.user)
    series = []
    current = start
    while current <= today:
        cutoff = min(today, current.replace(day=monthrange(current.year, current.month)[1]))
        series.append(wealth_snapshot(request.user, cutoff, conversion=conversion))
        current = _month(current, 1)
    return render(request, 'dashboard/wealth.html', {'form': form, 'series': series, 'snapshot': series[-1]})
