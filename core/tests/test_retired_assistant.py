# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Retain historical storage without exposing the removed assistant product."""
from datetime import timedelta
from io import StringIO
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from uuid import uuid4

from django.apps import apps
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import SimpleTestCase, TestCase, TransactionTestCase, override_settings
from django.urls import NoReverseMatch, Resolver404, resolve, reverse
from django.utils import timezone

from scripts.docker_smoke import isolated_environment


MODEL_NAMES = (
    'Conversation', 'Message', 'ProviderConnection', 'AuthorizationAttempt',
    'GenerationRun', 'ActionProposal',
)
LATEST_MIGRATION = ('assistant', '0006_actionproposal')


def historical_graph(registry, user):
    """Synthetic records follow the pre-retirement migration state, not runtime helpers."""
    models = {name: registry.get_model('assistant', name) for name in MODEL_NAMES}
    conversation = models['Conversation'].objects.create(user_id=user.pk, title='Retained synthetic conversation')
    incoming = models['Message'].objects.create(conversation=conversation, role='user', content='Synthetic input')
    outgoing = models['Message'].objects.create(conversation=conversation, role='assistant', content='Synthetic response')
    provider = models['ProviderConnection'].objects.create(
        user_id=user.pk, issuer='https://example.invalid', subject='synthetic-user',
        client_id='synthetic-client', is_active=True, status='ready',
    )
    attempt = models['AuthorizationAttempt'].objects.create(
        user_id=user.pk, connection=provider, session_digest='a' * 64,
        state_digest=uuid4().hex, expires_at=timezone.now() + timedelta(hours=1),
    )
    generation = models['GenerationRun'].objects.create(
        conversation=conversation, connection=provider, input_message=incoming,
        output_message=outgoing, model_slug='synthetic-model', session_digest='a' * 64,
    )
    proposal = models['ActionProposal'].objects.create(
        conversation=conversation, message=outgoing, generation_run=generation,
        session_digest='a' * 64, name='synthetic-action', dependency_digest='b' * 64,
        expires_at=timezone.now() + timedelta(hours=1),
    )
    return {
        'Conversation': [conversation.pk], 'Message': [incoming.pk, outgoing.pk],
        'ProviderConnection': [provider.pk], 'AuthorizationAttempt': [attempt.pk],
        'GenerationRun': [generation.pk], 'ActionProposal': [proposal.pk],
    }


class RetiredAssistantStorageTests(TransactionTestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username='retired-storage-owner')
        self.executor = MigrationExecutor(connection)
        self.historical_apps = self.executor.loader.project_state().apps

    def test_current_migration_preserves_all_historical_tables_and_records(self):
        records = historical_graph(self.historical_apps, self.user)
        before = {
            name: list(apps.get_model('assistant', name).objects.order_by('pk').values())
            for name in MODEL_NAMES
        }
        self.assertEqual(self.executor.loader.graph.leaf_nodes('assistant'), [LATEST_MIGRATION])
        self.assertEqual(self.executor.migration_plan([LATEST_MIGRATION]), [])
        self.assertEqual(len([key for key in self.executor.loader.disk_migrations if key[0] == 'assistant']), 6)
        call_command('migrate', 'assistant', interactive=False, verbosity=0, stdout=StringIO())
        tables = connection.introspection.table_names()
        for name, identifiers in records.items():
            model = apps.get_model('assistant', name)
            with self.subTest(model=name):
                self.assertIn(model._meta.db_table, tables)
                self.assertEqual(list(model.objects.order_by('pk').values()), before[name])
                self.assertEqual(model.objects.filter(pk__in=identifiers).count(), len(identifiers))

    def test_explicit_user_deletion_collects_legacy_relations_only_for_that_owner(self):
        removed = historical_graph(self.historical_apps, self.user)
        other_user = get_user_model().objects.create_user(username='retained-storage-owner')
        retained = historical_graph(self.historical_apps, other_user)

        # Current Django must know legacy foreign keys even though no product
        # route exposes them; otherwise a user deletion fails at the database.
        self.user.delete()
        for name in MODEL_NAMES:
            model = apps.get_model('assistant', name)
            with self.subTest(model=name):
                self.assertFalse(model.objects.filter(pk__in=removed[name]).exists())
                self.assertEqual(model.objects.filter(pk__in=retained[name]).count(), len(retained[name]))
        connection.check_constraints()


