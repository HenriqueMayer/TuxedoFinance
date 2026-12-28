"""A connection against an invented bank whose answers each test chooses."""

import json
import logging
from datetime import date, datetime, timedelta
from decimal import Decimal
from io import StringIO
from pathlib import Path
from unittest import mock

from django.conf import settings
from django.core.management import call_command
from django.test import override_settings
from django.utils import timezone

from accounts import records
from accounts.models import SecurityEvent
from banking.models import Bank, BankAccount, CardInvoice, CreditCard
from config import clock
from config.testing import PASSWORD
from connections import adapters, services
from connections.adapters import BankError, BankState, RemoteAccount, RemoteBill, RemoteRow
from connections.models import Connection, LinkedAccount
from ledger.bank_rows import BankRow
from ledger.models import Transaction
from ledger.statements import ImportBatch, ImportedRow
from ledger.tests.test_import_api import IMPORTS, ImportTestCase

API = "/api/connections"
READ_AT = datetime(2026, 11, 10, 12, tzinfo=timezone.get_default_timezone())


def row(key, day, amount, description, *, pending=False, **changes):
    return RemoteRow(
        BankRow(key, date(2026, 11, day), Decimal(amount), description, **changes), pending
    )


class FakeBank:
    """It has one account and one card, and it accepts the key ``good``."""

    def __init__(self):
        self.values = []
        self.problem = ""
        self.consent_until = date(2027, 11, 1)
        self.balance = Decimal("974.50")
        self.found = {
            "a": [row("1", 3, "-25.50", "Padaria"), row("2", 5, "5000.00", "Salário")],
            "c": [row("1", 4, "-80.00", "Farmácia")],
        }
        self.billed = []
        self.failure = {}

    def open(self, values):
        self.values.append(values)
        if values["key"] != "good":
            raise BankError(adapters.WRONG_KEYS)
        return self

    def state(self):
        return BankState("Banco Azul", READ_AT, self.consent_until, self.problem)

    def accounts(self):
        return [
            RemoteAccount("a", "Conta corrente", adapters.ACCOUNT, self.balance),
            RemoteAccount("c", "Cartão", adapters.CARD),
        ]

    def rows(self, account, since):
        if account.id in self.failure:
            raise self.failure[account.id]
        return [item for item in self.found[account.id] if item.row.date >= since]

    def bills(self, account):
        if isinstance(self.billed, Exception):
            raise self.billed
        return self.billed


@override_settings(BANK_SERVICES=["invented"])
class ConnectionTestCase(ImportTestCase):
    def setUp(self):
        super().setUp()
        self.bank = FakeBank()
        opened = mock.patch("connections.adapters.invented.open_bank", self.bank.open)
        opened.start()
        self.addCleanup(opened.stop)

    def confirm_password(self):
        self.post("/api/auth/confirm-password", {"password": PASSWORD})

    def without_password(self):
        """Return a context in which the password was typed long ago."""
        return mock.patch("time.time", return_value=timezone.now().timestamp() + 3600)

    def connect(self, key="good", bank="blue", **changes):
        self.confirm_password()
        return self.post(
            API, {"service": "invented", "values": {"key": key, "bank": bank}, **changes}
        )

    def linked(self, target=None, since="2026-11-01", kind="ACCOUNT"):
        """Connect once, and say which account here is the one of ``kind``."""
        if not Connection.objects.exists():
            self.assertEqual(self.connect().status_code, 200)
        linked = LinkedAccount.objects.get(kind=kind)
        target = target or (
            f"account:{self.account.pk}" if kind == "ACCOUNT" else f"credit:{self.manual.pk}"
        )
        response = self.put(f"{API}/accounts/{linked.pk}", {"target": target, "since": since})
        self.assertEqual(response.status_code, 200, response.content)
        return linked

    def read(self):
        response = self.post(f"{API}/{Connection.objects.get().pk}/read")
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()["connections"][0]

    def review(self):
        batch = ImportBatch.objects.filter(status="READY").first()
        return self.get(f"{IMPORTS}/{batch.pk}").json() if batch else None

    def texts(self):
        review = self.review()
        return [item["description"] for item in review["rows"]] if review else []

    def record_all(self):
        response = self.confirm(self.create_all(self.review()))
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()


