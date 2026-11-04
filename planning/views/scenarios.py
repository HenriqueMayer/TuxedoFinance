# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Saved scenarios of Next months (docs/apps/planning.md#saved-scenarios).

* ``index`` lists the saved scenarios of every kind.
* ``detail`` opens a what-if scenario (kind ``cash_flow``) on its frozen
  snapshot. Its POST actions are those of Next months, plus
  ``apply_current`` (capture the current records for this scenario) and a
  ``save`` that compares the posted ``revision`` and refuses a stale save
  with HTTP 409 (D4-24). The other kinds open as a read-only archive
  (D4-11, D4-12).
* ``compare`` captures the current records and compares them with the saved
  snapshot. It writes nothing.
* ``delete`` asks for a confirmation, and its POST deletes the scenario.

The views read a saved payload only through ``sandbox.scenarios``. A payload
that the registry cannot read shows as unsupported, never as a server error.
"""
from datetime import datetime

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.db import transaction
from django.http import Http404, HttpResponseNotAllowed
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.translation import gettext as _
from django.views.decorators.http import require_http_methods, require_safe

from banking.models import BankAccount
from planning.cash_engine import compare_snapshots, snapshot_start
from planning.months import split_reserves
from planning.views.months import (
    GROUPS, WhatIf, capture, frozen_reserves, invalid_capture, live_reserves, query, rebase, respond, scope_from)
from queries.reader import FinanceReader
from sandbox import scenarios
from sandbox.forms import YieldSimulationForm
from sandbox.models import ScenarioDraft
from sandbox.tax_rules import get_tax_rules
from transactions.services import read_ledger_state


def _draft(request, pk):
    return get_object_or_404(ScenarioDraft, pk=pk, user=request.user)


def _with_management(data):
    for prefix, _factory in GROUPS:
        data.setdefault(f'{prefix}-TOTAL_FORMS', '1')
        data.setdefault(f'{prefix}-INITIAL_FORMS', '0')
        data.setdefault(f'{prefix}-MIN_NUM_FORMS', '0')
        data.setdefault(f'{prefix}-MAX_NUM_FORMS', '20')
    return data


def _saved_scope(user, snapshot):
    """Return the months and the accounts of a saved snapshot that the owner still has."""
    owned = set(BankAccount.objects.filter(user=user).values_list('pk', flat=True))
    return snapshot['months'], [pk for pk in snapshot['account_ids'] if pk in owned]


def _set_scope(data, months, account_ids):
    data['months'] = str(months)
    data.setlist('accounts', [str(pk) for pk in account_ids])


def saved_state(request, draft, payload, data=None):
    """Return the ``WhatIf`` of a scenario on its frozen snapshot and frozen baseline earmarks.

    ``data`` is None for a GET: the form then starts from the saved inputs
    and the current revision. Posted data keeps its own revision, so a POST
    without one fails the stale-save check (D4-24). The months and the
    accounts always come from the saved inputs, because the frozen snapshot
    cannot change its scope (use ``apply_current`` for that).
    """
    snapshot = payload['snapshot']
    baseline, _whatifs = split_reserves(payload['adjustments'].get('reserves'))
    inputs = payload['inputs']
    if data is None:
        data = query(inputs)
        data['revision'] = str(draft.revision)
    data = _with_management(data)
    data['months'] = str(snapshot['months'])
    data.setlist('accounts', list(inputs.get('accounts', [str(pk) for pk in snapshot['account_ids']])))
    data['basis'] = 'saved'
    data.setdefault('name', draft.name)
    state = WhatIf(request, snapshot, data, frozen_reserves(baseline), basis='saved', draft=draft)
    data['fingerprint'] = state.fingerprint
    return state


def current_state(request, draft, data, reader, months, account_ids):
    """Return the ``WhatIf`` of a scenario on a new capture of the current records."""
    snapshot = capture(request.user, months, account_ids)
    data = _with_management(data)
    data['basis'] = 'current'
    state = WhatIf(request, snapshot, data, live_reserves(reader, snapshot), basis='current', draft=draft)
    state.notices.extend(rebase(data, snapshot))
    return state


@login_required
@require_safe
def index(request):
    drafts = list(ScenarioDraft.objects.filter(user=request.user))
    rows = []
    for draft in drafts:
        snapshot = draft.payload.get('snapshot') if isinstance(draft.payload, dict) else None
        captured = snapshot.get('captured_at') if isinstance(snapshot, dict) else None
        rows.append({'draft': draft, 'whatif': draft.kind == ScenarioDraft.Kind.CASH_FLOW,
                     'captured': _captured(captured)})
    return render(request, 'planning/scenarios.html', {'section': 'months', 'rows': rows})


def _captured(value):
    if not isinstance(value, str):
        return None
    try:
        return timezone.localtime(datetime.fromisoformat(value))
    except (ValueError, TypeError, OverflowError):
        return None


def _archive(request, draft, errors=()):
    """Render a scenario of another kind, or an unsupported one, read-only (D4-12)."""
    context = {'section': 'months', 'draft': draft, 'errors': list(errors), 'result': None, 'kind': draft.kind,
               'CURRENCY_SYMBOL': 'R$', 'rules': get_tax_rules(), 'tax_bands_open': False}
    if not errors:
        try:
            payload = scenarios.load(draft)
            context['result'] = scenarios.REGISTRY[draft.kind].legacy_result(request.user, payload)
        except ValidationError as error:
            context['errors'] = error.messages
        else:
            data = query(payload['inputs'])
            context['inputs'] = data
            if draft.kind == ScenarioDraft.Kind.YIELD:
                context['form'] = YieldSimulationForm(data=data)
                context['simulation_currency'] = data.get('currency', 'BRL')
    return render(request, 'planning/scenario_archive.html', context)


@login_required
@require_http_methods(['GET', 'HEAD', 'POST'])
def detail(request, pk):
    user = request.user
    read_ledger_state(user)
    draft = _draft(request, pk)
    if draft.kind != ScenarioDraft.Kind.CASH_FLOW:
        if request.method == 'POST':
            return HttpResponseNotAllowed(['GET', 'HEAD'])
        return _archive(request, draft)
    try:
        payload = scenarios.load(draft)
    except ValidationError as error:
        if request.method == 'POST':
            return HttpResponseNotAllowed(['GET', 'HEAD'])
        return _archive(request, draft, error.messages)
    if request.method != 'POST':
        state = saved_state(request, draft, payload)
        state.build_forms()
        return respond(request, state, state.calculate())

    data = request.POST.copy()
    preview = request.headers.get('X-Cash-Preview') == '1'
    action = 'calculate' if preview else data.get('action', 'calculate')
    try:
        if action == 'apply_current':
            if 'months' not in data:
                # The Compare page posts only the action and the revision; use the saved inputs.
                revision = data.get('revision', '')
                data = query(payload['inputs'])
                data['revision'] = revision
                data.setdefault('name', draft.name)
            months, account_ids = _saved_scope(user, payload['snapshot'])
            _set_scope(data, months, account_ids)
            state = current_state(request, draft, data, FinanceReader(user), months, account_ids)
            state.show_current()
            state.notices.append(_('Current data applied. Review the projection; Save keeps it in this scenario.'))
        elif data.get('basis') == 'current':
            months, account_ids = scope_from(data, user)
            state = current_state(request, draft, data, FinanceReader(user), months, account_ids)
        else:
            state = saved_state(request, draft, payload, data)
    except ValidationError as error:
        return invalid_capture(request, error)
    if action.startswith('add_') and action.removeprefix('add_') in dict(GROUPS):
        state.add_row(action)
    elif action == 'use_target':
        state.use_target()
    state.build_forms()
    valid = state.calculate()
    if action == 'save' and valid:
        response = save_existing(state)
        if response:
            return response
    elif action != 'save':
        state.show_current()
    return respond(request, state, valid)


def save_existing(state):
    """Store a new revision of a scenario, or refuse a stale save with HTTP 409."""
    if state.basis == 'current' and state.fingerprint_changed():
        return None
    name = state.named()
    if not name:
        return None
    try:
        payload = state.payload()
    except ValidationError as error:
        state.errors.extend(error.messages)
        return None
    with transaction.atomic():
        draft = ScenarioDraft.objects.select_for_update().filter(
            pk=state.draft.pk, user=state.user, kind=ScenarioDraft.Kind.CASH_FLOW).first()
        if draft is None or str(draft.revision) != state.data.get('revision', ''):
            state.errors.append(_('This scenario was changed in another tab. Your inputs are kept here; reopen the '
                                  'scenario before you save it again.'))
            state.status = 409
            return None
        draft.name, draft.payload = name, payload
        draft.revision += 1
        draft.schema_version = 1
        draft.base_month = snapshot_start(state.snapshot)
        draft.save()
    messages.success(state.request, _('Scenario saved. No financial records were changed.'))
    return redirect('planning:scenario_detail', pk=draft.pk)


@login_required
@require_safe
def compare(request, pk):
    """Compare a saved scenario with a new capture of the current records; store nothing."""
    user = request.user
    read_ledger_state(user)
    draft = _draft(request, pk)
    if draft.kind != ScenarioDraft.Kind.CASH_FLOW:
        raise Http404
    try:
        payload = scenarios.load(draft)
    except ValidationError as error:
        return _archive(request, draft, error.messages)
    saved = saved_state(request, draft, payload)
    saved.build_forms()
    saved_valid = saved.calculate()
    months, account_ids = _saved_scope(user, payload['snapshot'])
    data = query(payload['inputs'])
    _set_scope(data, months, account_ids)
    try:
        current = current_state(request, draft, data, FinanceReader(user), months, account_ids)
    except ValidationError as error:
        return invalid_capture(request, error)
    current.build_forms()
    current_valid = current.calculate()
    saved_context, current_context = saved.context(saved_valid), current.context(current_valid)
    by_month = {}
    for row in saved_context['rows']:
        by_month.setdefault(row.key, {'month': row.month})['saved'] = row.available
    for row in current_context['rows']:
        by_month.setdefault(row.key, {'month': row.month})['current'] = row.available
    months_rows = []
    for key in sorted(by_month):
        row = by_month[key]
        if row.get('saved') is not None and row.get('current') is not None:
            row['difference'] = row['current'] - row['saved']
        months_rows.append(row)
    comparison = compare_snapshots(payload['snapshot'], current.snapshot)
    return render(request, 'planning/scenario_compare.html', {
        'section': 'months', 'draft': draft, 'comparison': comparison, 'months_rows': months_rows,
        'saved_valid': saved_valid, 'current_valid': current_valid, 'notices': current_context['notices'],
        'current_errors': current_context['errors'], 'saved_captured': saved_context['captured_at'],
        'current_captured': current_context['captured_at'], 'currency': current.snapshot['currency'],
        'saved_currency': payload['snapshot'].get('currency'),
        'context_changes': context_changes(comparison),
    })


def context_changes(comparison):
    """Describe the changed capture fields of ``compare_snapshots`` in words."""
    labels = {
        'accounts': _('Account balances, reserves and exchange evidence'),
        'account_ids': _('Selected accounts'), 'opening_balance': _('Opening cash'),
        'existing_reserve': _('Existing reservations'), 'currency': _('Currency'),
        'cutoff': _('Opening balance date'), 'end_date': _('Plan end'),
        'months': _('Months'), 'missing_currencies': _('Missing exchange rates'),
        'obligations_after_end': _('Invoice debt at plan end'), 'start_month': _('First planned month'),
    }

    def describe(field, value):
        if field == 'accounts':
            return '\n'.join(f"{row['label']} · {row['currency']} {row['native_balance']}" for row in (value or []))
        if field == 'account_ids':
            return str(len(value or []))
        if field == 'obligations_after_end':
            return '\n'.join(f"{row['label']} · {row['currency']} {row['native_amount']}" for row in (value or []))
        if field == 'missing_currencies':
            return ', '.join(value or []) or str(_('None'))
        return str(value if value is not None else '—')

    return [{'label': labels.get(row['field'], row['field']), 'before': describe(row['field'], row['before']),
             'after': describe(row['field'], row['after'])} for row in comparison['context_changed']]


@login_required
@require_http_methods(['GET', 'HEAD', 'POST'])
def delete(request, pk):
    draft = _draft(request, pk)
    if request.method == 'POST':
        draft.delete()
        messages.success(request, _('Scenario deleted. No financial records were changed.'))
        return redirect('planning:scenarios')
    return render(request, 'planning/scenario_confirm_delete.html', {'section': 'months', 'draft': draft})
