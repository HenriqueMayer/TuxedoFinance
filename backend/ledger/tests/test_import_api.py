import base64
from datetime import date
from decimal import Decimal
from importlib import import_module

from django.apps import apps

from banking.models import BankAccount, CardInvoice
from config.testing import ApiTestCase
from ledger.models import Transaction
from ledger.statements import ImportBatch
from reports.tests.test_api import ReportsApiTestCase

IMPORTS = "/api/imports"

CSV = "Data;Histórico;Valor;Identificador\n03/11/2026;Padaria;-25,50;a1\n05/11/2026;Salário;5.000,00;a2\n"


def ofx(*rows):
    """Return an OFX file with ``(day, amount, identifier, memo)`` rows of November 2026."""
    body = "".join(
        f"<STMTTRN><DTPOSTED>202611{day:02d}\n<TRNAMT>{amount}\n<FITID>{fitid}\n<MEMO>{memo}\n</STMTTRN>"
        for day, amount, fitid, memo in rows
    )
    return f"<OFX><CURDEF>BRL\n<ACCTID>12345\n{body}</OFX>"


STATEMENT = ofx((3, "-25.50", "f1", "Padaria"), (5, "5000.00", "f2", "Salário"))


class ImportTestCase(ReportsApiTestCase):
    """Today is 2026-11-10. The account holds 1000.00 since 2026-01-01."""

    def setUp(self):
        super().setUp()
        self.account.opening_date = date(2026, 1, 1)
        self.account.save()

    def upload(self, text=STATEMENT, name="extrato.ofx", **changes):
        payload = {
            "account_id": self.account.pk,
            "file_name": name,
            "content": base64.b64encode(text.encode()).decode(),
            **changes,
        }
        return self.post(IMPORTS, payload)

    def staged(self, text=STATEMENT, name="extrato.ofx", **changes):
        response = self.upload(text, name, **changes)
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def mapped(self, text):
        """Return a CSV file after its proposed columns are accepted."""
        staged = self.staged(text, "arquivo.csv")
        response = self.put(f"{IMPORTS}/{staged['id']}/mapping", staged["mapping"])
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def decide(self, batch, *decisions):
        response = self.put(f"{IMPORTS}/{batch['id']}/decisions", {"decisions": list(decisions)})
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def create_all(self, batch):
        return self.decide(
            batch,
            *(
                {
                    "row_id": row["id"],
                    "action": "CREATE",
                    "category_id": (self.salary if Decimal(row["amount"]) > 0 else self.market).pk,
                }
                for row in batch["rows"]
            ),
        )

    def confirm(self, batch):
        with self.captureOnCommitCallbacks(execute=True):
            return self.post(f"{IMPORTS}/{batch['id']}/confirm", {"digest": batch["digest"]})

    def balance(self):
        wallet = self.get("/api/banking/wallet").json()
        return wallet["banks"][0]["accounts"][0]["balance"]