class KeyTests(ConnectionTestCase):
    def test_a_connection_lists_the_accounts_and_reads_nothing(self):
        answer = self.connect().json()
        (connection,) = answer["connections"]
        self.assertEqual((connection["name"], connection["problem"]), ("Banco Azul", ""))
        self.assertEqual(connection["consent_until"], "2027-11-01")
        self.assertIsNone(connection["good_at"])
        self.assertEqual(
            [(item["name"], item["kind"], item["target"]) for item in connection["accounts"]],
            [("Conta corrente", "ACCOUNT", None), ("Cartão", "CARD", None)],
        )
        self.read()
        self.assertEqual(ImportBatch.objects.count(), 0)

    def test_the_keys_are_encrypted_and_never_leave(self):
        self.bank.open = None  # Only the stored text matters here.
        with mock.patch("connections.adapters.invented.open_bank", FakeBank().open):
            answer = self.connect(bank="my-own-identifier")
        for text in (answer.content.decode(), self.get(API).content.decode()):
            self.assertNotIn("my-own-identifier", text)
        connection = Connection.objects.get()
        self.assertNotIn("my-own-identifier", json.dumps(connection.secrets))
        self.assertNotIn(b"Connection", records.export(self.user))
        # A value that is moved to another field does not open.
        connection.secrets["key"] = connection.secrets["bank"]
        connection.save()
        self.read()
        self.assertEqual(Connection.objects.get().problem, adapters.KEY_LOST)

    def test_the_key_of_the_secrets_can_be_replaced(self):
        self.linked()
        before = Connection.objects.get().secrets
        call_command("replace_key", stdout=StringIO())
        self.assertNotEqual(Connection.objects.get().secrets, before)
        self.assertEqual(self.read()["problem"], "")

    def test_a_lost_key_is_said(self):
        self.linked()
        with override_settings(KEY_FILE=Path(settings.KEY_FILE).with_name("lost.key")):
            self.assertIn("key", self.read()["problem"])
        self.assertIsNone(Connection.objects.get().good_at)

    def test_refused_and_missing_values_store_nothing(self):
        self.assert_errors(self.connect(key="bad"), 400, "__all__")
        self.assert_errors(self.connect(bank=" "), 400, "bank")
        self.assert_errors(self.connect(bank="x" * 501), 400, "bank")
        self.assert_errors(self.connect(service="other"), 400, "service")
        self.assertEqual(Connection.objects.count(), 0)

    def test_another_bank_uses_the_shared_key_of_the_first(self):
        self.connect()
        first = Connection.objects.get()
        self.assert_errors(self.connect(), 400, "__all__")  # The same bank again.
        self.assertEqual(self.connect(key="", bank="green", keys_of=first.pk).status_code, 200)
        self.assertEqual(self.bank.values[-1], {"key": "good", "bank": "green"})
        # A value that is not shared is typed for each bank.
        self.assert_errors(self.connect(key="", bank="", keys_of=first.pk), 400, "bank")

    def test_the_password_comes_before_a_connection_and_before_its_end(self):
        with self.without_password():
            answer = self.post(API, {"service": "invented", "values": {"key": "good", "bank": "b"}})
            self.assertEqual(answer.status_code, 403)
        self.connect()
        path = f"{API}/{Connection.objects.get().pk}"
        with self.without_password():
            self.assertEqual(self.delete(path).status_code, 403)
        self.assertEqual(Connection.objects.count(), 1)
        self.confirm_password()
        self.assertEqual(self.delete(path).status_code, 200)
        self.assertEqual(Connection.objects.count(), 0)
        kinds = SecurityEvent.objects.values_list("kind", flat=True)
        self.assertEqual(list(kinds)[:2], ["BANK_REMOVED", "BANK_CONNECTED"])

    def test_without_a_service_nothing_is_offered(self):
        self.assertTrue(self.get("/api/session").json()["connects_banks"])
        self.linked()
        with override_settings(BANK_SERVICES=[]):
            self.assertEqual(self.get(API).json()["services"], [])
            self.assert_errors(self.connect(bank="green"), 400, "service")
            calls = len(self.bank.values)
            services.read_due()
            self.assertIn("does not use", self.read()["problem"])
            self.assertEqual(len(self.bank.values), calls)
            # A connection that exists can still be removed.
            self.assertTrue(self.get("/api/session").json()["connects_banks"])
            Connection.objects.all().delete()
            self.assertFalse(self.get("/api/session").json()["connects_banks"])


