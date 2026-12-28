"""Installments that meet in one purchase, and the month that a repeating entry expected."""

from datetime import date
from decimal import Decimal

from banking.models import CardInvoice
from ledger.installments import read_installment
from ledger.models import OccurrenceOverride, Transaction
from ledger.tests.test_import_api import IMPORTS, ImportTestCase, ofx

HEADER = "date,title,amount\n"


class ReadInstallmentTests(ImportTestCase):
    def test_the_ways_that_banks_write_an_installment(self):
        for text, expected in (
            ("Loja Azul 3/10", ("Loja Azul", 3, 10)),
            ("Loja Azul - Parcela 3/10", ("Loja Azul", 3, 10)),
            ("LOJA AZUL PARC 03/10", ("LOJA AZUL", 3, 10)),
            ("Loja Azul (Parcela 03 de 10)", ("Loja Azul", 3, 10)),
            ("Loja Azul 03/10 SAO PAULO", None),
            ("Loja Azul Parc.03/10 SAO PAULO", ("Loja Azul SAO PAULO", 3, 10)),
            ("Loja Azul 10/3", None),
            ("Loja Azul 1/1", None),
            ("Loja Azul 3/60", None),
            ("Loja 24/7", None),
            ("Parcela 3/10", ("Parcela 3/10", 3, 10)),
        ):
            with self.subTest(text=text):
                self.assertEqual(read_installment(text), expected)


class CardImportCase(ImportTestCase):
    def upload(self, text, name="fatura.csv", **changes):
        return super().upload(
            text, name, **{"account_id": None, "card_id": self.manual.pk, **changes}
        )

    def rows(self, *rows):
        return self.mapped(
            HEADER + "".join(f"{day},{title},{amount}\n" for day, title, amount in rows)
        )

    def invoices(self):
        found = CardInvoice.objects.filter(card=self.manual, amount__gt=0)
        return dict(found.order_by("reference_month").values_list("reference_month", "amount"))

    def saved(self, batch, *decisions):
        response = self.confirm(self.decide(batch, *decisions) if decisions else batch)
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()


