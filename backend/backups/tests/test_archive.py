from django.test import SimpleTestCase

from backups import archive


class ArchiveTests(SimpleTestCase):
    def setUp(self):
        self.code = archive.new_code()
        self.file = archive.pack(b"records" * 100, archive.public_key(self.code))

    def test_the_code_opens_the_backup_as_a_person_types_it(self):
        for typed in (self.code, self.code.lower(), f" {self.code.replace('-', ' ')}\n"):
            self.assertEqual(archive.unpack(self.file, typed), b"records" * 100)
        self.assertNotIn(b"records", self.file)

    def test_a_typing_error_is_not_confused_with_a_damaged_file(self):
        other = "A" if self.code[0] != "A" else "B"
        for typed in (other + self.code[1:], self.code[:-1], "", "ção", self.code + "AAAAAAAA"):
            with self.subTest(typed), self.assertRaises(archive.WrongCode):
                archive.unpack(self.file, typed)

    def test_another_code_does_not_open_it(self):
        with self.assertRaisesMessage(archive.NotABackup, "another code"):
            archive.unpack(self.file, archive.new_code())

    def test_a_changed_or_cut_file_gives_nothing(self):
        middle = len(self.file) // 2
        changed = self.file[:middle] + bytes([self.file[middle] ^ 1]) + self.file[middle + 1 :]
        for content in (changed, self.file[:-1], self.file[:50], self.file[:20], b"", b"PK"):
            with self.subTest(len(content)), self.assertRaises(archive.NotABackup):
                archive.unpack(content, self.code)
