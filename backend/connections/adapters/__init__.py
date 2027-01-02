"""What an adapter of a bank service gives, in plain values.

An adapter is a module of this package with ``SERVICE`` (a ``Service``) and
``open_bank(values)``, which returns a ``Bank``. It only reads. It never gives
a key, an address or an object of the service, and each failure is a
``BankError`` with a code, so no text of the service reaches the screen or
the log.

``TUXEDO_BANK_SERVICES`` names the adapters. It is empty by default: then no
adapter is loaded, and nothing calls outside.
"""

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from importlib import import_module
from typing import Protocol

from django.conf import settings

from ledger.bank_rows import BankRow

KNOWN = ("invented", "pluggy")

# Why a read is not good. ``connections.services.problem_text`` says each one.
WRONG_KEYS = "WRONG_KEYS"
NOT_FOUND = "NOT_FOUND"
ENDED = "ENDED"
WAITING = "WAITING"
OLD = "OLD"
PARTIAL = "PARTIAL"
EMPTY = "EMPTY"
BUSY = "BUSY"
UNREACHABLE = "UNREACHABLE"
STRANGE = "STRANGE"
KEY_LOST = "KEY_LOST"
OFF = "OFF"

ACCOUNT = "ACCOUNT"
CARD = "CARD"


class BankError(Exception):
    """A read that failed, with one of the codes above and nothing of the service."""

    def __init__(self, code):
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class KeyField:
    """One value that the owner types to connect. Every one is stored encrypted."""

    name: str
    label: str
    #: The same for every bank of the owner, so another connection can lend it.
    shared: bool = False
    #: It opens the data, so the screen hides it while it is typed.
    hidden: bool = False


@dataclass(frozen=True)
class Service:
    id: str
    name: str
    fields: tuple[KeyField, ...]


@dataclass(frozen=True)
class BankState:
    """What the service says about the connection with the bank."""

    name: str
    #: When the service last read the bank.
    read_at: datetime | None
    #: The day on which the consent ends.
    consent_until: date | None = None
    #: One of the codes above, or empty.
    problem: str = ""


@dataclass(frozen=True)
class RemoteAccount:
    id: str
    name: str
    kind: str
    #: The balance of an account. None for a card.
    balance: Decimal | None = None
    #: The days of a card, when the service says them.
    closing_day: int | None = None
    due_day: int | None = None


@dataclass(frozen=True)
class RemoteRow:
    row: BankRow
    #: The bank did not post it yet, and can change or remove it.
    pending: bool = False


@dataclass(frozen=True)
class RemoteBill:
    """A closed bill of a card, with the total that the bank asks for."""

    id: str
    due_date: date
    amount: Decimal


class Bank(Protocol):
    def state(self) -> BankState: ...

    def accounts(self) -> list[RemoteAccount]: ...

    def rows(self, account: RemoteAccount, since: date) -> list[RemoteRow]:
        """Return every row from ``since`` on, or raise ``BankError``. Never a part of them."""
        ...

    def bills(self, account: RemoteAccount) -> list[RemoteBill]:
        """Return the closed bills of a card that the bank still shows."""
        ...


def load(service_id):
    """Return the module of an adapter that this installation turned on, or None."""
    if service_id not in settings.BANK_SERVICES:
        return None
    return import_module(f"connections.adapters.{service_id}")


def available():
    """Return the ``Service`` of each adapter that this installation turned on."""
    return [load(service_id).SERVICE for service_id in settings.BANK_SERVICES]
