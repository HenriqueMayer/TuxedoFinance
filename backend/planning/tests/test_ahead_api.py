import uuid
from datetime import date
from decimal import Decimal

from banking.models import CreditCard
from config.testing import ApiTestCase
from planning.tests.test_saving_api import SavingTestCase

PARTS = "/api/plan/forecast/parts"


class AheadTestCase(SavingTestCase):
    """Today is 2026-11-10. The account opened with 1000.00."""

    def parts(self, row, month="2026-11"):
        response = self.get(PARTS, row=row, month=month)
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def column(self, forecast, name):
        return [month[name] for month in forecast["months"]]

    def busy(self):
        """Record a month with each kind of amount, some of them already in the balance."""
        self.income("5000.00", date="2026-11-05", is_fixed=True)
        self.record(title="Aluguel", amount="1500.00", date="2026-11-20", is_fixed=True)
        self.record(title="Feira", amount="120.00", date="2026-11-08")
        self.record(
            title="Notebook", amount="900.00", instrument=f"credit:{self.card.pk}", installments=3
        )
        self.record(title="Jantar", amount="80.00", instrument=f"credit:{self.manual.pk}")
        self.deposit("200.00")
        self.save(percent="10")


class ForecastTests(AheadTestCase):
    def test_an_installation_without_entries_shows_twelve_months(self):
        forecast = self.forecast()
        self.assertEqual(len(forecast["months"]), 12)
        self.assertEqual(
            (forecast["months"][0]["month"], forecast["months"][-1]["month"]),
            ("2026-11-01", "2027-10-01"),
        )
        self.assertEqual(set(self.column(forecast, "balance")), {"1000.00"})
        self.assertEqual(forecast["cards"], [])

    def test_the_current_month_is_whole_and_ends_with_the_right_balance(self):
        self.busy()
        forecast = self.forecast()
        self.assertEqual(
            forecast["months"][0],
            {
                "month": "2026-11-01",
                "income": "5000.00",
                "saved": "500.00",
                "saved_percent": "10.0",
                "to_spend": "4500.00",
                "expenses": "2000.00",
                "outside": "1620.00",
                "result": "2500.00",
                "from_investments": "0.00",
                # In the accounts today: 1000 + 5000 - 120 - 200 = 5680. Still to leave:
                # the rent, two invoices and the 300 that are not saved yet.
                "balance": "3500.00",
            },
        )
        self.assertEqual(forecast["opening_balance"], "5680.00")
        self.assertEqual(forecast["start"], "1000.00")
        self.assertEqual(
            [(card["name"], card["amounts"][:4]) for card in forecast["cards"]],
            [
                ("Black", ["80.00", "0.00", "0.00", "0.00"]),
                ("Platinum", ["300.00", "300.00", "300.00", "0.00"]),
            ],
        )
        self.assertEqual(self.column(forecast, "balance")[1], "6200.00")

    def test_every_column_adds_up(self):
        self.busy()
        forecast = self.forecast()
        before = Decimal(forecast["start"])
        for index, month in enumerate(forecast["months"]):
            value = {name: Decimal(text) for name, text in month.items() if name not in ("month",)}
            cards = sum(Decimal(card["amounts"][index]) for card in forecast["cards"])
            self.assertEqual(value["expenses"], cards + value["outside"])
            self.assertEqual(value["to_spend"], value["income"] - value["saved"])
            self.assertEqual(value["result"], value["to_spend"] - value["expenses"])
            before += value["result"] + value["from_investments"]
            self.assertEqual(value["balance"], before)

    def test_the_month_is_the_same_on_home(self):
        self.busy()
        result = self.get("/api/reports/home").json()["result"]
        month = self.forecast()["months"][0]
        for name, other in (("income", "income"), ("expenses", "expenses"), ("result", "left")):
            self.assertEqual(month[name], result[other])

    def test_an_invoice_that_was_paid_stays_in_its_month(self):
        self.record(amount="200.00", instrument=f"credit:{self.manual.pk}")
        (invoice,) = self.manual.invoices.all()
        response = self.post(
            f"/api/banking/invoices/{invoice.pk}/payments",
            {
                "account_id": self.account.pk,
                "amount": "150.00",
                "date": "2026-11-10",
                "confirmation_key": str(uuid.uuid4()),
            },
        )
        self.assertEqual(response.status_code, 200, response.content)
        forecast = self.forecast()
        self.assertEqual(forecast["opening_balance"], "850.00")
        self.assertEqual(forecast["cards"][0]["amounts"][0], "200.00")
        self.assertEqual(self.column(forecast, "balance")[0], "800.00")

    def test_an_invoice_that_was_paid_early_counts_in_its_own_month(self):
        self.record(amount="400.00", instrument=f"credit:{self.manual.pk}", installments=2)
        invoice = self.manual.invoices.get(reference_month=date(2026, 12, 1))
        self.post(
            f"/api/banking/invoices/{invoice.pk}/payments",
            {
                "account_id": self.account.pk,
                "amount": "200.00",
                "date": "2026-11-10",
                "confirmation_key": str(uuid.uuid4()),
            },
        )
        forecast = self.forecast()
        self.assertEqual(forecast["opening_balance"], "800.00")
        self.assertEqual(self.column(forecast, "balance")[:3], ["800.00", "600.00", "600.00"])
        lines = {line["kind"]: line["amount"] for line in self.parts("balance")["lines"]}
        self.assertEqual(lines, {"account": "800.00", "to_pay": "-200.00", "later": "200.00"})

    def test_what_earlier_months_still_owe_is_in_the_balance(self):
        self.record(amount="200.00", instrument=f"credit:{self.manual.pk}")
        self.set_today(date(2026, 12, 2))
        forecast = self.forecast()
        self.assertEqual(forecast["earlier"], "-200.00")
        self.assertEqual(self.column(forecast, "balance")[0], "800.00")

    def test_the_lowest_month_is_named(self):
        self.record(title="Imposto", amount="600.00", date="2027-01-15")
        self.income("900.00", date="2027-02-10")
        self.assertEqual(self.forecast()["lowest"], "2027-01-01")

    def test_money_that_comes_back_from_an_investment_is_not_income(self):
        position = self.deposit("300.00")
        response = self.post(
            f"/api/investments/positions/{position}/operations",
            {"kind": "WITHDRAWAL", "account_id": self.account.pk, "amount": "100.00"},
        )
        self.assertEqual(response.status_code, 200, response.content)
        month = self.forecast()["months"][0]
        self.assertEqual((month["income"], month["from_investments"]), ("0.00", "100.00"))
        self.assertEqual((month["saved"], month["balance"]), ("300.00", "800.00"))