class AccessTests(ConnectionTestCase):
    def paths(self):
        self.linked()
        connection = Connection.objects.get()
        return [
            ("post", f"{API}/{connection.pk}/read", {}),
            ("put", f"{API}/accounts/{connection.accounts.first().pk}", {"target": None}),
            ("delete", f"{API}/{connection.pk}", None),
        ]

    def test_each_operation_needs_a_session(self):
        paths = [("post", API, {"service": "invented", "values": {}}), *self.paths()]
        self.client.logout()
        self.assertEqual(self.get(API).status_code, 401)
        self.assertEqual(self.post(f"{API}/changes/1/seen").status_code, 401)
        for method, path, payload in paths:
            with self.subTest(path=path):
                options = {} if payload is None else {"payload": payload}
                self.assertEqual(getattr(self, method)(path, **options).status_code, 401)

    def test_another_user_sees_and_changes_nothing(self):
        paths = self.paths()
        self.read()
        self.record_all()
        ImportedRow.objects.update(bank_amount=1)
        changed = ImportedRow.objects.first()
        lender = Connection.objects.get()
        self.client.force_login(self.other)
        self.confirm_password()
        answer = self.get(API).json()
        self.assertEqual((answer["connections"], answer["changed"]), ([], []))
        self.assertEqual(self.post(f"{API}/changes/{changed.pk}/seen").status_code, 404)
        self.assert_errors(self.connect(key="", keys_of=lender.pk), 400, "keys_of")
        for method, path, payload in paths:
            with self.subTest(path=path):
                options = {} if payload is None else {"payload": payload}
                self.assertEqual(getattr(self, method)(path, **options).status_code, 404)
        self.assertEqual(Connection.objects.count(), 1)


class LinkTests(ConnectionTestCase):
    def test_an_account_is_linked_to_one_of_the_same_kind_of_the_owner(self):
        self.connect()
        linked = LinkedAccount.objects.get(kind="ACCOUNT")
        path = f"{API}/accounts/{linked.pk}"
        bank = Bank.objects.create(user=self.other, name="Outro")
        foreign = BankAccount.objects.create(user=self.other, bank=bank, name="Outra")
        for target in (f"credit:{self.card.pk}", f"account:{foreign.pk}", "account:x", "nothing"):
            with self.subTest(target=target):
                self.assert_errors(
                    self.put(path, {"target": target, "since": "2026-11-01"}), 400, "target"
                )
        mine = f"account:{self.account.pk}"
        self.assert_errors(self.put(path, {"target": mine}), 400, "since")
        self.assert_errors(self.put(path, {"target": mine, "since": "2026-11-11"}), 400, "since")

    def test_one_account_here_is_one_account_of_a_bank(self):
        self.linked()
        self.connect(bank="green")
        other = LinkedAccount.objects.get(kind="ACCOUNT", account=None)
        answer = self.put(
            f"{API}/accounts/{other.pk}",
            {"target": f"account:{self.account.pk}", "since": "2026-11-01"},
        )
        self.assert_errors(answer, 400, "target")

    def test_the_rows_that_wait_leave_with_a_wrong_link(self):
        linked = self.linked(kind="CARD")
        self.read()
        self.assertEqual(self.texts(), ["Farmácia"])
        self.linked(target=f"credit:{self.card.pk}", kind="CARD")
        self.assertIsNone(self.review())
        self.read()
        self.assertEqual(self.review()["card_id"], self.card.pk)
        self.put(f"{API}/accounts/{linked.pk}", {"target": None})
        self.assertIsNone(self.review())
        self.read()
        self.assertIsNone(self.review())


