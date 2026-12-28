"""What the records already say about the rows of a statement.

``Evidence`` reads it once for a whole batch. A review has hundreds of rows,
and each saved decision reads the review again.

- ``earlier``: the row was in a confirmed import of the same account or card.
  A bank identifier proves it. A row without one is compared by its date,
  amount and description, and counted: two equal coffees are two rows.
- ``matches``: the records that the row can be. On an account they are its
  movements; on a card, its purchases. The amount and the direction are equal,
  and the date is at most ``NEAR_DAYS`` away. The row of an installment is
  compared by its number, its count and its statement month, since the purchase
  can be months old.
- ``expected``: the months of repeating entries that the row can take the place
  of. The amount can be another one: the bank knows the real one.
- ``joins``: an earlier installment of the same purchase in the same statement.

A match is an offer. ``ledger.import_review`` says which one is chosen first,
and the owner confirms.
"""

import unicodedata
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from functools import lru_cache

from django.db.models import F, Q

from banking.models import BankMovement
from config import clock
from ledger import schedule
from ledger.installments import read_installment
from ledger.models import Transaction, attach_schedule_rows
from ledger.statements import ExternalStatementIdentity, ImportedRow

ZERO = Decimal("0.00")
# A purchase of Friday can reach the statement on the Wednesday after a holiday.
NEAR_DAYS = 5
# A bill of the month can come some days before or after its usual day.
EXPECTED_DAYS = 10
CENT = Decimal("0.01")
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


def flow_of(batch, row):
    """Return the type of the entry that ``row`` creates. A credit on a card is a refund."""
    return "INCOME" if batch.card_id is None and row.amount > ZERO else "EXPENSE"


def can_match(row, record):
    """Return whether ``record`` has the amount, the direction and a near date of ``row``."""
    if isinstance(record, BankMovement):
        direction = record.direction
    else:
        direction = "CREDIT" if record.is_refund else "DEBIT"
    return (
        direction == ("CREDIT" if row.amount > ZERO else "DEBIT")
        and record.amount == abs(row.amount)
        and abs((record_date(record) - row.date).days) <= NEAR_DAYS
    )


def movement_month(movement):
    """Return ``(entry, month)`` of a movement that comes from an entry, or None."""
    entry = _transaction_id(movement)
    if entry is None:
        return None
    year, month = movement.source_key.rsplit(":", 1)[1].split("-")
    return entry, date(int(year), int(month), 1)


def _transaction_id(movement):
    """Return the entry that a movement comes from, by its key ``transaction:<id>:<month>``."""
    kind, _separator, rest = movement.source_key.partition(":")
    return int(rest.partition(":")[0]) if kind == schedule.TRANSACTION else None


@dataclass(frozen=True, slots=True)
class Match:
    """A record that a row can be. ``month`` is of an installment or of a repeating entry."""

    id: int
    label: str
    date: date
    month: date | None = None
    amount: Decimal | None = None

    @property
    def key(self):
        return self.id, self.month


@lru_cache(maxsize=4096)
def _letters(text):
    text = unicodedata.normalize("NFKD", text.casefold())
    return "".join(letter for letter in text if letter.isalnum())


def alike(first, second):
    """Return whether one text contains the other, without letter case and accents."""
    first, second = _letters(first), _letters(second)
    return min(len(first), len(second)) >= 4 and (first in second or second in first)


def purchase_name(row):
    """Return the description of a row without the number of its installment."""
    found = read_installment(row.description)
    return found[0] if found else row.description


def _close(first, second, installments):
    """Compare two installments. The one with the rounding can have some cents more."""
    return abs(first - second) <= CENT * installments


def last_month(row):
    """Return the month index of the last installment of the purchase of ``row``."""
    return schedule.month_index(row.bill_month) + row.installments - row.installment


