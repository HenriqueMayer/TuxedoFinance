# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The exception reporter filter of the installation (``DEFAULT_EXCEPTION_REPORTER_FILTER``).

Django applies ``sensitive_post_parameters`` and ``sensitive_variables`` only
while ``SafeExceptionReporterFilter.is_active`` returns True, and the default
returns True only when ``DEBUG`` is False. A local installation runs with
``DEBUG=True`` (``.env.example``), so its debug page would show a typed API
key in the POST table and in the frame variables. This filter is always
active, also for ``DEBUG=True``. It adds three barriers for the assistant:

- A value of a header name that carries a credential (``Authorization``,
  ``x-api-key``, ``api-key``, ``cookie``) inside a dict, list or tuple of a
  frame variable shows the mask.
- A text that holds a ``Bearer`` token shows the mask.
- Every variable of a standard-library frame that sends the request
  (``http.client``, ``urllib.request``, ``ssl``, ``socket``) shows the mask,
  because those frames hold the encoded header lines.

``assistant.secret.SecretKey`` shows its own mask everywhere, so this filter is
the second barrier for a wrapped key and the first for a header dict.
"""
import re

from django.views.debug import SafeExceptionReporterFilter

_CREDENTIAL_NAMES = re.compile(r'(?i)\A(?:proxy-)?(?:authorization|x-api-key|api[-_]?key|cookie)\Z')
_BEARER = re.compile(r'(?i)\bbearer\s+\S')
_TRANSPORT_MODULES = frozenset({'http.client', 'urllib.request', 'ssl', 'socket'})
# Nested values deeper than this show the mask: a frame variable cannot make
# the filter recurse without a bound.
_MAX_DEPTH = 6


class InstallationExceptionReporterFilter(SafeExceptionReporterFilter):
    """Filter debug pages and error reports also while ``DEBUG`` is True."""

    def is_active(self, request):
        # Security rule: the sensitive_* decorators must work on the debug page
        # of a local installation, which runs with DEBUG=True.
        return True

    def get_traceback_frame_variables(self, request, tb_frame):
        if tb_frame.f_globals.get('__name__') in _TRANSPORT_MODULES:
            return [(name, self.cleansed_substitute) for name in tb_frame.f_locals]
        return [(name, self._cleanse_value(value, 0))
                for name, value in super().get_traceback_frame_variables(request, tb_frame)]

    def _cleanse_value(self, value, depth):
        try:
            if isinstance(value, str):
                return self.cleansed_substitute if _BEARER.search(value) else value
            if isinstance(value, (bytes, bytearray)):
                return self.cleansed_substitute if _BEARER.search(bytes(value).decode('latin-1')) else value
            if not isinstance(value, (dict, list, tuple)):
                return value
            if depth >= _MAX_DEPTH:
                return self.cleansed_substitute
            if isinstance(value, dict):
                return {key: (self.cleansed_substitute if isinstance(key, str) and _CREDENTIAL_NAMES.match(key)
                              else self._cleanse_value(item, depth + 1))
                        for key, item in value.items()}
            items = [self._cleanse_value(item, depth + 1) for item in value]
            if isinstance(value, tuple) and len(value) == 2 and isinstance(value[0], str) \
                    and _CREDENTIAL_NAMES.match(value[0]):
                # A header pair such as ('Authorization', 'Bearer ...').
                items[1] = self.cleansed_substitute
            return items if isinstance(value, list) else tuple(items)
        except Exception:
            # A value whose type check or iteration fails is not shown.
            return self.cleansed_substitute
