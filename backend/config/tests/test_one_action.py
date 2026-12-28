"""One action makes one record, and an old copy of a record overwrites nothing."""

import uuid
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.utils import timezone

from accounts.models import SavedAnswer
from banking.models import BankAccount, CreditCard
from ledger.models import Transaction
from ledger.tests.test_api import LedgerApiTestCase
from planning.models import FinancialGoal

URL = "/api/ledger/transactions"


class OneActionTestCase(LedgerApiTestCase):
    def call(self, method, path, payload=None, *, key=None, version=None, csrf=True):
        headers = {"X-CSRFToken": self.csrf()} if csrf else {}
        if key is not None:
            headers["Idempotency-Key"] = str(key)
        if version is not None:
            headers["If-Match"] = version
        return getattr(self.client, method)(
            path, data=payload or {}, content_type="application/json", headers=headers
        )


class KeyTests(OneActionTestCase):
    def setUp(self):
        super().setUp()
        self.key = uuid.uuid4()

    def test_a_repeated_request_gives_the_same_answer_and_makes_one_record(self):
        first = self.call("post", URL, self.entry(), key=self.key)
        second = self.call("post", URL, self.entry(), key=self.key)
        self.assertEqual((first.status_code, second.status_code), (200, 200))
        self.assertEqual(first.json(), second.json())
        self.assertEqual(second["Content-Type"], first["Content-Type"])
        self.assertEqual(second["Cache-Control"], "no-store")
        self.assertEqual(Transaction.objects.count(), 1)

    def test_another_key_makes_another_record(self):
        for _index in range(2):
            self.call("post", URL, self.entry(), key=uuid.uuid4())
        self.assertEqual(Transaction.objects.count(), 2)

    def test_a_key_of_a_saved_action_refuses_other_values(self):
        self.call("post", URL, self.entry(), key=self.key)
        changed = self.call("post", URL, self.entry(title="Outra"), key=self.key)
        self.assert_errors(changed, 409, "__all__")
        self.assert_errors(self.call("post", "/api/plan/goals", {}, key=self.key), 409, "__all__")
        self.assertEqual(Transaction.objects.get().title, self.entry()["title"])

    def test_a_refused_request_keeps_its_key_free(self):
        refused = self.call("post", URL, self.entry(title=" "), key=self.key)
        self.assertEqual(refused.status_code, 400)
        self.assertEqual(SavedAnswer.objects.count(), 0)
        self.assertEqual(self.call("post", URL, self.entry(), key=self.key).status_code, 200)

    def test_a_deletion_that_is_sent_again_is_not_a_missing_record(self):
        item = self.call("post", URL, self.entry()).json()
        for _index in range(2):
            answer = self.call("delete", f"{URL}/{item['id']}", key=self.key)
            self.assertEqual((answer.status_code, answer.content), (204, b""))

    def test_the_key_of_another_user_is_another_key(self):
        self.call("post", URL, self.entry(), key=self.key)
        self.client.force_login(self.other)
        answer = self.call(
            "post", "/api/plan/goals", {"name": "A", "target_amount": "1"}, key=self.key
        )
        self.assertEqual(answer.status_code, 200)

    def test_a_key_does_not_replace_the_session_or_the_csrf_check(self):
        self.call("post", URL, self.entry(), key=self.key)
        self.assertEqual(
            self.call("post", URL, self.entry(), key=self.key, csrf=False).status_code, 403
        )
        self.client.logout()
        self.assertEqual(self.call("post", URL, self.entry(), key=self.key).status_code, 401)

    def test_a_key_that_is_not_one_is_refused(self):
        for key in ("", "a b", "x" * 200):
            with self.subTest(key=key):
                self.assertEqual(self.call("post", URL, self.entry(), key=key).status_code, 400)
        self.assertEqual(Transaction.objects.count(), 0)

    def test_an_answer_is_kept_for_one_day(self):
        self.call("post", URL, self.entry(), key=self.key)
        SavedAnswer.objects.update(created_at=timezone.now() - timedelta(hours=25))
        self.call("post", URL, self.entry(), key=uuid.uuid4())
        self.assertEqual(SavedAnswer.objects.count(), 1)

    def test_the_answers_go_with_their_user(self):
        self.call("post", "/api/plan/goals", {"name": "A", "target_amount": "1"}, key=self.key)
        FinancialGoal.objects.all().delete()
        Transaction.objects.all().delete()
        CreditCard.objects.all().delete()
        BankAccount.objects.all().delete()
        get_user_model().objects.filter(pk=self.user.pk).delete()
        self.assertEqual(SavedAnswer.objects.count(), 0)


