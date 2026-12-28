"""An amount that the API accepts opens on every screen (M5)."""

from banking.models import CreditCard
from config.limits import MAX_AMOUNT, MAX_QUANTITY
from reports.tests.test_api import ReportsApiTestCase

LARGEST = str(MAX_AMOUNT)


class LargestValueTests(ReportsApiTestCase):
    """Today is 2026-11-10. Every kind of record exists twice, with the largest amount."""

    def make(self, path, payload):
        with self.captureOnCommitCallbacks(execute=True):
            response = self.post(path, payload)
        self.assertIn(response.status_code, (200, 204), f"{path}: {response.content}")
        return response.json() if response.content else None

    def fill(self):
        accounts = [
            self.make(
                "/api/banking/accounts",
                {"bank_name": "Banco", "name": name, "opening_balance": LARGEST},
            )["id"].split(":")[1]
            for name in ("Maior", "Outra")
        ]
        for index in range(2):
            self.record(
                title=f"Renda {index}",
                amount=LARGEST,
                transaction_type="INCOME",
                category_id=self.salary.pk,
                is_fixed=True,
            )
            self.record(title=f"Conta {index}", amount=LARGEST, is_fixed=True)
            self.record(
                title=f"Compra {index}",
                amount=LARGEST,
                instrument=f"credit:{self.card.pk}",
                installments=48,
            )
            self.record(
                title=f"Outra {index}", amount=LARGEST, instrument=f"credit:{self.manual.pk}"
            )
        self.make(
            "/api/banking/transfers",
            {
                "source_account_id": accounts[0],
                "destination_account_id": accounts[1],
                "amount": LARGEST,
            },
        )
        self.make(
            "/api/incomes",
            {
                "name": "Salário",
                "category_id": self.salary.pk,
                "account_id": accounts[0],
                "parts": [{"day": day, "amount": LARGEST} for day in range(1, 7)],
            },
        )
        balance = self.make(
            "/api/investments/positions",
            {"name": "CDB", "institution_name": "Banco Z", "opening_balance": LARGEST},
        )["id"]
        units = self.make(
            "/api/investments/positions",
            {
                "name": "Fundo",
                "institution_name": "Banco Z",
                "valuation_mode": "UNITS",
                "opening_quantity": str(MAX_QUANTITY),
                "opening_unit_price": "1",
            },
        )["id"]
        for kind in ("DEPOSIT", "YIELD"):
            body = {"kind": kind, "amount": LARGEST}
            if kind == "DEPOSIT":
                body["account_id"] = accounts[1]
            self.make(f"/api/investments/positions/{balance}/operations", body)
        self.make(f"/api/investments/positions/{units}/value", {"value": str(MAX_QUANTITY)})
        goal = self.make(
            "/api/plan/goals",
            {"name": "Meta", "target_amount": LARGEST, "target_date": "2199-12-31"},
        )["id"]
        self.put(
            f"/api/plan/goals/{goal}/reservations",
            {"source": f"account:{accounts[1]}", "amount": LARGEST},
        )
        with self.captureOnCommitCallbacks(execute=True):
            for body in ({"amount": LARGEST}, {"amount": LARGEST, "category_id": self.food.pk}):
                self.assertEqual(self.put("/api/plan/limit", body).status_code, 200)
        self.positions = [balance, units]
        self.accounts = accounts

    def test_every_read_answers_with_the_largest_values(self):
        self.fill()
        invoices = [
            row["id"]
            for card in CreditCard.objects.filter(user=self.user)
            for row in self.get(f"/api/banking/credit-cards/{card.pk}").json()["invoices"]
        ]
        self.assertTrue(invoices)
        paths = [
            "/api/reports/home",
            "/api/reports/month",
            "/api/reports/net-worth",
            "/api/reports/analysis",
            "/api/reports/analysis/month?month=2026-11",
            "/api/banking/wallet",
            "/api/investments/positions",
            "/api/plan/month",
            "/api/plan/goals",
            "/api/plan/forecast",
            "/api/incomes",
            "/api/ledger/transactions",
            "/api/ledger/transactions?month=2026-11",
            *[f"/api/banking/accounts/{pk}" for pk in self.accounts],
            *[f"/api/banking/invoices/{pk}" for pk in invoices],
            *[f"/api/investments/positions/{pk}" for pk in self.positions],
            *[f"/api/reports/items/investment/{pk}" for pk in self.positions],
            f"/api/reports/items/account/{self.accounts[0]}",
            f"/api/reports/items/card/{self.card.pk}",
        ]
        for path in paths:
            with self.subTest(path=path):
                response = self.get(path)
                self.assertEqual(response.status_code, 200, response.content[:300])
        for months in (6, 12):
            changes = {
                "cells": {},
                "manual": [
                    {"id": f"r{n}", "label": "Extra", "section": "income", "amount": LARGEST}
                    for n in range(40)
                ],
            }
            response = self.post("/api/plan/sheet", {"months": months, "changes": changes})
            self.assertEqual(response.status_code, 200)

    def test_the_totals_of_the_largest_values_are_exact(self):
        self.fill()
        result = self.get("/api/reports/month?month=2026-11").json()["result"]
        # Two incomes and six receipts.
        self.assertEqual(result["income"], str(MAX_AMOUNT * 8))
