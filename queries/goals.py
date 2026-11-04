# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Goal backing and goal plans (docs/apps/queries.md#goal-plans).

Package 4.1 moved the backing rules here from ``planning.services``
(``goal_sources`` and ``goal_progress``). Two forms of one calculation are
available, as in ``queries.availability``:

- ``goal_sources`` and ``goal_backing`` return dicts with model instances.
  The ``planning.services`` adapters of the same names return them to the
  old goal pages and the allocation forms.
- ``goals`` returns the typed ``GoalPlans`` result through
  ``FinanceReader.goals()``. New callers use this form.

Terms:

- The *backed* amount of an allocation is the part of its declared amount
  that the positive balance of its source covers. When the allocations of
  one source declare more than the balance, each one gets a share of the
  balance in proportion to its amount (cumulative rounding to cents).
- The *remaining* amount is the target minus the backed amount, and at least
  zero.
- The *contribution* is ``FinancialGoal.monthly_contribution``: the amount
  that the owner plans to earmark every month (A3).
- The *reserve memo* (decision D4-02) is ``reserved_month`` and
  ``reserved_in_month``: the allocation increase of "Reserve now" saves in
  one month. *Reserved this month* is ``min(memo, backed)`` when
  ``reserved_month`` is the current month, and zero otherwise.
- The *first month* is the first month that still needs a contribution: the
  current month while reserved this month is less than the contribution,
  otherwise the next month.
