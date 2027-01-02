"""Review locally, post atomically and undo only unchanged imported sources."""

import json
from datetime import date, timedelta
from decimal import Decimal
from hashlib import sha256
from pathlib import Path

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from django.utils.translation import gettext as _

from banking.models import (
    BankAccount,
    BankMovement,
    BankTransfer,
    CardInvoice,
    CreditCard,
    InvoicePayment,
)
from banking.services import account_balance, create_transfer
from banking.settlements import delete_invoice_payment, save_invoice_payment
from config import clock
from ledger import category_keys, commitments, schedule
from ledger.categories import Category
from ledger.import_matches import (
    NEAR_DAYS,
    Evidence,
    can_match,
    flow_of,
    last_month,
    movement_candidates,
    movement_month,
    plan_months,
    purchase_candidates,
    purchase_name,
    same_purchase,
)
from ledger.installments import bill_months, read_installment
from ledger.models import OccurrenceOverride, Transaction
from ledger.services import sync_user_ledger
from ledger.statement_parsers import MAX_BYTES, MAX_ROWS, inspect_csv, parse_csv, parse_ofx
from ledger.statements import ExternalStatementIdentity, ImportBatch, ImportedRow

ZERO = Decimal("0.00")
DECISION_FIELDS = (
    "action",
    "category_id",
    "matched_movement_id",
    "matched_transaction_id",
    "matched_month",
    "joined_row_id",
    "invoice_id",
    "counterparty_account_id",
)


#: What else a decision says, with the values of a row without one.
WAITING_FIELDS = {"action": "", "suggested_by": "", "new_category": "", "checked": False}


def empty_decision():
    """Return the fields of a row that waits for the owner."""
    return {**dict.fromkeys(DECISION_FIELDS), **WAITING_FIELDS}


def _account(user, account_id, *, lock=False):
    queryset = BankAccount.objects.filter(user=user)
    if lock:
        queryset = queryset.select_for_update()
    try:
        return queryset.get(pk=account_id)
    except BankAccount.DoesNotExist:
        raise ValidationError(_("Choose an account that belongs to you."))


def lock_source(user, account_id, card_id):
    """Return ``(account, card)`` of a statement for a write. One of them is None."""
    return _source(user, account_id, card_id, lock=True)


def _source(user, account_id, card_id, *, lock=False):
    """Return ``(account, card)`` of a statement: one of them is None."""
    if (account_id is None) == (card_id is None):
        raise ValidationError({"account_id": _("Choose one account or one credit card.")})
    if card_id is None:
        return _account(user, account_id, lock=lock), None
    cards = CreditCard.objects.filter(user=user)
    if lock:
        cards = cards.select_for_update()
    card = cards.filter(pk=card_id).first()
    if card is None:
        raise ValidationError(_("Choose a credit card that belongs to you."))
    return None, card


def _baseline(account, day, *, require_known=False):
    if account.opening_date and day < account.opening_date:
        raise ValidationError(_("The statement entry precedes this account opening balance date."))
    if require_known and account.opening_balance and account.opening_date is None:
        raise ValidationError(
            _(
                "Review and date the existing opening balance in account settings before confirming this statement. No opening date or balance will be inferred."
            )
        )


def _populate(batch, rows):
    if not rows or len(rows) > MAX_ROWS:
        raise ValidationError(_("Import between 1 and 500 entries."))
    batch.rows.all().delete()
    made = [
        ImportedRow(
            batch=batch,
            number=index,
            date=date.fromisoformat(row["date"]),
            amount=Decimal(row["amount"]),
            description=row["description"],
            external_id=row["external_id"],
        )
        for index, row in enumerate(rows, 1)
    ]
    if batch.card_id is not None:
        for row in made:
            found = read_installment(row.description) if row.amount < ZERO else None
            if found:
                _name, row.installment, row.installments = found
        months = bill_months(
            [(row.date, row.installment) for row in made], batch.card.statement_month
        )
        for row, month in zip(made, months, strict=True):
            row.bill_month = month
    ImportedRow.objects.bulk_create(made)