class StagingTests(ImportTestCase):
    def test_an_ofx_file_is_ready_for_review_and_creates_nothing(self):
        batch = self.staged()
        self.assertEqual((batch["status"], batch["file_format"]), ("READY", "OFX"))
        self.assertEqual(batch["account_name"], "Nubank · Conta")
        self.assertEqual(
            [(row["date"], row["amount"], row["description"]) for row in batch["rows"]],
            [("2026-11-03", "-25.50", "Padaria"), ("2026-11-05", "5000.00", "Salário")],
        )
        # No entry has these descriptions yet, so the owner decides both rows.
        self.assertEqual([row["action"] for row in batch["rows"]], ["", ""])
        self.assertEqual(batch["undecided"], 2)
        self.assertFalse(batch["needs_opening_date"])
        self.assertEqual(Transaction.objects.count(), 0)
        self.assertEqual(self.balance(), "1000.00")

    def test_the_same_file_again_opens_the_same_import(self):
        first = self.staged()
        second = self.staged()
        self.assertEqual(first["id"], second["id"])
        self.assertEqual(ImportBatch.objects.count(), 1)
        (listed,) = self.get(IMPORTS).json()
        self.assertEqual(
            (listed["id"], listed["file_name"], listed["status"], listed["rows"]),
            (first["id"], "extrato.ofx", "READY", 2),
        )

    def test_a_csv_file_proposes_its_columns_and_waits_for_them(self):
        batch = self.staged(CSV, "extrato.csv")
        self.assertEqual((batch["status"], batch["file_format"]), ("STAGED", "CSV"))
        self.assertEqual(batch["headers"], ["Data", "Histórico", "Valor", "Identificador"])
        self.assertEqual(batch["rows"], [])
        self.assertEqual(batch["sample"][0]["Histórico"], "Padaria")
        mapping = batch["mapping"]
        self.assertEqual(
            {
                name: mapping[name]
                for name in ("date_column", "description_column", "amount_column")
            },
            {"date_column": "Data", "description_column": "Histórico", "amount_column": "Valor"},
        )
        self.assertEqual(
            (mapping["id_column"], mapping["date_format"], mapping["decimal_mark"]),
            ("Identificador", "%d/%m/%Y", ","),
        )
        response = self.put(f"{IMPORTS}/{batch['id']}/mapping", mapping)
        self.assertEqual(response.status_code, 200, response.content)
        ready = response.json()
        self.assertEqual(ready["status"], "READY")
        self.assertEqual(
            [(row["date"], row["amount"]) for row in ready["rows"]],
            [("2026-11-03", "-25.50"), ("2026-11-05", "5000.00")],
        )

    def test_wrong_columns_keep_the_file_staged(self):
        batch = self.staged(CSV, "extrato.csv")
        mapping = {**batch["mapping"], "date_format": "%Y-%m-%d"}
        response = self.put(f"{IMPORTS}/{batch['id']}/mapping", mapping)
        self.assertEqual(response.status_code, 400, response.content)
        self.assertEqual(self.get(f"{IMPORTS}/{batch['id']}").json()["status"], "STAGED")

    def test_a_file_that_is_not_a_statement_is_refused(self):
        self.assertEqual(self.upload("not a statement", "notes.csv").status_code, 400)
        self.assert_errors(self.upload(content="***"), 400, "content")
        other = ofx((3, "-1.00", "u1", "Coffee")).replace("BRL", "USD")
        self.assertEqual(self.upload(other).status_code, 400)
        self.assertEqual(ImportBatch.objects.count(), 0)

    def test_an_opening_balance_without_a_date_is_reported(self):
        self.account.opening_date = None
        self.account.save()
        batch = self.staged()
        self.assertTrue(batch["needs_opening_date"])
        # A decision that creates a record is refused until the opening balance has its date.
        decision = {
            "row_id": batch["rows"][0]["id"],
            "action": "CREATE",
            "category_id": self.market.pk,
        }
        response = self.put(f"{IMPORTS}/{batch['id']}/decisions", {"decisions": [decision]})
        self.assert_errors(response, 400, "__all__")


class SuggestionTests(ImportTestCase):
    def test_a_known_description_gets_its_category(self):
        self.record(title="padaria", amount="9.00", date="2026-10-20", category_id=self.food.pk)
        batch = self.staged()
        first, second = batch["rows"]
        self.assertEqual((first["action"], first["category_id"]), ("CREATE", self.food.pk))
        self.assertEqual(second["action"], "")
        self.assertEqual(batch["undecided"], 1)

    def test_a_row_that_equals_a_recorded_movement_is_matched(self):
        self.record(title="Pão", amount="25.50", date="2026-11-03")
        batch = self.staged()
        row = batch["rows"][0]
        self.assertEqual(row["action"], "MATCH")
        self.assertEqual([match["id"] for match in row["matches"]], [row["matched_movement_id"]])
        self.assertEqual(row["matches"][0]["label"], "Pão")

    def test_a_bank_identifier_confirmed_before_is_skipped(self):
        self.assertEqual(self.confirm(self.create_all(self.staged())).status_code, 200)
        again = self.staged(ofx((3, "-25.50", "f1", "Padaria"), (8, "-10.00", "f3", "Café")))
        first, second = again["rows"]
        self.assertEqual((first["action"], first["earlier"]), ("SKIP", "IMPORTED"))
        self.assertEqual((second["action"], second["earlier"]), ("", ""))


