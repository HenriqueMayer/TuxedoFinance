# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The Assistant settings page: gate, ownership, actions and secret hygiene."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.db import connection
from django.test import TestCase, TransactionTestCase, override_settings
from django.urls import reverse

from assistant import credentials
from assistant.models import (
    AssistantSettings, Conversation, GenerationRun, Message, ProviderCredential, ToolInvocation,
)
from assistant.providers.base import (
    Capabilities, ErrorEvent, FinalEvent, ModelInfo, TextDelta, UsageEvent,
)

SECRET = 'sk-synthetic-3333333333333333333333333333klmn'
ENDPOINT = 'http://127.0.0.1:11434/v1'


class StubAdapter:
    """A synthetic adapter. No test of this module reaches a provider."""

    provider = 'openai'

    def __init__(self, *, events=None, models=None, failure=None):
        self.events = events if events is not None else (
            TextDelta(text='ready'), UsageEvent(input_tokens=11, output_tokens=2), FinalEvent())
        self.models = models if models is not None else (
            ModelInfo(slug='gpt-synthetic', label='Synthetic'),
            ModelInfo(slug='gpt-synthetic-mini'))
        self.failure = failure
        self.turns = []

    def capabilities(self):
        return Capabilities()

    def list_models(self):
        if self.failure is not None:
            raise self.failure
        return self.models

    def turn(self, request, cancellation):
        self.turns.append(request)
        yield from self.events


class SettingsPageMixin:
    """One signed-in owner, a temporary key file and the main form payload."""

    def setUp(self):
        self.directory = TemporaryDirectory(prefix='tuxedo-assistant-page-')
        self.addCleanup(self.directory.cleanup)
        override = override_settings(
            ASSISTANT_KEY_FILE=Path(self.directory.name) / 'assistant.key')
        override.enable()
        self.addCleanup(override.disable)
        self.user = get_user_model().objects.create_user(
            username='assistant-page-owner', password='synthetic-page-password')
        self.url = reverse('assistant:settings')
        self.client.force_login(self.user)

    def payload(self, **changes):
        """Return a complete POST of the main form."""
        data = {'action': 'save', 'provider': 'openai', 'model': 'gpt-synthetic',
                'reasoning_effort': '', 'temperature': '', 'max_output_tokens': '',
                'monthly_tokens': '', 'enabled': 'on', 'api_key': SECRET,
                'acknowledge_privacy': 'on'}
        data.update(changes)
        return {key: value for key, value in data.items() if value is not None}

    def adapter_patch(self, adapter):
        return patch('assistant.settings_views.get_adapter', return_value=adapter)


class SettingsPageTestCase(SettingsPageMixin, TestCase):
    pass


class StreamingTestCase(SettingsPageMixin, TransactionTestCase):
    """A probe turn must run outside a transaction (providers.base).

    ``TestCase`` keeps each test inside one atomic block, which the adapter
    contract refuses, so these tests use ``TransactionTestCase``.
    """