def stage_statement(
    user,
    account_id,
    blob,
    file_name,
    file_format,
    encoding="utf-8-sig",
    *,
    card_id=None,
    closing_balance=None,
    closing_date=None,
):
    """Staging stores bounded evidence; it never creates financial records.

    The file is read before the transaction starts: a write transaction stops
    every other entry of the installation until it ends.
    """
    _source(user, account_id, card_id)
    if encoding not in ("utf-8-sig", "cp1252") or file_format not in ("CSV", "OFX"):
        raise ValidationError(_("Choose CSV or OFX and a supported encoding."))
    if len(blob) > MAX_BYTES:
        raise ValidationError(_("The statement must be no larger than 2 MiB."))
    parsed = inspect_csv(blob, encoding) if file_format == "CSV" else parse_ofx(blob, encoding)
    with transaction.atomic():
        return _store_statement(
            user,
            _source(user, account_id, card_id, lock=True),
            blob,
            file_name,
            file_format,
            encoding,
            parsed,
            closing_balance,
            closing_date,
        )


def _store_statement(
    user, source, blob, file_name, file_format, encoding, parsed, closing_balance, closing_date
):
    account, card = source
    file_hash = sha256(blob).hexdigest()
    existing = (
        ImportBatch.objects.filter(user=user, account=account, card=card, file_hash=file_hash)
        .exclude(status="UNDONE")
        .first()
    )
    if existing:
        return existing, False
    if file_format == "OFX" and parsed["currency"] != "BRL":
        raise ValidationError(
            _("This statement is in another currency. The records are in Brazilian reais.")
        )
    if bool(closing_balance is not None) != bool(closing_date is not None):
        raise ValidationError(_("Enter both the closing balance and its date."))
    if card is not None:
        # The balance of a card is a debt. Its invoices are compared, not an account.
        closing_balance = closing_date = None
        parsed = {**parsed, "closing_balance": None, "closing_date": None}
    batch = ImportBatch.objects.create(
        user=user,
        account=account,
        card=card,
        file_name=Path(file_name).name[:255],
        file_hash=file_hash,
        file_format=file_format,
        encoding=encoding,
        raw_text=blob.decode(encoding) if file_format == "CSV" else "",
        headers=parsed["headers"] if file_format == "CSV" else [],
        closing_balance=closing_balance
        if closing_balance is not None
        else parsed.get("closing_balance"),
        closing_date=closing_date if closing_date is not None else parsed.get("closing_date"),
        status="STAGED" if file_format == "CSV" else "READY",
    )
    if file_format == "OFX":
        _populate(batch, parsed["rows"])
    return batch, True


def map_csv_batch(user, batch_id, mapping):
    # The text is the same until the confirmation, so it is read before the transaction.
    batch = ImportBatch.objects.get(pk=batch_id, user=user)
    rows = None
    if batch.file_format == "CSV" and batch.raw_text:
        rows = parse_csv(batch.raw_text.encode(batch.encoding), encoding=batch.encoding, **mapping)
    with transaction.atomic():
        return _store_mapping(user, batch_id, mapping, rows)


def _locked_batch(user, batch_id):
    return (
        ImportBatch.objects.select_for_update()
        .select_related("account", "card__account", "user")
        .get(pk=batch_id, user=user)
    )


def _store_mapping(user, batch_id, mapping, rows):
    batch = _locked_batch(user, batch_id)
    if batch.file_format != "CSV" or batch.status not in ("STAGED", "READY"):
        raise ValidationError(_("Only an unconfirmed CSV statement can change its mapping."))
    _populate(batch, rows)
    batch.mapping = mapping
    batch.status = "READY"
    batch.save(update_fields=["mapping", "status", "updated_at"])
    return batch


def _identity(batch, external_id):
    return ExternalStatementIdentity.objects.filter(
        user_id=batch.user_id, external_id=external_id, **batch.source
    )


