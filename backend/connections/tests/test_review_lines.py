"""The sheet of the first review: one line for each place, and its choices."""

from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model

from connections.tests.test_approval import REVIEW, ApprovalTestCase, row
from ledger.categories import Category
from ledger.models import Transaction
from ledger.statements import ImportedRow


class LinesTestCase(ApprovalTestCase):
    def lines(self, seen=None):
        return {line["name"]: line for line in (seen or self.preview())["lines"]}

    def pick(self, rows, status=200, **choice):
        response = self.post(
            f"{REVIEW}/choose", {"row_ids": [item["id"] for item in rows], **choice}
        )
        self.assertEqual(response.status_code, status, response.content)
        return response.json()


class GroupTests(LinesTestCase):
    def test_the_rows_of_one_place_are_one_line_with_its_total(self):
        self.bring(row("1", 3, "-50.00", "Padaria Sol 123"), account=self.account)
        self.bring(
            row("2", 4, "-20.00", "PADARIA SOL 456"),
            row("3", 5, "9.00", "Padaria Sol"),
            account=self.other,
        )
        spent, received = sorted(self.preview()["lines"], key=lambda line: Decimal(line["total"]))
        self.assertEqual((spent["total"], len(spent["rows"])), ("-70.00", 2))
        self.assertEqual(
            {item["source"] for item in spent["rows"]}, {"Nubank · Conta", "Inter · Conta"}
        )
        # Money that comes in is another line: its categories are others.
        self.assertEqual((received["total"], received["kind"]), ("9.00", "INCOME"))

    def test_the_installments_of_a_purchase_are_one_line_apart_from_the_shop(self):
        part = {"installments": 4}
        self.bring(
            row("1", 3, "-30.00", "Loja Azul 1/4", installment=1, **part),
            row("2", 9, "-30.00", "Loja Azul 2/4", installment=2, bill_id="b", **part),
            row("3", 4, "-12.00", "Loja Azul"),
            card=self.manual,
            bills={"b": date(2026, 12, 1)},
        )
        lines = self.preview()["lines"]
        self.assertEqual(
            sorted((line["installments"], len(line["rows"])) for line in lines), [(1, 1), (4, 2)]
        )

    def test_what_needs_the_owner_comes_first(self):
        self.bring(
            row("1", 3, "-900.00", "Mercado", category="groceries"),
            row("2", 4, "-1.00", "Maria"),
            account=self.account,
        )
        sections = [(line["name"], line["section"]) for line in self.preview()["lines"]]
        self.assertEqual(sections[0], ("Maria", "needs"))
        self.assertEqual(sections[1][1], "ready")

    def test_a_transfer_is_not_a_line_and_a_refused_one_is(self):
        self.bring(row("1", 4, "-200.00", "Pix enviado"), account=self.account)
        self.bring(row("2", 5, "200.00", "Pix recebido"), account=self.other)
        seen = self.preview()
        self.assertEqual((seen["lines"], len(seen["transfers"])), ([], 1))
        self.pick([{"id": seen["transfers"][0]["row_id"]}], refused=True)
        seen = self.preview()
        self.assertEqual((len(seen["lines"]), seen["transfers"]), (2, []))
        # Another choice, or the next read, does not propose it again.
        self.pick(seen["lines"][0]["rows"], skip=True)
        self.assertEqual({item.refused for item in self.rows()}, {True})
        self.bring(row("1", 4, "-200.00", "Pix enviado"), account=self.account)
        self.assertEqual(self.preview()["transfers"], [])