class ConfirmationTests(ImportTestCase):
    def test_an_update_removes_the_text_that_nothing_reads_again(self):
        for status, file_format in (("READY", "CSV"), ("READY", "OFX"), ("CONFIRMED", "CSV")):
            ImportBatch.objects.create(
                user=self.user,
                account=self.account,
                file_hash=f"{status}{file_format}",
                file_format=file_format,
                status=status,
                raw_text="text",
            )
        import_module("ledger.migrations.0003_statement_text_leaves").clear(apps, None)
        kept = ImportBatch.objects.exclude(raw_text="").values_list("status", "file_format")
        self.assertEqual(list(kept), [("READY", "CSV")])

    def test_reviewed_rows_become_entries_once(self):
        batch = self.create_all(self.staged(closing_balance="5974.50", closing_date="2026-11-05"))
        self.assertEqual(batch["undecided"], 0)
        response = self.confirm(batch)
        self.assertEqual(response.status_code, 200, response.content)
        confirmed = response.json()
        self.assertEqual(confirmed["status"], "CONFIRMED")
        self.assertEqual(
            confirmed["reconciliation"],
            {
                "date": "2026-11-05",
                "expected": "5974.50",
                "actual": "5974.50",
                "difference": "0.00",
            },
        )
        titles = sorted(Transaction.objects.values_list("title", "amount"))
        self.assertEqual(titles, [("Padaria", Decimal("25.50")), ("Salário", Decimal("5000.00"))])
        self.assertEqual(self.balance(), "5974.50")
        # A second confirmation changes nothing.
        self.assertEqual(self.confirm(batch).status_code, 200)
        self.assertEqual(Transaction.objects.count(), 2)

    def test_the_text_of_the_file_leaves_with_the_confirmation(self):
        staged = self.staged(CSV, "extrato.csv")
        self.assertIn("Padaria", ImportBatch.objects.get().raw_text)
        ready = self.put(f"{IMPORTS}/{staged['id']}/mapping", staged["mapping"]).json()
        confirmed = self.confirm(self.create_all(ready))
        self.assertEqual(confirmed.status_code, 200, confirmed.content)
        self.assertEqual(ImportBatch.objects.get().raw_text, "")
        # The review stays readable, and the same file is still known.
        self.assertEqual(len(self.get(f"{IMPORTS}/{staged['id']}").json()["rows"]), 2)
        self.assertEqual(self.staged(CSV, "extrato.csv")["id"], staged["id"])
        # The columns cannot change any more, and the answer says why.
        response = self.put(f"{IMPORTS}/{staged['id']}/mapping", staged["mapping"])
        self.assertEqual(response.status_code, 400)
        self.assertIn("unconfirmed", str(response.json()["errors"]))

    def test_a_refused_confirmation_keeps_the_text(self):
        staged = self.staged(CSV, "extrato.csv")
        ready = self.put(f"{IMPORTS}/{staged['id']}/mapping", staged["mapping"]).json()
        self.assertEqual(self.confirm(ready).status_code, 400)
        self.assertNotEqual(ImportBatch.objects.get().raw_text, "")

    def test_the_text_of_an_ofx_file_is_not_kept(self):
        # Its rows are read at once: nothing reads the text again.
        self.staged()
        self.assertEqual(ImportBatch.objects.get().raw_text, "")

    def test_a_matched_row_creates_nothing(self):
        self.record(title="Pão", amount="25.50", date="2026-11-03")
        batch = self.staged(ofx((3, "-25.50", "f1", "Padaria")))
        self.assertEqual(self.confirm(batch).status_code, 200)
        self.assertEqual(Transaction.objects.count(), 1)
        self.assertEqual(self.balance(), "974.50")

    def test_an_undecided_row_or_a_changed_review_refuses_the_confirmation(self):
        batch = self.staged()
        self.assertEqual(self.confirm(batch).status_code, 400)
        decided = self.create_all(batch)
        self.assertEqual(self.confirm(batch).status_code, 400)  # The digest of the first reading.
        self.assertEqual(Transaction.objects.count(), 0)
        self.assertEqual(self.confirm(decided).status_code, 200)

    def test_a_decision_with_a_wrong_reference_is_refused(self):
        batch = self.staged()
        row = batch["rows"][0]["id"]
        wrong = (
            {"row_id": row, "action": "CREATE"},
            {"row_id": row, "action": "CREATE", "category_id": self.salary.pk},
            {"row_id": row, "action": "MATCH", "matched_movement_id": 999999},
            {"row_id": row, "action": "TRANSFER", "counterparty_account_id": self.account.pk},
            {"row_id": 999999, "action": "SKIP"},
        )
        for decision in wrong:
            with self.subTest(decision=decision):
                response = self.put(f"{IMPORTS}/{batch['id']}/decisions", {"decisions": [decision]})
                self.assertEqual(response.status_code, 400, response.content)
        self.assertEqual(self.get(f"{IMPORTS}/{batch['id']}").json()["undecided"], 2)

    def test_a_row_can_pay_an_invoice_or_be_a_transfer(self):
        self.record(amount="200.00", instrument=f"credit:{self.manual.pk}")
        invoice = CardInvoice.objects.get(card=self.manual)
        savings = BankAccount.objects.create(
            user=self.user,
            bank=self.account.bank,
            name="Reserva",
            opening_date=date(2026, 1, 1),
        )
        batch = self.staged(
            ofx((9, "-200.00", "p1", "Pagamento fatura"), (9, "-300.00", "t1", "TED"))
        )
        self.assertEqual([item["id"] for item in batch["invoices"]], [invoice.pk])
        self.assertEqual(batch["invoices"][0]["card_name"], "Black")
        payment, transfer = batch["rows"]
        decided = self.decide(
            batch,
            {"row_id": payment["id"], "action": "PAY_INVOICE", "invoice_id": invoice.pk},
            {
                "row_id": transfer["id"],
                "action": "TRANSFER",
                "counterparty_account_id": savings.pk,
            },
        )
        self.assertEqual(self.confirm(decided).status_code, 200)
        self.assertEqual(self.balance(), "500.00")
        self.assertEqual(savings.current_balance(), Decimal("300.00"))
        invoice.refresh_from_db()
        self.assertEqual(invoice.current_state.remaining_amount, Decimal("0.00"))

    def test_an_undone_import_removes_its_entries_and_frees_the_file(self):
        batch = self.create_all(self.staged())
        self.confirm(batch)
        with self.captureOnCommitCallbacks(execute=True):
            response = self.post(f"{IMPORTS}/{batch['id']}/undo")
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["status"], "UNDONE")
        self.assertEqual(Transaction.objects.count(), 0)
        self.assertEqual(self.balance(), "1000.00")
        self.assertNotEqual(self.staged()["id"], batch["id"])

    def test_an_edited_entry_refuses_the_undo(self):
        batch = self.create_all(self.staged())
        self.confirm(batch)
        Transaction.objects.filter(title="Padaria").update(amount=Decimal("30.00"))
        self.assertEqual(self.post(f"{IMPORTS}/{batch['id']}/undo").status_code, 400)
        self.assertEqual(Transaction.objects.count(), 2)

    def test_an_import_is_discarded_before_its_confirmation_only(self):
        batch = self.staged()
        self.assertEqual(self.delete(f"{IMPORTS}/{batch['id']}").status_code, 204)
        self.assertEqual(ImportBatch.objects.count(), 0)
        batch = self.create_all(self.staged())
        self.confirm(batch)
        self.assertEqual(self.delete(f"{IMPORTS}/{batch['id']}").status_code, 400)


