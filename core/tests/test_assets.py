# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
from hashlib import sha256
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from django.contrib.staticfiles import finders
from django.http import HttpResponse
from django.template import Context, Template
from django.test import RequestFactory, SimpleTestCase, override_settings
from whitenoise.middleware import WhiteNoiseMiddleware

from core.assets import asset_url, frontend_revision, _digest
from core.middleware import FrontendAssetsMiddleware


class FrontendAssetTests(SimpleTestCase):
    def setUp(self):
        self.directory = TemporaryDirectory(prefix='tuxedo-assets-test-')
        self.addCleanup(self.directory.cleanup)
        root = Path(self.directory.name)
        self.source = root / 'source'
        self.collected = root / 'collected'
        for directory in (self.source, self.collected):
            (directory / 'css').mkdir(parents=True)
            (directory / 'js').mkdir()
        self.css = self.source / 'css/app.css'
        self.css.write_text('old')
        (self.source / 'js/navigation.js').write_text('initial JavaScript')
        self.override = override_settings(
            DEBUG=True, STATIC_URL='/static/', STATIC_ROOT=self.collected,
            STATICFILES_DIRS=[self.source],
            STORAGES={
                'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'},
                'staticfiles': {'BACKEND': 'whitenoise.storage.CompressedStaticFilesStorage'},
            },
        )
        self.override.enable()
        self.addCleanup(self.override.disable)
        finders.get_finder.cache_clear()
        self.addCleanup(finders.get_finder.cache_clear)
        self.factory = RequestFactory()

    def test_urls_follow_bytes_even_for_same_length_edit_with_preserved_mtime(self):
        before = asset_url('css/app.css')
        stamp = self.css.stat()
        self.css.write_text('new')
        os.utime(self.css, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
        self.assertNotEqual(asset_url('css/app.css'), before)
        self.assertEqual(asset_url('css/app.css'), '/static/css/app.css?v=' + sha256(b'new').hexdigest()[:20])
        current = asset_url('css/app.css')
        self.css.touch()
        self.assertEqual(asset_url('css/app.css'), current)

    def test_revision_tracks_domain_javascript_and_new_scripts(self):
        before = frontend_revision()
        css_url = asset_url('css/app.css')
        (self.source / 'js/sandbox.js').write_text('new domain JavaScript')
        self.assertNotEqual(frontend_revision(), before)
        self.assertEqual(asset_url('css/app.css'), css_url)

    def test_development_ignores_stale_collected_files(self):
        (self.collected / 'css/app.css').write_text('stale production copy')
        self.assertEqual(asset_url('css/app.css'), '/static/css/app.css?v=' + sha256(b'old').hexdigest()[:20])

    @override_settings(DEBUG=False, WHITENOISE_USE_FINDERS=False, WHITENOISE_AUTOREFRESH=False)
    def test_production_version_matches_bytes_served_by_whitenoise(self):
        served = b'collected CSS from the image build'
        (self.collected / 'css/app.css').write_bytes(served)
        url = asset_url('css/app.css')
        self.assertEqual(url, '/static/css/app.css?v=' + sha256(served).hexdigest()[:20])
        middleware = WhiteNoiseMiddleware(lambda request: HttpResponse(status=404))
        response = middleware(self.factory.get(url))
        try:
            self.assertEqual(response.status_code, 200)
            self.assertEqual(b''.join(response.streaming_content), served)
        finally:
            response.close()

    def test_template_tags_share_the_request_revision(self):
        request = self.factory.get('/')
        request.tuxedo_asset_revision = 'captured-for-this-response'
        rendered = Template('{% load assets %}{% asset_revision %}|{% asset "css/app.css" %}').render(Context({'request': request}))
        self.assertEqual(rendered, 'captured-for-this-response|' + asset_url('css/app.css'))

    def test_legacy_and_old_get_requests_keep_full_html_and_refresh_destination(self):
        middleware = FrontendAssetsMiddleware(lambda request: HttpResponse('<html>complete response</html>'))
        for headers in ({}, {'HTTP_X_TUXEDO_ASSETS': 'old-document'}, {'HTTP_HX_REQUEST': 'true'}):
            with self.subTest(headers=headers):
                response = middleware(self.factory.get('/transactions/?date=2026-04-03', **headers))
                self.assertEqual(response.content, b'<html>complete response</html>')
                self.assertEqual(response['HX-Redirect'], '/transactions/?date=2026-04-03')
                self.assertIn('no-cache', response['Cache-Control'])

    def test_current_document_keeps_htmx_and_post_is_never_redirected_or_repeated(self):
        calls = []

        def view(request):
            calls.append(request.method)
            return HttpResponse('bound invalid form')

        middleware = FrontendAssetsMiddleware(view)
        current = middleware(self.factory.get('/', HTTP_X_TUXEDO_ASSETS=frontend_revision(), HTTP_X_TUXEDO_SHELL='public'))
        self.assertNotIn('HX-Redirect', current)
        self.assertIn('X-Tuxedo-Assets', current['Vary'])
        for headers in ({}, {'HTTP_X_TUXEDO_ASSETS': 'old-document'}):
            response = middleware(self.factory.post('/sandbox/', {'amount': 'invalid'}, **headers))
            self.assertEqual(response.content, b'bound invalid form')
            self.assertNotIn('HX-Redirect', response)
        self.assertEqual(calls, ['GET', 'POST', 'POST'])

    def test_response_shares_file_hashes_and_non_html_never_hashes_assets(self):
        def page(request):
            return HttpResponse(Template(
                '{% load assets %}{% asset_revision %}|{% asset "css/app.css" %}|{% asset "css/app.css" %}'
            ).render(Context({'request': request})))
        middleware = FrontendAssetsMiddleware(page)
        with patch('core.assets._digest', wraps=_digest) as digest:
            first = middleware(self.factory.get('/'))
        paths = [call.args[0] for call in digest.call_args_list]
        self.assertEqual(len(paths), len(set(paths)))
        self.css.write_text('new')
        second = middleware(self.factory.get('/'))
        self.assertNotEqual(first['X-Tuxedo-Assets'], second['X-Tuxedo-Assets'])
        with patch('core.assets._digest', side_effect=AssertionError('Non-HTML must not read assets')):
            response = FrontendAssetsMiddleware(lambda request: HttpResponse('{}', content_type='application/json'))(self.factory.get('/data/'))
        self.assertNotIn('X-Tuxedo-Assets', response)

    def test_shell_transition_requires_full_get_without_replaying_post(self):
        middleware = FrontendAssetsMiddleware(lambda request: HttpResponse('authorized shell'))
        for authenticated, previous in ((True, 'public'), (False, 'private')):
            for method in ('get', 'post'):
                with self.subTest(authenticated=authenticated, method=method):
                    request = getattr(self.factory, method)(
                        '/destination/?month=2026-10', HTTP_X_TUXEDO_ASSETS=frontend_revision(),
                        HTTP_X_TUXEDO_SHELL=previous,
                    )
                    request.user = SimpleNamespace(is_authenticated=authenticated)
                    response = middleware(request)
                    self.assertEqual(response['X-Tuxedo-Shell'], 'private' if authenticated else 'public')
                    if method == 'get':
                        self.assertEqual(response['HX-Redirect'], '/destination/?month=2026-10')
                    else:
                        self.assertNotIn('HX-Redirect', response)

    def test_non_html_and_existing_navigation_contracts_are_preserved(self):
        csv = FrontendAssetsMiddleware(lambda request: HttpResponse('date,amount', content_type='text/csv'))
        self.assertNotIn('HX-Redirect', csv(self.factory.get('/export/')))

        def declared_redirect(request):
            response = HttpResponse('existing flow')
            response['HX-Redirect'] = '/saved-draft/'
            return response

        response = FrontendAssetsMiddleware(declared_redirect)(self.factory.get('/draft/'))
        self.assertEqual(response['HX-Redirect'], '/saved-draft/')

    def test_authenticated_html_is_private_and_not_stored_in_http_caches(self):
        middleware = FrontendAssetsMiddleware(lambda request: HttpResponse('private financial HTML'))
        for request in (self.factory.get('/banking/'), self.factory.post('/transactions/', {'amount': 'invalid'})):
            request.user = SimpleNamespace(is_authenticated=True)
            response = middleware(request)
            for directive in ('no-cache', 'no-store', 'private'):
                self.assertIn(directive, response['Cache-Control'])
            self.assertNotIn('public', response['Cache-Control'])
        public = middleware(self.factory.get('/'))
        self.assertNotIn('no-store', public['Cache-Control'])
        self.assertNotIn('private', public['Cache-Control'])
