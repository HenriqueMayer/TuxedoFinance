"""How a bank writes an installment, and the statement month that its row is in.

This module is pure: it reads no model, setting or clock.
"""

import re
from collections import Counter

from ledger import schedule

MAX_INSTALLMENTS = 48
_NUMBERS = r"(\d{1,2})\s*(?:/|de)\s*(\d{1,2})"
# "Parcela 3/10", "PARC 03/10", "(Parcela 3 de 10)": the word allows it anywhere.
_WITH_WORD = re.compile(
    r"[\s\-–(]*\bparc(?:ela)?s?\b[.:]?\s*" + _NUMBERS + r"(?!\d)\)?", flags=re.I
)
# "3/10" alone is an installment only at the end.
_AT_THE_END = re.compile(r"[\s\-–(]+(\d{1,2})/(\d{1,2})\)?\s*$")


def read_installment(description):
    """Return ``(name, number, count)`` of the row of an installment, or None."""
    for pattern in (_WITH_WORD, _AT_THE_END):
        found = pattern.search(description)
        if not found:
            continue
        number, count = int(found[1]), int(found[2])
        if 1 <= number <= count and 2 <= count <= MAX_INSTALLMENTS:
            name = " ".join(
                (description[: found.start()] + " " + description[found.end() :]).split()
            )
            return name or description, number, count
    return None


def bill_months(rows, statement_month):
    """Return the statement month of each ``(date, installment number)`` pair, in order.

    Some banks date the row of an installment on the day when it is billed, and
    others keep the day of the purchase. The other rows of the bill tell which:
    an installment older than them has the day of the purchase, when counting
    its months from there arrives at the month of the bill.
    """
    own = [statement_month(day) for day, _number in rows]
    single = Counter(month for month, (_day, number) in zip(own, rows, strict=True) if not number)
    if not single:
        return own
    bill = max(single, key=lambda month: (single[month], month))
    result = []
    for month, (_day, number) in zip(own, rows, strict=True):
        if number and number > 1 and month < min(single):
            arrives = schedule.month_index(month) + number - 1
            if abs(arrives - schedule.month_index(bill)) <= 1:
                month = bill
        result.append(month)
    return result