class InstallmentTests(CardImportCase):
    def buy(self, **changes):
        return self.record(
            **{
                "title": "Loja Azul",
                "amount": "300.00",
                "date": "2026-10-10",
                "installments": 3,
                "instrument": f"credit:{self.manual.pk}",
                **changes,
            }
        )

    def test_the_row_of_an_installment_meets_the_recorded_purchase(self):
        self.buy()
        batch = self.rows(("2026-11-02", "LOJA AZUL SA 2/3", "100.00"))
        (row,) = batch["rows"]
        self.assertEqual((row["installment"], row["installments"]), (2, 3))
        self.assertEqual((row["action"], row["bill_month"]), ("MATCH", "2026-11-01"))
        self.saved(batch)
        self.assertEqual(Transaction.objects.count(), 1)
        self.assertEqual(list(self.invoices().values()), [Decimal("100.00")] * 3)

    def test_another_plan_is_not_this_purchase(self):
        self.buy()
        for title, amount in (("Loja Azul 2/4", "100.00"), ("Loja Azul 2/3", "90.00")):
            with self.subTest(title=title):
                (row,) = self.rows(("2026-11-02", title, amount))["rows"]
                self.assertEqual(row["matches"], [])

    def test_two_equal_purchases_take_one_row_each(self):
        self.buy()
        self.buy()
        batch = self.rows(
            ("2026-11-02", "Loja Azul 2/3", "100.00"), ("2026-11-02", "Loja Azul 2/3", "100.00")
        )
        chosen = [row["matched_transaction_id"] for row in batch["rows"]]
        self.assertEqual([row["action"] for row in batch["rows"]], ["MATCH", "MATCH"])
        self.assertEqual(len(set(chosen)), 2)
        same = self.decide(
            batch,
            {
                "row_id": batch["rows"][0]["id"],
                "action": "MATCH",
                "matched_transaction_id": chosen[1],
            },
        )
        self.assertEqual(self.confirm(same).status_code, 400)

    def test_a_new_purchase_records_the_installments_that_are_left(self):
        batch = self.rows(("2026-11-02", "Loja Azul 2/4", "100.00"))
        (row,) = batch["rows"]
        self.assertEqual((row["action"], row["matches"]), ("", []))
        self.saved(batch, {"row_id": row["id"], "action": "PLAN", "category_id": self.market.pk})
        purchase = Transaction.objects.get()
        self.assertEqual(
            (purchase.title, purchase.installments, purchase.amount),
            ("Loja Azul", 3, Decimal("300.00")),
        )
        self.assertEqual(
            self.invoices(),
            {
                date(2026, 11, 1): Decimal("100.00"),
                date(2026, 12, 1): Decimal("100.00"),
                date(2027, 1, 1): Decimal("100.00"),
            },
        )
        # The file of the next month finds the purchase that this one made.
        self.set_today(date(2026, 12, 10))
        (later,) = self.rows(("2026-12-02", "Loja Azul 3/4", "100.00"))["rows"]
        self.assertEqual((later["action"], later["matched_transaction_id"]), ("MATCH", purchase.pk))

    def test_the_rows_of_one_purchase_in_one_file_meet(self):
        self.set_today(date(2026, 12, 10))
        batch = self.rows(
            ("2026-12-02", "Loja Azul 2/3", "100.00"),
            ("2026-11-02", "Loja Azul 1/3", "100.01"),
            ("2026-12-02", "Outra 2/3", "100.00"),
        )
        second, first, other = batch["rows"]
        self.assertEqual((second["action"], second["joined_row_id"]), ("JOIN", first["id"]))
        self.assertEqual((first["action"], other["action"]), ("", ""))
        self.saved(
            batch,
            {"row_id": first["id"], "action": "PLAN", "category_id": self.market.pk},
            {"row_id": other["id"], "action": "SKIP"},
        )
        purchase = Transaction.objects.get()
        self.assertEqual((purchase.installments, purchase.amount), (3, Decimal("300.01")))
        self.assertEqual(
            list(self.invoices().values()),
            [Decimal("100.01"), Decimal("100.00"), Decimal("100.00")],
        )

    def test_a_row_does_not_join_a_purchase_that_is_not_made(self):
        self.set_today(date(2026, 12, 10))
        batch = self.rows(
            ("2026-11-02", "Loja Azul 1/3", "100.00"), ("2026-12-02", "Loja Azul 2/3", "100.00")
        )
        decided = self.decide(batch, {"row_id": batch["rows"][0]["id"], "action": "SKIP"})
        # The second row has to be decided again.
        self.assertEqual([row["action"] for row in decided["rows"]], ["SKIP", ""])
        self.assertEqual(self.confirm(decided).status_code, 400)

    def test_an_older_file_adds_only_the_months_that_are_missing(self):
        self.set_today(date(2026, 12, 10))
        late = self.rows(("2026-12-02", "Loja Azul 3/4", "100.00"))
        self.saved(
            late, {"row_id": late["rows"][0]["id"], "action": "PLAN", "category_id": self.market.pk}
        )
        early = self.rows(("2026-11-02", "Loja Azul 2/4", "100.00"))
        self.saved(
            early,
            {"row_id": early["rows"][0]["id"], "action": "PLAN", "category_id": self.market.pk},
        )
        self.assertEqual(list(self.invoices().values()), [Decimal("100.00")] * 3)

    def test_a_file_that_keeps_the_date_of_the_purchase(self):
        batch = self.rows(
            ("2026-11-03", "Mercado", "10.00"),
            ("2026-11-04", "Padaria", "11.00"),
            ("2026-09-05", "Loja Azul 3/4", "100.00"),
        )
        row = batch["rows"][2]
        self.assertEqual(row["bill_month"], "2026-11-01")
        self.saved(
            batch,
            {"row_id": batch["rows"][0]["id"], "action": "SKIP"},
            {"row_id": batch["rows"][1]["id"], "action": "SKIP"},
            {"row_id": row["id"], "action": "PLAN", "category_id": self.market.pk},
        )
        self.assertEqual(
            self.invoices(),
            {date(2026, 11, 1): Decimal("100.00"), date(2026, 12, 1): Decimal("100.00")},
        )

    def test_the_undo_removes_the_purchase(self):
        batch = self.rows(("2026-11-02", "Loja Azul 1/3", "100.00"))
        self.saved(
            batch,
            {"row_id": batch["rows"][0]["id"], "action": "PLAN", "category_id": self.market.pk},
        )
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(self.post(f"{IMPORTS}/{batch['id']}/undo").status_code, 200)
        self.assertEqual((Transaction.objects.count(), self.invoices()), (0, {}))

    def test_only_a_row_with_an_installment_makes_a_purchase_in_installments(self):
        batch = self.rows(("2026-11-02", "Mercado", "10.00"))
        response = self.put(
            f"{IMPORTS}/{batch['id']}/decisions",
            {
                "decisions": [
                    {
                        "row_id": batch["rows"][0]["id"],
                        "action": "PLAN",
                        "category_id": self.market.pk,
                    }
                ]
            },
        )
        self.assertEqual(response.status_code, 400)


