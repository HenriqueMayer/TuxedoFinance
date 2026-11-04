# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Stateless calculators of the Plan area (docs/apps/planning.md#calculators).

The calculators read no financial records except the goal of ``?goal=`` and
write nothing. They have no Save action (decision D4-12); the saved drafts of
earlier versions open read-only from Saved scenarios.

* ``salary``: the CLT net salary of an ordinary month and custom deductions
  (D4-11). "Use this amount" is a GET link to Next months that only fills
  the first what-if income.
* ``yield_``: the yield simulation. ``?goal=<pk>`` fills the inputs from a
  goal plan.
"""
from datetime import timedelta
from decimal import Decimal

from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.shortcuts import get_object_or_404, render
from django.views.decorators.http import require_http_methods

from core import clock
from planning.models import FinancialGoal
from queries.reader import FinanceReader
from sandbox.forms import SalarySandboxForm, YieldSimulationForm, variable_rows, variables_from_data
from sandbox.planning import simulate_yield
from sandbox.services import CltScenario, apply_variables, calculate_clt, money, payroll_brackets
from sandbox.tax_rules import get_tax_rules

ZERO = Decimal('0.00')
MAX_ROWS = 20
MAX_GOAL_ID = 9223372036854775807


def _rows_action(data, action):
    """Add or remove one deduction row with a native submit button."""
    rows = variable_rows(data, 'variable')
    if action == 'add_variable' and len(rows) < MAX_ROWS:
        rows.append({})
    elif action.startswith('remove_variable_'):
        try:
            rows.pop(int(action.rsplit('_', 1)[1]))
        except (ValueError, IndexError):
            pass
    else:
        return data
    data = data.copy()
    for name, key in (('label', 'label'), ('type', 'value_type'), ('value', 'value')):
        data.setlist(f'variable_{name}', [row.get(key, 'currency' if name == 'type' else '') for row in rows])
    return data


def next_month_start(today):
    return (today.replace(day=1) + timedelta(days=32)).replace(day=1)


def salary_result(form):
    """Return the CLT net of an ordinary month minus the custom deductions, or None."""
    if not form.is_valid():
        return None
    data = form.cleaned_data
    rules = get_tax_rules()
    scenario = CltScenario(
        data['gross_salary'], dependents=data.get('clt_dependents') or 0,
        pension=data.get('clt_pension') or ZERO,
        vt_enabled=bool(data.get('clt_transport')), vt_cost=data.get('clt_transport') or ZERO,
        food_employee=data.get('clt_food') or ZERO, health_employee=data.get('clt_health') or ZERO,
        other_deductions=data.get('clt_other') or ZERO,
    )
    clt = calculate_clt(scenario, rules)
    payroll = clt.ordinary
    deductions = apply_variables(data['gross_salary'], variables_from_data(form.data, 'variable'))
    custom = money(sum((item.monthly_amount for item in deductions), ZERO))
    return {
        'gross': data['gross_salary'], 'payroll': payroll, 'clt': clt, 'deductions': deductions,
        'custom_total': custom, 'net': money(payroll.net - custom),
        'tax_bands': payroll_brackets(payroll, rules), 'tax_rule_year': rules.year,
    }


@login_required
@require_http_methods(['GET', 'HEAD', 'POST'])
def salary(request):
    posted = request.method == 'POST'
    action = request.POST.get('action', 'calculate') if posted else ''
    data = _rows_action(request.POST, action) if posted else None
    rows_changed = action == 'add_variable' or action.startswith('remove_variable_')
    form = SalarySandboxForm(data=data, require_salary=True) if posted else SalarySandboxForm()
    result = salary_result(form) if posted and not rows_changed else None
    clt_names = [name for name in form.fields if name.startswith('clt_')]
    context = {
        'section': 'months', 'form': form, 'result': result, 'rules': get_tax_rules(),
        'clt_fields': [form[name] for name in clt_names],
        'clt_settings_open': posted and (any(form.errors.get(name) for name in clt_names)
                                         or (data or {}).get('clt_settings_open') == '1'),
        'tax_bands_open': (data or {}).get('tax_bands_open') == '1',
        'variable_rows': variable_rows(data, 'variable', include_blank=True) if data is not None else [{}],
        'income_date': next_month_start(clock.today()),
        'CURRENCY_SYMBOL': 'R$',
    }
    return render(request, 'planning/calculators/salary.html', context)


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
        'section': 'months', 'form': form, 'result': result, 'goal_plan': plan, 'override_rows': rows,
        'overrides_open': action == 'rows' or any(row['contribution'] or row['withdrawal'] for row in rows),
        'simulation_currency': (data or {}).get('currency', 'BRL'),
        'workspace_url': request.path,
    }
    if posted and request.POST.get('response_mode') == 'result':
        return render(request, 'planning/calculators/_simulation_result.html', context)
    return render(request, 'planning/calculators/yield.html', context)
