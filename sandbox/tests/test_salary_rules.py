# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""CLT rules and salary inputs through the salary calculator (``planning:salary``).

Package 4.5 removed the old salary workspace of ``/sandbox/``. These cases
come from its tests (``sandbox/tests/test_workspace.py``): the CLT bands,
the adjusted IRRF base, the bracket boundaries and the percentage
deductions. The expense forecast, month arrows and saved drafts of that
workspace were removed (decisions D4-11 and D4-12), so their cases were
removed too.
"""
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils.translation import override

from sandbox.forms import SalarySandboxForm, YieldSimulationForm
from sandbox.models import ScenarioDraft
from sandbox.services import CltScenario, calculate_clt, payroll_brackets
from sandbox.tax_rules import get_tax_rules


D = Decimal
SALARY = reverse('planning:salary')


class SalaryRuleTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user('salary-rules', password='test')
        self.client.force_login(self.user)

    def test_the_net_applies_the_clt_bands_before_a_percentage_of_gross(self):
        for gross, inss, irrf, net in [
            ('1621', '121.58', '0.00', '1499.42'),
            ('2902.84', '236.94', '0.00', '2665.90'),
            ('4354.27', '411.11', '0.00', '3943.16'),
            ('5000', '501.51', '0.00', '4498.49'),
            ('6000', '641.51', '385.10', '4973.39'),
            ('8000', '921.51', '1037.85', '6040.64'),
            ('10000', '988.09', '1569.55', '7442.36'),
        ]:
            with self.subTest(gross=gross):
                response = self.client.post(SALARY, {
                    'gross_salary': gross, 'variable_label': ['Reserve'], 'variable_type': ['percent'],
                    'variable_value': ['10'],
                })
                result = response.context['result']
                self.assertEqual((result['payroll'].inss, result['payroll'].irrf, result['payroll'].net),
                                 (D(inss), D(irrf), D(net)))
                self.assertEqual(result['custom_total'], (D(gross) / 10).quantize(D('.01')))
                self.assertEqual(result['net'], D(net) - result['custom_total'])
                self.assertContains(response, 'Net in an ordinary month')
        self.assertFalse(ScenarioDraft.objects.exists())

    def test_the_brackets_follow_the_inputs_and_the_adjusted_irrf_base(self):
        data = {'action': 'calculate', 'gross_salary': '6000', 'tax_bands_open': '1', 'clt_settings_open': '1',
                'clt_dependents': '2', 'clt_pension': '500', 'clt_transport': '100',
                'clt_food': '50', 'clt_health': '100', 'clt_other': '25'}
        response = self.client.post(SALARY, data)
        result = response.context['result']
        self.assertTrue(response.context['tax_bands_open'])
        self.assertTrue(response.context['clt_settings_open'])
        self.assertEqual(result['payroll'].irrf_base, D('4479.31'))
        self.assertEqual(result['payroll'].deductions, D('775'))
        self.assertEqual(result['payroll'].net, D('4430.89'))
        self.assertEqual([r['rate'] for r in result['tax_bands']['inss'] if r['selected']], [D('14')])
        self.assertEqual([r['rate'] for r in result['tax_bands']['irrf'] if r['selected']], [D('22.5')])
        self.assertEqual(result['tax_bands']['reduction_band'], 'partial')
        self.assertContains(response, 'aria-current="true"', count=3)
        for name, value in [('clt_dependents', '-1'), ('clt_dependents', '1.5'),
                            ('clt_health', 'NaN'), ('clt_pension', '-1')]:
            with self.subTest(name=name, value=value):
                invalid = self.client.post(SALARY, {**data, 'clt_settings_open': '0', name: value})
                self.assertIsNone(invalid.context['result'])
                self.assertTrue(invalid.context['clt_settings_open'])
                self.assertEqual(invalid.context['form'][name].value(), value)
        self.assertFalse(ScenarioDraft.objects.exists())

    def test_bracket_boundaries_the_ceiling_and_the_reduction(self):
        rules = get_tax_rules()
        for gross, rate, reduction in [('1621', '7.5', 'zero'), ('1621.01', '9', 'zero'),
                                       ('5000', '14', 'zero'), ('5000.01', '14', 'partial'),
                                       ('7350', '14', 'partial'), ('7350.01', '14', 'none'),
                                       ('10000', '14', 'none')]:
            with self.subTest(gross=gross):
                brackets = payroll_brackets(calculate_clt(CltScenario(D(gross))).ordinary, rules)
                self.assertEqual([r['rate'] for r in brackets['inss'] if r['selected']], [D(rate)])
                self.assertEqual(brackets['reduction_band'], reduction)
                self.assertEqual(brackets['above_ceiling'], D(gross) > D('8475.55'))

    def test_percentage_deductions_round_to_the_cent(self):
        response = self.client.post(SALARY, {
            'gross_salary': '1234.56', 'variable_label': ['Rent', 'Savings'],
            'variable_type': ['currency', 'percent'], 'variable_value': ['100', '12.5'],
        })
        result = response.context['result']
        self.assertEqual(result['custom_total'], D('254.32'))
        self.assertEqual(result['net'], result['payroll'].net - D('254.32'))
        self.assertEqual(response.context['variable_rows'][1]['value_type'], 'percent')

    def test_percentage_deductions_out_of_range_keep_the_input(self):
        for value in ('101', '-1', 'NaN', '1.001'):
            with self.subTest(value=value):
                response = self.client.post(SALARY, {
                    'gross_salary': '5000', 'variable_label': ['Tax'], 'variable_type': ['percent'],
                    'variable_value': [value],
                })
                self.assertIsNone(response.context['result'])
                self.assertEqual(response.context['variable_rows'][0]['value'], value)
                self.assertContains(response, '0–100')

    def test_forms_accept_percentages_and_keep_invalid_month_text(self):
        form = SalarySandboxForm(data={'gross_salary': '5000', 'variable_label': ['Tax'],
                                       'variable_type': ['percent'], 'variable_value': ['10']})
        self.assertTrue(form.is_valid(), form.errors)
        for form_class, name in ((SalarySandboxForm, 'planning_month'), (YieldSimulationForm, 'start_month')):
            with self.subTest(name=name):
                form = form_class(data={name: 'invalid-month'})
                self.assertIn('invalid-month', str(form[name]))
                self.assertIn('type="text"', str(form[name]))

    def test_the_result_uses_the_pt_br_catalog(self):
        self.client.cookies['django_language'] = 'pt-br'
        with override('pt-br'):
            response = self.client.post(SALARY, {'gross_salary': '6000', 'tax_bands_open': '1'})
        self.assertContains(response, 'Líquido em um mês comum')
        self.assertContains(response, '4.973,39')
        self.assertContains(response, 'Sua faixa', count=3)
        self.assertContains(response, 'Redução parcial do imposto de renda.')

    def test_invalid_deduction_rows_stay_visible(self):
        for value in ('NaN', 'Infinity', '-2', 'abc', '1.001'):
            with self.subTest(value=value):
                response = self.client.post(SALARY, {
                    'gross_salary': '5000', 'variable_label': ['Expense'],
                    'variable_type': ['currency'], 'variable_value': [value],
                })
                self.assertEqual(response.status_code, 200)
                self.assertIsNone(response.context['result'])
                self.assertContains(response, 'Row 1: enter a description')
                self.assertContains(response, f'value="{value}"')

    def test_the_calculation_is_always_in_brl(self):
        from accounts.models import UserPreference
        UserPreference.objects.update_or_create(user=self.user, defaults={'base_currency': 'USD'})
        response = self.client.post(SALARY, {'gross_salary': '5000'})
        self.assertEqual(response.context['CURRENCY_SYMBOL'], 'R$')
        self.assertContains(response, 'R$ 5.000,00')