class ReadTests(ConnectionTestCase):
    def test_a_read_fills_the_review_and_records_nothing(self):
        self.linked()
        state = self.read()
        self.assertEqual(state["problem"], "")
        self.assertIsNotNone(state["good_at"])
        review = self.review()
        self.assertEqual(state["accounts"][0]["reviews"], [{"id": review["id"], "rows": 2}])
        self.assertEqual((review["file_format"], review["status"]), ("BANK", "READY"))
        self.assertEqual(review["file_name"], "Banco Azul · Conta corrente")
        self.assertEqual(self.texts(), ["Padaria", "Salário"])
        self.assertEqual(Transaction.objects.count(), 0)
        self.assertEqual(self.balance(), "1000.00")

    def test_the_balance_of_the_bank_is_compared_and_not_recorded(self):
        self.linked()
        self.read()
        check = self.record_all()["reconciliation"]
        self.assertEqual((check["expected"], check["actual"]), ("974.50", "5974.50"))
        self.assertEqual(self.balance(), "5974.50")

    def test_reviewed_rows_do_not_come_back_also_when_skipped_or_deleted(self):
        self.linked()
        self.read()
        first, second = self.review()["rows"]
        batch = self.decide(
            self.review(),
            {"row_id": first["id"], "action": "SKIP"},
            {"row_id": second["id"], "action": "CREATE", "category_id": self.salary.pk},
        )
        self.assertEqual(self.confirm(batch).status_code, 200)
        Transaction.objects.all().delete()
        self.bank.found["a"].append(row("3", 9, "-10.00", "Café"))
        self.read()
        self.assertEqual(self.texts(), ["Café"])

    def test_a_discarded_or_undone_review_can_be_read_again(self):
        self.linked()
        self.read()
        self.delete(f"{IMPORTS}/{self.review()['id']}")
        self.read()
        self.assertEqual(self.texts(), ["Padaria", "Salário"])
        done = self.record_all()
        self.read()
        self.assertIsNone(self.review())
        self.assertEqual(self.post(f"{IMPORTS}/{done['id']}/undo").status_code, 200)
        self.read()
        self.assertEqual(self.texts(), ["Padaria", "Salário"])

    def test_a_second_read_keeps_the_decisions_and_adds_what_is_new(self):
        self.linked()
        self.read()
        first = self.review()["rows"][0]
        self.decide(
            self.review(),
            {"row_id": first["id"], "action": "CREATE", "category_id": self.food.pk},
        )
        self.bank.found["a"].append(row("3", 9, "-10.00", "Café"))
        self.read()
        rows = self.review()["rows"]
        self.assertEqual([item["description"] for item in rows], ["Padaria", "Salário", "Café"])
        self.assertEqual((rows[0]["id"], rows[0]["action"]), (first["id"], "CREATE"))
        self.assertEqual(ImportBatch.objects.count(), 1)

    def test_a_row_that_waits_follows_the_bank(self):
        self.linked()
        self.read()
        first = self.review()["rows"][0]
        self.decide(
            self.review(),
            {"row_id": first["id"], "action": "CREATE", "category_id": self.food.pk},
        )
        self.bank.found["a"] = [row("1", 3, "-27.00", "Padaria")]
        self.read()
        (left,) = self.review()["rows"]
        # The value changed, so the owner decides again.
        self.assertEqual((left["amount"], left["action"]), ("-27.00", ""))

    def test_a_correction_of_the_bank_is_shown_and_changes_no_record(self):
        self.linked()
        self.read()
        self.record_all()
        self.bank.found["a"][0] = row("1", 3, "-27.00", "Padaria")
        self.read()
        (changed,) = self.get(API).json()["changed"]
        self.assertEqual((changed["amount"], changed["bank_amount"]), ("-25.50", "-27.00"))
        self.assertEqual(self.balance(), "5974.50")
        self.post(f"{API}/changes/{changed['id']}/seen")
        self.read()
        self.assertEqual(self.get(API).json()["changed"], [])

    def test_a_pending_or_future_row_is_counted_and_not_reviewed(self):
        self.linked()
        self.bank.found["a"] += [
            row("3", 10, "-10.00", "Café", pending=True),
            row("4", 20, "-99.00", "Agendado"),
        ]
        self.assertEqual(self.read()["accounts"][0]["pending"], 2)
        self.assertEqual(self.texts(), ["Padaria", "Salário"])

    def test_rows_before_the_chosen_day_do_not_enter(self):
        self.linked(since="2026-11-04")
        # A service that ignores the day.
        self.bank.rows = lambda account, since: self.bank.found[account.id]
        self.read()
        self.assertEqual(self.texts(), ["Salário"])

    def test_the_same_identifier_in_two_accounts_is_two_rows(self):
        self.linked()
        self.linked(kind="CARD")
        self.read()
        self.assertEqual(ImportedRow.objects.filter(external_id="invented:1").count(), 2)

    def test_more_rows_than_a_review_holds_make_another_review(self):
        self.linked()
        self.bank.found["a"] = [row(str(n), 1 + n % 9, "-1.00", f"Loja {n}") for n in range(501)]
        reviews = self.read()["accounts"][0]["reviews"]
        self.assertEqual(sorted(item["rows"] for item in reviews), [1, 500])
        self.read()
        self.assertEqual(ImportedRow.objects.count(), 501)


