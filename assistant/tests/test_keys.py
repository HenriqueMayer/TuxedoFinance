# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Key file and authenticated encryption of the stored API keys (package 5.1)."""
import json
import os
from pathlib import Path
import stat
from tempfile import TemporaryDirectory
from uuid import uuid4

from django.test import SimpleTestCase, override_settings

from assistant import keys

SECRET = 'sk-synthetic-0000000000000000000000000000abcd'


class KeyFileTestCase(SimpleTestCase):
    """Each test owns a temporary key file; no test reads the installation one."""

    def setUp(self):
        self.directory = TemporaryDirectory(prefix='tuxedo-assistant-keys-')
        self.addCleanup(self.directory.cleanup)
        self.path = Path(self.directory.name) / 'nested' / 'assistant.key'
        override = override_settings(ASSISTANT_KEY_FILE=self.path)
        override.enable()
        self.addCleanup(override.disable)
        self.user_id = 41
        self.credential_id = uuid4()

    def encrypt(self, plaintext=SECRET, **binding):
        return keys.encrypt_secret(plaintext, **{
            'user_id': self.user_id, 'credential_id': self.credential_id, **binding})


class KeyFileCreationTests(KeyFileTestCase):
    def test_the_first_encryption_creates_an_owner_only_key_file(self):
        previous = os.umask(0o000)  # A permissive process umask must not widen the file.
        self.addCleanup(os.umask, previous)

        key_id, ciphertext = self.encrypt()

        info = self.path.stat()
        self.assertEqual(stat.S_IMODE(info.st_mode), 0o600)
        self.assertEqual(info.st_uid, os.getuid())
        self.assertEqual(keys.active_key_id(), key_id)
        self.assertEqual(len(key_id), 32)
        self.assertNotIn(SECRET.encode('ascii'), ciphertext)
        self.assertNotIn(SECRET.encode('ascii'), self.path.read_bytes())

    def test_reading_never_creates_a_key_file(self):
        with self.assertRaises(keys.KeyFileError) as error:
            keys.active_key_id()

        self.assertEqual(error.exception.code, 'key_missing')
        self.assertFalse(self.path.exists())

    def test_a_second_save_reuses_the_existing_file_and_key(self):
        first_key, _ciphertext = self.encrypt()
        content = self.path.read_bytes()

        second_key, _other = self.encrypt()

        self.assertEqual(second_key, first_key)
        self.assertEqual(self.path.read_bytes(), content)

    def test_a_key_file_with_group_or_world_access_is_refused(self):
        self.encrypt()
        self.path.chmod(0o644)

        with self.assertRaises(keys.KeyFileError) as error:
            keys.active_key_id()

        self.assertEqual(error.exception.code, 'key_permissions')


class RoundTripTests(KeyFileTestCase):
    def test_the_stored_ciphertext_returns_its_plaintext(self):
        key_id, ciphertext = self.encrypt()

        self.assertEqual(keys.decrypt_secret(
            ciphertext, user_id=self.user_id, credential_id=self.credential_id,
            key_id=key_id), SECRET)

    def test_two_ciphertexts_of_one_secret_differ(self):
        # A random nonce for each call: equal keys of two users must not produce
        # equal rows.
        _first, one = self.encrypt()
        _second, other = self.encrypt()

        self.assertNotEqual(one, other)

    def test_another_owner_credential_or_key_cannot_decrypt(self):
        key_id, ciphertext = self.encrypt()
        other_key = keys.add_key()
        cases = {
            'owner': {'user_id': self.user_id + 1, 'credential_id': self.credential_id,
                      'key_id': key_id},
            'credential': {'user_id': self.user_id, 'credential_id': uuid4(),
                           'key_id': key_id},
            'key': {'user_id': self.user_id, 'credential_id': self.credential_id,
                    'key_id': other_key},
        }
        for name, binding in cases.items():
            with self.subTest(binding=name), self.assertRaises(keys.KeyFileError) as error:
                keys.decrypt_secret(ciphertext, **binding)
            self.assertEqual(error.exception.code, 'decrypt_failed')

    def test_changed_ciphertext_is_refused(self):
        key_id, ciphertext = self.encrypt()
        changed = bytearray(ciphertext)
        changed[-1] ^= 0x01

        for value in (bytes(changed), ciphertext[:-1], b'', bytes([9]) + ciphertext[1:]):
            with self.subTest(length=len(value)), self.assertRaises(keys.KeyFileError) as error:
                keys.decrypt_secret(bytes(value), user_id=self.user_id,
                                    credential_id=self.credential_id, key_id=key_id)
            self.assertEqual(error.exception.code, 'decrypt_failed')

    def test_an_unknown_key_id_is_refused_without_a_decryption_attempt(self):
        _key_id, ciphertext = self.encrypt()

        for value in ('0' * 32, 'not-a-key-id', '', None):
            with self.subTest(key_id=value), self.assertRaises(keys.KeyFileError) as error:
                keys.decrypt_secret(ciphertext, user_id=self.user_id,
                                    credential_id=self.credential_id, key_id=value)
            self.assertIn(error.exception.code, {'key_unknown'})

    def test_a_separator_in_an_identifier_is_refused(self):
        with self.assertRaises(keys.KeyFileError) as error:
            self.encrypt(user_id='4|1')

        self.assertEqual(error.exception.code, 'binding_invalid')