def same_purchase(row, other):
    """Return whether two rows of a card are different installments of one purchase."""
    return (
        bool(row.installments and other.installments)
        and row.installment != other.installment
        and row.installments == other.installments
        and abs(last_month(row) - last_month(other)) <= 1
        and _close(row.amount, other.amount, row.installments)
        and purchase_name(row).casefold() == purchase_name(other).casefold()
    )


def plan_months(purchase):
    """Return the month indexes of the first and of the last installment of a purchase."""
    first = schedule.month_index(purchase.billed_month)
    return first, first + purchase.installments - 1


def installment_match(row, purchase):
    """Return the ``Match`` of ``row`` with an installment of ``purchase``, or None.

    The installments are counted from the end: a purchase that was recorded in
    the middle has fewer of them, and ends in the same month.
    """
    first, last = plan_months(purchase)
    index = last - (row.installments - row.installment)
    offset = index - first
    # The bank and the card here can disagree by one month about a day near the closing.
    distance = 1 if purchase.installments == row.installments else 0
    if purchase.installments > row.installments or offset < 0:
        return None
    if abs(last - last_month(row)) > distance:
        return None
    amount = schedule.amount_at(offset, purchase.amount, False, None, purchase.installments)
    if not _close(amount, abs(row.amount), row.installments):
        return None
    return Match(purchase.pk, purchase.title, purchase.date, schedule.month_at(index), amount)


def _content(row):
    return row.date, row.amount, row.description.casefold().strip()


