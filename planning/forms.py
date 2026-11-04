# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
from collections import Counter
from decimal import Decimal

from django import forms
from django.core.exceptions import ValidationError
from django.db.models import Q
from django.utils.translation import gettext_lazy as _

from categories.models import Category
from core import clock
from core.dates import configure_date_fields, parse_month
from investments.appearance import icon_identity, position_appearance_map
from core.widgets import SegmentedChoice
from planning.models import CURRENCY_CHOICES, CategoryBudget, FinancialGoal, GoalAllocation, SignalSettings
from planning.plan_settings import FORWARD, MONTH
from planning.services import goal_sources, validate_allocation
from queries.availability import reserved_by_source

INPUT_CLASSES = (
    'w-full rounded-xl border border-forest/20 bg-white px-4 py-3 text-sm text-forest '
    'placeholder:text-forest/40 focus:border-caramel focus:outline-hidden focus:ring-2 focus:ring-caramel/30 '
    'dark:border-cream/20 dark:bg-night dark:text-cream dark:placeholder:text-night-muted'
)
CHECKBOX_CLASSES = 'h-5 w-5 rounded-md border-forest/20 accent-caramel focus:outline-hidden focus:ring-2 focus:ring-caramel/30'


def style_fields(form):
    for name, field in form.fields.items():
        field.widget.attrs['class'] = CHECKBOX_CLASSES if isinstance(field.widget, forms.CheckboxInput) else INPUT_CLASSES
        if isinstance(field, forms.DecimalField):
            field.widget = forms.TextInput(attrs={**field.widget.attrs, 'inputmode': 'decimal'})
        if form.is_bound and form.errors.get(name):
            field.widget.attrs['aria-invalid'] = 'true'
            if getattr(field.widget, 'input_type', None) == 'month':
                # Native month widgets drop invalid bound text instead of allowing recovery.
                field.widget = forms.TextInput(attrs={key: value for key, value in field.widget.attrs.items() if key != 'type'})


def reservation_source_choices(user, sources, *, instance=None):
    """Present the same remaining capacity used by reservation validation.

    Editing keeps the saved reservation available to itself; manual account
    reserves are the same money, rather than another claim to subtract here.
    """
    reserves = reserved_by_source(user)
    # Start with the selected source, not a potentially long institution name.
    # Guided pots often repeat product/asset names; codes disambiguate collisions.
    labels = {}
    for key, source in sources.items():
        if source['account']:
            account = source['account']
            labels[key] = f'{account.name} · {account.bank.name}'
        else:
            product, asset = source['product'], source['asset']
            name = asset.name if product.name == asset.name else f'{asset.name} · {product.name}'
            labels[key] = f'{name} · {product.bank.name}'
    counts = Counter((labels[key], source['currency']) for key, source in sources.items())
    appearances = position_appearance_map(user)
    choices = [('', _('Select a cash source'))]
    for key, source in sources.items():
        named = (reserves['accounts'].get(source['account'].pk, Decimal('0'))
                 if source['account'] else reserves['cash_pots'].get(
                     (source['product'].pk, source['asset'].pk), Decimal('0')))
        if instance and instance.pk and instance.source_key == key and not instance.goal.is_archived:
            named -= instance.amount
        available = max(Decimal('0'), source['balance'] - named)
        label = labels[key]
        if source['asset'] and counts[(label, source['currency'])] > 1:
            label += f" ({source['asset'].code})"
        if source['product']:
            # Identity belongs to this position, after textual disambiguation;
            # bank accounts keep their institution identity and source values.
            pair = (source['product'].pk, source['asset'].pk)
            label = f"{icon_identity(appearances.get(pair))['emoji']} {label}"
        choices.append((key, f"{label} · {source['currency']} {available:.2f}"))
    return choices


class MonthForm(forms.Form):
    month = forms.CharField(label=_('Month'), widget=forms.TextInput(attrs={'type': 'month', 'min': '1901-01', 'max': '9988-12'}))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.initial.setdefault('month', clock.today().strftime('%Y-%m'))
        style_fields(self)

    def clean_month(self):
        return parse_month(self.cleaned_data['month'])