class MemoryTests(ImportTestCase):
    """A row that was skipped does not come back as a new one."""

    def skip_all(self, batch):
        return self.decide(
            batch, *({"row_id": row["id"], "action": "SKIP"} for row in batch["rows"])
        )

    def test_a_skipped_row_is_skipped_in_the_next_file(self):
        self.assertEqual(self.confirm(self.skip_all(self.staged())).status_code, 200)
        again = self.staged(ofx((3, "-25.50", "f1", "Padaria"), (8, "-10.00", "f3", "Café")))
        first, second = again["rows"]
        self.assertEqual((first["action"], first["earlier"]), ("SKIP", "SKIPPED"))
        self.assertEqual((second["action"], second["earlier"]), ("", ""))

    def test_the_owner_can_record_a_row_that_was_skipped_before(self):
        self.confirm(self.skip_all(self.staged()))
        again = self.create_all(self.staged(ofx((3, "-25.50", "f1", "Padaria"))))
        self.assertEqual(self.confirm(again).status_code, 200)
        self.assertEqual(Transaction.objects.count(), 1)
        # From now on the identifier is of a recorded row.
        third = self.staged(ofx((3, "-25.50", "f1", "Padaria "), (9, "-1.00", "f9", "Bala")))
        self.assertEqual(third["rows"][0]["earlier"], "IMPORTED")

    def test_a_deleted_entry_does_not_come_back(self):
        self.confirm(self.create_all(self.staged()))
        entry = Transaction.objects.get(title="Padaria")
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(self.delete(f"/api/ledger/transactions/{entry.pk}").status_code, 204)
        again = self.staged(ofx((3, "-25.50", "f1", "Padaria"), (9, "-1.00", "f9", "Bala")))
        self.assertEqual(again["rows"][0]["action"], "SKIP")

    def test_a_row_of_the_future_is_skipped_only_for_now(self):
        batch = self.staged(ofx((20, "-30.00", "p1", "Agendado")))
        self.assertEqual(batch["rows"][0]["action"], "SKIP")
        self.assertEqual(self.confirm(batch).status_code, 200)
        self.set_today(date(2026, 11, 21))
        again = self.staged(ofx((20, "-30.00", "p1", "Agendado"), (21, "-1.00", "p2", "Bala")))
        self.assertEqual((again["rows"][0]["action"], again["rows"][0]["earlier"]), ("", ""))

    def test_a_file_without_identifiers_is_remembered_by_its_rows(self):
        header = "Data;Histórico;Valor\n"
        coffee, bread = "03/11/2026;Café;-8,00\n", "04/11/2026;Pão;-9,00\n"
        self.confirm(self.skip_all(self.mapped(header + coffee + bread)))
        again = self.mapped(header + coffee + coffee + bread)
        # One coffee was seen before. The second one is new.
        self.assertEqual([row["action"] for row in again["rows"]], ["SKIP", "", "SKIP"])

    def test_a_row_before_the_opening_balance_can_only_be_skipped(self):
        self.account.opening_date = date(2026, 11, 4)
        self.account.save()
        batch = self.staged()
        first, second = batch["rows"]
        self.assertEqual((first["action"], second["action"]), ("SKIP", ""))
        response = self.put(
            f"{IMPORTS}/{batch['id']}/decisions",
            {
                "decisions": [
                    {"row_id": first["id"], "action": "CREATE", "category_id": self.market.pk}
                ]
            },
        )
        self.assertEqual(response.status_code, 400)


