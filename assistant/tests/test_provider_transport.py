# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The bounded transport: endpoint safety, bounds, framing and redaction.

No test in this module resolves a name or opens a socket: ``getaddrinfo`` is
replaced where an endpoint check needs an answer.
"""
import socket
import time
from unittest.mock import patch

from django.test import SimpleTestCase

from assistant.providers import transport as http
from assistant.providers.base import AdapterError, CancellationToken
from assistant.tests.support_providers import (
    API_KEY, QuietTransportLogs, TRANSPORT_LOGGER, FakeStream,
)


def addresses(*values):
    """Return a getaddrinfo answer for the given addresses."""
    return [(socket.AF_INET, socket.SOCK_STREAM, 6, '', (value, 443)) for value in values]


class BaseUrlTests(SimpleTestCase):
    def test_normalization(self):
        cases = {
            'https://models.example.com/v1/': 'https://models.example.com/v1',
            'https://MODELS.example.com/v1': 'https://models.example.com/v1',
            'http://127.0.0.1:11434/v1': 'http://127.0.0.1:11434/v1',
            'https://models.example.com': 'https://models.example.com',
            'ftp://models.example.com/v1': '',
            'https://models.example.com/v1?key=1': '',
            'https://models.example.com/v1#fragment': '',
            '': '',
            None: '',
        }
        for value, expected in cases.items():
            with self.subTest(value=value):
                self.assertEqual(http.normalize_base_url(value), expected)


class EndpointSafetyTests(QuietTransportLogs, SimpleTestCase):
    def check(self, url, base, answer):
        with patch.object(socket, 'getaddrinfo', return_value=answer) as resolve:
            http.check_endpoint(url, base)
        return resolve

    def expect_refusal(self, url, base, answer, code='endpoint_not_allowed'):
        with patch.object(socket, 'getaddrinfo', return_value=answer):
            with self.assertRaises(AdapterError) as refusal:
                http.check_endpoint(url, base)
        self.assertEqual(refusal.exception.code, code)

    def test_an_allowlisted_https_endpoint_that_resolves_globally_is_allowed(self):
        self.check('https://models.example.com/v1/models', 'https://models.example.com/v1',
                   addresses('93.184.216.34'))

    def test_a_loopback_endpoint_may_use_plain_http(self):
        self.check('http://127.0.0.1:11434/v1/models', 'http://127.0.0.1:11434/v1',
                   addresses('127.0.0.1'))

    def test_a_url_outside_the_allowlist_entry_is_refused(self):
        for url in ('https://other.example.com/v1/models',
                    'https://models.example.com/v2/models',
                    'https://models.example.com.evil.test/v1/models',
                    'https://models.example.com/v1x/models'):
            with self.subTest(url=url):
                self.expect_refusal(url, 'https://models.example.com/v1',
                                    addresses('93.184.216.34'))

    def test_plain_http_outside_loopback_is_refused(self):
        self.expect_refusal('http://models.example.com/v1/models',
                            'http://models.example.com/v1', addresses('93.184.216.34'))

    def test_a_name_that_answers_a_private_address_is_refused(self):
        for value in ('10.0.0.5', '127.0.0.1', '169.254.169.254', '192.168.1.1'):
            with self.subTest(address=value):
                self.expect_refusal('https://models.example.com/v1/models',
                                    'https://models.example.com/v1', addresses(value))

    def test_a_loopback_entry_that_answers_another_address_is_refused(self):
        self.expect_refusal('http://localhost:11434/v1/models', 'http://localhost:11434/v1',
                            addresses('93.184.216.34'))

    def test_one_foreign_address_among_several_is_enough_to_refuse(self):
        self.expect_refusal('https://models.example.com/v1/models',
                            'https://models.example.com/v1',
                            addresses('93.184.216.34', '10.1.2.3'))

    def test_a_name_that_does_not_resolve_is_unavailable(self):
        with patch.object(socket, 'getaddrinfo', side_effect=OSError):
            with self.assertRaises(AdapterError) as refusal:
                http.check_endpoint('https://models.example.com/v1/models',
                                    'https://models.example.com/v1')
        self.assertEqual(refusal.exception.code, 'unavailable')

    def test_the_transport_refuses_a_target_it_does_not_know(self):
        for method, url in (('PUT', 'https://api.openai.com/v1/responses'),
                            ('GET', 'http://api.openai.com/v1/models'),
                            ('GET', 'file:///etc/passwd')):
            with self.subTest(method=method, url=url):
                with self.assertRaises(AdapterError) as refusal:
                    http.HTTPTransport()(method, url, headers={})
                self.assertEqual(refusal.exception.code, 'transport_error')

    def test_the_transport_checks_the_endpoint_before_it_opens_a_socket(self):
        with patch.object(socket, 'getaddrinfo', return_value=addresses('10.0.0.5')) as resolve:
            with self.assertRaises(AdapterError) as refusal:
                http.HTTPTransport()('GET', 'https://models.example.com/v1/models', headers={},
                                     allowed_base='https://models.example.com/v1')
        self.assertEqual(refusal.exception.code, 'endpoint_not_allowed')
        self.assertTrue(resolve.called)


class UserAgentTests(QuietTransportLogs, SimpleTestCase):
    """Some gateways refuse the default urllib User-Agent (C2, 2026-11-06).

    Groq's edge answered 403 (Cloudflare error 1010) to ``Python-urllib/3.12``,
    even for the model list, and 401 to the same request with a named client.
    """

    def sent_headers(self, headers):
        captured = {}

        class Opener:
            def open(self, query, timeout):
                captured.update({name.lower(): value for name, value in query.header_items()})
                raise AdapterError('unavailable', stage='request', detail='test')

        with patch.object(http.request, 'build_opener', return_value=Opener()):
            with self.assertRaises(AdapterError):
                http.HTTPTransport()('GET', 'https://api.openai.com/v1/models', headers=headers)
        return captured

    def test_every_request_names_the_client(self):
        self.assertEqual(self.sent_headers({'Authorization': 'Bearer ' + API_KEY})['user-agent'],
                         http.USER_AGENT)
        self.assertFalse(http.USER_AGENT.lower().startswith('python-urllib'))

    def test_an_adapter_header_is_not_replaced(self):
        self.assertEqual(self.sent_headers({'User-Agent': 'Other/1'})['user-agent'], 'Other/1')


class RedactionTests(SimpleTestCase):
    def test_a_credential_never_survives_redaction(self):
        for value in ('Bearer ' + API_KEY, 'x-api-key: ' + API_KEY, 'sk-live-0001',
                      'bearer abc', object()):
            with self.subTest(value=value):
                self.assertEqual(http.redact(value), 'redacted')
        self.assertEqual(http.redact('stage=stream'), 'stage=stream')

    def test_header_names_hold_no_value(self):
        names = http.header_names({'Authorization': 'Bearer ' + API_KEY,
                                   'x-api-key': API_KEY, 'Accept': 'application/json'})
        self.assertEqual(names, 'accept,authorization,x-api-key')
        self.assertNotIn(API_KEY, names)

    def test_a_log_record_holds_only_fixed_values(self):
        with self.assertLogs(TRANSPORT_LOGGER, level='WARNING') as records:
            http.log_failure('unauthorized', status=401, stage='status',
                             detail='Bearer ' + API_KEY)
        self.assertEqual(records.output, [
            'WARNING:assistant.providers.transport:assistant provider transport '
            'code=unauthorized status=401 stage=status detail=redacted'])

    def test_an_unknown_value_becomes_a_fixed_one(self):
        with self.assertLogs(TRANSPORT_LOGGER, level='WARNING') as records:
            http.log_failure(object(), status=9999, stage='x' * 80, detail='y' * 80)
        self.assertIn('code=unknown status=0 stage=other detail=other', records.output[0])


class BoundedJsonTests(QuietTransportLogs, SimpleTestCase):
    def test_a_repeated_key_is_an_invalid_response(self):
        with self.assertRaises(AdapterError) as refusal:
            http.load_json('{"a": 1, "a": 2}')
        self.assertEqual(refusal.exception.code, 'invalid_response')

    def test_a_nonfinite_constant_is_an_invalid_response(self):
        for raw in ('{"a": NaN}', '{"a": Infinity}', '{', b'\xff'):
            with self.subTest(raw=raw):
                with self.assertRaises(AdapterError) as refusal:
                    http.load_json(raw)
                self.assertEqual(refusal.exception.code, 'invalid_response')

    def test_an_oversized_value_exceeds_its_limit(self):
        with self.assertRaises(AdapterError) as refusal:
            http.dump_json({'text': 'x' * 100}, 32)
        self.assertEqual(refusal.exception.code, 'limit_exceeded')
        self.assertEqual(http.dump_json({'a': 1}, 32), '{"a":1}')


class StatusTests(QuietTransportLogs, SimpleTestCase):
    def test_the_status_map(self):
        cases = {401: 'unauthorized', 403: 'permission_denied', 429: 'rate_limited',
                 400: 'request_rejected', 404: 'invalid_model', 500: 'provider_error',
                 503: 'unavailable', 529: 'unavailable', 418: 'request_rejected',
                 0: 'invalid_response'}
        for status, code in cases.items():
            with self.subTest(status=status):
                self.assertEqual(http.status_code(status), code)

    def test_check_content_type(self):
        response = http.TransportResponse(200, content_type='text/html')
        with self.assertRaises(AdapterError) as refusal:
            http.check_content_type(response, 'text/event-stream')
        self.assertEqual(refusal.exception.code, 'invalid_response')


class EventFramingTests(QuietTransportLogs, SimpleTestCase):
    def events(self, payload, **options):
        source = FakeStream(payload, **options)
        return list(http.iter_events(source, CancellationToken(), _future()))

    def test_one_event_can_use_several_data_lines(self):
        self.assertEqual(self.events(b'data: {"a":\ndata: 1}\n\n'), [b'{"a":\n1}'])

    def test_comments_and_names_are_ignored(self):
        payload = b': keep alive\nevent: message_stop\ndata: {"type":"x"}\n\n'
        self.assertEqual(self.events(payload), [b'{"type":"x"}'])

    def test_an_empty_event_block_is_skipped(self):
        self.assertEqual(self.events(b'\n\ndata: first\n\n\ndata: second\n\n'),
                         [b'first', b'second'])

    def test_end_of_file_ends_the_iteration_without_a_value(self):
        self.assertEqual(self.events(b'data: first\n\ndata: second'), [b'first'])

    def test_an_oversized_event_exceeds_its_limit(self):
        payload = b'data: ' + b'x' * (http.MAX_EVENT_BYTES + 8) + b'\n\n'
        with self.assertRaises(AdapterError) as refusal:
            self.events(payload)
        self.assertEqual(refusal.exception.code, 'limit_exceeded')

    def test_a_read_timeout_is_a_timeout(self):
        with self.assertRaises(AdapterError) as refusal:
            self.events(b'', error=TimeoutError())
        self.assertEqual(refusal.exception.code, 'timeout')

    def test_a_closed_socket_after_a_cancel_is_a_cancellation(self):
        cancellation = CancellationToken()
        source = FakeStream(b'data: first\n\n', error=OSError('closed'))
        events = http.iter_events(source, cancellation, _future())
        self.assertEqual(next(events), b'first')
        cancellation.cancel()
        with self.assertRaises(AdapterError) as refusal:
            next(events)
        self.assertEqual(refusal.exception.code, 'cancelled')

    def test_a_closed_socket_without_a_cancel_is_a_transport_failure(self):
        with self.assertRaises(AdapterError) as refusal:
            self.events(b'', error=OSError('closed'))
        self.assertEqual(refusal.exception.code, 'transport_error')

    def test_a_source_that_does_not_answer_bytes_is_an_invalid_response(self):
        class TextSource:
            deadline = None

            def readline(self, limit):
                return 'data: first'

        with self.assertRaises(AdapterError) as refusal:
            list(http.iter_events(TextSource(), CancellationToken(), _future()))
        self.assertEqual(refusal.exception.code, 'invalid_response')

    def test_the_total_deadline_stops_the_iteration(self):
        with self.assertRaises(AdapterError) as refusal:
            list(http.iter_events(FakeStream(b'data: first\n\n'), CancellationToken(), 0))
        self.assertEqual(refusal.exception.code, 'timeout')


class StreamCloseTests(QuietTransportLogs, SimpleTestCase):
    def test_a_cancel_closes_the_stream_through_the_token(self):
        cancellation = CancellationToken()
        stream = http.HTTPStream(_FakeResponse(), cancellation, _future())
        self.assertFalse(stream.closed)
        cancellation.cancel()
        self.assertTrue(stream.closed)

    def test_a_stream_that_opens_after_a_cancel_closes_at_once(self):
        cancellation = CancellationToken()
        cancellation.cancel()
        self.assertTrue(http.HTTPStream(_FakeResponse(), cancellation, _future()).closed)

    def test_a_read_after_the_deadline_is_a_timeout(self):
        stream = http.HTTPStream(_FakeResponse(), CancellationToken(), 0)
        with self.assertRaises(AdapterError) as refusal:
            stream.readline(16)
        self.assertEqual(refusal.exception.code, 'timeout')


class _FakeResponse:
    """A response object without a socket."""

    def __init__(self):
        self.closed = False

    def readline(self, limit):
        return b''

    def read(self, limit):
        return b''

    def close(self):
        self.closed = True


def _future():
    return time.monotonic() + 30


class TransportTargetTests(QuietTransportLogs, SimpleTestCase):
    def test_a_method_outside_get_and_post_is_refused_on_every_target(self):
        with patch.object(socket, 'getaddrinfo', return_value=addresses('127.0.0.1')):
            with self.assertRaises(AdapterError) as refusal:
                http.HTTPTransport()('DELETE', 'http://127.0.0.1:11434/v1/models', headers={},
                                     allowed_base='http://127.0.0.1:11434/v1')
        self.assertEqual(refusal.exception.code, 'transport_error')

    def test_plain_http_without_an_allowlist_entry_is_refused(self):
        with self.assertRaises(AdapterError) as refusal:
            http.HTTPTransport()('GET', 'http://127.0.0.1:11434/v1/models', headers={})
        self.assertEqual(refusal.exception.code, 'transport_error')