class CategoryBudgetForm(forms.ModelForm):
    month = forms.CharField(label=_('Month'), widget=forms.TextInput(attrs={'type': 'month', 'min': '1901-01', 'max': '9988-12'}))

    class Meta:
        model = CategoryBudget
        fields = ['month', 'category', 'currency', 'amount']
        labels = {'category': _('Category'), 'currency': _('Currency')}
        help_texts = {'category': _('Includes subcategories. Overlapping budgets in the same month and currency are not allowed.')}

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.instance.user = user
        self.fields['category'].queryset = Category.objects.filter(user=user).filter(Q(transaction_type='EXPENSE') | Q(transaction_type__isnull=True) | Q(transaction_type='')).select_related('parent_category')
        self.fields['category'].empty_label = _('Select a category')
        # A row of one month (every row that migration 0003 converted) stays
        # a row of one month when an edit changes its month.
        self._single_month = bool(self.instance.pk and self.instance.end_month == self.instance.month)
        if self.instance.pk:
            self.initial['month'] = self.instance.month.strftime('%Y-%m')
        else:
            self.initial.setdefault('month', clock.today().strftime('%Y-%m'))
        style_fields(self)

    def clean_month(self):
        return parse_month(self.cleaned_data['month'])

    def clean(self):
        cleaned = super().clean()
        month = cleaned.get('month')
        if self._single_month and month:
            # construct_instance does not set end_month, which is not a field.
            self.instance.end_month = month
        return cleaned

    def _update_errors(self, errors):
        # This form has no end_month field; show a range error on the month.
        error_dict = getattr(errors, 'error_dict', None)
        if error_dict and 'end_month' in error_dict:
            error_dict.setdefault('month', []).extend(error_dict.pop('end_month'))
        super()._update_errors(errors)


class FinancialGoalForm(forms.ModelForm):
    class Meta:
        model = FinancialGoal
        fields = ['name', 'target_amount', 'currency', 'target_date', 'monthly_contribution']
        labels = {'target_amount': _('Goal amount'), 'monthly_contribution': _('Planned per month')}
        help_texts = {
            'target_date': _('Optional deadline. Progress comes only from balances explicitly reserved for this goal.'),
            'monthly_contribution': _('Optional. The amount that you plan to reserve for this goal every month. '
                                      'It never moves money.'),
        }

    def __init__(self, *args, user, style=True, **kwargs):
        super().__init__(*args, **kwargs)
        self.instance.user = user
        configure_date_fields(self, user)
        if style:
            style_fields(self)


class GoalCreationForm(FinancialGoalForm):
    reserve_now = forms.BooleanField(required=False, label=_('Reserve a balance now'))
    source = forms.ChoiceField(required=False, label=_('Cash source'), choices=[],
        widget=forms.Select(attrs={'data-search-select': '', 'data-search-id': 'goal-source-search'}))
    reserved_amount = forms.DecimalField(required=False, label=_('Reserved amount'),
        max_digits=16, decimal_places=2, min_value=Decimal('0.01'),
        help_text=_('Amount in the source currency. This names part of the existing balance; it does not transfer money.'))

    def __init__(self, *args, user, **kwargs):
        # Inactive controls are ignored by the server too, including native
        # submissions where a user unchecks a previously completed reservation.
        submitted = args[0] if args else kwargs.get('data')
        if submitted is not None and not submitted.get('reserve_now'):
            data = submitted.copy()
            data['source'] = data['reserved_amount'] = ''
            if args:
                args = (data, *args[1:])
            else:
                kwargs['data'] = data
        super().__init__(*args, user=user, style=False, **kwargs)
        self.sources = goal_sources(user)
        self.fields['source'].choices = reservation_source_choices(user, self.sources)
        self.allocation = None
        style_fields(self)

    @property
    def goal_fields(self):
        return [self[name] for name in self._meta.fields]

    def clean(self):
        cleaned = super().clean()
        if not cleaned.get('reserve_now'):
            return cleaned
        for name in ('source', 'reserved_amount'):
            if not cleaned.get(name) and name not in self.errors:
                self.add_error(name, _('This field is required.'))
        source = self.sources.get(cleaned.get('source'))
        if source and cleaned.get('reserved_amount') is not None:
            allocation = GoalAllocation(user=self.instance.user, goal=self.instance,
                bank_account=source['account'], product=source['product'], asset=source['asset'], amount=cleaned['reserved_amount'])
            try:
                allocation.full_clean(exclude=['goal'])
                validate_allocation(allocation, sources=self.sources)
            except ValidationError as error:
                self.add_error('reserved_amount', '\n'.join(error.messages))
            else:
                self.allocation = allocation
        return cleaned


