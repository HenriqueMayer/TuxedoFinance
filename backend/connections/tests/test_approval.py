"""One approval for every open review of the connected banks."""

from datetime import date, timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model

from banking.models import Bank, BankAccount, BankTransfer, CardInvoice, InvoicePayment
from connections.models import BankBill, Connection, LinkedAccount
from ledger import bank_rows
from ledger.bank_rows import BankRow
from ledger.categories import Category
from ledger.models import Transaction
from ledger.statements import ImportBatch, ImportedRow
from ledger.tests.test_import_api import IMPORTS, ImportTestCase

REVIEW = "/api/connections/review"
SINCE = date(2026, 11, 2)


def row(key, day, amount, description="Loja", **changes):
    return BankRow(key, date(2026, 11, day), Decimal(amount), description, **changes)


class ApprovalTestCase(ImportTestCase):
    """Two accounts and one card. The bank is read from 2 November, and today is the 10th."""

    def setUp(self):
        super().setUp()
        BankAccount.objects.filter(pk=self.account.pk).update(opening_date=SINCE)
        self.account.refresh_from_db()
        self.other = BankAccount.objects.create(
            user=self.user,
            bank=Bank.objects.create(user=self.user, name="Inter"),
            name="Conta",
            opening_balance=Decimal("100.00"),
            opening_date=SINCE,
        )
        connection = Connection.objects.create(user=self.user, service="invented", name="Banco")
        self.linked = LinkedAccount.objects.create(
            connection=connection,
            external_id="c",
            name="Black",
            kind="CARD",
            card=self.manual,
            since=SINCE,
        )

    def bring(self, *rows, account=None, card=None, **changes):
        bank_rows.receive(
            self.user,
            rows,
            name="Banco",
            account_id=account.pk if account else None,
            card_id=card.pk if card else None,
            **changes,
        )
        bank_rows.pair_transfers(self.user)

    def bill(self, amount, month=date(2026, 10, 1), due=date(2026, 11, 5)):
        # Black closes on the 24th and is due on the 5th of the next month.
        BankBill.objects.create(
            linked=self.linked, reference_month=month, due_date=due, amount=Decimal(amount)
        )

    def rows(self, **filters):
        return list(ImportedRow.objects.filter(batch__status="READY", **filters).order_by("pk"))

    def choose(self, item, action="CREATE", **values):
        batch = {"id": item.batch_id}
        if action == "CREATE":
            values = {"category_id": self.market.pk, **values}
        return self.decide(batch, {"row_id": item.pk, "action": action, **values})

    def preview(self, refused=()):
        response = self.post(f"{REVIEW}/preview", {"refused": list(refused)})
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def approve(self, seen, refused=(), status=200):
        response = self.post(
            f"{REVIEW}/approve", {"digest": seen["digest"], "refused": list(refused)}
        )
        self.assertEqual(response.status_code, status, response.content)
        return response.json()

    def undo(self, approval, status=204):
        response = self.post(f"{REVIEW}/undo", {"approval": approval})
        self.assertEqual(response.status_code, status, response.content)


class TransferTests(ApprovalTestCase):
    def pair(self, out="-200.00", back="200.00", days=(4, 5), **changes):
        self.bring(row("1", days[0], out, "Pix enviado", **changes), account=self.account)
        self.bring(row("2", days[1], back, "Pix recebido"), account=self.other)

    def actions(self):
        return [item.action for item in self.rows()]

    def test_two_rows_of_a_transfer_make_one_record(self):
        self.pair()
        self.assertEqual(self.actions(), ["TRANSFER", "TRANSFER"])
        seen = self.preview()
        (found,) = seen["transfers"]
        self.assertEqual(
            (found["source"], found["destination"], found["amount"]),
            ("Nubank · Conta", "Inter · Conta", "200.00"),
        )
        self.assertEqual(seen["undecided"], 0)
        self.assertFalse(BankTransfer.objects.exists())

        self.approve(seen)
        transfer = BankTransfer.objects.get()
        self.assertEqual(
            (transfer.source_account, transfer.destination_account), (self.account, self.other)
        )
        self.assertEqual(self.other.movements.count(), 1)
        self.assertFalse(Transaction.objects.exists())

    def test_what_is_not_clear_is_not_paired(self):
        for name, changes in {
            "another amount": {"back": "200.01"},
            "too many days": {"days": (3, 7)},
            "the bank says that it is a purchase": {"category": "groceries"},
        }.items():
            with self.subTest(name):
                ImportBatch.objects.all().delete()
                self.pair(**changes)
                self.assertNotIn("TRANSFER", self.actions())

    def test_the_same_amount_in_two_other_accounts_waits_for_the_owner(self):
        third = BankAccount.objects.create(
            user=self.user, bank=self.other.bank, name="Reserva", opening_date=SINCE
        )
        self.bring(row("2", 5, "200.00"), account=self.other)
        self.bring(row("3", 5, "200.00"), account=third)
        self.bring(row("1", 4, "-200.00"), account=self.account)
        self.assertEqual(self.actions(), ["", "", ""])

    def test_a_refused_side_frees_the_other_one(self):
        self.pair()
        first, _second = self.rows()
        self.choose(first)
        self.assertEqual(self.actions(), ["CREATE", ""])

    def test_one_review_alone_does_not_record_the_transfer_twice(self):
        self.pair()
        for item in self.rows():
            batch = self.get(f"{IMPORTS}/{item.batch_id}").json()
            self.assertEqual(self.confirm(batch).status_code, 200)
        self.assertEqual(BankTransfer.objects.count(), 1)


