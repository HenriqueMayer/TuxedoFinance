# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Saved salary calculations (stored kind ``budget``).

The calculation is ``sandbox.services.calculate_monthly_plan`` with the
expense snapshot that the draft saved. It never captures the expenses again.
The rules of the old draft view stay:

- ``calculation_version`` 1 is the gross-based result (``apply_clt=False``);
  version 2 and later apply CLT payroll deductions;
- a snapshot without ``month_basis`` selects rows by ``payment_date``;
- a planning month that does not parse uses the current month for the
  expense rows, and the form reports the invalid month;
- the currency is ``payload['currency']``, else BRL.
"""
from django.core.exceptions import ValidationError
from django.http import QueryDict

from core import clock
from core.dates import parse_month
from sandbox.forms import SalarySandboxForm
from sandbox.planning import snapshot_total
from sandbox.services import calculate_monthly_plan

from sandbox.scenarios.base import BaseKind, ScenarioResult, unsupported


def query(inputs):
    data = QueryDict(mutable=True)
    for key, values in inputs.items():
        data.setlist(key, values)
    return data


def forecast(snapshot, month):
    """Return the expense forecast of ``month`` from a saved snapshot, as the old draft view did."""
    basis = snapshot.get('month_basis', 'payment_date')
    month_key = month.strftime('%Y-%m')
    rows = [row for row in snapshot['rows'] if row[basis].startswith(month_key)]
    try:
        total, error = snapshot_total(snapshot, month_key), None
    except ValidationError as exc:
        total, error = None, exc.message
    return {'month': month, 'total': total, 'count': len(rows), 'error': error}


class SalaryKind(BaseKind):
    kind = 'budget'

    def upgrade(self, payload):
        payload = super().upgrade(payload)
        payload.setdefault('currency', 'BRL')
        snapshot = payload.get('snapshot')
        if snapshot is None:
            # A draft without a snapshot has no expense rows; it never reads current records.
            payload['snapshot'] = {'rows': [], 'month_basis': 'payment_date'}
        elif isinstance(snapshot, dict):
            snapshot.setdefault('month_basis', 'payment_date')
        return payload

    def check(self, user_id, payload):
        super().check(user_id, payload)
        snapshot = payload['snapshot']
        if (not isinstance(snapshot, dict) or not isinstance(snapshot.get('rows', []), list)
                or snapshot['month_basis'] not in ('payment_date', 'reference_month')
                or not isinstance(payload['currency'], str)):
            raise unsupported()

    def legacy_result(self, user, payload):
        payload = self.upgrade(payload)
        self.check(user.pk, payload)
        data = query(payload['inputs'])
        form = SalarySandboxForm(data=data, require_salary=True)
        try:
            month = parse_month(data.get('planning_month') or clock.today().strftime('%Y-%m'))
        except ValidationError:
            month = clock.today().replace(day=1)
        snapshot = {**payload['snapshot'], 'rows': payload['snapshot'].get('rows', [])}
        return calculate_monthly_plan(form, forecast(snapshot, month),
                                      apply_clt=payload['calculation_version'] >= 2)

    def calculate(self, user, payload):
        payload = self.upgrade(payload)
        result = self.legacy_result(user, payload)
        if result is None:
            return ()
        budget = result['budget']
        return (ScenarioResult(
            month=result['forecast']['month'], opening=None, inflow=budget.income,
            outflow=budget.income - budget.remaining, closing=None, available=budget.remaining,
            currency=payload['currency'], complete=True,
        ),)
