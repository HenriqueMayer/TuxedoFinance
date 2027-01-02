"""The rows of a bank service enter the same review as the rows of a file.

``receive`` keeps one open review for each account or card. A read brings
every row of the period again, so nothing is lost when a review is discarded:

- a row that the owner reviewed before does not come back; when the bank
  changed its amount, the row says so and the record stays;
- a row that waits for its review takes the new values, and is decided again;
- a row that waits and that the bank no longer has leaves the review;
- the others are new.

Nothing here creates a financial record.
"""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from uuid import uuid4

from django.db import transaction

from ledger import import_review, schedule
from ledger.import_matches import ZERO
from ledger.installments import MAX_INSTALLMENTS, read_installment
from ledger.statement_import import empty_decision, lock_source
from ledger.statement_parsers import MAX_ROWS
from ledger.statements import ExternalStatementIdentity, ImportBatch, ImportedRow

BANK = "BANK"


@dataclass(frozen=True)
class BankRow:
    """One row of a bank. ``amount`` is negative when it leaves or is a purchase."""

    id: str
    date: date
    amount: Decimal
    description: str
    installment: int | None = None
    installments: int | None = None
    #: The day of the purchase, when the bank says it for an installment.
    purchase_date: date | None = None
    #: The closed bill of the bank that has the row.
    bill_id: str | None = None
    #: A key of ``ledger.category_keys``, when the bank says what the row is.
    category: str = ""


def open_batches(user, **source):
    """Return the reviews of bank rows that wait for the owner."""
    return ImportBatch.objects.filter(
        user=user, file_format=BANK, status=ImportBatch.Status.READY, **source
    )


def _plan(row):
    """Return ``(number, count)`` of an installment of a card, or two None."""
    if row.amount >= ZERO:
        return None, None
    if row.installment and row.installments:
        if 1 <= row.installment <= row.installments and 2 <= row.installments <= MAX_INSTALLMENTS:
            return row.installment, row.installments
        return None, None
    found = read_installment(row.description)
    return found[1:] if found else (None, None)


def _values(row, card, bills):
    """Return the fields of ``ImportedRow`` that the bank gives."""
    values = {
        "date": row.date,
        "amount": row.amount,
        "description": " ".join(row.description.split())[:1000] or "?",
        "installment": None,
        "installments": None,
        "bill_month": None,
    }
    if card is not None:
        number, count = _plan(row)
        month = card.statement_month(row.date)
        if number and number > 1 and row.purchase_date == row.date:
            # This bank dates every installment on the day of the purchase.
            month = schedule.month_at(schedule.month_index(month) + number - 1)
        month = bills.get(row.bill_id, month)
        values |= {"installment": number, "installments": count, "bill_month": month}
    return values


def _new_batch(user, account, card, name):
    return ImportBatch.objects.create(
        user=user,
        account=account,
        card=card,
        file_name=name[:255],
        file_hash=uuid4().hex,
        file_format=BANK,
        status=ImportBatch.Status.READY,
    )


