"""One approval for every open review of the connected banks.

``preview`` records everything inside a database transaction, reads the result
and takes it back: what the owner sees is what the approval does. ``approve``
does the same and keeps it, when the result is still the one of the preview.
``undo`` removes the whole approval, or nothing.

The order is: the cards, the purchases before the first day, then the accounts.
An invoice must exist, with its whole amount, before a row can pay it.

The rules of a row are the ones of ``ledger.statement_import``. This module
decides no row of the owner, and a row without a decision stops the approval.
"""

import json
from datetime import timedelta
from decimal import Decimal
from hashlib import sha256
from uuid import uuid4

from django.core.exceptions import ValidationError
from django.db import transaction
from django.http import Http404
from django.utils.formats import date_format
from django.utils.translation import gettext as _

from banking.models import CardInvoice
from config import clock
from connections import review_lines
from connections.models import BankBill
from ledger import bank_rows, category_keys, import_review, schedule, statement_import
from ledger.categories import Category
from ledger.import_matches import flow_of
from ledger.statements import ImportBatch, ImportedRow
from reports.home import flow_totals, occurrences

ZERO = Decimal("0.00")


def _reviews(user):
    """Return the open reviews of the banks, the cards first."""
    batches = bank_rows.open_batches(user).select_related("account__bank", "card__account__bank")
    return sorted(batches, key=lambda batch: (batch.card_id is None, batch.pk))


def _earlier(user, refused):
    """Return, for each bill, what the bank asks for and the records do not have.

    Only a bill with days before the first one that is read: another difference
    has another reason, and the owner must see it.
    """
    bills = BankBill.objects.filter(linked__connection__user=user).exclude(linked__card=None)
    found = []
    for bill in bills.select_related("linked__card__account").order_by("due_date", "pk"):
        card, since = bill.linked.card, bill.linked.since
        if bill.reference_month > card.statement_month(since - timedelta(1)):
            continue
        if card.account.predates_opening(card.due_date_for(bill.reference_month)):
            # The opening balance already has this payment.
            continue
        invoice = CardInvoice.objects.filter(
            card=card, reference_month=bill.reference_month
        ).first()
        here = invoice.amount if invoice else ZERO
        if bill.amount > here:
            found.append(
                {
                    "card_id": card.pk,
                    "card_name": card.name,
                    "month": bill.reference_month,
                    "since": since,
                    "bill": bill.amount,
                    "here": here,
                    "missing": bill.amount - here,
                    "accepted": (card.pk, bill.reference_month) not in refused,
                }
            )
    return found


def _complete(user, item):
    """Record the purchases before the first day as a review of one row, so that it can be undone."""
    name = _("Purchases before %(day)s") % {"day": date_format(item["since"], "DATE_FORMAT")}
    category, _created = Category.objects.get_or_create(
        user=user,
        name=_("Earlier purchases"),
        defaults={"transaction_type": Category.TransactionType.EXPENSE},
    )
    _account, card = statement_import.lock_source(user, None, item["card_id"])
    batch = bank_rows.new_batch(user, None, card, name)
    opened = card.account.opening_date
    ImportedRow.objects.create(
        batch=batch,
        number=1,
        date=max(item["since"], opened) if opened else item["since"],
        amount=-item["missing"],
        description=name,
        bill_month=item["month"],
        action="CREATE",
        category=category,
    )
    return batch


def _create_categories(user, batches):
    """Create the proposed categories that the rows use. Return the new ones."""
    known = set(Category.objects.filter(user=user).values_list("pk", flat=True))
    for batch in batches:
        for row in batch.rows.filter(action="").exclude(new_category=""):
            category = category_keys.create(user, row.new_category, flow_of(batch, row))
            if category is None:
                continue  # The row waits for the owner.
            row.action = "PLAN" if row.installments else "CREATE"
            row.category, row.new_category = category, ""
            row.save(update_fields=["action", "category", "new_category"])
    made = Category.objects.filter(user=user).exclude(pk__in=known)
    return [
        {"name": item.name, "parent": item.parent_category.name if item.parent_category else ""}
        for item in made.select_related("parent_category").order_by("pk")
    ]


def _confirm(user, batch):
    """Confirm one review. Return the rows that wait for the owner: here they are left out."""
    asked = list(batch.rows.filter(action="").values_list("pk", flat=True))
    import_review.apply_suggestions(user, batch)
    # An invoice that exists only now can be paid. A category is always seen in the review first.
    batch.rows.filter(pk__in=asked, action__in=("CREATE", "PLAN", "JOIN")).update(
        **statement_import.empty_decision()
    )
    waiting = []
    for row in batch.rows.all():
        row.batch = batch
        try:
            statement_import.validate_decision(row)
        except ValidationError:
            waiting.append(row.pk)
    batch.rows.filter(pk__in=waiting).update(
        **{**statement_import.empty_decision(), "action": "SKIP"}
    )
    # A row that joins a purchase that waits has no purchase to join.
    orphans = batch.rows.filter(action="JOIN", joined_row__in=waiting)
    waiting += orphans.values_list("pk", flat=True)
    orphans.update(**{**statement_import.empty_decision(), "action": "SKIP"})
    statement_import.confirm_batch(user, batch.pk, statement_import.decision_digest(batch))
    return waiting


def _totals(user, window):
    """Return the income and the expenses of each month of ``window``."""
    return flow_totals(occurrences(user, *window))


