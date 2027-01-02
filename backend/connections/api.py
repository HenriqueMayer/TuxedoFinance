"""The bank connections of the user. A read fills the import review and records nothing.

The stored values of a connection never leave: no operation answers with one.
"""

import datetime as dt
from decimal import Decimal
from typing import Literal
from uuid import UUID

from django.http import Http404
from ninja import Router, Schema

from accounts import access, events
from accounts.models import SecurityEvent
from config.limits import Amount, Day
from config.ownership import owned
from connections import approval, review_lines, services, setup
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


class SetupDayIn(Schema):
    #: The first day that is read. The balance of an account is the one at its start.
    since: Day


class SetupItemOut(Schema):
    """An account of a bank that is nothing here yet. None is what the service does not say."""

    linked_id: int
    kind: Literal["ACCOUNT", "CARD"]
    bank_name: str
    name: str
    #: The account that pays a card: ``account:<id>``, or ``new:<linked_id>`` of this list.
    account: str | None
    #: The balance at the bank today.
    bank_balance: Decimal | None
    #: The balance at the start of the first day.
    opening_balance: Decimal | None
    closing_day: int | None
    due_day: int | None
    #: Why the service did not say the values.
    problem: str


class SetupOut(Schema):
    since: dt.date
    items: list[SetupItemOut]


class SetupAccountIn(Schema):
    linked_id: int
    bank_name: str
    name: str
    opening_balance: Amount


class SetupCardIn(Schema):
    linked_id: int
    #: ``account:<id>``, or ``new:<linked_id>`` of an account of the same request.
    account: str
    name: str
    closing_day: int
    due_day: int


class SetupIn(SetupDayIn):
    accounts: list[SetupAccountIn] = []
    cards: list[SetupCardIn] = []


class RefusedIn(Schema):
    """A proposal of ``earlier`` that the owner does not accept."""

    card_id: int
    month: Day


class PreviewIn(Schema):
    refused: list[RefusedIn] = []


class ApproveIn(PreviewIn):
    #: The ``digest`` of the preview that the owner saw.
    digest: str


class UndoIn(Schema):
    approval: UUID


class TransferOut(Schema):
    #: The row that makes it. Another decision of this row refuses the transfer.
    row_id: int
    date: dt.date
    amount: Decimal
    source: str
    destination: str


class PaymentOut(Schema):
    row_id: int
    date: dt.date
    amount: Decimal
    account: str
    card: str
    month: dt.date


class EarlierOut(Schema):
    """A bill with purchases from before the first day that is read."""

    card_id: int
    card_name: str
    month: dt.date
    since: dt.date
    #: What the bank asks for, and what the records have.
    bill: Decimal
    here: Decimal
    missing: Decimal
    accepted: bool


class MonthChangeOut(Schema):
    month: dt.date
    income_before: Decimal
    expenses_before: Decimal
    income: Decimal
    expenses: Decimal


class AccountCheckOut(Schema):
    account_id: int
    name: str
    date: dt.date
    balance: Decimal
    bank_balance: Decimal
    difference: Decimal


class OpenReviewOut(Schema):
    id: int
    name: str
    rows: int


class NewCategoryOut(Schema):
    name: str
    parent: str


class PreviewOut(Schema):
    reviews: list[OpenReviewOut]
    #: Rows that wait for the owner. The values do not count them.
    undecided: int
    waiting: list[int]
    #: Rows that the approval skips.
    left_out: int
    #: Entries, payments and transfers that are created or changed.
    records: int
    transfers: list[TransferOut]
    payments: list[PaymentOut]
    earlier: list[EarlierOut]
    months: list[MonthChangeOut]
    accounts: list[AccountCheckOut]
    #: The categories that are created, a parent before what is inside it.
    new_categories: list[NewCategoryOut]
    digest: str


class RowState(Schema):
    """One row, with what the approval does with it."""

    id: int
    #: The import that has it.
    import_id: int
    source: str
    date: dt.date
    amount: Decimal
    description: str
    installment: int | None
    action: str
    category_id: int | None
    #: The key of a category in ``proposed``.
    new_category: str
    suggested_by: Literal["", "OWNER", "BANK", "RULE"]
    checked: bool


class LineOut(Schema):
    """The rows of one place, or the installments of one purchase."""

    key: str
    name: str
    #: It needs the owner, it has a choice, or it is left out.
    section: Literal["needs", "ready", "out"]
    kind: Literal["INCOME", "EXPENSE"]
    #: A credit on a card.
    refund: bool
    installments: int
    total: Decimal
    rows: list[RowState]


class ProposedOut(Schema):
    """A category that the bank gives and the owner does not have."""

    key: str
    name: str
    parent: str
    kind: Literal["INCOME", "EXPENSE"]


class BankSheetOut(PreviewOut):
    lines: list[LineOut]
    proposed: list[ProposedOut]


class ChooseIn(Schema):
    """One choice for some rows: exactly one of the other fields."""

    row_ids: list[int]
    category_id: int | None = None
    new_category: str | None = None
    skip: Literal[True] | None = None
    #: The rows are not the proposed transfer or payment.
    refused: Literal[True] | None = None
    checked: bool | None = None


class ApprovedOut(PreviewOut):
    approval: UUID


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


@router.post("/setup/preview", response=SetupOut, summary="Propose what the banks need here")
def preview_setup(request, payload: SetupDayIn):
    """It asks the banks and records nothing."""
    return setup.preview(request.user, payload.since)


@router.post("/setup", response=ConnectionsOut, summary="Create and link accounts and cards")
def create_setup(request, payload: SetupIn):
    """Everything is created, or nothing. An error names its row: ``<linked_id>.<field>``."""
    data = payload.dict()
    setup.create(request.user, data["since"], data["accounts"], data["cards"])
    return services.state(request.user)


@router.post("/review/preview", response=BankSheetOut, summary="See what one approval records")
def preview_review(request, payload: PreviewIn):
    """Every open review of the banks, as if it was approved now. Nothing is recorded."""
    return approval.preview(request.user, payload.dict()["refused"])


@router.post("/review/choose", response=list[RowState], summary="Save a choice for some rows")
def choose_rows(request, payload: ChooseIn):
    """The choice is saved in the open reviews. Nothing is recorded."""
    data = payload.dict()
    return review_lines.choose(request.user, data.pop("row_ids"), data)


@router.post("/review/approve", response=ApprovedOut, summary="Record every open review")
def approve_review(request, payload: ApproveIn):
    """All the reviews are recorded, or none."""
    return approval.approve(request.user, payload.digest, payload.dict()["refused"])


@router.post("/review/undo", response={204: None}, summary="Remove the records of an approval")
def undo_review(request, payload: UndoIn):
    approval.undo(request.user, payload.approval)
    return 204, None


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
