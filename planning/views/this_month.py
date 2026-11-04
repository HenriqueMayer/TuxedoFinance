# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""This month: the plan of one month (docs/v2/plan-area.md#this-month).

The page reads only. A GET reads the ledger state once (``read_ledger_state``)
and then uses one ``FinanceReader``; it never synchronizes, saves settings or
stores a capture. The month comes from ``?month=YYYY-MM`` (decision D4-21):
a past month shows paid amounts against the plan without Left to spend; a
future month shows a projected Left to spend. Forward navigation stops at the
last month that the stored rows cover (``last_forecast_month``), as on Home.
"""
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.shortcuts import render
from django.urls import reverse
from django.utils.translation import gettext as _
from django.views.decorators.http import require_safe

from core.dates import parse_month
from planning.attention import attention_items
from queries.reader import FinanceReader
from transactions import schedule
from transactions.projection import last_forecast_month
from transactions.services import read_ledger_state

# The phone shows this number of Still due rows before the disclosure.
FIRST_DUE_ITEMS = 3


def shift_month(month, months):
    """Return the first day of the month ``months`` months after ``month``."""
    return schedule.month_at(schedule.month_index(month) + months)


def selected_month(request, today, last_month):
    """Return ``(month, notice)`` for ``?month=``; an invalid or unavailable month gives the current month."""
    current = today.replace(day=1)
    raw = request.GET.get('month', '').strip()
    if not raw:
        return current, ''
    try:
        month = parse_month(raw)
    except ValidationError:
        return current, _('The month in the address is not valid. This month is shown instead.')
    if month > last_month:
        return current, _('Projections are available through %(month)s. This month is shown instead.') % {
            'month': last_month.strftime('%Y-%m')}
    return month, ''


def month_navigation(month, today, last_month):
    """Return the period-navigation values of ``month``."""
    previous = shift_month(month, -1)
    following = shift_month(month, 1)
    return {
        'previous_month': previous if previous.year >= 1901 else None,
        'next_month': following if following <= last_month else None,
        'is_current_month': month == today.replace(day=1),
        'last_month': last_month,
    }


def goal_rows(plan, goal_plans):
    """Return the active goals that have a contribution this month, with their plan values."""
    contributions = {row.goal_id: row for row in plan.contributions}
    rows = []
    for goal in goal_plans.rows:
        if goal.is_archived or goal.contribution is None:
            continue
        rows.append({'goal': goal, 'contribution': contributions.get(goal.goal_id)})
    return rows


@login_required
@require_safe
def this_month(request):
    user = request.user
    ledger = read_ledger_state(user)
    reader = FinanceReader(user)
    today = reader.today
    last_month = last_forecast_month(ledger.covered_through, today)
    month, notice = selected_month(request, today, last_month)
    current = today.replace(day=1)
    context = {'section': 'this_month', 'month': month, 'today': today, 'month_notice': notice,
               'month_state': 'current' if month == current else ('past' if month < current else 'future'),
               'edit_url': reverse('planning:edit') + f'?month={month:%Y-%m}',
               **month_navigation(month, today, last_month)}
    availability = reader.availability(today)
    context['has_bank_account'] = bool(availability.accounts)
    if not context['has_bank_account']:
        return render(request, 'planning/this_month.html', context)
    plan = reader.plan_month(month)
    attention = attention_items(user, reader, month, plan=plan)
    goal_plans = reader.goals()
    context.update({
        'plan': plan,
        'attention': attention,
        'open_items': attention.open_items,
        'reviewed_items': tuple(item for item in attention.items if not item.is_open),
        'due_first': plan.due_items[:FIRST_DUE_ITEMS],
        'due_more': plan.due_items[FIRST_DUE_ITEMS:],
        'goal_rows': goal_rows(plan, goal_plans),
        'has_goals': any(not goal.is_archived for goal in goal_plans.rows),
        'base_currency': reader.base_currency,
        'missing_currencies': plan.completeness.missing_currencies,
    })
    return render(request, 'planning/this_month.html', context)
