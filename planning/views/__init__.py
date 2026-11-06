# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Views of the Plan area (docs/apps/planning.md#plan-area-interface).

Package 4.3a owns this module, ``this_month``, ``edit``, ``goals`` and
``attention``; package 4.3b owns ``months``, ``scenarios`` and
``calculators``. This module re-exports the views that ``planning.urls``
routes and the redirects of the old route names (decision D4-13).
"""
from django.views.generic import RedirectView

from planning.views.attention import review as attention_review, settings as attention_settings
from planning.views.edit import edit_plan
from planning.views.goals import allocation_delete, allocation_form, goal_archive, goal_detail, goal_form, \
    goal_reserve_now, goals
from planning.views.this_month import this_month

__all__ = ['LegacyRedirect', 'allocation_delete', 'allocation_form', 'attention_review', 'attention_settings',
           'edit_plan', 'goal_archive', 'goal_detail', 'goal_form', 'goal_reserve_now', 'goals', 'legacy',
           'this_month']


class LegacyRedirect(RedirectView):
    """A 302 from an old route name to its new route, with the query (decision D4-13).

    It answers every method, so an old POST-only route also redirects; the
    browser then sends a GET, which never writes. ``sandbox.views`` uses
    it for the old Simulations routes.

    It needs no sign-in: it reads no record and only maps one address to
    another. The new route asks an anonymous visitor to sign in, so the login
    page returns to the new address, not to the old one.
    """

    permanent = False
    query_string = True
    http_method_names = ['get', 'head', 'post', 'options']

    def post(self, request, *args, **kwargs):
        return self.get(request, *args, **kwargs)


def legacy(pattern_name, *, keep_pk=False):
    """Return the redirect view of one old route.

    ``keep_pk`` passes the ``pk`` argument to the target.
    """
    view = LegacyRedirect.as_view(pattern_name=pattern_name)
    if keep_pk:
        return view

    def without_arguments(request, *args, **kwargs):
        return view(request)

    without_arguments.__name__ = f'legacy_{pattern_name.replace(":", "_")}'
    return without_arguments
