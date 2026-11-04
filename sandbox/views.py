# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Redirects of the old Simulations pages to the Plan area (decision D4-13).

Each view is a ``planning.views.LegacyRedirect``: a ``RedirectView`` with
``query_string=True`` that gives a 302 for GET, HEAD and POST. A POST to
an old route therefore writes nothing; the browser then sends a GET.
Draft duplicate and compare were removed (D4-12): their routes open the
saved scenarios, and an old draft route opens the scenario with the same
primary key, which checks the owner.
"""
from planning.views import legacy

index = legacy('planning:salary')
simulation = legacy('planning:yield')
drafts = legacy('planning:scenarios')
compare = legacy('planning:scenarios')
draft_detail = legacy('planning:scenario_detail', keep_pk=True)
draft_duplicate = legacy('planning:scenario_detail', keep_pk=True)
draft_delete = legacy('planning:scenario_detail', keep_pk=True)
