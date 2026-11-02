# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Financial calendar dates.

The financial time zone is ``settings.TIME_ZONE``, which ``TUXEDO_TIME_ZONE``
sets (docs/operations.md#financial-calendar). Product code gets today's date
and the calendar date of an aware datetime from this module. A time zone that
is activated with ``django.utils.timezone.activate()`` or ``override()`` does
not change these dates, and the time zone of the host does not change them.
Stored datetimes stay in UTC.

``tests/tooling/test_financial_clock.py`` makes sure that other product modules
do not read the date from another clock.
"""
from django.utils import timezone


def today():
    """Return the current date in the financial time zone."""
    # Get localdate through the module at call time, without a value. Then
    # tests that patch django.utils.timezone.localdate or django.utils.timezone.now
    # also control this date.
    return timezone.localdate(timezone=timezone.get_default_timezone())


def local_date(value):
    """Return the date of the aware datetime ``value`` in the financial time zone.

    A naive datetime raises ``ValueError``. A patched ``localdate`` does not
    change the result: the date of a given instant does not depend on today.
    """
    return timezone.localtime(value, timezone.get_default_timezone()).date()
