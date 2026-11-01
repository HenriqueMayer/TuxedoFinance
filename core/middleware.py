# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Recover old HTMX documents before they combine new markup with old assets."""
from django.utils.cache import patch_cache_control, patch_vary_headers

from core.assets import request_assets


class FrontendAssetsMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        if not response.get('Content-Type', '').startswith('text/html'):
            return response
        revision = request_assets(request).revision
        authenticated = getattr(getattr(request, 'user', None), 'is_authenticated', False)
        shell = 'private' if authenticated else 'public'
        response['X-Tuxedo-Assets'] = revision
        response['X-Tuxedo-Shell'] = shell
        patch_vary_headers(response, ['X-Tuxedo-Assets', 'X-Tuxedo-Shell'])
        patch_cache_control(response, no_cache=True)
        if authenticated:
            # HTTP/shared caches must not retain financial HTML. Browsers can
            # still keep a frozen document; the workspace reauthorizes BFCache
            # restoration separately instead of treating no-store as a lock.
            patch_cache_control(response, private=True, no_store=True)
        if (request.method == 'GET' and response.status_code == 200
                and (request.headers.get('X-Tuxedo-Assets') != revision
                     or request.headers.get('X-Tuxedo-Shell') != shell)
                and 'HX-Redirect' not in response):
            # Legacy boosted requests deliberately suppress HX-Request. The
            # header is harmless on normal HTML navigation; HTMX follows it
            # with one full GET to the intended URL, updating head and body.
            # A login/logout in another tab can also change the script shell:
            # body-only swaps cannot install the new head. Never replay POSTs.
            response['HX-Redirect'] = request.get_full_path()
        return response
