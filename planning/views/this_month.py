# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""This month: the plan of one month (docs/v2/plan-area.md#this-month).

The page reads only. A GET reads the ledger state once (``read_ledger_state``)
and then uses one ``FinanceReader``; it never synchronizes, saves settings or
stores a capture. The month comes from ``?month=YYYY-MM`` (decision D4-21):
a past month shows paid amounts against the plan without Left to spend; a
future month shows a projected Left to spend. Forward navigation stops at the
last month that the stored rows cover (``last_forecast_month``), as on Home.
"""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.http import Http404
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST, require_safe

from core.dates import parse_month
from planning.attention import attention_items
from planning.plan_settings import FORWARD, effective_limits, set_category_limit
from planning.sheet import parse_amount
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


def month_page(request, reader, ledger, month, notice='', **extra):
    """Return the context of the page of ``month``."""
    user = request.user
    today = reader.today
    last_month = last_forecast_month(ledger.covered_through, today)
    current = today.replace(day=1)
    context = {'section': 'this_month', 'month': month, 'today': today, 'month_notice': notice,
               'month_state': 'current' if month == current else ('past' if month < current else 'future'),
               'edit_url': reverse('planning:edit') + f'?month={month:%Y-%m}',
               **month_navigation(month, today, last_month), **extra}
    availability = reader.availability(today)
    context['has_bank_account'] = bool(availability.accounts)
    if not context['has_bank_account']:
        return context
    plan = reader.plan_month(month)
    attention = attention_items(user, reader, month, plan=plan)
    context.update({
        'plan': plan,
        'attention': attention,
        'open_items': attention.open_items,
        'reviewed_items': tuple(item for item in attention.items if not item.is_open),
        'due_first': plan.due_items[:FIRST_DUE_ITEMS],
        'due_more': plan.due_items[FIRST_DUE_ITEMS:],
        'base_currency': reader.base_currency,
        'missing_currencies': plan.completeness.missing_currencies,
    })
    return context


@login_required
@require_safe
def this_month(request):
    ledger = read_ledger_state(request.user)
    reader = FinanceReader(request.user)
    last_month = last_forecast_month(ledger.covered_through, reader.today)
    month, notice = selected_month(request, reader.today, last_month)
    return render(request, 'planning/this_month.html', month_page(request, reader, ledger, month, notice))


@login_required
@require_POST
def limit_update(request):
    """Change one existing limit from its row. It writes plan settings only, from the shown month forward."""
    user = request.user
    ledger = read_ledger_state(user)
    reader = FinanceReader(user)
    try:
        month = parse_month(request.POST.get('month', '').strip())
    except ValidationError:
        raise Http404 from None
    category_id, currency = request.POST.get('category', ''), request.POST.get('currency', '')
    limit = next((row for row in effective_limits(user, month)
                  if str(row.category_id) == category_id and row.currency == currency), None)
    if limit is None or month < reader.today.replace(day=1):
        raise Http404
    raw = request.POST.get('amount', '')
    try:
        amount = parse_amount(raw)
    except ValueError:
        amount = None
    extra = {}
    if amount is None or amount <= 0:
        extra = {'limit_error_key': f'{category_id}-{currency}', 'limit_error_value': raw,
                 'limit_error': _('Enter a limit greater than zero. To remove it, use Add or remove.')}
    else:
        try:
            set_category_limit(user, limit.category, currency, month, amount, scope=FORWARD)
        except ValidationError as error:
            extra = {'limit_error_key': f'{category_id}-{currency}', 'limit_error_value': raw,
                     'limit_error': ' '.join(error.messages)}
    partial = request.headers.get('HX-Request') == 'true'
    if not extra and not partial:
        messages.success(request, _('Limit saved. No transactions were changed.'))
        return redirect(reverse('planning:index') + f'?month={month:%Y-%m}')
    # Save may have changed the plan, so the reader starts again.
    context = month_page(request, FinanceReader(user), ledger, month, **extra)
    return render(request, 'planning/_limits.html' if partial else 'planning/this_month.html', context)