def _purchase(row):
    """Return the unsaved purchase or cash entry that ``row`` creates."""
    batch = row.batch
    day = row.date
    if batch.card_id is not None and batch.file_format == "BANK":
        # The bank can say another statement than the closing day here.
        day = _day_in_bill(batch.card, day, row.bill_month)
    return Transaction(
        user_id=batch.user_id,
        title=row.description[:150],
        amount=abs(row.amount),
        transaction_type=flow_of(batch, row),
        is_refund=batch.card_id is not None and row.amount > ZERO,
        category_id=row.category_id,
        payment_channel="ACCOUNT" if batch.card_id is None else "CREDIT_CARD",
        bank_account=batch.account,
        credit_card=batch.card,
        date=day,
        notes=row.description,
    )


def _related(model, user_id, pk, message):
    if not pk:
        raise ValidationError(message)
    try:
        return model.objects.get(user_id=user_id, pk=pk)
    except model.DoesNotExist:
        raise ValidationError(message)


def _day_in_bill(card, day, month):
    """Return ``day`` moved to a date whose purchases are in the statement of ``month``."""
    if card.statement_month(day) == month:
        return day
    index = schedule.month_index(month)
    for candidate in (index, index - 1):
        moved = schedule.day_in_month(candidate, day.day)
        if card.statement_month(moved) == month:
            return moved
    # The closing day itself always opens a statement: here, the one of ``month``.
    return schedule.day_in_month(index - 1, card.closing_day)


def _plan(row):
    """Return the unsaved purchase with the installments from ``row`` to the last one.

    The installments before it are of statements that the owner did not bring.
    When a later file already made the end of this purchase, only the months
    before it are added.
    """
    batch = row.batch
    name = purchase_name(row)
    start = schedule.month_index(row.bill_month)
    count = row.installments - row.installment + 1
    amount = abs(row.amount)
    later = Transaction.objects.filter(
        user_id=batch.user_id,
        credit_card_id=batch.card_id,
        is_fixed=False,
        is_refund=False,
        title__iexact=name[:150],
        date__gte=row.date,
    ).select_related("credit_card__account")
    for other in later:
        first, last = plan_months(other)
        each = schedule.installment_amount(other.amount, other.installments)
        if (
            last == last_month(row)
            and first > start
            and abs(each - amount) <= Decimal("0.01") * row.installments
        ):
            count = min(count, first - start)
    # The first installment can have the cents of the rounding.
    joined = row.batch.rows.filter(joined_row=row).order_by("installment").first()
    each = abs(joined.amount) if joined else amount
    purchase = _purchase(row)
    purchase.title = name[:150]
    purchase.installments = count
    purchase.amount = amount + each * (count - 1)
    purchase.date = _day_in_bill(batch.card, row.date, row.bill_month)
    return purchase


def _validate_match(row):
    batch = row.batch
    if row.installments or row.matched_month:
        # An installment, or a month that already has the value of the bank.
        found = [
            match
            for match in Evidence(batch, [row], entry=row.matched_transaction_id).matches(row)
            if match.id == row.matched_transaction_id and row.matched_month in (None, match.month)
        ]
        if not found:
            raise ValidationError(
                _("Choose a purchase of this card with this installment and amount.")
            )
        row.matched_month = found[0].month
        return
    if batch.card_id is None:
        found = movement_candidates(batch, row.date, row.date).filter(pk=row.matched_movement_id)
        message = _("Choose a movement of this account with the same amount and a near date.")
    else:
        found = purchase_candidates(batch, row.date, row.date).filter(pk=row.matched_transaction_id)
        message = _("Choose a purchase of this card with the same amount and a near date.")
    record = found.first()
    if record is None or not can_match(row, record):
        raise ValidationError(message)