class Evidence:
    """The records and the earlier imports that concern the rows of one batch.

    ``entry`` limits the plans and the repeating entries to one: the check of
    one decision does not need the others.
    """

    def __init__(self, batch, rows, *, entry=None):
        self.entry = entry
        self.batch = batch
        self.rows = list(rows)
        self._load_earlier()
        self._load_candidates()
        self._load_months()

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
        self.tied, self.tied_months = set(), set()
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
        # The months of installments and of repeating entries that a row already is.
        self.tied_months = set(
            confirmed.exclude(matched_transaction=None)
            .exclude(matched_month=None)
            .values_list("matched_transaction_id", "matched_month")
        ) | set(
            confirmed.filter(action="PLAN")
            .exclude(created_transaction=None)
            .values_list("created_transaction_id", "matched_month")
        )
        if on_card:
            singles = confirmed.filter(matched_month=None).exclude(matched_transaction=None)
            self.tied = created | set(singles.values_list("matched_transaction_id", flat=True))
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
        # A movement of a repeating entry is one of its months.
        self.tied_months |= {
            movement_month(record) for record in records if record.pk in matched
        } - {None}

    def _load_months(self):
        """Read the plans of the card and the months of the repeating entries."""
        batch, days = self.batch, [row.date for row in self.rows]
        self._plans, self._months = [], []
        if not days:
            return
        entries = Transaction.objects.filter(user_id=batch.user_id).select_related(
            "bank_account", "debit_card__account", "credit_card__account"
        )
        if self.entry is not None:
            entries = entries.filter(pk=self.entry)
        if batch.card_id is not None:
            if any(row.installments for row in self.rows):
                self._plans = list(
                    entries.filter(
                        credit_card_id=batch.card_id, is_fixed=False, is_refund=False
                    ).order_by("pk")
                )
            entries = entries.filter(credit_card_id=batch.card_id)
        else:
            entries = entries.filter(
                Q(bank_account_id=batch.account_id) | Q(debit_card__account_id=batch.account_id)
            )
        repeating = list(
            entries.filter(
                is_fixed=True, installments=1, date__lte=max(days) + timedelta(EXPECTED_DAYS)
            ).with_schedule_flags()
        )
        if not repeating:
            return
        attach_schedule_rows(repeating, user_id=batch.user_id)
        self._titles = {item.pk: item.title for item in repeating}
        window = schedule.Window.months(
            schedule.month_at(schedule.month_index(min(days)) - 2),
            schedule.month_at(schedule.month_index(max(days)) + 2),
        )
        self._months = schedule.expand([item.schedule_source() for item in repeating], window)

    def earlier(self, row):
        """Return ``IMPORTED``, ``SKIPPED`` or an empty text."""
        return self._earlier[row.pk]

    def _chosen(self, row):
        """Return the months and the records that other rows of the review have."""
        months, records = set(), set()
        for other in self.rows:
            if other.pk == row.pk:
                continue
            if other.matched_transaction_id and other.matched_month:
                months.add((other.matched_transaction_id, other.matched_month))
            elif other.matched_transaction_id or other.matched_movement_id:
                records.add(other.matched_transaction_id or other.matched_movement_id)
        return months, records

    def matches(self, row):
        """Return a ``Match`` for each record that ``row`` can be, the nearest date first.

        A record of another day that already belongs to a bank row is left out:
        yesterday's bus ticket is not today's. On the same day it stays, since
        a file and a connection can bring the same row.
        """
        months, records = self._chosen(row)
        if row.installments:
            found = (installment_match(row, purchase) for purchase in self._plans)
            return [match for match in found if match and match.key not in months]
        found = [
            Match(record.pk, record_label(record), record_date(record))
            for record in self._by_amount[abs(row.amount)]
            if can_match(row, record)
            and (
                record_date(record) == row.date
                or (record.pk not in self.tied and record.pk not in records)
            )
        ]
        if self.batch.card_id is not None:
            # A month that already has the value of the bank.
            found += [
                match
                for match in self._near_months(row, {schedule.CONFIRMED})
                if match.amount == abs(row.amount) and match.key not in months
            ]
        return sorted(found, key=lambda item: (abs((item.date - row.date).days), item.id))

    def _near_months(self, row, statuses):
        flow = "INCOME" if row.amount > ZERO else "EXPENSE"
        on_card = self.batch.card_id is not None
        nearest = {}
        for item in self._months:
            distance = abs((item.economic_date - row.date).days)
            if (
                item.status not in statuses
                or item.flow != flow
                or distance > EXPECTED_DAYS
                # Cash never comes before the month that it belongs to.
                or (not on_card and row.date < item.reference_month)
            ):
                continue
            if item.source_id not in nearest or distance < nearest[item.source_id][0]:
                nearest[item.source_id] = (distance, item)
        return [
            Match(
                item.source_id,
                self._titles[item.source_id],
                item.economic_date,
                item.reference_month,
                item.amount,
            )
            for _distance, item in nearest.values()
        ]

    def expected(self, row):
        """Return the months of repeating entries that ``row`` can take the place of.

        The entries with a similar name come first, then the nearest amount.
        """
        if row.installments:
            return []
        months, _records = self._chosen(row)
        found = [
            match
            for match in self._near_months(row, {schedule.SCHEDULED, schedule.EXPECTED})
            if match.key not in self.tied_months and match.key not in months
        ]
        return sorted(
            found,
            key=lambda item: (
                not alike(item.label, row.description),
                abs(item.amount - abs(row.amount)),
                item.id,
            ),
        )

    def joins(self):
        """Return ``{row pk: first row}`` for the later installments of each purchase.

        The first row creates the purchase and is not in the result. Two equal
        purchases of one day have equal rows: each row joins the purchase that
        does not have its installment yet.
        """
        by_name = defaultdict(list)
        open_rows = [
            item
            for item in self.rows
            if item.installments and item.action in ("", "PLAN", "JOIN") and item.amount < ZERO
        ]
        for item in sorted(open_rows, key=lambda item: (item.installment, item.number)):
            purchases = by_name[purchase_name(item).casefold(), item.installments]
            for parts in purchases:
                if all(same_purchase(item, part) for part in parts):
                    parts.append(item)
                    break
            else:
                purchases.append([item])
        return {
            item.pk: parts[0]
            for purchases in by_name.values()
            for parts in purchases
            for item in parts[1:]
        }
