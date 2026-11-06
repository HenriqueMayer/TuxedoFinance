# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Provider adapters of the assistant (docs/v2/assistant.md).

``base`` holds the typed turn contract that the run orchestrator uses. Each
adapter module implements that contract for one provider. The registry selects
an adapter for a provider that the operator allows.
"""
from django.conf import settings
from django.views.decorators.debug import sensitive_variables


class ProviderNotAllowed(Exception):
    """The operator does not allow this provider or this base URL."""


def available_providers():
    """Return the providers that the operator allows, in a stable order.

    The order is the order of ``ASSISTANT_KNOWN_PROVIDERS``, so the settings
    page always lists the same sequence. A compatible endpoint needs an
    allowlist entry (assumption A20), so ``compatible`` is absent while
    ``ASSISTANT_COMPATIBLE_ENDPOINTS`` is empty.
    """
    allowed = set(getattr(settings, 'ASSISTANT_PROVIDERS', ()))
    endpoints = getattr(settings, 'ASSISTANT_COMPATIBLE_ENDPOINTS', ())
    return tuple(name for name in getattr(settings, 'ASSISTANT_KNOWN_PROVIDERS', ())
                 if name in allowed and (name != 'compatible' or endpoints))


def allowed_endpoints():
    """Return the compatible base URLs of the operator, in comparable form."""
    from assistant.providers.transport import normalize_base_url

    seen, result = set(), []
    for value in getattr(settings, 'ASSISTANT_COMPATIBLE_ENDPOINTS', ()):
        base = normalize_base_url(value)
        if base and base not in seen:
            seen.add(base)
            result.append(base)
    return tuple(result)


@sensitive_variables('api_key')
def get_adapter(provider, *, api_key='', base_url='', transport=None):
    """Return the adapter of one allowed provider.

    ``transport`` is for tests, which never reach a provider. The key is used
    only to build a request header; it never enters a log record, an exception
    or an event. The caller passes it as a ``SecretKey``
    (``assistant.secret``); the adapter wraps plain text as well.

    Raises ``ProviderNotAllowed`` for a provider outside
    ``ASSISTANT_PROVIDERS``, for a base URL outside the operator allowlist and
    for a base URL on a provider whose endpoints are fixed.
    """
    from assistant.providers.transport import normalize_base_url

    if not isinstance(provider, str) or provider not in available_providers():
        raise ProviderNotAllowed('This provider is not available.')
    if provider == 'compatible':
        base = normalize_base_url(base_url)
        if not base or base not in allowed_endpoints():
            raise ProviderNotAllowed('This endpoint is not on the operator allowlist.')
        from assistant.providers.compatible import CompatibleAdapter

        return CompatibleAdapter(base_url=base, api_key=api_key, transport=transport)
    if base_url:
        raise ProviderNotAllowed('This provider has fixed endpoints.')
    if provider == 'openai':
        from assistant.providers.openai import OpenAIAdapter

        return OpenAIAdapter(api_key=api_key, transport=transport)
    from assistant.providers.anthropic import AnthropicAdapter

    return AnthropicAdapter(api_key=api_key, transport=transport)