def validate_decision(row):
    batch, user_id = row.batch, row.batch.user_id
    account = batch.account
    if row.action not in ImportedRow.Action.values:
        raise ValidationError(_("Choose an action for every entry, including entries to skip."))
    if row.action == "SKIP":
        return
    on_card = batch.card_id is not None
    if on_card and row.action not in ("CREATE", "PLAN", "JOIN", "MATCH", "EXPECTED"):
        raise ValidationError(_("A row of a card is a purchase or a refund, or it is skipped."))
    _baseline(batch.cash_account, row.date, require_known=not on_card)
    if row.date > clock.today():
        raise ValidationError(_("Statement cash entries cannot be dated in the future."))
    if (
        row.external_id
        and _identity(batch, row.external_id).exclude(row=row).exclude(row__action="SKIP").exists()
    ):
        raise ValidationError(
            _(
                "This bank identifier was already confirmed. Review the previous import and choose Skip for this entry."
            )
        )
    if row.action in ("CREATE", "PLAN"):
        category = _related(
            Category, user_id, row.category_id, _("Choose an owned category for the new entry.")
        )
        kind = flow_of(batch, row)
        if category.transaction_type and category.transaction_type != kind:
            raise ValidationError(
                _("Choose a category compatible with the statement amount direction.")
            )
        if row.action == "PLAN":
            if not row.installments:
                raise ValidationError(_("This row does not say that it is an installment."))
            row.matched_month = row.bill_month
            _plan(row).full_clean()
        else:
            _purchase(row).full_clean()
    elif row.action == "JOIN":
        other = batch.rows.filter(pk=row.joined_row_id).first()
        if other is None or not same_purchase(row, other) or other.installment > row.installment:
            raise ValidationError(_("Choose an earlier installment of the same purchase."))
    elif row.action == "EXPECTED":
        found = Evidence(batch, [row], entry=row.matched_transaction_id).expected(row)
        if (row.matched_transaction_id, row.matched_month) not in {item.key for item in found}:
            raise ValidationError(_("Choose a month that a repeating entry still expects."))
    elif row.action == "MATCH":
        _validate_match(row)
    elif row.action == "PAY_INVOICE":
        if row.amount >= ZERO:
            raise ValidationError(_("An invoice payment must be a debit."))
        invoice = _related(
            CardInvoice, user_id, row.invoice_id, _("Choose an owned manual invoice.")
        )
        payment = InvoicePayment(
            user_id=user_id,
            invoice=invoice,
            account=account,
            amount=abs(row.amount),
            date=row.date,
            notes=row.description,
        )
        payment.full_clean()
    elif row.action == "TRANSFER":
        counterparty = _account(row.batch.user, row.counterparty_account_id)
        _baseline(counterparty, row.date, require_known=True)
        if counterparty.pk == account.pk:
            raise ValidationError(_("Choose another of your accounts."))
        source, destination = (
            (account, counterparty) if row.amount < ZERO else (counterparty, account)
        )
        BankTransfer(
            user_id=user_id,
            source_account=source,
            destination_account=destination,
            amount=abs(row.amount),
            date=row.date,
            notes=row.description,
        ).full_clean()


def _validate_new_category(batch, row):
    key = category_keys.KEYS.get(row.new_category)
    if row.action or key is None or key.kind != flow_of(batch, row):
        raise ValidationError(
            _("Choose a category compatible with the statement amount direction.")
        )


def decision_digest(batch):
    values = list(
        batch.rows.order_by("number").values(
            "pk", "date", "amount", "description", "external_id", *DECISION_FIELDS
        )
    )
    payload = {
        "source": batch.source,
        "mapping": batch.mapping,
        "closing_balance": batch.closing_balance,
        "closing_date": batch.closing_date,
        "rows": values,
    }
    return sha256(json.dumps(payload, sort_keys=True, default=str).encode()).hexdigest()


def other_side(batch, row):
    """Return the row of another open review that is the other side of the transfer of ``row``."""
    found = ImportedRow.objects.filter(
        batch__user_id=batch.user_id,
        batch__status="READY",
        batch__account_id=row.counterparty_account_id,
        action="TRANSFER",
        counterparty_account_id=batch.account_id,
        amount=-row.amount,
        date__range=(row.date - timedelta(NEAR_DAYS), row.date + timedelta(NEAR_DAYS)),
    )
    return min(found, key=lambda other: (abs((other.date - row.date).days), other.pk), default=None)


def _free_other_side(batch, row):
    """The row is not this transfer any more: the other side waits for the owner again."""
    other = other_side(batch, row)
    if other is not None:
        ImportedRow.objects.filter(pk=other.pk).update(**empty_decision())


