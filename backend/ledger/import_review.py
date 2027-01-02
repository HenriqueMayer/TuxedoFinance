"""What the owner sees while reviewing a staged statement, and the first decisions.

``ledger.statement_import`` holds the rules: staging, the validation of a
decision, the confirmation and the undo. This module adds the reads of the
API and two helpers that save typing:

- ``guess_mapping`` proposes the columns of a CSV file from its header names
  and its first rows. The owner confirms or changes them.
- ``apply_suggestions`` gives a first decision to each row that has none. A
  row of an earlier import is skipped, and so is a row that can only be
  skipped and the payment of an invoice on its card. A debit of an account with
  the open value of an invoice pays it. A row that equals one record of the same day is matched to it, and
  on a near day only when the names agree. A row whose description was
  recorded before is created with the category of that entry, if no record
  could be that row. A row of a connection without such an entry takes the category
  that the bank gives, or the one of a short rule (``ledger.category_keys``). A month that a repeating entry expects is chosen when the
  names are similar, or for the same amount some days away. The installments of
  one purchase meet in one record. Any other row waits for the owner.

A suggestion is a saved decision like any other: the owner sees it and can
change it before the confirmation. Nothing here creates a financial record.
"""

from dataclasses import asdict
from datetime import datetime
from decimal import Decimal

from django.core.exceptions import ValidationError

