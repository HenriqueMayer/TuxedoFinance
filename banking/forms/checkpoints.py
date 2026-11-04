# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Balance check input (2.0.0 plan, R8).

The account comes from the URL, never from the form. The form has no
``account``, ``user`` or ``adjustment`` field, so posted values for them are
ignored.
"""

from django import forms
from django.utils.translation import gettext_lazy as _
from banking.models import BalanceCheckpoint
from .base import OwnedModelForm


class CheckpointForm(OwnedModelForm):
    class Meta:
        model = BalanceCheckpoint
        fields = ('date', 'statement_balance', 'note')
        widgets = {
            # No minimum: an overdraft balance is negative.
            'statement_balance': forms.NumberInput(attrs={'step': '0.01', 'data-money-input': ''}),
            'note': forms.TextInput(),
        }
        labels = {
            'date': _('Check date'),
            'statement_balance': _('Statement balance'),
            'note': _('Note'),
        }
        help_texts = {
            'statement_balance': _('Balance in the bank at the end of this day, as the bank statement or app shows it.'),
        }

    def __init__(self, *args, account=None, **kwargs):
        super().__init__(*args, **kwargs)
        if account is not None:
            self.instance.account = account
        if self.instance.pk and self.instance.adjustment_id:
            # The adjustment was confirmed for this date and balance.
            for name in ('date', 'statement_balance'):
                field = self.fields[name]
                field.disabled = True
                field.help_text = _('Remove the adjustment to change the date or the statement balance.')