def _tie_other_side(batch, row, transfer):
    """The transfer has two movements: the other side is one of them, and not a second transfer."""
    other = other_side(batch, row)
    if other is not None:
        arrived = transfer.movements.get(account_id=row.counterparty_account_id)
        ImportedRow.objects.filter(pk=other.pk).update(
            **{**empty_decision(), "action": "MATCH", "matched_movement_id": arrived.pk}
        )


@transaction.atomic
def save_review(user, batch_id, decisions, *, partial=False, confirmed_skips=()):
    # Paginated reviews can save a validated subset of this owned batch.
    # This never posts cash; confirm_batch still validates every row and digest.
    batch = _locked_batch(user, batch_id)
    if batch.status != "READY":
        raise ValidationError(_("Only an unconfirmed mapped statement can be reviewed."))
    rows = list(batch.rows.select_for_update())
    owned_ids = {row.pk for row in rows}
    if (partial and (not decisions or not set(decisions).issubset(owned_ids))) or (
        not partial and set(decisions) != owned_ids
    ):
        raise ValidationError(_("Review all statement entries."))
    if confirmed_skips:
        skipped = set(confirmed_skips)
        # A suggestion can become stale while another tab undoes its source
        # import or saves a deliberate decision. Recheck under the review lock
        # before applying any of the explicitly requested batch choices.
        confirmed = set(
            ExternalStatementIdentity.objects.filter(
                user_id=batch.user_id,
                external_id__in=[row.external_id for row in rows if row.pk in skipped],
                **batch.source,
            ).values_list("external_id", flat=True)
        )
        if not skipped.issubset(set(decisions)) or any(
            row.action
            or row.external_id not in confirmed
            or decisions[row.pk].get("action") != "SKIP"
            for row in rows
            if row.pk in skipped
        ):
            raise ValidationError(_("The review changed. Reload and inspect it before confirming."))
    for row in rows:
        if row.pk not in decisions:
            continue
        other = decisions[row.pk].get("counterparty_account_id")
        if row.action == "TRANSFER" and other != row.counterparty_account_id:
            _free_other_side(batch, row)
        for field in DECISION_FIELDS:
            setattr(row, field, decisions[row.pk].get(field))
        row.suggested_by = decisions[row.pk].get("suggested_by", "")
        row.new_category = decisions[row.pk].get("new_category", "")
        row.checked = decisions[row.pk].get("checked", False)
        row.refused = decisions[row.pk].get("refused", row.refused)
        row.batch = batch
        if row.new_category:
            _validate_new_category(batch, row)
        elif not decisions[row.pk].get("refused"):
            validate_decision(row)
        row.save(
            update_fields=[*DECISION_FIELDS, "suggested_by", "new_category", "checked", "refused"]
        )
    # A row joins a purchase that this statement creates. Without it, it is decided again.
    makes = {row.pk for row in rows if row.action in ("", "PLAN")}
    for row in rows:
        if row.action == "JOIN" and row.joined_row_id not in makes:
            row.action, row.joined_row_id = "", None
            row.save(update_fields=["action", "joined_row"])
    batch.save(update_fields=["updated_at"])
    return batch


def _json_value(value):
    return json.loads(json.dumps(value, sort_keys=True, default=str))


def source_snapshot(row):
    """All source fields and linked cash evidence."""
    if row.action == "EXPECTED":
        month = OccurrenceOverride.objects.filter(
            user_id=row.batch.user_id,
            transaction_id=row.matched_transaction_id,
            month=row.matched_month,
        )
        values = month.values("pk", "status", "amount", "date").first()
        return None if values is None else _json_value({"month": values})
    if row.action in ("CREATE", "PLAN"):
        operation = (
            Transaction.objects.filter(pk=row.created_transaction_id, user_id=row.batch.user_id)
            .values()
            .first()
        )
        if operation is None:
            return None
        return _json_value(
            {
                "transaction": operation,
                "movements": list(
                    BankMovement.objects.filter(
                        user_id=row.batch.user_id,
                        source_key__startswith=f"transaction:{operation['id']}:",
                    )
                    .order_by("pk")
                    .values()
                ),
            }
        )
    if row.action == "PAY_INVOICE":
        payment = (
            InvoicePayment.objects.filter(pk=row.created_payment_id, user_id=row.batch.user_id)
            .values()
            .first()
        )
        if payment is None:
            return None
        return _json_value(
            {
                "payment": payment,
                "movement": BankMovement.objects.filter(pk=payment["movement_id"]).values().first(),
            }
        )
    if row.action == "TRANSFER":
        transfer = (
            BankTransfer.objects.filter(pk=row.created_transfer_id, user_id=row.batch.user_id)
            .values()
            .first()
        )
        if transfer is None:
            return None
        return _json_value(
            {
                "transfer": transfer,
                "movements": list(
                    BankMovement.objects.filter(transfer_id=transfer["id"]).order_by("pk").values()
                ),
            }
        )
    return {}


