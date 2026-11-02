# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Monthly cash outlook, separating recorded cash from known commitments."""
from calendar import monthrange
from datetime import date
from decimal import Decimal

from banking.services import ConversionContext, MissingExchangeRate
from core import clock
from dashboard.services import get_ledger_snapshot
from queries.availability import get_planning_availability
from transactions.projection import last_forecast_month


ZERO = Decimal('0.00')


def monthly_outlook(user, month, *, conversion=None, covered_through=None):
    """Return the recorded and projected cash of ``month`` for the Budgets page.

    The projection reads the stored derived rows, so it needs them through
    the month end. ``covered_through`` is ``LedgerReadState.covered_through``.
    A month after ``last_forecast_month`` has no projection; ``limit`` then
    tells why: ``'window'`` after the current month plus eleven months, and
    ``'coverage'`` before it, when the stored rows end earlier.
    """
    today = clock.today()
    end = date(month.year, month.month, monthrange(month.year, month.month)[1])
    cutoff = min(today, end)
    conversion = ConversionContext(user) if conversion is None else conversion.check_user(user)
    recorded = get_planning_availability(user, cutoff, conversion=conversion)
    last_month = last_forecast_month(covered_through, today)
    supported = month.replace(day=1) <= last_month
    limit = None
    if not supported:
        limit = 'window' if month.replace(day=1) > last_forecast_month(None, today) else 'coverage'
    # An undated opening belongs only to its configured product/asset pair.
    unknown_openings = any(
        row['account'].opening_date is None and row['account'].opening_balance
        for row in recorded['account_rows']
    ) or any(
        row['asset'].opening_date is None and row['asset'].opening_balance
        and row['asset'].opening_product_id == row['product'].pk
        for row in recorded['cash_pots']
    )
    result = {'recorded': recorded, 'cutoff': cutoff, 'end': end, 'is_past': end < today,
              'supported': supported, 'limit': limit, 'last_forecast_month': last_month,
              'base_currency': conversion.base_currency, 'unknown_openings': unknown_openings}
    if not supported:
        return result
    projected = get_planning_availability(user, end, conversion=conversion)
    ledger = get_ledger_snapshot(user, end, conversion=conversion, projected=end >= today, forecast_from=cutoff)
    missing = (set(projected['missing_currencies']) | set(recorded['missing_currencies'])
               | set(ledger['missing_currencies']))
    accounts = {row['account'].pk: row for row in ledger['accounts']}
    available = sum((row['base_available'] or ZERO for row in projected['cash_pots']), ZERO)
    reserved = sum((row['base_reserved'] or ZERO for row in projected['cash_pots']), ZERO)
    unpaid = ZERO
    for row in projected['account_rows']:
        forecast = accounts[row['account'].pk]
        native = forecast['native_balance']
        # Reserve only real positive cash after obligations. An excluded account
        # still exposes debt; subtracting bills from an already-zero available
        # amount would otherwise invent a deficit backed by its reserved cash.
        reserve = min(row['reserved'], max(native, ZERO))
        row.update(balance=native, reserved=reserve, available=native - reserve)
        if not native and not reserve:
            # A zero cash result needs no rate; any nonzero bill's missing FX
            # remains visible through the ledger's obligation metadata.
            row.update(converted_balance=ZERO, converted_available=ZERO, converted_reserved=ZERO)
            unpaid += sum((item['converted_amount'] or ZERO for item in forecast['invoice_obligations']), ZERO)
            continue
        try:
            rate = conversion.convert(Decimal('1'), row['account'].currency, as_of=end)
        except MissingExchangeRate:
            missing.add(row['account'].currency)
            row.update(converted_balance=None, converted_available=None, converted_reserved=None)
        else:
            converted_balance = (native * rate).quantize(Decimal('0.01'))
            converted_reserved = (reserve * rate).quantize(Decimal('0.01'))
            # Match recorded availability's cent reconciliation instead of
            # independently rounding the difference into an artificial change.
            row.update(converted_balance=converted_balance, converted_reserved=converted_reserved,
                       converted_available=converted_balance - converted_reserved)
            available += row['converted_available']
            reserved += row['converted_reserved']
            unpaid += sum((item['converted_amount'] or ZERO for item in forecast['invoice_obligations']), ZERO)
    projected.update(available_total=available, reserved_total=reserved,
                     bank_total=sum((row['converted_balance'] or ZERO for row in projected['account_rows']), ZERO))
    # Past periods show recorded cash, not an unpaid-bill forecast. Absence of
    # that metric must not claim there were no historical invoice obligations.
    result.update(projected_available=available, projected_reserved=reserved,
                  unpaid_invoices=None if end < today else unpaid,
                  known_change=available - recorded['available_total'], complete=not missing,
                  missing_currencies=sorted(missing), projected=projected)
    return result
