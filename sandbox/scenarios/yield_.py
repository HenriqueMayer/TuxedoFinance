# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Saved yield simulations. The module name avoids the keyword ``yield``.

The calculation is ``sandbox.planning.simulate_yield`` with the saved inputs,
as the old draft view did. A negative monthly yield (a negative rate) is an
outflow of the month.
"""
from django.core.exceptions import ValidationError

from sandbox.forms import YieldSimulationForm
from sandbox.planning import simulate_yield

from sandbox.scenarios.base import BaseKind, ScenarioResult
from sandbox.scenarios.salary import query


class YieldKind(BaseKind):
    kind = 'yield'

    def legacy_result(self, user, payload):
        payload = self.upgrade(payload)
        self.check(user.pk, payload)
        form = YieldSimulationForm(data=query(payload['inputs']))
        if not form.is_valid():
            return None
        data = form.cleaned_data
        try:
            return simulate_yield(initial=data['initial_balance'], start_month=data['start_month'],
                                  months=data['months'], rate=data['rate'], rate_period=data['rate_period'],
                                  contribution=data['contribution'], withdrawal=data['withdrawal'],
                                  overrides=data['overrides'])
        except ValidationError:
            return None

    def calculate(self, user, payload):
        payload = self.upgrade(payload)
        result = self.legacy_result(user, payload)
        if result is None:
            return ()
        currency = query(payload['inputs']).get('currency', 'BRL')
        zero = result['ending'] * 0
        return tuple(ScenarioResult(
            month=row['month'], opening=row['opening'],
            inflow=row['contribution'] + max(row['yield'], zero),
            outflow=row['withdrawal'] + max(-row['yield'], zero),
            closing=row['closing'], available=row['closing'], currency=currency, complete=True,
        ) for row in result['rows'])
