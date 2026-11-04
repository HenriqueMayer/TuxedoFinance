# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Attention items of the Plan area and the Home plan summary (docs/apps/planning.md#attention-items).

An *attention item* is a condition that needs a decision of the owner
(docs/v2/plan-area.md#terms). Each item has a *key*: its kind, a colon and
the SHA-256 digest of its evidence list. A ``SignalDecision`` with the same
key records an acknowledgement or a dismissal; changed evidence gives a new
key, so the item shows again. The kinds are:

- ``budgetoverspend``: a category limit of the month is over (paid amount
  above the limit) or forecast over (paid plus due above the limit). The key
  format and the evidence list are those of the old Alerts page (removed in
  package 4.5), so its decisions stay valid.
- ``futurecashshortage``: the projected balance of an account becomes
  negative within ``SignalSettings.forecast_days`` days
  (``FinanceReader.account_paths``).
- ``goalbehind``: the planned contribution of a goal reaches the target
  after the target date (decision D4-15).
- ``expectedawaiting``: an occurrence waits for its confirmation and its
  date is before today (decision D4-09). This kind is always on.

A *notice* is information without a condition, shown once until the owner
dismisses it with a POST of its key (decision D4-15).

These functions read only. They never save settings or decisions.
"""
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from hashlib import sha256
import json

from django.urls import reverse
from django.utils.translation import gettext as _
from django.utils.translation import ngettext

from planning.models import CategoryBudget, SignalDecision
from planning.services import signal_settings
from queries.goals import LATE

CENT = Decimal('0.01')
BUDGET_OVERSPEND = 'budgetoverspend'
FUTURE_CASH_SHORTAGE = 'futurecashshortage'
GOAL_BEHIND = 'goalbehind'
EXPECTED_AWAITING = 'expectedawaiting'
# The one-time notice about the new spending basis of category limits.
LIMITS_NOTICE_KEY = 'notice:limits-payment-basis'
# Home shows this number of open items.
HOME_ITEMS = 3


def signal_key(kind, evidence):
    """Return ``kind:sha256(evidence)``, the key rule of the old Alerts page (removed in package 4.5)."""
    digest = sha256(json.dumps(evidence, sort_keys=True, default=str).encode()).hexdigest()
    return f'{kind}:{digest}'


@dataclass(frozen=True)
class AttentionSource:
    """A link to the record or page that supports an item. ``label`` is record text or a translated label."""

    url: str
    label: str


@dataclass(frozen=True)
class AttentionItem:
    """One attention item. ``decision`` is the owner's ``SignalDecision`` or None (open)."""

    key: str
    kind: str
    title: str
    explanation: str
    sources: tuple
    decision: object = None
    partial: bool = False

    @property
    def is_open(self):
        return self.decision is None


@dataclass(frozen=True)
class AttentionNotice:
    """A one-time notice; a POST of ``key`` dismisses it."""

    key: str
    text: str


@dataclass(frozen=True)
class Attention:
    """The attention items of ``month`` on ``as_of``, in kind order, and the open notices."""

    month: date
    as_of: date
    items: tuple
    notices: tuple
    settings: object

    @property
    def open_items(self):
        return tuple(item for item in self.items if item.is_open)


@dataclass(frozen=True)
class HomeSummary:
    """The plan summary of Home (package 4.4, decision D4-18).

    ``plan`` is the ``PlanMonth`` of the current month; ``items`` are the
    first ``HOME_ITEMS`` open attention items and ``open_count`` the number
    of all open items. ``has_bank_account`` is False when the owner has no
    bank account: Home then shows one setup step instead of the amounts.
    """

    plan: object
    attention: Attention
    items: tuple
    open_count: int
    has_bank_account: bool


def _plan_url(month):
    return reverse('planning:index') + f'?month={month:%Y-%m}'


def _budget_items(user, plan):
    flagged = [row for row in plan.limits if row.over or row.forecast_over]
    if not flagged:
        return []
    updated = dict(CategoryBudget.objects.filter(user=user, pk__in=[row.budget_id for row in flagged]).values_list(
        'pk', 'updated_at'))
    items = []
    for row in flagged:
        actual = row.used.amount.quantize(CENT)
        forecast = (row.used.amount + row.due.amount).quantize(CENT)
        missing = list(row.completeness.missing_currencies)
        title = _('Recorded spending exceeds budget') if row.over else _('Forecast spending exceeds budget')
        explanation = _(
            '%(category)s: paid %(currency)s %(actual)s so far; %(forecast)s with the amounts still due this month; '
            'limit %(limit)s. Card purchases count in the month in which their invoice is due.'
        ) % {'category': row.name, 'currency': row.currency, 'actual': actual, 'forecast': forecast,
             'limit': row.limit.amount}
        items.append(AttentionItem(
            signal_key(BUDGET_OVERSPEND, [row.budget_id, updated.get(row.budget_id), actual, forecast, missing]),
            BUDGET_OVERSPEND, title, explanation,
            (AttentionSource(_plan_url(plan.month), str(row.name)),
             AttentionSource(reverse('transactions:list') + f'?category={row.category_id}', _('Transactions'))),
            partial=bool(missing),
        ))
    return items


def _shortage_items(reader, settings):
    today = reader.today
    end = today + timedelta(days=settings.forecast_days)
    paths = reader.account_paths(today, end)
    items = []
    for path in paths.accounts:
        if path.first_shortage_date is None:
            continue
        amount = path.first_shortage_amount.amount.quantize(CENT)
        start = path.points[0].balance.amount if path.points else None
        explanation = _(
            '%(account)s reaches %(currency)s %(balance)s on %(date)s. The projection uses the current balance, '
            'recorded and recurring movements, unpaid invoices and occurrences that wait for confirmation '
            'through %(end)s.'
        ) % {'account': path.account_name, 'currency': path.currency, 'balance': amount,
             'date': path.first_shortage_date, 'end': end}
        items.append(AttentionItem(
            signal_key(FUTURE_CASH_SHORTAGE, [path.account_id, start, path.first_shortage_date, amount, today,
                                              settings.forecast_days]),
            FUTURE_CASH_SHORTAGE, _('Projected bank cash shortage'), explanation,
            (AttentionSource(reverse('banking:detail', args=[path.bank_id]), str(path.account_name)),),
            partial=not paths.completeness.complete,
        ))
    return items


def _goal_items(reader):
    items = []
    for plan in reader.goals().rows:
        if plan.status != LATE or plan.is_archived:
            continue
        required = '—' if plan.required_monthly is None else plan.required_monthly.amount
        explanation = ngettext(
            '%(goal)s: with %(currency)s %(contribution)s per month, the goal is reached in %(projected)s, '
            '%(months)s month after the target month. The target date needs %(required)s per month.',
            '%(goal)s: with %(currency)s %(contribution)s per month, the goal is reached in %(projected)s, '
            '%(months)s months after the target month. The target date needs %(required)s per month.',
            plan.months_late,
        ) % {'goal': plan.name, 'currency': plan.currency, 'contribution': plan.contribution.amount,
             'projected': f'{plan.projected_month:%Y-%m}', 'months': plan.months_late, 'required': required}
        evidence = [plan.goal_id, plan.contribution.amount, plan.target_date, plan.projected_month, plan.months_late]
        items.append(AttentionItem(
            signal_key(GOAL_BEHIND, evidence), GOAL_BEHIND, _('Goal behind plan'), explanation,
            (AttentionSource(reverse('planning:goal_detail', args=[plan.goal_id]), str(plan.name)),),
        ))
    return items


def _expected_items(reader):
    items = []
    for row in reader.expected(reader.today).rows:
        if not row.awaiting:
            continue
        explanation = _(
            '%(title)s of %(date)s (%(currency)s %(amount)s) waits for its confirmation. It counts as still due '
            'until you confirm, adjust or skip it.'
        ) % {'title': row.title, 'date': row.cash_date, 'currency': row.native.currency,
             'amount': row.native.amount}
        items.append(AttentionItem(
            signal_key(EXPECTED_AWAITING, [row.key, row.cash_date, row.native.amount]),
            EXPECTED_AWAITING, _('Waiting for confirmation'), explanation,
            (AttentionSource(reverse('transactions:schedule', args=[row.transaction_id]), str(row.title)),),
        ))
    return items


def attention_items(user, reader, month, *, settings=None, plan=None):
    """Return the ``Attention`` of ``month`` for ``user``, read through ``reader``.

    ``settings`` is the owner's ``SignalSettings`` (read when None, never
    saved). ``plan`` is ``reader.plan_month(month)`` when the caller already
    has it. The items are in the kind order of the module docstring.
    """
    if reader.user.pk != user.pk:
        raise ValueError('The reader must belong to the user.')
    plan = plan or reader.plan_month(month)
    return _attention(user, reader, plan, settings or signal_settings(user), with_notices=True)


def _attention(user, reader, plan, settings, *, with_notices):
    """Return the ``Attention`` of ``plan``. Without ``with_notices``, read no notice and return none."""
    items = []
    if settings.budgetoverspend_enabled:
        items.extend(_budget_items(user, plan))
    if settings.futurecashshortage_enabled:
        items.extend(_shortage_items(reader, settings))
    if settings.goalbehind_enabled:
        items.extend(_goal_items(reader))
    items.extend(_expected_items(reader))
    keys = [item.key for item in items]
    has_limits = with_notices and (bool(plan.limits) or CategoryBudget.objects.filter(user=user).exists())
    if has_limits:
        keys.append(LIMITS_NOTICE_KEY)
    decisions = {row.key: row for row in SignalDecision.objects.filter(user=user, key__in=keys)} if keys else {}
    items = tuple(
        item if item.key not in decisions else AttentionItem(
            item.key, item.kind, item.title, item.explanation, item.sources, decisions[item.key], item.partial)
        for item in items
    )
    notices = ()
    if has_limits and LIMITS_NOTICE_KEY not in decisions:
        notices = (AttentionNotice(LIMITS_NOTICE_KEY, _(
            'Category limits now compare with monthly spending on the payment basis: card purchases count in '
            'the month in which their invoice is due. Items that you acknowledged before can show once more.')),)
    return Attention(plan.month, reader.today, items, notices, settings)


def home_summary(user, reader):
    """Return the ``HomeSummary`` of the current month.

    The plan reads the category spending only when a limit applies to the
    month, so Home without limits stays fast. Home shows no notice, so the
    summary does not read the notice state (``attention.notices`` is empty).
    Give the reader of the page: the summary then reuses its loaded records
    and availability.
    """
    if reader.user.pk != user.pk:
        raise ValueError('The reader must belong to the user.')
    plan = reader.plan_month()
    attention = _attention(user, reader, plan, signal_settings(user), with_notices=False)
    open_items = attention.open_items
    return HomeSummary(plan, attention, open_items[:HOME_ITEMS], len(open_items), bool(reader.sources.accounts))