class AccessTests(SettingsPageTestCase):
    def test_the_page_requires_a_signed_in_user(self):
        self.client.logout()

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse('accounts:login'), response['Location'])
        self.assertEqual(self.client.post(self.url, self.payload()).status_code, 302)
        self.assertFalse(AssistantSettings.objects.exists())

    @override_settings(ASSISTANT_ENABLED=False)
    def test_the_installation_gate_refuses_the_page(self):
        # The route is absent while the gate is off (core.urls). The view check
        # is the second barrier, for a process with a stale URLconf.
        self.assertEqual(self.client.get(self.url).status_code, 404)
        self.assertEqual(self.client.post(self.url, self.payload()).status_code, 404)
        self.assertFalse(AssistantSettings.objects.exists())

    def test_only_the_owner_state_is_shown(self):
        other = get_user_model().objects.create_user(username='assistant-page-other')
        AssistantSettings.objects.create(user=other, provider='anthropic',
                                         model='claude-synthetic')
        credentials.save_api_key(other, 'anthropic', SECRET)

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        content = response.content.decode()
        self.assertNotIn('claude-synthetic', content)
        self.assertNotIn(SECRET[-4:], content)
        self.assertIn('No API key is stored', content)

    def test_a_get_contacts_no_provider_and_writes_nothing(self):
        statements = []

        def record(execute, sql, params, many, context):
            statements.append(sql)
            return execute(sql, params, many, context)

        with patch('assistant.settings_views.get_adapter',
                   side_effect=AssertionError('A GET must not contact a provider.')):
            with connection.execute_wrapper(record):
                response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        writes = [sql for sql in statements
                  if sql.lstrip().upper().startswith(('INSERT', 'UPDATE', 'DELETE'))
                  and '"django_session"' not in sql and '"auth_user"' not in sql]
        self.assertEqual(writes, [])

    def test_an_unknown_action_is_refused(self):
        for action in ('', 'rotate', None):
            with self.subTest(action=action):
                response = self.client.post(self.url, self.payload(action=action))
                self.assertEqual(response.status_code, 400)
        self.assertFalse(AssistantSettings.objects.exists())

    def test_a_post_without_the_csrf_token_is_refused(self):
        client = self.client_class(enforce_csrf_checks=True)
        client.force_login(self.user)

        for action in ('save', 'remove_key', 'delete_all', 'test', 'load_models'):
            with self.subTest(action=action):
                response = client.post(self.url, self.payload(action=action))
                self.assertEqual(response.status_code, 403)
        self.assertFalse(AssistantSettings.objects.exists())
        self.assertFalse(ProviderCredential.objects.exists())

    def test_the_page_offers_only_the_providers_of_the_installation(self):
        with override_settings(ASSISTANT_PROVIDERS=('openai',)):
            content = self.client.get(self.url).content.decode()

        self.assertIn('value="openai"', content)
        self.assertNotIn('value="anthropic"', content)
        # A compatible endpoint without an allowlist entry cannot be used, so
        # it is not offered (assumption A20).
        self.assertNotIn('value="compatible"', content)


class SaveTests(SettingsPageTestCase):
    def test_a_complete_save_stores_the_settings_and_the_key(self):
        response = self.client.post(self.url, self.payload(
            reasoning_effort='medium', temperature='0.7', max_output_tokens='1024',
            monthly_tokens='5000', include_notes='on', excluded_areas=['goals']))

        self.assertRedirects(response, self.url)
        stored = AssistantSettings.objects.get(user=self.user)
        self.assertTrue(stored.enabled)
        self.assertEqual((stored.provider, stored.model), ('openai', 'gpt-synthetic'))
        self.assertEqual(stored.reasoning_effort, 'medium')
        self.assertEqual(str(stored.temperature), '0.70')
        self.assertEqual(stored.max_output_tokens, 1024)
        self.assertTrue(stored.include_notes)
        self.assertEqual(stored.excluded_areas, ['goals'])
        self.assertEqual(stored.privacy_notice_version, 1)
        self.assertIsNotNone(stored.privacy_acknowledged_at)
        credential = ProviderCredential.objects.get(owner=self.user, provider='openai')
        self.assertEqual(credentials.load_api_key(credential).reveal(), SECRET)
        self.assertTrue(stored.can_send(credential=credential))

    def test_the_stored_key_never_reaches_the_page_again(self):
        self.client.post(self.url, self.payload())

        content = self.client.get(self.url).content.decode()

        self.assertNotIn(SECRET, content)
        self.assertNotIn(SECRET[:-4], content)
        self.assertIn(SECRET[-4:], content)  # The hint of the saved key.
        self.assertIn('type="password"', content)
        self.assertIn('autocomplete="off"', content)
        self.assertNotIn(f'value="{SECRET}"', content)

    def test_an_invalid_save_never_renders_the_submitted_key(self):
        response = self.client.post(self.url, self.payload(model='a model with space'))

        self.assertEqual(response.status_code, 200)
        content = response.content.decode()
        self.assertNotIn(SECRET, content)
        self.assertFalse(AssistantSettings.objects.exists())
        self.assertFalse(ProviderCredential.objects.exists())

    def test_enabling_without_a_key_is_a_field_error(self):
        response = self.client.post(self.url, self.payload(api_key=''))

        self.assertEqual(response.status_code, 200)
        self.assertIn('api_key', response.context['form'].errors)
        self.assertFalse(AssistantSettings.objects.exists())

    def test_enabling_needs_the_privacy_notice(self):
        response = self.client.post(self.url, self.payload(acknowledge_privacy=None))

        self.assertEqual(response.status_code, 200)
        self.assertIn('acknowledge_privacy', response.context['form'].errors)
        self.assertFalse(AssistantSettings.objects.exists())

    def test_a_value_above_an_installation_limit_is_a_field_error(self):
        response = self.client.post(self.url, self.payload(
            max_output_tokens='99999999', monthly_tokens='99999999'))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(sorted(response.context['form'].errors),
                         ['max_output_tokens', 'monthly_tokens'])

    def test_a_configuration_without_the_switch_can_be_stored(self):
        response = self.client.post(self.url, self.payload(
            enabled=None, api_key='', acknowledge_privacy=None))

        self.assertRedirects(response, self.url)
        stored = AssistantSettings.objects.get(user=self.user)
        self.assertFalse(stored.enabled)
        self.assertEqual(stored.blocking_reason(credential=None), 'disabled')

    @override_settings(ASSISTANT_COMPATIBLE_ENDPOINTS=(ENDPOINT,))
    def test_an_endpoint_outside_the_allowlist_is_refused(self):
        response = self.client.post(self.url, self.payload(
            provider='compatible', base_url='http://10.0.0.5:11434/v1', api_key=''))

        self.assertEqual(response.status_code, 200)
        self.assertIn('base_url', response.context['form'].errors)
        self.assertFalse(AssistantSettings.objects.exists())

    @override_settings(ASSISTANT_COMPATIBLE_ENDPOINTS=(ENDPOINT,))
    def test_an_allowed_endpoint_needs_no_key(self):
        response = self.client.post(self.url, self.payload(
            provider='compatible', base_url=ENDPOINT, api_key='', model='local-synthetic'))

        self.assertRedirects(response, self.url)
        stored = AssistantSettings.objects.get(user=self.user)
        self.assertEqual(stored.base_url, ENDPOINT)
        self.assertTrue(stored.can_send(credential=None))

    def test_a_second_save_keeps_the_stored_key(self):
        self.client.post(self.url, self.payload())
        credential = ProviderCredential.objects.get(owner=self.user)

        response = self.client.post(self.url, self.payload(api_key='', temperature='1.0'))

        self.assertRedirects(response, self.url)
        self.assertEqual(ProviderCredential.objects.get(owner=self.user).pk, credential.pk)
        self.assertEqual(str(AssistantSettings.objects.get(user=self.user).temperature), '1.00')