class VersionTests(OneActionTestCase):
    """Each record with a form: read, change in one tab, then change the old copy in another."""

    def check(self, url, body, change, *, read=None, name="name"):
        read = read or (lambda: self.get(url).json())
        version = read()["version"]
        self.assertEqual(read()["version"], version)
        first = self.call("put", url, {**body, **change}, version=version)
        self.assertEqual(first.status_code, 200, first.content)
        stale = self.call("put", url, {**body, name: "Velho"}, version=version)
        self.assert_errors(stale, 409, "__all__")
        self.assertNotEqual(read()["version"], version)
        fresh = self.call("put", url, {**body, name: "Novo"}, version=read()["version"])
        self.assertEqual(fresh.status_code, 200, fresh.content)

    def test_an_entry(self):
        item = self.call("post", URL, self.entry()).json()
        self.check(f"{URL}/{item['id']}", self.entry(), {"amount": "7"}, name="title")

    def test_a_category(self):
        url = f"/api/ledger/categories/{self.food.pk}"

        def read():
            rows = self.get("/api/ledger/categories").json()
            return next(row for row in rows if row["id"] == self.food.pk)

        body = {"name": "Alimentação", "transaction_type": "EXPENSE"}
        self.check(url, body, {"transaction_type": None}, read=read)

    def test_an_account(self):
        body = {"bank_name": "Banco", "name": "Conta", "opening_balance": "1000.00"}
        self.check(f"/api/banking/accounts/{self.account.pk}", body, {"opening_balance": "5"})

    def test_a_credit_card(self):
        card = CreditCard.objects.create(
            user=self.user, account=self.account, name="Azul", closing_day=10, due_day=20
        )
        body = {"name": "Azul", "closing_day": 10, "due_day": 20, "confirm_payments": False}
        self.check(f"/api/banking/credit-cards/{card.pk}", body, {"due_day": 21})

    def test_an_income(self):
        body = {
            "name": "Salário",
            "category_id": self.salary.pk,
            "account_id": self.account.pk,
            "parts": [{"day": 20, "amount": "10.00"}],
        }
        item = self.call("post", "/api/incomes", body).json()
        body["parts"][0]["id"] = item["parts"][0]["id"]
        # The receipts are a part of the income: a new amount is another version.
        changed = {"parts": [{**body["parts"][0], "amount": "12.00"}]}
        self.check(f"/api/incomes/{item['id']}", body, changed)

    def test_a_goal(self):
        body = {"name": "Viagem", "target_amount": "100.00"}
        goal = self.call("post", "/api/plan/goals", body).json()["id"]
        read = lambda: self.get("/api/plan/goals").json()["goals"][0]  # noqa: E731
        self.check(f"/api/plan/goals/{goal}", body, {"target_amount": "90"}, read=read)

    def test_a_saved_sheet(self):
        body = {"name": "Plano", "months": 6}
        sheet = self.call("post", "/api/plan/sheets", body).json()["id"]
        self.check(f"/api/plan/sheets/{sheet}", body, {"months": 12})

    def test_an_investment(self):
        body = {"name": "CDB", "institution_name": "Banco Z"}
        position = self.call("post", "/api/investments/positions", body).json()["id"]
        url = f"/api/investments/positions/{position}"
        self.check(url, {"name": "CDB"}, {"is_archived": True})

    def test_a_request_without_a_version_is_not_checked(self):
        item = self.call("post", URL, self.entry()).json()
        answer = self.call("put", f"{URL}/{item['id']}", self.entry(title="Outra"))
        self.assertEqual(answer.status_code, 200)
