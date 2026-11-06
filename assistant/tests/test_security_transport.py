# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Security regressions of package 5.5: server-side request forgery and transport bounds.

Threat-model row "Records: request to an internal address". Name resolution is
replaced with fixed answers. The transport tests open sockets to a loopback
server of this module only; no test reaches an external host.
"""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import os
import socket
import threading
from unittest.mock import patch

from django.test import SimpleTestCase

from assistant.providers import transport as http
from assistant.providers.base import AdapterError, CancellationToken
from assistant.tests.support_providers import QuietTransportLogs


def answer(*values):
    family = {True: socket.AF_INET6, False: socket.AF_INET}
    return [(family[':' in value], socket.SOCK_STREAM, 6, '', (value, 443)) for value in values]


class AllowlistBypassTests(QuietTransportLogs, SimpleTestCase):
    def refused(self, url, base, resolved=('93.184.216.34',)):
        with patch.object(socket, 'getaddrinfo', return_value=answer(*resolved)):
            with self.assertRaises(AdapterError) as caught:
                http.check_endpoint(url, base)
        return caught.exception.code

    def test_urls_outside_the_entry_are_refused(self):
        base = 'https://models.example.com/v1'
        for url in ('https://models.example.com@evil.example/v1/models',
                    'https://models.example.com/v1@evil.example/models',
                    'https://models.example.com/v10/models',
                    'https://models.example.com.evil.example/v1/models',
                    'https://models.example.com:444/v1/models',
                    'http://models.example.com/v1/models',
                    'https://MODELS.example.com/v2/models'):
            with self.subTest(url=url):
                self.assertEqual(self.refused(url, base), 'endpoint_not_allowed')

    def test_private_answers_are_refused_for_a_public_entry(self):
        base = 'https://models.example.com/v1'
        for address in ('10.0.0.1', '172.16.0.1', '192.168.1.1', '169.254.169.254', '100.64.0.1',
                        '0.0.0.0', '127.0.0.1', '::1', '::', 'fd00::1', 'fe80::1', '::ffff:10.0.0.1',
                        '::ffff:127.0.0.1', '2002:a00:1::'):
            with self.subTest(address=address):
                self.assertEqual(self.refused(base + '/models', base, (address,)), 'endpoint_not_allowed')

    # S-8 (QA id S-7): an address of the NAT64 prefix 64:ff9b::/96 is "global"
    # for the ipaddress module, but a NAT64 gateway translates it to the
    # embedded private IPv4 address (here 10.0.0.1).
    def test_a_nat64_answer_that_embeds_a_private_address_is_refused(self):
        base = 'https://models.example.com/v1'
        for address in ('64:ff9b::a00:1', '64:ff9b::7f00:1', '64:ff9b::a9fe:a9fe', '64:ff9b:1::a00:1',
                        '::a00:1', '::ffff:a00:1', '::ffff:c0a8:101'):
            with self.subTest(address=address):
                self.assertEqual(self.refused(base + '/models', base, (address,)), 'endpoint_not_allowed')

    def test_a_nat64_answer_that_embeds_a_global_address_is_accepted(self):
        base = 'https://models.example.com/v1'
        with patch.object(socket, 'getaddrinfo', return_value=answer('64:ff9b::5db8:d822')):
            http.check_endpoint(base + '/models', base)

    def test_loopback_names_need_loopback_answers_and_odd_spellings_fail_closed(self):
        for url, base, resolved in (
                ('http://localhost:11434/v1/models', 'http://localhost:11434/v1', ('192.168.1.5',)),
                ('http://localhost.:11434/v1/models', 'http://localhost.:11434/v1', ('127.0.0.1',)),
                ('https://localhost./v1/models', 'https://localhost./v1', ('127.0.0.1',)),
                ('http://0.0.0.0:11434/v1/models', 'http://0.0.0.0:11434/v1', ('0.0.0.0',)),
                ('https://0.0.0.0/v1/models', 'https://0.0.0.0/v1', ('0.0.0.0',)),
                ('http://2130706433:11434/v1/models', 'http://2130706433:11434/v1', ('127.0.0.1',)),
                ('https://[::ffff:a00:1]/v1/models', 'https://[::ffff:a00:1]/v1', ('::ffff:10.0.0.1',)),
                ('http://[fe80::1%25eth0]:11434/v1/models', 'http://[fe80::1%25eth0]:11434/v1', ('fe80::1',))):
            with self.subTest(url=url):
                self.assertEqual(self.refused(url, base, resolved), 'endpoint_not_allowed')

    def test_an_ipv6_loopback_literal_may_use_plain_http(self):
        with patch.object(socket, 'getaddrinfo', return_value=answer('::1')):
            http.check_endpoint('http://[::1]:11434/v1/models', 'http://[::1]:11434/v1')

    def test_the_adapter_never_sends_a_path_outside_its_entry(self):
        from assistant.providers.compatible import CompatibleAdapter

        adapter = CompatibleAdapter(base_url='http://127.0.0.1:11434/v1/')
        for url in (adapter.completions_endpoint, adapter.models_endpoint):
            self.assertTrue(url.startswith('http://127.0.0.1:11434/v1/'))
            self.assertNotIn('..', url)


class _Recorder(BaseHTTPRequestHandler):
    """A loopback server: /redirect answers 302, /large a body above the limit, /line one long event."""

    hits = []

    def log_message(self, format, *args):  # noqa: A002 - standard signature
        pass

    def do_GET(self):  # noqa: N802 - standard name
        self.hits.append((self.path, dict(self.headers)))
        if self.path.endswith('/redirect'):
            self.send_response(302)
            self.send_header('Location', '/v1/landed')
            self.send_header('Content-Length', '0')
            self.end_headers()
            return
        if self.path.endswith('/large'):
            body = b'{"data": "' + b'x' * (http.MAX_RESPONSE_BYTES + 10) + b'"}'
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        body = b'{"ok": true}'
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):  # noqa: N802 - standard name
        self.hits.append((self.path, dict(self.headers)))
        length = int(self.headers.get('Content-Length') or 0)
        self.rfile.read(length)
        self.send_response(200)
        self.send_header('Content-Type', 'text/event-stream')
        self.end_headers()
        self.wfile.write(b'data: ' + b'y' * (http.MAX_EVENT_BYTES + 100) + b'\n\n')


class LoopbackTransportTests(QuietTransportLogs, SimpleTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.server = ThreadingHTTPServer(('127.0.0.1', 0), _Recorder)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = f'http://127.0.0.1:{cls.server.server_address[1]}/v1'

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        super().tearDownClass()

    def setUp(self):
        _Recorder.hits.clear()

    def call(self, path, **values):
        return http.HTTPTransport()('GET', self.base + path, headers={'Authorization': 'Bearer synthetic'},
                                    allowed_base=self.base, **values)

    def test_a_redirect_is_not_followed(self):
        response = self.call('/redirect')
        self.assertEqual(response.status, 302)
        self.assertEqual([path for path, _headers in _Recorder.hits], ['/v1/redirect'])

    def test_an_environment_proxy_is_never_used(self):
        proxy = ThreadingHTTPServer(('127.0.0.1', 0), _Recorder)
        address = f'http://127.0.0.1:{proxy.server_address[1]}'
        thread = threading.Thread(target=proxy.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(proxy.server_close)
        self.addCleanup(proxy.shutdown)
        names = ('http_proxy', 'HTTP_PROXY', 'https_proxy', 'HTTPS_PROXY', 'all_proxy', 'ALL_PROXY')
        with patch.dict(os.environ, {**{name: address for name in names}, 'no_proxy': '', 'NO_PROXY': ''}):
            response = self.call('/models')
        self.assertEqual(response.status, 200)
        # The request reached the server directly: a proxy request names the absolute URL.
        self.assertEqual([path for path, _headers in _Recorder.hits], ['/v1/models'])

    def test_a_body_above_the_limit_is_refused(self):
        with self.assertRaises(AdapterError) as caught:
            self.call('/large')
        self.assertEqual(caught.exception.code, 'limit_exceeded')

    def test_an_event_above_the_limit_is_refused(self):
        response = http.HTTPTransport()('POST', self.base + '/chat/completions', headers={}, data={'a': 1},
                                        stream=True, allowed_base=self.base)
        token = CancellationToken()
        with self.assertRaises(AdapterError) as caught:
            list(http.iter_events(response.stream, token, response.stream.deadline))
        response.stream.close()
        self.assertEqual(caught.exception.code, 'limit_exceeded')

    def test_a_request_above_the_limit_never_opens_a_socket(self):
        with self.assertRaises(AdapterError) as caught:
            http.HTTPTransport()('POST', self.base + '/chat/completions', headers={},
                                 data={'text': 'z' * (http.MAX_REQUEST_BYTES + 1)}, allowed_base=self.base)
        self.assertEqual(caught.exception.code, 'limit_exceeded')
        self.assertEqual(_Recorder.hits, [])
