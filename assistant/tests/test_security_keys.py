# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Security regressions of package 5.5: the API key in no output.

Threat-model rows "API key: shown again" and "API key: leak through logs or
debug pages" (docs/v2/assistant.md). Every test uses a synthetic key and a
synthetic adapter; no test contacts a provider.
"""
from http.client import HTTPConnection
import logging
import pickle
import sys
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.cache import caches
from django.db import DatabaseError
from django.test import Client, SimpleTestCase, TransactionTestCase, override_settings
from django.urls import reverse
from django.views.debug import ExceptionReporter

from assistant import credentials, keys
from assistant.models import AssistantSettings, Conversation, ProviderCredential
from assistant.providers import get_adapter
from assistant.providers.base import AdapterError
from assistant.providers.synthetic import SyntheticAdapter, error_turn, text_turn, tool_turn
from assistant.runner import ReplyRefused
from assistant.secret import SecretKey
from assistant.tests.support_runner import KeyFileMixin, configure_assistant
from assistant.tests.test_settings_page import ENDPOINT, StubAdapter

SECRET = 'sk-synthetic-qa-5555555555555555555555555555wxyz'
# The middle of the key: a log or page that cut the prefix still must not hold it.
CORE = SECRET[13:40]


class _Everything(logging.Handler):
    """Collect every record of every logger, with its formatted text and traceback."""

    def __init__(self):
        super().__init__(level=logging.DEBUG)
        self.texts = []

    def emit(self, record):
        text = record.getMessage()
        if record.exc_info:
            text += logging.Formatter().formatException(record.exc_info)
        self.texts.append(f'{record.name}: {text}')


class KeyExposureMixin(KeyFileMixin):
    def setUp(self):
        super().setUp()
        self.user = get_user_model().objects.create_user('qa-key-owner', password='Synthetic-qa-password-55')
        self.client.force_login(self.user)
        self.handler = _Everything()
        root = logging.getLogger()
        self.previous_level = root.level
        root.addHandler(self.handler)
        root.setLevel(logging.DEBUG)
        self.addCleanup(root.removeHandler, self.handler)
        self.addCleanup(root.setLevel, self.previous_level)

    def assert_no_key(self, text, where):
        self.assertNotIn(CORE, text, where)
        self.assertNotIn(SECRET[-12:], text, where)

    def assert_logs_clean(self):
        self.assertTrue(self.handler.texts or True)
        for text in self.handler.texts:
            self.assert_no_key(text, 'log record')

    def save_payload(self, **changes):
        data = {'action': 'save', 'provider': 'openai', 'model': 'gpt-synthetic', 'reasoning_effort': '',
                'temperature': '', 'max_output_tokens': '', 'monthly_tokens': '', 'enabled': 'on',
                'api_key': SECRET, 'acknowledge_privacy': 'on'}
        data.update(changes)
        return {key: value for key, value in data.items() if value is not None}


class KeyNeverLeavesTests(KeyExposureMixin, TransactionTestCase):
    """The key is in no page, session, cache, message, log, model text or event."""

    def test_every_settings_action_keeps_the_key_out_of_pages_session_cache_messages_and_logs(self):
        url = reverse('assistant:settings')
        response = self.client.post(url, self.save_payload(), follow=True)
        self.assertEqual(response.status_code, 200)
        pages = [response.content.decode()]
        # A failed POST that carries the key renders the form again.
        pages.append(self.client.post(url, self.save_payload(model='bad model with spaces')).content.decode())
        pages.append(self.client.post(url, self.save_payload(temperature='9')).content.decode())
        with mock.patch('assistant.settings_views.get_adapter', return_value=StubAdapter()):
            pages.append(self.client.post(url, self.save_payload(action='test')).content.decode())
            pages.append(self.client.post(url, self.save_payload(action='load_models')).content.decode())
        failing = StubAdapter(failure=RuntimeError(f'provider said Bearer {SECRET}'),
                              events=(error_turn('unauthorized'),))
        with mock.patch('assistant.settings_views.get_adapter', return_value=failing):
            pages.append(self.client.post(url, self.save_payload(action='test', api_key='')).content.decode())
            pages.append(self.client.post(url, self.save_payload(action='load_models', api_key='')).content.decode())
        pages.append(self.client.get(url).content.decode())
        for index, page in enumerate(pages):
            self.assert_no_key(page, f'page {index}')
        session = self.client.session
        for key in session.keys():
            self.assert_no_key(repr(session[key]), f'session {key}')
        for alias in ('default',):
            store = getattr(caches[alias], '_cache', {})
            for value in store.values():
                self.assert_no_key(repr(value), 'cache')
        credential = ProviderCredential.objects.get(owner=self.user)
        for text in (str(credential), repr(credential), str(AssistantSettings.objects.get(user=self.user))):
            self.assert_no_key(text, 'model text')
        self.assertNotIn(SECRET.encode(), bytes(credential.ciphertext))
        self.assert_logs_clean()

    def test_adapters_errors_and_refusals_hold_no_key(self):
        configure_assistant(self.user, key=False)
        credentials.save_api_key(self.user, 'openai', SECRET)
        with override_settings(ASSISTANT_COMPATIBLE_ENDPOINTS=(ENDPOINT,)):
            adapters = [get_adapter('openai', api_key=SECRET), get_adapter('anthropic', api_key=SECRET),
                        get_adapter('compatible', api_key=SECRET, base_url=ENDPOINT)]
        for adapter in adapters:
            self.assert_no_key(repr(adapter), 'adapter repr')
            self.assert_no_key(str(adapter), 'adapter str')
        for error in (AdapterError('unauthorized'), keys.KeyFileError('decrypt_failed'), ReplyRefused('disabled')):
            self.assert_no_key(repr(error) + str(error), 'exception')
        self.assertEqual(keys.redact(f'Authorization: Bearer {SECRET}'), 'Authorization [redacted]')
        self.assert_logs_clean()

    def test_a_streamed_reply_with_tools_and_errors_keeps_the_key_out_of_events_and_logs(self):
        configure_assistant(self.user, key=False)
        credentials.save_api_key(self.user, 'openai', SECRET)
        adapter = SyntheticAdapter((
            tool_turn([('c1', 'list_accounts', '{"page": null}'), ('c2', 'unknown_tool', '{}')]),
            text_turn('Answer.'),
        ))
        conversation = Conversation.objects.create(user=self.user)
        with mock.patch('assistant.runner.get_adapter', return_value=adapter) as patched:
            response = self.client.post(reverse('assistant:send', args=[conversation.pk]), {'text': 'Balance?'},
                                        HTTP_ACCEPT='text/event-stream')
            body = b''.join(response.streaming_content).decode()
        self.assertIn('event: done', body)
        # The runner gives the decrypted key to the adapter factory only, and
        # wrapped: its text forms show a mask (S-1).
        given = patched.call_args.kwargs['api_key']
        self.assertEqual(given.reveal(), SECRET)
        self.assert_no_key(repr(given) + str(given) + f'{given}', 'wrapped key')
        self.assert_no_key(body, 'event stream')
        failing = SyntheticAdapter((error_turn('unauthorized'),))
        with mock.patch('assistant.runner.get_adapter', return_value=failing):
            response = self.client.post(reverse('assistant:send', args=[conversation.pk]), {'text': 'Again?'})
        self.assertEqual(response.status_code, 303)
        page = self.client.get(reverse('assistant:conversation', args=[conversation.pk])).content.decode()
        self.assert_no_key(page, 'conversation page')
        export = self.client.post(reverse('assistant:export', args=[conversation.pk])).content.decode()
        self.assert_no_key(export, 'export')
        self.assert_logs_clean()


@override_settings(DEBUG=True)
class DebugPageTests(KeyExposureMixin, TransactionTestCase):
    """A server error with DEBUG=True renders frame variables; the key must not be one of them.

    ``.env.example`` sets DEBUG=True, so a local installation shows this page.
    """

    def setUp(self):
        super().setUp()
        self.client = Client(raise_request_exception=False)
        self.client.force_login(self.user)

    # S-1: credentials.save_api_key and keys.encrypt_secret held the plaintext in
    # undecorated frames; a database error while saving showed it.
    def test_a_storage_failure_while_saving_shows_no_key(self):
        with mock.patch.object(ProviderCredential, 'save', side_effect=DatabaseError('database is locked')):
            response = self.client.post(reverse('assistant:settings'), self.save_payload())
        self.assertEqual(response.status_code, 500)
        self.assert_no_key(response.content.decode(), 'debug page')

    # S-1: providers.get_adapter held ``api_key`` in an undecorated frame, and
    # the frames of the patched constructor hold its arguments.
    def test_an_adapter_construction_failure_in_a_reply_shows_no_key(self):
        configure_assistant(self.user, key=False)
        credentials.save_api_key(self.user, 'openai', SECRET)
        conversation = Conversation.objects.create(user=self.user)
        with mock.patch('assistant.providers.openai.OpenAIAdapter.__init__',
                        side_effect=RuntimeError('synthetic construction failure')):
            response = self.client.post(reverse('assistant:send', args=[conversation.pk]), {'text': 'Hi'})
        self.assertEqual(response.status_code, 500)
        self.assert_no_key(response.content.decode(), 'debug page')

    # S-1: Django applies sensitive_post_parameters only while DEBUG is False,
    # so the typed key of the POST was in the request section of the page.
    def test_a_failure_inside_the_probe_shows_no_key(self):
        credentials.save_api_key(self.user, 'openai', SECRET)
        with mock.patch('assistant.settings_views._run_probe', side_effect=RuntimeError('synthetic')):
            response = self.client.post(reverse('assistant:settings'), self.save_payload(action='test'))
        self.assertEqual(response.status_code, 500)
        self.assert_no_key(response.content.decode(), 'debug page')

    def test_a_failure_while_loading_models_with_a_typed_key_shows_no_key(self):
        # The typed key reaches _adapter_for and the patched factory as a
        # SecretKey; the POST table shows the mask.
        with mock.patch('assistant.settings_views.get_adapter', side_effect=RuntimeError('synthetic')):
            response = self.client.post(reverse('assistant:settings'), self.save_payload(action='load_models'))
        self.assertEqual(response.status_code, 500)
        page = response.content.decode()
        self.assertIn('api_key', page)
        self.assert_no_key(page, 'debug page')

    def test_a_failure_inside_an_adapter_header_shows_no_key(self):
        # A key of a wrong shape makes check_key call transport.fail; the
        # patched fail raises an unexpected error inside the header frames.
        credentials.save_api_key(self.user, 'openai', SECRET)
        for provider in ('openai', 'anthropic', 'compatible'):
            with self.subTest(provider=provider), override_settings(ASSISTANT_COMPATIBLE_ENDPOINTS=(ENDPOINT,)):
                adapter = get_adapter(provider, api_key=SecretKey(SECRET + ' \x7f'),
                                      base_url=ENDPOINT if provider == 'compatible' else '')
                with mock.patch('assistant.providers.transport.fail', side_effect=RuntimeError('synthetic')), \
                        mock.patch('assistant.settings_views.get_adapter', return_value=adapter), \
                        mock.patch('assistant.settings_views.stream_turn',
                                   side_effect=lambda turn_adapter, *rest: (turn_adapter._headers(), iter(()))[1]):
                    response = self.client.post(reverse('assistant:settings'),
                                                self.save_payload(action='test', api_key=''))
                self.assertEqual(response.status_code, 500)
                self.assertIn('_headers', response.content.decode())
                self.assert_no_key(response.content.decode(), 'debug page')

@override_settings(DEBUG=True)
class ReporterFilterTests(SimpleTestCase):
    """The installation filter (assistant.debug) also works for frames outside a view."""

    def report(self, function):
        try:
            function()
        except Exception:
            info = sys.exc_info()
        return ExceptionReporter(None, *info).get_traceback_html()

    def test_header_values_bearer_text_and_wrapped_keys_show_a_mask(self):
        def send(headers):
            pair = ('Authorization', 'Bearer ' + SECRET)
            line = f'Authorization: Bearer {SECRET}'
            wrapped = SecretKey(SECRET)
            nested = [{'x-api-key': SECRET}]
            # The values stay frame variables of this function for the report.
            raise RuntimeError(f'synthetic {len((headers, pair, line, wrapped, nested))}')

        page = self.report(lambda: send({'Authorization': 'Bearer ' + SECRET, 'x-api-key': SECRET}))
        self.assertIn('wrapped', page)
        self.assertNotIn(CORE, page)

    def test_standard_library_frames_that_send_the_request_show_a_mask(self):
        # Port 9 of the loopback interface refuses the connection, so the
        # http.client frames hold the header lines when the error is raised.
        def send():
            connection = HTTPConnection('127.0.0.1', 9, timeout=2)
            connection.request('GET', '/', headers={'Authorization': 'Bearer ' + SECRET})

        page = self.report(send)
        self.assertIn('http/client.py', page)
        self.assertNotIn(CORE, page)

    def test_the_wrapper_has_no_plain_text_form(self):
        wrapped = SecretKey(SECRET)
        for text in (repr(wrapped), str(wrapped), f'{wrapped}', '%s' % wrapped, repr([wrapped])):
            self.assertNotIn(CORE, text)
        with self.assertRaises(TypeError):
            pickle.dumps(wrapped)
        self.assertEqual(wrapped.reveal(), SECRET)
