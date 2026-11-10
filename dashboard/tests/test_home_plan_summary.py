# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Plan summary of Home (package 4.4, decision D4-18) on data set S (today 2026-11-10).

SQL budget of Home on S without limits (``HOME_QUERIES``): 33 statements.
Before package 4.4, Home on S had 28. The summary adds 8 reads with the page
reader: the payment owner check and the manual obligations of the projected
balances (2), the spending target (1), the goal allocations, the goals and
their allocations (3), the effective limits (1) and the attention settings
(1). The summary reads no notice state, because Home shows no notice. The
setup steps now come from the accounts and categories that the reader
already holds, so Home drops their 3 existence queries. Thus Home grows by
5 statements; the acceptance budget is 6. When open items exist, the
decisions of their keys add 1 more statement.
"""
from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from unittest import mock

from django.contrib.auth import get_user_model
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from banking.models import Bank, BankAccount
from categories.models import Category
from planning.attention import BUDGET_OVERSPEND
from planning.models import CategoryBudget, SignalDecision, SignalSettings
from planning.tests.plan_fixtures import NOVEMBER, PlanSetMixin, record_counts
from transactions.tests.queries import writes

D = Decimal
HOME_QUERIES = 32
# Home on S at 26979e1 with package 4.1, before the summary and the setup-step reuse.
HOME_QUERIES_BEFORE = 28
# The reads of the summary alone (see the module docstring).
# Home no longer loads the month performance, so the summary pays for records it used to share.
SUMMARY_QUERIES = 13


class HomePlanSummaryTests(PlanSetMixin, TestCase):
    def setUp(self):
        self.client.force_login(self.s.user)

    def home(self):
        before = record_counts()
        with CaptureQueriesContext(connection) as queries:
            response = self.client.get(reverse('dashboard:index'))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(writes(queries), [])
        self.assertEqual(record_counts(), before)
        return response

    def test_left_to_spend_of_data_set_s(self):
        response = self.home()
        summary = response.context['plan_summary']
        # J1: 200.00, limited by cash, at the lowest point on 20 Nov.
        self.assertEqual((summary.plan.left_to_spend.amount, summary.plan.limited_by), (D('200.00'), 'cash'))
        self.assertEqual(summary.plan.lowest_point, date(2026, 11, 20))
        self.assertEqual((summary.open_count, summary.items, summary.attention.notices), (0, (), ()))
        # The number format follows the owner's preference (a decimal comma by default).
        self.assertRegex(response.content.decode(), r'plan-summary-amount tabular-nums">BRL 200[.,]00<')
        self.assertContains(response, 'Limited by cash on')
        self.assertContains(response, 'Projection')
        # One statement without open items: no zero count and no second sentence.
        self.assertContains(response, '<h3 class="field-label">No item needs attention</h3>', html=True)
        self.assertNotContains(response, '0 items need attention')
        self.assertNotContains(response, 'No open item.')
        self.assertContains(response, f'href="{reverse("planning:index")}" class="quiet-action shrink-0"')
        self.assertContains(response, 'aria-label="Open Plan for this month"')

    def test_the_card_replaces_the_availability_panel(self):
        html = self.home().content.decode()
        self.assertIn('data-plan-summary', html)
        self.assertNotIn('id="planning-availability"', html)
        self.assertNotIn(reverse('sandbox:index'), html)

    def test_the_first_three_open_items_and_their_count(self):
        for category, amount in ((self.s.restaurants, '600'), (self.s.groceries, '800'), (self.s.other, '200'),
                                 (self.s.housing, '1000')):
            CategoryBudget.objects.create(user=self.s.user, category=category, month=NOVEMBER, amount=D(amount))
        response = self.home()
        summary = response.context['plan_summary']
        self.assertEqual(summary.open_count, 4)
        self.assertEqual([item.kind for item in summary.items], [BUDGET_OVERSPEND] * 3)
        self.assertContains(response, '4 items need attention')
        self.assertContains(response, 'See all in the Plan')
        # A decided item leaves the count; the summary never shows the one-time notice.
        SignalDecision.objects.create(user=self.s.user, key=summary.items[0].key, action='ACK')
        response = self.home()
        summary = response.context['plan_summary']
        self.assertEqual((summary.open_count, len(summary.items), summary.attention.notices), (3, 3, ()))
        # The card shows all three open items, so it has no "See all" link.
        self.assertContains(response, '3 items need attention')
        self.assertNotContains(response, 'See all in the Plan')

    def test_disabled_kinds_are_not_counted(self):
        CategoryBudget.objects.create(user=self.s.user, category=self.s.restaurants, month=NOVEMBER, amount=D('600'))
        SignalSettings.objects.create(user=self.s.user, budgetoverspend_enabled=False)
        self.assertEqual(self.home().context['plan_summary'].open_count, 0)

    def test_home_sql_grows_by_at_most_six_statements_without_limits(self):
        # HOME_QUERIES_BEFORE is the historical count; this exact count is the guard of the budget.
        self.home()
        with self.assertNumQueries(HOME_QUERIES):
            self.client.get(reverse('dashboard:index'))

    def test_the_summary_alone_reads_at_most_thirteen_statements(self):
        # Measured in this run: Home with the summary minus Home with a summary that reads nothing.
        self.home()
        with CaptureQueriesContext(connection) as with_summary:
            self.client.get(reverse('dashboard:index'))
        empty = SimpleNamespace(has_bank_account=False, plan=None, open_count=0, items=())
        with mock.patch('dashboard.views.attention.home_summary', return_value=empty), \
                CaptureQueriesContext(connection) as without_summary:
            self.client.get(reverse('dashboard:index'))
        cost = len(with_summary.captured_queries) - len(without_summary.captured_queries)
        self.assertEqual(len(with_summary.captured_queries), HOME_QUERIES)
        self.assertLessEqual(cost, SUMMARY_QUERIES)
        # The other Home reads must not grow: only the summary pays for the card.
        self.assertLessEqual(len(without_summary.captured_queries), HOME_QUERIES_BEFORE)

    def test_the_summary_reads_no_category_breakdown_without_limits(self):
        with CaptureQueriesContext(connection) as queries:
            self.client.get(reverse('dashboard:index'))
        self.assertFalse(any('transactions_transactionsplit' in query['sql'] for query in queries.captured_queries))

    def test_the_summary_uses_the_page_reader(self):
        from planning import attention
        readers = []
        real = attention.home_summary

        def summary(user, reader):
            readers.append(reader)
            return real(user, reader)

        with mock.patch.object(attention, 'home_summary', summary), \
                mock.patch('dashboard.views.FinanceReader', wraps=__import__(
                    'queries.reader', fromlist=['FinanceReader']).FinanceReader) as created:
            self.home()
        self.assertEqual(created.call_count, 1)
        self.assertEqual(len(readers), 1)

    def test_another_month_on_home_keeps_the_current_month_summary(self):
        response = self.client.get(reverse('dashboard:index'), {'month': '2026-12'})
        self.assertEqual(response.context['plan_summary'].plan.month, NOVEMBER)


class HomeSetupTests(PlanSetMixin, TestCase):
    def test_without_a_bank_account_the_card_shows_one_step(self):
        user = get_user_model().objects.create_user('home-summary-empty')
        Bank.objects.create(user=user, name='Only a bank')
        self.client.force_login(user)
        with CaptureQueriesContext(connection) as queries:
            response = self.client.get(reverse('dashboard:index'))
        self.assertEqual(writes(queries), [])
        self.assertFalse(response.context['plan_summary'].has_bank_account)
        self.assertContains(response, 'Add a bank account to see the money left to spend this month.')
        labels = [str(step['label']) for step in response.context['setup_steps']]
        self.assertIn('Add a bank account', labels)
        self.assertNotIn('Add a bank', labels)

    def test_setup_steps_come_from_the_reader_when_records_exist(self):
        self.client.force_login(self.s.user)
        self.assertEqual(self.client.get(reverse('dashboard:index')).context['setup_steps'], [])
        user = get_user_model().objects.create_user('home-summary-no-category')
        bank = Bank.objects.create(user=user, name='Bank')
        BankAccount.objects.create(user=user, bank=bank, name='Cash', currency='BRL', opening_balance=D('0'))
        Category.objects.filter(user=user).delete()
        self.client.force_login(user)
        labels = [str(step['label']) for step in self.client.get(reverse('dashboard:index')).context['setup_steps']]
        self.assertEqual(labels, ['Add a category'])