class GoalAllocationForm(forms.Form):
    source = forms.ChoiceField(label=_('Cash source'), choices=[], widget=forms.Select(attrs={'data-search-select': '', 'data-search-id': 'source-search'}))
    amount = forms.DecimalField(label=_('Reserved amount'), max_digits=16, decimal_places=2, min_value=Decimal('0.01'), help_text=_('Amount in the source currency. This names part of the existing balance; it does not transfer money.'))

    def __init__(self, *args, user, goal, instance=None, **kwargs):
        self.instance = instance or GoalAllocation(user=user, goal=goal)
        self.user = user
        self.goal = goal
        self.sources = goal_sources(user)
        super().__init__(*args, **kwargs)
        self.fields['source'].choices = reservation_source_choices(user, self.sources, instance=self.instance)
        if self.instance.pk and self.instance.source_key not in self.sources:
            # An existing reservation stays editable when its pot no longer
            # appears in the current ledger; server validation still rejects funding it.
            self.fields['source'].choices = [*self.fields['source'].choices, (self.instance.source_key, self.instance.source_label)]
        if self.instance.pk:
            self.initial.update(source=self.instance.source_key, amount=self.instance.amount)
        style_fields(self)

    def clean(self):
        cleaned = super().clean()
        source = self.sources.get(cleaned.get('source'))
        if source and cleaned.get('amount') is not None:
            self.instance.user = self.user
            self.instance.goal = self.goal
            self.instance.bank_account = source['account']
            self.instance.product = source['product']
            self.instance.asset = source['asset']
            self.instance.amount = cleaned['amount']
            try:
                self.instance.full_clean()
                validate_allocation(self.instance, sources=self.sources)
            except ValidationError as error:
                self.add_error(None, '\n'.join(error.messages))
        elif cleaned.get('source'):
            self.add_error('source', _('This cash source is unavailable.'))
        return cleaned


class SignalSettingsForm(forms.ModelForm):
    class Meta:
        model = SignalSettings
        # goalbehind_enabled belongs to the Plan attention settings (package
        # 4.3); this old form must not clear it on save.
        exclude = ['user', 'goalbehind_enabled']
        help_texts = {
            'duplicates_enabled': _('Same amount, description, currency and payment instrument. Always requires your review.'),
            'subscriptionincrease_enabled': _('Compares two recorded expenses 20–45 days apart; a recurring template has no past price history.'),
            'futurecashshortage_enabled': _('Uses recorded future bank movements and unpaid confirmed-mode invoices. Unrecorded income and cash-pot withdrawals are not assumed.'),
        }

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.instance.user = user
        style_fields(self)

    @property
    def review_groups(self):
        # A disabled rule retains its threshold for the next review. These
        # settings are not conditional financial inputs and must still submit.
        return [
            {'enabled': self['duplicates_enabled'], 'threshold': self['duplicate_days']},
            {'enabled': self['subscriptionincrease_enabled'], 'threshold': self['subscription_increase_percent']},
            {'enabled': self['futurecashshortage_enabled'], 'threshold': self['forecast_days']},
            {'enabled': self['budgetoverspend_enabled'], 'threshold': None},
        ]


# --- Plan area: Edit plan and attention settings (package 4.3a) ----------

SCOPE_CHOICES = [(FORWARD, _('From this month on')), (MONTH, _('Only this month'))]


def _scope_field(label, help_text):
    return forms.ChoiceField(label=label, choices=SCOPE_CHOICES, initial=FORWARD, help_text=help_text,
                             widget=SegmentedChoice(attrs={'class': 'entry-segment-options'}))


def _amount_field(label, **options):
    return forms.DecimalField(label=label, required=False, max_digits=16, decimal_places=2,
                              min_value=Decimal('0.01'), **options)


class EditPlanForm(forms.Form):
    """The month, the spending target and the two scopes of one Edit plan save (decisions D4-03, D4-19).

    An empty target amount removes the target with the selected scope. The
    month is a hidden machine value (``YYYY-MM``); the page heading names it.
    """

    month = forms.CharField(widget=forms.HiddenInput)
    target_amount = _amount_field(
        _('Spending target'),
        help_text=_('The monthly spending that you plan: card invoices paid in the month plus spending paid '
                    'without a card. Leave it empty to plan without a target.'))
    target_currency = forms.ChoiceField(label=_('Target currency'), choices=CURRENCY_CHOICES)
    target_scope = _scope_field(
        _('Apply the target'),
        _('"From this month on" replaces the target of this month and of the later months. "Only this month" '
          'keeps the other months unchanged.'))
    limit_scope = _scope_field(
        _('Apply limit changes'),
        _('"From this month on" replaces the limits of this month and of the later months. "Only this month" '
          'keeps the other months unchanged.'))

    def __init__(self, *args, base_currency='BRL', **kwargs):
        super().__init__(*args, **kwargs)
        self.initial.setdefault('target_currency', base_currency)
        style_fields(self)
        for name in ('target_scope', 'limit_scope'):
            self.fields[name].widget.attrs['class'] = 'entry-segment-options'

    def clean_month(self):
        return parse_month(self.cleaned_data['month'])


