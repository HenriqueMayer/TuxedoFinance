# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Historical assistant storage and the 2.0.0 installation gate.

Version 2.0.0 activates the assistant app again (docs/v2/assistant.md). The
retained tables of version 1, the user-deletion relations and the inert legacy
``ASSISTANT_*`` environment variables keep their tests here. The test of the
archived routes became the gate test: the routes exist while
``ASSISTANT_ENABLED`` is true and are absent while it is false.
"""
from contextlib import contextmanager
from datetime import timedelta
import importlib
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
from django.urls import NoReverseMatch, Resolver404, clear_url_caches, resolve, reverse
from django.utils import timezone

from scripts.docker_smoke import isolated_environment


LEGACY_MODEL_NAMES = (
    'Conversation', 'Message', 'ProviderConnection', 'AuthorizationAttempt',
    'GenerationRun', 'ActionProposal',
)
CURRENT_MODEL_NAMES = LEGACY_MODEL_NAMES + (
    'AssistantSettings', 'ProviderCredential', 'ToolInvocation',
)
LATEST_MIGRATION = ('assistant', '0007_assistant_settings_credential_tool_invocation')
MIGRATION_COUNT = 7

# The operator settings of 2.0.0. The version 1 names, for example
# ASSISTANT_PRIVATE_DIR, must stay absent.
CURRENT_SETTING_NAMES = {
    'ASSISTANT_ENABLED', 'ASSISTANT_KNOWN_PROVIDERS', 'ASSISTANT_PROVIDERS',
    'ASSISTANT_COMPATIBLE_ENDPOINTS', 'ASSISTANT_KEY_FILE', 'ASSISTANT_MAX_OUTPUT_TOKENS',
    'ASSISTANT_MONTHLY_TOKENS',
}


def rebuild_core_urls():
    """Build the root URLconf again from the current settings."""
    import core.urls

    clear_url_caches()
    importlib.reload(core.urls)


@contextmanager
def reloaded_core_urls():
    """Build the root URLconf again, so a changed gate changes the routes.

    ``core.urls`` adds the assistant include while the gate is on. That module
    is imported once, so a test that overrides the setting must rebuild it.
    The ``finally`` rebuild runs while a method-level override is still
    active; a test class that overrides the gate therefore also rebuilds the
    URLconf in a cleanup, after the override ends (``AssistantGateRouteTests``).
    """
    rebuild_core_urls()
    try:
        yield
    finally:
        rebuild_core_urls()


def historical_graph(registry, user):
    """Synthetic records follow the pre-retirement migration state, not runtime helpers."""
    models = {name: registry.get_model('assistant', name) for name in LEGACY_MODEL_NAMES}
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


class LegacyAssistantStorageTests(TransactionTestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username='retired-storage-owner')
        self.executor = MigrationExecutor(connection)
        self.historical_apps = self.executor.loader.project_state().apps

    def test_current_migration_preserves_all_historical_tables_and_records(self):
        records = historical_graph(self.historical_apps, self.user)
        before = {
            name: list(apps.get_model('assistant', name).objects.order_by('pk').values())
            for name in LEGACY_MODEL_NAMES
        }
        self.assertEqual(self.executor.loader.graph.leaf_nodes('assistant'), [LATEST_MIGRATION])
        self.assertEqual(self.executor.migration_plan([LATEST_MIGRATION]), [])
        self.assertEqual(len([key for key in self.executor.loader.disk_migrations
                              if key[0] == 'assistant']), MIGRATION_COUNT)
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
        for name in LEGACY_MODEL_NAMES:
            model = apps.get_model('assistant', name)
            with self.subTest(model=name):
                self.assertFalse(model.objects.filter(pk__in=removed[name]).exists())
                self.assertEqual(model.objects.filter(pk__in=retained[name]).count(), len(retained[name]))
        connection.check_constraints()


@override_settings(DEBUG=False)
class AssistantGateRouteTests(TestCase):
    """The installation gate decides whether the assistant routes exist (A19)."""

    def setUp(self):
        # Cleanups run after a method-level override_settings ends, so this
        # rebuild uses the real gate. Later tests then do not depend on the
        # order in which the test runner runs this class.
        self.addCleanup(rebuild_core_urls)

    def test_the_settings_route_exists_while_the_gate_is_on(self):
        with reloaded_core_urls():
            match = resolve('/assistant/settings/')

            self.assertEqual(match.view_name, 'assistant:settings')
            self.assertEqual(reverse('assistant:settings'), '/assistant/settings/')

    @override_settings(ASSISTANT_ENABLED=False)
    def test_no_assistant_route_exists_while_the_gate_is_off(self):
        with reloaded_core_urls():
            user = get_user_model().objects.create_user(username='gate-off-owner')
            for authenticated in (False, True):
                if authenticated:
                    self.client.force_login(user)
                for route in ('settings/', '', 'conversations/new/', f'{uuid4()}/'):
                    path = '/assistant/' + route
                    with self.subTest(path=path, authenticated=authenticated):
                        with self.assertRaises(Resolver404):
                            resolve(path)
                        for method in ('get', 'post'):
                            self.assertEqual(getattr(self.client, method)(path).status_code, 404)
            with self.assertRaises(NoReverseMatch):
                reverse('assistant:settings')

    def test_the_removed_version_1_routes_stay_unavailable(self):
        identifier = str(uuid4())
        archived = (
            'connections/', 'connections/start/', 'connections/callback/',
            f'connections/{identifier}/authorize/', 'context/', 'models/', 'preferences/',
            f'actions/{identifier}/confirm/', f'runs/{identifier}/cancel/',
        )
        with reloaded_core_urls():
            self.client.force_login(get_user_model().objects.create_user(username='archived-owner'))
            for route in archived:
                path = '/assistant/' + route
                with self.subTest(path=path):
                    with self.assertRaises(Resolver404):
                        resolve(path)
                    self.assertEqual(self.client.get(path).status_code, 404)

    def test_the_settings_page_needs_a_signed_in_owner_and_shows_only_that_owner(self):
        with reloaded_core_urls():
            url = reverse('assistant:settings')
            anonymous = self.client.get(url)

            self.assertEqual(anonymous.status_code, 302)
            self.assertIn(reverse('accounts:login'), anonymous['Location'])

            owner = get_user_model().objects.create_user(username='gate-page-owner')
            other = get_user_model().objects.create_user(username='gate-page-other')
            settings_model = apps.get_model('assistant', 'AssistantSettings')
            settings_model.objects.create(user=other, provider='anthropic',
                                          model='claude-synthetic-only-of-other')
            self.client.force_login(owner)

            response = self.client.get(url)

            self.assertEqual(response.status_code, 200)
            self.assertNotIn('claude-synthetic-only-of-other', response.content.decode())
            # A page load creates no row for its own owner.
            self.assertEqual(settings_model.objects.filter(user=owner).count(), 0)


class AssistantConfigurationTests(SimpleTestCase):
    def test_the_active_app_has_no_startup_hook_and_no_admin_registration(self):
        from django.apps import AppConfig
        from django.contrib import admin

        config = apps.get_app_config('assistant')
        self.assertEqual(config.__class__.__name__, 'AssistantConfig')
        self.assertEqual(config.label, 'assistant')
        self.assertEqual(config.verbose_name, 'Assistant')
        # No ready hook: startup must not read the database or the key file.
        self.assertIs(config.__class__.ready, AppConfig.ready)
        self.assertEqual({model.__name__ for model in config.get_models()},
                         set(CURRENT_MODEL_NAMES))
        self.assertFalse(any(model in admin.site._registry for model in config.get_models()))
        processors = settings.TEMPLATES[0]['OPTIONS']['context_processors']
        self.assertFalse(any(name.startswith('assistant.') for name in processors))

    def test_only_the_version_2_operator_settings_exist(self):
        self.assertEqual({name for name in dir(settings) if name.startswith('ASSISTANT_')},
                         CURRENT_SETTING_NAMES)
        self.assertTrue(settings.ASSISTANT_ENABLED)
        self.assertEqual(settings.ASSISTANT_COMPATIBLE_ENDPOINTS, ())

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
            # The legacy variables stay inert: they create no setting, they
            # import no removed module and they open no private directory.
            # Startup creates no key file and no database.
            code = '''
import importlib
import sys
import django
django.setup()
from django.conf import settings
legacy = {'ASSISTANT_PRIVATE_DIR', 'ASSISTANT_OPENAI_AUTH_ENABLED',
          'ASSISTANT_OPENAI_INFERENCE_ENABLED'}
assert not legacy & set(dir(settings))
assert not any(name.startswith('assistant.connections') for name in sys.modules)
for name in ('assistant.connections.oauth', 'assistant.connections.vault'):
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
            self.assertFalse((root / 'assistant.key').exists())
