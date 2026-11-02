"""Keep the financial calendar of product code in core.clock (R10).

docs/v2/architecture.md#r10-financial-time-zone requires that all "today"
values come from one helper. ``core.clock.today()`` returns the current date in
the financial time zone (``TUXEDO_TIME_ZONE``), and
``core.clock.local_date(value)`` returns the financial date of an aware
datetime. This check fails when another product module reads a date from
another clock:

- ``django.utils.timezone.localdate`` uses the active time zone;
- ``.date()`` directly on ``timezone.localtime(...)`` uses the active time zone,
  and on ``timezone.now()`` gives the UTC date;
- ``datetime.date.today``, ``datetime.datetime.now``, ``datetime.datetime.today``
  and ``datetime.datetime.utcnow`` use the host clock or UTC.

The check also finds these functions through import aliases, for example
``from django.utils.timezone import localdate`` or ``import datetime as dt``.
It finds references too, such as ``default=date.today``. A local name that
hides an imported name is not resolved, so a local variable named ``date``
can give a false report.

The check parses the source files with ast and does not import Django or app
modules. It does not scan ``migrations/`` and ``tests/`` packages or
``scripts/``.

SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""

import ast
from dataclasses import dataclass
from operator import attrgetter
from pathlib import Path
import re
import tempfile
from textwrap import dedent
import unittest


ROOT = Path(__file__).resolve().parents[2]
GUIDE = 'docs/operations.md#financial-calendar'

# The only module that may read the clock for a financial date.
CLOCK_MODULE = 'core.clock'

# Top-level folders that are never product packages: repository tooling and
# repository tests.
NOT_PRODUCT = frozenset({'scripts', 'tests'})

# Folders in a package that the check does not scan.
SKIPPED_FOLDERS = frozenset({'migrations', 'tests'})

# Functions that give a date or time from another clock, by qualified name.
FORBIDDEN_FUNCTIONS = {
    'django.utils.timezone.localdate': 'date in the active time zone',
    'datetime.date.today': 'date in the host time zone',
    'datetime.datetime.now': 'time in the host time zone',
    'datetime.datetime.today': 'time in the host time zone',
    'datetime.datetime.utcnow': 'UTC time',
}

# Functions whose result must not be converted with .date() directly.
NO_DATE_OF = {
    'django.utils.timezone.localtime': 'date in the active time zone',
    'django.utils.timezone.now': 'UTC date',
}

# Exceptions, as (module, use) -> reason. A use is a key of
# FORBIDDEN_FUNCTIONS, or a key of NO_DATE_OF followed by '().date'. Add an
# entry only when a module must use another clock, and give the reason. An
# entry that no longer occurs fails, so remove it with its use.
ALLOWLIST = {}


@dataclass(frozen=True)
class ClockUse:
    """One use of another clock in a module."""

    module: str
    name: str
    line: int

    @property
    def key(self):
        return (self.module, self.name)

    @property
    def reason(self):
        if self.name in FORBIDDEN_FUNCTIONS:
            return FORBIDDEN_FUNCTIONS[self.name]
        return NO_DATE_OF[self.name.removesuffix('().date')]


def import_aliases(tree):
    """Return the qualified name of each local name that an import binds.

    The result includes the imports inside functions, classes and conditional
    blocks. Relative and star imports bind no name in the result.
    """
    aliases = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.asname:
                    aliases[alias.asname] = alias.name
                else:
                    # "import django.utils.timezone" binds the name "django".
                    top = alias.name.partition('.')[0]
                    aliases[top] = top
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            for alias in node.names:
                if alias.name != '*':
                    aliases[alias.asname or alias.name] = f'{node.module}.{alias.name}'
    return aliases


def qualified_name(node, aliases):
    """Return the qualified name of a name or attribute chain, or None.

    The first name of the chain must be bound by an import.
    """
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if not isinstance(node, ast.Name) or node.id not in aliases:
        return None
    return '.'.join([aliases[node.id], *reversed(parts)])


def find_clock_uses(source, module, *, filename='<source>'):
    """Return the uses of another clock in a module, in line order."""
    tree = ast.parse(source, filename)
    aliases = import_aliases(tree)
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Name, ast.Attribute)) and isinstance(node.ctx, ast.Load):
            name = qualified_name(node, aliases)
            if name in FORBIDDEN_FUNCTIONS:
                found.add(ClockUse(module, name, node.lineno))
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and node.func.attr == 'date' and isinstance(node.func.value, ast.Call)):
            name = qualified_name(node.func.value.func, aliases)
            if name in NO_DATE_OF:
                found.add(ClockUse(module, f'{name}().date', node.lineno))
    return sorted(found, key=attrgetter('line', 'name'))


def discover_packages(root):
    """Return the names of the top-level product packages in root.

    A package is a folder with ``__init__.py``. A folder name that is not a
    Python identifier, for example a hidden folder or ``assistant-private``,
    cannot be imported, so the function does not look inside that folder.
    """
    return sorted(
        path.name for path in root.iterdir()
        if path.name.isidentifier() and path.name not in NOT_PRODUCT
        and (path / '__init__.py').is_file()
    )


def scan_packages(root):
    """Return the clock uses in the product packages and the file of each scanned module.

    The clock module is scanned for its path, but its uses are not reported.
    """
    found, paths = [], {}
    for package in discover_packages(root):
        for path in sorted((root / package).rglob('*.py')):
            relative = path.relative_to(root)
            if SKIPPED_FOLDERS.intersection(relative.parts[:-1]):
                continue
            parts = relative.with_suffix('').parts
            module = '.'.join(parts[:-1] if parts[-1] == '__init__' else parts)
            paths[module] = relative
            if module != CLOCK_MODULE:
                found += find_clock_uses(path.read_bytes(), module, filename=str(relative))
    return found, paths


def compare_with_allowlist(found, allowlist):
    """Return the uses outside the allowlist and the allowlist entries that no longer occur."""
    new = [item for item in found if item.key not in allowlist]
    stale = sorted(set(allowlist) - {item.key for item in found})
    return new, stale


class ClockUseDetectionTests(unittest.TestCase):
    """Synthetic sources show what the check reports and what it accepts."""

    def names_and_lines(self, source, module='banking.example'):
        return [(item.name, item.line) for item in find_clock_uses(dedent(source), module)]

    def test_calls_of_other_clocks_are_found(self):
        source = '''\
            from datetime import date, datetime
            from django.utils import timezone

            def report(value):
                due = timezone.localdate()
                host = date.today()
                stamp = datetime.now()
                same = datetime.today()
                legacy = datetime.utcnow()
                utc_day = timezone.now().date()
                active_day = timezone.localtime(value).date()
                current_day = timezone.localtime().date()
        '''
        self.assertEqual(self.names_and_lines(source), [
            ('django.utils.timezone.localdate', 5),
            ('datetime.date.today', 6),
            ('datetime.datetime.now', 7),
            ('datetime.datetime.today', 8),
            ('datetime.datetime.utcnow', 9),
            ('django.utils.timezone.now().date', 10),
            ('django.utils.timezone.localtime().date', 11),
            ('django.utils.timezone.localtime().date', 12),
        ])

    def test_aliases_references_and_nested_imports_are_found(self):
        source = '''\
            import datetime
            import datetime as dt
            import django.utils.timezone
            from datetime import date as calendar_date, datetime as moment
            from django.utils import timezone as tz
            from django.utils.timezone import localdate, localdate as financial_day, now

            class Report:
                created = models.DateField(default=calendar_date.today)

                def build(self):
                    from django.utils.timezone import localtime
                    return (localdate(), financial_day(), datetime.date.today(),
                            dt.datetime.now(), moment.today(), tz.localdate(),
                            django.utils.timezone.localdate(), now().date(),
                            localtime(self.stamp).date())
        '''
        self.assertEqual(self.names_and_lines(source), [
            ('datetime.date.today', 9),
            ('datetime.date.today', 13),
            ('django.utils.timezone.localdate', 13),
            ('datetime.datetime.now', 14),
            ('datetime.datetime.today', 14),
            ('django.utils.timezone.localdate', 14),
            ('django.utils.timezone.localdate', 15),
            ('django.utils.timezone.now().date', 15),
            ('django.utils.timezone.localtime().date', 16),
        ])

    def test_instants_conversions_and_the_clock_helpers_are_accepted(self):
        source = '''\
            from datetime import date, datetime, time, timedelta, timezone as datetime_timezone
            from django.utils import timezone
            from core import clock
            from core.clock import local_date, today

            def report(value, row):
                created = timezone.now()
                shown = timezone.localtime(value)
                hour = timezone.localtime(value).time()
                cutoff = clock.today() - timedelta(days=1)
                stamp_day = clock.local_date(value)
                other = (today(), local_date(value), date(2026, 10, 19), date.fromisoformat('2026-10-19'))
                start = datetime.combine(cutoff, time.min, tzinfo=datetime_timezone.utc)
                parsed = datetime.fromisoformat('2026-10-19T00:30:00+00:00').date()
                utc = datetime_timezone.utc
                attribute = row.date.today()
                text = "timezone.localdate() and date.today() in a string"
                return created, shown, hour, stamp_day, other, start, parsed, utc, attribute, text
        '''
        self.assertEqual(self.names_and_lines(source), [])

    def test_scan_exempts_the_clock_module_and_skips_tests_migrations_and_scripts(self):
        with tempfile.TemporaryDirectory(prefix='tuxedo-financial-clock-') as directory:
            root = Path(directory)
            files = {
                'core/__init__.py': '',
                'core/clock.py': 'from django.utils import timezone\ntoday = timezone.localdate\n',
                'core/dates.py': 'from datetime import date\n\nTODAY = date.today()\n',
                'core/migrations/0001_initial.py': 'from datetime import datetime\nSTAMP = datetime.now()\n',
                'core/tests/test_dates.py': 'from datetime import date\nTODAY = date.today()\n',
                'banking/__init__.py': 'from django.utils.timezone import localdate\nTODAY = localdate()\n',
                'scripts/__init__.py': '',
                'scripts/seed.py': 'from datetime import date\nTODAY = date.today()\n',
                'not-a-package/__init__.py': 'from datetime import date\nTODAY = date.today()\n',
                'static/app.py': 'from datetime import date\nTODAY = date.today()\n',
            }
            for name, source in files.items():
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(source, encoding='utf-8')
            self.assertEqual(discover_packages(root), ['banking', 'core'])
            found, paths = scan_packages(root)
        self.assertEqual(paths, {
            'banking': Path('banking/__init__.py'),
            'core': Path('core/__init__.py'),
            'core.clock': Path('core/clock.py'),
            'core.dates': Path('core/dates.py'),
        })
        self.assertEqual([(item.module, item.name, item.line) for item in found], [
            ('banking', 'django.utils.timezone.localdate', 2),
            ('core.dates', 'datetime.date.today', 3),
        ])

    def test_allowlist_comparison_reports_new_uses_and_stale_entries(self):
        found = find_clock_uses('from datetime import date\nTODAY = date.today()\n', 'ingestion.example')
        allowlist = {('banking.example', 'datetime.datetime.now'): 'Synthetic reason.'}
        new, stale = compare_with_allowlist(found, allowlist)
        self.assertEqual([item.key for item in new], [('ingestion.example', 'datetime.date.today')])
        self.assertEqual(new[0].reason, 'date in the host time zone')
        self.assertEqual(stale, [('banking.example', 'datetime.datetime.now')])
        accepted = {('ingestion.example', 'datetime.date.today'): 'Synthetic reason.'}
        self.assertEqual(compare_with_allowlist(found, accepted), ([], []))
        utc_day = find_clock_uses('from django.utils import timezone\nDAY = timezone.now().date()\n', 'x')
        self.assertEqual(utc_day[0].reason, 'UTC date')


class RepositoryFinancialClockTests(unittest.TestCase):
    """Product modules get financial dates from core.clock."""

    @classmethod
    def setUpClass(cls):
        cls.found, cls.paths = scan_packages(ROOT)

    def test_clock_module_exists_and_imports_no_first_party_package(self):
        self.assertIn(CLOCK_MODULE, self.paths)
        tree = ast.parse((ROOT / self.paths[CLOCK_MODULE]).read_bytes(), str(self.paths[CLOCK_MODULE]))
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                # A relative import is first-party by definition.
                imported.add('.' if node.level else node.module)
        first_party = sorted(
            name for name in imported
            if name == '.' or name.partition('.')[0] in discover_packages(ROOT)
        )
        # Every app layer can import core.clock only if it imports no app.
        self.assertEqual(first_party, [], f'{CLOCK_MODULE} must not import first-party modules')

    def test_product_modules_get_financial_dates_from_the_clock_module(self):
        new, _ = compare_with_allowlist(self.found, ALLOWLIST)
        if new:
            lines = [
                f'Product code gets financial dates from {CLOCK_MODULE} ({GUIDE}). Use '
                'core.clock.today() for today and core.clock.local_date(value) for the date '
                'of an aware datetime. A necessary exception needs an ALLOWLIST entry with a reason.',
            ]
            lines += [
                f'  {self.paths[item.module]}:{item.line}: {item.module} uses {item.name} ({item.reason})'
                for item in new
            ]
            self.fail('\n'.join(lines))

    def test_allowlist_entries_still_occur(self):
        _, stale = compare_with_allowlist(self.found, ALLOWLIST)
        if stale:
            self.fail('\n'.join([
                'These ALLOWLIST entries no longer occur. Remove them from ALLOWLIST:',
                *(f'  {entry!r},' for entry in stale),
            ]))


class TemplateFinancialClockTests(unittest.TestCase):
    """Templates take financial dates from the view, not from the now tag.

    The now tag formats ``django.utils.timezone.now()`` in the active time zone,
    so a month that it names can differ from ``core.clock.today()``. Views put
    the date in the context instead (for example ``current_month_date`` in
    Analytics). The copyright year of the footer is not a financial value.
    """

    NOW_TAG = re.compile(r'{%-?\s*now\b')
    TEMPLATE_ALLOWLIST = frozenset({'templates/partials/footer.html'})

    def test_templates_do_not_use_the_now_tag_for_financial_dates(self):
        found = {
            path.relative_to(ROOT).as_posix()
            for path in (ROOT / 'templates').rglob('*.html')
            if self.NOW_TAG.search(path.read_text(encoding='utf-8'))
        }
        self.assertEqual(sorted(found - self.TEMPLATE_ALLOWLIST), [],
                         f'Pass a date from core.clock in the view context ({GUIDE}).')
        self.assertEqual(sorted(self.TEMPLATE_ALLOWLIST - found), [],
                         'These TEMPLATE_ALLOWLIST entries no longer occur. Remove them.')


if __name__ == '__main__':
    unittest.main()
