"""The adapter of Pluggy against invented answers with the shapes of its documentation."""

import json
from datetime import date
from decimal import Decimal
from unittest import mock

from django.test import SimpleTestCase

from connections import adapters
from connections.adapters import BankError, RemoteAccount, pluggy
from ledger import category_keys

ITEM = "11111111-2222-4333-8444-555555555555"
VALUES = {"client_id": "id", "client_secret": "secret", "item": ITEM, "name": "Banco Azul"}
ACCOUNT = RemoteAccount("acc-1", "Conta", adapters.ACCOUNT, Decimal("10.00"))
CARD = RemoteAccount("card-1", "Cartão", adapters.CARD)


def item(**changes):
    return {
        "id": ITEM,
        "status": "UPDATED",
        "executionStatus": "SUCCESS",
        "lastUpdatedAt": "2026-11-10T09:00:00.000Z",
        "consentExpiresAt": "2027-06-01T12:00:00.000Z",
        "statusDetail": None,
        **changes,
    }


def transaction(**changes):
    return {
        "id": "t-1",
        "date": "2026-11-05T15:00:00.000Z",
        "description": "Padaria",
        "amount": -25.5,
        "currencyCode": "BRL",
        "type": "DEBIT",
        "status": "POSTED",
        "creditCardMetadata": None,
        **changes,
    }