class FailClosedTests(KeyFileTestCase):
    def test_a_missing_key_file_fails_closed(self):
        key_id, ciphertext = self.encrypt()
        self.path.unlink()

        with self.assertRaises(keys.KeyFileError) as error:
            keys.decrypt_secret(ciphertext, user_id=self.user_id,
                                credential_id=self.credential_id, key_id=key_id)

        self.assertEqual(error.exception.code, 'key_missing')

    def test_a_replaced_key_file_cannot_decrypt_the_earlier_ciphertext(self):
        key_id, ciphertext = self.encrypt()
        self.path.unlink()
        self.encrypt()  # A new installation key, without the earlier key id.

        with self.assertRaises(keys.KeyFileError) as error:
            keys.decrypt_secret(ciphertext, user_id=self.user_id,
                                credential_id=self.credential_id, key_id=key_id)

        self.assertEqual(error.exception.code, 'key_unknown')

    def test_a_damaged_key_file_fails_closed(self):
        key_id, ciphertext = self.encrypt()
        document = json.loads(self.path.read_text())
        cases = {
            'not json': b'{',
            'wrong version': json.dumps({**document, 'version': 2}).encode(),
            'unknown active': json.dumps({**document, 'active': '1' * 32}).encode(),
            'short key': json.dumps({'version': 1, 'active': key_id,
                                     'keys': {key_id: 'AAAA'}}).encode(),
        }
        for name, content in cases.items():
            self.path.write_bytes(content)
            with self.subTest(case=name), self.assertRaises(keys.KeyFileError) as error:
                keys.decrypt_secret(ciphertext, user_id=self.user_id,
                                    credential_id=self.credential_id, key_id=key_id)
            self.assertEqual(error.exception.code, 'key_invalid')


class RotationTests(KeyFileTestCase):
    def test_a_rotation_keeps_every_earlier_key(self):
        first_key, ciphertext = self.encrypt()

        second_key = keys.add_key()

        self.assertNotEqual(second_key, first_key)
        self.assertEqual(keys.active_key_id(), second_key)
        self.assertEqual(set(keys.known_key_ids()), {first_key, second_key})
        # Ciphertext of the earlier key still decrypts, so a rotation that
        # stops in the middle leaves no unreadable credential.
        self.assertEqual(keys.decrypt_secret(
            ciphertext, user_id=self.user_id, credential_id=self.credential_id,
            key_id=first_key), SECRET)
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o600)
        self.assertEqual(self.encrypt()[0], second_key)

    def test_a_rotation_leaves_no_temporary_key_file(self):
        self.encrypt()
        keys.add_key()

        self.assertEqual(sorted(path.name for path in self.path.parent.iterdir()),
                         ['assistant.key'])


class SecretValidationTests(KeyFileTestCase):
    def test_a_key_with_space_or_control_characters_is_refused(self):
        for value in ('', '   ', 'short', 'with space inside', 'tab\tinside',
                      'line\nbreak', 'x' * (keys.MAX_SECRET_CHARS + 1), None, 42):
            with self.subTest(value=repr(value)[:24]), self.assertRaises(keys.KeyFileError) as error:
                keys.validate_secret(value)
            self.assertEqual(error.exception.code, 'secret_invalid')

    def test_surrounding_space_is_removed(self):
        self.assertEqual(keys.validate_secret(f'  {SECRET}\n'), SECRET)


class RedactionTests(SimpleTestCase):
    def test_credential_carrying_values_are_replaced(self):
        for text in (f'Authorization: Bearer {SECRET}', f'x-api-key: {SECRET}',
                     f'api_key={SECRET}', f'API-Key {SECRET}'):
            with self.subTest(text=text[:16]):
                self.assertNotIn(SECRET, keys.redact(text))
                self.assertIn('[redacted]', keys.redact(text))

    def test_other_text_and_other_types_stay_usable(self):
        self.assertEqual(keys.redact('provider=openai code=unauthorized'),
                         'provider=openai code=unauthorized')
        self.assertEqual(keys.redact(None), '')
