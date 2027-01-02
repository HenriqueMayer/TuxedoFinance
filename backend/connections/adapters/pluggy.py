"""Pluggy Passport: the banks that a person shares with their own keys.

Read-only calls to one address. ``http.client`` follows no redirect. A key of
two hours is asked for each read and is not stored. No error has a text of the
service, because it can have data of the bank.
"""

import json
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from http.client import HTTPException, HTTPSConnection
from urllib.parse import urlencode
from uuid import UUID

from django.utils.translation import gettext_lazy as _

from config import clock
from connections import adapters
from connections.adapters import (
    BankError,
    BankState,
    KeyField,
    RemoteAccount,
    RemoteBill,
    RemoteRow,
    Service,
)
from ledger import category_keys
from ledger.bank_rows import BankRow

SERVICE = Service(
    "pluggy",
    "Pluggy Passport",
    (
        KeyField("client_id", "Client ID", shared=True),
        KeyField("client_secret", "Client Secret", shared=True, hidden=True),
        KeyField("item", _("itemId of the bank")),
        KeyField("name", _("Name of the bank")),
    ),
)

HOST = "api.pluggy.ai"
TIMEOUT = 30
MAX_ANSWER = 20 * 1024 * 1024
#: Of 500 rows each. More pages than this is not a wallet of a person.
MAX_PAGES = 60
#: Of closed bills: a bank shows about a year of them.
MAX_BILL_PAGES = 10
CENT = Decimal("0.01")

NO_CONSENT = {
    "USER_AUTHORIZATION_NOT_GRANTED",
    "USER_AUTHORIZATION_REVOKED",
    "USER_AUTHORIZATION_EXPIRED",
}
#: The parts of a bank that this application reads.
PRODUCTS = ("accounts", "creditCards", "transactions")


#: The categories of the service that say what a row is. A detail that is not here
#: takes its parent. A transfer to somebody, an investment and
#: the groups "income", "services" and "other" say nothing.
CATEGORIES = {
    "01010000": "salary",
    "01020000": "other-income",
    "01030000": "freelance",
    "01040000": "other-income",
    "01050000": "other-income",
    "02000000": "loans",
    "03060000": "investment-income",
    "04000000": category_keys.OWN_TRANSFER,
    "05100000": category_keys.CARD_PAYMENT,
    "07010001": "internet",
    "07010002": "phone",
    "07020000": "education",
    "07020001": "courses",
    "07030000": "fitness",
    "07030003": "personal-care",
    "07040000": "leisure",
    "08000000": "shopping",
    "08030000": "pets",
    "08040000": "clothing",
    "08060000": "books",
    "08090000": "refunds",
    "09000000": "subscriptions",
    "09010000": "leisure",
    "09020000": "streaming",
    "09030000": "streaming",
    "10000000": "groceries",
    "11000000": "dining",
    "11010000": "restaurants",
    "11020000": "delivery",
    "12000000": "travel",
    "13000000": "gifts",
    "14000000": "leisure",
    "15000000": "taxes",
    "15010000": "income-tax",
    "16000000": "bank-fees",
    "17000000": "housing",
    "17010000": "rent",
    "17020001": "water",
    "17020002": "electricity",
    "17040000": "taxes",
    "18000000": "health",
    "18010000": "doctor",
    "18020000": "pharmacy",
    "18040000": "doctor",
    "19000000": "transportation",
    "19010000": "ride-hailing",
    "19020000": "public-transport",
    "19050001": "fuel",
    "19050002": "parking",
    "19050003": "parking",
    "19050004": "taxes",
    "19050005": "car-maintenance",
    "20000000": "insurance",
    "200300000": "health-insurance",
    "21000000": "leisure",
}


