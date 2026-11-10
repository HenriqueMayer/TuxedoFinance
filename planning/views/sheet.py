# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The Sheet tab: a month-by-month simulation (docs/apps/planning.md#sheet).

Each request captures the live sources in memory. A GET and a preview write
nothing; only the ``save`` action writes, one ``ScenarioDraft``. No action
changes a financial record.
"""
from decimal import Decimal
import json
from uuid import uuid4

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.db import transaction
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.formats import number_format
from django.utils.translation import gettext as _
from django.views.decorators.http import require_http_methods

from banking.models import BankAccount, CreditCard
from core import clock
from planning.cash_engine import capture_snapshot, snapshot_start
from planning.sheet import CLT_AMOUNTS, MANUAL_PREFIX, MAX_MANUAL, compose, display, empty_changes, known_changes, parse_amount
from sandbox import scenarios
from sandbox.models import ScenarioDraft
from transactions.models import Transaction
from transactions.services import read_ledger_state

DEFAULT_MONTHS = 6
MONTH_CHOICES = (3, 6, 12)
MAX_PAYLOAD_BYTES = 262144
PREVIEW_HEADER = 'X-Sheet-Preview'


def _months(values):
    raw = values.get('months', '')
    return int(raw) if raw in {str(item) for item in MONTH_CHOICES} else DEFAULT_MONTHS


def _capture(user, months):
    accounts = sorted(BankAccount.objects.filter(user=user, planning_enabled=True).values_list('pk', flat=True))
    return capture_snapshot(user, clock.today(), months, accounts)


def _names(user, snapshot):
    """Return the name of each source, without the month that an event label can carry."""
    transactions, cards = set(), set()
    for event in snapshot['events']:
        kind, _sep, rest = event['source_key'].partition(':')
        identifier = rest.split(':', 1)[0]
        if identifier.isdecimal():
            (transactions if kind == 'transaction' else cards if kind == 'card' else set()).add(int(identifier))
    names = {f'transaction:{pk}': title for pk, title in
             Transaction.objects.filter(user=user, pk__in=transactions).values_list('pk', 'title')}
    names.update({f'card:{pk}': name for pk, name in
                  CreditCard.objects.filter(user=user, pk__in=cards).values_list('pk', 'name')})
    return names


def _owned_draft(user, raw):
    if not str(raw or '').isdecimal():
        return None
    return ScenarioDraft.objects.filter(pk=int(raw), user=user, kind=ScenarioDraft.Kind.SHEET).first()


def _posted_clt(data, changes, errors):
    for key in data.getlist('clt_keys'):
        config = {}
        for name in CLT_AMOUNTS:
            try:
                amount = parse_amount(data.get(f'clt|{key}|{name}', ''))
            except ValueError:
                errors.append(_('Enter a valid amount in the CLT salary fields.'))
                amount = None
            config[name] = '' if amount is None else format(amount, 'f')
        dependents = data.get(f'clt|{key}|dependents', '').strip()
        if dependents and not (dependents.isdecimal() and int(dependents) <= 99):
            errors.append(_('Enter between 0 and 99 dependents.'))
            dependents = ''
        config['dependents'] = dependents
        changes['clt'][key] = config


def _posted_structure(data, errors):
    """Return the manual rows and the CLT configurations of a POST, without the cells."""
    changes = empty_changes()
    for identifier in data.getlist('manual')[:MAX_MANUAL]:
        if identifier.isalnum():
            changes['manual'].append({
                'id': identifier, 'label': data.get(f'manual_label|{identifier}', '').strip()[:120],
                'section': 'income' if data.get(f'manual_section|{identifier}') == 'income' else 'expense'})
    _posted_clt(data, changes, errors)
    return changes


def _apply_action(action, changes):
    """Apply a native row action. It returns whether the action changed the rows."""
    add = {'add_income': 'income', 'add_expense': 'expense', 'add_clt': 'income'}.get(action)
    if add and len(changes['manual']) < MAX_MANUAL:
        identifier = uuid4().hex
        label = _('CLT salary') if action == 'add_clt' else ''
        changes['manual'].append({'id': identifier, 'label': label, 'section': add})
        if action == 'add_clt':
            changes['clt'][MANUAL_PREFIX + identifier] = {}
        return True
    verb, _sep, key = action.partition('|')
    if verb == 'remove' and key.startswith(MANUAL_PREFIX):
        changes['manual'] = [item for item in changes['manual'] if MANUAL_PREFIX + item['id'] != key]
        changes['clt'].pop(key, None)
        return True
    if verb == 'clt_on' and key not in changes['clt']:
        changes['clt'][key] = {}
        return True
    if verb == 'clt_off':
        changes['clt'].pop(key, None)
        return True
    return False


def _posted_bases(data):
    """Return the base values that the page showed, so a stale base is not read as a change."""
    try:
        bases = json.loads(data.get('bases') or '{}')
    except ValueError:
        return {}
    return bases if isinstance(bases, dict) else {}


def _read_cells(data, sheet, changes, errors):
    """Add the typed cells to ``changes``; return the text of the invalid cells."""
    shown, invalid = _posted_bases(data), {}
    for row in sheet.rows:
        for cell in row.cells:
            if cell.locked or cell.field_name not in data:
                continue
            raw = data.get(cell.field_name, '')
            try:
                amount = parse_amount(raw)
            except ValueError:
                invalid[cell.field_name] = raw
                errors.append(_('%(row)s, %(month)s: enter a valid amount.') % {'row': row.label, 'month': cell.month})
                continue
            if amount is None:
                continue
            try:
                was_shown = Decimal(str(shown[cell.field_name]))
            except (KeyError, ArithmeticError, ValueError):
                was_shown = cell.base
            if amount != was_shown and amount != cell.base:
                changes['cells'].setdefault(row.key, {})[cell.month] = format(amount, 'f')
    return invalid


def _preview_payload(sheet, errors):
    def money(value):
        return number_format(value, 2, force_grouping=True)

    clt_rows = {
        row.key: {'cells': {cell.field_name: {'base': cell.base_text, 'value': display(cell.value), 'changed': cell.changed}
                            for cell in row.cells},
                  'net': money(row.clt['net']) if row.clt else '', 'inss': money(row.clt['inss']) if row.clt else '',
                  'irrf': money(row.clt['irrf']) if row.clt else ''}
        for row in sheet.rows if row.clt_config is not None}
    return {'valid': not errors, 'errors': list(dict.fromkeys(str(item) for item in errors)),
            'warnings': [str(item) for item in sheet.warnings], 'bases': sheet.bases(),
            'totals': [{'month': row['month'], 'opening': money(row['opening']), 'income': money(row['income']),
                        'expense': money(row['expense']), 'closing': money(row['closing']),
                        'negative': row['closing'] < 0} for row in sheet.totals],
            'clt': clt_rows}


def _saved(user):
    rows = list(ScenarioDraft.objects.filter(user=user))
    return ([row for row in rows if row.kind == ScenarioDraft.Kind.SHEET],
            [row for row in rows if row.kind != ScenarioDraft.Kind.SHEET])


def _render(request, sheet, months, draft, name, revision, errors, notices, status=200, open_clt=None):
    sheets, archived = _saved(request.user)
    return render(request, 'planning/sheet.html', {
        'section': 'sheet', 'sheet': sheet, 'months_count': months, 'month_choices': MONTH_CHOICES, 'draft': draft,
        'name': name, 'revision': revision, 'errors': list(dict.fromkeys(str(item) for item in errors)),
        'notices': notices, 'bases_json': json.dumps(sheet.bases(), separators=(',', ':')) if sheet else '{}',
        'saved_sheets': sheets, 'archived': archived, 'open_clt': open_clt,
        'income_rows': sheet.section('income') if sheet else [], 'expense_rows': sheet.section('expense') if sheet else [],
        'income_title': _('Income'), 'expense_title': _('Expenses'),
        'column_count': len(sheet.months) + 1 if sheet else 1,
    }, status=status)


def _store(request, draft, name, revision, months, snapshot, changes, errors):
    """Save a sheet. Return a redirect, or ``None`` with the reason in ``errors``; 409 sets ``stale``."""
    if not name:
        errors.append(_('Name this simulation before saving.'))
        return None, 200
    payload = {'schema_version': 1, 'calculation_version': 1, 'inputs': {}, 'months': months, 'changes': changes}
    if len(json.dumps(payload).encode()) > MAX_PAYLOAD_BYTES:
        errors.append(_('This simulation has too many changes to save.'))
        return None, 200
    with transaction.atomic():
        if draft is None:
            draft = ScenarioDraft.objects.create(
                user=request.user, kind=ScenarioDraft.Kind.SHEET, name=name[:120], payload=payload, schema_version=1,
                revision=1, base_month=snapshot_start(snapshot))
        else:
            current = ScenarioDraft.objects.select_for_update().filter(pk=draft.pk, user=request.user).first()
            if current is None or str(current.revision) != revision:
                errors.append(_('This simulation was changed in another tab. Your values are kept here; reopen it '
                                'before you save again.'))
                return None, 409
            current.name, current.payload = name[:120], payload
            current.revision += 1
            current.base_month = snapshot_start(snapshot)
            current.save()
            draft = current
    messages.success(request, _('Simulation saved. No financial records were changed.'))
    return redirect(f"{reverse('planning:sheet')}?draft={draft.pk}&months={months}"), 200


def _capture_failure(request, months, error):
    if request.headers.get(PREVIEW_HEADER) == '1':
        return JsonResponse({'valid': False, 'errors': error.messages}, status=400)
    return _render(request, None, months, None, '', '', error.messages, [], status=400)


def _open(request, months, draft):
    notices, changes = [], empty_changes()
    try:
        snapshot = _capture(request.user, months)
    except ValidationError as error:
        return _capture_failure(request, months, error)
    names = _names(request.user, snapshot)
    if not snapshot['accounts']:
        return _render(request, None, months, draft, '', '', [], [])
    if draft is not None:
        try:
            changes = scenarios.load(draft)['changes']
        except ValidationError as error:
            return _render(request, compose(snapshot, changes, names), months, None, '', '', error.messages, [])
        changes, removed = known_changes(changes, compose(snapshot, {**changes, 'cells': {}}, names))
        if removed:
            notices.append(_('Some saved changes no longer apply to the current months and records.'))
    return _render(request, compose(snapshot, changes, names), months, draft, draft.name if draft else '',
                   str(draft.revision) if draft else '', [], notices)


@login_required
@require_http_methods(['GET', 'HEAD', 'POST'])
def sheet(request):
    user = request.user
    read_ledger_state(user)
    if request.method != 'POST':
        return _open(request, _months(request.GET), _owned_draft(user, request.GET.get('draft')))
    data = request.POST
    months = _months(data)
    draft = _owned_draft(user, data.get('draft'))
    preview = request.headers.get(PREVIEW_HEADER) == '1'
    action = 'calculate' if preview else data.get('action', 'calculate')
    errors = []
    try:
        snapshot = _capture(user, months)
    except ValidationError as error:
        return _capture_failure(request, months, error)
    if not snapshot['accounts']:
        return _render(request, None, months, draft, '', '', [], [])
    names = _names(user, snapshot)
    changes = _posted_structure(data, errors)
    invalid = _read_cells(data, compose(snapshot, changes, names), changes, errors)
    _apply_action(action, changes)
    result = compose(snapshot, changes, names, invalid)
    if preview:
        return JsonResponse(_preview_payload(result, errors))
    name, revision, status = data.get('name', '').strip(), data.get('revision', ''), 200
    if action == 'save' and not errors:
        response, status = _store(request, draft, name, revision, months, snapshot, changes, errors)
        if response is not None:
            return response
    return _render(request, result, months, draft, name, revision, errors, [], status=status,
                   open_clt=action.partition('|')[2] if action.startswith('clt_on') else None)
