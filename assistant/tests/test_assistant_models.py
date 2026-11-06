# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Assistant models of 2.0.0 (package 5.1)."""
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import IntegrityError, connection, transaction
from django.test import TestCase, override_settings
from django.utils import timezone

from assistant import gate
from assistant.models import (
    AssistantSettings, Conversation, GenerationRun, Message, ProviderCredential, ToolInvocation,
)

ENDPOINT = 'http://127.0.0.1:11434/v1'


def conversation_run(user):
    """Build one conversation with one run, as a reply would."""
    conversation = Conversation.objects.create(user=user, title='Synthetic conversation')
    question = Message.objects.create(conversation=conversation, role='user', content='Question')
    run = GenerationRun.objects.create(
        conversation=conversation, input_message=question, model_slug='synthetic-model',
        session_digest='a' * 64, provider='openai', instructions_version=7,
    )
    return conversation, run


class AssistantSettingsTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username='assistant-settings-owner')

    def test_for_user_returns_an_unsaved_instance_without_a_write(self):
        statements = []

        def record(execute, sql, params, many, context):
            statements.append(sql)
            return execute(sql, params, many, context)

        with connection.execute_wrapper(record):
            instance = AssistantSettings.for_user(self.user)

        self.assertIsNone(instance.pk)
        self.assertEqual(instance.user, self.user)
        self.assertFalse(instance.enabled)
        self.assertEqual(instance.excluded_areas, [])
        self.assertFalse(instance.include_notes)
        self.assertEqual([sql for sql in statements
                          if sql.lstrip().upper().startswith(('INSERT', 'UPDATE', 'DELETE'))], [])

    def test_for_user_returns_the_stored_row_of_that_user(self):
        stored = AssistantSettings.objects.create(user=self.user, provider='openai')
        other = get_user_model().objects.create_user(username='assistant-settings-other')

        self.assertEqual(AssistantSettings.for_user(self.user).pk, stored.pk)
        self.assertIsNone(AssistantSettings.for_user(other).pk)

    def test_a_valid_configuration_passes_full_clean(self):
        instance = AssistantSettings(
            user=self.user, enabled=True, provider='openai', model='gpt-synthetic',
            reasoning_effort='medium', temperature=Decimal('0.70'), max_output_tokens=1024,
            monthly_tokens=500, excluded_areas=['goals', 'rates'],
        )

        instance.full_clean()

        self.assertEqual(instance.excluded_areas, ['goals', 'rates'])

    def test_a_value_above_an_installation_limit_is_refused(self):
        instance = AssistantSettings(user=self.user, provider='openai', model='gpt-synthetic')
        instance.max_output_tokens = gate.max_output_tokens() + 1
        instance.monthly_tokens = gate.monthly_tokens() + 1

        with self.assertRaises(ValidationError) as error:
            instance.full_clean()

        self.assertEqual(sorted(error.exception.message_dict),
                         ['max_output_tokens', 'monthly_tokens'])

    def test_zero_tokens_are_refused_and_none_means_the_installation_value(self):
        instance = AssistantSettings(user=self.user, provider='openai', model='gpt-synthetic')
        instance.max_output_tokens = 0

        with self.assertRaises(ValidationError) as error:
            instance.full_clean()

        self.assertIn('max_output_tokens', error.exception.message_dict)
        instance.max_output_tokens = None
        instance.full_clean()
        self.assertEqual(instance.effective_max_output_tokens, gate.max_output_tokens())
        self.assertEqual(instance.effective_monthly_tokens, gate.monthly_tokens())

    def test_a_stored_value_above_a_lowered_installation_limit_stays_bounded(self):
        instance = AssistantSettings(user=self.user, max_output_tokens=4096, monthly_tokens=99)

        with override_settings(ASSISTANT_MAX_OUTPUT_TOKENS=512, ASSISTANT_MONTHLY_TOKENS=50):
            self.assertEqual(instance.effective_max_output_tokens, 512)
            self.assertEqual(instance.effective_monthly_tokens, 50)
            with self.assertRaises(ValidationError):
                instance.full_clean()

    @override_settings(ASSISTANT_COMPATIBLE_ENDPOINTS=(ENDPOINT,))
    def test_a_compatible_endpoint_must_be_on_the_operator_allowlist(self):
        instance = AssistantSettings(user=self.user, provider='compatible',
                                     model='local-synthetic', base_url=f'{ENDPOINT}/')

        instance.full_clean()

        self.assertEqual(instance.base_url, ENDPOINT)
        instance.base_url = 'http://10.0.0.5:11434/v1'
        with self.assertRaises(ValidationError) as error:
            instance.full_clean()
        self.assertIn('base_url', error.exception.message_dict)
        instance.base_url = ''
        with self.assertRaises(ValidationError) as error:
            instance.full_clean()
        self.assertIn('base_url', error.exception.message_dict)

    def test_a_base_url_without_a_compatible_endpoint_is_refused(self):
        instance = AssistantSettings(user=self.user, provider='openai', model='gpt-synthetic',
                                     base_url=ENDPOINT)

        with self.assertRaises(ValidationError) as error:
            instance.full_clean()

        self.assertIn('base_url', error.exception.message_dict)

    def test_a_provider_outside_the_installation_list_is_refused(self):
        instance = AssistantSettings(user=self.user, provider='compatible', base_url=ENDPOINT)

        with self.assertRaises(ValidationError) as error:
            instance.full_clean()

        self.assertIn('provider', error.exception.message_dict)

    def test_an_unknown_data_area_or_a_repeated_one_is_refused(self):
        for value in (['unknown'], ['goals', 'goals'], 'goals', [7]):
            instance = AssistantSettings(user=self.user, excluded_areas=value)
            with self.subTest(value=value), self.assertRaises(ValidationError) as error:
                instance.full_clean()
            self.assertIn('excluded_areas', error.exception.message_dict)

    def test_excluded_areas_are_stored_in_one_stable_order(self):
        instance = AssistantSettings(user=self.user, excluded_areas=['rates', 'accounts'])

        instance.full_clean()

        self.assertEqual(instance.excluded_areas, ['accounts', 'rates'])
        self.assertEqual(tuple(gate.DATA_AREAS),
                         tuple(value for value, _label in AssistantSettings.Area.choices))

    def test_an_unknown_effort_model_or_temperature_is_refused(self):
        cases = {
            'reasoning_effort': {'reasoning_effort': 'fastest'},
            'temperature': {'temperature': Decimal('2.50')},
            'model': {'model': 'a model with space'},
        }
        for field, values in cases.items():
            instance = AssistantSettings(user=self.user, provider='openai', **values)
            with self.subTest(field=field), self.assertRaises(ValidationError) as error:
                instance.full_clean()
            self.assertIn(field, error.exception.message_dict)


class CanSendTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username='assistant-send-owner')
        self.instance = AssistantSettings(
            user=self.user, enabled=True, provider='openai', model='gpt-synthetic',
            privacy_notice_version=gate.PRIVACY_NOTICE_VERSION,
            privacy_acknowledged_at=timezone.now(),
        )
        self.credential = ProviderCredential(owner=self.user, provider='openai',
                                             key_id='a' * 32, ciphertext=b'synthetic')

    def test_a_complete_configuration_with_a_key_can_send(self):
        self.assertEqual(self.instance.blocking_reason(credential=self.credential), '')
        self.assertTrue(self.instance.can_send(credential=self.credential))

    def test_each_missing_condition_has_its_own_code(self):
        cases = (
            ('no_key', {}, None),
            ('disabled', {'enabled': False}, self.credential),
            ('no_provider', {'provider': ''}, self.credential),
            ('no_model', {'model': ''}, self.credential),
            ('privacy_notice', {'privacy_notice_version': 0}, self.credential),
            ('privacy_notice', {'privacy_acknowledged_at': None}, self.credential),
        )
        for code, changes, credential in cases:
            instance = AssistantSettings(
                user=self.user, enabled=self.instance.enabled, provider=self.instance.provider,
                model=self.instance.model,
                privacy_notice_version=self.instance.privacy_notice_version,
                privacy_acknowledged_at=self.instance.privacy_acknowledged_at,
            )
            for field, value in changes.items():
                setattr(instance, field, value)
            with self.subTest(code=code):
                self.assertEqual(instance.blocking_reason(credential=credential), code)
                self.assertFalse(instance.can_send(credential=credential))

    @override_settings(ASSISTANT_ENABLED=False)
    def test_the_installation_gate_blocks_every_user(self):
        self.assertEqual(self.instance.blocking_reason(credential=self.credential),
                         'installation_off')

    def test_a_provider_that_the_installation_dropped_blocks_sending(self):
        with override_settings(ASSISTANT_PROVIDERS=('anthropic',)):
            self.assertEqual(self.instance.blocking_reason(credential=self.credential),
                             'provider_not_allowed')

    @override_settings(ASSISTANT_COMPATIBLE_ENDPOINTS=(ENDPOINT,))
    def test_an_allowed_endpoint_needs_no_key(self):
        self.instance.provider = 'compatible'
        self.instance.base_url = ENDPOINT

        self.assertEqual(self.instance.blocking_reason(credential=None), '')
        self.instance.base_url = 'http://10.0.0.5:11434/v1'
        self.assertEqual(self.instance.blocking_reason(credential=None), 'no_key')


class ToolInvocationTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username='assistant-tool-owner')
        self.conversation, self.run = conversation_run(self.user)

    def test_a_record_holds_the_arguments_and_no_result(self):
        invocation = ToolInvocation.record(
            run=self.run, sequence=1, tool='get_overview',
            arguments={'month': '2026-11', 'basis': 'payment'},
            row_count=3, result_bytes=512, duration_ms=12,
        )

        self.assertEqual(invocation.arguments, '{"basis":"payment","month":"2026-11"}')
        self.assertFalse(invocation.arguments_truncated)
        self.assertEqual(invocation.status, ToolInvocation.Status.OK)
        self.assertEqual(list(self.run.tool_invocations.all()), [invocation])
        self.assertEqual({field.name for field in ToolInvocation._meta.get_fields()}
                         & {'result', 'rows', 'content', 'payload'}, set())

    def test_long_arguments_are_cut_and_marked(self):
        text, truncated = ToolInvocation.normalize_arguments({'q': 'x' * 4096})

        self.assertTrue(truncated)
        self.assertLessEqual(len(text.encode('utf-8')), ToolInvocation.ARGUMENT_LIMIT)
        invocation = ToolInvocation.record(run=self.run, sequence=2, tool='search_transactions',
                                           arguments={'q': 'x' * 4096},
                                           status=ToolInvocation.Status.TIMEOUT,
                                           error_code='timeout')
        self.assertTrue(invocation.arguments_truncated)
        self.assertEqual(invocation.status, 'timeout')

    def test_one_sequence_for_each_run(self):
        ToolInvocation.record(run=self.run, sequence=1, tool='list_accounts')
        _conversation, other_run = conversation_run(self.user)
        ToolInvocation.record(run=other_run, sequence=1, tool='list_accounts')

        with self.assertRaises(IntegrityError), transaction.atomic():
            ToolInvocation.record(run=self.run, sequence=1, tool='list_goals')

    def test_arguments_that_cannot_be_serialized_become_empty_text(self):
        self.assertEqual(ToolInvocation.normalize_arguments({'value': object()}), ('', False))
        self.assertEqual(ToolInvocation.normalize_arguments(None), ('', False))
        self.assertEqual(ToolInvocation.normalize_arguments('{"month":"2026-11"}'),
                         ('{"month":"2026-11"}', False))


class GenerationRunTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username='assistant-run-owner')
        self.conversation, self.run = conversation_run(self.user)

    def test_the_new_fields_have_defaults_and_keep_the_legacy_relation(self):
        self.run.refresh_from_db()

        self.assertEqual(self.run.provider, 'openai')
        self.assertEqual(self.run.instructions_version, 7)
        self.assertEqual((self.run.input_tokens, self.run.output_tokens), (0, 0))
        self.assertEqual(self.run.stop_reason, '')
        self.assertIsNone(self.run.credential)
        self.assertIsNone(self.run.connection)

    def test_a_deleted_credential_keeps_its_runs(self):
        credential = ProviderCredential.objects.create(
            owner=self.user, provider='openai', key_id='a' * 32, ciphertext=b'synthetic')
        self.run.credential = credential
        self.run.save(update_fields=['credential'])

        credential.delete()

        self.run.refresh_from_db()
        self.assertIsNone(self.run.credential)
        self.assertTrue(GenerationRun.objects.filter(pk=self.run.pk).exists())


class UserDeletionTests(TestCase):
    def test_deleting_a_user_deletes_its_assistant_rows_only(self):
        removed = get_user_model().objects.create_user(username='assistant-removed-owner')
        retained = get_user_model().objects.create_user(username='assistant-retained-owner')
        for user in (removed, retained):
            _conversation, run = conversation_run(user)
            ToolInvocation.record(run=run, sequence=1, tool='get_overview')
            AssistantSettings.objects.create(user=user, provider='openai')
            ProviderCredential.objects.create(owner=user, provider='openai', key_id='a' * 32,
                                              ciphertext=b'synthetic')

        removed.delete()

        for model in (AssistantSettings, ProviderCredential, ToolInvocation, GenerationRun,
                      Conversation, Message):
            with self.subTest(model=model.__name__):
                self.assertEqual(model.objects.count(), 1 if model is not Message else 1)
        self.assertEqual(AssistantSettings.objects.get().user, retained)
        self.assertEqual(ProviderCredential.objects.get().owner, retained)
        self.assertEqual(ToolInvocation.objects.get().run.conversation.user, retained)
        connection.check_constraints()