class CardTests(ConnectionTestCase):
    def test_the_service_says_the_installment_and_the_text_does_not(self):
        self.linked(kind="CARD")
        self.bank.found["c"] = [
            # The day of the purchase, in the third month of the plan.
            row(
                "1",
                4,
                "-50.00",
                "Loja Azul",
                installment=3,
                installments=4,
                purchase_date=date(2026, 11, 4),
            )
        ]
        self.read()
        review = self.review()
        (only,) = review["rows"]
        self.assertEqual((only["installment"], only["installments"]), (3, 4))
        self.assertEqual(only["bill_month"], "2027-01-01")
        batch = self.decide(
            review, {"row_id": only["id"], "action": "PLAN", "category_id": self.market.pk}
        )
        self.assertEqual(self.confirm(batch).status_code, 200)
        purchase = Transaction.objects.get()
        self.assertEqual((purchase.title, purchase.installments), ("Loja Azul", 2))
        self.assertEqual(purchase.amount, Decimal("100.00"))

    def test_a_row_whose_purchase_left_is_decided_again(self):
        self.linked(kind="CARD")
        card = CreditCard.objects.get(pk=self.manual.pk)
        self.assertEqual(card.closing_day, 24)
        first = row("1", 4, "-50.00", "Loja Azul 1/2")
        second = RemoteRow(BankRow("2", date(2026, 11, 5), Decimal("-50.00"), "Loja Azul 2/2"))
        self.bank.found["c"] = [first, second]
        self.read()
        one, two = self.review()["rows"]
        ImportedRow.objects.filter(pk=one["id"]).update(action="PLAN", category=self.market)
        ImportedRow.objects.filter(pk=two["id"]).update(action="JOIN", joined_row=one["id"])
        self.bank.found["c"] = [second]
        self.read()
        (left,) = self.review()["rows"]
        self.assertEqual((left["description"], left["action"]), ("Loja Azul 2/2", ""))


