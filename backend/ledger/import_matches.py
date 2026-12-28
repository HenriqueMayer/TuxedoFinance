"""What the records already say about the rows of a statement.

``Evidence`` reads it once for a whole batch. A review has hundreds of rows,
and each saved decision reads the review again.

- ``earlier``: the row was in a confirmed import of the same account or card.
  A bank identifier proves it. A row without one is compared by its date,
  amount and description, and counted: two equal coffees are two rows.
- ``matches``: the records that the row can be. On an account they are its
  movements; on a card, its purchases with one payment. The amount and the
  direction are equal, and the date is at most ``NEAR_DAYS`` away.

A match is an offer. ``ledger.import_review`` says which one is chosen first,
and the owner confirms.
"""

from collections import Counter, defaultdict
from datetime import timedelta
from decimal import Decimal

from django.db.models import F

from banking.models import BankMovement
from config import clock
from ledger import schedule
from ledger.models import Transaction
from ledger.statements import ExternalStatementIdentity, ImportedRow

ZERO = Decimal("0.00")
# A purchase of Friday can reach the statement on the Wednesday after a holiday.
NEAR_DAYS = 5
IMPORTED = "IMPORTED"
SKIPPED = "SKIPPED"


def movement_candidates(batch, first, last):
    """Return the movements of the account of ``batch`` that a row of these days can be."""
    return BankMovement.objects.filter(
        user_id=batch.user_id,
        account_id=batch.account_id,
        effective_date__range=(
            first - timedelta(NEAR_DAYS),
            min(last + timedelta(NEAR_DAYS), clock.today()),
        ),
    )


def purchase_candidates(batch, first, last):
    """Return the purchases of the card of ``batch`` that a row of these days can be."""
    return Transaction.objects.filter(
        user_id=batch.user_id,
        credit_card_id=batch.card_id,
        is_fixed=False,
        installments=1,
        date__range=(first - timedelta(NEAR_DAYS), last + timedelta(NEAR_DAYS)),
    )


def record_date(record):
    return record.effective_date if isinstance(record, BankMovement) else record.date


def record_label(record):
    return record.label if isinstance(record, BankMovement) else record.title


def can_match(row, record):
    """Return whether ``record`` has the amount, the direction and a near date of ``row``."""
    if isinstance(record, BankMovement):
        direction = "CREDIT" if row.amount > ZERO else "DEBIT"
    else:
        direction = "DEBIT" if row.amount < ZERO else ""
    kind = record.direction if isinstance(record, BankMovement) else "DEBIT"
    return (
        kind == direction
        and record.amount == abs(row.amount)
        and abs((record_date(record) - row.date).days) <= NEAR_DAYS
    )


def _transaction_id(movement):
    """Return the entry that a movement comes from, by its key ``transaction:<id>:<month>``."""
    kind, _separator, rest = movement.source_key.partition(":")
    return int(rest.partition(":")[0]) if kind == schedule.TRANSACTION else None


def _content(row):
    return row.date, row.amount, row.description.casefold().strip()


class Evidence:
    """The records and the earlier imports that concern the rows of one batch."""

    def __init__(self, batch, rows):
        self.batch = batch
        self.rows = list(rows)
        self._load_earlier()
        self._load_candidates()

    def _load_earlier(self):
        batch = self.batch
        identifiers = {row.external_id for row in self.rows if row.external_id}
        known = dict(
            ExternalStatementIdentity.objects.filter(
                user_id=batch.user_id, external_id__in=identifiers, **batch.source
            ).values_list("external_id", "row__action")
        )
        plain = [row for row in self.rows if not row.external_id]
        seen = defaultdict(Counter)
        if plain:
            confirmed = ImportedRow.objects.filter(
                batch__user_id=batch.user_id,
                batch__status="CONFIRMED",
                external_id="",
                date__range=(min(row.date for row in plain), max(row.date for row in plain)),
                **{f"batch__{name}": value for name, value in batch.source.items()},
            ).exclude(batch_id=batch.pk)
            # A row that was in the future then was skipped only for that day.
            confirmed = confirmed.exclude(action="SKIP", date__gt=F("batch__confirmed_on"))
            for row in confirmed:
                seen[_content(row)][SKIPPED if row.action == "SKIP" else IMPORTED] += 1
        self._earlier = {}
        for row in self.rows:
            if row.external_id:
                action = known.get(row.external_id)
                state = "" if action is None else SKIPPED if action == "SKIP" else IMPORTED
            else:
                left = seen[_content(row)]
                state = next((name for name in (IMPORTED, SKIPPED) if left[name]), "")
                if state:
                    left[state] -= 1
            self._earlier[row.pk] = state

    def _load_candidates(self):
        self._by_amount = defaultdict(list)
        self.tied = set()
        if not self.rows:
            return
        days = [row.date for row in self.rows]
        on_card = self.batch.card_id is not None
        find = purchase_candidates if on_card else movement_candidates
        records = find(self.batch, min(days), max(days)).filter(
            amount__in={abs(row.amount) for row in self.rows}
        )
        if not on_card:
            records = records.select_related("account", "invoice__card")
        records = list(records)
        for record in records:
            self._by_amount[record.amount].append(record)
        # Records that a row of a confirmed import of this account or card already is.
        confirmed = ImportedRow.objects.filter(
            batch__user_id=self.batch.user_id,
            batch__status="CONFIRMED",
            **{f"batch__{name}": value for name, value in self.batch.source.items()},
        )

        def used(field):
            rows = confirmed.exclude(**{field: None})
            return set(rows.values_list(field, flat=True))

        created = used("created_transaction_id")
        if on_card:
            self.tied = created | used("matched_transaction_id")
            return
        matched = used("matched_movement_id") | used("created_payment__movement_id")
        transfers = used("created_transfer_id")
        self.tied = {
            record.pk
            for record in records
            if record.pk in matched
            or (record.transfer_id and record.transfer_id in transfers)
            or _transaction_id(record) in created
        }

    def earlier(self, row):
        """Return ``IMPORTED``, ``SKIPPED`` or an empty text."""
        return self._earlier[row.pk]

    def matches(self, row):
        """Return the records that ``row`` can be, the nearest date first.

        A record of another day that already belongs to a bank row is left out:
        yesterday's bus ticket is not today's. On the same day it stays, since
        a file and a connection can bring the same row.
        """
        chosen = {
            other.matched_transaction_id if self.batch.card_id else other.matched_movement_id
            for other in self.rows
            if other.pk != row.pk
        }
        found = [
            record
            for record in self._by_amount[abs(row.amount)]
            if can_match(row, record)
            and (
                record_date(record) == row.date
                or (record.pk not in self.tied and record.pk not in chosen)
            )
        ]
        return sorted(found, key=lambda item: (abs((record_date(item) - row.date).days), item.pk))