class KeyRemovalTests(SettingsPageTestCase):
    def test_removing_the_key_turns_the_assistant_off(self):
        self.client.post(self.url, self.payload())

        response = self.client.post(self.url, {'action': 'remove_key', 'provider': 'openai'})

        self.assertRedirects(response, self.url)
        self.assertFalse(ProviderCredential.objects.filter(owner=self.user).exists())
        self.assertFalse(AssistantSettings.objects.get(user=self.user).enabled)

    def test_removing_a_key_of_another_owner_is_impossible(self):
        other = get_user_model().objects.create_user(username='assistant-remove-other')
        credentials.save_api_key(other, 'openai', SECRET)

        self.client.post(self.url, {'action': 'remove_key', 'provider': 'openai'})

        self.assertTrue(ProviderCredential.objects.filter(owner=other).exists())


class DeleteAllTests(SettingsPageTestCase):
    def test_every_assistant_row_of_that_user_is_deleted(self):
        self.client.post(self.url, self.payload())
        other = get_user_model().objects.create_user(username='assistant-delete-other')
        for user in (self.user, other):
            conversation = Conversation.objects.create(user=user, title='Synthetic')
            question = Message.objects.create(conversation=conversation, role='user',
                                              content='Question')
            run = GenerationRun.objects.create(conversation=conversation, input_message=question,
                                               model_slug='gpt-synthetic', session_digest='a' * 64)
            ToolInvocation.record(run=run, sequence=1, tool='get_overview')
        AssistantSettings.objects.create(user=other, provider='openai')
        credentials.save_api_key(other, 'openai', SECRET)

        response = self.client.post(self.url, {'action': 'delete_all'})

        self.assertRedirects(response, self.url)
        for model, field in ((Conversation, 'user'), (AssistantSettings, 'user'),
                             (ProviderCredential, 'owner')):
            with self.subTest(model=model.__name__):
                self.assertFalse(model.objects.filter(**{field: self.user}).exists())
                self.assertTrue(model.objects.filter(**{field: other}).exists())
        self.assertEqual(ToolInvocation.objects.count(), 1)
        self.assertEqual(GenerationRun.objects.count(), 1)
        self.assertEqual(ToolInvocation.objects.get().run.conversation.user, other)


