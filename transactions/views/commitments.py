# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Monthly schedule pages of a recurring source (R4, package 3.2).

The pages read the source with ``transactions.commitments.schedule_months``
and call its write services; they contain no schedule rule. The terms are
those of docs/apps/transactions.md#recurring-commitments.

- Every route needs a signed-in owner and a *commitment source*: a fixed
  transaction with one installment that no reward redemption manages.
  Other transactions give 404, also for another owner.
- GET and HEAD never write and never synchronize. A write is an explicit
  POST; the service synchronizes the ledger in the same atomic block.
- The month of a path is the reference month of the occurrence: the
  statement month for a credit card.
- Each action page keeps its explicit origin (``next``), normally the monthly
  schedule page with its own origin and window. Success returns there with
  the anchor of the month; Cancel returns there without it.
"""
from functools import partial
from urllib.parse import urlsplit, urlunsplit

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import NON_FIELD_ERRORS, ValidationError
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.formats import date_format
from django.utils.translation import gettext as _
from django.utils.translation import pgettext, pgettext_lazy
from django.views.decorators.http import require_http_methods, require_POST, require_safe

from core import clock
from core.dates import date_order, parse_month
from core.navigation import return_url
from transactions import commitments, schedule
from transactions.commitment_forms import AmountChangeForm, OccurrenceForm
from transactions.models import Transaction
from transactions.projection import ProjectionLimitExceeded


# The month window of the schedule page: 3 past months, the current month and
# 11 later months. Previous and next move by one window.
PAST_MONTHS = 3
WINDOW_MONTHS = 15
# The next-window link of a schedule without an end stops this many months
# after the current month.
OPEN_END_MONTHS = 60

STATUS_LABELS = {
    schedule.SCHEDULED: pgettext_lazy('occurrence status', 'Scheduled'),
    schedule.ADJUSTED: pgettext_lazy('occurrence status', 'Adjusted'),
    schedule.SKIPPED: pgettext_lazy('occurrence status', 'Skipped'),
    schedule.EXPECTED: pgettext_lazy('occurrence status', 'Expected'),
    schedule.CONFIRMED: pgettext_lazy('occurrence status', 'Confirmed'),
}
AWAITING_LABEL = pgettext_lazy('occurrence status', 'Waiting for confirmation')
# Visual tone of each status badge (templates/transactions/_schedule_month.html).
STATUS_TONES = {
    schedule.SCHEDULED: 'scheduled', schedule.ADJUSTED: 'adjusted', schedule.SKIPPED: 'skipped',
    schedule.EXPECTED: 'expected', schedule.CONFIRMED: 'confirmed',
}


def month_text(month):
    return date_format(month, 'YEAR_MONTH_FORMAT')


def month_param(month):
    return month.strftime('%Y-%m')


def month_anchor(month):
    return f'month-{month_param(month)}'


def owned_source(request, pk):
    """Return the owned commitment source ``pk`` with its instruments, or raise 404."""
    return get_object_or_404(
        Transaction.objects.select_related(
            'category', 'bank_account__bank', 'debit_card__account__bank', 'credit_card__account__bank'),
        pk=pk, user=request.user, is_fixed=True, installments=1, reward_redemption__isnull=True)


def schedule_url(item):
    return reverse('transactions:schedule', args=[item.pk])


def destination(request, item):
    """Return the explicit origin of an action page, or the schedule page; never from Referer."""
    return return_url(request, schedule_url(item))


def schedule_month_url(transaction_id, month):
    """Return the schedule page whose window starts at ``month``, so that its ``#month-`` anchor resolves.

    The default window starts 3 months before the current month; an earlier
    month is not in it.
    """
    return f"{reverse('transactions:schedule', args=[transaction_id])}?from={month_param(month)}"


def with_anchor(url, month):
    return urlunsplit(urlsplit(url)._replace(fragment=month_anchor(month)))


def status_label(row):
    return AWAITING_LABEL if row.awaiting else STATUS_LABELS[row.status]


def schedule_bounds(item, today):
    """Return ``(first, last)``: the first reference month and the last month to show.

    ``last`` is the last reference month of an ended schedule. For a schedule
    without an end, it is ``OPEN_END_MONTHS`` months after the current month,
    and at least the end of the first window.
    """
    source = item.schedule_source()
    first = schedule.amount_steps(source)[0][0]
    first_index = schedule.month_index(first)
    end = schedule.last_fixed_offset(True, item.date, item.fixed_until)
    if end is None:
        last_index = max(schedule.month_index(today) + OPEN_END_MONTHS, first_index + WINDOW_MONTHS - 1)
    else:
        last_index = first_index + end
    return first, schedule.month_at(min(last_index, schedule.LAST_MONTH_INDEX))


def month_row(item, month, today):
    """Return the ``MonthRow`` of ``month``, or None when the schedule has no such month."""
    rows = commitments.schedule_months(item, month, month, today=today)
    return rows[0] if rows else None


def row_or_404(item, month, today):
    """Return the ``MonthRow`` of ``month``; raise 404 when the schedule has no such month."""
    row = month_row(item, month, today)
    if row is None:
        raise Http404()
    return row


def put_errors(form, error):
    """Put a service ``ValidationError`` on the form fields that it names, or on the form."""
    details = error.error_dict if hasattr(error, 'error_dict') else {NON_FIELD_ERRORS: error.error_list}
    for key, items in details.items():
        form.add_error(key if key in form.fields else None, items)


def card_due_warning(item, row):
    """Return the warning of a card month whose statement is already due, or ''."""
    if not item.is_credit_card or row is None or not row.due_passed or row.statement_due is None:
        return ''
    day = row.statement_due.strftime('%m/%d/%Y' if date_order(item.user_id) == 'MDY' else '%d/%m/%Y')
    return _('The statement of %(month)s was due on %(date)s. Its recorded settlement changes too.') % {
        'month': month_text(row.month), 'date': day}


def source_context(item, today):
    """Return the header values of the schedule pages for ``item``."""
    source = item.schedule_source()
    steps = schedule.amount_steps(source)
    first, last = schedule_bounds(item, today)
    ended = item.fixed_until is not None
    current_month = today.replace(day=1)
    return {
        'transaction': item,
        'currency': item.native_currency,
        'is_card': item.is_credit_card,
        'first_month': first,
        'last_month': last if ended else None,
        'current_amount': schedule.scheduled_amount(source, max(current_month, first)),
        'original_amount': steps[0][1],
        'amount_changes': steps[1:],
        'confirmation_month': item.confirmation_start if item.requires_confirmation else None,
        'can_confirm_months': item.can_require_confirmation,
    }


def decorated(item, row, today):
    """Return the template values of one month row."""
    changed = row.amount != row.scheduled_amount and row.status != schedule.SKIPPED
    return {
        'row': row, 'anchor': month_anchor(row.month), 'param': month_param(row.month),
        'label': status_label(row),
        'tone': 'awaiting' if row.awaiting else STATUS_TONES[row.status],
        'changed': changed,
        'is_current': row.month == today.replace(day=1),
        'menu': row.can_adjust or row.can_skip or row.can_confirm or row.can_restore or row.can_change_from,
    }


@login_required
@require_safe
def schedule_page(request, pk):
    """Show the amount changes and the months of one window; never write."""
    item = owned_source(request, pk)
    today = clock.today()
    first, last = schedule_bounds(item, today)
    first_index, last_index = schedule.month_index(first), schedule.month_index(last)
    default_index = schedule.month_index(today) - PAST_MONTHS
    try:
        start_index = schedule.month_index(parse_month(request.GET.get('from', '')))
        explicit = True
    except ValidationError:
        start_index, explicit = default_index, False
    # Clip the window to the schedule, so that it always shows months.
    start_index = max(first_index, min(start_index, max(first_index, last_index - WINDOW_MONTHS + 1)))
    end_index = min(start_index + WINDOW_MONTHS - 1, last_index)
    start, end = schedule.month_at(start_index), schedule.month_at(end_index)
    rows = commitments.schedule_months(item, start, end, today=today)
    context = source_context(item, today)
    context.update({
        'rows': [decorated(item, row, today) for row in rows],
        'window_start': start, 'window_end': end,
        'previous_from': month_param(schedule.month_at(max(first_index, start_index - WINDOW_MONTHS)))
        if start_index > first_index else '',
        'next_from': month_param(schedule.month_at(start_index + WINDOW_MONTHS)) if end_index < last_index else '',
        'show_reset': explicit and start_index != max(first_index, min(default_index, last_index)),
        'return_url': return_url(request, reverse('transactions:list')),
    })
    return render(request, 'transactions/schedule.html', context)


def _render_form(request, template, context, form):
    context['form'] = form
    # An invalid bound form keeps the departure warning after the POST.
    context['unsaved'] = form.is_bound and bool(form.errors)
    return render(request, template, context)


def _write(request, form, call, success_message):
    """Run the service ``call``; return True on success, or put its errors on ``form``."""
    try:
        call()
    except ProjectionLimitExceeded as error:
        form.add_error(None, error)
    except ValidationError as error:
        put_errors(form, error)
    else:
        messages.success(request, success_message)
        return True
    return False


@login_required
@require_http_methods(['GET', 'HEAD', 'POST'])
def schedule_amount(request, pk):
    """Change amount from month: a GET form, and a POST that writes the amount change."""
    item = owned_source(request, pk)
    today = clock.today()
    back = destination(request, item)
    form = AmountChangeForm(request.POST or None)
    if request.method == 'POST':
        if form.is_valid():
            month, amount = form.cleaned_data['month'], form.cleaned_data['amount']
            if _write(request, form, partial(commitments.change_amount_from, item, month, amount, user=request.user),
                      _('Amount changed from %(month)s on.') % {'month': month_text(month)}):
                return redirect(with_anchor(back, month))
    else:
        try:
            month = parse_month(request.GET.get('month', ''))
        except ValidationError:
            month = commitments.default_change_month(item, today)
        source = item.schedule_source()
        form.initial = {'month': month_param(month), 'amount': schedule.scheduled_amount(source, month)}
    context = source_context(item, today)
    try:
        chosen = parse_month(form['month'].value() or '')
    except ValidationError:
        chosen = None
    context.update({
        'return_url': back,
        'warning': card_due_warning(item, month_row(item, chosen, today)) if chosen else '',
    })
    return _render_form(request, 'transactions/schedule_amount_form.html', context, form)


@login_required
@require_POST
def schedule_amount_remove(request, pk, month):
    """Delete the amount change of ``month``; POST only."""
    item = owned_source(request, pk)
    back = destination(request, item)
    try:
        commitments.remove_amount_change(item, month, user=request.user)
    except ValidationError as error:
        # Also a ProjectionLimitExceeded: nothing was written.
        messages.error(request, ' '.join(error.messages))
    else:
        messages.success(request, _('Amount change from %(month)s removed.') % {'month': month_text(month)})
    return redirect(back)


def _occurrence_page(request, item, month, *, mode):
    """Adjust or confirm the occurrence of ``month`` (``mode`` 'adjust' or 'confirm')."""
    today = clock.today()
    row = row_or_404(item, month, today)
    if request.method != 'POST':
        # A POST always reaches the service, which explains its refusal.
        allowed = (row.can_adjust if mode == 'adjust' else item.requires_confirmation
                   and row.status in (schedule.EXPECTED, schedule.CONFIRMED))
        if not allowed:
            raise Http404()
    back = destination(request, item)
    card = item.is_credit_card
    date_label = _('Payment date') if mode == 'confirm' else None
    form = OccurrenceForm(request.POST or None, user=request.user, card=card, date_label=date_label)
    if request.method == 'POST':
        if mode == 'adjust' and row.status == schedule.SKIPPED:
            # The service would turn the skip into an adjustment. The pages
            # offer only Undo month change for a skipped month, so a crafted
            # or stale POST must not bring the month back.
            form.is_valid()
            form.add_error(None, _('This month is skipped. Choose Undo month change before you adjust it.'))
        elif form.is_valid():
            amount = form.cleaned_data['amount']
            day = form.cleaned_data.get('date')
            month_name = month_text(month)
            if mode == 'confirm':
                call = partial(commitments.confirm_occurrence, item, month, user=request.user,
                               amount=amount, date=day, today=today)
                message = _('Occurrence of %(month)s confirmed.') % {'month': month_name}
            else:
                call = partial(commitments.adjust_occurrence, item, month, user=request.user,
                               amount=amount, date=day)
                message = _('Occurrence of %(month)s adjusted.') % {'month': month_name}
            if _write(request, form, call, message):
                return redirect(with_anchor(back, month))
    else:
        initial = {'amount': row.amount}
        if not card and row.cash_date is not None:
            initial['date'] = min(row.cash_date, today) if mode == 'confirm' else row.cash_date
        form.initial = initial
    context = source_context(item, today)
    context.update({
        'mode': mode, 'month': month, 'month_row': decorated(item, row, today), 'return_url': back,
        'warning': card_due_warning(item, row) if mode == 'adjust' else '',
        'page_title': (pgettext('occurrence action', 'Confirm') if mode == 'confirm'
                       else _('Adjust this month')),
    })
    return _render_form(request, 'transactions/occurrence_form.html', context, form)


@login_required
@require_http_methods(['GET', 'HEAD', 'POST'])
def occurrence_adjust(request, pk, month):
    return _occurrence_page(request, owned_source(request, pk), month, mode='adjust')


@login_required
@require_http_methods(['GET', 'HEAD', 'POST'])
def occurrence_confirm(request, pk, month):
    return _occurrence_page(request, owned_source(request, pk), month, mode='confirm')


@login_required
@require_http_methods(['GET', 'HEAD', 'POST'])
def occurrence_skip(request, pk, month):
    """Skip this month: a GET confirmation page, and a POST that writes the skip."""
    item = owned_source(request, pk)
    today = clock.today()
    row = row_or_404(item, month, today)
    if request.method != 'POST' and not row.can_skip:
        raise Http404()
    back = destination(request, item)
    errors = ()
    if request.method == 'POST':
        try:
            commitments.skip_occurrence(item, month, user=request.user)
        except ValidationError as error:
            errors = error.messages
        else:
            messages.success(request, _('Occurrence of %(month)s skipped.') % {'month': month_text(month)})
            return redirect(with_anchor(back, month))
    context = source_context(item, today)
    context.update({
        'month': month, 'month_row': decorated(item, row, today), 'return_url': back, 'errors': errors,
        'warning': card_due_warning(item, row),
    })
    return render(request, 'transactions/occurrence_skip.html', context)


@login_required
@require_POST
def occurrence_restore(request, pk, month):
    """Undo month change: delete the override of ``month``; POST only."""
    item = owned_source(request, pk)
    back = destination(request, item)
    try:
        commitments.restore_occurrence(item, month, user=request.user)
    except ValidationError as error:
        messages.error(request, ' '.join(error.messages))
        return redirect(back)
    messages.success(request, _('Scheduled values of %(month)s restored.') % {'month': month_text(month)})
    return redirect(with_anchor(back, month))
