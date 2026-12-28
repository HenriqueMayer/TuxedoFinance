"""The sheet: the months ahead as a table, with changes that the owner tries.

It has one row for each source of the reading that the first screen uses
(``planning.ahead``) and one column for each month, so both give the same
amounts. A card without a purchase has a row too: its invoice can be typed.
The row ``saving`` follows the saving rule and the income of the sheet.

``changes`` is the simulation, as a saved sheet stores it::

    {"cells": {row_key: {"YYYY-MM": "123.45"}},
     "manual": [{"id": "a1", "label": "Bonus", "section": "income", "amount": "1000.00"}]}

A changed cell replaces the recorded value in the sheet only. A manual row
has its amount in each month. Nothing here writes a financial record.
"""

from decimal import Decimal

from django.core.exceptions import ValidationError
from django.utils.translation import gettext as _

from planning import ahead
from planning.ahead import EXPENSE, INCOME, ZERO
from planning.models import SavedSheet

CENTS = Decimal("0.01")
INVESTMENTS, SAVING = "investments", "saving"
#: The order of the rows. The income comes before the saving, which can be a part of it.
SECTIONS = (INCOME, INVESTMENTS, SAVING, EXPENSE)
MAX_MANUAL = 40
MAX_AMOUNT = Decimal("999999999999.99")


def _row(key, label, section, live, default=None):
    return {
        "key": key,
        "label": label,
        "section": section,
        "manual": key.startswith("manual:"),
        "live": live,
        "default": default,
        "cells": [],
    }


def clean_changes(changes):
    """Return ``changes`` in the stored shape, or raise for a value out of range."""
    cells = {}
    for key, months in (changes.get("cells") or {}).items():
        for month, amount in months.items():
            amount = Decimal(amount)
            if not ZERO <= amount <= MAX_AMOUNT:
                raise ValidationError({"changes": _("Enter zero or a positive amount.")})
            cells.setdefault(str(key)[:100], {})[month] = f"{amount.quantize(CENTS)}"
    manual = []
    for row in changes.get("manual") or []:
        label = row["label"].strip()[:80]
        amount = row.get("amount")
        if not label:
            raise ValidationError({"changes": _("Enter a name.")})
        if amount is not None and not ZERO <= Decimal(amount) <= MAX_AMOUNT:
            raise ValidationError({"changes": _("Enter zero or a positive amount.")})
        manual.append(
            {
                "id": row["id"],
                "label": label,
                "section": row["section"],
                "amount": None if amount is None else f"{Decimal(amount).quantize(CENTS)}",
            }
        )
    if len(manual) > MAX_MANUAL:
        raise ValidationError({"changes": _("A simulation has at most 40 added rows.")})
    return {"cells": cells, "manual": manual}


def compose(user, today, months=6, changes=None):
    """Return the sheet of the ``months`` months that start with the month of ``today``."""
    changes = clean_changes(changes or {})
    reading = ahead.read(user, today, months)
    columns = reading.months

    rows = [
        _row(source.key, source.label, source.section, source.amounts) for source in reading.sources
    ]
    if any(reading.returned.values()):
        rows.append(_row("investments", "", INVESTMENTS, reading.returned))
    rows.append(_row(SAVING, "", SAVING, {}))
    for manual in changes["manual"]:
        default = Decimal(manual["amount"]) if manual["amount"] else None
        rows.append(
            _row(f"manual:{manual['id']}", manual["label"], manual["section"], {}, default=default)
        )
    rows.sort(key=lambda row: SECTIONS.index(row["section"]))

    summary = []
    balance = live_balance = reading.start
    for month in columns:
        values = dict.fromkeys(SECTIONS, ZERO)
        lives = dict.fromkeys(SECTIONS, ZERO)
        for row in rows:
            section = row["section"]
            live = row["live"].get(month, ZERO)
            value = live if row["default"] is None else row["default"]
            if section == SAVING:
                # The rows of the income come first, so its total is known here.
                live = reading.saved(month, lives[INCOME])
                value = reading.saved(month, values[INCOME])
            text = changes["cells"].get(row["key"], {}).get(month.strftime("%Y-%m"))
            if text is not None:
                value = Decimal(text)
            values[section] += value
            lives[section] += live
            row["cells"].append(
                {"month": month, "live": live, "value": value, "changed": text is not None}
            )
        result = values[INCOME] - values[SAVING] - values[EXPENSE]
        balance += result + values[INVESTMENTS]
        live_balance += lives[INCOME] - lives[SAVING] - lives[EXPENSE] + lives[INVESTMENTS]
        summary.append(
            {
                "month": month,
                "income": values[INCOME],
                "saved": values[SAVING],
                "expenses": values[EXPENSE],
                "result": result,
                "balance": balance,
                "live_balance": live_balance,
            }
        )
    for row in rows:
        del row["live"], row["default"]
    return {
        "today": today,
        "opening_balance": reading.opening,
        "earlier": reading.earlier,
        "start": reading.start,
        "rows": rows,
        "totals": summary,
    }


def _name(user, name, *, except_pk=None):
    name = name.strip()
    if not name:
        raise ValidationError({"name": _("Enter a name.")})
    taken = SavedSheet.objects.filter(user=user, name__iexact=name).exclude(pk=except_pk)
    if taken.exists():
        raise ValidationError({"name": _("A simulation with this name already exists.")})
    return name


def save_sheet(user, *, name, months, changes, sheet=None):
    """Create a saved sheet, or replace the name and the changes of ``sheet``."""
    sheet = sheet or SavedSheet(user=user)
    sheet.name = _name(user, name, except_pk=sheet.pk)
    sheet.months = months
    sheet.changes = clean_changes(changes)
    sheet.full_clean()
    sheet.save()
    return sheet