@override_settings(DEBUG=False)
class RetiredAssistantRouteTests(TestCase):
    def test_every_archived_route_is_unavailable_for_get_and_post(self):
        identifier = str(uuid4())
        routes = (
            '', 'connections/', 'connections/start/', 'connections/callback/',
            'connections/callback/result/', f'connections/attempts/{identifier}/finish/',
            f'connections/attempts/{identifier}/cancel/', f'connections/{identifier}/authorize/',
            f'connections/{identifier}/activate/', f'connections/{identifier}/disconnect/',
            'context/', 'models/', 'preferences/', 'messages/', f'runs/{identifier}/cancel/',
            f'actions/{identifier}/confirm/', f'actions/{identifier}/cancel/', 'conversations/new/',
            f'{identifier}/', f'{identifier}/export/',
            f'{identifier}/messages/{identifier}/export/', f'{identifier}/delete/',
            f'{identifier}/messages/',
        )
        for authenticated in (False, True):
            if authenticated:
                user = get_user_model().objects.create_user(username='retired-route-owner')
                self.client.force_login(user)
            for route in routes:
                path = '/assistant/' + route
                with self.subTest(path=path, authenticated=authenticated):
                    with self.assertRaises(Resolver404):
                        resolve(path)
                    for method in ('get', 'post'):
                        self.assertEqual(getattr(self.client, method)(path).status_code, 404)
        with self.assertRaises(NoReverseMatch):
            reverse('assistant:index')


class RetiredAssistantConfigurationTests(SimpleTestCase):
    def test_compatibility_app_has_no_startup_hook_or_product_registrations(self):
        from django.apps import AppConfig
        from django.contrib import admin

        config = apps.get_app_config('assistant')
        self.assertEqual(config.__class__.__name__, 'RetiredAssistantConfig')
        self.assertIs(config.__class__.ready, AppConfig.ready)
        self.assertEqual({model.__name__ for model in config.get_models()}, set(MODEL_NAMES))
        self.assertFalse(any(model in admin.site._registry for model in config.get_models()))
        self.assertFalse(any(name.startswith('ASSISTANT_') for name in dir(settings)))
        processors = settings.TEMPLATES[0]['OPTIONS']['context_processors']
        self.assertFalse(any(name.startswith('assistant.') for name in processors))

    def test_legacy_environment_cannot_activate_runtime_or_modify_private_files(self):
        with TemporaryDirectory(prefix='tuxedo-retired-assistant-') as directory:
            root = Path(directory)
            vault = root / 'synthetic-vault'
            vault.mkdir()
            sentinel = vault / 'preserved.bin'
            sentinel.write_bytes(b'Synthetic opaque archive; not a credential.')
            original = sentinel.read_bytes()
            env_file = root / 'legacy.env'
            env_file.write_text(
                'ASSISTANT_OPENAI_AUTH_ENABLED=True\n'
                'ASSISTANT_OPENAI_INFERENCE_ENABLED=True\n'
                f'ASSISTANT_PRIVATE_DIR={vault}\n'
            )
            env_content = env_file.read_bytes()
            env = isolated_environment()
            env.update(
                TUXEDO_DATA_DIR=directory, TUXEDO_ENV_FILE=str(env_file),
                SECRET_KEY='synthetic-retirement-validation', DJANGO_SETTINGS_MODULE='core.settings',
            )
            code = '''
import importlib
import sys
import django
django.setup()
from django.conf import settings
assert not any(name.startswith('ASSISTANT_') for name in dir(settings))
assert not any(name.startswith(('assistant.connections', 'assistant.providers')) for name in sys.modules)
for name in ('assistant.urls', 'assistant.views', 'assistant.connections.oauth', 'assistant.providers.openai'):
    try:
        importlib.import_module(name)
    except ModuleNotFoundError:
        pass
    else:
        raise AssertionError('Removed runtime module is importable: ' + name)
'''
            result = subprocess.run(
                [sys.executable, '-c', code], cwd=settings.BASE_DIR, env=env,
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(sentinel.read_bytes(), original)
            self.assertEqual(list(vault.iterdir()), [sentinel])
            self.assertEqual(env_file.read_bytes(), env_content)
            self.assertFalse((root / 'db.sqlite3').exists())
