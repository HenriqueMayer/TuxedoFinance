# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Saved scenarios of earlier versions (docs/apps/planning.md#saved-scenarios).

The Sheet tab replaced Next months, the scenario list and the salary
calculator. A scenario of an earlier version opens read-only here and can be
deleted; no saved data is changed. A saved sheet opens in the Sheet tab.

The views read a saved payload only through ``sandbox.scenarios``. A payload
that the registry cannot read shows as unsupported, never as a server error.
"""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.http import QueryDict
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.translation import gettext as _
from django.views.decorators.http import require_http_methods, require_safe

from sandbox import scenarios
from sandbox.forms import YieldSimulationForm
from sandbox.models import ScenarioDraft
from sandbox.tax_rules import get_tax_rules
from transactions.services import read_ledger_state


def _draft(request, pk):
    return get_object_or_404(ScenarioDraft, pk=pk, user=request.user)


def _query(inputs):
    """Return a mutable ``QueryDict`` of saved inputs (``{name: [values]}``)."""
    result = QueryDict('', mutable=True)
    for key, values in inputs.items():
        result.setlist(key, values)
    return result


@login_required
@require_safe
def detail(request, pk):
    read_ledger_state(request.user)
    draft = _draft(request, pk)
    if draft.kind == ScenarioDraft.Kind.SHEET:
        return redirect(f"{reverse('planning:sheet')}?draft={draft.pk}")
    context = {'section': 'sheet', 'draft': draft, 'errors': [], 'result': None, 'kind': draft.kind,
               'CURRENCY_SYMBOL': 'R$', 'rules': get_tax_rules(), 'tax_bands_open': False}
    try:
        payload = scenarios.load(draft)
        context['result'] = scenarios.REGISTRY[draft.kind].legacy_result(request.user, payload)
    except ValidationError as error:
        context['errors'] = error.messages
    else:
        if draft.kind == ScenarioDraft.Kind.YIELD:
            data = _query(payload['inputs'])
            context['inputs'] = data
            context['form'] = YieldSimulationForm(data=data)
            context['simulation_currency'] = data.get('currency', 'BRL')
    return render(request, 'planning/scenario_archive.html', context)


@login_required
@require_http_methods(['GET', 'HEAD', 'POST'])
def delete(request, pk):
    draft = _draft(request, pk)
    if request.method == 'POST':
        draft.delete()
        messages.success(request, _('Simulation deleted. No financial records were changed.'))
        return redirect('planning:sheet')
    return render(request, 'planning/scenario_confirm_delete.html', {'section': 'sheet', 'draft': draft})
