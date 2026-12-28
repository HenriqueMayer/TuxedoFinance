"""What the owner sees while reviewing a staged statement, and the first decisions.

``ledger.statement_import`` holds the rules: staging, the validation of a
decision, the confirmation and the undo. This module adds the reads of the
API and two helpers that save typing:

- ``guess_mapping`` proposes the columns of a CSV file from its header names
  and its first rows. The owner confirms or changes them.
- ``apply_suggestions`` gives a first decision to each row that has none. A
  row of an earlier import is skipped, and so is a row that can only be
  skipped. A row that equals one record of the same day is matched to it, and
  on a near day only when the names agree. A row whose description was
  recorded before is created with the category of that entry, if no record
  could be that row. Any other row waits for the owner.

A suggestion is a saved decision like any other: the owner sees it and can
change it before the confirmation. Nothing here creates a financial record.
"""

from datetime import datetime
from decimal import Decimal

from django.core.exceptions import ValidationError

from banking.models import CardInvoice
from banking.settlements import attach_invoice_states
from config import clock
from ledger.import_matches import Evidence, record_date, record_label
from ledger.models import Transaction
from ledger.statement_import import (
    DECISION_FIELDS,
    decision_digest,
    save_review,
    validate_decision,
)
from ledger.statement_parsers import DATE_FORMATS, inspect_csv

ZERO = Decimal("0.00")
SAMPLE_ROWS = 3
# Header names that statements of banks use, without letter case and accents.
COLUMN_NAMES = {
    "date_column": ("date", "data", "dt", "posted", "data lancamento", "data do lancamento"),
    "description_column": (
        "description",
        "descricao",
        "historico",
        "text",
        "memo",
        "title",
        "titulo",
        "estabelecimento",
        "lancamento",
        "detalhes",
    ),
    "amount_column": ("amount", "valor", "value", "montante", "quantia"),
    "debit_column": ("debit", "debito", "saida", "saidas"),
    "credit_column": ("credit", "credito", "entrada", "entradas"),
    "id_column": ("id", "identificador", "identifier", "fitid", "transaction id"),
}
EMPTY_MAPPING = {
    "date_column": "",
    "description_column": "",
    "amount_column": "",
    "debit_column": "",
    "credit_column": "",
    "id_column": "",
    "date_format": "%Y-%m-%d",
    "decimal_mark": ".",
    "purchases_positive": False,
}
_ACCENTS = str.maketrans("áàâãéêíóôõúç", "aaaaeeiooouc")


def _plain(text):
    return text.strip().casefold().translate(_ACCENTS)


def _rows(batch):
    return inspect_csv(batch.raw_text.encode(batch.encoding), batch.encoding)["rows"]


def guess_mapping(batch):
    """Return a column mapping for a CSV batch. A column that was not found is empty."""
    mapping = dict(EMPTY_MAPPING)
    by_name = {_plain(header): header for header in batch.headers}
    for field, names in COLUMN_NAMES.items():
        mapping[field] = next((by_name[name] for name in names if name in by_name), "")
    if mapping["amount_column"]:
        mapping["debit_column"] = mapping["credit_column"] = ""
    rows = _rows(batch)[:20]
    if mapping["date_column"]:
        values = [row[mapping["date_column"]].strip() for row in rows]
        for date_format in DATE_FORMATS:
            try:
                for value in values:
                    datetime.strptime(value, date_format)
            except ValueError:
                continue
            mapping["date_format"] = date_format
            break
    amounts = [
        row[column].strip()
        for column in (mapping["amount_column"], mapping["debit_column"], mapping["credit_column"])
        if column
        for row in rows
    ]
    # "1.234,56" and "12,5" use a decimal comma; "1,234.56" and "12.5" a point.
    if any(value.rfind(",") > value.rfind(".") for value in amounts):
        mapping["decimal_mark"] = ","
    if batch.card_id is not None and mapping["amount_column"]:
        # A bill has more purchases than payments, so most rows show the sign of a purchase.
        negative = sum(1 for value in amounts if value.startswith("-"))
        mapping["purchases_positive"] = negative * 2 < len(amounts)
    return mapping


def _remembered_category(user, row):
    """Return the category of the latest entry recorded with the description of ``row``."""
    kind = "INCOME" if row.amount > ZERO else "EXPENSE"
    latest = (
        Transaction.objects.filter(
            user=user, title__iexact=row.description[:150], transaction_type=kind
        )
        .select_related("category")
        .order_by("-created_at", "-pk")
        .first()
    )
    if latest is None or latest.category_id is None:
        return None
    if latest.category.transaction_type not in (None, kind):
        return None
    return latest.category_id


def _decision(action, **values):
    return {**dict.fromkeys(DECISION_FIELDS), "action": action, **values}