class KeptRowTests(LinesTestCase):
    """A choice for a place never records a row twice, nor one that can only be left out."""

    def test_a_row_that_is_recorded_already_is_apart_from_its_place(self):
        with self.captureOnCommitCallbacks(execute=True):
            made = self.post(
                "/api/ledger/transactions",
                {
                    "title": "Maria",
                    "amount": "50.00",
                    "category_id": self.market.pk,
                    "instrument": f"account:{self.account.pk}",
                    "date": "2026-11-03",
                },
            )
        self.assertEqual(made.status_code, 200, made.content)
        self.bring(
            row("1", 3, "-50.00", "Maria"), row("2", 9, "-20.00", "Maria"), account=self.account
        )
        found = {line["section"]: line["rows"] for line in self.preview()["lines"]}
        self.assertEqual([item["action"] for item in found["out"]], ["MATCH"])
        self.pick(found["ready"], category_id=self.market.pk)
        self.assertEqual([item.action for item in self.rows()], ["MATCH", "CREATE"])

    def test_a_row_that_can_only_be_left_out_is_apart_from_its_place(self):
        self.bring(
            row("1", 3, "-50.00", "Maria"), row("2", 4, "-20.00", "Maria"), account=self.account
        )
        late = ImportedRow.objects.order_by("date").last()
        ImportedRow.objects.filter(pk=late.pk).update(date=date(2100, 1, 1))
        groups = [[item["id"] for item in line["rows"]] for line in self.preview()["lines"]]
        self.assertEqual(len(groups), 2)
        self.assertIn([late.pk], groups)


class ChooseTests(LinesTestCase):
    def setUp(self):
        super().setUp()
        self.bring(
            row("1", 3, "-50.00", "Maria"), row("2", 4, "-20.00", "Maria"), account=self.account
        )
        self.bring(row("3", 4, "-5.00", "Maria"), account=self.other)

    def maria(self):
        return self.lines()["Maria"]["rows"]

    def test_one_choice_holds_for_every_bank_and_is_checked(self):
        states = self.pick(self.maria(), category_id=self.market.pk)
        self.assertEqual(
            {(item["category_id"], item["checked"]) for item in states}, {(self.market.pk, True)}
        )
        seen = self.preview()
        self.assertEqual((seen["undecided"], self.lines(seen)["Maria"]["section"]), (0, "ready"))
        self.assertFalse(Transaction.objects.exists())

    def test_a_check_keeps_the_choice(self):
        self.pick(self.maria(), category_id=self.market.pk)
        states = self.pick(self.maria(), checked=False)
        self.assertEqual(
            {(item["category_id"], item["checked"]) for item in states}, {(self.market.pk, False)}
        )

    def test_a_line_is_left_out_and_comes_back(self):
        self.pick(self.maria(), skip=True)
        seen = self.preview()
        self.assertEqual((seen["left_out"], self.lines(seen)["Maria"]["section"]), (3, "out"))
        self.pick(self.maria(), category_id=self.market.pk)
        self.assertEqual(self.preview()["records"], 3)

    def test_the_rows_are_of_an_open_review_of_the_owner(self):
        rows = self.maria()
        self.pick(rows, status=400)
        self.pick(rows, status=400, skip=True, category_id=self.market.pk)
        self.pick([{"id": 999999}], status=404, skip=True)
        stranger = get_user_model().objects.create_user("outra", "o@example.test", "x" * 16)
        foreign = Category.objects.filter(user=stranger).first()
        self.pick(rows, status=400, category_id=foreign.pk)
        self.client.force_login(stranger)
        self.pick(rows, status=404, skip=True)
        self.client.logout()
        self.pick(rows, status=401, skip=True)
        self.assertEqual(ImportedRow.objects.exclude(action="").count(), 0)

    def test_the_later_installments_follow_the_choice_of_the_first(self):
        self.bring(
            row("a", 3, "-30.00", "Loja Azul 1/4", installment=1, installments=4),
            row("b", 9, "-30.00", "Loja Azul 2/4", installment=2, installments=4, bill_id="b"),
            card=self.manual,
            bills={"b": date(2026, 12, 1)},
        )
        rows = self.lines()["Loja Azul"]["rows"]
        self.pick(rows, skip=True)
        self.pick(rows, category_id=self.market.pk)
        self.assertEqual(
            [item.action for item in self.rows(batch__card=self.manual)], ["PLAN", "JOIN"]
        )
        self.pick(rows, new_category="shopping")
        self.pick(self.maria(), skip=True)
        self.approve(self.preview())
        self.assertEqual(Transaction.objects.get().category.name, "Shopping")


