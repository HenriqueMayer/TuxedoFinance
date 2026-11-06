# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Stored credentials and the rotation command (package 5.1)."""
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings

from assistant import credentials, keys
from assistant.models import ProviderCredential

SECRET = 'sk-synthetic-1111111111111111111111111111wxyz'
OTHER_SECRET = 'sk-synthetic-2222222222222222222222222222wxyz'


class CredentialTestCase(TestCase):
    def setUp(self):
        self.directory = TemporaryDirectory(prefix='tuxedo-assistant-credentials-')
        self.addCleanup(self.directory.cleanup)
        override = override_settings(
            ASSISTANT_KEY_FILE=Path(self.directory.name) / 'assistant.key')
        override.enable()
        self.addCleanup(override.disable)
        self.user = get_user_model().objects.create_user(username='assistant-credential-owner')
        self.other = get_user_model().objects.create_user(username='assistant-other-owner')


class SaveAndLoadTests(CredentialTestCase):
    def test_a_saved_key_returns_its_plaintext_and_stores_no_plaintext(self):
        credential = credentials.save_api_key(self.user, 'openai', SECRET)

        self.assertEqual(credentials.load_api_key(credential).reveal(), SECRET)
        self.assertEqual(credential.last_four, SECRET[-4:])
        self.assertEqual(credential.key_id, keys.active_key_id())
        stored = ProviderCredential.objects.get(pk=credential.pk)
        self.assertNotIn(SECRET.encode('ascii'), bytes(stored.ciphertext))
        self.assertNotIn(SECRET, str(stored))
        self.assertNotIn(SECRET, repr(stored))
        self.assertNotIn('ciphertext', repr(stored))
        self.assertEqual({field.name for field in ProviderCredential._meta.get_fields()}
                         & {'api_key', 'secret', 'plaintext', 'token'}, set())

    def test_surrounding_space_of_a_typed_key_is_removed(self):
        credential = credentials.save_api_key(self.user, 'openai', f'  {SECRET} ')

        self.assertEqual(credentials.load_api_key(credential).reveal(), SECRET)
        self.assertEqual(credential.last_four, SECRET[-4:])

    def test_a_replacement_keeps_the_row_and_changes_the_ciphertext(self):
        first = credentials.save_api_key(self.user, 'openai', SECRET)
        ciphertext = bytes(first.ciphertext)

        second = credentials.save_api_key(self.user, 'openai', OTHER_SECRET)

        self.assertEqual(second.pk, first.pk)
        self.assertNotEqual(bytes(second.ciphertext), ciphertext)
        self.assertEqual(credentials.load_api_key(second).reveal(), OTHER_SECRET)
        self.assertEqual(ProviderCredential.objects.filter(owner=self.user).count(), 1)

    def test_one_credential_for_each_owner_and_provider(self):
        credentials.save_api_key(self.user, 'openai', SECRET)
        credentials.save_api_key(self.user, 'anthropic', OTHER_SECRET)
        credentials.save_api_key(self.other, 'openai', OTHER_SECRET)

        self.assertEqual(credentials.credential_for(self.user, 'openai').last_four, SECRET[-4:])
        self.assertEqual(credentials.credential_for(self.user, 'compatible'), None)
        self.assertEqual(ProviderCredential.objects.filter(owner=self.user).count(), 2)
        self.assertEqual(credentials.load_api_key(
            credentials.credential_for(self.other, 'openai')).reveal(), OTHER_SECRET)

    def test_a_row_moved_to_another_owner_cannot_be_read(self):
        credential = credentials.save_api_key(self.user, 'openai', SECRET)
        # A copy of the row under another owner, as a stolen database would
        # allow. The binding of the ciphertext refuses it.
        credential.owner = self.other

        with self.assertRaises(keys.KeyFileError) as error:
            credentials.load_api_key(credential)

        self.assertEqual(error.exception.code, 'decrypt_failed')

    def test_removing_a_credential_deletes_its_ciphertext(self):
        credentials.save_api_key(self.user, 'openai', SECRET)

        self.assertTrue(credentials.remove_credential(self.user, 'openai'))
        self.assertFalse(credentials.remove_credential(self.user, 'openai'))
        self.assertFalse(ProviderCredential.objects.filter(owner=self.user).exists())

    def test_an_invalid_key_is_refused_before_a_row_exists(self):
        with self.assertRaises(keys.KeyFileError) as error:
            credentials.save_api_key(self.user, 'openai', 'with space')

        self.assertEqual(error.exception.code, 'secret_invalid')
        self.assertFalse(ProviderCredential.objects.exists())


class RotationCommandTests(CredentialTestCase):
    def rotate(self, **options):
        output, errors = StringIO(), StringIO()
        call_command('rotate_assistant_key', stdout=output, stderr=errors, **options)
        return output.getvalue() + errors.getvalue()

    def test_a_dry_run_reports_counts_and_writes_nothing(self):
        credential = credentials.save_api_key(self.user, 'openai', SECRET)
        before = self.path_state()

        report = self.rotate(dry_run=True)

        self.assertIn('Credentials to re-encrypt: 1', report)
        self.assertNotIn(SECRET, report)
        self.assertEqual(self.path_state(), before)
        credential.refresh_from_db()
        self.assertEqual(credential.key_id, before[1])

    def test_a_rotation_re_encrypts_every_credential_and_prints_no_key(self):
        first = credentials.save_api_key(self.user, 'openai', SECRET)
        second = credentials.save_api_key(self.other, 'anthropic', OTHER_SECRET)
        previous_key = keys.active_key_id()
        previous_ciphertext = bytes(first.ciphertext)

        report = self.rotate()

        self.assertIn('Credentials re-encrypted: 2 of 2', report)
        for secret in (SECRET, OTHER_SECRET, previous_key):
            self.assertNotIn(secret, report)
        first.refresh_from_db()
        second.refresh_from_db()
        self.assertEqual(first.key_id, keys.active_key_id())
        self.assertNotEqual(first.key_id, previous_key)
        self.assertNotEqual(bytes(first.ciphertext), previous_ciphertext)
        self.assertEqual(credentials.load_api_key(first).reveal(), SECRET)
        self.assertEqual(credentials.load_api_key(second).reveal(), OTHER_SECRET)
        self.assertEqual(set(keys.known_key_ids()), {previous_key, first.key_id})

    def test_a_credential_that_cannot_be_read_keeps_its_row_and_is_reported(self):
        readable = credentials.save_api_key(self.user, 'openai', SECRET)
        broken = credentials.save_api_key(self.other, 'anthropic', OTHER_SECRET)
        ProviderCredential.objects.filter(pk=broken.pk).update(ciphertext=b'damaged value')

        with self.assertRaises(CommandError) as error:
            self.rotate()

        self.assertIn('anthropic:decrypt_failed', str(error.exception))
        self.assertNotIn(SECRET, str(error.exception))
        self.assertTrue(ProviderCredential.objects.filter(pk=broken.pk).exists())
        readable.refresh_from_db()
        self.assertEqual(credentials.load_api_key(readable).reveal(), SECRET)

    def test_a_dry_run_without_a_key_file_reports_the_state(self):
        report = self.rotate(dry_run=True)

        self.assertIn('key_missing', report)
        self.assertIn('Credentials to re-encrypt: 0', report)

    def path_state(self):
        path = Path(self.directory.name) / 'assistant.key'
        return (path.read_bytes() if path.exists() else b'', keys.active_key_id())
