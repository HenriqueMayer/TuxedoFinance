# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The stateless calculators of the Plan area (package 4.3b, D4-11, D4-12).

The clock is fixed on 2026-11-10. The salary calculator gives the CLT net
of an ordinary month minus custom deductions, and its "Use this amount" link
fills a Next months what-if income. The yield calculator takes its inputs
from a goal with ``?goal=``. Neither writes or offers Save.
"""
from decimal import Decimal

from django.test import TestCase
from django.urls import reverse

from planning.tests.plan_fixtures import PlanSetMixin, build_plan_set, record_counts
from queries.tests.fixtures import read_only
from sandbox.models import ScenarioDraft
from sandbox.services import CltScenario, calculate_clt


D = Decimal
SALARY = reverse('planning:salary')
YIELD = reverse('planning:yield')


class SalaryCalculatorTests(PlanSetMixin, TestCase):
    def setUp(self):
        self.client.force_login(self.s.user)

    def test_get_writes_nothing_and_has_no_save(self):
        before = record_counts()
        with read_only():
            response = self.client.get(SALARY)
            head = self.client.head(SALARY)
        self.assertEqual((response.status_code, head.status_code), (200, 200))
        self.assertEqual(record_counts(), before)
        self.assertIsNone(response.context['result'])
        self.assertNotContains(response, 'value="save"')
        self.assertNotContains(response, 'Expense forecast')

    def test_net_after_payroll_and_custom_deductions(self):
        before = record_counts()
        with read_only():
            response = self.client.post(SALARY, {
                'action': 'calculate', 'gross_salary': '8000.00', 'clt_dependents': '0',
                'variable_label': ['Union fee', 'Gym'], 'variable_type': ['percent', 'currency'],
                'variable_value': ['1', '100']})
        self.assertEqual(record_counts(), before)
        result = response.context['result']
        payroll = calculate_clt(CltScenario(D('8000.00'))).ordinary
        self.assertEqual(result['payroll'].net, payroll.net)
        self.assertEqual(result['custom_total'], D('180.00'))
        self.assertEqual(result['net'], payroll.net - D('180.00'))
        link = f"{reverse('planning:months')}?income_amount={result['net']}&amp;income_date=2026-12-01#whatif"
        self.assertContains(response, link)
        self.assertFalse(ScenarioDraft.objects.exists())

    def test_the_link_fills_only_the_what_if_income(self):
        response = self.client.post(SALARY, {'action': 'calculate', 'gross_salary': '8000.00'})
        net = response.context['result']['net']
        months = self.client.get(reverse('planning:months'), {'income_amount': str(net), 'income_date': '2026-12-01'})
        self.assertEqual(months.context['form'].data['incomes-0-amount'], str(net))
        self.assertFalse(ScenarioDraft.objects.exists())

    def test_rows_and_errors_work_without_javascript(self):
        added = self.client.post(SALARY, {'action': 'add_variable', 'gross_salary': '',
                                          'variable_label': ['A'], 'variable_type': ['currency'], 'variable_value': ['1']})
        self.assertEqual(len(added.context['variable_rows']), 2)
        self.assertIsNone(added.context['result'])
        removed = self.client.post(SALARY, {'action': 'remove_variable_0', 'gross_salary': '',
                                            'variable_label': ['A', 'B'], 'variable_type': ['currency', 'currency'],
                                            'variable_value': ['1', '2']})
        self.assertEqual([row['label'] for row in removed.context['variable_rows']], ['B'])
        invalid = self.client.post(SALARY, {'action': 'calculate', 'gross_salary': ''})
        self.assertIsNone(invalid.context['result'])
        self.assertContains(invalid, 'Enter the gross monthly salary.')
        # A negative salary shows only its range error, not also "enter a salary".
        negative = self.client.post(SALARY, {'action': 'calculate', 'gross_salary': '-1'})
        self.assertIsNone(negative.context['result'])
        self.assertEqual(negative.context['form'].errors['gross_salary'],
                         ['Ensure this value is greater than or equal to 0.01.'])
        self.assertNotContains(negative, 'Enter the gross monthly salary.')

    def test_enter_calculates_and_the_result_is_an_unsaved_preview(self):
        # Implicit submission (Enter in a field) uses the first submit button
        # of the form. It must be Calculate, not "Add deduction".
        empty = self.client.get(SALARY).content.decode()
        form = empty[empty.index(f'action="{SALARY}"'):]
        first = form[form.index('type="submit"'):form.index('>', form.index('type="submit"'))]
        self.assertIn('name="action" value="calculate"', first)
        self.assertNotIn('data-unsaved-preview', empty)
        # A visible result asks before departure (AGENTS.md, navigation and departure).
        result = self.client.post(SALARY, {'action': 'calculate', 'gross_salary': '8000.00'})
        self.assertContains(result, 'data-salary-result data-unsaved-preview')
        # The tax brackets help names the action that exists on this page.
        self.assertContains(result, 'use Calculate again')
        self.assertNotContains(result, 'Consult INSS and IRRF brackets')


class YieldCalculatorTests(PlanSetMixin, TestCase):
    def setUp(self):
        self.client.force_login(self.s.user)

    def test_a_goal_fills_the_inputs(self):
        before = record_counts()
        with read_only():
            response = self.client.get(YIELD, {'goal': str(self.s.goal.pk)})
        self.assertEqual(record_counts(), before)
        initial = response.context['form'].initial
        self.assertEqual((initial['currency'], initial['initial_balance'], initial['contribution'], initial['months']),
                         ('BRL', '300.00', '500.00', 12))
        self.assertEqual(response.context['goal_plan'].goal_id, self.s.goal.pk)
        self.assertContains(response, 'Emergency fund')
        self.assertNotContains(response, 'value="save"')

    def test_a_foreign_or_invalid_goal_is_not_read(self):
        other = build_plan_set('plan-yield-other')
        self.assertEqual(self.client.get(YIELD, {'goal': str(other.goal.pk)}).status_code, 404)
        response = self.client.get(YIELD, {'goal': '1' * 30})
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.context['goal_plan'])

    def test_post_calculates_and_the_preview_returns_the_result_only(self):
        data = {'action': 'calculate', 'currency': 'BRL', 'start_month': '2026-11', 'months': '12',
                'initial_balance': '1000', 'rate': '1', 'rate_period': 'monthly', 'contribution': '100',
                'withdrawal': '0'}
        response = self.client.post(YIELD, data)
        self.assertIsNotNone(response.context['result'])
        self.assertContains(response, 'Ending balance')
        partial = self.client.post(YIELD, {**data, 'response_mode': 'result'})
        self.assertTemplateUsed(partial, 'planning/calculators/_simulation_result.html')
        self.assertNotContains(partial, '<html')
        self.assertFalse(ScenarioDraft.objects.exists())
