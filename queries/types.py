# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Value types of the read layer (docs/apps/queries.md#types).

The results of ``queries`` contain only ids, codes, dates and the values of
this module. They never contain model instances, so reading a result never
runs a database query.

This module imports only the standard library and ``core.currencies``.
"""
from dataclasses import dataclass, fields
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal
from enum import Enum, StrEnum

from core.currencies import CURRENCIES


ZERO = Decimal('0.00')
# A period holds at most this number of months (100 years).
MAX_PERIOD_MONTHS = 1200


class Basis(StrEnum):
    """The month that receives an amount.

    - ``PAYMENT``: the month of the cash payment. A credit-card item counts in
      the month of the due date of its statement (A8). Other items count in
      the month of their cash date.
    - ``STATEMENT``: the reference month. A credit-card item counts in its
      statement month. Other items count in their event month.
    """

    PAYMENT = 'payment'
    STATEMENT = 'statement'


class Breakdown(StrEnum):
    """The rows of a spending or income read."""

    CATEGORY = 'category'
    INSTRUMENT = 'instrument'
    RECURRENCE = 'recurrence'


class OwnershipError(ValueError):
    """A record links to a record of another owner, or a caller asked for an id that is not owned.

    The message is constant. It contains no id, title or amount.
    """

    MESSAGE = 'A financial record refers to a record of another owner.'

    def __init__(self):
        super().__init__(self.MESSAGE)


def _is_month(value):
    return type(value) is date and value.day == 1


@dataclass(frozen=True, slots=True)
class Money:
    """An exact amount in one currency.

    ``amount`` is the exact Decimal of the computation. The read layer never
    quantizes it: a converted value can have many decimal places, and a value
    converted through an inverse rate can have a positive exponent, for
    example ``Decimal('4E+2')``. ``rounded()`` rounds for display only.

    The ``==`` operator compares the value, so ``1.0`` equals ``1.00``.
    Exact tests compare ``(str(amount), currency)``.
    """

    amount: Decimal
    currency: str

    def __post_init__(self):
        # Floats, integers and strings are refused, so no value is converted silently.
        if type(self.amount) is not Decimal:
            raise TypeError('A Money amount must be a Decimal.')
        if not self.amount.is_finite():
            raise ValueError('A Money amount must be finite.')
        if type(self.currency) is not str or self.currency not in CURRENCIES:
            raise ValueError('A Money currency must be a supported currency code.')

    @classmethod
    def zero(cls, currency):
        """Return ``Decimal('0.00')`` in ``currency``: the start value of every sum."""
        return cls(ZERO, currency)

    def _check(self, other):
        if not isinstance(other, Money):
            return False
        if other.currency != self.currency:
            raise ValueError('Money values in different currencies cannot be combined.')
        return True

    def __add__(self, other):
        if not self._check(other):
            return NotImplemented
        return Money(self.amount + other.amount, self.currency)

    def __sub__(self, other):
        if not self._check(other):
            return NotImplemented
        return Money(self.amount - other.amount, self.currency)

    def __neg__(self):
        return Money(-self.amount, self.currency)

    def rounded(self, places=2):
        """Return the amount rounded half up to ``places`` decimal places, for display."""
        return Money(self.amount.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP), self.currency)

    def to_json(self):
        # str() keeps the exponent: Decimal(str(d)).as_tuple() == d.as_tuple().
        # format(d, 'f') would change 4E+2 to 400 and 0E-10 to 0.0000000000.
        return {'amount': str(self.amount), 'currency': self.currency}

    @classmethod
    def from_json(cls, data):
        """Return the Money of a ``to_json()`` value."""
        if type(data) is not dict or set(data) != {'amount', 'currency'}:
            raise ValueError('Money JSON has exactly the keys amount and currency.')
        if type(data['amount']) is not str:
            raise TypeError('A Money JSON amount must be a string.')
        return cls(Decimal(data['amount']), data['currency'])


@dataclass(frozen=True, slots=True)
class RecordText:
    """Text that comes from a record, such as a category, bank or card name.

    R2 marks this text as untrusted: a user typed it. Templates render it
    with autoescape, because ``str()`` gives a plain string, not safe HTML.
    ``to_json()`` keeps the text in its own object, so the assistant (5.3)
    can tell record text from text of the application.
    """

    value: str

    def __post_init__(self):
        if type(self.value) is not str:
            raise TypeError('RecordText holds a string.')

    def __str__(self):
        return self.value

    def to_json(self):
        return {'record_text': self.value}


@dataclass(frozen=True, slots=True)
class Period:
    """The months of a read, in addition order.

    Each month is the first day of a month. The months are unique, and there
    are 1 to ``MAX_PERIOD_MONTHS`` of them. The order is the order in which a
    read adds the months: converted values can have many digits, and the
    Decimal context rounds each sum, so another order can change the last
    digit (docs/apps/dashboard.md#occurrence-readers).
    """

    months: tuple

    def __post_init__(self):
        if isinstance(self.months, (str, bytes, date)):
            raise TypeError('Period months must be a sequence of dates.')
        months = tuple(self.months)
        if not months:
            raise ValueError('A period has at least one month.')
        if len(months) > MAX_PERIOD_MONTHS:
            raise ValueError('A period has at most %d months.' % MAX_PERIOD_MONTHS)
        if not all(_is_month(month) for month in months):
            raise ValueError('Each month of a period is the first day of a month.')
        if len(set(months)) != len(months):
            raise ValueError('The months of a period are unique.')
        object.__setattr__(self, 'months', months)

    @classmethod
    def month(cls, year, month):
        """Return the period of one month."""
        return cls((date(year, month, 1),))

    @classmethod
    def window(cls, first, count):
        """Return ``count`` months from ``first`` in ascending order (dashboard ``_window``)."""
        if not _is_month(first):
            raise ValueError('The first month of a window is the first day of a month.')
        index = first.year * 12 + first.month - 1
        return cls(tuple(_month_at(index + step) for step in range(count)))

    @classmethod
    def trailing(cls, last, count):
        """Return ``count`` months that end at ``last``, in descending order from ``last``.

        This is the order of the rolling-year reads of the dashboard:
        ``[add_months(today, -step) for step in range(count)]``.
        """
        if not _is_month(last):
            raise ValueError('The last month of a trailing period is the first day of a month.')
        index = last.year * 12 + last.month - 1
        return cls(tuple(_month_at(index - step) for step in range(count)))

    @property
    def first(self):
        return min(self.months)

    @property
    def last(self):
        return max(self.months)

    def to_json(self):
        return {'months': [month.isoformat() for month in self.months]}


def _month_at(index):
    year, month = divmod(index, 12)
    # date() refuses a month before year 1 or after year 9999.
    return date(year, month + 1, 1)


def _sorted_unique(values, check, message):
    if isinstance(values, (str, bytes)):
        raise TypeError(message)
    values = tuple(sorted(set(values)))
    if not all(check(value) for value in values):
        raise TypeError(message)
    return values


@dataclass(frozen=True, slots=True)
class Completeness:
    """The evidence that a result lacks.

    - ``missing_currencies``: currency codes without an exchange rate. The
      amounts that need them are None, never zero.
    - ``unknown_opening_accounts``: ids of accounts with a nonzero opening
      balance and no opening date.
    - ``partial_months``: first days of months after the end of stored
      projections (``transactions.projection.projection_horizon``).

    Each field is a sorted tuple without repeated values.
    """

    missing_currencies: tuple = ()
    unknown_opening_accounts: tuple = ()
    partial_months: tuple = ()

    def __post_init__(self):
        object.__setattr__(self, 'missing_currencies', _sorted_unique(
            self.missing_currencies, lambda value: type(value) is str, 'Missing currencies are currency codes.'))
        object.__setattr__(self, 'unknown_opening_accounts', _sorted_unique(
            self.unknown_opening_accounts, lambda value: type(value) is int, 'Unknown opening accounts are ids.'))
        object.__setattr__(self, 'partial_months', _sorted_unique(
            self.partial_months, _is_month, 'Partial months are first days of months.'))

    @property
    def complete(self):
        """Return whether no evidence is missing."""
        return not (self.missing_currencies or self.unknown_opening_accounts or self.partial_months)

    def merge(self, *others):
        """Return the union of this value and ``others``."""
        values = (self, *others)
        return Completeness(
            [code for value in values for code in value.missing_currencies],
            [pk for value in values for pk in value.unknown_opening_accounts],
            [month for value in values for month in value.partial_months],
        )

    def to_json(self):
        return {
            'missing_currencies': list(self.missing_currencies),
            'unknown_opening_accounts': list(self.unknown_opening_accounts),
            'partial_months': [month.isoformat() for month in self.partial_months],
            'complete': self.complete,
        }


_OWN_JSON = (Money, RecordText, Period, Completeness)


def to_json_value(value):
    """Return the JSON value of one result field.

    A Decimal becomes its ``str()``, a date its ISO text, an enumeration its
    value and a tuple or list a list. A value of another type raises
    ``TypeError``, so a model instance or a float can never reach the output.
    """
    if value is None or type(value) in (bool, int, str):
        return value
    if isinstance(value, (Result, *_OWN_JSON)):
        return value.to_json()
    if isinstance(value, Enum):
        return to_json_value(value.value)
    if type(value) is Decimal:
        return str(value)
    if type(value) is date:
        return value.isoformat()
    if isinstance(value, (tuple, list)):
        return [to_json_value(item) for item in value]
    if isinstance(value, datetime):
        raise TypeError('Results contain dates, not datetimes.')
    raise TypeError(f'A result cannot contain a {type(value).__name__} value.')


# Field metadata: to_json() leaves out the field when its value equals its
# default. New fields of existing results use it, so the JSON of a result
# without the new data does not change (R4: AccountBalance.expected and
# CommitmentRow.status).
JSON_OMIT_DEFAULT = {'json_omit_default': True}


class Result:
    """Mixin of the result dataclasses: ``to_json()`` in field order.

    A field with ``JSON_OMIT_DEFAULT`` metadata is left out when its value
    equals its default.
    """

    __slots__ = ()

    def to_json(self):
        data = {}
        for field in fields(self):
            value = getattr(self, field.name)
            if field.metadata.get('json_omit_default') and value == field.default:
                continue
            data[field.name] = to_json_value(value)
        return data
