# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The Assistant settings page (docs/v2/assistant.md, "Settings page").

Every action is a POST with CSRF protection, and a GET never contacts a
provider. The API key never goes into HTML, JSON, the session, the cache, a
message or a log: the form gives it as a ``SecretKey`` (``assistant.secret``),
whose text forms are a mask; the installation exception reporter filter
(``assistant.debug``) applies ``sensitive_post_parameters`` and
``sensitive_variables`` also with ``DEBUG=True``; the password widget never
renders it again; and a save redirects, so a browser reload cannot repost it.
Test connection and Load models take a probe slot of the runner first
(``assistant.runner.claim_probe``).
"""
import logging

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.http import HttpResponseBadRequest
from django.shortcuts import redirect, render
from django.utils import timezone
from django.utils.translation import gettext_lazy as _
from django.views.decorators.debug import sensitive_post_parameters, sensitive_variables
from django.views.decorators.http import require_http_methods

from assistant import credentials, gate, runner
from assistant.forms import ActionForm, AssistantSettingsForm
from assistant.keys import KeyFileError
from assistant.models import AssistantSettings, Conversation, ProviderCredential
from assistant.providers import ProviderNotAllowed, get_adapter
from assistant.providers.base import (
    CancellationToken, ChatTurn, ErrorEvent, FinalEvent, TurnRequest, UsageEvent, stream_turn,
)

logger = logging.getLogger('assistant.settings')

# One fixed synthetic prompt for "Test connection". It carries no financial
# data, no tool and no user text.
PROBE_INSTRUCTIONS = 'You are a connection test. Answer with one short word.'
PROBE_QUESTION = 'Connection test. Answer with the word ready.'
PROBE_OUTPUT_TOKENS = 16

# A normalized provider failure becomes a field error of the control that the
# user can correct. Any other code becomes a non-field error. There is no
# silent retry: the user decides to test again.
ERROR_FIELDS = {
    'unauthorized': 'api_key',
    'permission_denied': 'api_key',
    'invalid_model': 'model',
    'invalid_reasoning_effort': 'reasoning_effort',
    'endpoint_not_allowed': 'base_url',
}

ERROR_MESSAGES = {
    'unauthorized': _('The provider refused this key.'),
    'permission_denied': _('This account may not use the assistant API.'),
    'invalid_model': _('The provider does not offer this model.'),
    'invalid_reasoning_effort': _('This effort is not available for the selected model.'),
    'endpoint_not_allowed': _('This endpoint is not allowed.'),
    'rate_limited': _('The provider refused the request for now. Try again later.'),
    'timeout': _('The provider did not answer in time.'),
    'transport_error': _('The provider could not be reached.'),
    'tools_unsupported': _('This endpoint does not support tools.'),
    'cancelled': _('The test stopped before an answer.'),
    'limit_exceeded': _('The answer was longer than the test allows.'),
}


# A probe waits for the provider like a reply, so it has the same limits
# (finding S-6, assistant.runner.claim_probe).
PROBE_REFUSALS = {
    'already_running': _('A connection test or a reply of your account is still running. Try again '
                         'when it ends. Nothing was sent.'),
    'installation_busy': _('This installation is answering many questions now. Try again in a '
                           'moment. Nothing was sent.'),
    'monthly_tokens': _('You used the tokens of this month. Nothing was sent.'),
}


def provider_error_message(code):
    """Return the page text of one normalized error code."""
    return ERROR_MESSAGES.get(code, _('The provider did not answer correctly.'))


@login_required
@require_http_methods(['GET', 'POST'])
@sensitive_post_parameters('api_key')
def settings_page(request):
    """Show and change the assistant configuration of the signed-in user."""
    gate.require_installation_gate()
    instance = AssistantSettings.for_user(request.user)
    if request.method == 'GET':
        form = AssistantSettingsForm(
            instance=instance,
            credential=credentials.credential_for(request.user, instance.provider),
        )
        return _render(request, form, instance)
    action = ActionForm(request.POST)
    if not action.is_valid():
        return HttpResponseBadRequest('Unknown assistant action.')
    handler = {'save': _save, 'remove_key': _remove_key, 'test': _test,
               'load_models': _load_models, 'delete_all': _delete_all}
    return handler[action.cleaned_data['action']](request, instance)


def _bound_form(request, instance):
    """Return the submitted form, with the credential of the chosen provider."""
    provider = request.POST.get('provider') or instance.provider
    return AssistantSettingsForm(
        request.POST, instance=instance,
        credential=credentials.credential_for(request.user, provider),
    )


def _chosen(form, instance, name):
    """Return the valid submitted value of ``name``, or the stored one.

    ``cleaned_data`` holds only the fields that passed their own validation, so
    an invalid control falls back to the stored value instead of reaching an
    adapter or a ``TurnRequest``.
    """
    value = form.cleaned_data.get(name) if hasattr(form, 'cleaned_data') else None
    return value or getattr(instance, name, '') or ''


@sensitive_variables('plaintext')
def _save(request, instance):
    form = _bound_form(request, instance)
    if not form.is_valid():
        return _render(request, form, instance)
    plaintext = form.cleaned_data.get('api_key') or ''
    try:
        with transaction.atomic():
            if form.cleaned_data.get('acknowledge_privacy'):
                form.instance.privacy_notice_version = gate.PRIVACY_NOTICE_VERSION
                form.instance.privacy_acknowledged_at = timezone.now()
            form.save()
            if plaintext:
                credentials.save_api_key(request.user, form.instance.provider, plaintext)
    except KeyFileError as error:
        # The key file is the only reason a valid form cannot be stored. The
        # code is stable and holds no key material.
        logger.warning('assistant.settings.key_storage_failed code=%s', error.code)
        form.add_error('api_key', _('The key could not be stored. Ask the operator to check '
                                    'the assistant key file.'))
        return _render(request, form, instance)
    logger.info('assistant.settings.saved provider=%s', form.instance.provider or 'none')
    messages.success(request, _('Your assistant settings were updated.'))
    # Redirect after a save: the POST that stored a key never renders it back.
    return redirect('assistant:settings')


def _remove_key(request, instance):
    provider = request.POST.get('provider') or instance.provider
    if credentials.remove_credential(request.user, provider):
        if instance.pk and instance.enabled and instance.provider == provider:
            # Without a key the user cannot send, so the stored switch must not
            # stay on and promise a working assistant.
            instance.enabled = False
            instance.save(update_fields=['enabled', 'updated_at'])
        messages.success(request, _('The stored API key was removed.'))
    else:
        messages.info(request, _('There was no stored API key for this provider.'))
    return redirect('assistant:settings')


def _delete_all(request, instance):
    """Delete every assistant row of this user, and nothing of another user."""
    with transaction.atomic():
        # Messages, runs and tool invocations belong to a conversation and are
        # deleted with it. The unused legacy tables of version 1 stay as they
        # are (assumption A16).
        Conversation.objects.filter(user=request.user).delete()
        ProviderCredential.objects.filter(owner=request.user).delete()
        AssistantSettings.objects.filter(user=request.user).delete()
    logger.info('assistant.settings.deleted_all')
    messages.success(request, _('Your assistant data was deleted.'))
    return redirect('assistant:settings')


@sensitive_variables('adapter')
def _test(request, instance):
    """Send one fixed synthetic prompt, without tools and without user data."""
    form = _bound_form(request, instance)
    form.is_valid()
    probe = None
    adapter = _adapter_for(request, form, instance)
    if adapter is not None and _claim_probe(request, form, spends_tokens=True):
        try:
            probe = _run_probe(adapter, form, instance)
        finally:
            # The slot is freed and the tokens are counted also after a failure.
            runner.finish_probe(request.user, input_tokens=(probe or {}).get('input_tokens', 0),
                                output_tokens=(probe or {}).get('output_tokens', 0))
    return _render(request, form, instance, probe=probe)


def _claim_probe(request, form, *, spends_tokens):
    """Take the probe slot of the user, or add the refusal to the form and return False."""
    try:
        runner.claim_probe(request.user, spends_tokens=spends_tokens)
    except runner.ReplyRefused as refusal:
        logger.info('assistant.settings.probe_refused code=%s', refusal.code)
        form.add_error(None, PROBE_REFUSALS.get(refusal.code, PROBE_REFUSALS['installation_busy']))
        return False
    return True


def _run_probe(adapter, form, instance):
    """Return the normalized result of one probe turn, never its reply text."""
    try:
        turn = TurnRequest(
            instructions=PROBE_INSTRUCTIONS,
            model=_chosen(form, instance, 'model'),
            max_output_tokens=min(PROBE_OUTPUT_TOKENS, gate.max_output_tokens()),
            history=(ChatTurn(role='user', content=PROBE_QUESTION),),
            reasoning_effort=_chosen(form, instance, 'reasoning_effort'),
        )
    except ValueError:
        form.add_error('model', _('Enter a model name of the provider.'))
        return None
    usage = UsageEvent()
    outcome = None
    for event in stream_turn(adapter, turn, CancellationToken()):
        if isinstance(event, UsageEvent):
            usage = event
        elif isinstance(event, (FinalEvent, ErrorEvent)):
            outcome = event
    code = outcome.code if isinstance(outcome, ErrorEvent) else ''
    if code:
        _add_provider_error(form, code)
    logger.info('assistant.settings.probe result=%s', code or 'ok')
    return {'ok': not code, 'code': code,
            'message': provider_error_message(code) if code else '',
            'input_tokens': usage.input_tokens, 'output_tokens': usage.output_tokens}


@sensitive_variables('adapter')
def _load_models(request, instance):
    """Fill the model suggestions from the provider, without saving anything."""
    form = _bound_form(request, instance)
    form.is_valid()
    adapter = _adapter_for(request, form, instance)
    catalogue = ()
    # A model list uses no tokens, but it holds a server thread while the
    # provider answers, so it takes a probe slot too.
    if adapter is not None and _claim_probe(request, form, spends_tokens=False):
        try:
            catalogue = tuple(adapter.list_models())
        except Exception:
            # A provider exception text can hold credential material, so it
            # never reaches the page or the log.
            logger.warning('assistant.settings.models_failed')
            _add_provider_error(form, 'provider_error')
        else:
            logger.info('assistant.settings.models_loaded count=%d', len(catalogue))
        finally:
            runner.finish_probe(request.user)
    form.set_model_catalogue(catalogue)
    return _render(request, form, instance)


@sensitive_variables('plaintext')
def _adapter_for(request, form, instance):
    """Return an adapter for an external call, or ``None`` with a field error.

    The provider and the endpoint come from the submitted controls, so a user
    can test a new configuration before saving it. The key is the typed one of
    this POST, or the stored one of that provider.
    """
    provider = _chosen(form, instance, 'provider')
    base_url = gate.normalized_endpoint(_chosen(form, instance, 'base_url'))
    if not provider or provider not in gate.allowed_providers():
        form.add_error('provider', _('Choose a provider first.'))
        return None
    if not _chosen(form, instance, 'model'):
        form.add_error('model', _('Choose a model first.'))
        return None
    if provider == 'compatible' and not gate.endpoint_allowed(base_url):
        form.add_error('base_url', _('This endpoint is not allowed.'))
        return None
    plaintext = form.cleaned_data.get('api_key') or ''
    if not plaintext:
        credential = credentials.credential_for(request.user, provider)
        if credential is not None:
            try:
                plaintext = credentials.load_api_key(credential)
            except KeyFileError as error:
                logger.warning('assistant.settings.key_read_failed code=%s', error.code)
                form.add_error('api_key', _('The stored key could not be read. Save it again.'))
                return None
    if not plaintext and gate.provider_needs_key(provider):
        form.add_error('api_key', _('Save the API key of this provider first.'))
        return None
    try:
        return get_adapter(provider, api_key=plaintext, base_url=base_url)
    except ProviderNotAllowed:
        form.add_error('provider', _('This provider is not available in this installation.'))
    except NotImplementedError:
        # Package 5.2 owns the adapters. Until it lands, the page states the
        # limit instead of answering with a server error.
        form.add_error(None, _('The provider gateway is not available in this build.'))
    return None


def _add_provider_error(form, code):
    form.add_error(ERROR_FIELDS.get(code), provider_error_message(code))


def provider_hosts():
    """Return ``(provider, label, host)`` for each provider that the operator allows.

    The privacy notice names the host that receives the requests (finding
    S-11): the fixed host of OpenAI and Anthropic, and the complete allowlisted
    URL of each compatible endpoint, because its path is part of the address.
    """
    from urllib.parse import urlsplit

    from assistant.forms import PROVIDER_LABELS
    from assistant.providers.anthropic import BASE_URL as ANTHROPIC_URL
    from assistant.providers.openai import BASE_URL as OPENAI_URL

    fixed = {'openai': urlsplit(OPENAI_URL).hostname, 'anthropic': urlsplit(ANTHROPIC_URL).hostname}
    rows = []
    for name in gate.allowed_providers():
        label = PROVIDER_LABELS.get(name, name)
        if name in fixed:
            rows.append((name, label, fixed[name]))
        else:
            rows.extend((name, label, url) for url in gate.compatible_endpoints())
    return rows


def _selected_host(provider, base_url):
    for name, _label, host in provider_hosts():
        if name == provider and (name != 'compatible' or host == base_url):
            return host
    return ''


def _render(request, form, instance, *, probe=None):
    provider = _chosen(form, instance, 'provider')
    credential = credentials.credential_for(request.user, provider)
    base_url = gate.normalized_endpoint(_chosen(form, instance, 'base_url'))
    context = {
        'form': form,
        'settings_row': instance,
        'credential': credential,
        'probe': probe,
        'model_catalogue': form.model_catalogue,
        'blocking_reason': instance.blocking_reason(credential=credential),
        'privacy_notice_version': gate.PRIVACY_NOTICE_VERSION,
        'compatible_endpoints': gate.compatible_endpoints(),
        'data_areas': AssistantSettings.Area.choices,
        'provider_hosts': [(label, host) for _name, label, host in provider_hosts()],
        'selected_host': _selected_host(provider, base_url),
    }
    return render(request, 'assistant/settings.html', context)