class ExpectedMonthTests(CardImportCase):
    """B9: a subscription of 50 expected on a card, and the bank sends 52."""

    def subscribe(self, **changes):
        return self.record(
            **{
                "title": "Assinatura",
                "amount": "50.00",
                "date": "2026-09-05",
                "is_fixed": True,
                "category_id": self.fun.pk,
                "instrument": f"credit:{self.manual.pk}",
                **changes,
            }
        )

    def test_the_bank_row_takes_the_place_of_the_expected_month(self):
        self.subscribe()
        batch = self.rows(("2026-11-06", "ASSINATURA STREAM", "52.00"))
        (row,) = batch["rows"]
        (expected,) = row["expected"]
        self.assertEqual(
            (expected["label"], expected["month"], expected["amount"]),
            ("Assinatura", "2026-11-01", "50.00"),
        )
        self.assertEqual((row["action"], row["matched_month"]), ("EXPECTED", "2026-11-01"))
        confirmed = self.saved(batch)
        self.assertEqual(Transaction.objects.count(), 1)
        months = self.invoices()
        self.assertEqual(months[date(2026, 10, 1)], Decimal("50.00"))
        self.assertEqual(months[date(2026, 11, 1)], Decimal("52.00"))
        self.assertEqual(months[date(2026, 12, 1)], Decimal("50.00"))
        # The month has its value now: another row does not take it again.
        (again,) = self.rows(("2026-11-07", "ASSINATURA STREAM", "52.00"))["rows"]
        self.assertEqual(again["expected"], [])
        with self.captureOnCommitCallbacks(execute=True):
            undone = self.post(f"{IMPORTS}/{confirmed['id']}/undo")
        self.assertEqual(undone.status_code, 200, undone.content)
        self.assertEqual(self.invoices()[date(2026, 11, 1)], Decimal("50.00"))
        self.assertEqual(OccurrenceOverride.objects.count(), 0)

    def test_another_name_and_another_amount_are_only_offered(self):
        self.subscribe()
        (row,) = self.rows(("2026-11-06", "Farmácia", "52.00"))["rows"]
        self.assertEqual((row["action"], len(row["expected"])), ("", 1))

    def test_a_row_far_from_the_expected_day_is_not_offered(self):
        self.subscribe()
        (row,) = self.rows(("2026-11-19", "Assinatura", "52.00"))["rows"]
        self.assertEqual(row["expected"], [])

    def test_a_month_that_was_changed_blocks_the_undo(self):
        entry = self.subscribe()
        batch = self.saved(self.rows(("2026-11-06", "Assinatura", "52.00")))
        OccurrenceOverride.objects.update(amount=Decimal("60.00"))
        self.assertEqual(self.post(f"{IMPORTS}/{batch['id']}/undo").status_code, 400)
        self.assertTrue(entry)

    def test_two_rows_do_not_take_the_same_month(self):
        self.subscribe()
        batch = self.rows(
            ("2026-11-05", "Assinatura", "52.00"), ("2026-11-06", "Assinatura", "52.00")
        )
        first, second = batch["rows"]
        # The month is taken, so the second charge is a new entry.
        self.assertEqual((first["action"], second["action"]), ("EXPECTED", "CREATE"))
        both = self.decide(
            batch,
            {
                "row_id": second["id"],
                "action": "EXPECTED",
                "matched_transaction_id": first["matched_transaction_id"],
                "matched_month": "2026-11-01",
            },
        )
        self.assertEqual(self.confirm(both).status_code, 400)

    def test_a_wrong_month_or_entry_is_refused(self):
        self.subscribe()
        batch = self.rows(("2026-11-06", "Assinatura", "52.00"))
        (row,) = batch["rows"]
        for changes in (
            {"matched_month": "2026-12-01"},
            {"matched_month": None},
            {"matched_transaction_id": 999999},
        ):
            with self.subTest(changes=changes):
                decision = {
                    "row_id": row["id"],
                    "action": "EXPECTED",
                    "matched_transaction_id": row["matched_transaction_id"],
                    "matched_month": "2026-11-01",
                    **changes,
                }
                response = self.put(f"{IMPORTS}/{batch['id']}/decisions", {"decisions": [decision]})
                self.assertEqual(response.status_code, 400, response.content)


