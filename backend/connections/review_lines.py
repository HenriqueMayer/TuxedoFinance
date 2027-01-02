"""The rows of every open bank review as a sheet: one line for each place.

The rows of a place are together, from every bank. The installments of one
purchase are a line of their own. A transfer and the payment of an invoice are
no line: the preview of ``connections.approval`` shows them.

``choose`` saves one choice for some rows, through the rules of
``ledger.statement_import``. Nothing here records money.
"""

import re
from collections import defaultdict
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import transaction
from django.http import Http404
from django.utils.translation import gettext as _

from ledger import bank_rows, category_keys, import_review, statement_import
from ledger.import_matches import Evidence, flow_of, purchase_name
from ledger.statements import ImportedRow

ZERO = Decimal("0.00")
SECTIONS = ("needs", "ready", "out")
LEFT_OUT = ("SKIP", "MATCH", "EXPECTED")
MOVES = ("TRANSFER", "PAY_INVOICE")


def _open_rows(user):
    return (
        ImportedRow.objects.filter(batch__in=bank_rows.open_batches(user))
        .select_related("batch__account__bank", "batch__card__account__bank")
        .order_by("date", "pk")
    )


def _place(name):
    """Return the name of a place without what changes in each purchase: numbers and marks."""
    words = [word for word in re.findall(r"\w+", name.casefold()) if not word.isdigit()]
    return " ".join(words) or name.casefold().strip()


def _state(row):
    return {
        "id": row.pk,
        "import_id": row.batch_id,
        "source": row.batch.source_name,
        "date": row.date,
        "amount": row.amount,
        "description": row.description,
        "installment": row.installment,
        "action": row.action,
        "category_id": row.category_id,
        "new_category": row.new_category,
        "suggested_by": row.suggested_by,
        "checked": row.checked,
    }


def _first_rows(rows):
    """Return ``{row pk: pk of the row with the first installment of the same purchase}``.

    A purchase keeps its installments together also when it is left out.
    """
    by_batch, first = defaultdict(list), {}
    for row in rows:
        if row.installments:
            by_batch[row.batch_id].append(row)
    for parts in by_batch.values():
        actions = [row.action for row in parts]
        for row in parts:
            row.action = ""
        found = Evidence(parts[0].batch, parts).joins()
        first.update({pk: made.pk for pk, made in found.items()})
        for row, action in zip(parts, actions, strict=True):
            row.action = action
    return first


def _is_apart(row, evidence):
    """Return whether a choice for the place is not for this row.

    It is recorded already, or it has no decision but to be left out.
    """
    return bool(
        row.action in ("MATCH", "EXPECTED")
        or evidence.earlier(row)
        or import_review.only_skip(row.batch, row)
    )


def sheet(user, preview):
    """Return the lines beside the ``preview`` of the approval, and the categories it can create."""
    waiting = set(preview["waiting"])
    paying = {item["row_id"] for item in preview["payments"]}
    rows = [
        row
        for row in _open_rows(user)
        if row.pk in waiting or not (row.action in MOVES or row.pk in paying)
    ]
    by_batch = defaultdict(list)
    for row in rows:
        by_batch[row.batch_id].append(row)
    evidence = {pk: Evidence(found[0].batch, found) for pk, found in by_batch.items()}
    first, groups = _first_rows(rows), defaultdict(list)
    for row in rows:
        name = purchase_name(row) if row.installments else row.description
        purchase = first.get(row.pk, row.pk) if row.installments else 0
        kind = flow_of(row.batch, row)
        refund = kind == "EXPENSE" and row.amount > ZERO
        apart = _is_apart(row, evidence[row.batch_id])
        groups[_place(name), kind, refund, purchase, apart].append(row)
    lines = []
    for (place, kind, refund, purchase, apart), found in groups.items():
        last = found[-1]
        if any(row.pk in waiting for row in found):
            section = "needs"
        elif all(row.action in LEFT_OUT for row in found):
            section = "out"
        else:
            section = "ready"
        lines.append(
            {
                "key": f"{place}|{kind}|{int(refund)}|{purchase}|{int(apart)}",
                "name": purchase_name(last) if last.installments else last.description,
                "section": section,
                "kind": kind,
                "refund": refund,
                "installments": last.installments or 1,
                "total": sum((row.amount for row in found), ZERO),
                "rows": [_state(row) for row in found],
            }
        )
    lines.sort(key=lambda line: (SECTIONS.index(line["section"]), -abs(line["total"]), line["key"]))
    return {"lines": lines, "proposed": _proposed(rows)}


def _proposed(rows):
    keys = {row.new_category: flow_of(row.batch, row) for row in rows if row.new_category}
    found = []
    for key, kind in sorted(keys.items()):
        name, parent = category_keys.names_of(key)
        found.append({"key": key, "name": name, "parent": parent, "kind": kind})
    return found


def _decision(row, choice, first):
    """Return the decision of a row for a choice of the owner."""
    decision = {**statement_import.empty_decision(), "checked": True}
    if choice["skip"]:
        return {**decision, "action": "SKIP"}
    if choice["refused"]:
        return {**decision, "checked": False, "refused": True}
    if row.pk in first:
        return {**decision, "action": "JOIN", "joined_row_id": first[row.pk]}
    if choice["new_category"]:
        return {**decision, "new_category": choice["new_category"]}
    action = "PLAN" if row.installments else "CREATE"
    return {**decision, "action": action, "category_id": choice["category_id"]}


@transaction.atomic
def choose(user, row_ids, choice):
    """Save one choice for rows of the open reviews. Return the rows as they are now."""
    if sum(value is not None for value in choice.values()) != 1:
        raise ValidationError(_("Choose one action for these entries."))
    wanted, rows = set(row_ids), {row.pk: row for row in _open_rows(user)}
    if not wanted or not wanted.issubset(rows):
        raise Http404
    if choice["checked"] is not None:
        ImportedRow.objects.filter(pk__in=wanted).update(checked=choice["checked"])
        return _states(user, wanted)
    if choice["refused"]:
        sides = [
            statement_import.other_side(rows[pk].batch, rows[pk])
            for pk in wanted
            if rows[pk].action == "TRANSFER"
        ]
        wanted |= {side.pk for side in sides if side is not None}
    first = {
        pk: made
        for pk, made in _first_rows(rows.values()).items()
        # A later installment joins a purchase only when something creates it.
        if made in wanted or rows[made].action == "PLAN" or rows[made].new_category
    }
    by_batch = defaultdict(dict)
    for pk in wanted:
        by_batch[rows[pk].batch_id][pk] = _decision(rows[pk], choice, first)
    for batch_id, decisions in by_batch.items():
        statement_import.save_review(user, batch_id, decisions, partial=True)
    if choice["refused"]:
        for batch in bank_rows.open_batches(user).filter(pk__in=by_batch):
            import_review.apply_suggestions(user, batch)
    return _states(user, wanted)


def _states(user, wanted):
    return [_state(row) for row in _open_rows(user) if row.pk in wanted]