class PluggyTests(SimpleTestCase):
    def setUp(self):
        today = mock.patch("config.clock.today", return_value=date(2026, 11, 10))
        today.start()
        self.calls = []
        self.answers = {"/auth": {"apiKey": "short"}}
        call = mock.patch.object(pluggy, "_call", self.answer)
        call.start()
        self.addCleanup(mock.patch.stopall)

    def answer(self, method, path, *, key=None, body=None):
        self.calls.append((method, path, key, body))
        found = self.answers[path]
        if isinstance(found, Exception):
            raise found
        if isinstance(found, tuple):
            return found
        return 200, json.dumps(found).encode()

    def bank(self, **changes):
        return pluggy.open_bank({**VALUES, **changes})

    def assert_error(self, code, action):
        with self.assertRaises(BankError) as raised:
            action()
        self.assertEqual(raised.exception.code, code)

    def rows(self, *found, account=CARD, since=date(2026, 11, 1)):
        path = f"/v2/transactions?accountId={account.id}&dateFrom=2026-10-31"
        self.answers[path] = {"results": list(found), "next": None}
        return self.bank().rows(account, since)

    def state(self, **changes):
        self.answers[f"/items/{ITEM}"] = item(**changes)
        return self.bank().state()

    def test_the_keys_go_only_to_the_first_call(self):
        state = self.state()
        self.assertEqual((state.name, state.problem), ("Banco Azul", ""))
        self.assertEqual(state.consent_until, date(2027, 6, 1))
        first, second = self.calls
        self.assertEqual(first[3], {"clientId": "id", "clientSecret": "secret"})
        self.assertEqual(second, ("GET", f"/items/{ITEM}", "short", None))

    def test_the_problem_of_a_bank(self):
        failed, good = {"isUpdated": False}, {"isUpdated": True}
        for problem, changes in (
            (adapters.ENDED, {"consentExpiresAt": "2026-11-01T12:00:00.000Z"}),
            (
                adapters.ENDED,
                {"status": "LOGIN_ERROR", "executionStatus": "USER_AUTHORIZATION_REVOKED"},
            ),
            (adapters.WAITING, {"status": "LOGIN_ERROR", "executionStatus": "ACCOUNT_LOCKED"}),
            (adapters.WAITING, {"status": "WAITING_USER_ACTION"}),
            (
                adapters.WAITING,
                {"status": "OUTDATED", "executionStatus": "USER_AUTHORIZATION_PENDING"},
            ),
            (adapters.OLD, {"status": "OUTDATED", "executionStatus": "SITE_NOT_AVAILABLE"}),
            (adapters.OLD, {"status": "A_NEW_ONE"}),
            (adapters.BUSY, {"status": "UPDATING"}),
            (adapters.PARTIAL, {"executionStatus": "PARTIAL_SUCCESS"}),
            (
                adapters.PARTIAL,
                {
                    "executionStatus": "PARTIAL_SUCCESS",
                    "statusDetail": {"accounts": good, "transactions": failed},
                },
            ),
            # The loans are not read here.
            (
                "",
                {
                    "executionStatus": "PARTIAL_SUCCESS",
                    "statusDetail": {"accounts": good, "loans": failed},
                },
            ),
            ("", {"consentExpiresAt": None}),
        ):
            with self.subTest(changes=changes):
                self.assertEqual(self.state(**changes).problem, problem)

    def test_a_failed_call_is_a_code(self):
        path = f"/items/{ITEM}"
        for answer, code in (
            ((401, b"{}"), adapters.WRONG_KEYS),
            ((403, b"{}"), adapters.WRONG_KEYS),
            ((404, b"{}"), adapters.NOT_FOUND),
            ((429, b"{}"), adapters.BUSY),
            ((302, b""), adapters.STRANGE),
            ((400, b"{}"), adapters.STRANGE),
            ((503, b""), adapters.UNREACHABLE),
            ((200, b"<html>"), adapters.STRANGE),
            ((200, b"[]"), adapters.STRANGE),
            (TimeoutError("secret"), adapters.UNREACHABLE),
        ):
            with self.subTest(answer=answer):
                self.answers[path] = answer
                self.assert_error(code, self.bank().state)

    def test_wrong_values_are_refused(self):
        self.assert_error(adapters.NOT_FOUND, lambda: self.bank(item="../accounts"))
        self.assertEqual(self.calls, [])
        self.answers["/auth"] = (400, b"{}")
        self.assert_error(adapters.WRONG_KEYS, self.bank)

    def test_the_accounts_and_the_cards_in_reais(self):
        common = {"currencyCode": "BRL", "marketingName": None}
        self.answers[f"/accounts?itemId={ITEM}"] = {
            "totalPages": 1,
            "results": [
                {**common, "id": "a", "type": "BANK", "name": "Conta", "balance": 10.1},
                {**common, "id": "c", "type": "CREDIT", "name": "Black", "number": "xxxx8670"},
                {**common, "id": "d", "type": "BANK", "name": "Global", "currencyCode": "USD"},
            ],
        }
        self.assertEqual(
            self.bank().accounts(),
            [
                RemoteAccount("a", "Conta", adapters.ACCOUNT, Decimal("10.10")),
                RemoteAccount("c", "Black · 8670", adapters.CARD),
            ],
        )

    def test_the_days_of_a_card_when_the_service_says_them(self):
        card = {"id": "c", "type": "CREDIT", "name": "Black", "currencyCode": "BRL"}
        for data, expected in (
            # Open Finance never gives the closing date, and the due date only with an open bill.
            ({"balanceCloseDate": None, "balanceDueDate": "2026-12-05"}, (None, 5)),
            ({"balanceCloseDate": "2026-11-28T00:00:00.000Z", "balanceDueDate": None}, (28, None)),
            (None, (None, None)),
        ):
            with self.subTest(data=data):
                self.answers[f"/accounts?itemId={ITEM}"] = {
                    "results": [{**card, "creditData": data}]
                }
                (found,) = self.bank().accounts()
                self.assertEqual((found.closing_day, found.due_day), expected)

    def test_the_sign_follows_the_direction(self):
        for account, amount, kind, expected in (
            (ACCOUNT, -25.5, "DEBIT", "-25.50"),
            (ACCOUNT, 25.5, "DEBIT", "-25.50"),
            (ACCOUNT, 1500, "CREDIT", "1500.00"),
            (CARD, 80.1, "DEBIT", "-80.10"),
            (CARD, -80.1, "CREDIT", "80.10"),
            (ACCOUNT, -5, None, "-5.00"),
            (CARD, 5, None, "-5.00"),
        ):
            with self.subTest(account=account.kind, amount=amount, kind=kind):
                (found,) = self.rows(transaction(amount=amount, type=kind), account=account)
                self.assertEqual(found.row.amount, Decimal(expected))

    def test_the_day_is_the_one_of_the_owner(self):
        for text, expected in (
            ("2026-11-05T00:00:00.000Z", 5),
            ("2026-11-05T03:00:00.000Z", 5),
            ("2026-11-06T01:30:00.000Z", 5),
        ):
            with self.subTest(text=text):
                self.assertEqual(self.rows(transaction(date=text))[0].row.date.day, expected)
        self.assertEqual(self.rows(transaction(date="2026-10-31T15:00:00.000Z")), [])

    def test_a_purchase_of_an_open_bill_is_made_and_a_next_installment_is_not(self):
        future = "2026-12-05T15:00:00.000Z"
        for account, changes, pending in (
            (CARD, {"status": "PENDING"}, False),
            (CARD, {"status": "PENDING", "date": future}, True),
            (ACCOUNT, {"status": "PENDING"}, True),
            (ACCOUNT, {}, False),
        ):
            with self.subTest(account=account.kind, changes=changes):
                (found,) = self.rows(transaction(**changes), account=account)
                self.assertIs(found.pending, pending)

    def test_an_installment_has_its_number_and_the_day_of_the_purchase(self):
        card = {
            "installmentNumber": 2,
            "totalInstallments": 6,
            "purchaseDate": "2026-10-05T15:00:00.000Z",
        }
        row = self.rows(transaction(creditCardMetadata=card))[0].row
        self.assertEqual(
            (row.installment, row.installments, row.purchase_date), (2, 6, date(2026, 10, 5))
        )

    def test_an_amount_in_another_currency_is_the_one_in_reais(self):
        (found,) = self.rows(transaction(currencyCode="USD", amountInAccountCurrency=55.1))
        self.assertEqual((found.row.amount, found.pending), (Decimal("-55.10"), False))
        (found,) = self.rows(transaction(currencyCode="USD"))
        self.assertTrue(found.pending)

    def test_every_page_is_read(self):
        first = "/v2/transactions?accountId=acc-1&dateFrom=2026-10-31"
        self.answers[first] = {"results": [transaction()], "next": "?accountId=acc-1&after=x"}
        second = "/v2/transactions?accountId=acc-1&after=x"
        self.answers[second] = {"results": [transaction(id="t-2")], "next": None}
        found = self.bank().rows(ACCOUNT, date(2026, 11, 1))
        self.assertEqual([item.row.id for item in found], ["t-1", "t-2"])
        for wrong in ("?accountId=acc-1&after=x", "@other.example/"):
            with self.subTest(next=wrong):
                self.answers[second]["next"] = wrong
                self.assert_error(
                    adapters.STRANGE, lambda: self.bank().rows(ACCOUNT, date(2026, 11, 1))
                )

    def test_a_page_that_fails_gives_no_rows(self):
        first = "/v2/transactions?accountId=acc-1&dateFrom=2026-10-31"
        self.answers[first] = {"results": [transaction()], "next": "?after=x"}
        self.answers["/v2/transactions?after=x"] = (500, b"")
        self.assert_error(
            adapters.UNREACHABLE, lambda: self.bank().rows(ACCOUNT, date(2026, 11, 1))
        )

    def test_the_bills_of_a_card_come_from_every_page(self):
        first = {
            "id": "b-1",
            "dueDate": "2026-11-05T00:00:00.000Z",
            "totalAmount": 1250.4,
            "totalAmountCurrencyCode": "BRL",
        }
        path = "/bills?accountId=card-1&page="
        self.answers[path + "1"] = {"totalPages": 2, "results": [first]}
        self.answers[path + "2"] = {
            "totalPages": 2,
            "results": [
                {**first, "id": "b-2", "dueDate": "2026-12-05T00:00:00"},
                {**first, "id": "b-3", "totalAmountCurrencyCode": "USD"},
            ],
        }
        self.assertEqual(
            [(bill.id, bill.due_date, bill.amount) for bill in self.bank().bills(CARD)],
            [
                ("b-1", date(2026, 11, 5), Decimal("1250.40")),
                ("b-2", date(2026, 12, 5), Decimal("1250.40")),
            ],
        )

    def test_a_row_says_its_bill(self):
        (found,) = self.rows(transaction(creditCardMetadata={"billId": "b-1"}))
        self.assertEqual(found.row.bill_id, "b-1")


