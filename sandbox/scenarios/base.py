# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Shared types of the scenario registry (docs/apps/sandbox.md#scenario-registry).

A scenario kind has four operations:

- ``load(draft)`` checks the owner and the shape of a saved draft and returns
  its upgraded payload. A draft that it cannot read raises ``ValidationError``;
  the caller shows the draft as unsupported, never as a server error.
- ``upgrade(payload)`` returns a new payload with the defaults of old shapes.
  It is pure: it does not change its argument and never saves.
- ``calculate(user, payload)`` returns one ``ScenarioResult`` for each month,
  or an empty tuple when the saved input is incomplete.
- ``legacy_result(user, payload)`` returns the result in the format of the old
  views, for the read-only archive. ``calculate`` maps this result.

The operations never write to the database.
"""
from copy import deepcopy
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Protocol

from django.core.exceptions import ValidationError
from django.utils.translation import gettext as _


SCHEMA_VERSIONS = frozenset({1})


@dataclass(frozen=True)
class ScenarioResult:
    """One month of a calculated scenario, in ``currency``.

    ``inflow - outflow`` equals ``closing - opening`` when both are known. A
    salary calculation has no opening or closing balance: ``available`` is
    the amount left after its expenses. ``checks`` holds the
    ``planning.cash_engine.AccountCheck`` rows of a cash-flow month, and is
    empty for the other kinds.
    """

    month: date
    opening: Decimal | None
    inflow: Decimal
    outflow: Decimal
    closing: Decimal | None
    available: Decimal | None
    currency: str
    complete: bool
    missing_currencies: tuple = ()
    checks: tuple = ()


class Kind(Protocol):
    kind: str

    def load(self, draft) -> dict: ...

    def upgrade(self, payload) -> dict: ...

    def calculate(self, user, payload) -> tuple[ScenarioResult, ...]: ...

    def legacy_result(self, user, payload): ...


def unsupported():
    return ValidationError(_('This saved scenario has an unsupported format.'))


def _valid_inputs(inputs):
    return isinstance(inputs, dict) and all(
        isinstance(key, str) and isinstance(values, list) and all(isinstance(value, str) for value in values)
        for key, values in inputs.items()
    )


class BaseKind:
    """The checks and defaults that all kinds share."""

    kind = ''

    def load(self, draft):
        if draft.kind != self.kind or not isinstance(draft.payload, dict):
            raise unsupported()
        payload = self.upgrade(draft.payload)
        self.check(draft.user_id, payload)
        return payload

    def upgrade(self, payload):
        if not isinstance(payload, dict):
            raise unsupported()
        payload = deepcopy(payload)
        payload.setdefault('schema_version', 1)
        payload.setdefault('calculation_version', 1)
        if payload.get('inputs') is None:
            payload['inputs'] = {}
        return payload

    def check(self, user_id, payload):
        """Raise ``ValidationError`` when the upgraded payload does not have a known shape."""
        if payload['schema_version'] not in SCHEMA_VERSIONS or not _valid_inputs(payload['inputs']):
            raise unsupported()
        if type(payload['calculation_version']) is not int:
            raise unsupported()
