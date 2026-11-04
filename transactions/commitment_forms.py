# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Forms of the monthly schedule of a recurring source (R4, package 3.2).

The forms only parse and check the format of the input. The services of
``transactions.commitments`` check the schedule rules; the views put their
errors on these fields (keys ``month``, ``amount`` and ``date``).

- Month fields use ``<input type="month">`` with ``core.dates.parse_month``.
  An invalid bound value changes the field to a text input, so the entered
  text stays available for correction.
- Amounts are native decimal inputs. They do not use the cents entry of
  ``data-money-input``.
- Dates use the shared preferred-date calendar (``configure_date_fields``).
"""
from decimal import Decimal

from django import forms
from django.utils.translation import gettext_lazy as _

from core.dates import configure_date_fields, parse_month


MONTH_ATTRS = {'type': 'month', 'min': '1901-01', 'max': '9988-12'}


def month_field(label, **options):
    return forms.CharField(label=label, widget=forms.TextInput(attrs=dict(MONTH_ATTRS)), **options)


def amount_field(label):
    return forms.DecimalField(
        label=label, max_digits=16, decimal_places=2, min_value=Decimal('0.01'),
        widget=forms.NumberInput(attrs={'step': '0.01', 'min': '0.01', 'inputmode': 'decimal'}))


def keep_invalid_text(form):
    """Show invalid bound month and amount values as text, so the user can correct them."""
    if not form.is_bound:
        return
    for name, field in form.fields.items():
        if not form.errors.get(name):
            continue
        widget = field.widget
        if getattr(widget, 'input_type', '') in ('month', 'number'):
            # Native month and number widgets drop text that they cannot parse.
            attrs = {key: value for key, value in widget.attrs.items() if key not in ('step', 'min', 'max')}
            field.widget = forms.TextInput(attrs=attrs)


class AmountChangeForm(forms.Form):
    """Change amount from month: the month of the change and the new amount."""

    month = month_field(_('From month'))
    amount = amount_field(_('New amount'))

    def clean_month(self):
        return parse_month(self.cleaned_data['month'])

    def full_clean(self):
        super().full_clean()
        keep_invalid_text(self)


class OccurrenceForm(forms.Form):
    """Adjust or confirm the occurrence of one month: its amount and its date.

    A credit-card source has no date field: its statement and due date do
    not move.
    """

    amount = amount_field(_('Amount'))
    date = forms.DateField(label=_('Date'))

    def __init__(self, *args, user=None, card=False, date_label=None, **kwargs):
        super().__init__(*args, **kwargs)
        if card:
            del self.fields['date']
        else:
            if date_label:
                self.fields['date'].label = date_label
            configure_date_fields(self, user)

    def full_clean(self):
        super().full_clean()
        keep_invalid_text(self)
