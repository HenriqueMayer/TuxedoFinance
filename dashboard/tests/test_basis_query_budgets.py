# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""SQL budgets and engine expansions of Home and Analytics on both bases (design 2.2, sections 4.1 and 5).

The fixture is the reporting benchmark (``queries.tests.fixtures.seed_benchmark``)
with a card due on the 5th of the next month, at 60 and at 240 sources. The
ledger is current. The counts are equal at both sizes: each collection loads
with a fixed number of queries, whatever the number of its rows.

Analytics, both bases (19 queries; the monthly part is the same):

- 3 for the request: the session, the user and the ledger state that
  ``read_ledger_state`` reads;
- 9 for the spending sources of the reader: accounts, debit cards, credit
  cards, categories, transactions, invoice credits, the base-currency
  preference, points purchases and reward IOF;
- 1 for the investment cash legs;
- 2 for the balances: the daily movement totals and the movement owner check;
- 2 for the projected balances: the payment owner check of manual invoices
  and the manual obligations;
- 1 for the split rows of the category rows;
- 1 for the date preference of the template context.

The reports part has no category rows, so it has 18. Home (32) has no
projected balance of its own and no category rows (16 of the queries above),
and adds the open invoices with their payments (2), the planning
availability (7) and the plan summary (7, package 4.4). The summary reads
the projected balances (2), the spending target (1), the goal allocations
and the goals (2; this fixture has no allocation to prefetch), the
effective limits (1) and the attention settings (1). The setup steps of the
page come from the accounts and categories of the reader, so they add no
query when both exist (before package 4.4, Home had 28 with 3 setup-step
queries).

Engine expansions: a reader expands each transaction at most once for each
reference month (``queries.occurrences.ReportSources``). Home reads two
reference months, so it calls ``schedule.expand`` once for each source. An
Analytics page with the default cursors expands each source once over the
reference months of all islands, and again with the split rows when it has
an amount in the category month: at most two calls for each source.
"""
from unittest import mock

from django.contrib.auth import get_user_model
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from queries.tests.fixtures import ClockMixin, MATRIX_TODAY, seed_benchmark
from transactions import schedule
from transactions.tests.queries import writes


MONTHLY = {'HTTP_HX_REQUEST': 'true', 'HTTP_HX_TARGET': 'finance-monthly-analysis'}
REPORTS = {'HTTP_HX_REQUEST': 'true', 'HTTP_HX_TARGET': 'reports-charts'}
# Each page, its query and headers, and its SQL budget.
PAGES = {
    'home': ('dashboard:index', {}, {}, 31),
    'analytics': ('analytics:index', {}, {}, 19),
    'analytics statement': ('analytics:index', {'basis': 'statement'}, {}, 19),
    'monthly part': ('analytics:index', {}, MONTHLY, 19),
    'monthly part statement': ('analytics:index', {'basis': 'statement'}, MONTHLY, 19),
    'reports part': ('analytics:index', {}, REPORTS, 18),
    'reports part statement': ('analytics:index', {'basis': 'statement'}, REPORTS, 18),
}
SOURCES = 60


class BasisQueryBudgetTests(ClockMixin, TestCase):
    TODAY = MATRIX_TODAY

    @classmethod
    def setUpTestData(cls):
        users = get_user_model().objects
        cls.small = users.create_user('budget-basis-60')
        seed_benchmark(cls.small, SOURCES, cls.TODAY, due_day=5)
        cls.large = users.create_user('budget-basis-240')
        seed_benchmark(cls.large, 4 * SOURCES, cls.TODAY, due_day=5)

    def get(self, name):
        route, query, headers, _budget = PAGES[name]
        return self.client.get(reverse(route), query, **headers)

    def test_each_page_has_a_fixed_query_budget(self):
        for user in (self.small, self.large):
            self.client.force_login(user)
            for name, (_route, _query, _headers, budget) in PAGES.items():
                with self.subTest(user=user.username, page=name):
                    with CaptureQueriesContext(connection) as captured:
                        self.assertEqual(self.get(name).status_code, 200)
                    self.assertEqual(len(captured), budget)
                    self.assertEqual(writes(captured), [])

    def test_engine_expansions(self):
        self.client.force_login(self.small)
        for name, limit in (('home', 1), ('analytics', 2), ('analytics statement', 2)):
            with self.subTest(page=name):
                with mock.patch('queries.occurrences.schedule.expand', wraps=schedule.expand) as expand:
                    self.assertEqual(self.get(name).status_code, 200)
                self.assertGreaterEqual(expand.call_count, SOURCES)
                self.assertLessEqual(expand.call_count, limit * SOURCES)
