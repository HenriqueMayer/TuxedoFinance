# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Bounded, native-submit inputs for cash plans and the Next months what-ifs.

``CashPlanForm`` holds the shared fields and checks; the demo profile uses it
to build its saved cash plan. ``MonthsForm`` serves Next months and the saved
scenarios: the opening date is always today, so it has no date field, and
its default accounts are the accounts that take part in planning (D4-05).
"""

from datetime import date
from decimal import Decimal
from uuid import uuid4
from django import forms
from django.forms import formset_factory
from django.utils.translation import gettext_lazy as _
from django.utils.formats import date_format
from django.utils.text import capfirst

from banking.models import BankAccount
from core.dates import configure_date_fields
from planning.cash_engine import plan_months


class CashPlanForm(forms.Form):
    name = forms.CharField(label=_('Plan name'), max_length=120, required=False)
    cutoff = forms.DateField(
        label=_('Opening balance date'),
        widget=forms.DateInput(attrs={'type': 'date'}),
        help_text=_('The opening includes movements through this date. Only later movements enter the projection.'),
    )
    months = forms.IntegerField(label=_('Months'), min_value=1, max_value=12, initial=6)
    accounts = forms.MultipleChoiceField(
        label=_('Bank accounts'),
        required=False,
        widget=forms.SelectMultiple(attrs={'data-search-select': 'true'}),
        help_text=_(
            'All owned accounts are initially selected, including debts. Cash pots, investments and points are separate.'
        ),
    )

    def __init__(self, *args, user, snapshot, **kwargs):
        super().__init__(*args, **kwargs)
        accounts = list(BankAccount.objects.filter(user=user).select_related('bank'))
        choices = [(str(account.pk), str(account)) for account in accounts]
        current_ids = {account.pk for account in accounts}
        # A saved capture remains readable after a source is removed. These
        # signed, owner-bound historical IDs never authorize a new live read.
        choices += [
            (str(row['account_id']), f"{row['label']} · {row['currency']} · {_('Removed from current records')}")
            for row in snapshot['accounts']
            if row['account_id'] not in current_ids
        ]
        self.fields['accounts'].choices = choices
        self.target_fields = []
        # Field names keep the stable ISO month; labels follow the active language.
        for month_start in plan_months(snapshot):
            key = month_start.strftime('%Y-%m')
            name = 'target_' + key.replace('-', '_')
            self.fields[name] = forms.DecimalField(
                label=capfirst(date_format(month_start, 'F Y')),
                required=False,
                min_value=0,
                max_digits=14,
                decimal_places=2,
                widget=forms.NumberInput(attrs={'step': '0.01', 'inputmode': 'decimal'}),
            )
            self.target_fields.append((key, self[name]))
        configure_date_fields(self, user)

    def targets(self):
        return {
            month: format(self.cleaned_data[field.name], 'f') if self.cleaned_data[field.name] is not None else ''
            for month, field in self.target_fields
        }


class CashAdjustmentForm(forms.Form):
    id = forms.CharField(required=False, max_length=60, widget=forms.HiddenInput)
    label = forms.CharField(label=_('Description'), max_length=140)
    amount = forms.DecimalField(
        label=_('Amount'),
        min_value=0,
        max_digits=14,
        decimal_places=2,
        widget=forms.NumberInput(attrs={'step': '0.01'}),
    )
    date = forms.DateField(label=_('Date'), widget=forms.DateInput(attrs={'type': 'date'}))
    recurrence = forms.ChoiceField(
        label=_('Repeat'), choices=[('once', _('Once')), ('monthly', _('Every month'))], initial='once'
    )

    def __init__(self, *args, user=None, snapshot=None, **kwargs):
        super().__init__(*args, **kwargs)
        configure_date_fields(self, user)

    def entry(self):
        row = self.cleaned_data
        return dict(
            id=row.get('id') or uuid4().hex,
            label=row['label'],
            amount=format(row['amount'], 'f'),
            date=row['date'].isoformat(),
            recurrence=row['recurrence'],
        )

    def has_changed(self):
        # Identity and the default recurrence do not turn an empty spare row
        # into a financial assumption, including after native add-row submits.
        if self.is_bound and not any(
            self.data.get(self.add_prefix(name))
            for name in ('label', 'amount', 'date', 'advance_amount', 'advance_date', 'replace_source_keys')
        ):
            return False
        return super().has_changed()


class CashIncomeForm(CashAdjustmentForm):
    amount = forms.DecimalField(
        label=_('Total net income'),
        min_value=0,
        max_digits=14,
        decimal_places=2,
        widget=forms.NumberInput(attrs={'step': '0.01'}),
        help_text=_('Enter the net amount for the whole month. An advance is part of this total.'),
    )
    advance_amount = forms.DecimalField(
        label=_('Advance amount (optional)'),
        required=False,
        min_value=Decimal('0.01'),
        max_digits=14,
        decimal_places=2,
        widget=forms.NumberInput(attrs={'step': '0.01'}),
    )
    advance_date = forms.DateField(
        label=_('Advance date'), required=False, widget=forms.DateInput(attrs={'type': 'date'})
    )
    replace_source_keys = forms.MultipleChoiceField(
        label=_('Recorded income to replace'),
        required=False,
        widget=forms.SelectMultiple,
        help_text=_('Only explicitly selected sources are replaced. Leave empty to add this income.'),
    )

    def __init__(self, *args, snapshot, **kwargs):
        self.snapshot = snapshot
        super().__init__(*args, snapshot=snapshot, **kwargs)
        self.fields['replace_source_keys'].choices = [
            (
                row['source_key'],
                f"{row['label']} · {row['date'] or row['month']} · {row['currency']} {row['native_amount']}",
            )
            for row in snapshot['events']
            if row['cash_class'] == 'income'
        ]
        self.fields['replace_source_keys'].widget.attrs['data-search-select'] = 'true'

    def clean(self):
        values = super().clean()
        advance, day, total, payday = (values.get(key) for key in ('advance_amount', 'advance_date', 'amount', 'date'))
        if advance is not None:
            if day is None:
                self.add_error('advance_date', _('Enter the date of this advance.'))
            if total is not None and advance > total:
                self.add_error('advance_amount', _('The advance cannot exceed the total net income.'))
            if day and payday and (day.year, day.month) != (payday.year, payday.month):
                self.add_error('advance_date', _('The advance and remaining income must be in the same month.'))
            elif day and payday and day > payday:
                self.add_error('advance_date', _('The advance must not be later than the remaining payment.'))
        elif day:
            self.add_error('advance_amount', _('Enter the amount of this advance.'))
        return values

    def entries(self):
        row = self.entry()
        row['replace_source_keys'] = self.cleaned_data['replace_source_keys']
        advance = self.cleaned_data.get('advance_amount')
        if advance is None:
            return [row]
        remainder = {
            **row,
            'id': row['id'] + ':remainder',
            'label': row['label'] + ' · ' + str(_('Remainder')),
            'amount': format(self.cleaned_data['amount'] - advance, 'f'),
        }
        if (
            row['recurrence'] == 'once'
            and self.cleaned_data['advance_date']
            <= date.fromisoformat(self.snapshot['cutoff'])
            < self.cleaned_data['date']
        ):
            # The past installment is outside the captured period. Keep the
            # user's whole-income assumption, but never receive it twice.
            return [remainder]
        return [
            {
                **row,
                'id': row['id'] + ':advance',
                'label': row['label'] + ' · ' + str(_('Advance')),
                'amount': format(advance, 'f'),
                'date': self.cleaned_data['advance_date'].isoformat(),
            },
            {**remainder, 'replace_source_keys': []},
        ]


class MonthsScopeForm(forms.Form):
    """The period of a Next months capture: months and accounts, read before the capture."""

    months = forms.IntegerField(label=_('Months'), min_value=1, max_value=12, initial=6)
    accounts = forms.MultipleChoiceField(label=_('Bank accounts'), required=False)

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['accounts'].choices = [
            (str(pk), str(pk)) for pk in BankAccount.objects.filter(user=user).values_list('pk', flat=True)]

    def scope(self):
        """Return ``(months, account_ids)`` of a valid form."""
        return self.cleaned_data['months'], sorted(int(pk) for pk in self.cleaned_data['accounts'])


class MonthsForm(CashPlanForm):
    """What-if inputs of Next months on a live or saved snapshot.

    The fields are those of ``CashPlanForm`` without the opening date. The
    ``target_YYYY_MM`` fields replace the monthly spending of a month.
    """

    def __init__(self, *args, user, snapshot, **kwargs):
        super().__init__(*args, user=user, snapshot=snapshot, **kwargs)
        del self.fields['cutoff']
        self.fields['name'].label = _('Scenario name')
        self.fields['accounts'].help_text = _(
            'The accounts that take part in planning are selected first. Cash pots, investments and points are '
            'separate.')
        outside = set(BankAccount.objects.filter(user=user, planning_enabled=False).values_list('pk', flat=True))
        self.fields['accounts'].choices = [
            (value, f"{label} · {_('Not in planning')}" if value.isdecimal() and int(value) in outside else label)
            for value, label in self.fields['accounts'].choices]


CashIncomeFormSet = formset_factory(
    CashIncomeForm, extra=1, can_delete=True, max_num=20, validate_max=True, absolute_max=21
)
CashAdjustmentFormSet = formset_factory(
    CashAdjustmentForm, extra=1, can_delete=True, max_num=20, validate_max=True, absolute_max=21
)
