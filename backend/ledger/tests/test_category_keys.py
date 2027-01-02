"""The keys that a bank or a rule gives, and the category of the owner that each one is."""

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import translation

from ledger import category_keys
from ledger.categories import Category
from ledger.category_importing import import_category_rows, read_category_csv
from ledger.tests.test_suggested_categories import FILES


def owner(name):
    return get_user_model().objects.create_user(name, f"{name}@example.test", "x" * 16)


class CategoryKeyTests(TestCase):
    def found(self, user, key, kind="EXPENSE"):
        return category_keys.find(Category.objects.filter(user=user), key, kind)

    def test_every_key_finds_its_category_in_both_sets_with_the_same_parent(self):
        for name in ("categories.en.csv", "categories.pt-BR.csv"):
            user = owner(name)
            Category.objects.filter(user=user).delete()
            with (FILES / name).open("rb") as handle:
                import_category_rows(user, read_category_csv(handle))
            for key, item in category_keys.KEYS.items():
                with self.subTest(name, key=key):
                    category = self.found(user, key, item.kind)
                    self.assertIn(category.name, item.names)
                    parent = category.parent_category
                    if item.parent is None:
                        self.assertIsNone(parent)
                    else:
                        self.assertIn(parent.name, category_keys.KEYS[item.parent].names)

    def test_the_first_categories_of_a_new_owner_are_found(self):
        for language in ("en", "pt-br"):
            with translation.override(language):
                user = owner(language)
            for key in ("groceries", "dining", "subscriptions", "education", "fitness"):
                with self.subTest(language, key=key):
                    self.assertIsNotNone(self.found(user, key))

    def test_the_name_is_compared_without_case_and_accents(self):
        user = owner("plain")
        pharmacy = Category.objects.create(user=user, name="FARMACIA")
        self.assertEqual(self.found(user, "pharmacy"), pharmacy)

    def test_a_missing_subcategory_gives_its_parent_and_nothing_gives_none(self):
        user = owner("parent")
        self.assertEqual(self.found(user, "fuel").name, "Transportation")
        self.assertIsNone(self.found(user, "pharmacy"))
        self.assertIsNone(self.found(user, ""))

    def test_money_that_comes_in_does_not_take_a_category_of_spending(self):
        user = owner("kind")
        self.assertIsNone(self.found(user, "groceries", "INCOME"))

    def test_a_short_rule_reads_whole_words(self):
        for text, key in (
            ("SUPERMERCADO SOL 12", "groceries"),
            ("UBER *TRIP", "ride-hailing"),
            ("Drogaria da Praça", "pharmacy"),
            ("MERCADO PAGO", ""),
            ("TUBERCULOS LTDA", ""),
        ):
            with self.subTest(text):
                self.assertEqual(category_keys.by_name(text), key)