class PartsTests(AheadTestCase):
    def test_the_parts_of_every_value_add_up_to_it(self):
        self.busy()
        forecast = self.forecast()
        rows = {
            name: self.column(forecast, name)
            for name in (
                "income",
                "saved",
                "to_spend",
                "expenses",
                "outside",
                "result",
                "from_investments",
                "balance",
            )
        }
        for card in forecast["cards"]:
            rows[f"card:{card['id']}"] = card["amounts"]
        for row, amounts in rows.items():
            for month, amount in zip(self.column(forecast, "month"), amounts, strict=True):
                with self.subTest(row=row, month=month):
                    parts = self.parts(row, month[:7])
                    self.assertEqual(parts["total"], amount)
                    self.assertEqual(
                        sum((Decimal(line["amount"]) for line in parts["lines"]), Decimal(0)),
                        Decimal(amount),
                    )

    def test_an_invoice_opens_its_purchases(self):
        self.busy()
        parts = self.parts(f"card:{self.card.pk}", "2026-12")
        self.assertEqual((parts["label"], parts["total"]), ("Platinum", "300.00"))
        (line,) = parts["lines"]
        self.assertEqual(
            (line["kind"], line["label"], line["amount"]), ("entry", "Notebook", "300.00")
        )
        self.assertEqual((line["installment_number"], line["installment_count"]), (2, 3))
        self.assertEqual(line["date"], "2026-11-10")
        self.assertIsNotNone(line["id"])

    def test_the_balance_of_the_current_month_starts_from_the_accounts(self):
        self.busy()
        lines = {line["kind"]: line["amount"] for line in self.parts("balance")["lines"]}
        self.assertEqual(lines, {"account": "5680.00", "to_pay": "-1880.00", "to_save": "-300.00"})
        later = self.parts("balance", "2026-12")["lines"]
        self.assertEqual((later[0]["kind"], later[0]["amount"]), ("previous", "3500.00"))

    def test_a_wrong_value_is_refused(self):
        self.assert_errors(self.get(PARTS, row="rent", month="2026-11"), 400, "row")
        self.assert_errors(self.get(PARTS, row="income", month="2026-10"), 400, "month")
        self.assert_errors(self.get(PARTS, row="income", month="soon"), 400, "month")

    def test_the_card_of_another_owner_is_out_of_reach(self):
        foreign = CreditCard.objects.create(
            user=self.other,
            account=self.foreign_account(),
            name="Alheio",
            closing_day=24,
            due_day=1,
        )
        response = self.get(PARTS, row=f"card:{foreign.pk}", month="2026-11")
        self.assertEqual(response.status_code, 404)

    def foreign_account(self):
        from banking.models import Bank, BankAccount

        bank = Bank.objects.create(user=self.other, name="Banco")
        return BankAccount.objects.create(user=self.other, bank=bank, name="Conta")


class PartsSessionTests(ApiTestCase):
    signed_in = False

    def test_the_parts_need_a_session(self):
        self.assertEqual(self.get(PARTS, row="income", month="2026-11").status_code, 401)
