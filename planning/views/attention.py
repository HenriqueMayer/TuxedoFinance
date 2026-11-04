# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Attention settings and the review of attention items and notices (decision D4-15).

A review POST records an acknowledgement or a dismissal (``SignalDecision``)
for the key of an item that exists for the posted month, or for an open
notice. Reopen deletes the decision. Settings change only the Plan attention
rules; the duplicate and subscription settings belong to the Transactions
review list. A GET writes nothing.
"""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.http import Http404, HttpResponseBadRequest
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from core.dates import parse_month
from core.navigation import return_url
from planning.attention import LIMITS_NOTICE_KEY, attention_items
from planning.forms import AttentionSettingsForm
from planning.models import SignalDecision
from planning.services import signal_settings
from queries.reader import FinanceReader

ACTIONS = {'ACK', 'DISMISS', 'REOPEN'}


@login_required
def settings(request):
    form = AttentionSettingsForm(request.POST or None, user=request.user, instance=signal_settings(request.user))
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, _('Attention settings saved.'))
        return redirect(return_url(request, reverse('planning:index')))
    return render(request, 'planning/attention_settings.html', {
        'form': form, 'section': 'this_month', 'heading': _('Attention settings'),
        'cancel_url': return_url(request, reverse('planning:index')), 'return_url': return_url(request, ''),
    })


@login_required
@require_POST
def review(request):
    action, key = request.POST.get('action'), request.POST.get('key', '')
    if action not in ACTIONS:
        return HttpResponseBadRequest(_('Select a valid review action.'))
    reader = FinanceReader(request.user)
    try:
        month = parse_month(request.POST.get('month', '').strip())
    except ValidationError:
        month = reader.today.replace(day=1)
    if key == LIMITS_NOTICE_KEY:
        # A notice is only dismissed (D4-15); it has no acknowledge or reopen action.
        if action != 'DISMISS':
            return HttpResponseBadRequest(_('Select a valid review action.'))
    else:
        attention = attention_items(request.user, reader, month)
        if not any(item.key == key for item in attention.items):
            raise Http404
    if action == 'REOPEN':
        SignalDecision.objects.filter(user=request.user, key=key).delete()
    else:
        SignalDecision.objects.update_or_create(user=request.user, key=key, defaults={'action': action})
    return redirect(return_url(request, reverse('planning:index') + f'?month={month:%Y-%m}'))