@transaction.atomic
def receive(
    user,
    rows,
    *,
    name,
    account_id=None,
    card_id=None,
    balance=None,
    balance_date=None,
    bills=None,
    whole=True,
):
    """Put the rows of a bank in the open review. Return how many are new.

    ``bills`` has the statement month of each closed bill of the bank.
    ``whole`` says that the read worked: only then a row that is missing leaves
    the review. ``balance`` is compared with the records at the confirmation.
    """
    account, card = lock_source(user, account_id, card_id)
    bills = bills or {}
    source = {"account_id": account_id, "card_id": card_id}
    waiting = {
        row.external_id: row
        for row in ImportedRow.objects.filter(batch__in=open_batches(user, **source))
    }
    reviewed = {
        item.external_id: item.row
        for item in ExternalStatementIdentity.objects.filter(user=user, **source).select_related(
            "row"
        )
    }
    changed, new, seen = set(), [], set()
    for row in rows:
        if row.id in seen or not row.amount:
            continue
        seen.add(row.id)
        if row.id in reviewed:
            _note_change(reviewed[row.id], row)
        elif row.id in waiting:
            if _take_values(waiting[row.id], _values(row, card, bills), row.category):
                changed.add(waiting[row.id].batch_id)
        else:
            new.append(row)
    if whole:
        gone = [row for key, row in waiting.items() if key not in seen]
        changed |= {row.batch_id for row in gone}
        ImportedRow.objects.filter(pk__in=[row.pk for row in gone]).delete()
    changed |= _add(user, account, card, name, source, new, bills)
    for batch in open_batches(user, **source):
        if not batch.rows.exists():
            batch.delete()
            continue
        if account is not None and balance is not None:
            batch.closing_balance, batch.closing_date = balance, balance_date
            batch.save(update_fields=["closing_balance", "closing_date", "updated_at"])
        if batch.pk in changed:
            _decide_again(batch)
            import_review.apply_suggestions(user, batch)
    return len(new)


def suggest_again(user):
    """Decide the rows that still wait: a new record can be what one of them is."""
    for batch in open_batches(user):
        import_review.apply_suggestions(user, batch)


def _note_change(row, bank_row):
    """Keep the amount of the bank when it is not the one that the owner reviewed."""
    amount = None if bank_row.amount == row.amount else bank_row.amount
    if row.bank_amount != amount:
        row.bank_amount = amount
        row.save(update_fields=["bank_amount"])


def _take_values(row, values, category):
    """Take what the bank says now. Return whether the row must be decided again."""
    said = row.bank_category != category
    if said:
        row.bank_category = category
        row.save(update_fields=["bank_category"])
    if all(getattr(row, field) == value for field, value in values.items()):
        # Another category replaces only a suggestion, never a decision of the owner.
        if not said or (row.action and row.suggested_by not in ("BANK", "RULE")):
            return False
    for field, value in {**values, **empty_decision()}.items():
        setattr(row, field, value)
    row.save()
    return True


def _decide_again(batch):
    """A row that joined a purchase is decided again when that row left or changed."""
    makes = batch.rows.filter(action__in=("", "PLAN")).values("pk")
    batch.rows.filter(action="JOIN").exclude(
        joined_row__isnull=False, joined_row__in=list(makes.values_list("pk", flat=True))
    ).update(**empty_decision())


def forget_open(user, **source):
    """Drop the reviews that wait, when the rows of the bank are of another account."""
    open_batches(user, **source).delete()


def changed_rows(user):
    """Return the reviewed rows whose amount the bank changed later."""
    return (
        ImportedRow.objects.filter(batch__user=user, batch__status="CONFIRMED")
        .exclude(bank_amount=None)
        .select_related("batch__account__bank", "batch__card__account__bank")
        .order_by("-date", "-pk")
    )


def accept_change(row):
    """The owner saw the new amount of the bank. The record stays as it is."""
    row.amount, row.bank_amount = row.bank_amount, None
    row.save(update_fields=["amount", "bank_amount"])


def _add(user, account, card, name, source, rows, bills):
    """Write the new rows in the open review, and in more of them when it is full."""
    touched = set()
    rows = sorted(rows, key=lambda row: (row.date, row.id))
    batch = open_batches(user, **source).first()
    while rows:
        number = 0
        if batch is not None:
            number = max(batch.rows.values_list("number", flat=True), default=0)
        room = MAX_ROWS - batch.rows.count() if batch is not None else 0
        if room <= 0:
            batch = _new_batch(user, account, card, name)
            continue
        part, rows = rows[:room], rows[room:]
        ImportedRow.objects.bulk_create(
            [
                ImportedRow(
                    batch=batch,
                    number=index,
                    external_id=row.id,
                    bank_category=row.category,
                    **_values(row, card, bills),
                )
                for index, row in enumerate(part, number + 1)
            ]
        )
        touched.add(batch.pk)
    return touched