"""
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_UP, Decimal

from django.db.models import Prefetch
from django.urls import reverse

from banking.services import MissingExchangeRate, account_balances, convert
from core import clock
from investments.services import get_monthly_cash_positions
from planning.models import FinancialGoal, GoalAllocation
from transactions import schedule

from queries.types import Completeness, Money, OwnershipError, RecordText, Result


ZERO = Decimal('0.00')
CENT = Decimal('0.01')

# GoalPlan.status values.
REACHED = 'reached'
ON_TIME = 'on_time'
LATE = 'late'
NO_PLAN = 'no_plan'
NO_DATE = 'no_date'
# A source of the goal has no exchange rate: the backed amount is unknown, so
# the plan values are None (never zero).
PARTIAL = 'partial'


def goal_sources(user, as_of=None):
    """Known owned cash sources; this function never opens or creates a source."""
    as_of = as_of or clock.today()
    result = {}
    for row in account_balances(user, as_of=as_of):
        account = row['account']
        key = f'account:{account.pk}'
        result[key] = {'key': key, 'account': account, 'product': None, 'asset': None,
                       'label': str(account), 'currency': account.currency, 'balance': row['balance'],
                       'url': reverse('banking:detail', args=[account.bank_id]) + f'#account-row-{account.pk}'}
    for row in get_monthly_cash_positions(user, as_of=as_of):
        product, asset = row['product'], row['asset']
        key = f'pot:{product.pk}:{asset.pk}'
        result[key] = {'key': key, 'account': None, 'product': product, 'asset': asset,
                       'label': f'{product} · {asset}', 'currency': asset.currency, 'balance': row['balance'],
                       'url': reverse('investments:position_detail', args=[product.pk, asset.pk])}
    return result


def active_allocations(user, as_of=None):
    """Return the allocations of the active goals of ``user``, created on or before ``as_of`` when it is given."""
    rows = GoalAllocation.objects.filter(user=user, goal__user=user, goal__is_archived=False).select_related(
        'goal', 'bank_account__bank', 'product__bank', 'asset')
    if as_of is not None:
        rows = rows.filter(created_at__date__lte=as_of)
    return list(rows)


def goal_backing(user, *, as_of=None, include_archived=False, sources=None):
    """Return one dict for each goal with its backed progress, in the goal order.

    The dict keys are those of the old ``planning.services.goal_progress``:
    ``goal``, ``progress`` (backed amount in the goal currency), ``declared``,
    ``allocations`` (``allocation``, ``backed``, ``shortfall``, ``source``),
    ``missing_currencies``, ``has_shortfall``, ``complete``, ``percent`` and
    ``remaining``. ``sources`` is the result of ``goal_sources`` for
    ``as_of``; the function reads it when it is None.
    """
    as_of = as_of or clock.today()
    sources = goal_sources(user, as_of) if sources is None else sources
    active = active_allocations(user, as_of)
    by_source = defaultdict(list)
    for allocation in active:
        by_source[allocation.source_key].append(allocation)
    backing = {}
    for key, allocations in by_source.items():
        declared = sum((item.amount for item in allocations), ZERO)
        available = min(declared, max(ZERO, sources.get(key, {}).get('balance', ZERO)))
        # Cumulative rounding apportions cents without over-claiming the source.
        cumulative = allocated = ZERO
        for item in sorted(allocations, key=lambda item: item.pk):
            cumulative += item.amount
            upto = (available * cumulative / declared).quantize(CENT)
            backing[item.pk] = upto - allocated
            allocated = upto
    # Both declared and backed amounts must use the same historical boundary.
    # A later reservation is not evidence of an earlier planning decision.
    historical_allocations = GoalAllocation.objects.filter(
        user=user, created_at__date__lte=as_of,
    ).select_related('bank_account__bank', 'product__bank', 'asset')
    goals = FinancialGoal.objects.filter(user=user, created_at__date__lte=as_of).prefetch_related(
        Prefetch('allocations', queryset=historical_allocations),
    )
    if not include_archived:
        goals = goals.filter(is_archived=False)
    result = []
    rates = {}
    for goal in goals:
        row = {'goal': goal, 'progress': ZERO, 'declared': ZERO, 'allocations': [], 'missing_currencies': set(), 'has_shortfall': False}
        for allocation in goal.allocations.all():
            backed = backing.get(allocation.pk, ZERO)
            detail = {'allocation': allocation, 'backed': backed, 'shortfall': allocation.amount - backed,
                      'source': sources.get(allocation.source_key)}
            row['allocations'].append(detail)
            row['has_shortfall'] |= detail['shortfall'] > ZERO and not goal.is_archived
            pair = (allocation.source_currency, goal.currency)
            if pair not in rates:
                try:
                    rates[pair] = convert(user, Decimal('1'), *pair, as_of=as_of)
                except MissingExchangeRate:
                    rates[pair] = None
            if rates[pair] is None:
                row['missing_currencies'].add(pair[0])
            else:
                row['declared'] += allocation.amount * rates[pair]
                row['progress'] += backed * rates[pair]
        row['progress'] = row['progress'].quantize(CENT)
        row['declared'] = row['declared'].quantize(CENT)
        row['complete'] = not row['missing_currencies']
        row['missing_currencies'] = sorted(row['missing_currencies'])
        row['percent'] = min(100, max(0, int(row['progress'] / goal.target_amount * 100)))
        row['remaining'] = max(ZERO, goal.target_amount - row['progress'])
        result.append(row)
    return result


@dataclass(frozen=True, slots=True)
class GoalSource(Result):
    """One allocation of a goal.

    ``account_id`` is set for a bank account; ``product_id`` and ``asset_id``
    for a cash pot. ``declared`` is the allocation amount and ``backed`` the
    part that the source balance covers, both in the source currency.
    """

    allocation_id: int
    source_key: str
    account_id: int | None
    product_id: int | None
    asset_id: int | None
    label: RecordText
    declared: Money
    backed: Money
    shortfall: Money


@dataclass(frozen=True, slots=True)
class GoalPlan(Result):
    """The plan of one goal (docs/v2/plan-area.md#calculation-rules, rule 4).

    Amounts are in the goal currency. ``months_until_target`` counts the
    months from ``first_month`` to the target month, both included.
    ``required_monthly`` is ``remaining / months_until_target`` rounded up to
    the cent. ``months_needed`` is ``remaining / contribution`` rounded up,
    and ``projected_month`` is ``first_month + months_needed - 1``.
    ``months_late`` counts the months from the target month to the projected
    month (zero when the goal is on time). A value that cannot be calculated
    is None. ``status`` is one of ``reached``, ``on_time``, ``late``,
    ``no_plan`` (no contribution), ``no_date`` (a contribution, but no target
    date) and ``partial`` (a source without an exchange rate).
    """

    goal_id: int
    name: RecordText
    currency: str
    is_archived: bool
    target: Money
    target_date: date | None
    backed: Money | None
    declared: Money | None
    remaining: Money | None
    contribution: Money | None
    reserved_this_month: Money
    first_month: date
    months_until_target: int | None
    required_monthly: Money | None
    months_needed: int | None
    projected_month: date | None
    status: str
    months_late: int | None
    has_shortfall: bool
    sources: tuple
    completeness: Completeness

    @property
    def unreserved_this_month(self):
        """Return the planned contribution of this month that is not reserved yet, limited to ``remaining``.

        Zero without a contribution, for a reached goal and for a partial result.
        """
        if self.contribution is None or self.remaining is None or self.is_archived:
            return Money.zero(self.currency)
        value = min(max(ZERO, self.contribution.amount - self.reserved_this_month.amount), self.remaining.amount)
        return Money(value, self.currency)


@dataclass(frozen=True, slots=True)
class GoalPlans(Result):
    """The goal plans of the owner on ``as_of``, in the goal order."""

    as_of: date
    month: date
    rows: tuple
    completeness: Completeness


def _months_between(first, last):
    """Return the number of months from ``first`` to ``last``, both included (zero when ``last`` is earlier)."""
    return max(0, schedule.month_index(last) - schedule.month_index(first) + 1)


def _ceil_div(value, divisor):
    quotient = (value / divisor).to_integral_value(rounding=ROUND_UP)
    return int(quotient)


def goal_plan(row, today):
    """Return the ``GoalPlan`` of one ``goal_backing`` row on ``today``."""
    goal = row['goal']
    currency = goal.currency
    month = today.replace(day=1)
    complete = row['complete']
    backed = row['progress'] if complete else None
    contribution = goal.monthly_contribution
    reserved = ZERO
    if complete and goal.reserved_month == month and not goal.is_archived:
        reserved = min(goal.reserved_in_month, backed)
    if contribution is not None and reserved >= contribution:
        first_month = schedule.month_at(schedule.month_index(month) + 1)
    else:
        first_month = month
    remaining = None if backed is None else max(ZERO, goal.target_amount - backed)
    target_month = goal.target_date.replace(day=1) if goal.target_date else None
    months_until = None if target_month is None else _months_between(first_month, target_month)
    required = months_needed = projected = months_late = None
    if remaining is not None and months_until:
        required = (remaining / months_until).quantize(CENT, rounding=ROUND_UP)
    if remaining is None:
        status = PARTIAL
    elif not remaining:
        status = REACHED
        months_needed = 0
    elif contribution is None:
        status = NO_PLAN
    else:
        months_needed = _ceil_div(remaining, contribution)
        projected = schedule.month_at(schedule.month_index(first_month) + months_needed - 1)
        if target_month is None:
            status = NO_DATE
        else:
            months_late = max(0, schedule.month_index(projected) - schedule.month_index(target_month))
            status = LATE if months_late else ON_TIME
    sources = []
    for detail in row['allocations']:
        allocation = detail['allocation']
        source_currency = allocation.source_currency
        sources.append(GoalSource(
            allocation.pk, allocation.source_key, allocation.bank_account_id, allocation.product_id,
            allocation.asset_id, RecordText(allocation.source_label),
            Money(allocation.amount, source_currency), Money(detail['backed'], source_currency),
            Money(detail['shortfall'], source_currency),
        ))
    return GoalPlan(
        goal.pk, RecordText(goal.name), currency, goal.is_archived, Money(goal.target_amount, currency), goal.target_date,
        None if backed is None else Money(backed, currency),
        Money(row['declared'], currency) if complete else None,
        None if remaining is None else Money(remaining, currency),
        None if contribution is None else Money(contribution, currency),
        Money(reserved, currency), first_month, months_until,
        None if required is None else Money(required, currency),
        months_needed, projected, status, months_late, row['has_shortfall'], tuple(sources),
        Completeness(row['missing_currencies']),
    )


def goals(reader, *, include_archived=False):
    """Return the ``GoalPlans`` of the reader's owner on the reader's today.

    Each allocation must belong to the owner and refer to an owned source;
    another owner's row raises ``OwnershipError``.
    """
    user, today = reader.user, reader.today
    # The balances of goal_sources, from the availability that the reader
    # keeps: one read of the balances for the request.
    found = reader.availability(today)
    balances = {f'account:{row.account_id}': {'balance': row.balance.amount} for row in found.accounts}
    balances.update({f'pot:{row.product_id}:{row.asset_id}': {'balance': row.balance.amount} for row in found.cash_pots})
    rows = goal_backing(user, as_of=today, include_archived=include_archived, sources=balances)
    plans = []
    for row in rows:
        if row['goal'].user_id != user.pk:
            raise OwnershipError()
        for detail in row['allocations']:
            allocation = detail['allocation']
            if allocation.user_id != user.pk:
                raise OwnershipError()
            if allocation.bank_account_id and allocation.bank_account.user_id != user.pk:
                raise OwnershipError()
            if allocation.product_id and (allocation.product.user_id != user.pk or allocation.asset.user_id != user.pk):
                raise OwnershipError()
        plans.append(goal_plan(row, today))
    completeness = Completeness().merge(*(plan.completeness for plan in plans))
    return GoalPlans(today, today.replace(day=1), tuple(plans), completeness)