class FailureTests(ConnectionTestCase):
    def setUp(self):
        super().setUp()
        self.linked()
        self.linked(kind="CARD")
        self.good_at = self.read()["good_at"]
        self.rows = ImportedRow.objects.count()

    def assert_kept(self, state, problem):
        self.assertEqual(Connection.objects.get().problem, problem)
        self.assertNotEqual(state["problem"], "")
        self.assertEqual(state["good_at"], self.good_at)
        self.assertEqual(ImportedRow.objects.count(), self.rows)

    def test_a_refused_key_changes_nothing(self):
        with mock.patch.object(self.bank, "state", side_effect=BankError(adapters.WRONG_KEYS)):
            self.assert_kept(self.read(), adapters.WRONG_KEYS)

    def test_a_bank_that_sends_nothing_did_not_work(self):
        self.bank.found["a"] = []
        self.assert_kept(self.read(), adapters.EMPTY)

    def test_a_part_adds_its_rows_and_removes_none(self):
        self.bank.failure["c"] = BankError(adapters.UNREACHABLE)
        self.bank.found["a"] = [row("3", 9, "-10.00", "Café")]
        state = self.read()
        self.rows += 1
        self.assert_kept(state, adapters.PARTIAL)

    def test_an_account_that_left_the_service_is_a_part(self):
        accounts = self.bank.accounts()[:1]
        with mock.patch.object(self.bank, "accounts", return_value=accounts):
            self.assert_kept(self.read(), adapters.PARTIAL)

    def test_an_ended_consent_is_said_and_old_rows_stay(self):
        self.bank.problem = adapters.ENDED
        self.bank.found["a"] = [row("1", 3, "-25.50", "Padaria")]
        state = self.read()
        self.assertIn("consent ended", state["problem"])
        self.assert_kept(state, adapters.ENDED)

    def test_an_unknown_error_does_not_reach_the_screen_or_the_log(self):
        secret = ValueError("the value of the bank")
        logger = logging.getLogger("connections.services")
        with (
            mock.patch.object(self.bank, "state", side_effect=secret),
            self.assertLogs(logger, "ERROR") as log,
        ):
            state = self.read()
        self.assert_kept(state, adapters.STRANGE)
        self.assertNotIn("value of the bank", state["problem"] + "".join(log.output))
        self.assertIn("ValueError", log.output[0])

    def test_a_good_read_after_a_failure_clears_it(self):
        self.bank.found["a"], before = [], self.bank.found["a"]
        self.read()
        self.bank.found["a"] = before
        state = self.read()
        self.assertEqual(state["problem"], "")
        self.assertGreater(state["good_at"], self.good_at)

    def test_every_problem_has_a_text(self):
        codes = [
            value
            for name, value in vars(adapters).items()
            if name.isupper() and isinstance(value, str) and value not in ("ACCOUNT", "CARD")
        ]
        self.assertGreater(len(codes), 10)
        for code in codes:
            self.assertTrue(services.problem_text(code), code)


class DailyReadTests(ConnectionTestCase):
    def setUp(self):
        super().setUp()
        self.linked()
        self.calls = mock.patch.object(services, "read", wraps=services.read).start()
        self.addCleanup(mock.patch.stopall)

    def set_connection(self, **changes):
        Connection.objects.update(**changes)

    def test_it_reads_once_a_day(self):
        call_command("run_due")
        call_command("run_due")
        self.assertEqual(self.calls.call_count, 1)
        # The instant of a read is real, and only the day of today is fixed in these tests.
        tomorrow = clock.local_date(timezone.now()) + timedelta(days=1)
        with mock.patch("config.clock.today", return_value=tomorrow):
            self.set_connection(tried_at=timezone.now() - timedelta(days=1))
            services.read_due()
        self.assertEqual(self.calls.call_count, 2)

    def test_a_failure_is_tried_again_after_some_hours(self):
        self.bank.problem = adapters.OLD
        services.read_due()
        services.read_due()
        self.assertEqual(self.calls.call_count, 1)
        self.set_connection(tried_at=timezone.now() - services.TRY_AGAIN - timedelta(seconds=1))
        services.read_due()
        self.assertEqual(self.calls.call_count, 2)

    def test_a_bank_without_a_linked_account_is_not_called(self):
        LinkedAccount.objects.update(account=None)
        services.read_due()
        self.assertEqual(self.calls.call_count, 0)

    def test_two_processes_do_not_read_together(self):
        connection = Connection.objects.get()
        calls = len(self.bank.values)
        self.set_connection(started_at=timezone.now())
        self.assertFalse(services.read(connection))
        self.assertEqual(len(self.bank.values), calls)
        self.set_connection(started_at=timezone.now() - services.INTERRUPTED * 2)
        self.assertTrue(services.read(connection))

    def test_a_backup_that_fails_does_not_stop_the_read(self):
        with (
            mock.patch("backups.services.run_due", side_effect=OSError("No space")),
            self.assertRaises(OSError),
        ):
            call_command("run_due")
        self.assertEqual(self.calls.call_count, 1)

    def test_a_connection_removed_during_the_read_leaves_nothing(self):
        connection = Connection.objects.get()

        def rows(account, since):
            Connection.objects.all().delete()
            return self.bank.found[account.id]

        self.bank.rows = rows
        services.read(connection)
        self.assertEqual(Connection.objects.count(), 0)
        self.assertEqual(ImportBatch.objects.count(), 0)


