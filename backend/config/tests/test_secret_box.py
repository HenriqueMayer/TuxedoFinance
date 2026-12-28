from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase, override_settings

from config import secret_box
from config.secret_box import SecretLost, seal, unseal


class SecretBoxTests(SimpleTestCase):
    def setUp(self):
        self.file = Path(settings.KEY_FILE).with_name(f"{self._testMethodName}.key")
        override = override_settings(KEY_FILE=self.file)
        override.enable()
        self.addCleanup(override.disable)

    def test_a_secret_opens_only_where_it_was_stored(self):
        sealed = seal("segredo", "bank:1:key")
        self.assertNotIn("segredo", sealed)
        self.assertNotEqual(sealed, seal("segredo", "bank:1:key"))
        self.assertEqual(unseal(sealed, "bank:1:key"), "segredo")
        with self.assertRaises(SecretLost):
            unseal(sealed, "bank:2:key")

    def test_the_key_is_created_once_and_only_its_owner_reads_it(self):
        self.assertFalse(self.file.exists())
        seal("a", "x")
        key = self.file.read_text()
        seal("b", "x")
        self.assertEqual(self.file.read_text(), key)
        self.assertEqual(self.file.stat().st_mode & 0o777, 0o600)

    def test_a_key_that_another_process_created_first_is_the_one(self):
        seal("a", "x")
        key = self.file.read_text()
        secret_box._write([secret_box._new_line()], replace=False)
        self.assertEqual(self.file.read_text(), key)

    def test_without_its_key_or_with_a_change_nothing_opens(self):
        sealed = seal("a", "x")
        for value in ("", "a", "v1:0:0", sealed[:-6] + "AAAA==", sealed.replace("v1", "v2")):
            with self.subTest(value=value), self.assertRaises(SecretLost):
                unseal(value, "x")
        self.file.unlink()
        with self.assertRaises(SecretLost):
            unseal(sealed, "x")

    def test_an_old_key_reads_until_it_is_dropped(self):
        old = seal("a", "x")
        secret_box.add_key()
        new = seal("a", "x")
        self.assertEqual((unseal(old, "x"), unseal(new, "x")), ("a", "a"))
        secret_box.drop_old_keys()
        self.assertEqual(unseal(new, "x"), "a")
        with self.assertRaises(SecretLost):
            unseal(old, "x")