def _only_skip(batch, row):
    """Return whether a row has no decision but to skip it."""
    account = batch.cash_account
    return (
        row.date > clock.today()
        or bool(account.opening_date and row.date < account.opening_date)
        or (batch.card_id is not None and row.amount > ZERO)
    )


def _first_match(row, records, *, near):
    """Return the one record that a row is, or None when it is not clear."""
    if near:
        name = row.description.casefold().strip()
        records = [item for item in records if record_label(item).casefold().strip() == name]
    else:
        records = [item for item in records if record_date(item) == row.date]
    return records[0] if len(records) == 1 else None


def apply_suggestions(user, batch):
    """Save a first decision for each row of ``batch`` that has none and a clear answer."""
    rows = list(batch.rows.all())
    evidence = Evidence(batch, rows)
    field = "matched_movement_id" if batch.card_id is None else "matched_transaction_id"
    decisions, taken = {}, set()

    def decide(row, decision):
        for name, value in decision.items():
            setattr(row, name, value)
        row.batch = batch
        try:
            validate_decision(row)
        except ValidationError:
            # The owner decides this row and sees the reason then.
            for name, value in _decision("").items():
                setattr(row, name, value)
            return False
        decisions[row.pk] = decision
        return True

    waiting = []
    for row in rows:
        if row.action:
            continue
        if evidence.earlier(row) or _only_skip(batch, row):
            decide(row, _decision("SKIP"))
        else:
            waiting.append(row)
    # The same day first: a row some days away does not take the record of another row.
    for near in (False, True):
        for row in [item for item in waiting if not item.action]:
            free = [
                item
                for item in evidence.matches(row)
                if item.pk not in taken and item.pk not in evidence.tied
            ]
            record = _first_match(row, free, near=near)
            if record is not None and decide(row, _decision("MATCH", **{field: record.pk})):
                taken.add(record.pk)
    for row in [item for item in waiting if not item.action]:
        category_id = _remembered_category(user, row)
        if category_id is not None and not evidence.matches(row):
            decide(row, _decision("CREATE", category_id=category_id))
    if decisions:
        save_review(user, batch.pk, decisions, partial=True)


def _payable_invoices(user, today):
    """Return the invoices that a statement row can pay: confirmed mode, with an amount open."""
    invoices = attach_invoice_states(
        CardInvoice.objects.filter(user=user, amount__gt=0)
        .select_related("card__account")
        .prefetch_related("payments")
        .order_by("due_date", "pk"),
        as_of=today,
    )
    return [
        {
            "id": invoice.pk,
            "card_name": invoice.card.name,
            "month": invoice.reference_month,
            "remaining": invoice.current_state.remaining_amount,
        }
        for invoice in invoices
        if invoice.current_state.manual_settlement and invoice.current_state.remaining_amount > ZERO
    ]


def brief(batch):
    return {
        "id": batch.pk,
        "account_name": batch.source_name,
        "file_name": batch.file_name,
        "status": batch.status,
        "created_at": batch.created_at,
        "rows": batch.rows.count(),
    }


def detail(batch):
    """Return a batch with its rows, what each row can match, and what is left to decide."""
    staged = batch.status == "STAGED"
    ready = batch.status == "READY"
    stored = list(batch.rows.all())
    evidence = Evidence(batch, stored) if ready else None
    rows = []
    for row in stored:
        rows.append(
            {
                "id": row.pk,
                "number": row.number,
                "date": row.date,
                "amount": row.amount,
                "description": row.description,
                "action": row.action,
                "category_id": row.category_id,
                "matched_movement_id": row.matched_movement_id,
                "matched_transaction_id": row.matched_transaction_id,
                "invoice_id": row.invoice_id,
                "counterparty_account_id": row.counterparty_account_id,
                "only_skip": ready and _only_skip(batch, row),
                "earlier": evidence.earlier(row) if evidence else "",
                "matches": [
                    {"id": item.pk, "label": record_label(item), "date": record_date(item)}
                    for item in (evidence.matches(row) if evidence else ())
                ],
            }
        )
    account = batch.account
    return {
        **brief(batch),
        "rows": rows,
        "account_id": batch.account_id,
        "card_id": batch.card_id,
        "file_format": batch.file_format,
        "headers": batch.headers,
        "mapping": batch.mapping or (guess_mapping(batch) if staged else None),
        "sample": _rows(batch)[:SAMPLE_ROWS] if staged else [],
        "undecided": sum(1 for row in rows if not row["action"]),
        "digest": decision_digest(batch) if ready else "",
        # Confirmation needs a dated opening balance: no date is inferred.
        "needs_opening_date": bool(
            account and account.opening_balance and account.opening_date is None
        ),
        "invoices": _payable_invoices(batch.user, clock.today()) if ready and account else [],
        "reconciliation": batch.reconciliation_at_confirmation or None,
    }