class NewCategoryTests(LinesTestCase):
    def setUp(self):
        super().setUp()
        Category.objects.filter(user=self.user, name__in=("Housing", "Rent")).delete()
        self.bring(row("1", 3, "-900.00", "Imobiliária", category="rent"), account=self.account)

    def test_a_category_that_does_not_exist_is_proposed_and_made_at_the_approval(self):
        seen = self.preview()
        line = self.lines(seen)["Imobiliária"]
        self.assertEqual((line["section"], line["rows"][0]["new_category"]), ("ready", "rent"))
        self.assertEqual(
            seen["proposed"],
            [{"key": "rent", "name": "Rent", "parent": "Housing", "kind": "EXPENSE"}],
        )
        self.assertEqual(
            seen["new_categories"],
            [{"name": "Housing", "parent": ""}, {"name": "Rent", "parent": "Housing"}],
        )
        self.assertEqual(seen["undecided"], 0)
        self.assertFalse(Category.objects.filter(user=self.user, name="Rent").exists())

        self.approve(seen)
        made = Transaction.objects.get().category
        self.assertEqual((made.name, made.parent_category.name), ("Rent", "Housing"))
        self.assertEqual(made.transaction_type, "EXPENSE")

    def test_another_choice_makes_no_category(self):
        rows = self.lines()["Imobiliária"]["rows"]
        self.pick(rows, category_id=self.market.pk)
        seen = self.preview()
        self.assertEqual((seen["new_categories"], seen["proposed"]), ([], []))

    def test_a_key_that_does_not_exist_or_is_of_income_is_refused(self):
        rows = self.lines()["Imobiliária"]["rows"]
        for key in ("nothing", "salary", "card-payment"):
            self.pick(rows, status=400, new_category=key)

    def test_a_name_that_the_owner_uses_for_income_waits_for_the_owner(self):
        Category.objects.create(user=self.user, name="Rent", transaction_type="INCOME")
        ImportedRow.objects.update(new_category="")
        self.bring(row("1", 3, "-901.00", "Imobiliária", category="rent"), account=self.account)
        self.assertEqual(self.lines()["Imobiliária"]["section"], "needs")

    def test_a_payment_that_was_refused_becomes_a_line(self):
        self.bring(
            row("c", 3, "-100.00", "Padaria", bill_id="b"),
            card=self.manual,
            bills={"b": date(2026, 10, 1)},
        )
        self.bring(
            row("1", 3, "-900.00", "Imobiliária", category="rent"),
            row("p", 5, "-100.00", "Débito", category="card-payment"),
            account=self.account,
        )
        self.pick(self.lines()["Padaria"]["rows"], category_id=self.market.pk)
        seen = self.preview()
        self.assertNotIn("Débito", self.lines(seen))
        self.pick([{"id": seen["payments"][0]["row_id"]}], refused=True)
        seen = self.preview()
        self.assertEqual((seen["payments"], self.lines(seen)["Débito"]["section"]), ([], "needs"))
        self.assertEqual(self.lines(seen)["Débito"]["total"], str(Decimal("-100.00")))

    def test_two_new_categories_share_their_new_parent(self):
        self.bring(row("2", 4, "-90.00", "Luz", category="electricity"), account=self.other)
        self.approve(self.preview())
        self.assertEqual(
            {
                (item.category.name, item.category.parent_category.name)
                for item in Transaction.objects.all()
            },
            {("Rent", "Housing"), ("Electricity", "Housing")},
        )

    def test_a_name_taken_after_the_suggestion_waits_for_the_owner(self):
        Category.objects.create(user=self.user, name="Housing", transaction_type="INCOME")
        seen = self.preview()
        self.assertEqual((seen["undecided"], seen["new_categories"]), (1, []))
        self.assertEqual(self.lines(seen)["Imobiliária"]["section"], "needs")