from banking.models import CardInvoice
from banking.settlements import attach_invoice_states
from config import clock
from ledger import category_keys
from ledger.categories import Category
from ledger.import_matches import NEAR_DAYS, Evidence, alike, flow_of
from ledger.installments import read_installment
from ledger.models import Transaction
from ledger.statement_import import (
    decision_digest,
    empty_decision,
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
# How banks name the payment of an invoice on the card, and what is not one.
PAYMENT_WORDS = ("pagamento", "pagamentos", "pagto", "pgto", "payment")
INVOICE_WORDS = ("fatura", "invoice")
# A payment comes near the due date. An invoice can be paid when it closes, or late.
PAYMENT_DAYS = 31
REFUND_WORDS = ("estorn", "devolu", "refund", "reembols", "cancel")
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


def _remembered_category(user, batch, row):
    """Return the category of the latest entry recorded with the description of ``row``."""
    kind = flow_of(batch, row)
    installment = read_installment(row.description) if row.installments else None
    name = installment[0] if installment else row.description
    latest = (
        Transaction.objects.filter(user=user, title__iexact=name[:150], transaction_type=kind)
        .select_related("category")
        .order_by("-created_at", "-pk")
        .first()
    )
    if latest is None or latest.category_id is None:
        return None
    if latest.category.transaction_type not in (None, kind):
        return None
    return latest.category_id


def _suggested_category(user, batch, row, categories):
    """Return ``(category id, origin)``: of the owner, of the bank, of a rule, or ``(None, "")``."""
    category_id = _remembered_category(user, batch, row)
    if category_id is not None:
        return category_id, "OWNER"
    # A file keeps the review without a guess: only a row of a connection has one.
    if batch.file_format != "BANK":
        return None, ""
    key = row.bank_category or category_keys.by_name(row.description)
    found = category_keys.find(categories, key, flow_of(batch, row))
    if found is None:
        return None, ""
    return found.pk, "BANK" if row.bank_category else "RULE"


def _propose(batch, row, categories):
    """Keep the category that the bank gives and the owner does not have. Nothing is created."""
    if batch.file_format != "BANK":
        return
    key = row.bank_category or category_keys.by_name(row.description)
    if category_keys.is_missing(categories, key, flow_of(batch, row)):
        row.new_category = key
        row.save(update_fields=["new_category"])


def _decision(action, **values):
    return {**empty_decision(), "action": action, **values}


def only_skip(batch, row):
    """Return whether a row has no decision but to skip it."""
    account = batch.cash_account
    return row.date > clock.today() or bool(
        account.opening_date and row.date < account.opening_date
    )


def _is_payment(batch, row):
    """Return whether a credit of a card reads like the payment of its invoice.

    The payment is recorded from the account. Any other credit is a refund.
    """
    words = _plain(row.description).split()
    return (
        batch.card_id is not None
        and row.amount > ZERO
        and (
            row.bank_category == category_keys.CARD_PAYMENT
            or any(word in PAYMENT_WORDS for word in words)
        )
        and not any(word.startswith(REFUND_WORDS) for word in words)
    )


def _one(items):
    """Return the only item, or None when it is not clear."""
    return items[0] if len(items) == 1 else None


def _same_day(row, matches):
    if row.installments:
        # Equal purchases are equal: any of them is right, once.
        named = [item for item in matches if alike(item.label, row.description)]
        return named[0] if named else _one(matches)
    return _one([item for item in matches if item.date == row.date])


def _near_day(row, matches):
    name = row.description.casefold().strip()
    return _one([item for item in matches if item.label.casefold().strip() == name])


def _expected(row, months):
    named = [item for item in months if alike(item.label, row.description)]
    if named:
        return _one(named)
    return _one(
        [
            item
            for item in months
            if item.amount == abs(row.amount) and abs((item.date - row.date).days) <= NEAR_DAYS
        ]
    )


def _paid_invoice(row, invoices):
    """Return the invoice that a debit of an account pays: the same value, near its due date."""
    words = _plain(row.description).split()
    said = row.bank_category == category_keys.CARD_PAYMENT
    if row.amount > ZERO or not (
        said or any(word in PAYMENT_WORDS + INVOICE_WORDS for word in words)
    ):
        return None
    return _one(
        [
            invoice
            for invoice in invoices
            if invoice["remaining"] == -row.amount
            and abs((invoice["due_date"] - row.date).days) <= PAYMENT_DAYS
        ]
    )


def apply_suggestions(user, batch):
    """Save a first decision for each row of ``batch`` that has none and a clear answer."""
    rows = list(batch.rows.all())
    evidence = Evidence(batch, rows)
    on_card = batch.card_id is not None
    decisions = {}

    def decide(row, decision):
        for name, value in decision.items():
            setattr(row, name, value)
        row.batch = batch
        try:
            validate_decision(row)
        except ValidationError:
            # The owner decides this row and sees the reason then.
            for name, value in empty_decision().items():
                setattr(row, name, value)
            return
        decisions[row.pk] = decision

    def free(row):
        return [
            item
            for item in evidence.matches(row)
            if (
                item.key not in evidence.tied_months if item.month else item.id not in evidence.tied
            )
            and (item.month, item.id) not in chosen
        ]

    def match(row, item):
        if item is None:
            return
        chosen.add((item.month, item.id))
        if on_card:
            values = {"matched_transaction_id": item.id, "matched_month": item.month}
        else:
            values = {"matched_movement_id": item.id}
        decide(row, _decision("MATCH", **values))

    def clear(row):
        """Return whether no record could be this row."""
        amount = abs(row.amount)
        return not evidence.matches(row) and not any(
            # An expected month with almost this amount: the owner says which one it is.
            abs(item.amount - amount) * 10 <= amount
            for item in evidence.expected(row)
        )

    def new(row):
        first = first_rows.get(row.pk)
        if first is not None:
            decide(row, _decision("JOIN", joined_row_id=first.pk))
            return
        category_id, origin = _suggested_category(user, batch, row, categories)
        if category_id is not None and clear(row):
            action = "PLAN" if row.installments else "CREATE"
            decide(row, _decision(action, category_id=category_id, suggested_by=origin))
        elif category_id is None and clear(row):
            _propose(batch, row, categories)

    def expect(row, item):
        if item is not None:
            decide(
                row,
                _decision("EXPECTED", matched_transaction_id=item.id, matched_month=item.month),
            )

    def pay(row):
        invoice = None if row.refused else _paid_invoice(row, invoices)
        if invoice is not None:
            invoices.remove(invoice)
            decide(row, _decision("PAY_INVOICE", invoice_id=invoice["id"]))

    invoices = [] if on_card else _payable_invoices(user, clock.today())
    chosen, waiting = set(), []
    for row in rows:
        if row.action or row.new_category:
            continue
        if (
            evidence.earlier(row)
            or only_skip(batch, row)
            or (_is_payment(batch, row) and not row.refused)
        ):
            decide(row, _decision("SKIP"))
        else:
            waiting.append(row)
    # The clearest first: a row some days away does not take the record of another row.
    for step in (
        lambda row: match(row, _same_day(row, free(row))),
        pay,
        lambda row: expect(row, _expected(row, evidence.expected(row))),
        lambda row: match(row, None if row.installments else _near_day(row, free(row))),
    ):
        for row in waiting:
            if not row.action:
                step(row)
    first_rows = evidence.joins()
    categories = list(Category.objects.filter(user=user))
    for row in waiting:
        if not row.action:
            new(row)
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
            "due_date": invoice.due_date,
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
    first_rows = evidence.joins() if evidence else {}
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
                "suggested_by": row.suggested_by,
                "matched_movement_id": row.matched_movement_id,
                "matched_transaction_id": row.matched_transaction_id,
                "matched_month": row.matched_month,
                "joined_row_id": row.joined_row_id,
                "invoice_id": row.invoice_id,
                "counterparty_account_id": row.counterparty_account_id,
                "only_skip": ready and only_skip(batch, row),
                "earlier": evidence.earlier(row) if evidence else "",
                "matches": [asdict(item) for item in (evidence.matches(row) if evidence else ())],
                "expected": [asdict(item) for item in (evidence.expected(row) if evidence else ())],
                "installment": row.installment,
                "installments": row.installments,
                "bill_month": row.bill_month,
                "joins": first_rows[row.pk].pk if row.pk in first_rows else None,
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
