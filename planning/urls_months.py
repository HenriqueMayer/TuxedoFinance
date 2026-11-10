# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Sheet, earlier scenarios and the yield calculator routes of the Plan area.

``planning.urls`` appends ``months_patterns`` to its own patterns, so both
modules share the ``planning`` namespace.
"""
from django.urls import path

# Import the view functions from their modules: a name in planning/views/__init__.py
# must not hide a submodule.
from planning import views
from planning.views.calculators import yield_
from planning.views.scenarios import delete, detail
from planning.views.sheet import sheet

months_patterns = [
    path('sheet/', sheet, name='sheet'),
    path('months/scenarios/<int:pk>/', detail, name='scenario_detail'),
    path('months/scenarios/<int:pk>/delete/', delete, name='scenario_delete'),
    path('calculators/yield/', yield_, name='yield'),
    # Old route names of 2.0 previews: 302 to the Sheet tab with the query.
    path('months/', views.legacy('planning:sheet'), name='months'),
    path('months/scenarios/', views.legacy('planning:sheet'), name='scenarios'),
    path('months/scenarios/<int:pk>/compare/', views.legacy('planning:sheet'), name='scenario_compare'),
    path('calculators/salary/', views.legacy('planning:sheet'), name='salary'),
]