class NearDateTests(ImportTestCase):
    """A record some days away is offered. It is chosen only when the names agree."""

    def test_a_record_some_days_away_is_offered(self):
        self.record(title="Pão", amount="25.50", date="2026-11-01")
        (row,) = self.staged(ofx((3, "-25.50", "f1", "Padaria")))["rows"]
        self.assertEqual(row["action"], "")
        (match,) = row["matches"]
        self.assertEqual((match["label"], match["date"]), ("Pão", "2026-11-01"))

    def test_the_same_name_some_days_away_is_chosen(self):
        self.record(title="padaria", amount="25.50", date="2026-11-01")
        batch = self.staged(ofx((3, "-25.50", "f1", "Padaria")))
        self.assertEqual(batch["rows"][0]["action"], "MATCH")
        self.assertEqual(self.confirm(batch).status_code, 200)
        self.assertEqual(Transaction.objects.get().date, date(2026, 11, 1))

    def test_a_record_far_away_is_not_offered(self):
        self.record(title="Padaria", amount="25.50", date="2026-10-20")
        (row,) = self.staged(ofx((3, "-25.50", "f1", "Padaria")))["rows"]
        self.assertEqual((row["action"], row["matches"]), ("CREATE", []))

    def test_the_ticket_of_yesterday_is_not_the_ticket_of_today(self):
        self.confirm(self.create_all(self.staged(ofx((3, "-5.00", "f1", "Bilhete")))))
        for day in (3, 4):
            with self.subTest(day=day):
                batch = self.staged(ofx((day, "-5.00", f"n{day}", "Bilhete")))
                (row,) = batch["rows"]
                # On the same day the owner decides; on another day it is a new entry.
                self.assertEqual(row["action"], "" if day == 3 else "CREATE")
                self.assertEqual(len(row["matches"]), 1 if day == 3 else 0)

    def test_a_record_that_another_row_has_is_not_offered_twice(self):
        self.record(title="Padaria", amount="8.00", date="2026-11-03")
        batch = self.staged(ofx((2, "-8.00", "f1", "Padaria"), (3, "-8.00", "f2", "Padaria")))
        self.assertEqual([row["action"] for row in batch["rows"]], ["CREATE", "MATCH"])


CARD_CSV = (
    "date,title,amount\n"
    "2026-11-02,Mercado Azul,120.00\n"
    "2026-11-05,Cinema,60.00\n"
    "2026-11-06,Pagamento recebido,-300.00\n"
)


