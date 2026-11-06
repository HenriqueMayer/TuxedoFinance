# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Translated texts for the stable codes of the assistant chat.

The runner, the adapters and the settings model report stable codes. This
module turns them into short interface texts for the conversation page and the
Markdown export. An unknown code gets a general text, never the code itself.
"""
from django.utils.translation import gettext_lazy as _

BLOCKING_MESSAGES = {
    'installation_off': _('The operator turned the assistant off in this installation.'),
    'disabled': _('The assistant is off. Turn it on in the Assistant settings.'),
    'no_provider': _('Choose a provider in the Assistant settings.'),
    'provider_not_allowed': _('This installation no longer allows your provider. '
                              'Choose another one in the Assistant settings.'),
    'no_model': _('Choose a model in the Assistant settings.'),
    'no_key': _('Save the API key of your provider in the Assistant settings.'),
    'privacy_notice': _('Read and acknowledge the privacy notice in the Assistant settings.'),
}

REFUSAL_MESSAGES = {
    'disabled': _('The assistant is off. Nothing was sent.'),
    'not_configured': _('The assistant settings are not complete. Nothing was sent.'),
    'notice_not_acknowledged': _('Acknowledge the privacy notice first. Nothing was sent.'),
    'monthly_tokens': _('You used the tokens of this month. Nothing was sent.'),
    'already_running': _('Tuxedo is still answering another question. Wait for that reply or '
                         'stop it. Nothing was sent.'),
    'installation_busy': _('This installation is answering many questions now. Try again in a '
                           'moment. Nothing was sent.'),
    'empty': _('Enter a question.'),
}

ERROR_NOTES = {
    'cancelled': _('You stopped this reply.'),
    'interrupted': _('The reply was interrupted.'),
    'unavailable': _('The provider is not available.'),
    'provider_error': _('The provider did not answer correctly.'),
    'transport_error': _('The provider could not be reached.'),
    'rate_limited': _('The provider refused the request for now. Try again later.'),
    'unauthorized': _('The provider refused your API key.'),
    'permission_denied': _('Your provider account may not use this API.'),
    'limit_exceeded': _('The reply reached a limit of this installation.'),
    'incomplete': _('The provider ended the reply before it was complete.'),
    'timeout': _('The provider did not answer in time.'),
    'invalid_model': _('The provider does not offer the selected model.'),
    'request_rejected': _('The provider refused the request.'),
    'invalid_response': _('The provider sent an answer that Tuxedo cannot read.'),
    'invalid_reasoning_effort': _('The selected reasoning effort is not available for this model.'),
    'endpoint_not_allowed': _('This endpoint is not allowed.'),
    'tools_unsupported': _('This endpoint does not support tools.'),
}

STOP_NOTES = {
    'max_tokens': _('The reply reached the output token limit.'),
    'refusal': _('The model refused to answer.'),
    'tool_calls': _('The reply reached the limit of data requests.'),
}

TOOL_LABELS = {
    'get_overview': _('Overview'),
    'list_accounts': _('Accounts'),
    'search_transactions': _('Transactions'),
    'get_transaction': _('One transaction'),
    'list_invoices': _('Card invoices'),
    'get_month_plan': _('Month plan'),
    'list_goals': _('Goals'),
    'get_forecast': _('Forecast'),
    'get_portfolio': _('Portfolio'),
    'get_category_report': _('Category report'),
    'get_exchange_rates': _('Exchange rates'),
    'simulate_month': _('Month simulation'),
}

TOOL_STATUS_LABELS = {
    'error': _('failed'),
    'refused': _('refused'),
    'timeout': _('timed out'),
}


def refusal_message(code):
    return REFUSAL_MESSAGES.get(code, _('The question could not be sent. Nothing was sent.'))


def error_note(code):
    return ERROR_NOTES.get(code, _('The reply did not complete.'))


def tool_label(name):
    return TOOL_LABELS.get(name, name)


def consulted_summary(pairs):
    """Return the visible items of "Consulted: …" for ``(tool, status)`` pairs."""
    items = []
    for tool, status in pairs:
        label = str(tool_label(tool))
        suffix = TOOL_STATUS_LABELS.get(status)
        items.append(f'{label} ({suffix})' if suffix else label)
    return items
