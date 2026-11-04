# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Next months (``planning:months``): the live baseline and its what-if changes (package 4.3b).

The clock is fixed on 2026-11-10. The tests check:

- the baseline of data set S: the earmarks of the planned goal contribution
  (D4-07), the per-account available money (D4-06) and its equality with
  ``plan_month`` (design 4.3, criterion 6);
- J6: the worked what-if numbers, and a per-account shortage that the total
  of all accounts hides (D4-05, D4-06);
- that every GET and every preview writes nothing and stores no capture
  (D4-08), and that Save checks the fingerprint;
- the native actions without JavaScript: add a row, use the spending target,
  Recalculate and Save.
"""
from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from banking.models import Bank, BankAccount, CreditCard
from categories.models import Category
from demo.profile import seed_demo_profile
from planning.models import FinancialGoal, SpendingTarget
from planning.months import PLAN_RESERVE_PREFIX, plan_reserves
from planning.tests.plan_fixtures import NOVEMBER, PlanSetMixin, build_plan_set, record_counts
from queries.reader import FinanceReader
from queries.tests.fixtures import ClockMixin, read_only
from sandbox import scenarios
from sandbox.models import CashCapture, ScenarioDraft
from transactions.models import Transaction
from transactions.services import read_ledger_state, sync_user_ledger


D = Decimal
MONTHS = reverse('planning:months')


def posted(response, **changes):
    """Return the bound data of a rendered page as POST data, with ``changes``."""
    data = response.context['form'].data.copy()
    data['fingerprint'] = response.context['fingerprint']
    for key, value in changes.items():
        if isinstance(value, list):
            data.setlist(key, value)
        else:
            data[key] = value
    return dict(data.lists())


def row(response, key):
    return next(item for item in response.context['rows'] if item.key == key)


class BaselineTests(PlanSetMixin, TestCase):
    """The live baseline on data set S."""

    def setUp(self):
        self.client.force_login(self.s.user)

    def test_the_baseline_earmarks_the_planned_contribution(self):
        response = self.client.get(MONTHS)
        self.assertEqual(response.status_code, 200)
        november, december = row(response, '2026-11'), row(response, '2026-12')
        # 4,000.00 today, the 1,800.00 invoice on 15 Nov and the 1,200.00 rent on 20 Nov.
        self.assertEqual((november.opening, november.closing), (D('4000.00'), D('1000.00')))
        # 300.00 allocated plus the unreserved contribution of November (D4-07): 800 = 300 + 500.
        self.assertEqual((november.earmarks, november.available), (D('800.00'), D('200.00')))
        self.assertEqual(december.opening, D('1000.00'))
        self.assertEqual(december.earmarks, D('1300.00'))
        self.assertEqual(december.available, december.closing - D('1300.00'))
        self.assertFalse(response.context['has_whatifs'])
        self.assertEqual(response.context['basis'], 'live')
        self.assertContains(response, 'data-cash-month-row="2026-11"')
        self.assertContains(response, 'data-month-card="2026-11"')

    def test_the_baseline_equals_the_month_end_of_this_month(self):
        # Design 4.3, criterion 6: the month-end available money of This month,
        # after the unreserved contributions, equals the baseline of November.
        reader = self.reader()
        plan = reader.plan_month()
        paths = reader.account_paths(self.TODAY, date(2026, 11, 30))
        month_end = paths.days[-1].available.amount - plan.unreserved_contributions.amount
        response = self.client.get(MONTHS)
        self.assertEqual(row(response, '2026-11').available, month_end)
        self.assertEqual(month_end, D('200.00'))

    def test_get_writes_nothing_and_stores_no_capture(self):
        before = record_counts()
        with read_only():
            response = self.client.get(MONTHS)
            head = self.client.head(MONTHS)
        self.assertEqual((response.status_code, head.status_code), (200, 200))
        self.assertEqual(record_counts(), before)
        self.assertFalse(CashCapture.objects.exists())
        # The form carries the plan fingerprint (capture and baseline earmarks), never a capture reference.
        self.assertNotContains(response, 'name="snapshot"')
        self.assertNotEqual(response.context['source_fingerprint'], response.context['snapshot']['fingerprint'])
        self.assertContains(response, f'name="fingerprint" value="{response.context["source_fingerprint"]}"')

    def test_the_preview_writes_nothing_and_returns_json(self):
        page = self.client.get(MONTHS)
        before = record_counts()
        with read_only():
            response = self.client.post(MONTHS, posted(page, **{'target_2026_11': '1500'}),
                                        headers={'X-Cash-Preview': '1'})
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertTrue(data['valid'])
        self.assertEqual(data['fingerprint'], page.context['source_fingerprint'])
        self.assertIn('data-cash-month-row="2026-11"', data['html'])
        self.assertIn('→', data['summary_html'])
        self.assertIn('target_2026_11', data['targets_html'])
        self.assertEqual(record_counts(), before)

    def test_a_preview_with_invalid_input_keeps_the_inputs(self):
        page = self.client.get(MONTHS)
        response = self.client.post(MONTHS, posted(page, **{'expenses-0-label': 'Car', 'expenses-0-amount': 'x'}),
                                    headers={'X-Cash-Preview': '1'})
        data = response.json()
        self.assertFalse(data['valid'])
        self.assertIn('data-cash-invalid', data['html'])

    def test_the_default_accounts_are_the_accounts_in_planning(self):
        outside = BankAccount.objects.create(user=self.s.user, bank=self.s.bank, name='Savings outside planning',
                                             currency='BRL', opening_balance=D('5000.00'),
                                             opening_date=date(2026, 10, 1), planning_enabled=False)
        response = self.client.get(MONTHS)
        self.assertEqual(response.context['snapshot']['account_ids'], [self.s.checking.pk])
        self.assertContains(response, 'Savings outside planning (BRL) · Not in planning')
        # The person can still select the account explicitly.
        selected = self.client.post(MONTHS, posted(response, accounts=[str(self.s.checking.pk), str(outside.pk)]))
        self.assertEqual(selected.context['snapshot']['account_ids'], sorted([self.s.checking.pk, outside.pk]))
        self.assertEqual(row(selected, '2026-11').opening, D('9000.00'))

    def test_foreign_accounts_are_never_captured(self):
        other = build_plan_set('plan-other')
        page = self.client.get(MONTHS)
        response = self.client.post(MONTHS, posted(page, accounts=[str(other.checking.pk)]))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['snapshot']['account_ids'], [self.s.checking.pk])
        self.assertNotContains(response, 'plan-other')

    def test_a_calculator_link_fills_the_first_income_only(self):
        before = record_counts()
        response = self.client.get(MONTHS, {'income_amount': '6500.00', 'income_date': '2026-12-05'})
        self.assertEqual(record_counts(), before)
        self.assertEqual(response.context['form'].data['incomes-0-amount'], '6500.00')
        self.assertEqual(response.context['form'].data['incomes-0-recurrence'], 'monthly')
        self.assertTrue(response.context['has_whatifs'])
        self.assertEqual(row(response, '2026-12').change, D('6500.00'))
        self.assertEqual(row(response, '2026-11').change, D('0.00'))

    def test_add_row_and_use_target_work_without_javascript(self):
        page = self.client.get(MONTHS)
        added = self.client.post(MONTHS, posted(page, action='add_expenses'))
        self.assertEqual(added.context['form'].data['expenses-TOTAL_FORMS'], '2')
        self.assertContains(added, 'name="expenses-1-label"')
        target = self.client.post(MONTHS, posted(page, action='use_target'))
        self.assertEqual(target.context['form'].data['target_2026_11'], '5000.00')
        self.assertEqual(target.context['form'].data['target_2027_04'], '5000.00')
        self.assertTrue(target.context['has_whatifs'])
        self.assertFalse(ScenarioDraft.objects.exists())

    def test_a_row_cannot_take_the_identifier_of_a_baseline_earmark(self):
        page = self.client.get(MONTHS)
        response = self.client.post(MONTHS, posted(page, **{
            'reserves-0-id': PLAN_RESERVE_PREFIX + '2026-11', 'reserves-0-label': 'Trip',
            'reserves-0-amount': '100', 'reserves-0-date': '2026-11-20'}))
        self.assertTrue(response.context['valid'])
        self.assertEqual(row(response, '2026-11').earmarks, D('900.00'))

    def test_a_spending_target_in_another_currency_is_not_used(self):
        SpendingTarget.objects.filter(user=self.s.user).update(currency='USD')
        page = self.client.get(MONTHS)
        response = self.client.post(MONTHS, posted(page, action='use_target'))
        self.assertNotIn('target_2026_11', response.context['form'].data)
        self.assertFalse(response.context['has_whatifs'])
        self.assertContains(response, 'A spending target in another currency was not used.')

    def test_fewer_months_remove_the_monthly_spending_outside_them(self):
        page = self.client.get(MONTHS)
        response = self.client.post(MONTHS, posted(page, months='2', target_2026_11='1500', target_2027_04='900'))
        self.assertEqual(response.context['form'].data['target_2026_11'], '1500')
        self.assertNotIn('target_2027_04', response.context['form'].data)
        self.assertContains(response, 'Some monthly spending values were outside the new months and were removed.')

    def test_a_deleted_row_is_not_a_what_if(self):
        page = self.client.get(MONTHS)
        response = self.client.post(MONTHS, posted(page, **{
            'expenses-0-label': 'Car', 'expenses-0-amount': '900', 'expenses-0-date': '2026-12-02',
            'expenses-0-DELETE': 'on'}))
        self.assertTrue(response.context['valid'], response.context['errors'])
        self.assertFalse(response.context['has_whatifs'])
        self.assertEqual(response.context['whatif_count'], 0)
        self.assertNotContains(response, 'What-if change')
        self.assertEqual(row(response, '2026-12').available, row(page, '2026-12').available)


class SaveTests(PlanSetMixin, TestCase):
    """Save stores one scenario after the fingerprint check (D4-08)."""

    def setUp(self):
        self.client.force_login(self.s.user)

    def test_save_stores_the_existing_payload_shape(self):
        page = self.client.get(MONTHS)
        response = self.client.post(MONTHS, posted(page, action='save', name='Car purchase', **{
            'expenses-0-label': 'Car', 'expenses-0-amount': '900', 'expenses-0-date': '2026-12-02'}))
        draft = ScenarioDraft.objects.get()
        self.assertRedirects(response, reverse('planning:scenario_detail', args=[draft.pk]),
                             fetch_redirect_response=False)
        self.assertEqual((draft.kind, draft.name, draft.revision, draft.schema_version, draft.base_month),
                         ('cash_flow', 'Car purchase', 1, 1, NOVEMBER))
        self.assertEqual(set(draft.payload), {'schema_version', 'calculation_version', 'inputs', 'snapshot',
                                              'adjustments', 'complete'})
        reserves = draft.payload['adjustments']['reserves']
        self.assertEqual([item['id'] for item in reserves][:2], [PLAN_RESERVE_PREFIX + '2026-11',
                                                                 PLAN_RESERVE_PREFIX + '2026-12'])
        self.assertEqual(draft.payload['inputs']['expenses-0-date'], ['2026-12-02'])
        self.assertNotIn('cutoff', draft.payload['inputs'])
        # The registry reads the new scenario without change.
        result = scenarios.REGISTRY['cash_flow'].calculate(self.s.user, scenarios.load(draft))
        self.assertEqual(result[0].available, D('200.00'))
        self.assertEqual(result[1].available, row(page, '2026-12').available - D('900.00'))
        self.assertFalse(CashCapture.objects.exists())

    def test_save_needs_a_name(self):
        page = self.client.get(MONTHS)
        response = self.client.post(MONTHS, posted(page, action='save', name='  '))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Name this scenario before saving.')
        self.assertFalse(ScenarioDraft.objects.exists())

    def test_a_changed_fingerprint_shows_the_review_and_saves_nothing(self):
        page = self.client.get(MONTHS)
        data = posted(page, action='save', name='Review me')
        self.s.expense('100.00', self.TODAY.replace(day=12), title='Late change')
        response = self.client.post(MONTHS, data)
        self.assertEqual(response.status_code, 409)
        self.assertTrue(response.context['review'])
        self.assertFalse(ScenarioDraft.objects.exists())
        # The form takes the new fingerprint and keeps the inputs, so a second Save stores the reviewed projection.
        self.assertEqual(response.context['fingerprint'], response.context['source_fingerprint'])
        self.assertNotEqual(response.context['fingerprint'], page.context['fingerprint'])
        self.assertContains(response, 'value="Review me"', status_code=409)
        again = self.client.post(MONTHS, posted(response, action='save'))
        self.assertEqual(again.status_code, 302)
        self.assertEqual(ScenarioDraft.objects.get().name, 'Review me')

    def test_a_goal_change_after_the_view_shows_the_review(self):
        # The fingerprint covers the baseline earmarks too, so Save never stores earmarks that the person did not see.
        page = self.client.get(MONTHS)
        self.assertEqual(row(page, '2026-11').earmarks, D('800.00'))
        FinancialGoal.objects.filter(pk=self.s.goal.pk).update(monthly_contribution=D('100.00'))
        response = self.client.post(MONTHS, posted(page, action='save', name='Goals changed'))
        self.assertEqual(response.status_code, 409)
        self.assertFalse(ScenarioDraft.objects.exists())
        self.assertEqual(row(response, '2026-11').earmarks, D('400.00'))
        again = self.client.post(MONTHS, posted(response, action='save'))
        self.assertEqual(again.status_code, 302)
        # 300.00 is already allocated; the earmark entry adds the new contribution of 100.00.
        reserves = {item['id']: item['amount'] for item in ScenarioDraft.objects.get().payload['adjustments']['reserves']}
        self.assertEqual(reserves[PLAN_RESERVE_PREFIX + '2026-11'], '100.00')

    def test_a_native_recalculate_takes_the_current_fingerprint(self):
        page = self.client.get(MONTHS)
        self.s.expense('100.00', self.TODAY.replace(day=12), title='Late change')
        recalculated = self.client.post(MONTHS, posted(page, action='calculate'))
        self.assertNotEqual(recalculated.context['fingerprint'], page.context['fingerprint'])
        saved = self.client.post(MONTHS, posted(recalculated, action='save', name='After Recalculate'))
        self.assertEqual(saved.status_code, 302)


class J6Tests(ClockMixin, TestCase):
    """J6: the cash-plan example of the project evolution review, then a per-account shortage."""

    TODAY = date(2026, 11, 10)

    def owner(self, *accounts):
        user = get_user_model().objects.create_user('j6-owner')
        bank = Bank.objects.create(user=user, name='Bank J6')
        created = [BankAccount.objects.create(user=user, bank=bank, name=name, currency='BRL',
                                              opening_balance=D(amount), opening_date=date(2026, 1, 1))
                   for name, amount in accounts]
        self.client.force_login(user)
        return user, created

    def test_what_ifs_give_closing_available_and_next_opening(self):
        self.owner(('Checking', '1000'))
        page = self.client.get(MONTHS)
        response = self.client.post(MONTHS, posted(page, months='2', **{
            'incomes-0-label': 'Net salary', 'incomes-0-amount': '2000', 'incomes-0-date': '2026-11-15',
            'target_2026_11': '1500',
            'expenses-0-label': 'Software', 'expenses-0-amount': '100', 'expenses-0-date': '2026-11-20',
            'reserves-0-label': 'Emergency', 'reserves-0-amount': '200', 'reserves-0-date': '2026-11-20'}))
        self.assertTrue(response.context['valid'], response.context['errors'])
        november, december = row(response, '2026-11'), row(response, '2026-12')
        self.assertEqual((november.closing, november.available), (D('1400.00'), D('1200.00')))
        self.assertEqual(december.opening, D('1400.00'))
        # The monthly amount has no dates: November has no daily check.
        self.assertFalse(november.daily_complete)
        self.assertContains(response, 'No daily check: undated amounts')

    def test_the_check_column_names_the_account_with_the_shortage(self):
        user, (checking, _savings) = self.owner(('Checking', '0'), ('Savings', '1000'))
        income = Category.objects.create(user=user, name='Pay', transaction_type='INCOME')
        spending = Category.objects.create(user=user, name='Spending')
        card = CreditCard.objects.create(user=user, account=checking, name='Card', closing_day=20, due_day=1)
        for title, amount, day, kind, values in (
            ('Transfer in', '500', date(2026, 11, 30), 'INCOME', {'bank_account': checking}),
            ('Salary', '3000', date(2026, 12, 5), 'INCOME', {'bank_account': checking}),
            ('Purchase', '900', date(2026, 11, 15), 'EXPENSE', {'payment_channel': 'CREDIT_CARD', 'credit_card': card}),
        ):
            Transaction.objects.create(user=user, title=title, amount=D(amount), date=day, transaction_type=kind,
                                       category=income if kind == 'INCOME' else spending,
                                       **{'payment_channel': 'ACCOUNT', **values})
        response = self.client.get(MONTHS)
        december = row(response, '2026-12')
        # The total of both accounts never goes below zero, but Checking does.
        self.assertIsNone(december.engine['first_shortage_date'])
        [shortage] = december.shortages
        self.assertEqual((shortage.label, shortage.first_shortage_date, shortage.first_shortage_amount),
                         ('Checking', date(2026, 12, 1), D('-400.00')))
        self.assertEqual(response.context['first_shortage'][:3], (date(2026, 12, 1), 'Checking', D('-400.00')))
        self.assertContains(response, 'Checking: below zero on')
        self.assertContains(response, 'Checking goes below zero on')

    def test_no_bank_account_shows_the_setup_step(self):
        user = get_user_model().objects.create_user('j6-empty')
        self.client.force_login(user)
        response = self.client.get(MONTHS)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'data-plan-setup')
        self.assertContains(response, reverse('banking:list'))

    def test_accounts_outside_planning_show_their_own_setup_step(self):
        self.owner(('Checking', '1000'))
        BankAccount.objects.update(planning_enabled=False)
        response = self.client.get(MONTHS)
        self.assertEqual(response.context['snapshot']['account_ids'], [])
        self.assertContains(response, 'data-plan-setup="planning"')
        self.assertContains(response, 'None of your bank accounts is in planning.')
        self.assertNotContains(response, 'Add a bank account to project real cash.')

    def test_the_baseline_equals_the_month_end_of_this_month(self):
        # Design 4.3, criterion 6, on the J6 accounts.
        user, (checking, _savings) = self.owner(('Checking', '0'), ('Savings', '1000'))
        income = Category.objects.create(user=user, name='Pay', transaction_type='INCOME')
        Transaction.objects.create(user=user, title='Transfer in', amount=D('500'), date=date(2026, 11, 30),
                                   transaction_type='INCOME', category=income, payment_channel='ACCOUNT',
                                   bank_account=checking)
        sync_user_ledger(user)
        read_ledger_state(user)
        reader = FinanceReader(user, base_currency='BRL')
        paths = reader.account_paths(self.TODAY, date(2026, 11, 30))
        month_end = paths.days[-1].available.amount - reader.plan_month().unreserved_contributions.amount
        self.assertEqual(row(self.client.get(MONTHS), '2026-11').available, month_end)
        self.assertEqual(month_end, D('1500.00'))


class DemoEqualityTests(ClockMixin, TestCase):
    """Design 4.3, criterion 6, on the demo profile."""

    TODAY = date(2026, 9, 28)

    def test_the_baseline_equals_the_month_end_of_this_month(self):
        user = seed_demo_profile(language='en', username='demo-equality', password='Isolated-demo-test-pass-29',
                                 as_of=self.TODAY)
        read_ledger_state(user)
        reader = FinanceReader(user)
        paths = reader.account_paths(self.TODAY, date(2026, 9, 30))
        month_end = paths.days[-1].available.amount - reader.plan_month().unreserved_contributions.amount
        self.client.force_login(user)
        response = self.client.get(MONTHS)
        self.assertEqual(response.context['rows'][0].key, '2026-09')
        self.assertEqual(response.context['rows'][0].available, month_end)


class PlanReservesTests(PlanSetMixin, TestCase):
    """``plan_reserves`` follows the future-month rule of ``queries.plan`` (D4-07, D-fix-1)."""

    def test_monthly_earmarks_end_at_the_remaining_amount(self):
        plans = self.reader().goals()
        reserves = plan_reserves(plans, NOVEMBER, 12, currency='BRL', cutoff=self.TODAY)
        # 5,700.00 remain: 500.00 each month, then 200.00 in the twelfth month.
        self.assertEqual(reserves.by_month['2026-11'], D('500.00'))
        self.assertEqual(reserves.by_month['2027-09'], D('500.00'))
        self.assertEqual(reserves.by_month['2027-10'], D('200.00'))
        self.assertEqual(sum(reserves.by_month.values()), D('5700.00'))
        self.assertEqual(reserves.entries[0]['date'], '2026-11-11')
        self.assertEqual(reserves.entries[1]['date'], '2026-12-01')

    def test_a_period_after_the_current_month_earmarks_the_earlier_months_too(self):
        plans = self.reader().goals()
        reserves = plan_reserves(plans, date(2026, 12, 1), 2, currency='BRL', cutoff=date(2026, 11, 30))
        # November's unreserved 500.00 is still to earmark, so December holds 1,000.00.
        self.assertEqual(reserves.by_month, {'2026-12': D('1000.00'), '2027-01': D('500.00')})

    def test_another_currency_needs_a_rate(self):
        plans = self.reader().goals()
        reserves = plan_reserves(plans, NOVEMBER, 2, currency='USD', cutoff=self.TODAY)
        self.assertEqual(reserves.entries, ())
        self.assertEqual(reserves.missing, ('BRL',))
        converted = plan_reserves(plans, NOVEMBER, 1, currency='USD', cutoff=self.TODAY,
                                  convert=lambda amount, currency: amount / 5)
        self.assertEqual(converted.by_month['2026-11'], D('100.00'))
