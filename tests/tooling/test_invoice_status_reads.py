"""Keep the stored invoice status out of product reads (2.0.0 plan, R3 step B).

The ``status`` and ``paid_at`` columns of ``banking.CardInvoice`` are a cache:
the settlement state as of the last ledger synchronization. The state changes
with the financial date, so pages calculate it when they are read
(``banking.settlements.invoice_state``, ``CardInvoice.current_status``,
``CardInvoice.status_label``; docs/apps/banking.md#invoice-state). This check
fails when product code reads the cache again:

- a template reads ``<name>.status``, ``<name>.paid_at`` or
  ``<name>.get_status_display`` where ``<name>`` contains ``invoice``;
- Python code reads the same attributes of a value whose name contains
  ``invoice``;
- Python code filters, excludes or gets invoices by ``status`` or ``paid_at``,
  or names these fields in ``values``, ``values_list`` or ``order_by``. A
  query counts as an invoice query when its receiver chain names
  ``CardInvoice`` or a value whose name contains ``invoice``. A related lookup
  such as ``invoices__status`` counts in any query and in ``Q``.

Writes are allowed: an assignment, ``setattr`` and ``save(update_fields=...)``
are not reads. The check parses Python with ast and templates as text; it does
not import Django or app modules. It does not resolve values: a variable with
another name, for example ``row.status`` for an invoice ``row``, is not found.
It does not scan ``migrations/`` and ``tests/`` packages or ``scripts/``.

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
GUIDE = 'docs/apps/banking.md#invoice-state'

# Top-level folders that are never product packages.
NOT_PRODUCT = frozenset({'scripts', 'tests'})

# Folders in a package that the check does not scan.
SKIPPED_FOLDERS = frozenset({'migrations', 'tests'})

# The cached fields and the display method of the cached status.
CACHED_ATTRIBUTES = frozenset({'status', 'paid_at', 'get_status_display'})
CACHED_FIELDS = frozenset({'status', 'paid_at'})

# Query methods whose keyword lookups select rows.
LOOKUP_METHODS = frozenset({'filter', 'exclude', 'get'})

# Query methods whose positional texts name fields.
FIELD_METHODS = frozenset({'values', 'values_list', 'order_by'})

TEMPLATE_READ = re.compile(r'\b([A-Za-z_]*invoice\w*)\.(status|paid_at|get_status_display)\b', re.IGNORECASE)

# Exceptions, as (module, function) -> reason. ``function`` is the qualified
# name of the enclosing function, or '' at module level. An entry that no
# longer occurs fails, so remove it with its read.
ALLOWLIST = {
    ('banking.settlements', 'invoice_projection'): (
        'The settlement rule keeps the stored paid_at of an automatic invoice unchanged; '
        'synchronization writes this result back to the cache.'),
}


@dataclass(frozen=True)
class CacheRead:
    """One read of the cached invoice state."""

    module: str
    function: str
    line: int
    detail: str

    @property
    def key(self):
        return (self.module, self.function)


def terminal_name(node):
    """Return the last identifier of a name or attribute, or None."""
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    return None


def names_invoice(name):
    return name is not None and (name == 'CardInvoice' or 'invoice' in name.lower())


def receiver_names(node):
    """Return the identifiers of a call receiver chain, for example ``CardInvoice.objects.filter(...)``."""
    names = []
    while True:
        if isinstance(node, ast.Call):
            node = node.func
        elif isinstance(node, ast.Attribute):
            names.append(node.attr)
            node = node.value
        elif isinstance(node, ast.Name):
            names.append(node.id)
            return names
        else:
            return names


def lookup_reads_cache(lookup, invoice_query):
    """Return whether a keyword lookup selects by a cached field.

    ``status`` and ``paid_at`` count first in an invoice query. After an
    invoice relation (``invoice``, ``invoices``, ``card_invoices``), they count
    in any query.
    """
    parts = lookup.split('__')
    if invoice_query and parts[0] in CACHED_FIELDS:
        return True
    return any('invoice' in part.lower() and following in CACHED_FIELDS
               for part, following in zip(parts, parts[1:]))


class CacheReadFinder(ast.NodeVisitor):
    def __init__(self, module):
        self.module = module
        self.scope = []
        self.found = []

    def add(self, node, detail):
        self.found.append(CacheRead(self.module, '.'.join(self.scope), node.lineno, detail))

    def visit_scope(self, node):
        self.scope.append(node.name)
        self.generic_visit(node)
        self.scope.pop()

    visit_FunctionDef = visit_AsyncFunctionDef = visit_ClassDef = visit_scope

    def visit_Attribute(self, node):
        if (node.attr in CACHED_ATTRIBUTES and isinstance(node.ctx, ast.Load)
                and names_invoice(terminal_name(node.value))):
            self.add(node, f'reads {terminal_name(node.value)}.{node.attr}')
        self.generic_visit(node)

    def visit_Call(self, node):
        method = terminal_name(node.func)
        if method in LOOKUP_METHODS or method == 'Q':
            invoice_query = method != 'Q' and any(names_invoice(name) for name in receiver_names(node.func.value))
            for keyword in node.keywords:
                if keyword.arg and lookup_reads_cache(keyword.arg, invoice_query):
                    self.add(node, f'{method}({keyword.arg}=...)')
            if invoice_query:
                # Q objects inside an invoice query select invoices too.
                for argument in node.args:
                    for inner in ast.walk(argument):
                        if isinstance(inner, ast.Call) and terminal_name(inner.func) == 'Q':
                            for keyword in inner.keywords:
                                if keyword.arg and keyword.arg.split('__')[0] in CACHED_FIELDS:
                                    self.add(inner, f'{method}(Q({keyword.arg}=...))')
        elif (method in FIELD_METHODS and isinstance(node.func, ast.Attribute)
                and any(names_invoice(name) for name in receiver_names(node.func.value))):
            for argument in node.args:
                if (isinstance(argument, ast.Constant) and isinstance(argument.value, str)
                        and argument.value.lstrip('-').split('__')[0] in CACHED_FIELDS):
                    self.add(node, f'{method}({argument.value!r})')
        self.generic_visit(node)


def find_python_reads(source, module, *, filename='<source>'):
    """Return the cache reads of a Python module, in line order."""
    finder = CacheReadFinder(module)
    finder.visit(ast.parse(source, filename))
    return sorted(set(finder.found), key=attrgetter('line', 'detail'))


def find_template_reads(text, name):
    """Return ``(name, line, read)`` for each cache read of a template."""
    return [(name, text.count('\n', 0, match.start()) + 1, match.group(0))
            for match in TEMPLATE_READ.finditer(text)]


def discover_packages(root):
    """Return the names of the top-level product packages in root."""
    return sorted(
        path.name for path in root.iterdir()
        if path.name.isidentifier() and path.name not in NOT_PRODUCT
        and (path / '__init__.py').is_file()
    )


def scan_python(root):
    """Return the cache reads of the product modules and the file of each module."""
    found, paths = [], {}
    for package in discover_packages(root):
        for path in sorted((root / package).rglob('*.py')):
            relative = path.relative_to(root)
            if SKIPPED_FOLDERS.intersection(relative.parts[:-1]):
                continue
            parts = relative.with_suffix('').parts
            module = '.'.join(parts[:-1] if parts[-1] == '__init__' else parts)
            paths[module] = relative
            found += find_python_reads(path.read_bytes(), module, filename=str(relative))
    return found, paths


def template_files(root):
    """Return the template files: the project folder and the folder of each package."""
    folders = [root / 'templates', *(root / package / 'templates' for package in discover_packages(root))]
    return [path for folder in folders if folder.is_dir()
            for path in sorted(folder.rglob('*')) if path.is_file() and path.suffix in ('.html', '.txt')]


def scan_templates(root):
    found = []
    for path in template_files(root):
        found += find_template_reads(path.read_text(encoding='utf-8'), str(path.relative_to(root)))
    return found


def compare_with_allowlist(found, allowlist):
    """Return the reads outside the allowlist and the allowlist entries that no longer occur."""
    new = [item for item in found if item.key not in allowlist]
    stale = sorted(set(allowlist) - {item.key for item in found})
    return new, stale


class CacheReadDetectionTests(unittest.TestCase):
    """Synthetic sources show what the check reports and what it accepts."""

    def reads(self, source, module='banking.example'):
        return [(item.function, item.line, item.detail) for item in find_python_reads(dedent(source), module)]

    def test_attribute_reads_and_invoice_queries_are_found(self):
        source = '''\
            from banking.models import CardInvoice, CreditCard
            from django.db.models import Count, Q

            def report(user, invoice, row):
                shown = (invoice.status, row.invoice.paid_at, invoice.get_status_display())
                CardInvoice.objects.filter(user=user).exclude(status='PAID')
                invoices = CardInvoice.objects.filter(user=user)
                invoices.filter(status__in=['PAID'])
                CardInvoice.objects.get(pk=1, paid_at__isnull=False)
                CardInvoice.objects.filter(Q(status='PAID') | Q(user=user))
                CreditCard.objects.annotate(open=Count('invoices', filter=Q(invoices__status='PAID')))
                CreditCard.objects.filter(invoices__paid_at__isnull=True)
                invoices.values_list('status', flat=True)
                invoices.order_by('-paid_at')

            class Rows:
                def build(self, selected_invoice):
                    return selected_invoice.status
        '''
        self.assertEqual(self.reads(source), [
            ('report', 5, 'reads invoice.get_status_display'),
            ('report', 5, 'reads invoice.paid_at'),
            ('report', 5, 'reads invoice.status'),
            ('report', 6, 'exclude(status=...)'),
            ('report', 8, 'filter(status__in=...)'),
            ('report', 9, 'get(paid_at__isnull=...)'),
            ('report', 10, 'filter(Q(status=...))'),
            ('report', 11, 'Q(invoices__status=...)'),
            ('report', 12, 'filter(invoices__paid_at__isnull=...)'),
            ('report', 13, "values_list('status')"),
            ('report', 14, "order_by('-paid_at')"),
            ('Rows.build', 18, 'reads selected_invoice.status'),
        ])

    def test_writes_calculated_state_and_other_models_are_accepted(self):
        source = '''\
            from banking.models import CardInvoice
            from ingestion.models import ImportBatch

            def refresh(invoice, batch, projected):
                invoice.status = projected['status']
                setattr(invoice, 'paid_at', projected['paid_at'])
                invoice.save(update_fields=['status', 'paid_at', 'updated_at'])
                labels = (invoice.status_label, invoice.current_status, invoice.current_state.paid_at)
                ImportBatch.objects.filter(user=batch.user).exclude(status='UNDONE')
                values = {'status': projected['status'], 'paid_at': None}
                CardInvoice.Status.PAID
                return batch.status, labels, values, CardInvoice.objects.filter(user=batch.user, amount=0)
        '''
        self.assertEqual(self.reads(source), [])

    def test_template_reads_are_found_and_calculated_labels_are_accepted(self):
        text = dedent('''\
            {{ invoice.get_status_display }}
            {% if invoice.status == 'PAID' %}{{ selected_invoice.paid_at }}{% endif %}
            {{ invoice.status_label }} {{ invoice.current_status }} {{ batch.status }} {{ invoice_status }}
            {% blocktranslate with status=invoice.status %}{{ status }}{% endblocktranslate %}
        ''')
        self.assertEqual([(line, read) for _name, line, read in find_template_reads(text, 'x.html')], [
            (1, 'invoice.get_status_display'),
            (2, 'invoice.status'),
            (2, 'selected_invoice.paid_at'),
            (4, 'invoice.status'),
        ])

    def test_scan_skips_tests_migrations_and_scripts(self):
        with tempfile.TemporaryDirectory(prefix='tuxedo-invoice-status-') as directory:
            root = Path(directory)
            files = {
                'banking/__init__.py': '',
                'banking/views.py': 'def show(invoice):\n    return invoice.status\n',
                'banking/migrations/0001_initial.py': 'def forward(invoice):\n    return invoice.status\n',
                'banking/tests/test_views.py': 'def test(invoice):\n    return invoice.status\n',
                'banking/templates/banking/row.html': '{{ invoice.status }}\n',
                'scripts/__init__.py': '',
                'scripts/seed.py': 'def seed(invoice):\n    return invoice.status\n',
                'templates/list.html': '<p>\n{{ invoice.get_status_display }}</p>\n',
            }
            for name, source in files.items():
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(source, encoding='utf-8')
            found, paths = scan_python(root)
            templates = scan_templates(root)
        self.assertEqual(paths, {'banking': Path('banking/__init__.py'), 'banking.views': Path('banking/views.py')})
        self.assertEqual([(item.module, item.function, item.line) for item in found], [('banking.views', 'show', 2)])
        self.assertEqual(templates, [
            (str(Path('templates/list.html')), 2, 'invoice.get_status_display'),
            (str(Path('banking/templates/banking/row.html')), 1, 'invoice.status'),
        ])

    def test_allowlist_comparison_reports_new_reads_and_stale_entries(self):
        found = find_python_reads('def show(invoice):\n    return invoice.status\n', 'banking.example')
        allowlist = {('banking.other', 'refresh'): 'Synthetic reason.'}
        new, stale = compare_with_allowlist(found, allowlist)
        self.assertEqual([item.key for item in new], [('banking.example', 'show')])
        self.assertEqual(stale, [('banking.other', 'refresh')])
        self.assertEqual(compare_with_allowlist(found, {('banking.example', 'show'): 'Synthetic reason.'}), ([], []))


class RepositoryInvoiceStatusReadTests(unittest.TestCase):
    """Product code reads the calculated invoice state, not its cache."""

    @classmethod
    def setUpClass(cls):
        cls.found, cls.paths = scan_python(ROOT)

    def test_templates_show_the_calculated_status(self):
        found = scan_templates(ROOT)
        if found:
            self.fail('\n'.join([
                f'Templates show the invoice status as of today ({GUIDE}). Use invoice.status_label, '
                'invoice.current_status or invoice.current_state instead of the stored cache:',
                *(f'  {name}:{line}: {read}' for name, line, read in found),
            ]))

    def test_python_reads_the_calculated_status(self):
        new, _ = compare_with_allowlist(self.found, ALLOWLIST)
        if new:
            self.fail('\n'.join([
                f'Product code reads the invoice state as of today ({GUIDE}). Use '
                'banking.settlements.invoice_state or attach_invoice_states, or CardInvoice.current_status, '
                'and filter the calculated status in Python. A necessary exception needs an ALLOWLIST entry '
                'with a reason.',
                *(f'  {self.paths[item.module]}:{item.line}: {item.function or "<module>"} {item.detail}'
                  for item in new),
            ]))

    def test_allowlist_entries_still_occur(self):
        _, stale = compare_with_allowlist(self.found, ALLOWLIST)
        if stale:
            self.fail('\n'.join([
                'These ALLOWLIST entries no longer occur. Remove them from ALLOWLIST:',
                *(f'  {entry!r},' for entry in stale),
            ]))


if __name__ == '__main__':
    unittest.main()
