# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Forms of the Assistant settings page (docs/v2/assistant.md).

The API key field can only be replaced: it is a password input, it is never
prefilled, and a saved value is never rendered again. The page shows the
provider, the last four characters and the date saved instead.
"""
from django import forms
from django.utils.translation import gettext_lazy as _
from django.views.decorators.debug import sensitive_variables

from assistant import gate, keys
from assistant.models import AssistantSettings
from assistant.secret import SecretKey
from assistant.providers.base import REASONING_EFFORTS, valid_model

PROVIDER_LABELS = {
    'openai': _('OpenAI API'),
    'anthropic': _('Anthropic API'),
    'compatible': _('Compatible endpoint'),
}

EFFORT_LABELS = {
    'none': _('None'), 'minimal': _('Minimal'), 'low': _('Low'), 'medium': _('Medium'),
    'high': _('High'), 'xhigh': _('Extra high'), 'max': _('Maximum'),
}

# Actions of the page. Every action is a POST (docs/v2/assistant.md).
ACTIONS = ('save', 'remove_key', 'test', 'load_models', 'delete_all')


def provider_choices():
    return [('', _('Choose a provider'))] + [
        (name, PROVIDER_LABELS.get(name, name)) for name in gate.allowed_providers()
    ]


def endpoint_choices():
    return [('', _('Choose an allowed endpoint'))] + [
        (url, url) for url in gate.compatible_endpoints()
    ]


def effort_choices():
    return [('', _('Model default'))] + [
        (effort, EFFORT_LABELS[effort]) for effort in REASONING_EFFORTS
    ]


class AreaChoices(forms.CheckboxSelectMultiple):
    """Native checkboxes of a short multiple choice.

    ``id_for_label`` answers with the group id, which Django renders on the
    wrapping element. The shared error summary then links to the group instead
    of an empty target.
    """

    def id_for_label(self, id_, index=None):
        return id_ if index is None else super().id_for_label(id_, index)


class ActionForm(forms.Form):
    """The action of one POST. Every action of the page uses this field."""

    action = forms.ChoiceField(choices=[(name, name) for name in ACTIONS])


class AssistantSettingsForm(forms.ModelForm):
    """Save the configuration of one user, and optionally replace the key.

    ``credential`` is the stored credential of the selected provider. The form
    needs it to decide whether "Enabled" has a usable key.
    """

    provider = forms.ChoiceField(choices=(), required=False, label=_('Provider'))
    base_url = forms.ChoiceField(
        choices=(), required=False, label=_('Endpoint'),
        help_text=_('Only an endpoint that the operator allows can be used.'),
    )
    model = forms.CharField(
        max_length=160, required=False, label=_('Model'),
        help_text=_('Load the models of your account, or enter the name of one model.'),
    )
    reasoning_effort = forms.ChoiceField(choices=(), required=False, label=_('Reasoning effort'))
    temperature = forms.DecimalField(
        min_value=0, max_value=2, decimal_places=2, required=False, label=_('Temperature'),
        help_text=_('Leave empty for the model default.'),
        widget=forms.NumberInput(attrs={'step': '0.1', 'inputmode': 'decimal'}),
    )
    max_output_tokens = forms.IntegerField(
        min_value=1, required=False, label=_('Output tokens of one reply'))
    monthly_tokens = forms.IntegerField(
        min_value=1, required=False, label=_('Tokens of one month'))
    excluded_areas = forms.MultipleChoiceField(
        choices=AssistantSettings.Area.choices, required=False, label=_('Excluded data areas'),
        widget=AreaChoices,
        help_text=_('The assistant does not read an excluded area.'),
    )
    api_key = forms.CharField(
        max_length=keys.MAX_SECRET_CHARS, required=False, label=_('API key'),
        strip=True,
        # Never prefilled and never rendered again: render_value stays False
        # and the browser must not store or complete the value.
        widget=forms.PasswordInput(render_value=False, attrs={
            'autocomplete': 'off', 'autocapitalize': 'none', 'spellcheck': 'false',
        }),
        help_text=_('A saved key is never shown again. A new value replaces it.'),
    )
    acknowledge_privacy = forms.BooleanField(
        required=False, label=_('I read the privacy notice and accept what is sent.'))

    field_order = [
        'enabled', 'provider', 'base_url', 'api_key', 'model', 'reasoning_effort',
        'temperature', 'max_output_tokens', 'monthly_tokens', 'include_notes',
        'excluded_areas', 'acknowledge_privacy',
    ]

    class Meta:
        model = AssistantSettings
        fields = [
            'enabled', 'provider', 'base_url', 'model', 'reasoning_effort', 'temperature',
            'max_output_tokens', 'monthly_tokens', 'include_notes', 'excluded_areas',
        ]
        labels = {
            'enabled': _('Use the assistant'),
            'include_notes': _('Send transaction notes'),
        }
        help_texts = {
            'include_notes': _('Notes stay private unless you turn this on.'),
        }

    def __init__(self, *args, credential=None, model_catalogue=(), **kwargs):
        super().__init__(*args, **kwargs)
        self.credential = credential
        self.model_catalogue = tuple(model_catalogue)
        self.fields['provider'].choices = provider_choices()
        self.fields['base_url'].choices = endpoint_choices()
        self.fields['reasoning_effort'].choices = effort_choices()
        self.fields['max_output_tokens'].max_value = gate.max_output_tokens()
        self.fields['monthly_tokens'].max_value = gate.monthly_tokens()
        self.fields['max_output_tokens'].help_text = _(
            'At most %(limit)s. Leave empty for the installation value.') % {
            'limit': gate.max_output_tokens()}
        self.fields['monthly_tokens'].help_text = _(
            'At most %(limit)s. Leave empty for the installation value.') % {
            'limit': gate.monthly_tokens()}
        # The model is a text control with a suggestion list, so a name that
        # the catalogue does not hold yet can still be entered and validated.
        if self.model_catalogue:
            self.fields['model'].widget.attrs['list'] = 'assistant-model-options'
        if self.instance.privacy_acknowledged:
            del self.fields['acknowledge_privacy']

    @property
    def needs_acknowledgement(self):
        return 'acknowledge_privacy' in self.fields

    def set_model_catalogue(self, catalogue):
        """Offer the models of the account as suggestions of the text control."""
        self.model_catalogue = tuple(catalogue)
        if self.model_catalogue:
            self.fields['model'].widget.attrs['list'] = 'assistant-model-options'
        else:
            self.fields['model'].widget.attrs.pop('list', None)

    @sensitive_variables('value')
    def clean_api_key(self):
        """Refuse a value that is not a printable key, without echoing it."""
        value = self.cleaned_data.get('api_key') or ''
        if not value:
            return ''
        try:
            # The key leaves the form as a SecretKey, so a debug page or a log
            # record of a later frame shows a mask (assistant.secret).
            return SecretKey(keys.validate_secret(value))
        except keys.KeyFileError:
            raise forms.ValidationError(
                _('Enter the key of your provider account, without spaces.')) from None

    def clean_model(self):
        value = (self.cleaned_data.get('model') or '').strip()
        if value and not valid_model(value):
            raise forms.ValidationError(_('Enter a model name of the provider.'))
        return value

    def clean(self):
        cleaned = super().clean()
        if not cleaned.get('enabled'):
            return cleaned
        provider = cleaned.get('provider')
        if not provider:
            self.add_error('provider', _('Choose a provider before you turn the assistant on.'))
        if not cleaned.get('model'):
            self.add_error('model', _('Choose a model before you turn the assistant on.'))
        self._check_key(provider, cleaned)
        if self.needs_acknowledgement and not cleaned.get('acknowledge_privacy'):
            self.add_error('acknowledge_privacy',
                           _('Acknowledge the privacy notice before the first use.'))
        return cleaned

    def _check_key(self, provider, cleaned):
        """"Enabled" needs a key, or an allowed endpoint that needs none."""
        if not provider or not gate.provider_needs_key(provider):
            return
        saved = self.credential is not None and self.credential.provider == provider
        if not saved and not cleaned.get('api_key'):
            self.add_error('api_key', _('Save the API key of this provider first.'))
