# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""CLT rules used by the CLT row of the Sheet tab, and the saved salary inputs.

The cases cover the CLT bands, the adjusted IRRF base and the bracket
boundaries. The salary calculator page was removed; its forms remain for the
read-only archive of saved salary calculations.
"""
from decimal import Decimal

from django.test import SimpleTestCase

from sandbox.forms import SalarySandboxForm, YieldSimulationForm
from sandbox.services import CltScenario, calculate_clt, payroll_brackets
from sandbox.tax_rules import get_tax_rules


D = Decimal


class SalaryRuleTests(SimpleTestCase):
    def test_the_net_applies_the_clt_bands(self):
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
                payroll = calculate_clt(CltScenario(D(gross))).ordinary
                self.assertEqual((payroll.inss, payroll.irrf, payroll.net), (D(inss), D(irrf), D(net)))

    def test_the_brackets_follow_the_inputs_and_the_adjusted_irrf_base(self):
        rules = get_tax_rules()
        payroll = calculate_clt(CltScenario(
            D('6000'), dependents=2, pension=D('500'), vt_enabled=True, vt_cost=D('100'),
            food_employee=D('50'), health_employee=D('100'), other_deductions=D('25')), rules).ordinary
        bands = payroll_brackets(payroll, rules)
        self.assertEqual(payroll.irrf_base, D('4479.31'))
        self.assertEqual(payroll.deductions, D('775'))
        self.assertEqual(payroll.net, D('4430.89'))
        self.assertEqual([r['rate'] for r in bands['inss'] if r['selected']], [D('14')])
        self.assertEqual([r['rate'] for r in bands['irrf'] if r['selected']], [D('22.5')])
        self.assertEqual(bands['reduction_band'], 'partial')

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

    def test_forms_accept_percentages_and_keep_invalid_month_text(self):
        form = SalarySandboxForm(data={'gross_salary': '5000', 'variable_label': ['Tax'],
                                       'variable_type': ['percent'], 'variable_value': ['10']})
        self.assertTrue(form.is_valid(), form.errors)
        for form_class, name in ((SalarySandboxForm, 'planning_month'), (YieldSimulationForm, 'start_month')):
            with self.subTest(name=name):
                form = form_class(data={name: 'invalid-month'})
                self.assertIn('invalid-month', str(form[name]))
                self.assertIn('type="text"', str(form[name]))
