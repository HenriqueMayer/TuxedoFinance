# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Next months, saved scenarios and calculators routes of the Plan area (package 4.3b).

``planning.urls`` appends ``months_patterns`` to its own patterns, so both
modules share the ``planning`` namespace.
"""
from django.urls import path

# Import the view functions from their modules: a name in planning/views/__init__.py
# must not hide a submodule.
from planning.views.calculators import salary, yield_
from planning.views.months import months
from planning.views.scenarios import compare, delete, detail, index

months_patterns = [
    path('months/', months, name='months'),
    path('months/scenarios/', index, name='scenarios'),
    path('months/scenarios/<int:pk>/', detail, name='scenario_detail'),
    path('months/scenarios/<int:pk>/compare/', compare, name='scenario_compare'),
    path('months/scenarios/<int:pk>/delete/', delete, name='scenario_delete'),
    path('calculators/salary/', salary, name='salary'),
    path('calculators/yield/', yield_, name='yield'),
]
