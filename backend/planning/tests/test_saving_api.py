from config.testing import ApiTestCase
from planning.models import SavingRule
from planning.tests.test_sheet_api import SheetTestCase

SAVING = "/api/plan/saving"


class SavingTestCase(SheetTestCase):
    def income(self, amount="1000.00", **changes):
        return self.record(
            title="Salário",
            amount=amount,
            transaction_type="INCOME",
            category_id=self.salary.pk,
            **changes,
        )

    def saving(self, month=""):
        response = self.get(SAVING, month=month)
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def save(self, percent=None, amount=None, month="2026-11-01"):
        response = self.put(SAVING, {"month": month, "percent": percent, "amount": amount})
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def deposit(self, amount="100.00", **changes):
        position = self.post(
            "/api/investments/positions",
            {"name": f"Reserva {amount}", "institution_id": self.account.bank_id},
        ).json()["id"]
        response = self.post(
            f"/api/investments/positions/{position}/operations",
            {"kind": "DEPOSIT", "account_id": self.account.pk, "amount": amount, **changes},
        )
        self.assertEqual(response.status_code, 200, response.content)
        return position


class SavingRuleTests(SavingTestCase):
    def test_a_quarter_of_the_income_is_saved_before_what_is_left_to_spend(self):
        # The example of requirement F4.
        self.income()
        saving = self.save(percent="25")
        self.assertEqual(
            saving,
            {
                "month": "2026-11-01",
                "percent": "25.00",
                "amount": None,
                "since": "2026-11-01",
                "income": "1000.00",
                "saved": "250.00",
                "saved_percent": "25.0",
                "invested": "0.00",
                "to_spend": "750.00",
            },
        )

    def test_a_fixed_amount_gives_its_part_of_the_income(self):
        self.income()
        saving = self.save(amount="300.00")
        self.assertEqual((saving["saved"], saving["saved_percent"]), ("300.00", "30.0"))
        self.assertEqual(saving["to_spend"], "700.00")

    def test_a_rule_holds_from_its_month_until_a_later_one(self):
        self.income(is_fixed=True)
        self.save(percent="10")
        self.save(percent="20", month="2027-01-01")
        self.assertEqual(self.saving("2026-10")["percent"], None)
        self.assertEqual(self.saving("2026-12")["saved"], "100.00")
        self.assertEqual(self.saving("2027-02")["saved"], "200.00")
        # Without a percent and an amount, the rule ends.
        self.save(month="2027-02-01")
        self.assertEqual(self.saving("2027-01")["saved"], "200.00")
        self.assertEqual(self.saving("2027-03")["saved"], "0.00")

    def test_an_investment_of_the_month_is_part_of_what_is_saved(self):
        self.income()
        self.save(percent="25")
        self.deposit("100.00")
        saving = self.saving()
        self.assertEqual((saving["saved"], saving["invested"]), ("250.00", "100.00"))
        self.deposit("400.00")
        # More than the rule was invested: the investments are what is saved.
        saving = self.saving()
        self.assertEqual((saving["saved"], saving["to_spend"]), ("500.00", "500.00"))

    def test_home_saves_first_too(self):
        self.income()
        self.record(amount="120.00")
        self.save(percent="25")
        for path in ("/api/reports/home", "/api/reports/month"):
            with self.subTest(path=path):
                result = self.get(path).json()["result"]
                self.assertEqual((result["saved"], result["left"]), ("250.00", "630.00"))

    def test_wrong_rules_are_refused(self):
        for payload, field in (
            ({"percent": "0"}, "percent"),
            ({"percent": "100.01"}, "percent"),
            ({"amount": "0"}, "amount"),
            ({"percent": "10", "amount": "10"}, "amount"),
            ({"percent": "10", "month": "2026-11-02"}, "month"),
        ):
            with self.subTest(payload=payload):
                self.assert_errors(self.put(SAVING, payload), 400, field)
        self.assertEqual(SavingRule.objects.count(), 0)

    def test_the_rule_of_another_owner_does_not_count(self):
        SavingRule.objects.create(user=self.other, start_month="2026-11-01", percent="50")
        self.income()
        self.assertEqual(self.saving()["saved"], "0.00")
        self.save(percent="10")
        self.assertEqual(str(SavingRule.objects.get(user=self.other).percent), "50.00")


class SavingSessionTests(ApiTestCase):
    signed_in = False

    def test_the_rule_needs_a_session(self):
        self.assertEqual(self.get(SAVING).status_code, 401)
        self.assertEqual(self.put(SAVING, {"percent": "10"}).status_code, 401)
