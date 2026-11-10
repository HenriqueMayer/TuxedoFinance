# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The yield calculator of the Plan area (docs/apps/planning.md#calculators).

It reads no financial records except the goal of ``?goal=`` and writes nothing.
``?goal=<pk>`` fills the inputs from a goal plan.
"""
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.shortcuts import get_object_or_404, render
from django.views.decorators.http import require_http_methods

from core import clock
from planning.models import FinancialGoal
from queries.reader import FinanceReader
from sandbox.forms import YieldSimulationForm
from sandbox.planning import simulate_yield

MAX_GOAL_ID = 9223372036854775807


def _goal_initial(request, raw):
    """Return the yield inputs and the plan of an owned goal (``?goal=<pk>``)."""
    if not raw.isascii() or not raw.isdecimal() or len(raw) > 19 or not 0 < int(raw) <= MAX_GOAL_ID:
        return {}, None
    goal = get_object_or_404(FinancialGoal, pk=int(raw), user=request.user)
    plan = next((row for row in FinanceReader(request.user).goals(include_archived=True).rows
                 if row.goal_id == goal.pk), None)
    if plan is None:
        return {}, None
    contribution = plan.contribution or plan.required_monthly
    initial = {
        'currency': goal.currency,
        'initial_balance': format(plan.backed.amount, 'f') if plan.backed is not None else '0.00',
        'contribution': format(contribution.amount, 'f') if contribution is not None else '0.00',
        'months': plan.months_until_target or 12,
        'start_month': clock.today().strftime('%Y-%m'),
    }
    return initial, plan


def yield_result(form):
    if not form.is_valid():
        return None
    data = form.cleaned_data
    try:
        return simulate_yield(initial=data['initial_balance'], start_month=data['start_month'], months=data['months'],
                              rate=data['rate'], rate_period=data['rate_period'], contribution=data['contribution'],
                              withdrawal=data['withdrawal'], overrides=data['overrides'])
    except ValidationError as error:
        form.add_error(None, error)
        return None


@login_required
@require_http_methods(['GET', 'HEAD', 'POST'])
def yield_(request):
    posted = request.method == 'POST'
    plan = None
    if posted:
        data = request.POST
        form = YieldSimulationForm(data=data)
        result = yield_result(form)
    else:
        initial, plan = _goal_initial(request, request.GET.get('goal', '').strip())
        data = initial or None
        form = YieldSimulationForm(initial=initial)
        result = None
    action = request.POST.get('action', 'calculate') if posted else ''
    try:
        count = min(max(int((data or {}).get('months', 12)), 1), 120)
    except (TypeError, ValueError):
        count = 12
    rows = [{'index': index, 'number': index + 1,
             'contribution': request.POST.get(f'contribution_{index}', '') if posted else '',
             'withdrawal': request.POST.get(f'withdrawal_{index}', '') if posted else ''} for index in range(count)]
    context = {
        'section': 'goals', 'form': form, 'result': result, 'goal_plan': plan, 'override_rows': rows,
        'overrides_open': action == 'rows' or any(row['contribution'] or row['withdrawal'] for row in rows),
        'simulation_currency': (data or {}).get('currency', 'BRL'),
        'workspace_url': request.path,
    }
    if posted and request.POST.get('response_mode') == 'result':
        return render(request, 'planning/calculators/_simulation_result.html', context)
    return render(request, 'planning/calculators/yield.html', context)
