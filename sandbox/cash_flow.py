# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Old import path of the cash engine, which moved to ``planning.cash_engine`` (package 4.2).

This module only re-exports the public names, so the old callers and the
benchmark harness (``scripts/benchmark_reporting.py``, which also runs on the
d46f6bd archive) keep working. Each name is the same object as in
``planning.cash_engine``. New code imports ``planning.cash_engine``. Remove
this module when the gate benchmark no longer runs on d46f6bd.
"""
from planning.cash_engine import (
    MAX_ADJUSTMENTS,
    MAX_EVENTS,
    calculate_cash_flow,
    capture_snapshot,
    compare_snapshots,
    plan_months,
    plan_start,
    snapshot_start,
)

__all__ = [
    'MAX_ADJUSTMENTS',
    'MAX_EVENTS',
    'calculate_cash_flow',
    'capture_snapshot',
    'compare_snapshots',
    'plan_months',
    'plan_start',
    'snapshot_start',
]