class CallTests(SimpleTestCase):
    def test_the_call_goes_to_one_address_with_a_time_limit(self):
        with mock.patch.object(pluggy, "HTTPSConnection") as connection:
            connection.return_value.getresponse.return_value.status = 200
            connection.return_value.getresponse.return_value.read.return_value = b"{}"
            self.assertEqual(pluggy._call("GET", "/accounts", key="k"), (200, b"{}"))
        connection.assert_called_once_with("api.pluggy.ai", timeout=pluggy.TIMEOUT)
        connection.return_value.close.assert_called_once_with()


class CategoryTests(PluggyTests):
    def key_of(self, code):
        (found,) = self.rows(transaction(categoryId=code))
        return found.row.category

    def test_a_category_of_the_service_becomes_a_key_of_the_application(self):
        self.assertEqual(self.key_of("10000000"), "groceries")
        self.assertEqual(self.key_of("19050001"), "fuel")
        self.assertEqual(self.key_of("200300000"), "health-insurance")

    def test_a_detail_without_a_translation_takes_its_parent(self):
        self.assertEqual(self.key_of("07020003"), "education")
        self.assertEqual(self.key_of("17020003"), "housing")
        self.assertEqual(self.key_of("200100000"), "insurance")

    def test_a_general_or_unknown_answer_is_no_suggestion(self):
        for code in (
            None,
            "",
            7,
            "01000000",
            "03020000",
            "05070000",
            "07000000",
            "99999999",
            "77000000",
        ):
            with self.subTest(code=code):
                self.assertEqual(self.key_of(code), "")

    def test_every_translation_is_a_key(self):
        self.assertLessEqual(
            set(pluggy.CATEGORIES.values()), {*category_keys.KEYS, *category_keys.MOVES}
        )

    def test_money_that_only_moves_is_said(self):
        self.assertEqual(self.key_of("04020000"), "own-transfer")
        self.assertEqual(self.key_of("05100000"), "card-payment")