class CardTests(ImportTestCase):
    """The file of a card bill. A purchase leaves as a negative amount."""

    def upload(self, text=CARD_CSV, name="fatura.csv", **changes):
        return super().upload(
            text, name, **{"account_id": None, "card_id": self.manual.pk, **changes}
        )

    def test_the_file_of_a_card_reads_a_purchase_as_an_expense(self):
        staged = self.staged(CARD_CSV, "fatura.csv")
        self.assertEqual(
            (staged["card_id"], staged["account_name"]), (self.manual.pk, "Nubank · Black")
        )
        self.assertTrue(staged["mapping"]["purchases_positive"])
        batch = self.mapped(CARD_CSV)
        self.assertEqual(
            [(row["amount"], row["action"]) for row in batch["rows"]],
            [("-120.00", ""), ("-60.00", ""), ("300.00", "SKIP")],
        )
        self.assertFalse(batch["needs_opening_date"])

    def test_a_reviewed_row_becomes_a_purchase_of_the_card(self):
        batch = self.mapped(CARD_CSV)
        purchases = [row for row in batch["rows"] if not row["action"]]
        decided = self.create_all({**batch, "rows": purchases})
        self.assertEqual(self.confirm(decided).status_code, 200)
        self.assertEqual(
            list(
                Transaction.objects.order_by("date").values_list(
                    "title", "amount", "payment_channel", "credit_card_id"
                )
            ),
            [
                ("Mercado Azul", Decimal("120.00"), "CREDIT_CARD", self.manual.pk),
                ("Cinema", Decimal("60.00"), "CREDIT_CARD", self.manual.pk),
            ],
        )
        self.assertEqual(CardInvoice.objects.get(card=self.manual).amount, Decimal("180.00"))
        self.assertEqual(self.balance(), "1000.00")
        with self.captureOnCommitCallbacks(execute=True):
            undone = self.post(f"{IMPORTS}/{batch['id']}/undo")
        self.assertEqual(undone.status_code, 200, undone.content)
        self.assertEqual(Transaction.objects.count(), 0)

    def test_a_recorded_purchase_is_matched_and_not_recorded_again(self):
        recorded = self.record(
            title="Compras",
            amount="120.00",
            date="2026-11-02",
            instrument=f"credit:{self.manual.pk}",
        )
        # The same amount and date on another card is not this purchase.
        self.record(
            title="Outro",
            amount="60.00",
            date="2026-11-05",
            instrument=f"credit:{self.card.pk}",
        )
        market, cinema, _payment = self.mapped(CARD_CSV)["rows"]
        self.assertEqual(
            (market["action"], market["matched_transaction_id"]),
            ("MATCH", Transaction.objects.get(title="Compras").pk),
        )
        self.assertEqual((cinema["action"], cinema["matches"]), ("", []))
        self.assertTrue(recorded)

    def test_one_purchase_does_not_answer_for_two_rows(self):
        self.record(
            title="Café", amount="8.00", date="2026-11-02", instrument=f"credit:{self.manual.pk}"
        )
        batch = self.mapped("date,title,amount\n2026-11-02,A,8.00\n2026-11-02,B,8.00\n")
        purchase = Transaction.objects.get().pk
        decided = self.decide(
            batch,
            *(
                {"row_id": row["id"], "action": "MATCH", "matched_transaction_id": purchase}
                for row in batch["rows"]
            ),
        )
        self.assertEqual(self.confirm(decided).status_code, 400)

    def test_a_matched_purchase_protects_the_import_that_created_it(self):
        first = self.mapped("date,title,amount\n2026-11-02,Café,8.00\n")
        self.confirm(self.create_all(first))
        purchase = Transaction.objects.get().pk
        second = self.mapped("date,title,amount\n2026-11-02,CAFE LTDA,8.00\n")
        self.confirm(
            self.decide(
                second,
                {
                    "row_id": second["rows"][0]["id"],
                    "action": "MATCH",
                    "matched_transaction_id": purchase,
                },
            )
        )
        self.assertEqual(self.post(f"{IMPORTS}/{first['id']}/undo").status_code, 400)

    def test_an_income_or_a_cash_decision_on_a_card_is_refused(self):
        batch = self.mapped(CARD_CSV)
        market, _cinema, payment = batch["rows"]
        savings = BankAccount.objects.create(user=self.user, bank=self.account.bank, name="Reserva")
        wrong = (
            {"row_id": payment["id"], "action": "CREATE", "category_id": self.salary.pk},
            {"row_id": market["id"], "action": "TRANSFER", "counterparty_account_id": savings.pk},
            {"row_id": market["id"], "action": "PAY_INVOICE", "invoice_id": 1},
            {"row_id": market["id"], "action": "MATCH", "matched_transaction_id": 999999},
        )
        for decision in wrong:
            with self.subTest(decision=decision):
                response = self.put(f"{IMPORTS}/{batch['id']}/decisions", {"decisions": [decision]})
                self.assertEqual(response.status_code, 400, response.content)

    def test_an_identifier_belongs_to_its_card(self):
        text = ofx((3, "-25.50", "f1", "Padaria"))
        account = self.staged(text, "conta.ofx", account_id=self.account.pk, card_id=None)
        self.confirm(self.create_all(account))
        card = self.staged(text, "cartao.ofx")
        self.assertNotEqual(card["id"], account["id"])
        self.assertEqual(card["rows"][0]["earlier"], "")
        self.assertEqual(self.confirm(self.create_all(card)).status_code, 200)

    def test_a_file_is_of_one_account_or_of_one_card(self):
        self.assert_errors(self.upload(account_id=self.account.pk), 400, "account_id")
        self.assert_errors(self.upload(card_id=None), 400, "account_id")

    def test_the_card_of_another_owner_is_out_of_reach(self):
        card = self.manual.pk
        self.client.force_login(self.other)
        self.assert_errors(self.upload(card_id=card), 400, "card_id")


