"""Keep imports between first-party apps in the 2.0.0 layer order.

docs/v2/architecture.md#target-layers orders the apps in layers (R7). A module
imports only from its own layer or a lower layer. ``MODULE_LAYERS`` places a
few modules in another layer than their app; for these modules, the check also
applies to imports inside the app. A second check rejects the
import of a private name (a name that starts with an underscore) from another
app. Each check has an allowlist of the violations that existed on 2026-11-01.
A violation outside its allowlist fails, and an allowlist entry that no longer
occurs also fails. Thus the allowlists can only get smaller.

The checks parse the source files with ast. They do not import Django or app
modules.

SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""

import ast
from dataclasses import dataclass
from operator import attrgetter
from pathlib import Path
import tempfile
from textwrap import dedent
import unittest


ROOT = Path(__file__).resolve().parents[2]
ARCHITECTURE = 'docs/v2/architecture.md#target-layers'

# Layer of each first-party app, lowest first.
LAYERS = {
    'core': 1,
    # pages has the public landing page, which reads no financial records, and
    # the form_ui template tags of the shared form partials. It imports no other
    # first-party app, so it stays in the lowest layer with core.
    'pages': 1,
    'accounts': 2,
    'categories': 2,
    'banking': 3,
    'transactions': 4,
    'investments': 5,
    # ingestion records imported statements through banking and transactions
    # services, and dashboard reads its import batches. In layer 5, ingestion
    # can use the ledger layers, but banking and transactions cannot import it.
    'ingestion': 5,
    'queries': 6,
    'planning': 7,
    'sandbox': 7,
    'dashboard': 7,
    'assistant': 7,
    # demo creates fictional owners through the services of every app (insert_demo).
    'demo': 7,
}

# Apps in LAYERS that do not exist yet. Add an app here before its package exists.
PLANNED_APPS = frozenset()

# Top-level folders that are never apps: repository tooling and repository tests.
NOT_APPS = frozenset({'scripts', 'tests'})

# Folders in an app that the checks do not scan.
SKIPPED_FOLDERS = frozenset({'migrations', 'tests'})

# Modules that are not in the layer of their app. A key covers the module and
# its submodules. Imports inside the app are checked for these modules too.
# docs/v2/architecture.md#target-layers gives the reasons.
MODULE_LAYERS = {
    # They apply the currency and date-format preferences of accounts.
    'core.context_processors': 2,
    'core.dates': 2,
    # The first-run setup links check for a bank, a bank account and a category.
    'core.onboarding': 3,
    # Plan records import only core and categories; queries reads goals,
    # allocations and budgets (R2, R5).
    'planning.models': 5,
    # Request handlers; only URL configurations and other request handlers import
    # them. Bank pages show queries availability and investment cash pots and
    # synchronize the ledger; investment pages use the dashboard charts.
    'banking.urls': 7,
    'banking.views': 7,
    'investments.urls': 7,
    'investments.views': 7,
}

# Layer violations of 2026-11-01 that package 2.4 kept, as (importer module,
# imported module). Remove an entry when its import goes away. Do not add entries.
LAYER_ALLOWLIST = frozenset({
    # Category.clean rejects a change that would invalidate budgets; package 4.1
    # (R5) rewrites the budget overlap rule and decides where the check lives.
    ('categories.models', 'planning.services'),
    # Banking writes keep the derived ledger current in the same atomic write
    # (invoice credits, invoice gross amounts, the IOF expense of a redemption);
    # transactions imports banking, so a fix changes the write path.
    ('banking.credits', 'transactions.models'),
    ('banking.credits', 'transactions.services'),
    ('banking.services', 'transactions.models'),
})

# Private-name imports on 2026-11-01, as (importer module, imported name).
# Remove an entry when its import goes away. Do not add entries.
PRIVATE_NAME_ALLOWLIST = frozenset()


@dataclass(frozen=True)
class FoundImport:
    """One module (``import x``) or name (``from x import y``) that a module imports."""

    importer: str
    module: str
    name: str | None
    line: int

    @property
    def target(self):
        """Return the dotted path of the imported module or name."""
        return self.module if self.name is None else f'{self.module}.{self.name}'


def resolve_module(importer, is_package, level, module):
    """Return the absolute module that an import statement names.

    ``level`` is the number of leading dots of a relative import.
    ``is_package`` is true when ``importer`` is a package (an ``__init__.py``).
    """
    if not level:
        return module
    package = importer.split('.') if is_package else importer.split('.')[:-1]
    if level > len(package):
        raise ValueError(f'{importer}: relative import beyond the top-level package')
    base = package[:len(package) - level + 1]
    return '.'.join([*base, module] if module else base)


def find_imports(source, importer, *, is_package=False, filename='<source>'):
    """Return the imports of a module in line order.

    The result includes the imports inside functions, classes and conditional
    blocks.
    """
    found = []
    for node in ast.walk(ast.parse(source, filename)):
        if isinstance(node, ast.Import):
            found += [FoundImport(importer, alias.name, None, node.lineno) for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            module = resolve_module(importer, is_package, node.level, node.module)
            found += [FoundImport(importer, module, alias.name, node.lineno) for alias in node.names]
    return sorted(found, key=attrgetter('line'))


def app_of(module):
    """Return the top-level package of a dotted module path."""
    return module.partition('.')[0]


def module_layer(path, layers, module_layers=MODULE_LAYERS):
    """Return the layer of a dotted path: its longest ``module_layers`` prefix, else its app's layer.

    A prefix matches whole dotted parts, so ``banking.views`` covers
    ``banking.views.workspace`` but not ``banking.viewsets``.
    """
    parts = path.split('.')
    for end in range(len(parts), 0, -1):
        prefix = '.'.join(parts[:end])
        if prefix in module_layers:
            return module_layers[prefix]
    return layers[parts[0]]


def layer_violations(imports, layers, module_layers=MODULE_LAYERS):
    """Return the imports from a higher layer, keyed by (importer, imported module).

    Each key maps to its first import. ``module_layer`` gives the layer of the
    importer and of the imported path (``item.target``), so ``from core import
    dates`` has the layer of ``core.dates``. An import inside one app is a
    violation only when ``module_layers`` places its two sides in different
    layers. Imports of modules outside ``layers``, such as the standard library,
    Django and other third-party packages, are not checked. The app of every
    importer must be in ``layers``.
    """
    found = {}
    for item in imports:
        if app_of(item.module) not in layers:
            continue
        if module_layer(item.target, layers, module_layers) > module_layer(item.importer, layers, module_layers):
            found.setdefault((item.importer, item.module), item)
    return found


def is_private(name):
    """Return whether a name is private by convention. Dunder names are not private."""
    return name.startswith('_') and not (name.startswith('__') and name.endswith('__'))


def private_name_violations(imports, apps):
    """Return the imports of private names of another app, keyed by (importer, imported path).

    Each key maps to its first import. A path is private when a module or name
    after the app starts with an underscore, for example
    ``dashboard.services._helper`` or ``investments.forms._styles.INPUT_CLASSES``.
    The layers have no effect on this check.
    """
    found = {}
    for item in imports:
        target = app_of(item.module)
        if target in apps and target != app_of(item.importer):
            if any(is_private(part) for part in item.target.split('.')[1:]):
                found.setdefault((item.importer, item.target), item)
    return found


def compare_with_allowlist(found, allowlist):
    """Return the violations outside the allowlist and the entries that no longer occur."""
    return sorted(set(found) - allowlist), sorted(allowlist - set(found))


def stale_message(allowlist_name, entries):
    """Return the failure message for allowlist entries that no longer occur."""
    return '\n'.join([
        f'These {allowlist_name} entries no longer occur. Remove them from {allowlist_name}:',
        *(f'  {entry!r},' for entry in entries),
    ])


def discover_packages(root):
    """Return the names of the top-level first-party packages in root.

    A package is a folder with ``__init__.py``. A folder name that is not a
    Python identifier, for example a hidden folder or ``assistant-private``,
    cannot be imported, so the function does not look inside that folder.
    """
    return {
        path.name for path in root.iterdir()
        if path.name.isidentifier() and path.name not in NOT_APPS
        and (path / '__init__.py').is_file()
    }


def scan_apps(root, apps):
    """Return the imports of the existing apps and the file of each scanned module.

    Migrations and tests packages are not scanned. A planned app without a
    folder has no modules.
    """
    imports, paths = [], {}
    for app in sorted(apps):
        if not (root / app).is_dir():
            continue
        for path in sorted((root / app).rglob('*.py')):
            relative = path.relative_to(root)
            if SKIPPED_FOLDERS.intersection(relative.parts[:-1]):
                continue
            parts = relative.with_suffix('').parts
            is_package = parts[-1] == '__init__'
            module = '.'.join(parts[:-1] if is_package else parts)
            paths[module] = relative
            imports += find_imports(
                path.read_bytes(), module, is_package=is_package, filename=str(relative),
            )
    return imports, paths


class ImportDetectionTests(unittest.TestCase):
    """Synthetic sources show what each check reports and what it accepts."""

    def test_imports_inside_functions_classes_and_conditional_blocks_are_found(self):
        source = dedent('''\
            import json
            from banking.models import BankAccount

            def sync():
                from transactions.services import sync_user_ledger

            class Report:
                from dashboard import charts

                def build(self):
                    import investments.positions as positions

            if TYPE_CHECKING:
                from planning.models import FinancialGoal
            try:
                from sandbox.forms import parse_month
            except ImportError:
                pass
        ''')
        found = find_imports(source, 'core.example')
        self.assertEqual([(item.module, item.name, item.line) for item in found], [
            ('json', None, 1),
            ('banking.models', 'BankAccount', 2),
            ('transactions.services', 'sync_user_ledger', 5),
            ('dashboard', 'charts', 8),
            ('investments.positions', None, 11),
            ('planning.models', 'FinancialGoal', 14),
            ('sandbox.forms', 'parse_month', 16),
        ])
        self.assertEqual({item.importer for item in found}, {'core.example'})

    def test_relative_imports_resolve_against_the_importing_package(self):
        module_source = 'from . import base\nfrom .base import OwnedView\nfrom ..models import Bank\n'
        self.assertEqual(
            [item.target for item in find_imports(module_source, 'banking.views.accounts')],
            ['banking.views.base', 'banking.views.base.OwnedView', 'banking.models.Bank'],
        )
        package_source = 'from .accounts import AccountListView\nfrom .. import services\n'
        self.assertEqual(
            [item.target for item in find_imports(package_source, 'banking.views', is_package=True)],
            ['banking.views.accounts.AccountListView', 'banking.services'],
        )
        with self.assertRaisesRegex(ValueError, 'beyond the top-level package'):
            find_imports('from ...core import dates\n', 'banking.views.accounts')

    def test_layer_check_reports_imports_from_higher_layers(self):
        source = dedent('''\
            from core.dates import date_order
            import dashboard.charts

            def sync(user):
                from transactions.services import sync_user_ledger
                from queries.reader import FinanceReader
                from transactions.services import sync_user_ledger as repeated
        ''')
        found = layer_violations(find_imports(source, 'banking.services'), LAYERS)
        self.assertEqual(sorted(found), [
            ('banking.services', 'dashboard.charts'),
            ('banking.services', 'queries.reader'),
            ('banking.services', 'transactions.services'),
        ])
        self.assertEqual(found['banking.services', 'transactions.services'].line, 5)
        lowest = find_imports('from accounts.models import UserPreference\n', 'core.navigation')
        self.assertEqual(list(layer_violations(lowest, LAYERS)), [('core.navigation', 'accounts.models')])

    def test_layer_check_accepts_same_app_same_layer_lower_layers_and_external_packages(self):
        imports = [
            *find_imports(dedent('''\
                import json
                from django.db import transaction
                from core.dates import date_order
                from categories.models import Category
                from banking.models import BankAccount
                from transactions.models import Transaction
                from .models import Transaction as Same
            '''), 'transactions.services'),
            *find_imports('from categories.models import Category\n', 'accounts.demo_data'),
            *find_imports(dedent('''\
                from sandbox.models import ScenarioDraft
                from dashboard.services import get_dashboard_summary
                from investments.services import get_monthly_cash_positions
            '''), 'planning.services'),
        ]
        self.assertEqual(layer_violations(imports, LAYERS), {})

    def test_module_layers_apply_to_importers_targets_and_same_app_imports(self):
        placed = {'core.dates': 2, 'planning.models': 5, 'banking.views': 7}
        imports = [
            *find_imports(dedent('''\
                from planning import models
                from planning.models import GoalAllocation
                from planning.services import goal_sources
            '''), 'queries.availability'),
            *find_imports('from planning.services import category_family\n', 'planning.models'),
            *find_imports('from planning.models import CategoryBudget\n', 'planning.services'),
            *find_imports('from banking.views import workspace\n', 'banking.services'),
            *find_imports('from banking.models import Bank\nfrom .base import OwnedView\n', 'banking.views.workspace'),
            *find_imports('from queries.reader import FinanceReader\n', 'banking.viewsets'),
            *find_imports('from core import clock\nfrom core import dates\n', 'pages.views'),
        ]
        found = layer_violations(imports, LAYERS, placed)
        self.assertEqual(sorted(found), [
            ('banking.services', 'banking.views'),
            ('banking.viewsets', 'queries.reader'),
            ('pages.views', 'core'),
            ('planning.models', 'planning.services'),
            ('queries.availability', 'planning.services'),
        ])
        self.assertEqual(found['pages.views', 'core'].target, 'core.dates')
        self.assertEqual(module_layer('banking.views.workspace.BankDetailView', LAYERS, placed), 7)
        self.assertEqual(module_layer('banking.viewsets', LAYERS, placed), 3)
        self.assertEqual(module_layer('planning.models.GoalAllocation', LAYERS, placed), 5)
        self.assertEqual(module_layer('planning', LAYERS, placed), 7)
        self.assertEqual(module_layer('core.dates', LAYERS, {}), 1)

    def test_private_check_reports_private_names_of_other_apps(self):
        source = dedent('''\
            from dashboard.services import _transaction_occurrence_date, get_dashboard_summary

            def build():
                from investments.forms._styles import INPUT_CLASSES
                from banking import _helpers as helpers
                import transactions._legacy
                from core.dates import __private
        ''')
        found = private_name_violations(find_imports(source, 'sandbox.cash_flow'), LAYERS)
        self.assertEqual(sorted(found), [
            ('sandbox.cash_flow', 'banking._helpers'),
            ('sandbox.cash_flow', 'core.dates.__private'),
            ('sandbox.cash_flow', 'dashboard.services._transaction_occurrence_date'),
            ('sandbox.cash_flow', 'investments.forms._styles.INPUT_CLASSES'),
            ('sandbox.cash_flow', 'transactions._legacy'),
        ])
        self.assertEqual(found['sandbox.cash_flow', 'investments.forms._styles.INPUT_CLASSES'].line, 4)

    def test_private_check_accepts_own_app_dunder_external_and_alias_names(self):
        source = dedent('''\
            from ._styles import INPUT_CLASSES
            from investments.services import _snapshot_rows
            from banking import __version__
            import banking.services as _banking_services
            from os import _exit
            from django.utils import _os
        ''')
        found = private_name_violations(find_imports(source, 'investments.forms.operations'), LAYERS)
        self.assertEqual(found, {})

    def test_allowlist_comparison_reports_new_violations_and_stale_entries(self):
        found = layer_violations(
            find_imports('from transactions.models import Transaction\n', 'banking.credits'), LAYERS,
        )
        allowlist = frozenset({('banking.views.base', 'transactions.services')})
        new, stale = compare_with_allowlist(found, allowlist)
        self.assertEqual(new, [('banking.credits', 'transactions.models')])
        self.assertEqual(stale, [('banking.views.base', 'transactions.services')])
        self.assertEqual(compare_with_allowlist(found, frozenset(found)), ([], []))
        message = stale_message('LAYER_ALLOWLIST', stale)
        self.assertIn('Remove them from LAYER_ALLOWLIST', message)
        self.assertIn("('banking.views.base', 'transactions.services')", message)

    def test_scan_skips_migrations_tests_and_non_package_folders(self):
        with tempfile.TemporaryDirectory(prefix='tuxedo-import-layers-') as directory:
            root = Path(directory)
            files = {
                'banking/__init__.py': '',
                'banking/services.py': 'from transactions.models import Transaction\n',
                'banking/views/__init__.py': 'from .base import OwnedView\n',
                'banking/migrations/0001_initial.py': 'from dashboard.models import Report\n',
                'banking/tests/test_services.py': 'from dashboard.services import _helper\n',
                'scripts/__init__.py': '',
                'not-a-package/__init__.py': '',
                '.hidden/__init__.py': '',
                'static/app.py': '',
            }
            for name, source in files.items():
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(source, encoding='utf-8')
            self.assertEqual(discover_packages(root), {'banking'})
            imports, paths = scan_apps(root, {'banking', 'queries'})
        self.assertEqual(paths, {
            'banking': Path('banking/__init__.py'),
            'banking.services': Path('banking/services.py'),
            'banking.views': Path('banking/views/__init__.py'),
        })
        self.assertEqual(sorted(item.target for item in imports), [
            'banking.views.base.OwnedView', 'transactions.models.Transaction',
        ])


class RepositoryImportTests(unittest.TestCase):
    """The app sources keep to both checks, except for the allowlisted violations."""

    @classmethod
    def setUpClass(cls):
        cls.imports, cls.paths = scan_apps(ROOT, LAYERS)
        cls.layer_found = layer_violations(cls.imports, LAYERS)
        cls.private_found = private_name_violations(cls.imports, LAYERS)

    def location(self, item):
        return f'{self.paths[item.importer]}:{item.line}'

    def test_every_first_party_package_has_a_layer(self):
        packages = discover_packages(ROOT)
        unplaced = sorted(packages - set(LAYERS))
        if unplaced:
            self.fail(f'Add these packages to LAYERS with a layer from {ARCHITECTURE}: {unplaced}')
        absent = sorted(set(LAYERS) - packages - PLANNED_APPS)
        if absent:
            self.fail(f'These LAYERS apps have no package. Remove them from LAYERS: {absent}')
        created = sorted(PLANNED_APPS & packages)
        if created:
            self.fail(f'These planned apps now exist as packages. Remove them from PLANNED_APPS: {created}')
        self.assertEqual({app_of(module) for module in self.paths}, packages)

    def test_imports_follow_the_layer_order(self):
        new, _ = compare_with_allowlist(self.layer_found, LAYER_ALLOWLIST)
        if new:
            lines = [
                f'Imports against the layer order in {ARCHITECTURE}. Import only from the '
                'same or a lower layer, or move the code. Do not add entries to LAYER_ALLOWLIST.',
            ]
            for key in new:
                item = self.layer_found[key]
                lines.append(
                    f'  {self.location(item)}: {item.importer} (layer {module_layer(item.importer, LAYERS)}) '
                    f'imports {item.target} (layer {module_layer(item.target, LAYERS)})'
                )
            self.fail('\n'.join(lines))

    def test_module_layers_name_scanned_modules_in_another_layer(self):
        unknown = sorted(set(MODULE_LAYERS) - set(self.paths))
        if unknown:
            self.fail(f'These MODULE_LAYERS keys name no scanned module. Remove them: {unknown}')
        same = sorted(key for key, layer in MODULE_LAYERS.items() if layer == LAYERS[app_of(key)])
        if same:
            self.fail(f'These MODULE_LAYERS entries repeat the layer of their app. Remove them: {same}')

    def test_layer_allowlist_entries_still_occur(self):
        _, stale = compare_with_allowlist(self.layer_found, LAYER_ALLOWLIST)
        if stale:
            self.fail(stale_message('LAYER_ALLOWLIST', stale))

    def test_no_private_names_are_imported_from_other_apps(self):
        new, _ = compare_with_allowlist(self.private_found, PRIVATE_NAME_ALLOWLIST)
        if new:
            lines = [
                'Imports of private names from another app. Make the name public in its app '
                'or move the code. Do not add entries to PRIVATE_NAME_ALLOWLIST.',
            ]
            for key in new:
                item = self.private_found[key]
                lines.append(f'  {self.location(item)}: {item.importer} imports {item.target}')
            self.fail('\n'.join(lines))

    def test_private_name_allowlist_entries_still_occur(self):
        _, stale = compare_with_allowlist(self.private_found, PRIVATE_NAME_ALLOWLIST)
        if stale:
            self.fail(stale_message('PRIVATE_NAME_ALLOWLIST', stale))


if __name__ == '__main__':
    unittest.main()