def _call(method, path, *, key=None, body=None):
    """Return ``(status, bytes)`` of one request."""
    headers = {"Accept": "application/json"}
    if key:
        headers["X-API-KEY"] = key
    if body is not None:
        body = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    connection = HTTPSConnection(HOST, timeout=TIMEOUT)
    try:
        connection.request(method, path, body=body, headers=headers)
        response = connection.getresponse()
        return response.status, response.read(MAX_ANSWER + 1)
    finally:
        connection.close()


def _ask(method, path, **options):
    """Return the JSON object of one request, or raise ``BankError``."""
    try:
        status, content = _call(method, path, **options)
    except (OSError, HTTPException):
        raise BankError(adapters.UNREACHABLE) from None
    if status in (401, 403):
        raise BankError(adapters.WRONG_KEYS)
    if status == 404:
        raise BankError(adapters.NOT_FOUND)
    if status == 429:
        raise BankError(adapters.BUSY)
    if status >= 500:
        raise BankError(adapters.UNREACHABLE)
    if status != 200 or len(content) > MAX_ANSWER:
        raise BankError(adapters.STRANGE)
    try:
        answer = json.loads(content, parse_float=Decimal)
    except ValueError:
        raise BankError(adapters.STRANGE) from None
    if not isinstance(answer, dict):
        raise BankError(adapters.STRANGE)
    return answer


def _instant(text):
    return datetime.fromisoformat(text).astimezone(UTC) if text else None


def _day(text):
    """Return the day of a row. Midnight in UTC is a date without a time."""
    instant = _instant(text)
    if (instant.hour, instant.minute, instant.second) == (0, 0, 0):
        return instant.date()
    return clock.local_date(instant)


def _problem(item, consent_until):
    status, detail = item.get("status"), item.get("executionStatus")
    if detail in NO_CONSENT or (consent_until and consent_until < clock.today()):
        return adapters.ENDED
    if status == "UPDATED":
        parts = item.get("statusDetail") or {}
        failed = [parts[name] for name in PRODUCTS if parts.get(name)]
        if any(part.get("isUpdated") is False for part in failed):
            return adapters.PARTIAL
        # Another part, such as the loans, can fail without a loss here.
        return "" if detail == "SUCCESS" or parts else adapters.PARTIAL
    if status == "UPDATING":
        return adapters.BUSY
    if status in ("WAITING_USER_INPUT", "WAITING_USER_ACTION", "LOGIN_ERROR"):
        return adapters.WAITING
    if detail == "USER_AUTHORIZATION_PENDING":
        return adapters.WAITING
    return adapters.OLD


def _amount(data):
    """Return the amount in reais without a sign, or None when the service does not say it."""
    value = data["amount"]
    if data.get("currencyCode", "BRL") != "BRL":
        value = data.get("amountInAccountCurrency")
    return None if value is None else abs(Decimal(value)).quantize(CENT)


def _leaves(data, account):
    """Return whether a row takes money from the account, or is a purchase of the card."""
    if data.get("type") in ("DEBIT", "CREDIT"):
        return data["type"] == "DEBIT"
    return (data["amount"] < 0) == (account.kind == adapters.ACCOUNT)


def _category(code):
    """Return the key of a category of the service, or an empty text."""
    if not isinstance(code, str):
        return ""
    # Two digits for each level: 19050001 is in 19050000, which is in 19000000.
    levels = (code, code[:4] + "0000", code[:2] + "000000")
    return next((CATEGORIES[level] for level in levels if level in CATEGORIES), "")


