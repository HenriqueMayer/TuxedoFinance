# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Installation gate, provider allowlist and data areas (docs/v2/assistant.md).

The operator values of ``core.settings`` limit what each user can configure.
This module holds no model import, so models, forms and views can read it
without an import cycle. It reads ``django.conf.settings`` at call time, so a
test that overrides a setting changes the result.
"""
from django.conf import settings
from django.http import Http404

# The privacy notice that a user must acknowledge before the first use. An
# increase requires a new acknowledgement from every user.
PRIVACY_NOTICE_VERSION = 1

# The data areas that a user can exclude. The keys are stored in
# AssistantSettings.excluded_areas and are not translated: they name the read
# layer areas that the tools of package 5.3 use.
DATA_AREAS = (
    'transactions', 'accounts', 'invoices', 'plan', 'goals', 'investments', 'rates',
)

# A compatible endpoint can be used without a key, for example a local server.
# The two provider APIs always need one.
PROVIDERS_WITHOUT_KEY = frozenset({'compatible'})


def installation_enabled():
    """Return whether the operator allows the assistant at all."""
    return bool(getattr(settings, 'ASSISTANT_ENABLED', False))


def allowed_providers():
    """Return the providers that a user can select, in a stable order.

    A compatible endpoint needs an operator allowlist entry (assumption A20).
    Without one, that provider cannot be used, so it is not offered.
    """
    known = tuple(getattr(settings, 'ASSISTANT_KNOWN_PROVIDERS', ()))
    allowed = set(getattr(settings, 'ASSISTANT_PROVIDERS', ()))
    if not compatible_endpoints():
        allowed.discard('compatible')
    return tuple(name for name in known if name in allowed)


def compatible_endpoints():
    """Return the base URLs that the operator allows for compatible endpoints."""
    return tuple(getattr(settings, 'ASSISTANT_COMPATIBLE_ENDPOINTS', ()))


def endpoint_allowed(base_url):
    """Return whether ``base_url`` is on the operator allowlist."""
    return normalized_endpoint(base_url) in compatible_endpoints()


def normalized_endpoint(base_url):
    """Return ``base_url`` without surrounding space and without a final slash.

    The allowlist is stored in the same form, so a user value that differs only
    in a final slash still matches one entry and never a different host.
    """
    return (base_url or '').strip().rstrip('/')


def provider_needs_key(provider):
    """Return whether this provider needs a saved API key."""
    return provider not in PROVIDERS_WITHOUT_KEY


def max_output_tokens():
    """Return the installation limit for the output tokens of one reply."""
    return int(settings.ASSISTANT_MAX_OUTPUT_TOKENS)


def monthly_tokens():
    """Return the installation limit for the tokens of one month."""
    return int(settings.ASSISTANT_MONTHLY_TOKENS)


def require_installation_gate():
    """Refuse a request when the operator turned the assistant off.

    The route itself is absent while the gate is off (``core.urls``). This
    check is the second barrier, for an installation that keeps a stale
    URLconf in a running process.
    """
    if not installation_enabled():
        raise Http404('The assistant is not available in this installation.')
