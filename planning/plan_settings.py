# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Plan settings: spending targets, category limits and goal contributions (R5).

A *plan row* is a ``SpendingTarget`` or a ``CategoryBudget``. It applies
from its first month to its ``end_month``; an empty ``end_month`` repeats it
(A2). The *key* of a row is the owner for a spending target (one target in
any currency, decision D4-04), and ``(owner, category, currency)`` for a
category limit. The rows of one key never overlap, so at most one applies
to a month (``effective_target``, ``effective_limits``).

A change at month M has a *scope* (decision D4-03):

- ``'forward'`` ("From this month on"): the row that applies at M ends at
  M - 1, and later rows of the key are deleted. A new open row starts at M.
  When the applying row starts at M, it gets the new amount instead. An
  amount of None removes the value from M on.
- ``'month'`` ("Only this month"): the row that applies at M splits into
  ``[start, M - 1]``, ``[M, M]`` with the new amount and ``[M + 1, old end]``
  with the old amount. An amount of None leaves a gap at M.

These functions write plan settings only. They never write transactions,
movements or allocations (invariant 11). Each write locks the owner row, as
the other planning writes do, and validates each saved row with
``full_clean``.
"""
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Literal

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q
from django.utils.translation import gettext as _

from accounts.models import UserPreference
from core.currencies import DEFAULT_CURRENCY
from planning.models import CategoryBudget, FinancialGoal, SpendingTarget
from transactions import schedule

Scope = Literal['forward', 'month']
FORWARD = 'forward'
MONTH = 'month'
SCOPES = (FORWARD, MONTH)


@dataclass(frozen=True)
class LimitChange:
    """One category limit of an Edit plan save: the new amount, or None to remove it."""

    category: object
    currency: str
    amount: Decimal | None


def _month(value):
    return value.replace(day=1)


def _shift(month, months):
    return schedule.month_at(schedule.month_index(month) + months)


def _lock(user):
    get_user_model().objects.select_for_update().get(pk=user.pk)


def _check_scope(scope):
    if scope not in SCOPES:
        raise ValueError('scope must be "forward" or "month".')


def effective_target(user, month):
    """Return the ``SpendingTarget`` that applies to ``month``, or None."""
    return SpendingTarget.objects.effective(user, _month(month)).first()


def effective_limits(user, month):
    """Return the ``CategoryBudget`` rows that apply to ``month``, with their categories."""
    return list(CategoryBudget.objects.effective(user, _month(month)).select_related('category'))


class _Rows:
    """The changes of one key: its rows, its first-month field and its new values."""

    def __init__(self, queryset, start, new_row, values):
        # new_row(start, end, amount) returns an unsaved row of the key with
        # the new values; values() returns those values as a dict.
        self.queryset, self.start, self.new_row, self.values = queryset, start, new_row, values

    def start_of(self, row):
        return getattr(row, self.start)

    def same(self, row, amount):
        return row.amount == amount and all(getattr(row, name) == value for name, value in self.values().items())

    def update(self, row, amount, end):
        row.amount, row.end_month = amount, end
        for name, value in self.values().items():
            setattr(row, name, value)
        return self.save(row)

    def tail(self, row, start):
        """Return an unsaved copy of ``row`` from ``start`` to its end, with its old values."""
        values = {field.name: getattr(row, field.name) for field in row._meta.concrete_fields
                  if field.name not in ('id', 'created_at', 'updated_at')}
        values[self.start] = start
        return type(row)(**values)

    def save(self, row):
        row.full_clean()
        row.save()
        return row


def _apply(rows, month, amount, scope):
    """Apply one change of ``amount`` at ``month`` to one key. Return True when a row changed."""
    start = rows.start
    current = rows.queryset.filter(**{f'{start}__lte': month}).filter(
        Q(end_month__isnull=True) | Q(end_month__gte=month)).first()
    later = rows.queryset.filter(**{f'{start}__gt': month})
    previous, following = _shift(month, -1), _shift(month, 1)
    if scope == FORWARD:
        has_later = later.exists()
        if current is None and amount is None and not has_later:
            return False
        if current is not None and current.end_month is None and not has_later and rows.same(current, amount):
            return False
        if has_later:
            later.delete()
        if current is not None and rows.start_of(current) == month:
            if amount is None:
                current.delete()
            else:
                rows.update(current, amount, None)
            return True
        if current is not None:
            current.end_month = previous
            rows.save(current)
        if amount is not None:
            rows.save(rows.new_row(month, None, amount))
        return True
    # scope == MONTH
    if current is None:
        if amount is None:
            return False
        # A month without a row gets a row of one month; later rows stay.
        rows.save(rows.new_row(month, month, amount))
        return True
    if rows.same(current, amount):
        return False
    tail = None
    if current.end_month is None or current.end_month > month:
        tail = rows.tail(current, following)
    if rows.start_of(current) == month:
        if amount is None:
            current.delete()
        else:
            rows.update(current, amount, month)
    else:
        current.end_month = previous
        rows.save(current)
        if amount is not None:
            rows.save(rows.new_row(month, month, amount))
    if tail is not None:
        rows.save(tail)
    return True


def _base_currency(user):
    stored = UserPreference.objects.filter(user=user).values_list('base_currency', flat=True).first()
    return stored or DEFAULT_CURRENCY


def _set_target(user, month, amount, currency, scope):
    currency = currency or _base_currency(user)
    rows = _Rows(SpendingTarget.objects.filter(user=user), 'start_month',
                 lambda start, end, value: SpendingTarget(
                     user=user, start_month=start, end_month=end, currency=currency, amount=value),
                 lambda: {'currency': currency})
    return _apply(rows, month, amount, scope)


def _set_limit(user, category, currency, month, amount, scope):
    if category.user_id != user.pk:
        raise ValidationError({'category': _('Select a category that belongs to you.')})
    rows = _Rows(CategoryBudget.objects.filter(user=user, category=category, currency=currency), 'month',
                 lambda start, end, value: CategoryBudget(
                     user=user, category=category, currency=currency, month=start, end_month=end, amount=value),
                 dict)
    return _apply(rows, month, amount, scope)


@transaction.atomic
def set_spending_target(user, month, amount, *, currency=None, scope=FORWARD):
    """Set the spending target of ``month`` with ``scope``; None removes it. Return True when a row changed.

    ``currency`` defaults to the owner's base currency (decision D4-04).
    """
    _check_scope(scope)
    _lock(user)
    return _set_target(user, _month(month), amount, currency, scope)


@transaction.atomic
def set_category_limit(user, category, currency, month, amount, *, scope=FORWARD):
    """Set the limit of ``category`` in ``currency`` at ``month`` with ``scope``; None removes it.

    Return True when a row changed. A limit that overlaps a limit of an
    ancestor or a descendant in the same currency raises ``ValidationError``.
    """
    _check_scope(scope)
    _lock(user)
    return _set_limit(user, category, currency, _month(month), amount, scope)


def _set_contribution(goal, amount):
    if goal.monthly_contribution == amount:
        return False
    goal.monthly_contribution = amount
    goal.full_clean()
    goal.save(update_fields=['monthly_contribution', 'updated_at'])
    return True


@transaction.atomic
def set_goal_contribution(goal, amount):
    """Set the planned monthly contribution of ``goal`` (A3); None removes it. Return True when it changed.

    A contribution has no scope (decision D4-19) and never moves money.
    """
    _lock(goal.user)
    return _set_contribution(goal, amount)


@transaction.atomic
def save_month_plan(user, month, *, target, target_scope, limits: Sequence[LimitChange], limit_scope,
                    contributions: Mapping[int, Decimal | None], target_currency=None):
    """Save one Edit plan form for ``month`` as one atomic write.

    - ``target``: the spending target amount, or None to remove it, with
      ``target_scope`` and ``target_currency`` (the base currency by default).
    - ``limits``: ``LimitChange`` rows with ``limit_scope``.
    - ``contributions``: ``{goal id: amount or None}`` for active goals of
      ``user``. Another id raises ``ValidationError``.

    A ``ValidationError`` of any row rolls back the whole save.
    """
    _check_scope(target_scope)
    _check_scope(limit_scope)
    _lock(user)
    month = _month(month)
    _set_target(user, month, target, target_currency, target_scope)
    for change in limits:
        _set_limit(user, change.category, change.currency, month, change.amount, limit_scope)
    if contributions:
        goals = {goal.pk: goal for goal in FinancialGoal.objects.filter(
            user=user, is_archived=False, pk__in=list(contributions))}
        for goal_id, amount in contributions.items():
            goal = goals.get(goal_id)
            if goal is None:
                raise ValidationError(_('Select an active goal that belongs to you.'))
            _set_contribution(goal, amount)
