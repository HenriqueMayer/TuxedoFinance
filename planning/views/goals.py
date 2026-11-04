# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Goals: the goal list, the goal detail, goal editors and reservations.

The list and the detail read the typed goal plans (``FinanceReader.goals``):
backed amount, planned contribution, projected month and status
(docs/v2/plan-area.md#goals). "Reserve now" (decision D4-25) only opens the
reservation editor with default values; the POST of that editor saves the
allocation and the reserve memo of the month (decision D4-02).
"""
from decimal import Decimal, InvalidOperation
from urllib.parse import urlencode

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST, require_safe

from core.dates import parse_month
from core.navigation import return_url
from planning.forms import FinancialGoalForm, GoalAllocationForm, GoalCreationForm
from planning.models import FinancialGoal, GoalAllocation
from planning.services import create_goal, goal_progress, save_allocation, set_goal_archived
from queries.reader import FinanceReader
from transactions.services import read_ledger_state

CENT = Decimal('0.01')


class GoalRow:
    """A ``GoalPlan`` of the list with its progress ``percent`` (0 to 100; None without a backed amount)."""

    def __init__(self, plan):
        self.plan = plan

    @property
    def percent(self):
        plan = self.plan
        if plan.backed is None:
            return None
        return min(100, max(0, int(plan.backed.amount / plan.target.amount * 100)))

    def __getattr__(self, name):
        return getattr(self.plan, name)


def _plans(user, *, include_archived):
    return {plan.goal_id: plan for plan in FinanceReader(user).goals(include_archived=include_archived).rows}


@login_required
@require_safe
def goals(request):
    query = request.GET.get('q', '').strip()[:200]
    include_archived = request.GET.get('archived') == '1'
    read_ledger_state(request.user)
    rows = [GoalRow(plan) for plan in FinanceReader(request.user).goals(include_archived=include_archived).rows]
    if query:
        rows = [row for row in rows if query.casefold() in row.name.value.casefold()]
    return render(request, 'planning/goals.html', {'section': 'goals', 'rows': rows, 'query': query,
                                                   'include_archived': include_archived})


@login_required
def goal_form(request, pk=None):
    instance = get_object_or_404(FinancialGoal, user=request.user, pk=pk) if pk else None
    form_class = FinancialGoalForm if pk else GoalCreationForm
    form = form_class(request.POST or None, user=request.user, instance=instance)
    if request.method == 'POST' and form.is_valid():
        try:
            goal = form.save() if pk else create_goal(form.save(commit=False), form.allocation)
        except ValidationError as error:
            form.add_error(None, '\n'.join(error.messages))
        else:
            messages.success(request, _('Goal saved.') if pk or form.allocation else _('Goal saved. Reserve an existing balance to record progress.'))
            return redirect(return_url(request, reverse('planning:goal_detail', args=[goal.pk])))
    return render(request, 'planning/form.html', {'form': form, 'goal_entry': True, 'goal_creation': not pk, 'section': 'goals', 'heading': _('Edit goal') if pk else _('New goal'), 'cancel_url': return_url(request, reverse('planning:goals')), 'return_url': return_url(request, '')})


@login_required
@require_safe
def goal_detail(request, pk):
    goal = get_object_or_404(FinancialGoal, user=request.user, pk=pk)
    read_ledger_state(request.user)
    progress = next(row for row in goal_progress(request.user, include_archived=True) if row['goal'].pk == goal.pk)
    plan = _plans(request.user, include_archived=True).get(goal.pk)
    return render(request, 'planning/goal_detail.html', {'section': 'goals', 'row': progress, 'goal': goal,
                                                         'plan': plan})


def _reserve_month(request, today):
    """Return the month of a Reserve now editor, or None. Only the current month is accepted."""
    values = request.POST if request.method == 'POST' else request.GET
    raw = values.get('reserve_month', '').strip()
    if not raw:
        return None
    try:
        month = parse_month(raw)
    except ValidationError:
        return None
    return month if month == today.replace(day=1) else None


def _amount(raw):
    try:
        value = Decimal(raw).quantize(CENT)
    except (InvalidOperation, TypeError, ValueError):
        return None
    return value if value.is_finite() and value > 0 else None


@login_required
def allocation_form(request, goal_pk, pk=None):
    goal = get_object_or_404(FinancialGoal, user=request.user, pk=goal_pk)
    instance = get_object_or_404(GoalAllocation, user=request.user, goal=goal, pk=pk) if pk else None
    if goal.is_archived:
        raise Http404
    reader = FinanceReader(request.user)
    reserve_month = _reserve_month(request, reader.today)
    form = GoalAllocationForm(request.POST or None, user=request.user, goal=goal, instance=instance)
    if request.method != 'POST' and reserve_month is not None:
        # Reserve now defaults (decision D4-25). Invalid query values are ignored.
        amount = _amount(request.GET.get('amount', ''))
        if amount is not None:
            form.initial['amount'] = amount
        source = request.GET.get('source', '')
        if instance is None and source in form.sources:
            form.initial['source'] = source
    if request.method == 'POST' and request.POST.get('reserve_month') and reserve_month is None:
        form.add_error(None, _('Reserve now applies to the current month only. Open Reserve now again.'))
    if request.method == 'POST' and form.is_valid():
        try:
            save_allocation(form.instance, reserve_month=reserve_month)
        except ValidationError as error:
            form.add_error(None, '\n'.join(error.messages))
        else:
            messages.success(request, _('Balance reserved for this goal.'))
            return redirect(return_url(request, reverse('planning:goal_detail', args=[goal.pk])))
    plan = _plans(request.user, include_archived=False).get(goal.pk) if reserve_month else None
    heading = _('Reserve now') if reserve_month else (_('Edit goal reservation') if pk else _('Reserve a balance'))
    return render(request, 'planning/form.html', {
        'form': form, 'reservation_entry': True, 'goal': goal, 'section': 'goals', 'heading': heading,
        'reserve_month': reserve_month, 'reserve_plan': plan,
        'cancel_url': return_url(request, reverse('planning:goal_detail', args=[goal.pk])),
        'return_url': return_url(request, ''),
    })


def reserve_now_target(user, goal, plan, reader):
    """Return ``(url, query)`` of the editor that Reserve now opens (decision D4-25).

    - Source: the goal's allocation with the largest amount (that editor);
      otherwise the planning account with the most available money (a new
      reservation from it).
    - Amount: the existing amount of that allocation plus the unreserved
      contribution of this month. The two are added only in one currency;
      otherwise the editor opens with the existing amount.
    """
    month = reader.today.replace(day=1)
    unreserved = plan.unreserved_this_month.amount if plan is not None else Decimal('0')
    query = {'reserve_month': f'{month:%Y-%m}'}
    allocations = sorted(GoalAllocation.objects.filter(user=user, goal=goal).select_related(
        'bank_account', 'asset'), key=lambda row: (-row.amount, row.pk))
    if allocations:
        allocation = allocations[0]
        amount = allocation.amount + (unreserved if allocation.source_currency == goal.currency else 0)
        query['amount'] = f'{amount:.2f}'
        return reverse('planning:allocation_update', args=[goal.pk, allocation.pk]), query
    accounts = [row for row in reader.availability(reader.today).accounts if row.planning_enabled]
    accounts.sort(key=lambda row: (-(row.available_value.amount if row.available_value else Decimal('0')),
                                   row.account_id))
    if accounts:
        account = accounts[0]
        query['source'] = f'account:{account.account_id}'
        if unreserved and account.currency == goal.currency:
            query['amount'] = f'{unreserved:.2f}'
    elif unreserved:
        query['amount'] = f'{unreserved:.2f}'
    return reverse('planning:allocation_create', args=[goal.pk]), query


@login_required
@require_safe
def goal_reserve_now(request, pk):
    """Redirect to the reservation editor with the Reserve now defaults; write nothing."""
    goal = get_object_or_404(FinancialGoal, user=request.user, pk=pk)
    if goal.is_archived:
        raise Http404
    read_ledger_state(request.user)
    reader = FinanceReader(request.user)
    plan = next((row for row in reader.goals().rows if row.goal_id == goal.pk), None)
    url, query = reserve_now_target(request.user, goal, plan, reader)
    origin = return_url(request, '')
    if origin:
        query['next'] = origin
    return redirect(f'{url}?{urlencode(query)}')


@login_required
@require_POST
def allocation_delete(request, pk):
    allocation = get_object_or_404(GoalAllocation, user=request.user, goal__user=request.user, pk=pk)
    goal_pk = allocation.goal_id
    allocation.delete()
    messages.success(request, _('Reservation released.'))
    return redirect('planning:goal_detail', pk=goal_pk)


@login_required
@require_POST
def goal_archive(request, pk):
    goal = get_object_or_404(FinancialGoal, user=request.user, pk=pk)
    try:
        set_goal_archived(goal, not goal.is_archived)
    except ValidationError as error:
        messages.error(request, '\n'.join(error.messages))
    else:
        messages.success(request, _('Goal archived and reservations released.') if goal.is_archived else _('Goal restored.'))
    return redirect('planning:goal_detail', pk=goal.pk)