def _record_key(row):
    """Return what a row is tied to, so that two rows of a statement are not the same record."""
    if row.action == "JOIN":
        return "row", row.joined_row_id, row.installment
    if row.matched_transaction_id is not None:
        return "entry", row.matched_transaction_id, row.matched_month
    month = movement_month(row.matched_movement)
    return ("entry", *month) if month else ("movement", row.matched_movement_id)


def _remember(batch, rows):
    """Keep the bank identifier of each reviewed row, so that it does not come back.

    A recorded row takes the identifier from a row that was only skipped. A
    skipped row of the future is not kept: the bank has not posted it yet.
    """
    today = clock.today()
    known = {
        item.external_id: item
        for item in ExternalStatementIdentity.objects.filter(
            user_id=batch.user_id,
            external_id__in=[row.external_id for row in rows if row.external_id],
            **batch.source,
        )
    }
    for row in sorted(rows, key=lambda item: item.action == "SKIP"):
        skipped = row.action == "SKIP"
        if not row.external_id or (skipped and (row.date > today or row.external_id in known)):
            continue
        identity = known.get(row.external_id) or ExternalStatementIdentity(
            user_id=batch.user_id, external_id=row.external_id, **batch.source
        )
        identity.row = row
        identity.save()
        known[row.external_id] = identity


def reconciliation(batch):
    if batch.closing_balance is None or batch.closing_date is None:
        return None
    actual = account_balance(batch.account, batch.closing_date)
    return {
        "date": batch.closing_date.isoformat(),
        "expected": str(batch.closing_balance),
        "actual": str(actual),
        "difference": str(actual - batch.closing_balance),
    }