class TestConnectionTests(StreamingTestCase):
    def setUp(self):
        super().setUp()
        self.client.post(self.url, self.payload())

    def test_one_synthetic_turn_without_tools_reports_the_tokens(self):
        adapter = StubAdapter()

        with self.adapter_patch(adapter):
            response = self.client.post(self.url, self.payload(action='test', api_key=''))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['probe'],
                         {'ok': True, 'code': '', 'message': '',
                          'input_tokens': 11, 'output_tokens': 2})
        self.assertEqual(len(adapter.turns), 1)
        turn = adapter.turns[0]
        self.assertEqual(turn.tools, ())
        self.assertEqual(len(turn.history), 1)
        self.assertEqual(turn.max_output_tokens, 16)
        content = response.content.decode()
        self.assertIn('Tokens used', content)
        # The reply text of the probe is never shown.
        self.assertNotIn('>ready<', content)
        self.assertNotIn(SECRET, content)

    def test_a_provider_rejection_becomes_a_field_error_without_a_retry(self):
        cases = {'unauthorized': 'api_key', 'invalid_model': 'model',
                 'endpoint_not_allowed': 'base_url', 'rate_limited': '__all__'}
        for code, field in cases.items():
            adapter = StubAdapter(events=(ErrorEvent(code),))
            with self.subTest(code=code), self.adapter_patch(adapter) as factory:
                response = self.client.post(self.url, self.payload(action='test', api_key=''))
                self.assertEqual(response.status_code, 200)
                self.assertIn(field, response.context['form'].errors)
                self.assertFalse(response.context['probe']['ok'])
                self.assertEqual(factory.call_count, 1)
                self.assertEqual(len(adapter.turns), 1)

    def test_the_stored_key_is_used_and_never_rendered(self):
        adapter = StubAdapter()

        with self.adapter_patch(adapter) as factory:
            self.client.post(self.url, self.payload(action='test', api_key=''))

        self.assertEqual(factory.call_args.kwargs['api_key'].reveal(), SECRET)
        self.assertEqual(factory.call_args.kwargs['base_url'], '')

    def test_a_test_without_a_provider_or_model_contacts_nobody(self):
        AssistantSettings.objects.filter(user=self.user).update(provider='', model='')
        with patch('assistant.settings_views.get_adapter',
                   side_effect=AssertionError('No provider was chosen.')):
            response = self.client.post(self.url, {'action': 'test', 'provider': '',
                                                   'model': ''})

        self.assertEqual(response.status_code, 200)
        self.assertIn('provider', response.context['form'].errors)
        self.assertIsNone(response.context['probe'])

    def test_a_missing_adapter_shows_the_build_limit(self):
        with patch('assistant.settings_views.get_adapter', side_effect=NotImplementedError):
            response = self.client.post(self.url, self.payload(action='test', api_key=''))

        self.assertEqual(response.status_code, 200)
        self.assertIn('__all__', response.context['form'].errors)
        self.assertIsNone(response.context['probe'])


class LoadModelsTests(SettingsPageTestCase):
    def setUp(self):
        super().setUp()
        self.client.post(self.url, self.payload())

    def test_the_catalogue_of_the_account_becomes_the_model_suggestions(self):
        adapter = StubAdapter()

        with self.adapter_patch(adapter):
            response = self.client.post(self.url, self.payload(action='load_models', api_key=''))

        self.assertEqual(response.status_code, 200)
        content = response.content.decode()
        self.assertIn('<datalist id="assistant-model-options">', content)
        self.assertIn('value="gpt-synthetic-mini"', content)
        self.assertEqual(AssistantSettings.objects.get(user=self.user).model, 'gpt-synthetic')
        self.assertNotIn(SECRET, content)

    def test_a_failure_of_the_catalogue_shows_one_error(self):
        adapter = StubAdapter(failure=RuntimeError(f'key {SECRET} refused'))

        with self.adapter_patch(adapter):
            response = self.client.post(self.url, self.payload(action='load_models', api_key=''))

        self.assertEqual(response.status_code, 200)
        self.assertIn('__all__', response.context['form'].errors)
        # A provider exception text can hold key material.
        self.assertNotIn(SECRET, response.content.decode())

    def test_a_typed_model_outside_the_catalogue_is_accepted_after_validation(self):
        response = self.client.post(self.url, self.payload(model='gpt-typed-synthetic',
                                                           api_key=''))

        self.assertRedirects(response, self.url)
        self.assertEqual(AssistantSettings.objects.get(user=self.user).model,
                         'gpt-typed-synthetic')