class PluggyBank:
    def __init__(self, values):
        try:
            self._item = str(UUID(values["item"]))
        except ValueError:
            raise BankError(adapters.NOT_FOUND) from None
        self._name = values["name"]
        keys = {"clientId": values["client_id"], "clientSecret": values["client_secret"]}
        try:
            self._key = _ask("POST", "/auth", body=keys)["apiKey"]
        except BankError as error:
            # The service answers 400 to an identifier with another form.
            code = adapters.WRONG_KEYS if error.code == adapters.STRANGE else error.code
            raise BankError(code) from None

    def _get(self, path):
        return _ask("GET", path, key=self._key)

    def state(self):
        item = self._get(f"/items/{self._item}")
        ends = _instant(item.get("consentExpiresAt"))
        consent_until = clock.local_date(ends) if ends else None
        return BankState(
            name=self._name,
            read_at=_instant(item.get("lastUpdatedAt")),
            consent_until=consent_until,
            problem=_problem(item, consent_until),
        )

    def accounts(self):
        answer = self._get("/accounts?" + urlencode({"itemId": self._item}))
        if answer.get("totalPages", 1) > 1:
            raise BankError(adapters.STRANGE)
        return [
            self._account(data)
            for data in answer["results"]
            if data["type"] in ("BANK", "CREDIT") and data.get("currencyCode", "BRL") == "BRL"
        ]

    @staticmethod
    def _account(data):
        name = data.get("marketingName") or data["name"]
        if data["type"] == "BANK":
            balance = Decimal(data["balance"]).quantize(CENT)
            return RemoteAccount(data["id"], name, adapters.ACCOUNT, balance)
        # A person can have two cards with the same name.
        digits = "".join(char for char in str(data.get("number") or "") if char.isdigit())[-4:]
        said = data.get("creditData") or {}
        closing, due = (
            date.fromisoformat(said[field][:10]).day if said.get(field) else None
            for field in ("balanceCloseDate", "balanceDueDate")
        )
        return RemoteAccount(
            data["id"],
            f"{name} · {digits}" if digits else name,
            adapters.CARD,
            closing_day=closing,
            due_day=due,
        )

    def rows(self, account, since):
        # One day more: the service compares in UTC.
        start = {"accountId": account.id, "dateFrom": (since - timedelta(1)).isoformat()}
        query, asked, found = "?" + urlencode(start), set(), []
        while query:
            # ``next`` is the whole query of the next page.
            if not query.startswith("?") or query in asked or len(asked) >= MAX_PAGES:
                raise BankError(adapters.STRANGE)
            asked.add(query)
            answer = self._get("/v2/transactions" + query)
            found += [self._row(data, account) for data in answer["results"]]
            query = answer["next"]
        return [item for item in found if item.row.date >= since]

    def bills(self, account):
        found, page, pages = [], 1, 1
        while page <= pages:
            query = urlencode({"accountId": account.id, "page": page})
            answer = self._get("/bills?" + query)
            pages = answer.get("totalPages", 1)
            if pages > MAX_BILL_PAGES:
                raise BankError(adapters.STRANGE)
            found += [
                RemoteBill(
                    data["id"],
                    # A date without a time, with or without the mark of UTC.
                    date.fromisoformat(data["dueDate"][:10]),
                    Decimal(data["totalAmount"]).quantize(CENT),
                )
                for data in answer["results"]
                if data.get("totalAmountCurrencyCode", "BRL") == "BRL"
            ]
            page += 1
        return found

    @staticmethod
    def _row(data, account):
        day, amount = _day(data["date"]), _amount(data)
        card = data.get("creditCardMetadata") or {}
        bought: date | None = _day(card["purchaseDate"]) if card.get("purchaseDate") else None
        pending = data.get("status") == "PENDING"
        if account.kind == adapters.CARD:
            # Every purchase is pending until its bill is due, and it was already made.
            # The installments of the next bills are pending too, with a future date.
            pending = pending and day > clock.today()
        value = amount or Decimal("0.00")
        return RemoteRow(
            BankRow(
                id=data["id"],
                date=day,
                amount=-value if _leaves(data, account) else value,
                description=data.get("description") or data.get("descriptionRaw") or "",
                installment=card.get("installmentNumber"),
                installments=card.get("totalInstallments"),
                purchase_date=bought,
                bill_id=card.get("billId"),
                category=_category(data.get("categoryId")),
            ),
            # An amount only in another currency waits until the bank converts it.
            pending=pending or amount is None,
        )


def open_bank(values):
    return PluggyBank(values)
