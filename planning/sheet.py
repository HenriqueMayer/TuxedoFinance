# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The Sheet tab of the Plan area (docs/apps/planning.md#sheet).

A sheet shows one row for each income or expense source and one column for
each month. It opens with the live values of ``planning.cash_engine``. A changed
cell, a manual row or a CLT salary exists only in the simulation: this module
reads no request, writes nothing and never changes the engine. It applies the
changes to a copy of the snapshot events and then calls ``calculate_cash_flow``,
so the balances follow the same rules as every other projection.

``changes`` is the JSON shape that a saved sheet stores::

    {'cells': {row_key: {'YYYY-MM': '123.45'}},
     'manual': [{'id': hex, 'label': str, 'section': 'income' | 'expense'}],
     'clt': {row_key: {'gross': '8000.00', 'dependents': '0', ...}}}

An empty cell uses the live value. An explicit 0 replaces it.
"""
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
import re

from django.utils.formats import date_format, get_format
from django.utils.translation import gettext as _

from planning.cash_engine import MAX_AMOUNT, calculate_cash_flow, plan_months
from sandbox.services import CltScenario, calculate_clt
from sandbox.tax_rules import TAX_RULES

ZERO = Decimal('0.00')
CENT = Decimal('0.01')
INCOME, EXPENSE = 'income', 'expense'
MAX_MANUAL = 40
MANUAL_PREFIX = 'manual:'
CLT_AMOUNTS = ('gross', 'transport', 'food', 'health', 'pension', 'other')
_MONTH_SUFFIX = re.compile(r':(?:invoice:)?\d{4}-\d{2}$')


def row_key(source_key):
    """Return the identity of a row: the source key without its month."""
    return _MONTH_SUFFIX.sub('', source_key)


def parse_amount(raw):
    """Return the two-decimal amount of a typed or pasted value, or None when empty.

    It accepts ``1234.56``, ``1234,56``, ``1.234,56``, ``1,234.56`` and a
    ``R$`` prefix, because a value pasted from a spreadsheet keeps the format
    of its source. It raises ``ValueError`` for anything else.
    """
    text = str(raw or '').replace('R$', '').replace(' ', ' ').strip().replace(' ', '')
    if not text:
        return None
    comma, dot = text.rfind(','), text.rfind('.')
    if comma >= 0 and dot >= 0:
        decimal_mark = ',' if comma > dot else '.'
        thousands = '.' if decimal_mark == ',' else ','
        text = text.replace(thousands, '').replace(decimal_mark, '.')
    elif comma >= 0:
        text = text.replace(',', '.') if text.count(',') == 1 else text.replace(',', '')
    elif text.count('.') > 1 or re.fullmatch(r'\d{1,3}\.\d{3}', text):
        text = text.replace('.', '')
    try:
        amount = Decimal(text)
    except InvalidOperation:
        raise ValueError(raw) from None
    if not amount.is_finite() or amount < ZERO or amount > MAX_AMOUNT:
        raise ValueError(raw)
    return amount.quantize(CENT)


def display(amount):
    """Return an amount as the text of a cell, in the decimal format of the language."""
    return '' if amount is None else f'{amount:.2f}'.replace('.', get_format('DECIMAL_SEPARATOR'))


def tax_rules_for(year):
    """Return ``(rules, assumed)``. A year without a table uses the latest known table."""
    if year in TAX_RULES:
        return TAX_RULES[year], False
    return TAX_RULES[max(TAX_RULES)], True


def clt_breakdown(config, year):
    """Return the ordinary month of a CLT configuration, or None without a gross salary."""
    def amount(name):
        return Decimal(config.get(name) or '0')

    if amount('gross') <= ZERO:
        return None
    rules, assumed = tax_rules_for(year)
    transport = amount('transport')
    result = calculate_clt(CltScenario(
        amount('gross'), dependents=int(config.get('dependents') or 0), pension=amount('pension'),
        vt_enabled=transport > ZERO, vt_cost=transport, food_employee=amount('food'),
        health_employee=amount('health'), other_deductions=amount('other'),
    ), rules)
    return {'gross': amount('gross'), 'inss': result.ordinary.inss, 'irrf': result.ordinary.irrf,
            'deductions': result.ordinary.deductions, 'net': result.ordinary.net,
            'rule_year': rules.year, 'assumed': assumed}


@dataclass
class Cell:
    month: str
    label: str
    field_name: str
    real: Decimal | None
    base: Decimal | None
    value: Decimal | None
    has_source: bool
    locked: bool = False
    raw: str | None = None
    invalid: bool = False

    @property
    def changed(self):
        return not self.locked and self.value != self.base

    @property
    def text(self):
        if self.raw is not None:
            return self.raw
        if self.value == ZERO and not self.has_source and not self.changed:
            return ''
        return display(self.value)

    @property
    def base_text(self):
        return '' if self.base == ZERO and not self.has_source else display(self.base)


@dataclass
class Row:
    key: str
    label: str
    section: str
    cash_class: str
    direction: str
    source_url: str = ''
    manual: bool = False
    cells: list = field(default_factory=list)
    clt_config: dict | None = None
    clt: dict | None = None

    @property
    def manual_id(self):
        return self.key.removeprefix(MANUAL_PREFIX)

    @property
    def clt_fields(self):
        if self.clt_config is None:
            return []
        labels = (('gross', _('Gross salary')), ('dependents', _('Dependents')), ('transport', _('Transport cost')),
                  ('food', _('Meal benefit deduction')), ('health', _('Health plan deduction')),
                  ('pension', _('Alimony')), ('other', _('Other deductions')))
        fields = []
        for name, label in labels:
            value = self.clt_config.get(name) or ''
            if name != 'dependents' and value:
                value = display(Decimal(value))
            fields.append({'name': f'clt|{self.key}|{name}', 'label': label, 'value': value,
                           'mode': 'numeric' if name == 'dependents' else 'decimal'})
        return fields


@dataclass
class Sheet:
    months: list
    rows: list
    totals: list
    warnings: list
    currency: str

    def section(self, name):
        return [row for row in self.rows if row.section == name]

    def bases(self):
        return {cell.field_name: format(cell.base, 'f') for row in self.rows for cell in row.cells
                if cell.base is not None}


def empty_changes():
    return {'cells': {}, 'manual': [], 'clt': {}}


def _labels(snapshot, names):
    """Return the stable label of each row: the source name, without a month."""
    labels = {}
    for event in snapshot['events']:
        key = row_key(event['source_key'])
        labels.setdefault(key, names.get(key) or event['label'])
    return labels


def _base_rows(snapshot, labels):
    rows = {}
    for event in snapshot['events']:
        # The two legs of a transfer between planned accounts cancel each other.
        if event.get('transfer_internal'):
            continue
        key = row_key(event['source_key'])
        rows.setdefault(key, Row(
            key=key, label=labels[key], section=INCOME if event['direction'] == 'in' else EXPENSE,
            cash_class=event['cash_class'], direction=event['direction'], source_url=event.get('source_url') or '',
        ))
    return rows


def _manual_rows(changes):
    rows = {}
    for item in changes.get('manual', [])[:MAX_MANUAL]:
        key = MANUAL_PREFIX + item['id']
        income = item.get('section') == INCOME
        rows[key] = Row(key=key, label=item.get('label', ''), section=INCOME if income else EXPENSE,
                        cash_class='income' if income else 'consumption', direction='in' if income else 'out',
                        manual=True)
    return rows


def _events_by_cell(snapshot):
    grouped = defaultdict(list)
    for index, event in enumerate(snapshot['events']):
        grouped[row_key(event['source_key']), event['month']].append(index)
    return grouped


def _build_cells(row, snapshot, months, grouped, cells, invalid):
    breakdowns = {}
    for start in months:
        month = start.strftime('%Y-%m')
        events = [snapshot['events'][index] for index in grouped.get((row.key, month), [])]
        amounts = [event['amount'] for event in events]
        real = None if any(amount is None for amount in amounts) else sum((Decimal(a) for a in amounts), ZERO)
        locked = real is None or any(event.get('evidence_kind') == 'confirmed_payment' for event in events)
        base = real
        if row.clt_config and not locked:
            breakdown = breakdowns.setdefault(start.year, clt_breakdown(row.clt_config, start.year))
            if breakdown:
                base = breakdown['net']
        name = f'c|{row.key}|{month}'
        typed = cells.get(month)
        value = base if locked or typed is None else Decimal(typed)
        row.cells.append(Cell(month=month, label=date_format(start, 'M Y'), field_name=name, real=real, base=base, value=value,
                              has_source=bool(events), locked=locked,
                              raw=invalid.get(name), invalid=name in invalid))
    if breakdowns:
        row.clt = next((item for item in breakdowns.values() if item), None)


def _scenario(snapshot, rows, grouped):
    """Return a copy of ``snapshot`` whose events carry the values of the cells."""
    events = [dict(event) for event in snapshot['events']]
    cutoff = date.fromisoformat(snapshot['cutoff'])
    for row in rows:
        for cell in row.cells:
            if cell.locked or cell.value is None or cell.value == cell.real:
                continue
            indexes = grouped.get((row.key, cell.month), [])
            for position, index in enumerate(indexes):
                events[index]['amount'] = f'{cell.value:.2f}' if position == 0 else '0.00'
            if not indexes and cell.value > ZERO:
                first = date.fromisoformat(cell.month + '-01')
                events.append({
                    'source_key': f'sheet:{row.key}:{cell.month}', 'label': row.label,
                    'date': max(first, cutoff + timedelta(days=1)).isoformat(), 'date_precision': 'day',
                    'month': cell.month, 'amount': f'{cell.value:.2f}', 'incurred_amount': None,
                    'native_amount': f'{cell.value:.2f}', 'currency': snapshot['currency'],
                    'account_id': snapshot['account_ids'][0], 'direction': row.direction,
                    'cash_class': row.cash_class, 'evidence_kind': 'hypothetical', 'source_url': '', 'fx': None,
                })
    return {**snapshot, 'events': events}


def compose(snapshot, changes, names=None, invalid=None):
    """Return the ``Sheet`` of ``snapshot`` with ``changes`` applied. Nothing is stored."""
    invalid = invalid or {}
    labels = _labels(snapshot, names or {})
    months = list(plan_months(snapshot))
    rows = {**_base_rows(snapshot, labels), **_manual_rows(changes)}
    grouped = _events_by_cell(snapshot)
    for key, row in rows.items():
        row.clt_config = changes.get('clt', {}).get(key)
        _build_cells(row, snapshot, months, grouped, changes.get('cells', {}).get(key, {}), invalid)
    ordered = sorted(rows.values(), key=lambda row: (row.manual, row.label.casefold(), row.key))
    result = calculate_cash_flow(_scenario(snapshot, ordered, grouped), {})
    totals = []
    for index, month in enumerate(result['months']):
        income = sum((row.cells[index].value or ZERO for row in ordered if row.section == INCOME), ZERO)
        expense = sum((row.cells[index].value or ZERO for row in ordered if row.section == EXPENSE), ZERO)
        totals.append({'month': month['month'], 'opening': month['opening'], 'income': income, 'expense': expense,
                       'closing': month['closing']})
    warnings = []
    if result['missing_currencies']:
        warnings.append(_('Some amounts have no exchange rate. Their cells are blank and the totals are partial.'))
    if any(month['obligation_gap'] for month in result['months']):
        warnings.append(_('A changed value is lower than a recorded card invoice.'))
    if any(row.clt and row.clt['assumed'] for row in ordered):
        latest = max(TAX_RULES)
        warnings.append(_('Months after %(year)s use the %(year)s INSS and IRRF tables.') % {'year': latest})
    return Sheet(months=months, rows=ordered, totals=totals, warnings=warnings, currency=snapshot['currency'])


def known_changes(changes, sheet):
    """Remove what no longer exists in ``sheet``; return ``(changes, removed_count)``."""
    months = {start.strftime('%Y-%m') for start in sheet.months}
    keys = {row.key: row for row in sheet.rows}
    cells, removed = {}, 0
    for key, values in changes.get('cells', {}).items():
        for month, value in values.items():
            if key in keys and month in months:
                cells.setdefault(key, {})[month] = value
            else:
                removed += 1
    clt = {key: value for key, value in changes.get('clt', {}).items() if key in keys}
    removed += len(changes.get('clt', {})) - len(clt)
    return {'cells': cells, 'manual': changes.get('manual', []), 'clt': clt}, removed
