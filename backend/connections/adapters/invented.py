"""A bank that does not exist, to try the connection without a service.

It calls nothing. The key ``wrong`` is refused, and ``ended`` gives a consent
that ended; any other key works.
"""

from datetime import timedelta
from decimal import Decimal

from django.utils import timezone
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
from ledger.bank_rows import BankRow

SERVICE = Service(
    "invented",
    "Invented bank",
    (
        KeyField("key", _("Key"), shared=True, hidden=True),
        KeyField("bank", _("Name of the bank")),
    ),
)

ACCOUNTS = (
    RemoteAccount("account", "Conta corrente", adapters.ACCOUNT, Decimal("3150.10")),
    RemoteAccount("card", "Cartão Platinum", adapters.CARD, due_day=5),
)
# Days before today, amount, description, number and count of an installment.
ROWS = {
    "account": (
        (12, "4200.00", "Salário ACME", None),
        (9, "-1250.00", "Aluguel", None),
        (4, "-86.40", "Mercado Azul", None),
    ),
    "card": (
        (8, "-52.00", "Assinatura Stream", None),
        (6, "-120.00", "Loja Azul 2/4", (2, 4)),
        (2, "-38.90", "Padaria São João", None),
        (0, "-15.00", "Café", None),
    ),
}
#: What this bank says of some rows. The others come without a category.
CATEGORIES = {
    "Salário ACME": "salary",
    "Aluguel": "rent",
    "Mercado Azul": "groceries",
    "Assinatura Stream": "streaming",
    "Padaria São João": "dining",
}


class InventedBank:
    def __init__(self, values):
        self.values = values
        if values["key"] == "wrong":
            raise BankError(adapters.WRONG_KEYS)

    def state(self):
        ended = self.values["key"] == "ended"
        return BankState(
            name=self.values["bank"],
            read_at=timezone.now(),
            consent_until=clock.today() + timedelta(-1 if ended else 300),
            problem=adapters.ENDED if ended else "",
        )

    def accounts(self):
        return list(ACCOUNTS)

    def rows(self, account, since):
        found = []
        for number, (days, amount, description, plan) in enumerate(ROWS[account.id]):
            day = clock.today() - timedelta(days)
            if day >= since:
                row = BankRow(
                    # The day is in the identifier: tomorrow these are other purchases.
                    id=f"{account.id}-{day}-{number}",
                    date=day,
                    amount=Decimal(amount),
                    description=description,
                    installment=plan[0] if plan else None,
                    installments=plan[1] if plan else None,
                    category=CATEGORIES.get(description, ""),
                )
                found.append(RemoteRow(row, pending=account.id == "card" and days == 0))
        return found

    def bills(self, account):
        return [RemoteBill("bill", clock.today(), Decimal("225.90"))]


def open_bank(values):
    return InventedBank(values)
