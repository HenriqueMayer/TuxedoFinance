# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Balance checks and their confirmed adjustments (2.0.0 plan, R8).

GET and HEAD requests read the ledger state and never write. A POST
synchronizes the derived ledger and then calls the service in the same
database transaction, so the difference is compared with current derived
rows. Every lookup is scoped to the owner. No request accepts a movement id.
"""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import NON_FIELD_ERRORS, ValidationError
from django.db import IntegrityError, transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.template.defaultfilters import floatformat
from django.urls import reverse
from django.utils.translation import gettext, gettext_lazy as _
from django.views.decorators.http import require_http_methods, require_safe
from core.navigation import return_url
from queries.reader import FinanceReader
from banking.forms import CheckpointForm
from banking.models import BalanceCheckpoint, BankAccount
from banking.reconciliation import (
    AlreadyAdjusted,
    NoDifference,
    StaleDifference,
    delete_checkpoint,
    difference,
    parse_expected,
    record_adjustment,
    remove_adjustment,
    save_checkpoint,
    statuses,
)
from transactions.services import read_ledger_state, sync_user_ledger
from transactions.views.commitments import schedule_month_url
from .base import OwnedDeleteView


def _owned_account(request, pk):
    return get_object_or_404(BankAccount.objects.select_related('bank'), pk=pk, user=request.user)


def _owned_checkpoints(user):
    return BalanceCheckpoint.objects.filter(user=user, account__user=user).select_related(
        'account__bank', 'adjustment')


def _owned_checkpoint(request, pk):
    return get_object_or_404(_owned_checkpoints(request.user), pk=pk)


def reconciliation_url(account_id, checkpoint_id=None):
    url = reverse('banking:account_reconciliation', args=[account_id])
    return f'{url}#checkpoint-{checkpoint_id}' if checkpoint_id else url


def _amount(value):
    return floatformat(value, 2)


def _read(request):
    if request.method in ('GET', 'HEAD'):
        read_ledger_state(request.user)


@login_required
@require_safe
def account_reconciliation(request, pk):
    read_ledger_state(request.user)
    account = _owned_account(request, pk)
    rows = statuses(account, BalanceCheckpoint.objects.filter(
        user=request.user, account=account).select_related('adjustment'))
    return render(request, 'banking/reconciliation.html', {
        'account': account, 'rows': rows, 'latest': rows[0] if rows else None,
        'opening_date_unknown': account.opening_date is None and account.opening_balance != 0,
        'reconciliation_origin': request.get_full_path(),
    })


def _form_errors(form, error):
    """Show a service error on the form field that it names, or on the form."""
    details = error.error_dict if hasattr(error, 'error_dict') else {NON_FIELD_ERRORS: error.error_list}
    for field, items in details.items():
        form.add_error(field if field in form.fields else None, items)


def _checkpoint_form(request, account, checkpoint=None):
    _read(request)
    fallback = reconciliation_url(account.pk, checkpoint.pk if checkpoint else None)
    form = CheckpointForm(request.POST or None, instance=checkpoint, user=request.user, account=account)
    if request.method == 'POST' and form.is_valid():
        try:
            with transaction.atomic():
                sync_user_ledger(request.user)
                saved = save_checkpoint(
                    user=request.user, account=account, checkpoint=checkpoint,
                    date=form.cleaned_data['date'], statement_balance=form.cleaned_data['statement_balance'],
                    note=form.cleaned_data['note'])
        except ValidationError as error:
            _form_errors(form, error)
        except IntegrityError:
            form.add_error('date', _('This account already has a balance check on this date.'))
        else:
            messages.success(request, _('Balance check saved.'))
            return redirect(return_url(request, reconciliation_url(account.pk, saved.pk)))
    return render(request, 'banking/form.html', {
        'form': form, 'form_variant': 'balance_check', 'account': account,
        'form_title': _('Edit balance check') if checkpoint else _('New balance check'),
        'cancel_url': return_url(request, fallback),
        # Only an explicit origin is posted; the fallback includes the new id.
        'return_url': return_url(request, ''),
    })


@login_required
@require_http_methods(['GET', 'HEAD', 'POST'])
def checkpoint_create(request, pk):
    return _checkpoint_form(request, _owned_account(request, pk))


@login_required
@require_http_methods(['GET', 'HEAD', 'POST'])
def checkpoint_update(request, pk):
    checkpoint = _owned_checkpoint(request, pk)
    return _checkpoint_form(request, checkpoint.account, checkpoint)


def _later_checks(checkpoint):
    return BalanceCheckpoint.objects.filter(
        user=checkpoint.user_id, account=checkpoint.account_id, date__gt=checkpoint.date).exists()


def _confirmation(request, checkpoint, template, **context):
    return render(request, template, {
        'checkpoint': checkpoint, 'account': checkpoint.account,
        'later_checks': _later_checks(checkpoint),
        'return_url': return_url(request, reconciliation_url(checkpoint.account_id, checkpoint.pk)),
        **context,
    })


def _expected_occurrences(checkpoint, user):
    """Return the unconfirmed expected occurrences (R4) of the account with a cash date on or before the check.

    The tracked balance does not contain them yet. An adjustment recorded
    before their confirmation would count them a second time.
    """
    rows = FinanceReader(user).expected(as_of=checkpoint.date).rows
    return [{'row': row, 'schedule_url': schedule_month_url(row.transaction_id, row.reference_month)}
            for row in rows if row.account_id == checkpoint.account_id]


def _adjustment_context(current, checkpoint, user):
    return {'expected_difference': current, 'amount': abs(current), 'credit': current > 0,
            'expected_occurrences': _expected_occurrences(checkpoint, user)}


@login_required
@require_http_methods(['GET', 'HEAD', 'POST'])
def checkpoint_adjustment(request, pk):
    """Show the adjustment for confirmation; a POST records the confirmed amount."""
    _read(request)
    checkpoint = _owned_checkpoint(request, pk)
    destination = return_url(request, reconciliation_url(checkpoint.account_id, checkpoint.pk))
    template = 'banking/checkpoint_adjustment_confirm.html'
    if request.method == 'POST':
        expected = parse_expected(request.POST.get('expected_difference', ''))
        stale = errors = None
        with transaction.atomic():
            sync_user_ledger(request.user)
            try:
                record_adjustment(user=request.user, checkpoint_id=checkpoint.pk, expected_difference=expected)
            except AlreadyAdjusted:
                messages.info(request, _('This balance check already has an adjustment.'))
                return redirect(destination)
            except NoDifference:
                messages.info(request, _('The difference is zero. No adjustment is needed.'))
                return redirect(destination)
            except StaleDifference as error:
                stale = error.current
            except ValidationError as error:
                errors = error.messages
                current = difference(checkpoint)
        if stale is not None:
            # Nothing was written. The owner confirms the new value again.
            return _confirmation(request, checkpoint, template, stale=True, **_adjustment_context(stale, checkpoint, request.user))
        if errors:
            return _confirmation(request, checkpoint, template, errors=errors, **_adjustment_context(current, checkpoint, request.user))
        messages.success(request, _('Adjustment recorded. The account balance changed; income and expenses are unchanged.'))
        return redirect(destination)
    if checkpoint.adjustment_id:
        messages.info(request, _('This balance check already has an adjustment.'))
        return redirect(destination)
    current = difference(checkpoint)
    if not current:
        messages.info(request, _('The difference is zero. No adjustment is needed.'))
        return redirect(destination)
    return _confirmation(request, checkpoint, template, **_adjustment_context(current, checkpoint, request.user))


@login_required
@require_http_methods(['GET', 'HEAD', 'POST'])
def checkpoint_adjustment_remove(request, pk):
    """Show the removal for confirmation; a POST deletes the adjustment movement."""
    _read(request)
    checkpoint = _owned_checkpoint(request, pk)
    destination = return_url(request, reconciliation_url(checkpoint.account_id, checkpoint.pk))
    if not checkpoint.adjustment_id:
        if request.method != 'POST':
            messages.info(request, _('This balance check has no adjustment.'))
        return redirect(destination)
    if request.method == 'POST':
        try:
            with transaction.atomic():
                sync_user_ledger(request.user)
                current = remove_adjustment(user=request.user, checkpoint_id=checkpoint.pk)
        except ValidationError as error:
            messages.error(request, ' '.join(error.messages))
        else:
            messages.success(request, gettext('Adjustment removed. The difference is %(currency)s %(amount)s again.') % {
                'currency': checkpoint.account.currency, 'amount': _amount(current)})
        return redirect(destination)
    adjustment = checkpoint.adjustment
    return _confirmation(request, checkpoint, 'banking/checkpoint_adjustment_remove.html',
                         adjustment=adjustment, restored=difference(checkpoint) + adjustment.signed_amount)


class CheckpointDeleteView(OwnedDeleteView):
    model = BalanceCheckpoint

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated:
            _read(request)
        return super().dispatch(request, *args, **kwargs)

    def get_queryset(self):
        return _owned_checkpoints(self.request.user)

    def get_return_fallback(self):
        return reconciliation_url(self.object.account_id)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['delete_message'] = _('Deleting this balance check also removes its adjustment movement.')
        context['checkpoint'] = self.object
        return context

    def form_valid(self, form):
        try:
            with transaction.atomic():
                sync_user_ledger(self.request.user)
                delete_checkpoint(user=self.request.user, checkpoint_id=self.object.pk)
        except ValidationError as error:
            messages.error(self.request, ' '.join(error.messages))
        else:
            messages.success(self.request, _('Balance check deleted.'))
        return redirect(self.get_return_url())
