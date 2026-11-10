# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The short form of the transaction list (docs/apps/transactions.md#quick-add).

One choice gives the account or card. ``QuickTransactionForm`` turns it into
the fields of ``TransactionForm`` before that form validates, so a quick entry
follows exactly the rules of the full form.
"""
from django import forms
from django.db.models import Q
from django.utils.translation import gettext_lazy as _

from banking.models import BankAccount, CreditCard, DebitCard
from core import clock
from core.widgets import SelectWithMetadata
from transactions.forms import TransactionForm
from transactions.models import Transaction

CHANNELS = {'account': ('ACCOUNT', 'bank_account'), 'debit': ('DEBIT_CARD', 'debit_card'),
            'credit': ('CREDIT_CARD', 'credit_card')}
QUICK_FIELDS = ('transaction_type', 'title', 'amount', 'date', 'category', 'instrument')
INSTRUMENT_ERROR_FIELDS = ('instrument', 'payment_channel', 'bank_account', 'debit_card', 'credit_card')


def split_instrument(value):
    """Return ``(channel, field name, pk)`` of a choice such as ``credit:4``, or None."""
    kind, _sep, pk = str(value or '').partition(':')
    if kind not in CHANNELS or not pk.isdecimal():
        return None
    channel, field = CHANNELS[kind]
    return channel, field, int(pk)


def full_form_values(data):
    """Return the initial values of the full form for the posted quick fields."""
    initial = {name: data.get(name) for name in ('transaction_type', 'title', 'amount', 'date', 'category') if data.get(name)}
    parts = split_instrument(data.get('instrument'))
    if parts:
        channel, field, pk = parts
        initial.update({'payment_channel': channel, field: pk})
    return initial


def _last_instrument(user):
    item = Transaction.objects.filter(user=user).order_by('-created_at', '-pk').values(
        'bank_account_id', 'debit_card_id', 'credit_card_id').first()
    for kind, field in (('account', 'bank_account_id'), ('debit', 'debit_card_id'), ('credit', 'credit_card_id')):
        if item and item[field]:
            return f'{kind}:{item[field]}'
    return ''


def quick_initial(user, instrument=None):
    return {'transaction_type': 'EXPENSE', 'date': clock.today(),
            'instrument': _last_instrument(user) if instrument is None else instrument}


class QuickTransactionForm(TransactionForm):
    # Parsed before validation; the scoped account and card fields validate the record.
    instrument = forms.CharField(label=_('Account or card'), required=False)

    def __init__(self, data=None, *args, user=None, **kwargs):
        # A full form reached after a refused entry posts its own payment fields.
        if data is not None and 'instrument' in data:
            data = data.copy()
            parts = split_instrument(data.get('instrument'))
            if parts:
                channel, field, pk = parts
                data['payment_channel'] = channel
                data[field] = str(pk)
        kwargs.setdefault('auto_id', 'quick_%s')
        super().__init__(data, *args, user=user, **kwargs)
        self._set_instruments(user)

    def _set_instruments(self, user):
        choices, income = [('', _('Select'))], {}
        for account in BankAccount.objects.filter(user=user).select_related('bank').order_by('bank__name', 'name'):
            value = f'account:{account.pk}'
            choices.append((value, f'{account.name} · {account.bank.name} ({account.currency})'))
            income[value] = {'data-income': 'true'}
        for model, kind, in ((DebitCard, 'debit'), (CreditCard, 'credit')):
            for card in model.objects.filter(Q(user=user), Q(account__user=user)).select_related('account').order_by('name'):
                choices.append((f'{kind}:{card.pk}', f'{card.name} ({card.account.currency})'))
        field = self.fields['instrument']
        attrs = {'class': 'entry-input', 'data-quick-instrument': ''}
        if self.instrument_errors:
            attrs['aria-invalid'] = 'true'
        widget = SelectWithMetadata(attrs=attrs)
        widget.choice_data = income
        widget.choices = choices
        field.widget = widget

    @property
    def instrument_errors(self):
        if not self.is_bound:
            return []
        return [error for name in INSTRUMENT_ERROR_FIELDS for error in self.errors.get(name, [])]

    @property
    def other_errors(self):
        if not self.is_bound:
            return []
        hidden = set(QUICK_FIELDS) | set(INSTRUMENT_ERROR_FIELDS)
        return [*self.non_field_errors(), *(error for name, items in self.errors.items()
                                            if name not in hidden and name != '__all__' for error in items)]
