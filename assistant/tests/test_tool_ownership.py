# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Foreign ids for each tool: another user's records are refused or absent, never shown."""
from datetime import date
import json

from django.test import TestCase

from assistant import tools
from assistant.models import AssistantSettings
from assistant.tests.support_runner import build_finance_owner
from assistant.tests.test_tools import CALLS
from queries.tests.fixtures import ClockMixin

MARKER = 'intruder-'


class ForeignIdTests(ClockMixin, TestCase):
    TODAY = date(2026, 11, 5)

    @classmethod
    def setUpTestData(cls):
        cls.s = build_finance_owner('owner')
        cls.other = build_finance_owner('other', marker=MARKER)
        cls.settings = AssistantSettings(user=cls.s.user, include_notes=True)

    def call(self, name, arguments):
        outcome = tools.dispatch(self.s.user, self.settings, name, json.dumps(arguments))
        self.assertNotIn(MARKER, outcome.content)
        return outcome

    def assert_not_found(self, name, arguments):
        outcome = self.call(name, arguments)
        self.assertEqual((outcome.status, outcome.error_code), ('refused', 'not_found'), outcome.content)
        self.assertEqual(outcome.row_count, 0)

    def test_another_users_transaction_is_not_found(self):
        self.assert_not_found('get_transaction', {'transaction_id': self.other.noted.pk, 'include_notes': True})

    def test_search_filters_with_another_users_ids_are_refused(self):
        other = self.other.owner
        for name, value in (('category_id', other.expense.pk), ('account_id', other.account.pk),
                            ('credit_card_id', other.credit_card.pk), ('debit_card_id', other.debit_card.pk)):
            with self.subTest(filter=name):
                self.assert_not_found('search_transactions', {**CALLS['search_transactions'], name: value})

    def test_another_users_card_has_no_invoices(self):
        self.assert_not_found('list_invoices', {'card_id': self.other.owner.credit_card.pk, 'months': None})

    def test_a_simulation_cannot_reduce_another_users_category(self):
        changes = [{'kind': 'category_reduction', 'amount': '10.00', 'category_id': self.other.owner.expense.pk}]
        self.assert_not_found('simulate_month', {'month': None, 'changes': changes})

    def test_no_tool_shows_another_users_records(self):
        # Goals, accounts, invoices, positions and rates have no id parameter:
        # the owner's lists must not contain the records of the other user.
        for name, arguments in CALLS.items():
            if name == 'get_transaction':
                arguments = {**arguments, 'transaction_id': self.s.expense.pk}
            with self.subTest(tool=name):
                outcome = self.call(name, arguments)
                self.assertEqual(outcome.status, 'ok', outcome.content)

    def test_the_owner_comes_from_the_reply_not_from_the_arguments(self):
        outcome = tools.dispatch(self.s.user, self.settings, 'list_goals',
                                 json.dumps({'include_archived': None, 'page': None, 'user': self.other.user.pk}))
        self.assertEqual(outcome.error_code, 'invalid_arguments')

    def test_an_inactive_owner_gets_no_data(self):
        type(self.s.user).objects.filter(pk=self.s.user.pk).update(is_active=False)
        outcome = self.call('list_accounts', CALLS['list_accounts'])
        self.assertEqual((outcome.status, outcome.error_code), ('refused', 'unauthorized'))