class InventedBankTests(ImportTestCase):
    @override_settings(BANK_SERVICES=["invented"])
    def test_it_works_as_an_adapter(self):
        values = {"key": "k", "bank": "Banco Inventado"}
        connection = services.connect(self.user, "invented", values)
        for linked in connection.accounts.all():
            target = (
                f"account:{self.account.pk}"
                if linked.kind == "ACCOUNT"
                else f"credit:{self.manual.pk}"
            )
            services.link(self.user, linked, target, date(2026, 10, 1))
        services.read(connection)
        self.assertEqual(Connection.objects.get().problem, "")
        self.assertEqual(ImportedRow.objects.count(), 6)
        self.assertEqual(LinkedAccount.objects.get(kind="CARD").pending, 1)


class BillTests(ConnectionTestCase):
    """The card of the bank is ``manual``, or ``card``: both close on day 24."""

    def setUp(self):
        super().setUp()
        self.bank.found["a"] = []

    def bought(self, amount="80.00", card=None, **changes):
        return self.record(
            amount=amount,
            instrument=f"credit:{(card or self.manual).pk}",
            **{"date": "2026-11-04", **changes},
        )

    def invoice(self, card=None):
        found = CardInvoice.objects.filter(card=card or self.manual).order_by("reference_month")
        return self.get(f"/api/banking/invoices/{found.first().pk}").json()

    def link_card(self, card=None, since="2026-10-01"):
        return self.linked(target=f"credit:{(card or self.manual).pk}", since=since, kind="CARD")

    def test_a_connected_card_never_pays_its_invoice_by_itself(self):
        self.bought(card=self.card, date="2026-10-05")
        self.assertEqual(self.invoice(self.card)["status"], "PAID")
        self.assertEqual(self.balance(), "920.00")
        with self.captureOnCommitCallbacks(execute=True):
            self.link_card(self.card)
        self.assertEqual(self.invoice(self.card)["status"], "OVERDUE")
        self.assertEqual(self.balance(), "1000.00")

    def test_the_invoices_before_the_first_day_of_the_connection_stay(self):
        self.bought(card=self.card, date="2026-09-05")
        with self.captureOnCommitCallbacks(execute=True):
            self.link_card(self.card, since="2026-11-02")
        self.assertEqual(self.invoice(self.card)["status"], "PAID")

    def test_a_connected_card_keeps_the_confirmed_payments(self):
        self.link_card()
        url = f"/api/banking/credit-cards/{self.manual.pk}"
        card = self.get(url).json()
        self.assertTrue(card["connected"])
        change = {"name": "Black", "closing_day": 24, "due_day": 5, "confirm_payments": False}
        self.assert_errors(self.put(url, change), 400, "confirm_payments")
        self.put(f"{API}/accounts/{LinkedAccount.objects.get(kind='CARD').pk}", {"target": None})
        self.assertEqual(self.put(url, change).status_code, 200)
        self.assertFalse(self.get(url).json()["connected"])

    def test_the_total_of_the_bank_is_shown_beside_the_invoice(self):
        self.bought()
        self.link_card()
        self.assertIsNone(self.invoice()["bank_bill"])
        # A holiday moves the due date by some days.
        self.bank.billed = [RemoteBill("b1", date(2026, 12, 7), Decimal("95.50"))]
        self.read()
        self.assertEqual(
            self.invoice()["bank_bill"],
            {"amount": "95.50", "due_date": "2026-12-07", "difference": "15.50"},
        )
        self.assertEqual(self.invoice()["amount"], "80.00")
        self.bank.billed = [RemoteBill("b1", date(2026, 12, 7), Decimal("80.00"))]
        self.read()
        self.assertEqual(self.invoice()["bank_bill"]["difference"], "0.00")

    def test_a_failure_of_the_bills_keeps_the_rows_and_the_bills_of_before(self):
        self.bought()
        self.link_card()
        self.bank.billed = [RemoteBill("b1", date(2026, 12, 5), Decimal("80.00"))]
        self.read()
        self.bank.billed = BankError(adapters.STRANGE)
        self.bank.found["c"].append(row("2", 6, "-9.00", "Café"))
        self.assertEqual(self.read()["problem"], "")
        self.assertIn("Café", self.texts())
        self.assertIsNotNone(self.invoice()["bank_bill"])

    def test_the_bills_leave_with_the_link(self):
        self.bought()
        linked = self.link_card()
        self.bank.billed = [RemoteBill("b1", date(2026, 12, 5), Decimal("80.00"))]
        self.read()
        self.put(f"{API}/accounts/{linked.pk}", {"target": None})
        self.assertIsNone(self.invoice()["bank_bill"])

    def test_the_bank_says_the_invoice_of_a_purchase(self):
        self.link_card()
        # Bought two days before the closing day here, and billed by the bank a month later.
        self.bank.billed = [RemoteBill("b1", date(2026, 12, 5), Decimal("80.00"))]
        self.bank.found["c"] = [row("1", 4, "-80.00", "Farmácia", bill_id="b1")]
        self.bank.found["c"] += [
            RemoteRow(BankRow("2", date(2026, 10, 22), Decimal("-30.00"), "Livraria", bill_id="b1"))
        ]
        self.read()
        self.record_all()
        self.assertEqual(self.invoice()["reference_month"], "2026-11-01")
        self.assertEqual(self.invoice()["amount"], "110.00")

    def test_a_debit_with_the_value_of_an_open_invoice_is_proposed_as_its_payment(self):
        self.bought(date="2026-10-05")
        self.bank.found["a"] = [row("9", 5, "-80.00", "PGTO FATURA CARTAO")]
        self.linked(since="2026-10-01")
        self.read()
        (payment,) = self.review()["rows"]
        self.assertEqual(payment["action"], "PAY_INVOICE")
        self.assertEqual(self.confirm(self.review()).status_code, 200)
        self.assertEqual(self.invoice()["status"], "PAID")
        self.assertEqual(self.balance(), "920.00")

    def test_a_debit_that_does_not_read_like_a_payment_waits(self):
        self.bought(date="2026-10-05")
        self.bank.found["a"] = [row("9", 5, "-80.00", "Restaurante")]
        self.linked(since="2026-10-01")
        self.read()
        self.assertEqual(self.review()["rows"][0]["action"], "")

    def test_the_payment_is_proposed_after_the_purchases_are_recorded(self):
        self.bank.found["a"] = [row("9", 5, "-80.00", "PGTO FATURA CARTAO")]
        self.bank.found["c"] = [
            RemoteRow(BankRow("1", date(2026, 10, 5), Decimal("-80.00"), "Farmácia"))
        ]
        self.linked(since="2026-10-01")
        self.link_card()
        self.read()
        card = ImportBatch.objects.get(card=self.manual)
        batch = self.get(f"{IMPORTS}/{card.pk}").json()
        self.assertEqual(self.confirm(self.create_all(batch)).status_code, 200)
        self.assertEqual(self.review()["rows"][0]["action"], "PAY_INVOICE")