@transaction.atomic
def confirm_batch(user, batch_id, expected_digest):
    batch = _locked_batch(user, batch_id)
    if batch.status == "CONFIRMED":
        return batch
    if batch.status != "READY" or decision_digest(batch) != expected_digest:
        raise ValidationError(_("The review changed. Reload and inspect it before confirming."))
    batch.account, batch.card = _source(user, batch.account_id, batch.card_id, lock=True)
    rows = list(batch.rows.select_for_update())
    identifiers, matches = set(), set()
    for row in rows:
        row.batch = batch
        validate_decision(row)
        if row.action == "SKIP":
            continue
        if row.external_id:
            if row.external_id in identifiers:
                raise ValidationError(
                    _(
                        "The same bank identifier occurs more than once in this statement. Choose Skip for the duplicate."
                    )
                )
            identifiers.add(row.external_id)
        if row.action in ("MATCH", "EXPECTED", "JOIN"):
            record = _record_key(row)
            if record in matches:
                raise ValidationError(
                    _("One record cannot represent two entries in the same statement.")
                )
            matches.add(record)
    # A row that joins comes after the row that creates its purchase.
    for row in sorted(rows, key=lambda item: item.action == "JOIN"):
        if row.action == "SKIP":
            continue
        if row.action in ("CREATE", "PLAN"):
            row.created_transaction = _purchase(row) if row.action == "CREATE" else _plan(row)
            row.created_transaction.save()
        elif row.action == "JOIN":
            made = next(item for item in rows if item.pk == row.joined_row_id)
            row.matched_transaction = made.created_transaction
            row.matched_month = schedule.month_at(
                schedule.month_index(made.matched_month) + row.installment - made.installment
            )
        elif row.action == "EXPECTED":
            commitments.record_statement_month(
                row.matched_transaction,
                row.matched_month,
                abs(row.amount),
                row.date,
                user=user,
                synchronize=False,
            )
        elif row.action == "PAY_INVOICE":
            row.created_payment = save_invoice_payment(
                InvoicePayment(
                    user=user,
                    invoice_id=row.invoice_id,
                    account=batch.account,
                    amount=abs(row.amount),
                    date=row.date,
                    notes=row.description,
                )
            )
        elif row.action == "TRANSFER":
            counterparty = _account(user, row.counterparty_account_id)
            source, destination = (
                (batch.account, counterparty)
                if row.amount < ZERO
                else (counterparty, batch.account)
            )
            row.created_transfer = create_transfer(
                user=user,
                source_account=source,
                destination_account=destination,
                amount=abs(row.amount),
                date=row.date,
                notes=row.description,
            )
            _tie_other_side(batch, row, row.created_transfer)
        row.save(
            update_fields=[
                "matched_transaction",
                "matched_month",
                "created_transaction",
                "created_payment",
                "created_transfer",
            ]
        )
    _remember(batch, rows)
    # Exactly one reconciliation after all ordinary sources; invoice payments
    # and transfers retain their own captured evidence and neutral semantics.
    sync_user_ledger(user)
    for row in rows:
        row.created_snapshot = source_snapshot(row)
        row.save(update_fields=["created_snapshot"])
    batch.status = "CONFIRMED"
    batch.confirmed_at = timezone.now()
    batch.confirmed_on = clock.today()
    batch.reconciliation_at_confirmation = reconciliation(batch) or {}
    batch.raw_text = ""
    batch.save(
        update_fields=[
            "status",
            "confirmed_at",
            "confirmed_on",
            "reconciliation_at_confirmation",
            "raw_text",
            "updated_at",
        ]
    )
    return batch


@transaction.atomic
def undo_batch(user, batch_id):
    batch = _locked_batch(user, batch_id)
    if batch.status == "UNDONE":
        return batch
    if batch.status != "CONFIRMED":
        raise ValidationError(_("Only a confirmed import can be undone."))
    rows = list(batch.rows.select_for_update())
    for row in rows:
        row.batch = batch
        if source_snapshot(row) != row.created_snapshot:
            raise ValidationError(
                _(
                    "An imported source was edited or removed. Undo is refused to preserve those changes."
                )
            )
        movement_ids = [value["id"] for value in row.created_snapshot.get("movements", [])]
        if row.created_snapshot.get("movement"):
            movement_ids.append(row.created_snapshot["movement"]["id"])
        if (
            ImportedRow.objects.filter(batch__status="CONFIRMED")
            .filter(
                Q(matched_movement_id__in=movement_ids)
                | Q(
                    matched_transaction__isnull=False,
                    matched_transaction_id=row.created_transaction_id,
                )
            )
            .exclude(batch=batch)
            .exists()
        ):
            raise ValidationError(
                _(
                    "Another confirmed statement uses this cash evidence. Review that import before undoing this one."
                )
            )
    for row in rows:
        if row.action == "EXPECTED":
            commitments.restore_occurrence(
                row.matched_transaction, row.matched_month, user=user, synchronize=False
            )
        elif row.created_transaction_id:
            Transaction.objects.get(pk=row.created_transaction_id, user=user).delete()
        elif row.created_payment_id:
            delete_invoice_payment(InvoicePayment.objects.get(pk=row.created_payment_id, user=user))
        elif row.created_transfer_id:
            BankMovement.objects.filter(transfer_id=row.created_transfer_id, user=user).delete()
            BankTransfer.objects.get(pk=row.created_transfer_id, user=user).delete()
    sync_user_ledger(user)
    ExternalStatementIdentity.objects.filter(row__batch=batch).delete()
    batch.status = "UNDONE"
    batch.undone_at = timezone.now()
    batch.save(update_fields=["status", "undone_at", "updated_at"])
    return batch
