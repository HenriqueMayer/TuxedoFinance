"""The accounts and cards that a new owner creates from the banks that are connected."""

from datetime import date
from decimal import Decimal

from banking.models import Bank, BankAccount, CreditCard
from connections import adapters
from connections.adapters import BankError, RemoteAccount, RemoteBill
from connections.models import Connection, LinkedAccount
from connections.tests.test_api import API, ConnectionTestCase, row
from ledger.models import Transaction

SETUP = f"{API}/setup"


class SetupTestCase(ConnectionTestCase):
    def setUp(self):
        super().setUp()
        self.connect()
        self.conta = LinkedAccount.objects.get(kind="ACCOUNT")
        self.cartao = LinkedAccount.objects.get(kind="CARD")

    def preview(self, since="2026-11-01"):
        response = self.post(f"{SETUP}/preview", {"since": since})
        self.assertEqual(response.status_code, 200, response.content)
        return {item["linked_id"]: item for item in response.json()["items"]}

    def new_account(self, **changes):
        return {
            "linked_id": self.conta.pk,
            "bank_name": "Banco Azul",
            "name": "Conta corrente",
            "opening_balance": "100.00",
            **changes,
        }

    def new_card(self, **changes):
        return {
            "linked_id": self.cartao.pk,
            "account": f"new:{self.conta.pk}",
            "name": "Cartão",
            "closing_day": 25,
            "due_day": 2,
            **changes,
        }

    def create(self, accounts=(), cards=(), since="2026-11-01"):
        return self.post(SETUP, {"since": since, "accounts": list(accounts), "cards": list(cards)})


class PreviewTests(SetupTestCase):
    def test_it_proposes_what_the_bank_says_and_records_nothing(self):
        before = (BankAccount.objects.count(), CreditCard.objects.count())
        items = self.preview()
        account, card = items[self.conta.pk], items[self.cartao.pk]
        self.assertEqual(
            (account["kind"], account["bank_name"], account["name"], account["problem"]),
            ("ACCOUNT", "Banco Azul", "Conta corrente", ""),
        )
        self.assertEqual(account["bank_balance"], "974.50")
        # 974.50 today, less the 5000.00 that arrived and plus the 25.50 that left.
        self.assertEqual(account["opening_balance"], "-4000.00")
        self.assertEqual((card["kind"], card["name"]), ("CARD", "Cartão"))
        self.assertEqual(card["account"], f"new:{self.conta.pk}")
        self.assertIsNone(card["opening_balance"])
        after = (BankAccount.objects.count(), CreditCard.objects.count())
        self.assertEqual(before, after)

    def test_the_first_day_moves_the_balance_and_a_pending_row_does_not(self):
        self.assertEqual(self.preview("2026-11-04")[self.conta.pk]["opening_balance"], "-4025.50")
        self.bank.found["a"].append(row("9", 9, "-10.00", "Espera", pending=True))
        self.assertEqual(self.preview("2026-11-10")[self.conta.pk]["opening_balance"], "974.50")

    def test_the_days_of_a_card_come_from_the_bank_or_stay_empty(self):
        card = self.preview()[self.cartao.pk]
        self.assertEqual((card["closing_day"], card["due_day"]), (None, None))
        # A bank moves a due date that is not a working day: the usual day wins.
        self.bank.billed = [
            RemoteBill(str(month), date(2026, month, day), Decimal("1.00"))
            for month, day in ((8, 5), (9, 8), (10, 5))
        ]
        self.assertEqual(self.preview()[self.cartao.pk]["due_day"], 5)
        listed = [RemoteAccount("c", "Cartão", adapters.CARD, closing_day=28, due_day=7)]
        self.bank.accounts = lambda: listed
        card = self.preview()[self.cartao.pk]
        self.assertEqual((card["closing_day"], card["due_day"]), (28, 7))

    def test_a_bank_that_fails_says_so_and_the_owner_can_type(self):
        self.bank.failure = {"a": BankError(adapters.UNREACHABLE)}
        items = self.preview()
        self.assertIn("did not answer", items[self.conta.pk]["problem"])
        self.assertIsNone(items[self.conta.pk]["opening_balance"])
        self.assertEqual(items[self.cartao.pk]["problem"], "")

        def refuse():
            raise BankError(adapters.WRONG_KEYS)

        self.bank.accounts = refuse
        items = self.preview()
        self.assertEqual(len(items), 2)
        self.assertIn("refused", items[self.cartao.pk]["problem"])

    def test_what_is_linked_is_not_proposed_again(self):
        self.linked()
        items = self.preview()
        self.assertEqual(list(items), [self.cartao.pk])
        self.assertEqual(items[self.cartao.pk]["account"], f"account:{self.account.pk}")

    def test_the_first_day_is_not_in_the_future(self):
        answer = self.post(f"{SETUP}/preview", {"since": "2026-11-11"})
        self.assert_errors(answer, 400, "since")