class InvoiceTests(ApprovalTestCase):
    def paid_bill(self, here="-30.00", total="100.00"):
        """The bill of October closed on the 24th and is due on 5 November. The bank shows one row of it."""
        self.bring(
            row("c", 3, here, "Padaria", bill_id="b"),
            card=self.manual,
            bills={"b": date(2026, 10, 1)},
        )
        self.choose(self.rows()[0])
        self.bill(total)
        self.bring(
            row("p", 5, f"-{total}", "Débito automático", category="card-payment"),
            account=self.account,
        )

    def test_purchases_before_the_first_day_complete_the_invoice_that_was_paid(self):
        self.paid_bill()
        seen = self.preview()
        (gap,) = seen["earlier"]
        self.assertEqual(
            (gap["card_id"], gap["month"], gap["bill"], gap["here"], gap["missing"]),
            (self.manual.pk, "2026-10-01", "100.00", "30.00", "70.00"),
        )
        self.assertEqual([item["amount"] for item in seen["payments"]], ["100.00"])
        self.assertEqual(seen["undecided"], 0)
        self.assertFalse(Transaction.objects.exists())
        self.assertEqual(ImportBatch.objects.filter(status="READY").count(), 2)

        self.approve(seen)
        earlier = Transaction.objects.get(amount=Decimal("70.00"))
        self.assertEqual(earlier.category.name, "Earlier purchases")
        invoice = CardInvoice.objects.get(card=self.manual, reference_month=date(2026, 10, 1))
        self.assertEqual((invoice.amount, invoice.status), (Decimal("100.00"), "PAID"))
        # Spending is the invoice, and its payment is not spending again.
        month = self.get("/api/reports/month", month="2026-10").json()["result"]
        self.assertEqual(month["expenses"], "100.00")

    def test_a_refused_difference_leaves_the_payment_to_the_owner(self):
        self.paid_bill()
        refused = [{"card_id": self.manual.pk, "month": "2026-10-01"}]
        seen = self.preview(refused)
        self.assertEqual(seen["undecided"], 1)
        self.assertEqual(seen["earlier"][0]["accepted"], False)
        self.approve(seen, refused, status=400)
        self.assertFalse(Transaction.objects.exists())

    def test_a_bill_due_before_the_opening_balance_is_already_in_it(self):
        self.bill("100.00")
        BankAccount.objects.filter(pk=self.account.pk).update(opening_date=date(2026, 11, 6))
        self.assertEqual(self.preview()["earlier"], [])

    def test_a_difference_of_a_bill_after_the_first_day_is_not_invented(self):
        self.bill("500.00", month=date(2026, 12, 1), due=date(2026, 12, 5))
        self.linked.since = date(2026, 10, 24)
        self.linked.save()
        self.assertEqual(self.preview()["earlier"], [])


