# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The registry of saved scenario kinds (docs/apps/sandbox.md#scenario-registry).

``REGISTRY`` maps a stored ``ScenarioDraft.kind`` to its kind object;
``sandbox.scenarios.base`` describes the operations. Use ``get(kind)`` or
``load(draft)``. An unknown kind raises ``ValidationError``.
"""
from sandbox.scenarios.base import Kind, ScenarioResult, unsupported
from sandbox.scenarios.cash_flow import CashFlowKind
from sandbox.scenarios.salary import SalaryKind
from sandbox.scenarios.sheet import SheetKind
from sandbox.scenarios.yield_ import YieldKind


REGISTRY: dict[str, Kind] = {
    'budget': SalaryKind(),
    'yield': YieldKind(),
    'cash_flow': CashFlowKind(),
    'sheet': SheetKind(),
}


def _kind(kind):
    try:
        return REGISTRY[kind]
    except (KeyError, TypeError):
        raise unsupported() from None


def get(kind) -> Kind:
    """Return the kind object of a stored kind, or raise ``ValidationError``."""
    return _kind(kind)


def load(draft) -> dict:
    """Return the checked, upgraded payload of ``draft``, or raise ``ValidationError``."""
    # A bare call of a name such as get() stops tests/tooling/test_invoice_status_reads.py.
    return _kind(draft.kind).load(draft)


__all__ = ['REGISTRY', 'Kind', 'ScenarioResult', 'get', 'load']
