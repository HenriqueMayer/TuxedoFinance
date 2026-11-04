# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Next months: the live baseline and its what-if changes (docs/apps/planning.md#next-months).

The page handles one GET and four explicit POST actions:

* ``calculate`` (also the JavaScript preview, with the ``X-Cash-Preview``
  header) calculates only;
* ``add_<group>`` adds one native formset row;
* ``use_target`` fills the empty monthly spending fields with the spending
  target of each month;
* ``save`` stores a new what-if scenario after the fingerprint check.

Every request captures the sources again in memory (decision D4-08). No
request writes a ``CashCapture`` row, and only ``save`` writes, one
``ScenarioDraft``. The form carries the plan fingerprint of the projection
that the person saw: the capture fingerprint together with the baseline
earmarks (see ``plan_fingerprint``). A Save with another plan fingerprint shows
the current projection for review with HTTP 409 and saves nothing.

``WhatIf`` holds the shared request state. The saved scenario views in
``planning.views.scenarios`` use it too.
"""
from datetime import date, datetime
import hashlib
import json
from uuid import uuid4

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.db import transaction
from django.http import JsonResponse, QueryDict
from django.shortcuts import redirect, render
from django.template.loader import render_to_string
from django.utils import timezone
from django.utils.translation import gettext as _
from django.views.decorators.http import require_http_methods

from banking.models import BankAccount
from core import clock
from planning.cash_engine import (
    account_checks, calculate_cash_flow, capture_snapshot, plan_months, snapshot_start)
from planning.cash_forms import CashAdjustmentFormSet, CashIncomeFormSet, MonthsForm, MonthsScopeForm
from planning.months import PLAN_RESERVE_PREFIX, PlanReserves, month_rows, plan_reserves
from planning.plan_settings import effective_target
from queries.reader import FinanceReader
from queries.valuation import convert_or_missing
from sandbox.models import ScenarioDraft
from transactions.services import read_ledger_state

GROUPS = (('incomes', CashIncomeFormSet), ('expenses', CashAdjustmentFormSet), ('reserves', CashAdjustmentFormSet))
GROUP_FIELDS = ('label', 'amount', 'date', 'advance_amount', 'advance_date', 'replace_source_keys')
DEFAULT_MONTHS = 6
MAX_INPUT_BYTES = 65536


def group_labels():
    return {'incomes': _('Net income'), 'expenses': _('Extra expenses'), 'reserves': _('Earmark additions')}


def query(inputs):
    """Return a mutable ``QueryDict`` of saved inputs (``{name: [values]}``)."""
    result = QueryDict('', mutable=True)
    for key, values in inputs.items():
        result.setlist(key, values)
    return result


def planning_account_ids(user):
    """Return the default accounts of Next months: the accounts in planning (D4-05)."""
    return sorted(BankAccount.objects.filter(user=user, planning_enabled=True).values_list('pk', flat=True))


def plan_fingerprint(snapshot, reserves):
    """Return the fingerprint of a projection: the capture and its baseline earmarks.

    The capture fingerprint does not include the goal plans. A change of a
    goal contribution changes the baseline earmarks, so it must also change
    the fingerprint that Save compares (D4-08).
    """
    earmarks = json.dumps(list(reserves.entries), sort_keys=True, default=str)
    return hashlib.sha256(f"{snapshot['fingerprint']}|{earmarks}".encode()).hexdigest()


def default_data(snapshot, fingerprint):
    """Return the bound data of a new what-if form for ``snapshot``."""
    data = QueryDict('', mutable=True)
    data.update(name='', months=str(snapshot['months']), fingerprint=fingerprint)
    data.setlist('accounts', [str(pk) for pk in snapshot['account_ids']])
    for prefix, _factory in GROUPS:
        data.update({
            f'{prefix}-TOTAL_FORMS': '1', f'{prefix}-INITIAL_FORMS': '0',
            f'{prefix}-MIN_NUM_FORMS': '0', f'{prefix}-MAX_NUM_FORMS': '20',
        })
    return data


def prefill_income(data, values):
    """Fill the first income row from a calculator link (``income_amount``, ``income_date``).

    The values only fill fields. The form validates them like typed input.
    """
    amount, day = values.get('income_amount', '').strip(), values.get('income_date', '').strip()
    if not amount:
        return False
    data['incomes-0-label'] = _('Net salary')
    data['incomes-0-amount'] = amount[:20]
    data['incomes-0-date'] = day[:10]
    data['incomes-0-recurrence'] = 'monthly'
    return True


def complete_rows(data):
    """Give each row a stable hidden identity and an explicit recurrence."""
    for prefix, _factory in GROUPS:
        try:
            count = min(21, int(data.get(f'{prefix}-TOTAL_FORMS', 0)))
        except ValueError:
            count = 0
        for index in range(max(0, count)):
            key = f'{prefix}-{index}'
            # The baseline earmarks own their prefix; a what-if row never takes it.
            if not data.get(key + '-id') or data.get(key + '-id', '').startswith(PLAN_RESERVE_PREFIX):
                data[key + '-id'] = uuid4().hex
            data.setdefault(key + '-recurrence', 'once')


def has_assumptions(data):
    """Return whether the data holds a what-if change."""
    if any(key.startswith('target_') and data.get(key, '').strip() for key in data):
        return True
    return any(
        key.startswith(prefix + '-') and key.rsplit('-', 1)[-1] in GROUP_FIELDS
        and not data.get(key.rsplit('-', 1)[0] + '-DELETE')
        and any(value.strip() for value in data.getlist(key))
        for prefix, _factory in GROUPS for key in data)


def orphan_keys(data, snapshot):
    """Return the selected replacement income keys that ``snapshot`` does not have."""
    valid = {event['source_key'] for event in snapshot['events'] if event['cash_class'] == 'income'}
    return sorted({
        value for key in data
        if key.endswith('-replace_source_keys') and not data.get(key.removesuffix('replace_source_keys') + 'DELETE')
        for value in data.getlist(key) if value not in valid
    })


def outside_targets(data, snapshot):
    """Return the monthly spending fields with a value outside the months of ``snapshot``."""
    months = {month.strftime('%Y_%m') for month in plan_months(snapshot)}
    return sorted(key for key in data if key.startswith('target_') and data.get(key, '').strip()
                  and key.removeprefix('target_') not in months)


def rebase(data, snapshot):
    """Remove the inputs that ``snapshot`` cannot hold; return the notices.

    A replacement link to an income that is no longer captured is released
    (the hypothetical income stays). A monthly spending value outside the new
    months is removed.
    """
    notices = []
    orphaned = orphan_keys(data, snapshot)
    if orphaned:
        for key in list(data):
            if key.endswith('-replace_source_keys'):
                data.setlist(key, [value for value in data.getlist(key) if value not in orphaned])
        notices.append(_('Some replaced incomes are no longer in your records. Their replacement links were '
                         'released; the what-if incomes stay.'))
    outside = outside_targets(data, snapshot)
    if outside:
        for key in outside:
            del data[key]
        notices.append(_('Some monthly spending values were outside the new months and were removed.'))
    return notices


def live_reserves(reader, snapshot):
    """Return the baseline ``PlanReserves`` of ``snapshot`` from the current goal plans."""
    currency = snapshot['currency']

    def convert(amount, from_currency):
        return convert_or_missing(reader.for_currency(currency).conversion, amount, from_currency, reader.today, set())

    return plan_reserves(reader.goals(), snapshot_start(snapshot), snapshot['months'], currency=currency,
                         cutoff=date.fromisoformat(snapshot['cutoff']), convert=convert)


def frozen_reserves(entries):
    """Return the ``PlanReserves`` of the baseline earmarks that a scenario saved."""
    return PlanReserves(tuple(entries), {}, ())


def capture(user, months=DEFAULT_MONTHS, account_ids=None):
    """Capture the live sources from today, in memory only."""
    return capture_snapshot(user, clock.today(), months,
                            planning_account_ids(user) if account_ids is None else account_ids)


def scope_from(data, user):
    """Return ``(months, account_ids)`` of posted data, or the defaults when the data is not valid."""
    form = MonthsScopeForm(data, user=user)
    if form.is_valid():
        return form.scope()
    return DEFAULT_MONTHS, None


class WhatIf:
    """The what-if state of one request on one snapshot.

    ``basis`` is ``live`` (Next months), ``saved`` (the frozen snapshot of a
    scenario) or ``current`` (a scenario on a new capture).
    """

    def __init__(self, request, snapshot, data, reserves, *, basis='live', draft=None):
        self.request = request
        self.user = request.user
        self.snapshot = snapshot
        self.data = data
        self.reserves = reserves
        self.fingerprint = plan_fingerprint(snapshot, reserves)
        self.basis = basis
        self.draft = draft
        self.errors = []
        self.notices = []
        self.status = 200
        self.result = self.baseline = None
        self.checks = self.baseline_checks = {}
        self.adjustments = None
        self.review = False
        self.form = None
        self.groups = {}

    def build_forms(self):
        complete_rows(self.data)
        kwargs = {'user': self.user, 'snapshot': self.snapshot}
        self.form = MonthsForm(self.data, **kwargs)
        self.groups = {prefix: factory(self.data, prefix=prefix, form_kwargs=kwargs) for prefix, factory in GROUPS}

    def add_row(self, action):
        key = action.removeprefix('add_') + '-TOTAL_FORMS'
        try:
            self.data[key] = str(min(20, max(1, int(self.data.get(key, 1))) + 1))
        except ValueError:
            self.data[key] = '1'

    def use_target(self):
        """Fill each empty monthly spending field with the spending target of its month."""
        filled = False
        for month in plan_months(self.snapshot):
            key = 'target_' + month.strftime('%Y_%m')
            if self.data.get(key, '').strip():
                continue
            target = effective_target(self.user, month)
            if target is None:
                continue
            if target.currency != self.snapshot['currency']:
                self.notices.append(_('A spending target in another currency was not used.'))
                continue
            self.data[key] = format(target.amount, 'f')
            filled = True
        if not filled and not self.notices:
            self.notices.append(_('No spending target applies to the empty months.'))

    def assumptions(self):
        result = {'consumption_targets': self.form.targets(), 'incomes': [], 'expenses': [], 'reserves': []}
        for prefix, group in self.groups.items():
            for entry in group:
                if not entry.cleaned_data or entry.cleaned_data.get('DELETE'):
                    continue
                if prefix == 'incomes':
                    result[prefix].extend(entry.entries())
                else:
                    result[prefix].append(entry.entry())
        return result

    def calculate(self):
        valid = self.form.is_valid()
        for group in self.groups.values():
            valid = group.is_valid() and valid
        if valid:
            try:
                baseline_adjustments = {'reserves': list(self.reserves.entries)}
                self.baseline = calculate_cash_flow(self.snapshot, baseline_adjustments)
                self.baseline_checks = account_checks(self.snapshot, self.baseline)
                user = self.assumptions()
                self.adjustments = {**user, 'reserves': list(self.reserves.entries) + user['reserves']}
                if has_assumptions(self.data):
                    self.result = calculate_cash_flow(self.snapshot, self.adjustments)
                    self.checks = account_checks(self.snapshot, self.result)
                else:
                    self.result, self.checks = self.baseline, self.baseline_checks
            except ValidationError as error:
                self.errors.extend(error.messages)
        else:
            self.errors.extend(error for errors in self.form.errors.values() for error in errors)
            for group in self.groups.values():
                self.errors.extend(group.non_form_errors())
                for item in group:
                    self.errors.extend(error for errors in item.errors.values() for error in errors)
        return valid and self.result is not None and not self.errors

    def inputs(self):
        """Return the portable saved inputs: known fields with ISO dates and plain decimals."""
        form, groups = self.form, self.groups
        allowed = set(form.fields)
        for prefix, group in groups.items():
            allowed.update(f'{prefix}-{name}' for name in ('TOTAL_FORMS', 'INITIAL_FORMS', 'MIN_NUM_FORMS', 'MAX_NUM_FORMS'))
            for entry in group:
                allowed.update(entry.add_prefix(name) for name in entry.fields)
        inputs = {key: self.data.getlist(key) for key in self.data if key in allowed}
        for group in groups.values():
            for entry in group:
                for name, value in entry.cleaned_data.items():
                    if name in ('date', 'advance_date') and value:
                        inputs[entry.add_prefix(name)] = [value.isoformat()]
                    elif name in ('amount', 'advance_amount') and value is not None:
                        inputs[entry.add_prefix(name)] = [format(value, 'f')]
        if len(json.dumps(inputs).encode()) > MAX_INPUT_BYTES:
            raise ValidationError(_('This scenario has too many input details to save. Reduce the changes or the '
                                    'selected replacement incomes.'))
        return inputs

    def payload(self):
        return {'schema_version': 1, 'calculation_version': 1, 'inputs': self.inputs(), 'snapshot': self.snapshot,
                'adjustments': self.adjustments, 'complete': self.result['complete']}

    def fingerprint_changed(self):
        """Return whether the posted fingerprint differs from the projection of this request.

        A difference starts the review: the page shows the current
        projection with HTTP 409, and the form takes the new fingerprint, so
        a second Save stores what the person reviewed.
        """
        if self.data.get('fingerprint', '') == self.fingerprint:
            return False
        self.data['fingerprint'] = self.fingerprint
        self.review = True
        self.status = 409
        self.errors.append(_('Your records changed after this projection was shown. Review the current '
                             'projection, then save again.'))
        return True

    def show_current(self):
        """Give the form the fingerprint of the projection that this response shows.

        A native Recalculate, Add or Use spending target shows the current
        projection, as the JavaScript preview does. The next Save then
        compares against what the person saw, without an extra review.
        """
        self.data['fingerprint'] = self.fingerprint

    def named(self):
        name = self.form.cleaned_data.get('name', '').strip()
        if not name:
            self.form.add_error('name', _('Name this scenario before saving.'))
            self.errors.append(_('Name this scenario before saving.'))
        return name

    def context(self, valid):
        snapshot = self.snapshot
        result = self.result if valid else None
        captured_at = snapshot.get('captured_at')
        captured = timezone.localtime(datetime.fromisoformat(captured_at)) if captured_at else None
        has_whatifs = has_assumptions(self.data)
        rows = month_rows(result, self.checks, self.baseline if has_whatifs else None,
                          self.baseline_checks) if result else ()
        shortages = sorted((check.first_shortage_date, check.label, check.first_shortage_amount, row.month)
                           for row in rows for check in row.shortages)
        labels = group_labels()
        context = {
            'section': 'months', 'basis': self.basis, 'draft': self.draft, 'form': self.form,
            # A group with a change stays open after a native submit.
            'groups': [{'prefix': prefix, 'label': labels[prefix], 'formset': self.groups[prefix],
                        'has_values': self.group_has_values(prefix)} for prefix, _factory in GROUPS],
            'snapshot': snapshot, 'fingerprint': self.data.get('fingerprint', ''),
            'source_fingerprint': self.fingerprint, 'result': result,
            'rows': rows, 'final': rows[-1] if rows else None, 'has_whatifs': has_whatifs,
            'whatif_count': self.whatif_count(), 'first_shortage': shortages[0] if shortages else None,
            'valid': valid, 'errors': list(dict.fromkeys(str(error) for error in self.errors)),
            'notices': list(dict.fromkeys(str(notice) for notice in self.notices)),
            'review': self.review, 'captured_at': captured,
            'capture_is_old': bool(captured and clock.local_date(captured) < clock.today()),
            'cutoff_date': date.fromisoformat(snapshot['cutoff']),
            'end_date': date.fromisoformat(snapshot['end_date']),
            'reserves_missing': self.reserves.missing,
            'revision': self.data.get('revision', ''),
            'preview_post': self.request.method == 'POST',
            # Accounts that exist but are not selected need another setup step than no account.
            'has_bank_accounts': not snapshot['accounts'] and BankAccount.objects.filter(user=self.user).exists(),
        }
        context['field_errors'] = [
            {'id': bound.id_for_label, 'name': bound.html_name, 'label': bound.label, 'errors': bound.errors}
            for entry in [self.form] + [entry for group in self.groups.values() for entry in group]
            for bound in entry if bound.errors and not bound.is_hidden
        ]
        linked = {str(error) for field in context['field_errors'] for error in field['errors']}
        context['global_errors'] = [error for error in context['errors'] if error not in linked]
        if result:
            context['dated_events'] = [
                {**event, 'display_date': date.fromisoformat(event['date']) if event['date'] else None}
                for event in result['daily']]
        return context

    def group_has_values(self, prefix):
        return any(key.startswith(prefix + '-') and key.rsplit('-', 1)[-1] in GROUP_FIELDS
                   and any(value.strip() for value in self.data.getlist(key)) for key in self.data)

    def whatif_count(self):
        count = sum(1 for key in self.data if key.startswith('target_') and self.data.get(key, '').strip())
        for prefix, _factory in GROUPS:
            try:
                total = min(20, int(self.data.get(f'{prefix}-TOTAL_FORMS', 0)))
            except ValueError:
                total = 0
            count += sum(1 for index in range(total)
                         if not self.data.get(f'{prefix}-{index}-DELETE')
                         and any(value.strip() for name in GROUP_FIELDS
                                 for value in self.data.getlist(f'{prefix}-{index}-{name}')))
        return count


def respond(request, state, valid, template='planning/months.html'):
    """Render the page, or the JSON preview for a request with ``X-Cash-Preview``."""
    context = state.context(valid)
    if request.method == 'POST' and request.headers.get('X-Cash-Preview') == '1':
        return JsonResponse({
            'valid': valid, 'errors': context['errors'], 'fingerprint': state.fingerprint,
            'html': render_to_string('planning/_months_table.html', context, request=request),
            'summary_html': render_to_string('planning/_whatif.html', {**context, 'summary_only': True},
                                             request=request),
            'count_html': render_to_string('planning/_whatif.html', {**context, 'count_only': True},
                                           request=request).strip(),
            'targets_html': render_to_string('planning/_cash_targets.html', context, request=request),
        }, status=state.status)
    return render(request, template, context, status=state.status)


def invalid_capture(request, error):
    if request.headers.get('X-Cash-Preview') == '1':
        return JsonResponse({'valid': False, 'reauthorize': True, 'errors': error.messages}, status=400)
    return render(request, 'planning/months.html', {'section': 'months', 'capture_errors': error.messages},
                  status=400)


@login_required
@require_http_methods(['GET', 'HEAD', 'POST'])
def months(request):
    user = request.user
    read_ledger_state(user)
    reader = FinanceReader(user)
    if request.method != 'POST':
        try:
            snapshot = capture(user)
        except ValidationError as error:
            return invalid_capture(request, error)
        reserves = live_reserves(reader, snapshot)
        data = default_data(snapshot, plan_fingerprint(snapshot, reserves))
        prefill_income(data, request.GET)
        state = WhatIf(request, snapshot, data, reserves)
        state.build_forms()
        return respond(request, state, state.calculate())

    data = request.POST.copy()
    months_count, account_ids = scope_from(data, user)
    try:
        snapshot = capture(user, months_count, account_ids)
    except ValidationError as error:
        return invalid_capture(request, error)
    state = WhatIf(request, snapshot, data, live_reserves(reader, snapshot))
    preview = request.headers.get('X-Cash-Preview') == '1'
    action = 'calculate' if preview else data.get('action', 'calculate')
    if action.startswith('add_') and action.removeprefix('add_') in dict(GROUPS):
        state.add_row(action)
    elif action == 'use_target':
        state.use_target()
    state.notices.extend(rebase(data, snapshot))
    state.build_forms()
    valid = state.calculate()
    if action == 'save' and valid:
        response = save_new(state)
        if response:
            return response
    elif action != 'save':
        state.show_current()
    return respond(request, state, valid)


def save_new(state):
    """Store a new what-if scenario, or record why it was not saved."""
    if state.fingerprint_changed():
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
        draft = ScenarioDraft.objects.create(
            user=state.user, kind=ScenarioDraft.Kind.CASH_FLOW, name=name, payload=payload, schema_version=1,
            revision=1, base_month=snapshot_start(state.snapshot))
    messages.success(state.request, _('Scenario saved. No financial records were changed.'))
    return redirect('planning:scenario_detail', pk=draft.pk)