class LimitForm(forms.Form):
    """One category limit row of Edit plan. A saved row keeps its category and currency."""

    category = forms.ModelChoiceField(label=_('Category'), queryset=Category.objects.none(), required=False,
                                      empty_label=_('Select a category'))
    currency = forms.ChoiceField(label=_('Currency'), choices=CURRENCY_CHOICES, required=False)
    amount = _amount_field(_('Monthly limit'))
    remove = forms.BooleanField(label=_('Remove this limit'), required=False)
    # The version key of the saved limit that the page showed in this row
    # (``limit_key``). The server compares it with the current limits before
    # it uses a row: see ``BaseLimitFormSet.stale``.
    key = forms.CharField(required=False, widget=forms.HiddenInput)

    def __init__(self, *args, user, base_currency='BRL', **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['category'].queryset = Category.objects.filter(user=user).filter(
            Q(transaction_type='EXPENSE') | Q(transaction_type__isnull=True) | Q(transaction_type='')
        ).select_related('parent_category')
        self.saved = bool(self.initial.get('category'))
        if self.saved:
            # A saved limit keeps its key; Remove plus a new row changes it.
            self.fields['category'].disabled = True
            self.fields['currency'].disabled = True
        else:
            self.fields['currency'].initial = base_currency
            del self.fields['remove']
        style_fields(self)
        # Each row has its own stable search input (forms contract).
        self.fields['category'].widget.attrs['data-search-id'] = f'{self.prefix}-category-search'

    def clean(self):
        cleaned = super().clean()
        category, amount = cleaned.get('category'), cleaned.get('amount')
        if self.saved:
            if not cleaned.get('remove') and amount is None and 'amount' not in self.errors:
                self.add_error('amount', _('Enter a limit or select "Remove this limit".'))
            return cleaned
        if category is None and amount is None:
            return cleaned
        if category is None and 'category' not in self.errors:
            self.add_error('category', _('Select a category for this limit.'))
        if amount is None and 'amount' not in self.errors:
            self.add_error('amount', _('Enter a monthly limit.'))
        if not cleaned.get('currency') and 'currency' not in self.errors:
            self.add_error('currency', _('This field is required.'))
        return cleaned

    @property
    def change(self):
        """Return ``(category, currency, amount or None)`` when this row changes a limit, else None."""
        if not hasattr(self, 'cleaned_data'):
            return None
        data = self.cleaned_data
        category, currency, amount = data.get('category'), data.get('currency'), data.get('amount')
        if category is None:
            return None
        if self.saved:
            if data.get('remove'):
                return category, currency, None
            if amount == self.initial.get('amount'):
                return None
        return category, currency, amount


def limit_key(category, currency, amount):
    """Return the version key of one saved limit row: category id, currency and amount."""
    return f'{category.pk}:{currency}:{amount}'


class BaseLimitFormSet(forms.BaseFormSet):
    """The limit rows of Edit plan. Saved rows match ``initial`` by position.

    A saved row posts no category or currency (disabled fields), so the
    server takes them from ``initial[i]``. Each row also posts the version
    key that the page showed. When the limits changed after the page was
    rendered (another tab or device), the keys differ and ``stale`` is true:
    the view then refuses the save, because the posted amounts would apply
    to other categories.
    """

    def __init__(self, *args, user, base_currency='BRL', **kwargs):
        self.user, self.base_currency = user, base_currency
        super().__init__(*args, **kwargs)
        for row in self.initial or ():
            row.setdefault('key', limit_key(row['category'], row['currency'], row['amount']))

    @property
    def stale(self):
        """Return True when the posted row keys differ from the keys of the current saved limits."""
        if not self.is_bound or not self.management_form.is_valid():
            return False
        expected = [row['key'] for row in self.initial or ()]
        posted = [self.data.get(f'{self.add_prefix(index)}-key', '') for index in range(self.total_form_count())]
        # Positions after the posted rows are not used; new rows post an empty key.
        return posted != (expected + [''] * len(posted))[:len(posted)]

    def get_form_kwargs(self, index):
        return {'user': self.user, 'base_currency': self.base_currency}

    @property
    def empty_form(self):
        form = self.form(auto_id=self.auto_id, prefix=self.add_prefix('__prefix__'), empty_permitted=True,
                         use_required_attribute=False, user=self.user, base_currency=self.base_currency,
                         renderer=self.renderer)
        self.add_fields(form, None)
        return form

    def clean(self):
        keys = set()
        for form in self.forms:
            data = getattr(form, 'cleaned_data', None) or {}
            category, currency = data.get('category'), data.get('currency')
            if category is None or (form.saved and data.get('remove')):
                continue
            key = (category.pk, currency)
            if key in keys:
                form.add_error('category', _('This category already has a limit in this currency.'))
            keys.add(key)

    @property
    def changes(self):
        return [form.change for form in self.forms if form.change is not None]


LimitFormSet = forms.formset_factory(LimitForm, formset=BaseLimitFormSet, extra=1, max_num=60, absolute_max=60,
                                     validate_max=True)


class ContributionForm(forms.Form):
    """The planned monthly contribution of one active goal (A3). Empty removes the plan."""

    goal = forms.IntegerField(widget=forms.HiddenInput)
    amount = _amount_field(_('Planned per month'))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        style_fields(self)


class BaseContributionFormSet(forms.BaseFormSet):
    def __init__(self, *args, goals, **kwargs):
        # goals: the active goals of the owner, in display order.
        self.goals = {goal.pk: goal for goal in goals}
        super().__init__(*args, **kwargs)

    def clean(self):
        seen = set()
        for form in self.forms:
            goal_id = (getattr(form, 'cleaned_data', None) or {}).get('goal')
            if goal_id is None:
                continue
            if goal_id not in self.goals or goal_id in seen:
                raise ValidationError(_('Select an active goal that belongs to you.'))
            seen.add(goal_id)

    def _construct_form(self, i, **kwargs):
        form = super()._construct_form(i, **kwargs)
        goal = self._goal_of(form)
        if goal is not None:
            label = _('%(goal)s, %(currency)s per month') % {'goal': goal.name, 'currency': goal.currency}
            form.fields['amount'].label = label
            # A bound form has already cached its bound fields (style_fields
            # reads the errors), and a bound field keeps its first label.
            form['amount'].label = label
        return form

    def _goal_of(self, form):
        try:
            return self.goals.get(int(form['goal'].value()))
        except (TypeError, ValueError):
            return None

    @property
    def rows(self):
        """Return ``(form, goal)`` pairs; an unknown goal id gives None."""
        return [(form, self._goal_of(form)) for form in self.forms]

    @property
    def contributions(self):
        return {form.cleaned_data['goal']: form.cleaned_data.get('amount') for form in self.forms
                if form.cleaned_data.get('goal') is not None}


ContributionFormSet = forms.formset_factory(ContributionForm, formset=BaseContributionFormSet, extra=0,
                                            max_num=200, absolute_max=200)


class AttentionSettingsForm(forms.ModelForm):
    """The thresholds of the Plan attention items (decision D4-15).

    The duplicate and subscription settings belong to the Transactions review
    list (package 4.4); this form does not change them.
    """

    class Meta:
        model = SignalSettings
        fields = ['budgetoverspend_enabled', 'futurecashshortage_enabled', 'forecast_days', 'goalbehind_enabled']
        labels = {'budgetoverspend_enabled': _('Category limits')}
        help_texts = {
            'budgetoverspend_enabled': _('Shows a category whose spending is over its limit, or will be over it '
                                         'with the amounts still due this month.'),
            'futurecashshortage_enabled': _('Shows an account whose projected balance becomes negative within the '
                                            'horizon.'),
            'goalbehind_enabled': _('Shows a goal whose planned contribution reaches the target after the target '
                                    'date.'),
        }

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.instance.user = user
        style_fields(self)

    @property
    def review_groups(self):
        # A disabled rule keeps its threshold, as in the old signal settings.
        return [
            {'enabled': self['budgetoverspend_enabled'], 'threshold': None},
            {'enabled': self['futurecashshortage_enabled'], 'threshold': self['forecast_days']},
            {'enabled': self['goalbehind_enabled'], 'threshold': None},
        ]
