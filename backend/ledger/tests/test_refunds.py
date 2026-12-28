from datetime import date
from decimal import Decimal

from django.db import IntegrityError, transaction

from banking.models import BankMovement, CardInvoice
from ledger.models import Transaction
from ledger.services import sync_user_ledger
from ledger.tests.test_import_api import IMPORTS, ImportTestCase

ENTRIES = "/api/ledger/transactions"


class RefundTestCase(ImportTestCase):
    """Today is 2026-11-10. Both cards close on day 24."""

    def buy(self, amount="100.00", card=None, **changes):
        return self.record(
            amount=amount,
            instrument=f"credit:{(card or self.manual).pk}",
            **{"date": "2026-11-03", **changes},
        )

    def refund(self, amount="30.00", **changes):
        return self.buy(amount, title="Estorno", is_refund=True, **changes)

    def invoices(self, card=None):
        return list(
            CardInvoice.objects.filter(card=card or self.manual)
            .order_by("reference_month")
            .values_list("reference_month__month", "amount", "credit")
        )


class RefundTests(RefundTestCase):
    def test_a_refund_lowers_the_invoice_and_the_spending_of_its_category(self):
        self.buy()
        made = self.refund()
        self.assertEqual((made["is_refund"], made["amount"]), (True, "30.00"))
        self.assertEqual(self.invoices(), [(11, Decimal("70.00"), Decimal("0.00"))])
        home = self.get("/api/reports/home").json()
        self.assertEqual((home["result"]["income"], home["result"]["expenses"]), ("0.00", "70.00"))
        self.assertEqual([row["amount"] for row in home["spending"]], ["70.00"])
        self.assertEqual(self.balance(), "1000.00")

    def test_the_list_subtracts_a_refund_from_the_expenses(self):
        self.buy()
        self.refund()
        for month in ({}, {"month": "2026-11"}):
            with self.subTest(month=month):
                page = self.get(ENTRIES, **month).json()
                self.assertEqual((float(page["income"]), page["expense"]), (0, "70.00"))
        self.assertEqual({row["month_amount"] for row in page["items"]}, {"100.00", "30.00"})

    def test_the_invoice_shows_the_refund_among_its_purchases(self):
        self.buy()
        self.refund()
        invoice = CardInvoice.objects.get(card=self.manual)
        detail = self.get(f"/api/banking/invoices/{invoice.pk}").json()
        self.assertEqual([line["amount"] for line in detail["lines"]], ["100.00", "-30.00"])

    def test_a_refund_is_a_single_expense_on_a_credit_card(self):
        wrong = (
            {"instrument": f"account:{self.account.pk}"},
            {"installments": 2},
            {"is_fixed": True},
            {"transaction_type": "INCOME", "category_id": self.salary.pk},
        )
        for changes in wrong:
            with self.subTest(changes=changes):
                payload = {
                    "title": "Estorno",
                    "amount": "30.00",
                    "category_id": self.market.pk,
                    "instrument": f"credit:{self.manual.pk}",
                    "is_refund": True,
                    **changes,
                }
                self.assertEqual(self.post(ENTRIES, payload).status_code, 400)

    def test_the_database_refuses_a_refund_out_of_a_card(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            Transaction.objects.create(
                user=self.user,
                title="Estorno",
                amount=Decimal("1.00"),
                transaction_type="EXPENSE",
                category=self.market,
                payment_channel="ACCOUNT",
                bank_account=self.account,
                date=date(2026, 11, 3),
                is_refund=True,
            )


class CreditLeftTests(RefundTestCase):
    """The refunds of a statement can be more than its purchases."""

    def test_the_credit_that_is_left_goes_to_the_next_invoice(self):
        self.buy("20.00")
        self.refund("50.00")
        self.buy("100.00", date="2026-11-26")
        self.assertEqual(
            self.invoices(),
            [(11, Decimal("0.00"), Decimal("30.00")), (12, Decimal("70.00"), Decimal("0.00"))],
        )
        december = CardInvoice.objects.get(card=self.manual, reference_month__month=12)
        detail = self.get(f"/api/banking/invoices/{december.pk}").json()
        self.assertEqual((detail["credit_before"], detail["credit"]), ("30.00", "0.00"))

    def test_the_credit_crosses_more_than_one_invoice(self):
        self.refund("50.00")
        self.buy("60.00", date="2026-11-26", installments=3)
        self.assertEqual(
            self.invoices(),
            [
                (11, Decimal("0.00"), Decimal("50.00")),
                (12, Decimal("0.00"), Decimal("30.00")),
                (1, Decimal("0.00"), Decimal("10.00")),
                (2, Decimal("10.00"), Decimal("0.00")),
            ],
        )

    def test_the_account_pays_the_invoice_less_the_credit(self):
        self.refund("50.00", card=self.card)
        self.buy("80.00", card=self.card, date="2026-11-26")
        paid = BankMovement.objects.filter(kind="INVOICE")
        self.assertEqual([row.amount for row in paid], [Decimal("30.00")])

    def test_the_net_worth_counts_the_credit_once(self):
        self.refund("50.00")
        today = self.get("/api/reports/net-worth").json()["today"]
        self.assertEqual((today["card_credits"], today["card_debt"]), ("50.00", "0.00"))
        self.buy("80.00", installments=1, date="2026-10-28", title="Antes")
        today = self.get("/api/reports/net-worth").json()["today"]
        self.assertEqual((today["card_credits"], today["card_debt"]), ("0.00", "30.00"))

    def balances(self):
        return [row["balance"] for row in self.get("/api/plan/forecast").json()["months"]]

    def test_the_months_ahead_end_with_the_money_that_really_leaves(self):
        for card in (self.card, self.manual):
            with self.subTest(card=card.name):
                Transaction.objects.all().delete()
                self.refund("50.00", card=card)
                self.buy("80.00", card=card, date="2026-11-26")
                self.assertEqual(self.balances()[-1], "970.00")

    def test_a_credit_of_a_month_before_is_still_in_the_months_ahead(self):
        self.refund("50.00", card=self.card)
        self.buy("80.00", card=self.card, date="2026-11-26")
        for today in (date(2026, 12, 10), date(2027, 1, 10)):
            with self.subTest(today=today):
                self.set_today(today)
                with self.captureOnCommitCallbacks(execute=True):
                    sync_user_ledger(self.user)
                self.assertEqual(self.balances()[-1], "970.00")


CARD_FILE = (
    "date,title,amount\n"
    "2026-11-02,Mercado Azul,120.00\n"
    "2026-11-02,Livraria,20.00\n"
    "2026-11-03,Cinema,20.00\n"
    "2026-11-04,Teatro,20.00\n"
    "2026-11-05,Mercado Azul,-40.00\n"
    "2026-11-06,Estorno de tarifa,-9.00\n"
    "2026-11-08,Pagamento recebido,-300.00\n"
)


class ImportedRefundTests(RefundTestCase):
    def upload(self, *args, **changes):
        return super().upload(*args, **{"account_id": None, "card_id": self.manual.pk, **changes})

    def rows(self):
        batch = self.mapped(CARD_FILE)
        return batch, {(row["description"], row["amount"]): row for row in batch["rows"]}

    def test_a_payment_is_skipped_and_a_refund_waits_for_the_owner(self):
        _batch, rows = self.rows()
        self.assertEqual(rows["Pagamento recebido", "300.00"]["action"], "SKIP")
        refund = rows["Estorno de tarifa", "9.00"]
        self.assertEqual((refund["action"], refund["only_skip"]), ("", False))

    def test_a_refund_takes_the_category_of_its_purchase(self):
        self.buy("120.00", title="Mercado Azul", date="2026-09-02")
        _batch, rows = self.rows()
        refund = rows["Mercado Azul", "40.00"]
        self.assertEqual((refund["action"], refund["category_id"]), ("CREATE", self.market.pk))

    def test_a_reviewed_credit_becomes_a_refund_and_can_be_undone(self):
        batch, rows = self.rows()
        decided = self.decide(
            batch,
            *(
                {"row_id": row["id"], "action": "CREATE", "category_id": self.market.pk}
                for row in batch["rows"]
                if row["action"] != "SKIP"
            ),
        )
        self.assertEqual(self.confirm(decided).status_code, 200)
        self.assertEqual(self.invoices(), [(11, Decimal("131.00"), Decimal("0.00"))])
        self.assertEqual(Transaction.objects.filter(is_refund=True).count(), 2)
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(self.post(f"{IMPORTS}/{batch['id']}/undo").status_code, 200)
        self.assertEqual(self.invoices(), [])

    def test_a_recorded_refund_is_matched_and_a_purchase_is_not(self):
        self.buy("9.00", title="Café", date="2026-11-06")
        made = self.refund("9.00", date="2026-11-06")
        _batch, rows = self.rows()
        refund = rows["Estorno de tarifa", "9.00"]
        self.assertEqual(
            (refund["action"], refund["matched_transaction_id"], len(refund["matches"])),
            ("MATCH", made["id"], 1),
        )

    def test_a_refund_needs_a_category_of_expenses(self):
        batch, rows = self.rows()
        decision = {
            "row_id": rows["Estorno de tarifa", "9.00"]["id"],
            "action": "CREATE",
            "category_id": self.salary.pk,
        }
        response = self.put(f"{IMPORTS}/{batch['id']}/decisions", {"decisions": [decision]})
        self.assertEqual(response.status_code, 400)
