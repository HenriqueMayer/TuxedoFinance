# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Content versions for the assets actually delivered by this installation."""
from hashlib import sha256
from pathlib import Path, PurePosixPath
from functools import cached_property

from django.conf import settings
from django.contrib.staticfiles import finders
from django.contrib.staticfiles.storage import staticfiles_storage
from django.core.exceptions import ImproperlyConfigured
from django.templatetags.static import static


def asset_file(name):
    path = PurePosixPath(name)
    if path.is_absolute() or '..' in path.parts:
        raise ValueError('An asset must use a relative static path.')
    # WhiteNoise serves the collected tree in production. runserver uses the
    # source finders in development; a stale collected directory must not win.
    collected = Path(staticfiles_storage.path(name))
    if not settings.DEBUG and collected.is_file():
        return collected
    source = finders.find(name)
    if source:
        return Path(source)
    raise ImproperlyConfigured(f'Missing frontend asset: {name}')


def _digest(path):
    # Filesystem timestamps can be preserved or have coarse resolution during
    # a rebuild. Reading this small local bundle also handles same-length edits.
    return sha256(path.read_bytes()).hexdigest()[:20]


def asset_digest(name):
    return _digest(asset_file(name))


def asset_url(name):
    url = static(name)
    separator = '&' if '?' in url else '?'
    return f'{url}{separator}v={asset_digest(name)}'


def frontend_revision():
    return FrontendAssetSnapshot().revision


class FrontendAssetSnapshot:
    """Hash each delivered file once in a response, never across requests."""

    def __init__(self):
        self._files = {}
        self._digests = {}

    def file(self, name):
        if name not in self._files:
            self._files[name] = asset_file(name)
        return self._files[name]

    def digest(self, path):
        if path not in self._digests:
            self._digests[path] = _digest(path)
        return self._digests[path]

    def url(self, name):
        url = static(name)
        return f"{url}{'&' if '?' in url else '?'}v={self.digest(self.file(name))}"

    @cached_property
    def revision(self):
        stylesheet = self.file('css/app.css')
        root = stylesheet.parent.parent
        paths = [stylesheet, *sorted((root / 'js').rglob('*.js'))]
        digest = sha256()
        for path in paths:
            digest.update(path.relative_to(root).as_posix().encode())
            digest.update(b'\0')
            digest.update(self.digest(path).encode())
            digest.update(b'\0')
        return digest.hexdigest()[:20]


def request_assets(request):
    if not hasattr(request, 'tuxedo_asset_snapshot'):
        request.tuxedo_asset_snapshot = FrontendAssetSnapshot()
    return request.tuxedo_asset_snapshot
