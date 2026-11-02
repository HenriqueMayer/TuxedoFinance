# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Dated net worth from actual balances, local prices and incurred card debt."""
from calendar import monthrange
from datetime import date
from decimal import Decimal

from django import forms
from django.contrib.auth.decorators import login_required
from django.shortcuts import render
from django.utils.translation import gettext as _

from banking.services import MissingExchangeRate, account_balances
from core import clock
from dashboard.services import _reader
from investments.positions import get_portfolio_valuation
from queries.reader import FinanceReader

ZERO = Decimal('0.00')


def _month(value, offset):
    year, month = divmod(value.year * 12 + value.month - 1 + offset, 12)
    return date(year, month + 1, 1)


def card_debt(user, as_of, *, reader=None):
    """Return the incurred, unpaid card debt on ``as_of``: one row for each card statement.

    A purchase in installments is debt for its full unpaid amount, including
    future installments; a future recurrence is not debt yet. Confirmed
    payments reduce their invoice. A negative row is a card credit. The rows
    come from ``FinanceReader.card_debt`` (docs/apps/queries.md#methods); each
    row has the owned ``card`` and ``invoice`` instances of the reader, or
    None for a statement without a stored invoice.
    """
    reader = _reader(user, reader=reader)
    return _debt_rows(reader, reader.card_debt(as_of))


def _debt_rows(reader, debt):
    """Return the rows of the ``card_debt`` read ``debt`` as dicts with the reader's card and invoice instances."""
    cards = reader.sources.credit_cards
    invoices = {invoice.pk: invoice for invoice in reader.sources.invoices}
    return [
        {'card': cards[row.card_id], 'invoice': None if row.invoice_id is None else invoices[row.invoice_id],
         'reference_month': row.reference_month, 'amount': row.amount.amount, 'currency': row.amount.currency}
        for row in debt.rows
    ]


def wealth_snapshot(user, as_of, *, conversion=None, reader=None):
    reader = _reader(user, reader=reader, conversion=conversion)
    conversion = reader.conversion
    missing = set()
    bank_total = ZERO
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
    # One card-debt read gives the rows and the totals.
    debt = reader.card_debt(as_of)
    missing.update(debt.completeness.missing_currencies)
    debts = _debt_rows(reader, debt)
    for row in debts:
        # The row value for display; the totals come from the read.
        try:
            row['base_value'] = conversion.convert(row['amount'], row['currency'], as_of=as_of)
        except MissingExchangeRate:
            row['base_value'] = None
    debt_total, credits_total = debt.debt_total.amount, debt.credit_total.amount
    complete = not missing and valuation['complete'] and not unknown_banks and not valuation['unknown_baselines']
    assets = bank_total + valuation['total'] + credits_total
    return {'as_of': as_of, 'currency': reader.base_currency, 'banks': bank_rows, 'bank_total': bank_total,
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
    from transactions.services import read_ledger_state, sync_user_ledger
    # A page load only reads the ledger state and never synchronizes (R3
    # step B). Other methods keep the full synchronization.
    if request.method in ('GET', 'HEAD'):
        read_ledger_state(request.user)
    else:
        sync_user_ledger(request.user)
    today = clock.today()
    default = _month(today.replace(day=1), -11)
    form = WealthRangeForm(request.GET or None, initial={'start_month': default})
    start = form.cleaned_data['start_month'] if form.is_bound and form.is_valid() else default
    reader = FinanceReader(request.user)
    series = []
    current = start
    while current <= today:
        cutoff = min(today, current.replace(day=monthrange(current.year, current.month)[1]))
        series.append(wealth_snapshot(request.user, cutoff, reader=reader))
        current = _month(current, 1)
    return render(request, 'dashboard/wealth.html', {'form': form, 'series': series, 'snapshot': series[-1]})