class OwnerTests(ImportTestCase):
    def test_the_imports_and_accounts_of_another_owner_are_out_of_reach(self):
        batch = self.staged()
        self.client.force_login(self.other)
        self.assertEqual(self.get(IMPORTS).json(), [])
        path = f"{IMPORTS}/{batch['id']}"
        self.assertEqual(self.get(path).status_code, 404)
        self.assertEqual(
            self.put(
                f"{path}/mapping", {"date_column": "a", "description_column": "b"}
            ).status_code,
            404,
        )
        self.assertEqual(self.put(f"{path}/decisions", {"decisions": []}).status_code, 404)
        self.assertEqual(self.post(f"{path}/confirm", {"digest": "x"}).status_code, 404)
        self.assertEqual(self.post(f"{path}/undo").status_code, 404)
        self.assertEqual(self.delete(path).status_code, 404)
        self.assert_errors(self.upload(), 400, "account_id")


class SessionTests(ApiTestCase):
    signed_in = False

    def test_imports_need_a_session(self):
        self.assertEqual(self.get(IMPORTS).status_code, 401)
        self.assertEqual(self.post(IMPORTS, {}).status_code, 401)
        self.assertEqual(self.get(f"{IMPORTS}/1").status_code, 401)
        self.assertEqual(self.put(f"{IMPORTS}/1/mapping", {}).status_code, 401)
        self.assertEqual(self.put(f"{IMPORTS}/1/decisions", {}).status_code, 401)
        self.assertEqual(self.post(f"{IMPORTS}/1/confirm", {}).status_code, 401)
        self.assertEqual(self.post(f"{IMPORTS}/1/undo").status_code, 401)
        self.assertEqual(self.delete(f"{IMPORTS}/1").status_code, 401)


OFX_SGML = """OFXHEADER:100
DATA:OFXSGML
VERSION:102
SECURITY:NONE
ENCODING:USASCII
CHARSET:1252
COMPRESSION:NONE
OLDFILEUID:NONE
NEWFILEUID:NONE

<OFX>
<SIGNONMSGSRSV1><SONRS><STATUS><CODE>0<SEVERITY>INFO</STATUS><DTSERVER>20261110120000[-3:BRT]<LANGUAGE>POR</SONRS></SIGNONMSGSRSV1>
<BANKMSGSRSV1><STMTTRNRS><TRNUID>1<STATUS><CODE>0<SEVERITY>INFO</STATUS>
<STMTRS><CURDEF>BRL
<BANKACCTFROM><BANKID>0341<ACCTID>12345-6<ACCTTYPE>CHECKING</BANKACCTFROM>
<BANKTRANLIST><DTSTART>20261101100000[-3:BRT]<DTEND>20261110100000[-3:BRT]
<STMTTRN><TRNTYPE>DEBIT<DTPOSTED>20261103100000[-3:BRT]<TRNAMT>-25.50<FITID>20261103001<CHECKNUM>20261103001<MEMO>PADARIA SÃO JOÃO</STMTTRN>
<STMTTRN><TRNTYPE>CREDIT<DTPOSTED>20261105100000[-3:BRT]<TRNAMT>5000.00<FITID>20261105001<CHECKNUM>20261105001<MEMO>REMUNERAÇÃO/SALÁRIO</STMTTRN>
</BANKTRANLIST>
<LEDGERBAL><BALAMT>5974.50<DTASOF>20261110100000[-3:BRT]</LEDGERBAL>
</STMTRS></STMTTRNRS></BANKMSGSRSV1>
</OFX>
"""

