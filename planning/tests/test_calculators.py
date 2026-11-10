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
YIELD = reverse('planning:yield')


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
