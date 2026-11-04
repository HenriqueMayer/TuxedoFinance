# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Saved cash-flow plans: a frozen snapshot and its adjustments.

The calculation is ``planning.cash_engine.calculate_cash_flow`` on the saved
snapshot. The events of the snapshot are not captured again, so a plan gives
the same result after the rules of the engine change; "Compare with current
data" captures again and shows the differences as a review.
"""
from django.core.exceptions import ValidationError
from django.utils.translation import gettext as _

from planning.cash_engine import account_checks, calculate_cash_flow

from sandbox.scenarios.base import BaseKind, ScenarioResult


def _unsupported_snapshot():
    return ValidationError(_('This plan has an unsupported snapshot. Start a new plan.'))


class CashFlowKind(BaseKind):
    kind = 'cash_flow'

    def upgrade(self, payload):
        payload = super().upgrade(payload)
        # Plans saved without adjustments calculate as plans without assumptions.
        if payload.get('adjustments') is None:
            payload['adjustments'] = {}
        return payload

    def check(self, user_id, payload):
        super().check(user_id, payload)
        snapshot = payload.get('snapshot')
        if (not isinstance(snapshot, dict) or snapshot.get('schema_version') != 1
                or snapshot.get('user_id') != user_id or not isinstance(payload['adjustments'], dict)):
            raise _unsupported_snapshot()

    def legacy_result(self, user, payload):
        payload = self.upgrade(payload)
        self.check(user.pk, payload)
        return calculate_cash_flow(payload['snapshot'], payload['adjustments'])

    def calculate(self, user, payload):
        payload = self.upgrade(payload)
        result = self.legacy_result(user, payload)
        checks = account_checks(payload['snapshot'], result)
        missing = tuple(result['missing_currencies'])
        rows = []
        for row in result['months']:
            accounts = checks[row['month']]
            rows.append(ScenarioResult(
                month=row['month_start'],
                opening=row['opening'],
                inflow=row['income'] + row['other_inflow'],
                outflow=row['consumption'] + row['extra_expenses'] + row['other_outflow'],
                closing=row['closing'],
                # D4-06: the available money of a month is the sum of the
                # available money of each account, not the engine total.
                available=sum((item.available for item in accounts if item.available is not None),
                              start=row['closing'] * 0),
                currency=result['currency'],
                complete=row['complete'] and all(item.complete for item in accounts),
                missing_currencies=missing,
                checks=accounts,
            ))
        return tuple(rows)