def _window(user, reviews):
    """Return the first and the last month that the approval can change and that is shown."""
    days = ImportedRow.objects.filter(batch__in=reviews).values_list("date", flat=True)
    bills = BankBill.objects.filter(linked__connection__user=user)
    days = [*days, *bills.values_list("reference_month", flat=True), clock.today()]
    return (
        schedule.month_at(schedule.month_index(min(days)) - 1),
        schedule.month_at(schedule.month_index(max(days)) + 1),
    )


def _months(before, after):
    """Return the months that the approval changes, with their totals before and after."""
    nothing = {"INCOME": ZERO, "EXPENSE": ZERO}
    return [
        {
            "month": month,
            "income_before": before.get(month, nothing)["INCOME"],
            "expenses_before": before.get(month, nothing)["EXPENSE"],
            "income": after[month]["INCOME"],
            "expenses": after[month]["EXPENSE"],
        }
        for month in sorted(after)
        if after[month] != before.get(month, nothing)
    ]


def _accounts(batches):
    """Return the balance of each account beside the one of its bank."""
    found = {}
    for batch in batches:
        if batch.account_id is None:
            continue
        batch.refresh_from_db()
        # Another review can have moved money of this account after it.
        checked = statement_import.reconciliation(batch)
        if checked is None:
            continue
        batch.reconciliation_at_confirmation = checked
        batch.save(update_fields=["reconciliation_at_confirmation"])
        found[batch.account_id] = {
            "account_id": batch.account_id,
            "name": batch.source_name,
            "date": checked["date"],
            "balance": Decimal(checked["actual"]),
            "bank_balance": Decimal(checked["expected"]),
            "difference": Decimal(checked["difference"]),
        }
    return list(found.values())


def _record(user, refused):
    """Record every review. Return ``(batches, result)``."""
    refused = {(item["card_id"], item["month"]) for item in refused}
    reviews = _reviews(user)
    shown = [
        {"id": batch.pk, "name": batch.source_name, "rows": batch.rows.count()} for batch in reviews
    ]
    cards = [batch for batch in reviews if batch.card_id is not None]
    accounts = [batch for batch in reviews if batch.card_id is None]
    window = _window(user, reviews)
    before = _totals(user, window)
    new_categories = _create_categories(user, reviews)
    waiting = []
    for batch in cards:
        waiting += _confirm(user, batch)
    earlier = _earlier(user, refused)
    completed = [_complete(user, item) for item in earlier if item["accepted"]]
    for batch in [*completed, *accounts]:
        waiting += _confirm(user, batch)
    batches = [*cards, *completed, *accounts]
    rows = ImportedRow.objects.filter(batch__in=batches)
    transfers = rows.exclude(created_transfer=None).select_related(
        "created_transfer__source_account__bank", "created_transfer__destination_account__bank"
    )
    payments = rows.exclude(created_payment=None).select_related(
        "created_payment__invoice__card", "created_payment__account__bank"
    )
    return batches, {
        "reviews": shown,
        "undecided": len(waiting),
        "waiting": sorted(waiting),
        "left_out": rows.filter(action="SKIP").exclude(pk__in=waiting).count(),
        "new_categories": new_categories,
        "records": rows.exclude(action__in=("SKIP", "MATCH", "JOIN")).count(),
        "transfers": [
            {
                "row_id": row.pk,
                "date": row.created_transfer.date,
                "amount": row.created_transfer.amount,
                "source": _name(row.created_transfer.source_account),
                "destination": _name(row.created_transfer.destination_account),
            }
            for row in transfers.order_by("date", "pk")
        ],
        "payments": [
            {
                "row_id": row.pk,
                "date": row.created_payment.date,
                "amount": row.created_payment.amount,
                "account": _name(row.created_payment.account),
                "card": row.created_payment.invoice.card.name,
                "month": row.created_payment.invoice.reference_month,
            }
            for row in payments.order_by("date", "pk")
        ],
        "earlier": earlier,
        "months": _months(before, _totals(user, window)),
        "accounts": _accounts(batches),
    }


def _name(account):
    return f"{account.bank.name} · {account.name}"


def _sealed(result):
    """Add the mark that says if the approval does what the preview showed."""
    text = json.dumps(result, sort_keys=True, default=str)
    return {**result, "digest": sha256(text.encode()).hexdigest()}


def preview(user, refused=()):
    """Return what the approval does now. Nothing stays."""
    with transaction.atomic():
        _batches, result = _record(user, refused)
        transaction.set_rollback(True)
    return {**_sealed(result), **review_lines.sheet(user, result)}


@transaction.atomic
def approve(user, digest, refused=()):
    """Record every open review, or none."""
    batches, result = _record(user, refused)
    if result["undecided"]:
        raise ValidationError(_("Choose an action for every entry, including entries to skip."))
    if not batches or _sealed(result)["digest"] != digest:
        raise ValidationError(_("The review changed. Reload and inspect it before confirming."))
    approval = uuid4()
    ImportBatch.objects.filter(pk__in=[batch.pk for batch in batches]).update(approval=approval)
    bank_rows.suggest_again(user)
    return {**_sealed(result), "approval": approval}


@transaction.atomic
def undo(user, approval):
    """Remove every record of an approval, the last one first, or raise and remove none."""
    batches = ImportBatch.objects.filter(
        user=user, approval=approval, status=ImportBatch.Status.CONFIRMED
    ).order_by("-confirmed_at", "-pk")
    if not batches:
        raise Http404
    for batch in batches:
        statement_import.undo_batch(user, batch.pk)
