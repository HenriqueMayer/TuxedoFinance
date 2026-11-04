# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Forms of the Transactions review list (docs/apps/transactions.md#review-list)."""
from django import forms
from django.utils.translation import gettext_lazy as _

from planning.forms import style_fields
from planning.models import SignalDecision, SignalSettings
from planning.review import DUPLICATES, PRICE_INCREASE, SUBSCRIPTION_INCREASE

KIND_CHOICES = (
    ('', _('All checks')),
    (DUPLICATES, _('Duplicates')),
    (SUBSCRIPTION_INCREASE, _('Subscription increases')),
    (PRICE_INCREASE, _('Price increases')),
)
REOPEN = 'REOPEN'


class ReviewFilterForm(forms.Form):
    """The GET criteria of the list. An unknown value applies no filter: a GET never fails on its query."""

    kind = forms.ChoiceField(choices=KIND_CHOICES, required=False)
    reviewed = forms.BooleanField(required=False)

    def criteria(self):
        """Return ``(kind, include_reviewed)``; an invalid kind gives ``''`` (all checks)."""
        if not self.is_bound:
            return '', False
        self.is_valid()
        data = getattr(self, 'cleaned_data', {})
        return data.get('kind', ''), bool(data.get('reviewed'))


class ReviewDecisionForm(forms.Form):
    """The POST of one review action. The view checks that ``key`` is a current item of the owner."""

    key = forms.CharField(max_length=100)
    action = forms.ChoiceField(choices=(
        (SignalDecision.Action.ACKNOWLEDGED, SignalDecision.Action.ACKNOWLEDGED.label),
        (SignalDecision.Action.DISMISSED, SignalDecision.Action.DISMISSED.label),
        (REOPEN, _('Reopen')),
    ))


class ReviewSettingsForm(forms.ModelForm):
    """The thresholds of the review list. Other ``SignalSettings`` fields keep their stored values."""

    class Meta:
        model = SignalSettings
        fields = ['duplicates_enabled', 'duplicate_days', 'subscriptionincrease_enabled',
                  'subscription_increase_percent']
        help_texts = {
            'duplicates_enabled': _('Same amount, description, currency and payment instrument. '
                                    'Always requires your review.'),
            'subscriptionincrease_enabled': _('Compares two recorded expenses 20–45 days apart, and each amount '
                                              'change of a recurring expense with the amount before it.'),
        }

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.instance.user = user
        style_fields(self)

    @property
    def review_groups(self):
        # A disabled check keeps its threshold for the next review. These
        # settings are not conditional financial inputs, so they always submit.
        return [
            {'enabled': self['duplicates_enabled'], 'threshold': self['duplicate_days']},
            {'enabled': self['subscriptionincrease_enabled'], 'threshold': self['subscription_increase_percent']},
        ]
