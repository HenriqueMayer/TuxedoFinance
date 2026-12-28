"""The range of the values that a request can send.

SQLite keeps a decimal as a floating-point number with 15 exact digits, and a
Python date ends in the year 9999. A value inside these limits can be stored,
added to others and moved by some years on every screen. A request schema uses
these types; the rules of each value stay in the models.
"""

import datetime as dt
from decimal import Decimal
from typing import Annotated

from pydantic import Field

MAX_AMOUNT = Decimal("999999999999.99")
#: A quantity or a unit price has eight decimal places.
MAX_QUANTITY = Decimal("9999999999")
FIRST_DAY = dt.date(1900, 1, 1)
LAST_DAY = dt.date(2199, 12, 31)
#: The largest identifier of a record in SQLite.
MAX_ID = 2**63 - 1

RecordId = Annotated[int, Field(ge=1, le=MAX_ID)]
Amount = Annotated[Decimal, Field(ge=-MAX_AMOUNT, le=MAX_AMOUNT)]
Quantity = Annotated[Decimal, Field(ge=-MAX_QUANTITY, le=MAX_QUANTITY)]
Day = Annotated[dt.date, Field(ge=FIRST_DAY, le=LAST_DAY)]


def record_number(text):
    """Return ``text`` as the number of a record, or None when it cannot be one."""
    if not (text.isascii() and text.isdecimal() and len(text) <= 19):
        return None
    number = int(text)
    return number if number <= MAX_ID else None