NUBANK_CSV = (
    "Data,Valor,Identificador,Descrição\n"
    "03/11/2026,-25.50,6543f0aa-1111-4222-8333-444455556666,Compra no débito - Padaria São João\n"
    "05/11/2026,5000.00,6543f0aa-1111-4222-8333-444455557777,Transferência recebida - ACME LTDA\n"
)

INTER_CSV = (
    " Extrato Conta Corrente \n"
    "Conta ;12345678\n"
    "Período ;01/11/2026 a 10/11/2026\n"
    "Saldo ;5.974,50\n"
    "\n"
    "Data Lançamento;Histórico;Descrição;Valor;Saldo\n"
    "03/11/2026;Compra no débito;Padaria São João;-25,50;974,50\n"
    "05/11/2026;Pix recebido;ACME LTDA;5.000,00;5.974,50\n"
)


class BankFormatTests(ImportTestCase):
    """Files in the layout that Brazilian banks export. The data is fictional."""

    def upload_bytes(self, blob, name):
        payload = {
            "account_id": self.account.pk,
            "file_name": name,
            "content": base64.b64encode(blob).decode(),
        }
        response = self.post(IMPORTS, payload)
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def rows(self, batch):
        return [(row["date"], row["amount"], row["description"]) for row in batch["rows"]]

    def test_an_ofx_file_with_an_sgml_header_in_windows_1252(self):
        batch = self.upload_bytes(OFX_SGML.encode("cp1252"), "extrato.ofx")
        self.assertEqual((batch["status"], batch["file_format"]), ("READY", "OFX"))
        self.assertEqual(
            self.rows(batch),
            [
                ("2026-11-03", "-25.50", "PADARIA SÃO JOÃO"),
                ("2026-11-05", "5000.00", "REMUNERAÇÃO/SALÁRIO"),
            ],
        )
        # The balance of the file is compared after the confirmation.
        confirmed = self.confirm(self.create_all(batch)).json()
        self.assertEqual(confirmed["reconciliation"]["difference"], "0.00")

    def test_an_ofx_file_with_decimal_commas(self):
        text = OFX_SGML.replace("-25.50", "-25,50").replace("5000.00", "5000,00")
        text = text.replace("5974.50", "5974,50")
        batch = self.upload_bytes(text.encode("cp1252"), "extrato.ofx")
        self.assertEqual([row[1] for row in self.rows(batch)], ["-25.50", "5000.00"])

    def test_the_account_csv_of_nubank(self):
        batch = self.upload_bytes(NUBANK_CSV.encode("utf-8"), "NU_123456_01NOV2026_10NOV2026.csv")
        mapping = batch["mapping"]
        self.assertEqual(
            (
                mapping["date_column"],
                mapping["description_column"],
                mapping["amount_column"],
                mapping["id_column"],
                mapping["date_format"],
                mapping["decimal_mark"],
            ),
            ("Data", "Descrição", "Valor", "Identificador", "%d/%m/%Y", "."),
        )
        ready = self.put(f"{IMPORTS}/{batch['id']}/mapping", mapping).json()
        self.assertEqual(
            self.rows(ready),
            [
                ("2026-11-03", "-25.50", "Compra no débito - Padaria São João"),
                ("2026-11-05", "5000.00", "Transferência recebida - ACME LTDA"),
            ],
        )

    def test_a_csv_with_lines_before_its_header(self):
        batch = self.upload_bytes(INTER_CSV.encode("utf-8"), "Extrato-01-11-2026-a-10-11-2026.csv")
        self.assertEqual(
            batch["headers"], ["Data Lançamento", "Histórico", "Descrição", "Valor", "Saldo"]
        )
        mapping = batch["mapping"]
        self.assertEqual(
            (mapping["date_column"], mapping["amount_column"], mapping["decimal_mark"]),
            ("Data Lançamento", "Valor", ","),
        )
        ready = self.put(f"{IMPORTS}/{batch['id']}/mapping", mapping).json()
        self.assertEqual([row[1] for row in self.rows(ready)], ["-25.50", "5000.00"])
