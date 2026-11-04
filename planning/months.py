# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Baseline earmarks and month rows of Next months (docs/apps/planning.md#next-months).

The baseline of Next months is the cash engine result of the live sources,
plus the planned goal contributions as earmarks (decision D4-07). This module
has two pure parts:

- ``plan_reserves`` turns the goal plans into one aggregated ``once`` reserve
  adjustment per month, in the format of ``calculate_cash_flow``;
- ``month_rows`` joins an engine result, its ``account_checks`` and an
  optional baseline result into the rows that the templates show.

Nothing here reads or writes the database. The caller gives the goal plans
and the currency conversion.
"""
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from django.utils.translation import gettext as _

from transactions import schedule


ZERO = Decimal('0.00')
CENT = Decimal('0.01')
# Reserve identifiers of the baseline. User what-if rows use random hex
# identifiers, so this prefix keeps the two kinds of rows apart.
PLAN_RESERVE_PREFIX = 'plan-goals-'


@dataclass(frozen=True)
class PlanReserves:
    """The baseline earmarks of a plan period.

    ``entries`` are reserve adjustments for ``calculate_cash_flow`` (one per
    month with a positive amount). ``by_month`` maps each ``YYYY-MM`` of the
    period to the earmark that the month adds. ``missing`` holds the goal
    currencies without an exchange rate; their contributions are left out,
    so the earmarks are partial.
    """

    entries: tuple
    by_month: dict
    missing: tuple


def _months_after(first, last):
    return schedule.month_index(last) - schedule.month_index(first)


def plan_reserves(goal_plans, start, months, *, currency, cutoff, convert=None):
    """Return the ``PlanReserves`` of ``months`` plan months from ``start``.

    The rule is the one of ``queries.plan`` for future months (D4-07 and the
    4.1 fix D-fix-1). For a plan month ``n`` months after the current month,
    each active goal with a contribution earmarks
    ``min(unreserved_this_month + n * contribution, remaining)`` in total. A
    month adds the increase of that total. The current month adds the
    unreserved part of its contribution.

    ``convert(amount, currency)`` returns ``amount`` in the plan ``currency``,
    or None when no rate exists. Without ``convert`` only goals in the plan
    currency count. The entry of the first month is dated on the day after
    ``cutoff`` when the month contains ``cutoff``; the other entries are
    dated on the first day of their month.
    """
    current = goal_plans.month
    keys = [schedule.month_at(schedule.month_index(start) + index) for index in range(months)]
    totals = {month.strftime('%Y-%m'): ZERO for month in keys}
    missing = set()
    for plan in goal_plans.rows:
        if plan.is_archived or plan.contribution is None or plan.remaining is None:
            continue
        now = plan.unreserved_this_month.amount
        step = plan.contribution.amount
        remaining = plan.remaining.amount
        # The plan period starts without these earmarks: its first month
        # earmarks the whole total up to that month.
        previous = ZERO
        for month in keys:
            gap = _months_after(current, month)
            if gap < 0:
                continue
            cumulative = min(now + step * gap, remaining)
            added = cumulative - previous
            previous = cumulative
            if added <= ZERO:
                continue
            if plan.currency != currency:
                value = convert(added, plan.currency) if convert else None
                if value is None:
                    missing.add(plan.currency)
                    continue
                added = value
            totals[month.strftime('%Y-%m')] += added.quantize(CENT)
    entries = []
    for month in keys:
        key = month.strftime('%Y-%m')
        amount = totals[key]
        if amount <= ZERO:
            continue
        day = max(month, cutoff + timedelta(days=1))
        entries.append({
            'id': PLAN_RESERVE_PREFIX + key,
            'label': _('Planned goal contributions'),
            'amount': format(amount, 'f'),
            'date': day.isoformat(),
            'recurrence': 'once',
        })
    return PlanReserves(tuple(entries), totals, tuple(sorted(missing)))


def split_reserves(reserves):
    """Return ``(baseline entries, what-if entries)`` of saved reserve adjustments."""
    reserves = reserves if isinstance(reserves, list) else []
    plan = [row for row in reserves if isinstance(row, dict) and str(row.get('id', '')).startswith(PLAN_RESERVE_PREFIX)]
    return plan, [row for row in reserves if row not in plan]


@dataclass(frozen=True)
class MonthRow:
    """One month of Next months, in the plan currency.

    ``money_in`` is the income plus the other inflows; ``money_out`` is the
    monthly spending, the extra expenses and the other outflows, so
    ``closing = opening + money_in - money_out``. ``earmarks`` and
    ``available`` are sums over the accounts of ``checks`` (D4-06).
    ``change`` is the net flow of the month minus the net flow of the
    baseline month, and ``available_change`` the difference of the available
    money; both are None without a baseline. ``shortages`` holds the
    ``AccountCheck`` rows with a first shortage.
    """

    key: str
    month: date
    opening: Decimal
    money_in: Decimal
    money_out: Decimal
    closing: Decimal
    earmarks: Decimal
    available: Decimal
    baseline_available: Decimal | None
    change: Decimal | None
    available_change: Decimal | None
    daily_complete: bool
    complete: bool
    shortages: tuple
    checks: tuple
    engine: dict

    @property
    def attention(self):
        return bool(self.shortages or self.available < ZERO or self.engine.get('obligation_gap')
                    or self.engine.get('reserve_shortfall'))


def _net(row):
    return (row['income'] + row['other_inflow']
            - row['consumption'] - row['extra_expenses'] - row['other_outflow'])


def month_rows(result, checks, baseline=None, baseline_checks=None):
    """Return a tuple of ``MonthRow`` for an engine ``result`` and its ``account_checks``."""
    before = {row['month']: row for row in baseline['months']} if baseline else {}
    rows = []
    for row in result['months']:
        accounts = checks.get(row['month'], ())
        earmarks = sum((item.earmark for item in accounts if item.earmark is not None), ZERO)
        available = sum((item.available for item in accounts if item.available is not None), ZERO)
        old = before.get(row['month'])
        old_available = None
        if old is not None:
            old_accounts = (baseline_checks or {}).get(row['month'], ())
            old_available = sum((item.available for item in old_accounts if item.available is not None), ZERO)
        rows.append(MonthRow(
            key=row['month'],
            month=row['month_start'],
            opening=row['opening'],
            money_in=row['income'] + row['other_inflow'],
            money_out=row['consumption'] + row['extra_expenses'] + row['other_outflow'],
            closing=row['closing'],
            earmarks=earmarks,
            available=available,
            baseline_available=old_available,
            change=None if old is None else _net(row) - _net(old),
            available_change=None if old is None else available - old_available,
            daily_complete=bool(row['daily_complete']) and all(item.daily_complete for item in accounts),
            complete=row['complete'] and all(item.complete for item in accounts),
            shortages=tuple(item for item in accounts if item.first_shortage_date is not None),
            checks=accounts,
            engine=row,
        ))
    return tuple(rows)
