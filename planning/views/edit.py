# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Edit plan: the spending target, category limits and goal contributions of one month.

One native form posts the three parts (docs/v2/plan-area.md#edit-plan). The
target and the limits have a scope each (decisions D4-03 and D4-19); goal
contributions have no scope (A3). Save writes plan settings only. It never
writes transactions, movements or allocations (invariant 11).

Only changed values are written. A forward-scope write of an unchanged
target would delete the later target rows (``planning.plan_settings``), so a
save that changes only a limit must not touch the target.
"""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.db import transaction
from django.http import QueryDict
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import formats
from django.utils.translation import gettext as _
from django.views.decorators.http import require_http_methods

from core.dates import parse_month
from core.navigation import return_url
from planning.forms import ContributionFormSet, EditPlanForm, LimitFormSet
from planning.models import FinancialGoal
from planning.plan_settings import effective_limits, effective_target, set_category_limit, set_goal_contribution, \
    set_spending_target
from queries.reader import FinanceReader
from transactions.services import read_ledger_state

LIMITS_PREFIX = 'limits'
CONTRIBUTIONS_PREFIX = 'contributions'


def plan_url(month):
    return reverse('planning:index') + f'?month={month:%Y-%m}'


def _month(request, today):
    """Return the month of the form: the POST month, else ``?month=``, else the current month; None when invalid."""
    raw = request.POST.get('month', '') if request.method == 'POST' else request.GET.get('month', '')
    if not raw.strip():
        return None if request.method == 'POST' else today.replace(day=1)
    try:
        return parse_month(raw.strip())
    except ValidationError:
        return None if request.method == 'POST' else today.replace(day=1)


def _with_new_limit_row(data):
    """Return a copy of ``data`` with one more limit row (the native "Add a limit" action)."""
    data = data.copy() if isinstance(data, QueryDict) else QueryDict(mutable=True)
    key = f'{LIMITS_PREFIX}-TOTAL_FORMS'
    try:
        total = int(data.get(key, 0))
    except ValueError:
        total = 0
    data[key] = str(min(LimitFormSet.max_num, max(0, total) + 1))
    return data


def _save(user, month, form, limits, contributions, target):
    """Write the changed values of the three parts in one transaction."""
    data = form.cleaned_data
    amount, currency = data['target_amount'], data['target_currency']
    target_changed = (amount is None) != (target is None) or (
        target is not None and (target.amount != amount or target.currency != currency))
    with transaction.atomic():
        if target_changed:
            set_spending_target(user, month, amount, currency=currency, scope=data['target_scope'])
        for category, limit_currency, limit in limits.changes:
            set_category_limit(user, category, limit_currency, month, limit, scope=data['limit_scope'])
        goals = contributions.goals
        for goal_id, value in contributions.contributions.items():
            goal = goals[goal_id]
            if goal.monthly_contribution != value:
                set_goal_contribution(goal, value)


@login_required
@require_http_methods(['GET', 'HEAD', 'POST'])
def edit_plan(request):
    user = request.user
    read_ledger_state(user)
    reader = FinanceReader(user)
    base_currency = reader.base_currency
    month = _month(request, reader.today)
    posted = request.method == 'POST'
    data = request.POST if posted else None
    invalid_month = posted and month is None
    if invalid_month:
        # A tampered or missing month cannot select the rows to change.
        form = EditPlanForm(data, base_currency=base_currency)
        form.is_valid()
        month = reader.today.replace(day=1)
        target, limits, goals = None, [], []
    else:
        target = effective_target(user, month)
        limits = sorted(effective_limits(user, month), key=lambda row: (row.category.name.casefold(), row.currency))
        goals = list(FinancialGoal.objects.filter(user=user, is_archived=False))
        form = None
    if posted and 'add_limit' in request.POST:
        data = _with_new_limit_row(request.POST)
    initial = {'month': f'{month:%Y-%m}', 'target_currency': target.currency if target else base_currency,
               'target_amount': target.amount if target else None}
    form = form or EditPlanForm(data, initial=initial, base_currency=base_currency)
    def limit_formset(values):
        return LimitFormSet(
            values, prefix=LIMITS_PREFIX, user=user, base_currency=base_currency,
            initial=[{'category': row.category, 'currency': row.currency, 'amount': row.amount} for row in limits])

    limit_forms = limit_formset(data)
    limits_stale = posted and not invalid_month and limit_forms.stale
    if limits_stale:
        # The limits changed after the page was rendered. The posted rows
        # cannot be matched, so show the current limits and save nothing.
        limit_forms = limit_formset(None)
    contribution_forms = ContributionFormSet(
        data, prefix=CONTRIBUTIONS_PREFIX, goals=goals,
        initial=[{'goal': goal.pk, 'amount': goal.monthly_contribution} for goal in goals])
    status = 200
    if posted and 'add_limit' not in request.POST:
        valid = form.is_valid() & limit_forms.is_valid() & contribution_forms.is_valid()
        if valid and not invalid_month and not limits_stale:
            try:
                _save(user, month, form, limit_forms, contribution_forms, target)
            except ValidationError as error:
                form.add_error(None, error.messages)
            else:
                messages.success(request, _('Plan saved for %(month)s. No transactions, movements or reservations '
                                            'changed.') % {'month': formats.date_format(month, 'YEAR_MONTH_FORMAT')})
                return redirect(return_url(request, plan_url(month)))
        status = 400 if invalid_month else 200
    return render(request, 'planning/edit.html', {
        'section': 'this_month', 'month': month, 'form': form, 'limit_forms': limit_forms,
        'contribution_forms': contribution_forms, 'target': target, 'base_currency': base_currency,
        # "Add another limit" and a refused stale save render a pristine
        # form with values that are not saved: keep the departure warning
        # (AGENTS.md). An invalid save follows the other entry forms.
        'unsaved': posted and ('add_limit' in request.POST or limits_stale), 'limits_stale': limits_stale,
        'cancel_url': return_url(request, plan_url(month)), 'return_url': return_url(request, ''),
    }, status=status)
