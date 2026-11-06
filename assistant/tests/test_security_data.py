# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Security regressions of package 5.5: data minimization and record text.

Threat-model rows "Records: more data than necessary sent" and "Records: data
sent out through prompt injection". All names and amounts are synthetic.
"""
from datetime import date
from decimal import Decimal
import json

from django.test import TestCase

from assistant import gate, tools
from assistant.models import AssistantSettings
from assistant.tests.support_runner import build_finance_owner
from assistant.tests.test_tools import CALLS
from banking.models import CardInvoice
from planning.models import FinancialGoal
from queries.tests.fixtures import ClockMixin

MARKER = 'QAINJ'


def _strings(value, path=()):
    """Yield ``(path, text)`` for every string leaf of a JSON value."""
    if isinstance(value, dict):
        for key, item in value.items():
            yield from _strings(item, (*path, key))
    elif isinstance(value, list):
        for item in value:
            yield from _strings(item, (*path, '[]'))
    elif isinstance(value, str):
        yield path, value


def _calls(owner):
    calls = dict(CALLS)
    calls['get_transaction'] = {'transaction_id': owner.noted.pk, 'include_notes': True}
    return calls


class DataTestCase(ClockMixin, TestCase):
    TODAY = date(2026, 11, 5)

    @classmethod
    def setUpTestData(cls):
        cls.s = build_finance_owner('qa-data', marker=MARKER)
        user = cls.s.user
        # A planned contribution and an overdue invoice give the plan and the
        # overview record text of goals and cards.
        FinancialGoal.objects.filter(pk=cls.s.goal.pk).update(monthly_contribution=Decimal('100.00'))
        CardInvoice.objects.filter(user=user).update(status=CardInvoice.Status.OVERDUE)

    def outputs(self, settings):
        found = {}
        for tool in tools.enabled_tools(settings):
            outcome = tools.dispatch(self.s.user, settings, tool.name, json.dumps(_calls(self.s)[tool.name]))
            found[tool.name] = outcome
        return found


class RecordTextTests(DataTestCase):
    """Text that a user typed reaches the model only inside a record_text field."""

    def test_every_user_typed_name_is_inside_record_text(self):
        settings = AssistantSettings(user=self.s.user, include_notes=True)
        bare = []
        for name, outcome in self.outputs(settings).items():
            self.assertEqual(outcome.status, 'ok', (name, outcome.content))
            for path, text in _strings(json.loads(outcome.content)):
                if MARKER in text and path[-1] != 'record_text':
                    bare.append((name, '.'.join(path)))
        self.assertEqual(bare, [])


class ExcludedAreaTests(DataTestCase):
    """An excluded area removes its tools, and no other tool sends its records."""

    MARKS = {
        'investments': f'{MARKER}qa-data fund',
        'transactions': f'{MARKER}qa-data groceries',
    }

    def test_an_excluded_area_sends_none_of_its_names(self):
        for area, mark in self.MARKS.items():
            settings = AssistantSettings(user=self.s.user, excluded_areas=[area])
            with self.subTest(area=area):
                for name, outcome in self.outputs(settings).items():
                    self.assertNotIn(mark, outcome.content, name)

    # S-5: get_overview and simulate_month read plan_month and kept their tools
    # when the user excluded the monthly plan; get_overview and get_month_plan
    # reported invoices when the user excluded card invoices; get_month_plan
    # sent goal names and contributions when the user excluded goals.
    def test_excluding_the_plan_or_invoices_removes_their_figures(self):
        plan_fields = ('spending_target', 'left_to_spend', 'plan_remainder', 'category_limits_over_or_at_risk')
        settings = AssistantSettings(user=self.s.user, excluded_areas=['plan'])
        leaks = [(name, field) for name, outcome in self.outputs(settings).items()
                 for field in plan_fields if f'"{field}"' in outcome.content]
        settings = AssistantSettings(user=self.s.user, excluded_areas=['invoices'])
        leaks += [(name, 'invoices') for name, outcome in self.outputs(settings).items()
                  if '"overdue_invoices"' in outcome.content or '"next_invoices"' in outcome.content]
        settings = AssistantSettings(user=self.s.user, excluded_areas=['goals'])
        leaks += [(name, 'goal names') for name, outcome in self.outputs(settings).items()
                  if f'{MARKER}qa-data trip' in outcome.content]
        self.assertEqual(leaks, [])

    def test_excluding_accounts_or_investments_removes_their_fields(self):
        account_name = self.s.owner.account.name
        settings = AssistantSettings(user=self.s.user, excluded_areas=['accounts'])
        outputs = self.outputs(settings)
        leaks = [(name, 'account name') for name, outcome in outputs.items() if account_name in outcome.content]
        leaks += [(name, field) for name, outcome in outputs.items()
                  for field in ('available_now', 'cash_remainder', 'left_to_spend', 'reserved_total')
                  if f'"{field}"' in outcome.content]
        settings = AssistantSettings(user=self.s.user, excluded_areas=['investments'])
        leaks += [(name, 'redeemable_pots') for name, outcome in self.outputs(settings).items()
                  if '"redeemable_pots"' in outcome.content]
        self.assertEqual(leaks, [])
        # Without the exclusion, the same fields are present.
        everything = self.outputs(AssistantSettings(user=self.s.user))
        self.assertIn(account_name, everything['search_transactions'].content)
        self.assertIn('"redeemable_pots"', everything['get_month_plan'].content)

    def test_a_partial_exclusion_keeps_the_tool_and_names_the_omitted_area(self):
        settings = AssistantSettings(user=self.s.user, excluded_areas=['plan', 'invoices'])
        outputs = self.outputs(settings)
        self.assertIn('get_overview', outputs)
        self.assertIn('simulate_month', outputs)
        overview = json.loads(outputs['get_overview'].content)['data']
        self.assertEqual(overview['omitted_for_excluded_areas'], ['invoices', 'plan'])
        self.assertIn('month_spending_payment_basis', overview)
        self.assertNotIn('get_month_plan', outputs)

    def test_notes_and_open_finance_never_leave_without_the_setting(self):
        settings = AssistantSettings(user=self.s.user, include_notes=False)
        for name, outcome in self.outputs(settings).items():
            self.assertNotIn('private note', outcome.content, name)
        # Open Finance pilot observations are never read: no assistant module imports them.
        from pathlib import Path

        package = Path(tools.__file__).parent
        for module in [*package.glob('*.py'), *package.glob('providers/*.py'), *package.glob('views/*.py')]:
            imports = [line for line in module.read_text(encoding='utf-8').splitlines()
                       if line.startswith(('import ', 'from '))]
            self.assertFalse([line for line in imports if 'ingestion' in line], module.name)

    def test_every_area_of_the_gate_has_a_tool_and_every_tool_names_known_areas(self):
        named = {area for tool in tools.TOOLS for area in tool.areas}
        partial = {area for tool in tools.TOOLS for area in tool.partial_areas}
        self.assertLessEqual(named | partial, set(gate.DATA_AREAS))
        for tool in tools.TOOLS:
            self.assertFalse(set(tool.areas) & set(tool.partial_areas), tool.name)
        self.assertEqual(set(gate.DATA_AREAS) - named, set())