class ApproveTests(ApprovalTestCase):
    def setUp(self):
        super().setUp()
        self.bring(
            row("1", 3, "-50.00"),
            row("2", 4, "5000.00", "ACME"),
            account=self.account,
            balance=Decimal("5950.00"),
            balance_date=date(2026, 11, 10),
        )
        self.bring(row("3", 5, "-20.00"), account=self.other)

    def decided(self):
        for item in self.rows():
            category = self.salary if item.amount > 0 else self.market
            self.choose(item, category_id=category.pk)

    def test_the_preview_shows_the_result_and_changes_nothing(self):
        seen = self.preview()
        self.assertEqual(seen["undecided"], 3)
        self.decided()
        before = list(ImportedRow.objects.values())
        seen = self.preview()
        self.assertEqual(
            seen["months"],
            [
                {
                    "month": "2026-11-01",
                    "income_before": "0.00",
                    "expenses_before": "0.00",
                    "income": "5000.00",
                    "expenses": "70.00",
                }
            ],
        )
        (checked,) = seen["accounts"]
        self.assertEqual(
            (checked["balance"], checked["bank_balance"], checked["difference"]),
            ("5950.00", "5950.00", "0.00"),
        )
        self.assertEqual(list(ImportedRow.objects.values()), before)
        self.assertFalse(Transaction.objects.exists())

    def test_cents_that_the_database_cannot_add_exactly_are_no_difference(self):
        self.bring(
            row("1", 3, "0.10"),
            row("2", 4, "0.20"),
            row("5", 4, "-0.30"),
            account=self.account,
            balance=Decimal("1000.00"),
            balance_date=date(2026, 11, 10),
        )
        self.decided()
        (checked,) = self.preview()["accounts"]
        self.assertEqual((checked["balance"], checked["difference"]), ("1000.00", "0.00"))

    def test_everything_is_recorded_or_nothing(self):
        *most, last = self.rows()
        for item in most:
            self.choose(item, category_id=(self.salary if item.amount > 0 else self.market).pk)
        self.approve(self.preview(), status=400)
        self.assertFalse(Transaction.objects.exists())
        self.choose(last)
        result = self.approve(self.preview())
        self.assertEqual(Transaction.objects.count(), 3)
        self.assertEqual(result["records"], 3)
        self.assertEqual(set(ImportBatch.objects.values_list("status", flat=True)), {"CONFIRMED"})

    def test_a_review_that_changed_after_the_preview_is_not_approved(self):
        self.decided()
        seen = self.preview()
        self.bring(row("3", 5, "-20.00"), row("4", 6, "-1.00"), account=self.other)
        self.choose(self.rows(external_id="4")[0])
        self.approve(seen, status=400)
        self.assertFalse(Transaction.objects.exists())

    def test_the_undo_removes_the_whole_approval(self):
        self.decided()
        result = self.approve(self.preview())
        self.undo(result["approval"])
        self.assertFalse(Transaction.objects.exists())
        self.assertEqual(set(ImportBatch.objects.values_list("status", flat=True)), {"UNDONE"})

    def test_the_undo_is_refused_whole_when_a_record_changed(self):
        self.decided()
        result = self.approve(self.preview())
        Transaction.objects.filter(amount="20.00").update(title="Outro nome")
        self.undo(result["approval"], status=400)
        self.assertEqual(Transaction.objects.count(), 3)

    def test_the_operations_need_a_session_and_are_of_the_owner(self):
        self.decided()
        seen = self.preview()
        approval = self.approve(seen)["approval"]
        stranger = get_user_model().objects.create_user("outra", "o@example.test", "x" * 16)
        self.client.force_login(stranger)
        self.assertEqual(self.preview()["reviews"], [])
        self.undo(approval, status=404)
        self.assertEqual(Transaction.objects.count(), 3)
        self.client.logout()
        for path, body in (
            ("preview", {}),
            ("approve", {"digest": ""}),
            ("undo", {"approval": approval}),
        ):
            with self.subTest(path):
                self.assertEqual(self.post(f"{REVIEW}/{path}", body).status_code, 401)


class WholeTests(ApprovalTestCase):
    def test_transfers_bills_and_purchases_together_are_undone_together(self):
        self.bring(
            row("c", 3, "-30.00", bill_id="b"), card=self.manual, bills={"b": date(2026, 10, 1)}
        )
        self.bill("100.00")
        self.bring(
            row("p", 5, "-100.00", category="card-payment"),
            row("t", 6, "-200.00"),
            account=self.account,
        )
        self.bring(row("u", 6, "200.00"), account=self.other)
        self.choose(self.rows(external_id="c")[0])
        result = self.approve(self.preview())
        self.assertEqual((BankTransfer.objects.count(), InvoicePayment.objects.count()), (1, 1))
        self.undo(result["approval"])
        self.assertEqual((BankTransfer.objects.count(), InvoicePayment.objects.count()), (0, 0))
        self.assertFalse(Transaction.objects.exists())
        self.assertTrue(Category.objects.filter(name="Earlier purchases").exists())


class CardBeforeOpeningTests(ApprovalTestCase):
    def test_a_card_purchase_follows_the_day_that_its_invoice_is_paid(self):
        def purchase(day):
            return Transaction(
                user=self.user,
                title="Loja",
                amount=Decimal("10.00"),
                transaction_type="EXPENSE",
                payment_channel="CREDIT_CARD",
                credit_card=self.manual,
                category=self.market,
                date=day,
            )

        # Due on 5 November, after the opening balance; then due on 5 October, before it.
        purchase(SINCE - timedelta(15)).full_clean()
        self.assertRaisesMessage(
            Exception, "opening balance date", purchase(date(2026, 9, 10)).full_clean
        )