class CreateTests(SetupTestCase):
    def test_the_account_and_its_card_are_created_and_linked(self):
        answer = self.create([self.new_account()], [self.new_card()])
        self.assertEqual(answer.status_code, 200, answer.content)
        self.conta.refresh_from_db()
        self.cartao.refresh_from_db()
        account, card = self.conta.account, self.cartao.card
        self.assertEqual((account.bank.name, account.name), ("Banco Azul", "Conta corrente"))
        self.assertEqual(
            (account.opening_balance, account.opening_date), (Decimal("100.00"), date(2026, 11, 1))
        )
        self.assertEqual((card.account, card.closing_day, card.due_day), (account, 25, 2))
        self.assertEqual((self.conta.since, self.cartao.since), (date(2026, 11, 1),) * 2)
        self.assertIsNotNone(card.manual_settlement_from)
        self.assertEqual(Transaction.objects.count(), 0)
        self.assertEqual(len(self.read()["accounts"][0]["reviews"]), 1)

    def test_another_name_does_not_stop_the_read(self):
        self.create([self.new_account(bank_name="Meu banco", name="Do dia a dia")])
        self.conta.refresh_from_db()
        self.assertEqual(self.conta.name, "Conta corrente")
        self.assertEqual(self.read()["problem"], "")
        self.assertEqual(self.texts(), ["Padaria", "Salário"])

    def test_a_bank_that_exists_is_used(self):
        Bank.objects.create(user=self.user, name="Banco Azul")
        self.create([self.new_account(bank_name="banco azul")])
        self.assertEqual(Bank.objects.filter(user=self.user, name__iexact="banco azul").count(), 1)

    def test_a_card_can_be_paid_by_an_account_that_exists(self):
        answer = self.create(cards=[self.new_card(account=f"account:{self.account.pk}")])
        self.assertEqual(answer.status_code, 200, answer.content)
        self.cartao.refresh_from_db()
        self.assertEqual(self.cartao.card.account, self.account)

    def test_an_error_names_its_row_and_creates_nothing(self):
        before = (Bank.objects.count(), BankAccount.objects.count(), CreditCard.objects.count())
        account, card = self.conta.pk, self.cartao.pk
        for accounts, cards, fields in (
            ([self.new_account(name=" ")], [], [f"{account}.name"]),
            ([self.new_account(bank_name="")], [], [f"{account}.bank_name"]),
            ([self.new_account()], [self.new_card(closing_day=0)], [f"{card}.closing_day"]),
            (
                [self.new_account()],
                [self.new_card(name="", due_day=32)],
                [f"{card}.name", f"{card}.due_day"],
            ),
            # Its account is not created in this request.
            ([], [self.new_card()], [f"{card}.account"]),
            ([], [self.new_card(account="nothing")], [f"{card}.account"]),
            ([self.new_account(linked_id=card)], [], [f"{card}.target"]),
            ([self.new_account(linked_id=999)], [], ["999.target"]),
        ):
            with self.subTest(fields=fields):
                self.assert_errors(self.create(accounts, cards), 400, *fields)
        self.assert_errors(self.create([self.new_account()], since="2026-11-11"), 400, "since")
        after = (Bank.objects.count(), BankAccount.objects.count(), CreditCard.objects.count())
        self.assertEqual(before, after)

    def test_the_same_request_twice_creates_one_account(self):
        self.create([self.new_account()])
        self.assert_errors(self.create([self.new_account()]), 400, f"{self.conta.pk}.target")
        self.assertEqual(BankAccount.objects.filter(name="Conta corrente").count(), 1)


class SetupAccessTests(SetupTestCase):
    def test_each_operation_needs_a_session(self):
        self.client.logout()
        self.assertEqual(self.post(f"{SETUP}/preview", {"since": "2026-11-01"}).status_code, 401)
        self.assertEqual(self.create([self.new_account()]).status_code, 401)

    def test_another_user_sees_and_creates_nothing_of_this_one(self):
        foreign = f"account:{self.account.pk}"
        self.client.force_login(self.other)
        self.assertEqual(self.preview(), {})
        self.assert_errors(self.create([self.new_account()]), 400, f"{self.conta.pk}.target")
        self.confirm_password()
        self.connect(bank="green")
        mine = LinkedAccount.objects.get(kind="CARD", connection__user=self.other)
        answer = self.create(cards=[self.new_card(linked_id=mine.pk, account=foreign)])
        self.assert_errors(answer, 400, f"{mine.pk}.account")
        self.assertEqual(Connection.objects.count(), 2)
