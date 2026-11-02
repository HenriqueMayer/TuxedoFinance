# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Authenticated preview and explicit persistence of owner-bound cash plans.

The workspace handles one GET and five explicit POST actions:

* ``calculate`` (also used by the JavaScript preview) recalculates only;
* ``add_<group>`` adds one native formset row;
* ``refresh`` captures current sources for review, ``apply_refresh`` accepts them;
* ``save`` writes the private draft after a version check.

No action posts financial records. Forms carry a signed reference to a stored
capture, never the complete source snapshot.
"""
from datetime import date, datetime
import json
from uuid import uuid4

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.db import transaction
from django.http import HttpResponseBadRequest, JsonResponse, QueryDict
from django.shortcuts import get_object_or_404, redirect, render
from django.template.loader import render_to_string
from django.utils import timezone
from django.utils.translation import gettext as _
from django.views.decorators.http import require_http_methods

from core import clock
from planning.cash_forms import CashAdjustmentFormSet, CashIncomeFormSet, CashPlanForm
from sandbox.cash_captures import load_capture, store_capture
from sandbox.cash_flow import calculate_cash_flow, capture_snapshot, compare_snapshots, snapshot_start
from sandbox.models import ScenarioDraft

GROUPS = (('incomes', CashIncomeFormSet), ('expenses', CashAdjustmentFormSet), ('reserves', CashAdjustmentFormSet))
MAX_DRAFT_ID = 9223372036854775807


class CashPlanState:
    """Mutable request state shared by the action helpers."""

    def __init__(self, request, draft, snapshot, reference, data, version):
        self.request = request
        self.user = request.user
        self.draft = draft
        self.snapshot = snapshot
        self.reference = reference
        self.data = data
        self.version = version
        self.errors = []
        self.status = 200
        self.pending = None
        self.pending_reference = ''
        self.comparison = None
        self.result = None
        self.adjustments = None
        self.recaptured = False
        self.form = None
        self.groups = {}

    def replace_snapshot(self, snapshot, reference=None):
        self.snapshot = snapshot
        self.reference = reference or store_capture(self.user, snapshot)

    def build_forms(self):
        _complete_rows(self.data)
        self.form = CashPlanForm(self.data, user=self.user, snapshot=self.snapshot)
        self.groups = {
            prefix: factory(self.data, prefix=prefix, form_kwargs={'user': self.user, 'snapshot': self.snapshot})
            for prefix, factory in GROUPS
        }


def _default_data(snapshot, name=''):
    data = QueryDict('', mutable=True)
    data.update(name=name, cutoff=snapshot['cutoff'], months=str(snapshot['months']))
    data.setlist('accounts', [str(pk) for pk in snapshot['account_ids']])
    for prefix, _factory in GROUPS:
        data.update({
            f'{prefix}-TOTAL_FORMS': '1', f'{prefix}-INITIAL_FORMS': '0',
            f'{prefix}-MIN_NUM_FORMS': '0', f'{prefix}-MAX_NUM_FORMS': '20',
        })
    return data


def _query(inputs):
    result = QueryDict('', mutable=True)
    for key, values in inputs.items():
        result.setlist(key, values)
    return result


def _complete_rows(data):
    # Each row keeps a stable hidden identity and an explicit recurrence.
    for prefix, _factory in GROUPS:
        try:
            count = min(21, int(data.get(f'{prefix}-TOTAL_FORMS', 0)))
        except ValueError:
            count = 0
        for index in range(max(0, count)):
            key = f'{prefix}-{index}'
            if not data.get(key + '-id'):
                data[key + '-id'] = uuid4().hex
            data.setdefault(key + '-recurrence', 'once')


def _inputs(data, form, groups):
    """Return only known fields, with canonical dates and decimals."""
    # CSRF, references and control actions are not portable saved assumptions.
    allowed = set(form.fields)
    for prefix, group in groups.items():
        allowed.update(f'{prefix}-{name}' for name in ('TOTAL_FORMS', 'INITIAL_FORMS', 'MIN_NUM_FORMS', 'MAX_NUM_FORMS'))
        for entry in group:
            allowed.update(entry.add_prefix(name) for name in entry.fields)
    inputs = {key: data.getlist(key) for key in data if key in allowed}
    # Changing language/date preference later must not reinterpret saved assumptions.
    inputs['cutoff'] = [form.cleaned_data['cutoff'].isoformat()]
    for group in groups.values():
        for entry in group:
            for name, value in entry.cleaned_data.items():
                if name in ('date', 'advance_date') and value:
                    inputs[entry.add_prefix(name)] = [value.isoformat()]
                elif name in ('amount', 'advance_amount') and value is not None:
                    inputs[entry.add_prefix(name)] = [format(value, 'f')]
    if len(json.dumps(inputs).encode()) > 65536:
        raise ValidationError(_('This plan has too many input details to save. Reduce the assumptions or selected replacement sources.'))
    return inputs


def _assumptions(form, groups):
    result = {'consumption_targets': form.targets(), 'incomes': [], 'expenses': [], 'reserves': []}
    for prefix, group in groups.items():
        for entry in group:
            if not entry.cleaned_data or entry.cleaned_data.get('DELETE'):
                continue
            if prefix == 'incomes':
                result[prefix].extend(entry.entries())
            else:
                result[prefix].append(entry.entry())
    return result


def _has_assumptions(data):
    """Return whether the submitted plan contains any user hypothesis."""
    if any(key.startswith('target_') and data.get(key, '').strip() for key in data):
        return True
    for prefix, _factory in GROUPS:
        for key in data:
            if key.startswith(prefix + '-') and key.rsplit('-', 1)[-1] in (
                    'label', 'amount', 'date', 'advance_amount', 'advance_date', 'replace_source_keys'):
                if any(value.strip() for value in data.getlist(key)):
                    return True
    return False


def _orphan_keys(data, snapshot):
    valid = {event['source_key'] for event in snapshot['events'] if event['cash_class'] == 'income'}
    return sorted({
        value for key in data
        if key.endswith('-replace_source_keys') and not data.get(key.removesuffix('replace_source_keys') + 'DELETE')
        for value in data.getlist(key) if value not in valid
    })


def _outside_targets(data, snapshot):
    first = snapshot_start(snapshot).strftime('%Y-%m')
    last = snapshot['end_date'][:7]
    return [key for key in data if key.startswith('target_') and data.get(key)
            and not first <= key.removeprefix('target_').replace('_', '-') <= last]


def _same_scope(form, snapshot):
    return (form.cleaned_data['cutoff'].isoformat() == snapshot['cutoff']
            and form.cleaned_data['months'] == snapshot['months']
            and sorted(int(pk) for pk in form.cleaned_data['accounts']) == sorted(snapshot['account_ids']))


def _chart(result):
    """Month-end bars for cash and available money.

    Only month-end values are known while undated targets apply. Bars avoid
    suggesting a daily path between those observations.
    """
    if not result:
        return None
    rows = result['months']
    values = [float(row[key]) for row in rows for key in ('closing', 'available')] + [0.0]
    low, high = min(values), max(values)
    span = max(1.0, high - low)
    top, height = 15.0, 150.0

    def y(value):
        return top + (high - float(value)) / span * height

    slot = 540 / len(rows)
    width = min(28.0, slot / 3)
    zero = y(0)
    bars = []
    for index, row in enumerate(rows):
        center = 40 + slot * index + slot / 2
        for offset, key in ((-width / 2 - 2, 'closing'), (width / 2 + 2, 'available')):
            value = float(row[key])
            y_value = y(value)
            bars.append({
                'kind': key, 'negative': value < 0,
                'x': format(center + offset - width / 2, '.2f'), 'width': format(width, '.2f'),
                'y': format(min(y_value, zero), '.2f'), 'height': format(max(1.0, abs(zero - y_value)), '.2f'),
            })
    labels = [{'x': format(40 + slot * index + slot / 2, '.2f'), 'month': row['month_start']} for index, row in enumerate(rows)]
    return {'zero': format(zero, '.2f'), 'low': low, 'high': high, 'bars': bars, 'labels': labels}


def _context_changes(comparison):
    labels = {
        'accounts': _('Account balances, reserves and exchange evidence'),
        'account_ids': _('Selected accounts'), 'opening_balance': _('Opening cash'),
        'existing_reserve': _('Existing reservations'), 'currency': _('Currency'),
        'cutoff': _('Opening balance date'), 'end_date': _('Plan end'),
        'months': _('Months'), 'missing_currencies': _('Missing exchange rates'),
        'obligations_after_end': _('Invoice debt at plan end'), 'start_month': _('First planned month'),
    }

    def description(field, value):
        if field == 'accounts':
            return '\n'.join(
                f"{row['bank']} · {row['label']} · {row['currency']} {row['native_balance']} · "
                f"{_('Reserve')}: {row['existing_reserve']} · {_('Reference rate')}: {row.get('fx', {}).get('rate') or '—'}"
                for row in (value or []))
        if field == 'account_ids':
            return str(len(value))
        if field == 'obligations_after_end':
            return '\n'.join(f"{row['label']} · {row['currency']} {row['native_amount']}" for row in (value or []))
        if field == 'missing_currencies':
            return ', '.join(value) or str(_('None'))
        return str(value if value is not None else '—')

    return [{'label': labels.get(row['field'], row['field']),
             'before': description(row['field'], row['before']),
             'after': description(row['field'], row['after'])} for row in comparison['context_changed']]


def _load_state(request, pk):
    """Return the initial state, or an error response for an invalid source."""
    draft = None
    if pk:
        draft = get_object_or_404(ScenarioDraft, pk=pk, user=request.user, kind=ScenarioDraft.Kind.CASH_FLOW)
    if request.method == 'GET':
        if draft is None and request.GET.get('new') != '1':
            draft = ScenarioDraft.objects.filter(user=request.user, kind=ScenarioDraft.Kind.CASH_FLOW).first()
        if draft:
            snapshot = draft.payload.get('snapshot', {})
            if draft.payload.get('schema_version') != 1 or snapshot.get('user_id') != request.user.pk:
                return render(request, 'planning/cash_invalid.html',
                              {'errors': [_('This plan has an unsupported snapshot. Start a new plan.')]}, status=400)
            return CashPlanState(request, draft, snapshot, store_capture(request.user, snapshot),
                                 _query(draft.payload['inputs']), draft.updated_at.isoformat())
        try:
            snapshot = capture_snapshot(request.user, clock.today())
        except ValidationError as error:
            return render(request, 'planning/cash_invalid.html', {'errors': error.messages}, status=400)
        return CashPlanState(request, None, snapshot, store_capture(request.user, snapshot), _default_data(snapshot), '')

    preview = request.headers.get('X-Cash-Preview') == '1'
    errors, status = [], 200
    raw_id = request.POST.get('draft_id', '')
    if raw_id:
        # Bound before integer conversion and ORM preparation: oversized form
        # values must fail as input, not overflow a database key.
        if not raw_id.isascii() or not raw_id.isdecimal() or len(raw_id) > 19 or not 0 < int(raw_id) <= MAX_DRAFT_ID:
            return HttpResponseBadRequest()
        draft = ScenarioDraft.objects.filter(pk=int(raw_id), user=request.user, kind=ScenarioDraft.Kind.CASH_FLOW).first()
        if not draft:
            errors.append(_('This saved plan is no longer available. Your inputs have not been saved.'))
            status = 409
    reference = request.POST.get('snapshot', '')
    try:
        snapshot = load_capture(reference, request.user)
    except ValidationError as error:
        if preview:
            return JsonResponse({'valid': False, 'reauthorize': True, 'errors': error.messages}, status=400)
        return render(request, 'planning/cash_invalid.html', {'errors': error.messages}, status=400)
    state = CashPlanState(request, draft, snapshot, reference, request.POST.copy(), request.POST.get('version', ''))
    state.errors.extend(errors)
    state.status = status
    return state


def _add_row(state, action):
    key = action.removeprefix('add_') + '-TOTAL_FORMS'
    try:
        state.data[key] = str(min(20, max(1, int(state.data.get(key, 1))) + 1))
    except ValueError:
        state.data[key] = '1'


def _review_sources(state, action):
    """Refresh is a review step; it never saves or silently rebases a plan."""
    form = state.form
    if not form.is_valid():
        return
    data = state.data
    try:
        if action == 'apply_refresh':
            pending = load_capture(data.get('pending_snapshot', ''), state.user)
        else:
            pending = capture_snapshot(state.user, form.cleaned_data['cutoff'], form.cleaned_data['months'],
                                       [int(pk) for pk in form.cleaned_data['accounts']], state.snapshot['currency'])
    except ValidationError as error:
        state.errors.extend(error.messages)
        return
    orphaned = _orphan_keys(data, pending)
    outside = _outside_targets(data, pending)
    if action == 'refresh':
        state.pending = pending
        state.pending_reference = store_capture(state.user, pending)
        state.comparison = compare_snapshots(state.snapshot, pending)
        return
    if orphaned and data.get('resolve_removed') != 'on':
        state.errors.append(_('Some replaced income sources disappeared. Explicitly release those references before applying the update.'))
    elif outside and data.get('resolve_targets') != 'on':
        state.errors.append(_('Some monthly targets fall outside the new period. Explicitly remove them before applying the update.'))
    else:
        for key in list(data):
            if key.endswith('-replace_source_keys'):
                data.setlist(key, [value for value in data.getlist(key) if value not in orphaned])
        for key in outside:
            del data[key]
        state.replace_snapshot(pending, data.get('pending_snapshot'))
        state.build_forms()
        return
    # A rejected apply keeps the review visible with the same pending capture.
    state.pending = pending
    state.pending_reference = data.get('pending_snapshot', '')
    state.comparison = compare_snapshots(state.snapshot, pending)


def _calculate(state):
    form, groups = state.form, state.groups
    valid = form.is_valid()
    for group in groups.values():
        valid = group.is_valid() and valid
    if valid and not _same_scope(form, state.snapshot):
        if state.draft is None and not state.pending and not _has_assumptions(state.data):
            # A new plan without hypotheses has nothing to protect. Capture the
            # requested scope directly instead of requiring a review step.
            try:
                snapshot = capture_snapshot(state.user, form.cleaned_data['cutoff'], form.cleaned_data['months'],
                                            [int(pk) for pk in form.cleaned_data['accounts']], state.snapshot['currency'])
            except ValidationError as error:
                state.errors.extend(error.messages)
                return False
            state.replace_snapshot(snapshot)
            state.recaptured = True
            state.build_forms()
            return _calculate(state)
        state.errors.append(_('The date, months or accounts changed. Review updated sources before calculating this scope.'))
    elif valid:
        try:
            state.adjustments = _assumptions(form, groups)
            state.result = calculate_cash_flow(state.snapshot, state.adjustments)
        except ValidationError as error:
            state.errors.extend(error.messages)
    if not valid:
        state.errors.extend(error for field_errors in form.errors.values() for error in field_errors)
        for group in groups.values():
            state.errors.extend(group.non_form_errors())
            for item in group:
                state.errors.extend(error for field_errors in item.errors.values() for error in field_errors)
    return valid and state.result is not None and not state.errors


def _save(state):
    """Persist the private draft or record a recoverable error; never post records."""
    form = state.form
    try:
        saved_inputs = _inputs(state.data, form, state.groups)
    except ValidationError as error:
        state.errors.extend(error.messages)
        return None
    name = form.cleaned_data['name'].strip()
    if not name:
        form.add_error('name', _('Name this plan before saving.'))
        state.errors.append(_('Name this plan before saving.'))
        return None
    payload = {'schema_version': 1, 'calculation_version': 1, 'inputs': saved_inputs, 'snapshot': state.snapshot,
               'adjustments': state.adjustments, 'complete': state.result['complete']}
    with transaction.atomic():
        draft = state.draft
        if draft:
            draft = ScenarioDraft.objects.select_for_update().filter(
                pk=draft.pk, user=state.user, kind=ScenarioDraft.Kind.CASH_FLOW).first()
        if state.draft and (not draft or draft.updated_at.isoformat() != state.version):
            state.errors.append(_('This plan was changed in another tab. Your inputs are preserved here; reopen the saved plan before overwriting it.'))
            state.status = 409
            return None
        draft = draft or ScenarioDraft(user=state.user, kind=ScenarioDraft.Kind.CASH_FLOW)
        draft.name, draft.payload = name, payload
        draft.save()
    messages.success(state.request, _('Cash plan saved. No financial records were changed.'))
    return redirect('planning:cash_draft', pk=draft.pk)


def _dated(value):
    return date.fromisoformat(value) if isinstance(value, str) else value


def _context(state, valid):
    request, snapshot, result, form = state.request, state.snapshot, state.result if valid else None, state.form
    captured_at = snapshot.get('captured_at')
    captured = timezone.localtime(datetime.fromisoformat(captured_at)) if captured_at else None
    context = {
        'section': 'cash_flow', 'form': form, 'draft': state.draft,
        'groups': [{'prefix': prefix, 'label': label, 'formset': state.groups[prefix]}
                   for prefix, label in (('incomes', _('Net income')), ('expenses', _('Extra expenses')), ('reserves', _('Reserve additions')))],
        'draft_identifier': request.POST.get('draft_id', '') if request.method == 'POST' else (state.draft.pk if state.draft else ''),
        'version': state.version, 'snapshot': snapshot, 'snapshot_token': state.reference,
        'result': result, 'errors': list(dict.fromkeys(state.errors)), 'valid': valid,
        'pending_snapshot': state.pending_reference, 'comparison': state.comparison,
        'orphaned': _orphan_keys(state.data, state.pending) if state.pending else [],
        'chart_data': _chart(result), 'captured_at': captured,
        # A saved plan keeps old evidence on purpose. Make its age explicit.
        'capture_is_old': bool(captured and clock.local_date(captured) < clock.today()),
        'cutoff_date': date.fromisoformat(snapshot['cutoff']), 'end_date': date.fromisoformat(snapshot['end_date']),
        'source_events': [{**event, 'display_date': date.fromisoformat(event['date']) if event['date'] else None}
                          for event in snapshot['events']],
    }
    context['outside_targets'] = ([{'month': key.removeprefix('target_').replace('_', '-'), 'amount': state.data.get(key)}
                                   for key in _outside_targets(state.data, state.pending)] if state.pending else [])
    context['context_changes'] = _context_changes(state.comparison) if state.comparison else []
    if result:
        for event in result['daily']:
            event['display_date'] = date.fromisoformat(event['date']) if event['date'] else None
        for row in result['months']:
            row['first_shortage_date'] = _dated(row.get('first_shortage_date'))
        result['summary']['first_shortage_date'] = _dated(result['summary']['first_shortage_date'])
    context['field_errors'] = [
        {'id': bound.id_for_label, 'name': bound.html_name, 'label': bound.label, 'errors': bound.errors}
        for entry in [form] + [entry for group in state.groups.values() for entry in group]
        for bound in entry if bound.errors and not bound.is_hidden
    ]
    linked = {str(error) for field in context['field_errors'] for error in field['errors']}
    context['global_errors'] = [error for error in context['errors'] if str(error) not in linked]
    return context


@login_required
@require_http_methods(['GET', 'POST'])
def workspace(request, pk=None):
    state = _load_state(request, pk)
    if not isinstance(state, CashPlanState):
        return state
    preview = request.method == 'POST' and request.headers.get('X-Cash-Preview') == '1'
    action = 'calculate' if preview or request.method == 'GET' else request.POST.get('action', 'calculate')
    if action.startswith('add_') and action.removeprefix('add_') in dict(GROUPS):
        _add_row(state, action)
    state.build_forms()
    if action in ('refresh', 'apply_refresh'):
        _review_sources(state, action)
    valid = _calculate(state)
    if action == 'save' and valid:
        response = _save(state)
        if response:
            return response
        valid = False
    context = _context(state, valid)
    if preview:
        payload = {'valid': valid, 'errors': context['errors'],
                   'html': render_to_string('planning/_cash_results.html', context, request=request)}
        if state.recaptured:
            # Targets were empty, so replacing their month fields loses no input.
            payload.update(snapshot=state.reference, fingerprint=state.snapshot['fingerprint'],
                           sources_html=render_to_string('planning/_cash_sources.html', context, request=request),
                           targets_html=render_to_string('planning/_cash_targets.html', context, request=request))
        return JsonResponse(payload, status=state.status)
    return render(request, 'planning/cash_flow.html', context, status=state.status)
