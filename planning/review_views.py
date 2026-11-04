# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Views of the Transactions review list (docs/apps/transactions.md#review-list).

The routes are in ``transactions/urls.py`` (decision D4-14). A GET reads
only. A decision changes only the ``SignalDecision`` of one current item;
settings change only the review fields of ``SignalSettings``. No view
changes a financial record.
"""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import Http404, HttpResponse, HttpResponseBadRequest
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.html import format_html
from django.utils.translation import gettext as _, ngettext
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from core.navigation import return_url
from planning.models import SignalDecision
from planning.review import review_items
from planning.review_forms import REOPEN, ReviewDecisionForm, ReviewFilterForm, ReviewSettingsForm
from planning.services import signal_settings

# ``?part=count`` returns only the open count. The transactions list loads it
# after its own response, so the list request does not run the review checks.
COUNT_PART = 'count'


def _count_fragment(count):
    """Return the open-count badge of the transactions list link; empty without open items."""
    if not count:
        return HttpResponse('')
    text = ngettext('%(count)s open item', '%(count)s open items', count) % {'count': count}
    return HttpResponse(format_html('<span class="status-badge" data-review-open-count>{}</span>', text))


@login_required
@require_GET
def review(request):
    result = review_items(request.user)
    open_items = result.open_items
    if request.GET.get('part') == COUNT_PART:
        return _count_fragment(len(open_items))
    filters = ReviewFilterForm(request.GET or None)
    kind, include_reviewed = filters.criteria()
    items = result.items if include_reviewed else open_items
    if kind:
        items = tuple(item for item in items if item.kind == kind)
    return render(request, 'transactions/review.html', {
        'review': result, 'items': items, 'open_count': len(open_items),
        'selected_kind': kind, 'include_reviewed': include_reviewed,
        'kind_choices': filters.fields['kind'].choices,
        'has_filters': bool(kind or include_reviewed),
    })


@login_required
@require_POST
def review_decision(request):
    form = ReviewDecisionForm(request.POST)
    if not form.is_valid():
        return HttpResponseBadRequest(_('Select a valid review action.'))
    key, action = form.cleaned_data['key'], form.cleaned_data['action']
    # Only a current item of the owner can get a decision, so a POST cannot
    # store a key for another user's records or for evidence that changed.
    if not review_items(request.user).has_key(key):
        raise Http404
    if action == REOPEN:
        SignalDecision.objects.filter(user=request.user, key=key).delete()
    else:
        SignalDecision.objects.update_or_create(user=request.user, key=key, defaults={'action': action})
    return redirect(return_url(request, reverse('transactions:review')))


@login_required
@require_http_methods(['GET', 'POST'])
def review_settings(request):
    form = ReviewSettingsForm(request.POST or None, user=request.user, instance=signal_settings(request.user))
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, _('Review settings saved.'))
        return redirect(return_url(request, reverse('transactions:review')))
    fallback = reverse('transactions:review')
    return render(request, 'transactions/review_settings.html', {
        'form': form, 'cancel_url': return_url(request, fallback), 'return_url': return_url(request, ''),
    })
