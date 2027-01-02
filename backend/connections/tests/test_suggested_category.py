"""The category that a bank gives is a suggestion in the review, and nothing more."""

from connections.tests.test_api import ConnectionTestCase, row
from ledger.categories import Category
from ledger.models import Transaction
from ledger.statements import ImportedRow


class SuggestedCategoryTests(ConnectionTestCase):
    def setUp(self):
        super().setUp()
        self.groceries = Category.objects.get(user=self.user, name="Groceries")
        self.transport = Category.objects.get(user=self.user, name="Transportation")

    def bring(self, *rows):
        self.bank.found["a"] = list(rows)
        self.read()
        return {item["description"]: item for item in self.review()["rows"]}

    def test_the_bank_suggests_and_nothing_is_recorded(self):
        self.linked(f"account:{self.account.pk}")
        found = self.bring(
            row("1", 3, "-25.50", "Loja Um", category="groceries"),
            row("2", 4, "-30.00", "Loja Dois", category="fuel"),
            row("3", 5, "-9.00", "Loja Tres"),
        )
        self.assertEqual(
            [
                (item["action"], item["category_id"], item["suggested_by"])
                for item in found.values()
            ],
            [
                ("CREATE", self.groceries.pk, "BANK"),
                ("CREATE", self.transport.pk, "BANK"),
                ("", None, ""),
            ],
        )
        self.assertFalse(Transaction.objects.filter(user=self.user).exists())

    def test_the_last_choice_of_the_owner_comes_before_the_bank(self):
        self.record(
            title="Loja Um", amount="10.00", date="2026-09-01", category_id=self.transport.pk
        )
        self.linked(f"account:{self.account.pk}")
        found = self.bring(row("1", 3, "-25.50", "Loja Um", category="groceries"))
        self.assertEqual(found["Loja Um"]["category_id"], self.transport.pk)
        self.assertEqual(found["Loja Um"]["suggested_by"], "OWNER")

    def test_a_short_rule_answers_when_the_bank_does_not(self):
        self.linked(f"account:{self.account.pk}")
        found = self.bring(row("1", 3, "-25.50", "SUPERMERCADO SOL"))
        self.assertEqual(found["SUPERMERCADO SOL"]["suggested_by"], "RULE")
        self.assertEqual(found["SUPERMERCADO SOL"]["category_id"], self.groceries.pk)

    def test_a_decision_of_the_owner_is_not_a_suggestion_and_stays(self):
        self.linked(f"account:{self.account.pk}")
        first = self.bring(row("1", 3, "-25.50", "Loja Um"))["Loja Um"]
        self.decide(
            self.review(),
            {"row_id": first["id"], "action": "CREATE", "category_id": self.transport.pk},
        )
        # The bank says the category only now.
        again = self.bring(row("1", 3, "-25.50", "Loja Um", category="groceries"))["Loja Um"]
        self.assertEqual((again["category_id"], again["suggested_by"]), (self.transport.pk, ""))
        self.assertEqual(ImportedRow.objects.get(pk=first["id"]).bank_category, "groceries")

    def test_a_row_that_waited_without_a_category_takes_the_one_of_the_next_read(self):
        self.linked(f"account:{self.account.pk}")
        self.bring(row("1", 3, "-25.50", "Loja Um"))
        again = self.bring(row("1", 3, "-25.50", "Loja Um", category="groceries"))["Loja Um"]
        self.assertEqual((again["category_id"], again["suggested_by"]), (self.groceries.pk, "BANK"))

    def test_a_new_answer_of_the_bank_replaces_only_its_own_suggestion(self):
        self.linked(f"account:{self.account.pk}")
        self.bring(row("1", 3, "-25.50", "Loja Um", category="groceries"))
        again = self.bring(row("1", 3, "-25.50", "Loja Um", category="transportation"))["Loja Um"]
        self.assertEqual(again["category_id"], self.transport.pk)
        gone = self.bring(row("1", 3, "-25.50", "Loja Um"))["Loja Um"]
        self.assertEqual((gone["action"], gone["suggested_by"]), ("", ""))
