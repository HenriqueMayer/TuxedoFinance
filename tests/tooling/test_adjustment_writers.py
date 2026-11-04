"""Keep the writer of adjustment movements in one module (2.0.0 plan, R8, A18).

An adjustment movement (``BankMovement.Kind.ADJUSTMENT``) exists only after the
owner confirms it on a balance check. ``banking.reconciliation.record_adjustment``
is its only writer (docs/apps/banking.md#reconciliation-with-the-bank-balance).
Statement imports, synchronization and page loads never create one. This
check fails when another product module sets the kind ``ADJUSTMENT``:

- a call with a ``kind`` keyword, for example ``create_movement(kind=...)``,
  ``BankMovement(kind=...)`` or ``objects.update(kind=...)``;
- a dictionary with a ``'kind'`` key, for example the ``defaults`` of
  ``update_or_create``;
- an assignment to an attribute ``kind``.

The value counts when it is the text ``'ADJUSTMENT'`` or an attribute named
``ADJUSTMENT``, for example ``BankMovement.Kind.ADJUSTMENT``. Points
adjustments of loyalty programs are a different kind with the same name: a
value of ``LoyaltyEntry.Kind`` and a call whose receiver names
``LoyaltyEntry`` do not count. Reads do not count: comparisons and the
criteria of ``filter``, ``exclude``, ``get`` and ``Q``.

The check parses Python with ast; it does not import Django or app modules.
It scans every first-party Python file except ``tests/`` and
``migrations/`` folders. It does not resolve values: a kind in a variable is
not found.

SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""

import ast
from dataclasses import dataclass
import os
from pathlib import Path
import tempfile
from textwrap import dedent
import unittest


ROOT = Path(__file__).resolve().parents[2]
GUIDE = 'docs/apps/banking.md#reconciliation-with-the-bank-balance'

# The only module that may write the kind.
WRITER = 'banking/reconciliation.py'

# Folders that the check does not scan.
SKIPPED_FOLDERS = frozenset({'tests', 'migrations', 'node_modules', '.venv', '.local', '.git'})

# Exceptions, as (path, construct) -> reason. A listed exception that no
# longer occurs also fails. Do not add entries for new writers.
ALLOWED = {
    ('planning/cash_engine.py', 'dict'): (
        'A synthetic event of a cash-plan simulation. It is not stored as a BankMovement.'),
}

LOYALTY = 'LoyaltyEntry'

# Calls that only read rows with the kind as a criterion.
READS = frozenset({'filter', 'exclude', 'get', 'Q'})


@dataclass(frozen=True)
class Finding:
    path: str
    line: int
    construct: str

    def __str__(self):
        return f'{self.path}:{self.line}: {self.construct} sets the kind ADJUSTMENT'


def chain(node):
    """Return the names of an attribute or call chain, outermost last."""
    names = []
    while True:
        if isinstance(node, ast.Attribute):
            names.append(node.attr)
            node = node.value
        elif isinstance(node, ast.Call):
            node = node.func
        elif isinstance(node, ast.Name):
            names.append(node.id)
            break
        else:
            break
    return list(reversed(names))


def is_adjustment(node):
    """Return True for ``'ADJUSTMENT'`` or ``<...>.ADJUSTMENT``, except a loyalty kind."""
    if isinstance(node, ast.Constant):
        return node.value == 'ADJUSTMENT'
    if isinstance(node, ast.Attribute) and node.attr == 'ADJUSTMENT':
        return LOYALTY not in chain(node)
    return False


def find_writers(source, path):
    """Return the ``Finding`` of each construct in ``source`` that sets the kind."""
    found = []
    for node in ast.walk(ast.parse(source, filename=path)):
        if isinstance(node, ast.Call):
            names = chain(node.func)
            if LOYALTY in names or (names and names[-1] in READS):
                continue
            if any(keyword.arg == 'kind' and is_adjustment(keyword.value) for keyword in node.keywords):
                found.append(Finding(path, node.lineno, 'call'))
        elif isinstance(node, ast.Dict):
            for key, value in zip(node.keys, node.values):
                if isinstance(key, ast.Constant) and key.value == 'kind' and is_adjustment(value):
                    found.append(Finding(path, node.lineno, 'dict'))
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            if node.value is not None and is_adjustment(node.value) and any(
                    isinstance(target, ast.Attribute) and target.attr == 'kind' for target in targets):
                found.append(Finding(path, node.lineno, 'assignment'))
    return sorted(found, key=lambda item: (item.line, item.construct))


def scan(root):
    found = []
    for folder, folders, files in os.walk(root):
        # Prune skipped folders before descending, for example node_modules.
        folders[:] = sorted(name for name in folders if name not in SKIPPED_FOLDERS)
        for name in sorted(files):
            if name.endswith('.py'):
                path = Path(folder) / name
                relative = path.relative_to(root).as_posix()
                found.extend(find_writers(path.read_text(encoding='utf-8'), relative))
    return found


class AdjustmentWriterTests(unittest.TestCase):
    def test_only_the_reconciliation_service_writes_adjustment_movements(self):
        found = scan(ROOT)
        unexpected = [item for item in found
                      if item.path != WRITER and (item.path, item.construct) not in ALLOWED]
        self.assertEqual(unexpected, [], (
            f'Only {WRITER} may create adjustment movements ({GUIDE}):\n'
            + '\n'.join(str(item) for item in unexpected)))
        stale = set(ALLOWED) - {(item.path, item.construct) for item in found}
        self.assertEqual(stale, set(), 'Remove allowlist entries that no longer occur.')
        self.assertTrue(any(item.path == WRITER for item in found), f'{WRITER} no longer writes the kind.')

    def test_detects_each_construct_and_ignores_reads_and_loyalty(self):
        source = dedent('''
            from banking.models import BankMovement, LoyaltyEntry
            create_movement(kind=BankMovement.Kind.ADJUSTMENT)
            BankMovement.objects.update_or_create(defaults={'kind': 'ADJUSTMENT'})
            BankMovement.objects.filter(pk=1).update(kind='ADJUSTMENT')
            movement.kind = BankMovement.Kind.ADJUSTMENT
            LoyaltyEntry.objects.create(kind='ADJUSTMENT')
            entry(kind=LoyaltyEntry.Kind.ADJUSTMENT)
            if movement.kind == BankMovement.Kind.ADJUSTMENT:
                pass
            BankMovement.objects.filter(kind='ADJUSTMENT')
        ''')
        found = find_writers(source, 'example.py')
        self.assertEqual([(item.line, item.construct) for item in found],
                         [(3, 'call'), (4, 'dict'), (5, 'call'), (6, 'assignment')])

    def test_scan_skips_tests_and_migrations(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for name in ('app/tests/test_x.py', 'app/migrations/0001_x.py', 'app/writer.py'):
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("create_movement(kind='ADJUSTMENT')\n", encoding='utf-8')
            self.assertEqual([item.path for item in scan(root)], ['app/writer.py'])


if __name__ == '__main__':
    unittest.main()
