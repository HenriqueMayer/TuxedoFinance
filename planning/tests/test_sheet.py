# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The Sheet tab (``planning:sheet``): a simulation that never writes records.

The clock is fixed on 2026-11-10 and the records are data set S.
"""
from decimal import Decimal
import json

from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from planning.sheet import compose, empty_changes, parse_amount, row_key, tax_rules_for
from planning.tests.plan_fixtures import PlanSetMixin, record_counts
from sandbox.models import ScenarioDraft
from sandbox.tax_rules import TAX_RULES

D = Decimal
SHEET = reverse('planning:sheet')


def posted(response, **changes):
    """Return the fields that the rendered page would submit, with ``changes``."""
    sheet = response.context['sheet']
    data = {'months': str(response.context['months_count']), 'bases': response.context['bases_json'],
            'draft': response.context['draft'].pk if response.context['draft'] else '',
            'revision': response.context['revision'], 'name': response.context['name']}
    for row in sheet.rows:
        if row.manual:
            identifier = row.key.split(':', 1)[1]
            data.setdefault('manual', []).append(identifier)
            data[f'manual_label|{identifier}'] = row.label
            data[f'manual_section|{identifier}'] = row.section
        if row.clt_config is not None:
            data.setdefault('clt_keys', []).append(row.key)
            data.update({item['name']: item['value'] for item in row.clt_fields})
        for cell in row.cells:
            if not cell.locked:
                data[cell.field_name] = cell.text
    data.update(changes)
    return data


def income_row(sheet):
    return sheet.section('income')[0]


def expense_row(sheet, label):
    return next(row for row in sheet.section('expense') if row.label == label)


def closing(response, index):
    return response.context['sheet'].totals[index]['closing']


class AmountAndKeyTests(SimpleTestCase):
    def test_typed_and_pasted_formats(self):
        for raw, expected in (('1234.56', '1234.56'), ('1234,56', '1234.56'), ('1.234,56', '1234.56'),
                              ('1,234.56', '1234.56'), ('R$ 1.234,56', '1234.56'), ('1.800', '1800.00'),
                              ('0', '0.00')):
            with self.subTest(raw=raw):
                self.assertEqual(parse_amount(raw), D(expected))
        self.assertIsNone(parse_amount('  '))
        for raw in ('abc', '-5', 'NaN'):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                parse_amount(raw)

    def test_row_identity_drops_the_month(self):
        self.assertEqual(row_key('transaction:3:2026-11'), 'transaction:3')
        self.assertEqual(row_key('card:4:invoice:2026-08'), 'card:4')

    def test_a_year_without_a_table_uses_the_latest_and_says_so(self):
        latest = max(TAX_RULES)
        self.assertEqual(tax_rules_for(latest), (TAX_RULES[latest], False))
        self.assertEqual(tax_rules_for(latest + 1), (TAX_RULES[latest], True))


class LockedCellTests(SimpleTestCase):
    def snapshot(self):
        return {'schema_version': 1, 'user_id': 1, 'cutoff': '2026-11-10', 'start_month': '2026-11-01',
                'end_date': '2026-12-31', 'months': 2, 'currency': 'BRL', 'account_ids': [1], 'accounts': [],
                'opening_balance': '1000.00', 'existing_reserve': '0.00', 'obligations_after_end': [],
                'missing_currencies': [], 'complete': True, 'fingerprint': 'x',
                'events': [{'source_key': 'card:9:invoice:2026-11', 'label': 'Card November', 'date': '2026-11-15',
                            'date_precision': 'day', 'month': '2026-11', 'amount': '300.00', 'incurred_amount': None,
                            'native_amount': '300.00', 'currency': 'BRL', 'account_id': 1, 'direction': 'out',
                            'cash_class': 'consumption', 'evidence_kind': 'confirmed_payment', 'source_url': '', 'fx': None}]}

    def test_a_confirmed_payment_keeps_its_value(self):
        changes = {**empty_changes(), 'cells': {'card:9': {'2026-11': '1.00'}}}
        sheet = compose(self.snapshot(), changes, {'card:9': 'Card'})
        cell = sheet.rows[0].cells[0]
        self.assertTrue(cell.locked)
        self.assertEqual(cell.value, D('300.00'))
        self.assertEqual(sheet.totals[0]['closing'], D('700.00'))
        self.assertEqual(sheet.rows[0].label, 'Card')


class SheetViewTests(PlanSetMixin, TestCase):
    def setUp(self):
        self.client.force_login(self.s.user)

    def test_it_opens_with_one_row_per_source_and_the_engine_balance(self):
        response = self.client.get(SHEET)
        self.assertEqual(response.status_code, 200)
        sheet = response.context['sheet']
        self.assertEqual(len(sheet.months), 6)
        self.assertEqual(len({row.key for row in sheet.rows}), len(sheet.rows))
        # 4,000.00 today, the 1,800.00 invoice on 15 Nov and the 1,200.00 rent on 20 Nov.
        self.assertEqual((sheet.totals[0]['opening'], sheet.totals[0]['closing']), (D('4000.00'), D('1000.00')))
        self.assertContains(response, 'data-sheet')

    def test_a_changed_cell_moves_this_and_later_balances_and_writes_nothing(self):
        before = record_counts()
        opened = self.client.get(SHEET)
        rent = next(row for row in opened.context['sheet'].section('expense') if row.cells[0].value == D('1200.00'))
        data = posted(opened, **{rent.cells[0].field_name: '1000,00'})
        response = self.client.post(SHEET, data)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(closing(response, 0), D('1200.00'))
        self.assertEqual(closing(response, 1) - closing(opened, 1), D('200.00'))
        self.assertEqual(record_counts(), before)

    def test_the_footer_adds_up_and_a_lower_invoice_is_honored(self):
        opened = self.client.get(SHEET)
        invoice = next(row for row in opened.context['sheet'].section('expense') if row.cells[0].value == D('1800.00'))
        response = self.client.post(SHEET, posted(opened, **{invoice.cells[0].field_name: '1500'}))
        for total in response.context['sheet'].totals:
            self.assertEqual(total['opening'] + total['income'] - total['expense'], total['closing'])
        self.assertEqual(closing(response, 0), D('1300.00'))

    def test_empty_uses_the_live_value_and_zero_replaces_it(self):
        opened = self.client.get(SHEET)
        rent = next(row for row in opened.context['sheet'].section('expense') if row.cells[0].value == D('1200.00'))
        name = rent.cells[0].field_name
        self.assertEqual(closing(self.client.post(SHEET, posted(opened, **{name: ''})), 0), D('1000.00'))
        self.assertEqual(closing(self.client.post(SHEET, posted(opened, **{name: '0'})), 0), D('2200.00'))

    def test_a_value_in_an_empty_month_counts(self):
        opened = self.client.get(SHEET)
        rent = next(row for row in opened.context['sheet'].section('expense') if row.cells[0].value == D('1200.00'))
        target = next((cell for cell in rent.cells if not cell.has_source), None)
        if target is None:
            row = opened.context['sheet'].section('expense')[0]
            target = next(cell for cell in row.cells if not cell.has_source)
        response = self.client.post(SHEET, posted(opened, **{target.field_name: '100'}))
        index = next(i for i, item in enumerate(response.context['sheet'].totals) if item['month'] == target.month)
        self.assertEqual(closing(response, index), closing(opened, index) - D('100.00'))

    def test_an_invalid_cell_keeps_the_text_and_blocks_save(self):
        opened = self.client.get(SHEET)
        name = opened.context['sheet'].section('expense')[0].cells[0].field_name
        response = self.client.post(SHEET, posted(opened, **{name: 'abc', 'name': 'Test', 'action': 'save'}))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'value="abc"')
        self.assertFalse(ScenarioDraft.objects.filter(kind='sheet').exists())

    def test_manual_rows_work_without_javascript(self):
        opened = self.client.get(SHEET)
        added = self.client.post(SHEET, posted(opened, action='add_expense'))
        row = next(item for item in added.context['sheet'].rows if item.manual)
        response = self.client.post(SHEET, posted(added, **{
            f"manual_label|{row.key.split(':', 1)[1]}": 'Trip', row.cells[1].field_name: '500'}))
        self.assertEqual(closing(response, 1), closing(opened, 1) - D('500.00'))
        removed = self.client.post(SHEET, posted(response, action=f'remove|{row.key}'))
        self.assertFalse(any(item.manual for item in removed.context['sheet'].rows))

    def test_clt_gross_feeds_the_net_in_every_month(self):
        opened = self.client.get(SHEET)
        added = self.client.post(SHEET, posted(opened, action='add_clt'))
        row = next(item for item in added.context['sheet'].rows if item.manual)
        response = self.client.post(SHEET, posted(added, **{f'clt|{row.key}|gross': '8000,00'}))
        row = next(item for item in response.context['sheet'].rows if item.manual)
        net = row.clt['net']
        self.assertTrue(D('0') < net < D('8000'))
        self.assertTrue(all(cell.value == net for cell in row.cells))
        self.assertEqual(closing(response, 0), closing(opened, 0) + net)
        one = self.client.post(SHEET, posted(response, **{row.cells[1].field_name: '100'}))
        row = next(item for item in one.context['sheet'].rows if item.manual)
        self.assertEqual((row.cells[0].value, row.cells[1].value), (net, D('100.00')))

    def test_the_preview_answers_totals_as_json(self):
        opened = self.client.get(SHEET)
        name = opened.context['sheet'].section('expense')[0].cells[0].field_name
        response = self.client.post(SHEET, posted(opened, **{name: '1'}), headers={'X-Sheet-Preview': '1'})
        self.assertEqual(response.status_code, 200)
        data = json.loads(response.content)
        self.assertTrue(data['valid'])
        self.assertEqual(len(data['totals']), 6)
        self.assertFalse(ScenarioDraft.objects.filter(kind='sheet').exists())

    def test_save_reopen_and_stale_save(self):
        opened = self.client.get(SHEET)
        rent = next(row for row in opened.context['sheet'].section('expense') if row.cells[0].value == D('1200.00'))
        name = rent.cells[0].field_name
        before = record_counts()
        saved = self.client.post(SHEET, posted(opened, **{name: '1000', 'name': 'Cheaper rent', 'action': 'save'}))
        self.assertEqual(saved.status_code, 302)
        draft = ScenarioDraft.objects.get(kind='sheet', user=self.s.user)
        self.assertEqual(record_counts(), {**before, 'ScenarioDraft': before['ScenarioDraft'] + 1})
        reopened = self.client.get(saved['Location'])
        self.assertEqual(closing(reopened, 0), D('1200.00'))
        self.assertEqual(reopened.context['name'], 'Cheaper rent')
        again = self.client.post(SHEET, posted(reopened, action='save'))
        self.assertEqual(again.status_code, 302)
        stale = self.client.post(SHEET, posted(reopened, action='save'))
        self.assertEqual(stale.status_code, 409)
        draft.refresh_from_db()
        self.assertEqual(draft.revision, 2)

    def test_save_needs_a_name(self):
        opened = self.client.get(SHEET)
        response = self.client.post(SHEET, posted(opened, action='save'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Name this simulation')

    def test_a_draft_of_another_user_does_not_open(self):
        other = get_user_model().objects.create_user('sheet-other')
        draft = ScenarioDraft.objects.create(user=other, name='Private', kind='sheet',
                                             payload={'schema_version': 1, 'changes': empty_changes()})
        response = self.client.get(SHEET, {'draft': draft.pk})
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.context['draft'])
        self.assertNotContains(response, 'Private')
