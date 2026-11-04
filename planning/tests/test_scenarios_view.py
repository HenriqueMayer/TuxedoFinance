# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Saved scenarios of Next months (package 4.3b, J7, D4-11, D4-12, D4-24).

The clock is fixed on 2026-11-10. The tests check:

- J7: a what-if that replaces the recorded salary from January 2027, its
  save, the reopened scenario a day later, Compare with current data and an
  unchanged baseline;
- the stale-save check with ``revision`` (HTTP 409, inputs kept);
- Use current data, which writes nothing until Save;
- the read-only archive of each payload fixture kind of package 4.2, and an
  unsupported payload that shows without a server error;
- the list, Delete and ownership.
"""
from datetime import date
from decimal import Decimal
from unittest import mock

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from banking.models import BankAccount
from planning.models import FinancialGoal
from planning.tests.plan_fixtures import PlanSetMixin, build_plan_set, record_counts
from planning.tests.test_months_view import MONTHS, posted, row
from queries.tests.fixtures import ClockMixin, read_only
from sandbox.models import CashCapture, ScenarioDraft
from sandbox.tests.test_scenario_registry import FIXTURES, USER_PK, load_fixture


D = Decimal


def salary_keys(response, first_month):
    return [event['source_key'] for event in response.context['snapshot']['events']
            if event['cash_class'] == 'income' and event['label'] == 'Salary' and event['month'] >= first_month]


class J7Tests(PlanSetMixin, TestCase):
    """J7: replace the recorded salary from January 2027 with 6,500.00 and save the scenario."""

    def setUp(self):
        self.client.force_login(self.s.user)

    def save_raise(self):
        page = self.client.get(MONTHS)
        data = posted(page, action='save', name='Raise from January', **{
            'incomes-0-label': 'New salary', 'incomes-0-amount': '6500.00', 'incomes-0-date': '2027-01-05',
            'incomes-0-recurrence': 'monthly',
            'incomes-0-replace_source_keys': salary_keys(page, '2027-01')})
        preview = self.client.post(MONTHS, {**data, 'action': 'calculate'})
        response = self.client.post(MONTHS, data)
        self.assertEqual(response.status_code, 302, getattr(response, 'context', {}) and response.context['errors'])
        return page, preview, ScenarioDraft.objects.get()

    def test_the_what_if_column_shows_the_raise_each_month(self):
        page, preview, _draft = self.save_raise()
        rows = preview.context['rows']
        self.assertEqual([item.key for item in rows], ['2026-11', '2026-12', '2027-01', '2027-02', '2027-03', '2027-04'])
        self.assertEqual([item.change for item in rows], [D('0.00')] * 2 + [D('500.00')] * 4)
        # The closing difference after n months from January is 500 × n.
        self.assertEqual([item.closing - row(page, item.key).closing for item in rows],
                         [D('0.00')] * 2 + [D('500.00'), D('1000.00'), D('1500.00'), D('2000.00')])
        self.assertContains(preview, 'What-if change')

    def test_the_reopened_scenario_shows_its_capture_and_the_compare_link(self):
        _page, _preview, draft = self.save_raise()
        before = record_counts()
        with mock.patch.object(self.clock, 'today', date(2026, 11, 11)), read_only():
            response = self.client.get(reverse('planning:scenario_detail', args=[draft.pk]))
            compare = self.client.get(reverse('planning:scenario_compare', args=[draft.pk]))
        self.assertEqual((response.status_code, compare.status_code), (200, 200))
        self.assertEqual(record_counts(), before)
        self.assertEqual(response.context['basis'], 'saved')
        self.assertTrue(response.context['capture_is_old'])
        self.assertContains(response, 'data-cash-captured-at')
        self.assertContains(response, reverse('planning:scenario_compare', args=[draft.pk]))
        self.assertContains(response, 'Compare with current data')
        self.assertEqual([item.change for item in response.context['rows']][2:], [D('500.00')] * 4)
        # A day later the current records start in the same month, so the months compare one to one.
        self.assertEqual([item['month'].strftime('%Y-%m') for item in compare.context['months_rows']][:2],
                         ['2026-11', '2026-12'])
        self.assertContains(compare, 'Use current data')
        self.assertFalse(CashCapture.objects.exists())

    def test_the_baseline_does_not_change(self):
        before = self.client.get(MONTHS)
        self.save_raise()
        after = self.client.get(MONTHS)
        self.assertEqual([(item.key, item.closing, item.available) for item in before.context['rows']],
                         [(item.key, item.closing, item.available) for item in after.context['rows']])
        self.assertFalse(after.context['has_whatifs'])

    def test_compare_shows_a_source_change_and_writes_nothing(self):
        _page, _preview, draft = self.save_raise()
        self.s.expense('100.00', date(2026, 11, 12), title='Later change', sync=True)
        before = record_counts()
        with read_only():
            response = self.client.get(reverse('planning:scenario_compare', args=[draft.pk]))
        self.assertEqual(record_counts(), before)
        self.assertTrue(response.context['comparison']['has_changes'])
        november = response.context['months_rows'][0]
        self.assertEqual(november['difference'], D('-100.00'))
        self.assertContains(response, 'Use current data')


class SaveAndCurrentDataTests(PlanSetMixin, TestCase):
    """The revision check (D4-24) and Use current data."""

    def setUp(self):
        self.client.force_login(self.s.user)
        page = self.client.get(MONTHS)
        self.client.post(MONTHS, posted(page, action='save', name='Car', **{
            'expenses-0-label': 'Car', 'expenses-0-amount': '900', 'expenses-0-date': '2026-12-02'}))
        self.draft = ScenarioDraft.objects.get()
        self.url = reverse('planning:scenario_detail', args=[self.draft.pk])

    def test_a_save_increments_the_revision_and_a_stale_save_gets_409(self):
        opened = self.client.get(self.url)
        self.assertEqual(opened.context['revision'], '1')
        first = self.client.post(self.url, posted(opened, action='save', name='Car, cheaper', **{
            'expenses-0-amount': '800'}))
        self.assertRedirects(first, self.url, fetch_redirect_response=False)
        self.draft.refresh_from_db()
        self.assertEqual((self.draft.revision, self.draft.name), (2, 'Car, cheaper'))
        # A second tab still has revision 1.
        stale = self.client.post(self.url, posted(opened, action='save', name='Old tab', **{
            'expenses-0-amount': '700'}))
        self.assertEqual(stale.status_code, 409)
        self.assertContains(stale, 'This scenario was changed in another tab.', status_code=409)
        self.assertContains(stale, 'value="Old tab"', status_code=409)
        self.assertEqual(stale.context['form'].data['expenses-0-amount'], '700')
        self.draft.refresh_from_db()
        self.assertEqual((self.draft.revision, self.draft.name), (2, 'Car, cheaper'))
        self.assertEqual(self.draft.payload['inputs']['expenses-0-amount'], ['800'])

    def test_a_saved_scenario_keeps_its_frozen_snapshot(self):
        self.s.expense('300.00', date(2026, 11, 12), title='Later change')
        opened = self.client.get(self.url)
        self.assertEqual(opened.context['snapshot'], self.draft.payload['snapshot'])
        self.assertEqual(row(opened, '2026-11').available, D('200.00'))

    def test_a_saved_scenario_keeps_its_frozen_earmarks(self):
        FinancialGoal.objects.filter(pk=self.s.goal.pk).update(monthly_contribution=D('100.00'))
        opened = self.client.get(self.url)
        self.assertEqual((row(opened, '2026-11').earmarks, row(opened, '2026-12').earmarks),
                         (D('800.00'), D('1300.00')))
        # The live baseline uses the new contribution.
        self.assertEqual(row(self.client.get(MONTHS), '2026-11').earmarks, D('400.00'))

    def test_a_save_without_a_revision_is_refused(self):
        opened = self.client.get(self.url)
        data = posted(opened, action='save', name='No revision')
        data.pop('revision')
        response = self.client.post(self.url, data)
        self.assertEqual(response.status_code, 409)
        self.draft.refresh_from_db()
        self.assertEqual((self.draft.revision, self.draft.name), (1, 'Car'))

    def test_a_saved_basis_keeps_the_saved_scope(self):
        opened = self.client.get(self.url)
        response = self.client.post(self.url, posted(opened, action='save', months='3', accounts=[]))
        self.assertEqual(response.status_code, 302)
        self.draft.refresh_from_db()
        self.assertEqual(self.draft.payload['inputs']['months'], ['6'])
        self.assertEqual(self.draft.payload['inputs']['accounts'], [str(self.s.checking.pk)])
        self.assertEqual(self.draft.payload['snapshot']['months'], 6)

    def test_use_current_data_keeps_the_saved_scope(self):
        outside = BankAccount.objects.create(user=self.s.user, bank=self.s.bank, name='Savings outside planning',
                                             currency='BRL', opening_balance=D('5000.00'),
                                             opening_date=date(2026, 10, 1), planning_enabled=False)
        accounts = sorted([self.s.checking.pk, outside.pk])
        page = self.client.get(MONTHS)
        scoped = self.client.post(MONTHS, posted(page, months='3', accounts=[str(pk) for pk in accounts]))
        self.client.post(MONTHS, posted(scoped, action='save', name='Three months'))
        draft = ScenarioDraft.objects.get(name='Three months')
        self.assertEqual((draft.payload['snapshot']['months'], draft.payload['snapshot']['account_ids']), (3, accounts))
        url = reverse('planning:scenario_detail', args=[draft.pk])
        response = self.client.post(url, {'action': 'apply_current', 'revision': '1'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['snapshot']['months'], 3)
        self.assertEqual(response.context['snapshot']['account_ids'], accounts)

    def test_use_current_data_writes_nothing_until_save(self):
        self.s.expense('300.00', date(2026, 11, 12), title='Later change')
        before = record_counts()
        with read_only():
            # The Compare page posts only the action and the revision.
            response = self.client.post(self.url, {'action': 'apply_current', 'revision': '1'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(record_counts(), before)
        self.assertEqual(response.context['basis'], 'current')
        # 700.00 closing cash limits the 800.00 of earmarks: nothing is available.
        self.assertEqual((row(response, '2026-11').closing, row(response, '2026-11').available), (D('700.00'), D('0.00')))
        self.assertContains(response, 'Current data applied.')
        self.assertEqual(response.context['form'].data['expenses-0-amount'], '900')
        saved = self.client.post(self.url, posted(response, action='save', basis='current', revision='1'))
        self.assertEqual(saved.status_code, 302)
        self.draft.refresh_from_db()
        self.assertEqual(self.draft.revision, 2)
        self.assertEqual(self.draft.payload['snapshot']['fingerprint'], response.context['snapshot']['fingerprint'])
        self.assertEqual(self.draft.payload['snapshot']['opening_balance'], '4000.00')
        self.assertEqual(len([e for e in self.draft.payload['snapshot']['events'] if e['label'] == 'Later change']), 1)

    def test_the_preview_of_a_scenario_returns_json(self):
        opened = self.client.get(self.url)
        response = self.client.post(self.url, posted(opened, **{'expenses-0-amount': '1000'}),
                                    headers={'X-Cash-Preview': '1'})
        data = response.json()
        self.assertTrue(data['valid'])
        self.assertIn('data-cash-month-row="2026-12"', data['html'])

    def test_another_owner_cannot_open_or_change_the_scenario(self):
        other = build_plan_set('plan-intruder')
        self.client.force_login(other.user)
        for response in (self.client.get(self.url), self.client.post(self.url, {'action': 'save'}),
                         self.client.get(reverse('planning:scenario_compare', args=[self.draft.pk])),
                         self.client.post(reverse('planning:scenario_delete', args=[self.draft.pk]))):
            self.assertEqual(response.status_code, 404)
        self.assertTrue(ScenarioDraft.objects.filter(pk=self.draft.pk).exists())

    def test_list_and_delete(self):
        listed = self.client.get(reverse('planning:scenarios'))
        self.assertContains(listed, 'Car')
        self.assertContains(listed, reverse('planning:scenario_compare', args=[self.draft.pk]))
        confirm = self.client.get(reverse('planning:scenario_delete', args=[self.draft.pk]))
        self.assertContains(confirm, 'Delete scenario')
        self.assertTrue(ScenarioDraft.objects.exists())
        deleted = self.client.post(reverse('planning:scenario_delete', args=[self.draft.pk]))
        self.assertRedirects(deleted, reverse('planning:scenarios'), fetch_redirect_response=False)
        self.assertFalse(ScenarioDraft.objects.exists())
        empty = self.client.get(reverse('planning:scenarios'))
        self.assertContains(empty, 'data-scenarios-empty')


class ArchiveTests(ClockMixin, TestCase):
    """Each payload fixture of package 4.2 opens without a server error (D4-11, D4-12)."""

    TODAY = date(2026, 11, 10)

    def setUp(self):
        self.user = get_user_model().objects.create_user('scenario-owner', pk=USER_PK, password='test')
        self.client.force_login(self.user)
        self.drafts = {name: ScenarioDraft.objects.create(user=self.user, kind=fixture['kind'], name=fixture['name'],
                                                          payload=fixture['payload'])
                       for name, fixture in ((name, load_fixture(name)) for name in FIXTURES)}

    def test_every_fixture_opens_and_writes_nothing(self):
        before = record_counts()
        for name, draft in self.drafts.items():
            with self.subTest(name), read_only():
                response = self.client.get(reverse('planning:scenario_detail', args=[draft.pk]))
                self.assertEqual(response.status_code, 200)
                if draft.kind == 'cash_flow':
                    self.assertEqual(response.context['basis'], 'saved')
                    self.assertTrue(response.context['rows'])
                    compare = self.client.get(reverse('planning:scenario_compare', args=[draft.pk]))
                    self.assertEqual(compare.status_code, 200)
                else:
                    self.assertTemplateUsed(response, 'planning/scenario_archive.html')
                    self.assertContains(response, 'Read-only archive')
                    self.assertNotContains(response, 'name="action" value="save"')
        self.assertEqual(record_counts(), before)
        self.assertFalse(CashCapture.objects.exists())

    def test_archive_results_keep_the_saved_rules(self):
        budget = self.client.get(reverse('planning:scenario_detail', args=[self.drafts['budget_s1_c1_payment_date'].pk]))
        self.assertIsNotNone(budget.context['result'])
        self.assertContains(budget, 'Salary calculation')
        self.assertContains(budget, 'Available after expenses')
        invalid = self.client.get(reverse('planning:scenario_detail', args=[self.drafts['budget_s1_c2_invalid_month'].pk]))
        self.assertEqual(invalid.status_code, 200)
        simulation = self.client.get(reverse('planning:scenario_detail', args=[self.drafts['yield_s1_c1_overrides'].pk]))
        self.assertContains(simulation, 'Ending balance')

    def test_the_archive_shows_no_unsaved_result(self):
        # previous-workspace.js asks before departure from a page with these
        # result markers. An archive has nothing to save (D4-12).
        for name in ('budget_s1_c1_payment_date', 'yield_s1_c1_overrides'):
            with self.subTest(name):
                response = self.client.get(reverse('planning:scenario_detail', args=[self.drafts[name].pk]))
                for marker in ('id="scenario-result-title"', 'id="simulation-result"', 'data-unsaved-preview'):
                    self.assertNotContains(response, marker)
                self.assertContains(response, 'data-archive-result')
        simulation = self.client.get(reverse('planning:scenario_detail', args=[self.drafts['yield_s1_c1_overrides'].pk]))
        self.assertNotContains(simulation, 'expenses of its save')
        self.assertContains(simulation, 'This result keeps the rules of its save')

    def test_archive_kinds_are_read_only(self):
        draft = self.drafts['yield_s1_c1_overrides']
        response = self.client.post(reverse('planning:scenario_detail', args=[draft.pk]), {'action': 'save'})
        self.assertEqual(response.status_code, 405)
        self.assertEqual(self.client.get(reverse('planning:scenario_compare', args=[draft.pk])).status_code, 404)

    def test_an_unsupported_payload_shows_without_a_server_error(self):
        other = get_user_model().objects.create_user('scenario-other')
        payload = load_fixture('cash_flow_s1_c1_start_month')['payload']
        payload['snapshot']['user_id'] = other.pk
        draft = ScenarioDraft.objects.create(user=self.user, kind='cash_flow', name='Foreign snapshot', payload=payload)
        newer = ScenarioDraft.objects.create(user=self.user, kind='yield', name='Newer', payload={'schema_version': 9})
        for item in (draft, newer):
            response = self.client.get(reverse('planning:scenario_detail', args=[item.pk]))
            self.assertEqual(response.status_code, 200)
            self.assertContains(response, 'data-scenario-unsupported')
            self.assertContains(response, reverse('planning:scenario_delete', args=[item.pk]))
        self.assertEqual(self.client.post(reverse('planning:scenario_detail', args=[draft.pk]),
                                          {'action': 'save'}).status_code, 405)