class ExpectedMonthOfAnAccountTests(ImportTestCase):
    def rent(self, **changes):
        return self.record(
            **{
                "title": "Aluguel",
                "amount": "300.00",
                "date": "2026-10-05",
                "is_fixed": True,
                **changes,
            }
        )

    def test_the_month_takes_the_amount_and_the_date_of_the_bank(self):
        self.rent()
        self.assertEqual(self.balance(), "400.00")
        batch = self.staged(ofx((7, "-310.00", "r1", "ALUGUEL IMOBILIARIA")))
        self.assertEqual(batch["rows"][0]["action"], "EXPECTED")
        self.assertEqual(self.confirm(batch).status_code, 200)
        self.assertEqual(self.balance(), "390.00")
        override = OccurrenceOverride.objects.get()
        self.assertEqual(
            (override.month, override.amount, override.date),
            (date(2026, 11, 1), Decimal("310.00"), date(2026, 11, 7)),
        )

    def test_a_month_that_waits_for_its_confirmation_is_confirmed(self):
        self.rent(date="2026-11-05", requires_confirmation=True)
        self.assertEqual(self.balance(), "1000.00")
        batch = self.staged(ofx((6, "-300.00", "r1", "PIX ENVIADO")))
        # The amount is equal and there is one expected month.
        self.assertEqual(batch["rows"][0]["action"], "EXPECTED")
        self.assertEqual(self.confirm(batch).status_code, 200)
        self.assertEqual(self.balance(), "700.00")

    def test_a_month_already_matched_is_not_expected_any_more(self):
        self.rent()
        batch = self.staged(ofx((5, "-300.00", "r1", "Aluguel")))
        self.assertEqual(batch["rows"][0]["action"], "MATCH")
        self.confirm(batch)
        (row,) = self.staged(ofx((6, "-300.00", "r2", "Aluguel")))["rows"]
        self.assertEqual((row["expected"], row["action"]), ([], "CREATE"))

    def test_an_income_does_not_take_the_place_of_an_expense(self):
        self.rent()
        (row,) = self.staged(ofx((6, "300.00", "r1", "Aluguel")))["rows"]
        self.assertEqual(row["expected"], [])
