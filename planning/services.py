# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Validate category limits, reserve existing balances for goals and read the signal settings."""
from collections import defaultdict
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils.translation import gettext as _

from banking.services import MissingExchangeRate, convert
from categories.hierarchy import category_parents, descendants
from categories.models import Category
from core import clock
from queries import goals as goal_reads  # queries reads planning models
from planning.models import CategoryBudget, FinancialGoal, GoalAllocation, SignalSettings, ranges_overlap

ZERO = Decimal('0.00')
CENT = Decimal('0.01')


def validate_budget_category_change(category):
    """Reject a category edit which would invalidate existing expense limits.

    ``Category.clean`` calls it through the change-validator hook of
    ``categories.hierarchy`` (``PlanningConfig.ready`` registers it), with the
    pending parent and type, before saving. Unchanged names and new
    categories do not need to read the budget table. Two limits conflict
    when their month ranges share a month, they have the same currency and
    one category is at or below the other in the pending tree.
    """
    if not category.pk or not category.user_id:
        return
    original = Category.objects.filter(pk=category.pk, user_id=category.user_id).values('parent_category_id', 'transaction_type').first()
    if original is None or (original['parent_category_id'] == category.parent_category_id and original['transaction_type'] == category.transaction_type):
        return
    budgets = list(CategoryBudget.objects.filter(user_id=category.user_id).values('category_id', 'month', 'end_month', 'currency'))
    if category.transaction_type == 'INCOME' and any(row['category_id'] == category.pk for row in budgets):
        raise ValidationError({'transaction_type': _('This category has expense budgets. Remove those limits before classifying it as income.')})
    if original['parent_category_id'] == category.parent_category_id:
        return
    parents = category_parents(category.user)
    parents[category.pk] = category.parent_category_id
    by_currency = defaultdict(list)
    for budget in budgets:
        by_currency[budget['currency']].append(budget)
    below = {}
    for rows in by_currency.values():
        # Two limits conflict when their month ranges share a month and one
        # category is at or below the other in the pending tree.
        for index, first in enumerate(rows):
            for second in rows[index + 1:]:
                if not ranges_overlap(first['month'], first['end_month'], second['month'], second['end_month']):
                    continue
                a, b = first['category_id'], second['category_id']
                for key in (a, b):
                    if key not in below:
                        below[key] = descendants(parents, key)
                if b in below[a] or a in below[b]:
                    raise ValidationError({'parent_category': _('This move would overlap existing category budgets in the same month and currency. Review those limits first.')})


@transaction.atomic
def save_budget(budget):
    get_user_model().objects.select_for_update().get(pk=budget.user_id)
    budget.full_clean()
    budget.save()
    return budget


def goal_sources(user, as_of=None):
    """Known owned cash sources; this function never opens or creates a source.

    An adapter over ``queries.goals.goal_sources`` (package 4.1).
    """
    return goal_reads.goal_sources(user, as_of)


def _active_allocations(user, as_of=None):
    return goal_reads.active_allocations(user, as_of)


def validate_allocation(allocation, *, sources=None, allocations=None):
    if allocation.goal.is_archived:
        raise ValidationError(_('Archived goals cannot reserve a balance.'))
    sources = sources if sources is not None else goal_sources(allocation.user)
    source = sources.get(allocation.source_key)
    if source is None:
        raise ValidationError(_('This cash source is unavailable. Select an existing bank account or monetary cash pot.'))
    allocations = allocations if allocations is not None else _active_allocations(allocation.user)
    others = sum((row.amount for row in allocations if row.source_key == allocation.source_key and row.pk != allocation.pk), ZERO)
    if allocation.amount + others > max(ZERO, source['balance']):
        raise ValidationError(_('The reservation exceeds the positive balance left after other active goals. Available: %(currency)s %(amount)s.') % {
            'currency': source['currency'], 'amount': max(ZERO, source['balance'] - others).quantize(CENT),
        })


@transaction.atomic
def save_allocation(allocation, *, reserve_month=None):
    """Validate and save ``allocation``.

    ``reserve_month`` (the first day of a month) marks a "Reserve now" save
    (decision D4-02). The increase of the allocation, ``max(0, new amount -
    old amount)`` in the goal currency, is added to the reserve memo of the
    goal for that month. A memo of another month restarts at zero. Without
    an exchange rate between the source and the goal currency, the memo
    does not change: the allocation still saves, and the goal plan then
    shows the month as not reserved.
    """
    # Serialize reservations per owner so different goals cannot claim the
    # same last portion of a balance in concurrent submissions.
    get_user_model().objects.select_for_update().get(pk=allocation.user_id)
    allocation.full_clean()
    validate_allocation(allocation)
    previous = ZERO
    if reserve_month is not None and allocation.pk:
        previous = GoalAllocation.objects.filter(pk=allocation.pk, user_id=allocation.user_id).values_list(
            'amount', flat=True).first() or ZERO
    allocation.save()
    if reserve_month is not None:
        _note_reservation(allocation, reserve_month.replace(day=1), max(ZERO, allocation.amount - previous))
    return allocation


def _note_reservation(allocation, month, increase):
    goal = FinancialGoal.objects.select_for_update().get(pk=allocation.goal_id, user_id=allocation.user_id)
    if goal.reserved_month != month:
        goal.reserved_month, goal.reserved_in_month = month, ZERO
    if increase and allocation.source_currency != goal.currency:
        try:
            increase = convert(allocation.user, increase, allocation.source_currency, goal.currency,
                               as_of=clock.today()).quantize(CENT)
        except MissingExchangeRate:
            increase = ZERO
    goal.reserved_in_month += increase
    goal.save(update_fields=['reserved_month', 'reserved_in_month', 'updated_at'])
    allocation.goal.reserved_month, allocation.goal.reserved_in_month = goal.reserved_month, goal.reserved_in_month


@transaction.atomic
def create_goal(goal, allocation=None):
    """Create a target and its optional real reservation as one operation."""
    get_user_model().objects.select_for_update().get(pk=goal.user_id)
    goal.full_clean()
    goal.save()
    if allocation is not None:
        allocation.goal = goal
        save_allocation(allocation)
    return goal


@transaction.atomic
def set_goal_archived(goal, archived):
    get_user_model().objects.select_for_update().get(pk=goal.user_id)
    if not archived and goal.is_archived:
        sources = goal_sources(goal.user)
        active = _active_allocations(goal.user)
        own = list(goal.allocations.select_related('goal', 'bank_account', 'product', 'asset'))
        goal.is_archived = False
        for allocation in own:
            allocation.goal = goal
            validate_allocation(allocation, sources=sources, allocations=active + own)
    goal.is_archived = archived
    goal.save(update_fields=['is_archived', 'updated_at'])


def goal_progress(user, *, as_of=None, include_archived=False):
    """Return the backed progress of each goal: an adapter over ``queries.goals.goal_backing`` (package 4.1)."""
    as_of = as_of or clock.today()
    return goal_reads.goal_backing(user, as_of=as_of, include_archived=include_archived,
                                   sources=goal_sources(user, as_of))


def signal_settings(user):
    # Viewing signals must not write defaults or change the financial ledger.
    return SignalSettings.objects.filter(user=user).first() or SignalSettings(user=user)
