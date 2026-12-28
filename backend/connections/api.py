"""The bank connections of the user. A read fills the import review and records nothing.

The stored values of a connection never leave: no operation answers with one.
"""

import datetime as dt
from decimal import Decimal
from typing import Literal

from django.http import Http404
from ninja import Router, Schema

from accounts import access, events
from accounts.models import SecurityEvent
from config.limits import Day
from config.ownership import owned
from connections import services
from connections.models import Connection, LinkedAccount
from ledger import bank_rows

router = Router()


class FieldOut(Schema):
    name: str
    label: str
    #: The same for every bank: another connection can lend it.
    shared: bool
    hidden: bool

    @staticmethod
    def resolve_label(field):
        return str(field.label)


class ServiceOut(Schema):
    id: str
    name: str
    fields: list[FieldOut]


class ReviewOut(Schema):
    #: The import that waits for the owner.
    id: int
    rows: int


class LinkedAccountOut(Schema):
    id: int
    name: str
    kind: Literal["ACCOUNT", "CARD"]
    #: ``account:<id>`` or ``credit:<id>``. None: this account of the bank is not read.
    target: str | None
    since: dt.date | None
    #: Rows that the bank did not post yet.
    pending: int
    reviews: list[ReviewOut]


class ConnectionOut(Schema):
    id: int
    service: str
    name: str
    consent_until: dt.date | None
    #: The last read that brought everything.
    good_at: dt.datetime | None
    tried_at: dt.datetime | None
    #: Why the last read was not good. Empty when it was.
    problem: str
    accounts: list[LinkedAccountOut]


class ChangedOut(Schema):
    """A reviewed row whose amount the bank changed later. The record did not change."""

    id: int
    import_id: int
    account_name: str
    date: dt.date
    description: str
    amount: Decimal
    bank_amount: Decimal


class ConnectionsOut(Schema):
    services: list[ServiceOut]
    connections: list[ConnectionOut]
    changed: list[ChangedOut]


class ConnectIn(Schema):
    service: str
    #: The typed value of each field of the service.
    values: dict[str, str]
    #: Another connection, whose shared values fill the empty ones.
    keys_of: int | None = None


class LinkIn(Schema):
    #: ``account:<id>``, ``credit:<id>``, or None to stop reading this account.
    target: str | None
    #: The first day that is read.
    since: Day | None = None


@router.get("", response=ConnectionsOut, summary="Read the bank connections and their state")
def read_connections(request):
    return services.state(request.user)


@router.post("", response=ConnectionsOut, summary="Connect a bank")
def connect(request, payload: ConnectIn):
    """The password comes just before. The service must accept the values."""
    access.require_password(request)
    services.connect(request.user, payload.service, payload.values, payload.keys_of)
    events.record(request.user, SecurityEvent.Kind.BANK_CONNECTED, request)
    return services.state(request.user)


@router.post("/{connection_id}/read", response=ConnectionsOut, summary="Read a bank now")
def read_bank(request, connection_id: int):
    """The state says how it went. Another read of the same bank is not repeated."""
    services.read(owned(Connection, request.user, connection_id))
    return services.state(request.user)


@router.delete("/{connection_id}", response=ConnectionsOut, summary="Remove a connection")
def remove(request, connection_id: int):
    """The keys leave. The records, the reviews and the consent at the bank stay."""
    connection = owned(Connection, request.user, connection_id)
    access.require_password(request)
    connection.delete()
    events.record(request.user, SecurityEvent.Kind.BANK_REMOVED, request)
    return services.state(request.user)


@router.put(
    "/accounts/{linked_id}", response=ConnectionsOut, summary="Say which account here one is"
)
def link(request, linked_id: int, payload: LinkIn):
    linked = LinkedAccount.objects.filter(pk=linked_id, connection__user=request.user).first()
    if linked is None:
        raise Http404
    services.link(request.user, linked, payload.target, payload.since)
    return services.state(request.user)


@router.post(
    "/changes/{row_id}/seen", response=ConnectionsOut, summary="Dismiss a change of the bank"
)
def seen(request, row_id: int):
    row = bank_rows.changed_rows(request.user).filter(pk=row_id).first()
    if row is None:
        raise Http404
    bank_rows.accept_change(row)
    return services.state(request.user)
