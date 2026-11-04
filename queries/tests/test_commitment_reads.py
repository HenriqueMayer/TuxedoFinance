# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Reads of recurring commitments (R4) through ``FinanceReader`` (docs/apps/queries.md#expected-occurrences).

The owner has a salary and a rent on PIX that require confirmation from
September 2026, so synchronization posts their movements only through
August. ``TODAY`` is 2026-10-20. All values are synthetic.
"""
from datetime import date
from decimal import Decimal

from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext

from queries.reader import FinanceReader
from queries.tests.fixtures import ClockMixin, add_transaction, build_owner, corrupt, exact, read_only
from queries.types import Basis, OwnershipError, Period
from transactions import schedule
from transactions.models import OccurrenceOverride, ScheduleAmount
from transactions.services import sync_user_ledger


D = Decimal
TODAY = date(2026, 10, 20)


class CommitmentReadTests(ClockMixin, TestCase):
    TODAY = TODAY

    @classmethod
    def setUpTestData(cls):
        cls.a = a = build_owner('reads-a')
        cls.b = build_owner('reads-b')
        confirmation = {'is_fixed': True, 'requires_confirmation': True, 'confirmation_start': date(2026, 9, 1)}
        cls.salary = add_transaction(a, '1000.00', date(2026, 1, 5), kind='INCOME', title='Pay', **confirmation)
        cls.rent = add_transaction(a, '100.00', date(2026, 1, 10), title='Rent', **confirmation)
        # The card closes on the 25th and is due on the 5th of the next month.
        cls.gym = add_transaction(a, '50.00', date(2026, 1, 20), channel='CREDIT_CARD', title='Gym', is_fixed=True)
        OccurrenceOverride.objects.create(user=a.user, transaction=cls.rent, month=date(2026, 9, 1),
                                          status='CONFIRMED', amount=D('105.00'), date=date(2026, 9, 12))
        ScheduleAmount.objects.create(user=a.user, transaction=cls.gym, effective_month=date(2026, 6, 1),
                                      amount=D('55.00'))
        sync_user_ledger(a.user)
        sync_user_ledger(cls.b.user)

    def reader(self, owner=None):
        return FinanceReader((owner or self.a).user, base_currency='BRL')

    def test_synchronization_withholds_expected_months(self):
        from banking.models import BankMovement
        keys = set(BankMovement.objects.filter(user=self.a.user, source_key__startswith='transaction:')
                   .values_list('source_key', flat=True))
        self.assertIn(f'transaction:{self.salary.pk}:2026-08', keys)
        self.assertNotIn(f'transaction:{self.salary.pk}:2026-09', keys)
        self.assertIn(f'transaction:{self.rent.pk}:2026-09', keys)
        self.assertNotIn(f'transaction:{self.rent.pk}:2026-10', keys)

    def test_projected_balances_add_expected_occurrences_from_today_and_recorded_balances_do_not(self):
        with read_only():
            reader = self.reader()
            recorded = reader.balances(date(2026, 12, 31)).accounts[0]
            projected = reader.balances(date(2026, 12, 31), projected=True).accounts[0]
            today = reader.balances(projected=True).accounts[0]
            past = reader.balances(date(2026, 10, 19), projected=True).accounts[0]
        # Salary September to December, rent October to December (September is confirmed).
        self.assertEqual(exact(projected.native),
                         (str(recorded.native.amount + D('4000.00') - D('300.00')), 'BRL'))
        self.assertEqual(projected.recorded_native, recorded.native)
        self.assertEqual([(row.key.rsplit(':', 1)[1], row.flow, exact(row.native), row.awaiting)
                          for row in projected.expected if row.transaction_id == self.rent.pk], [
            ('2026-10', 'EXPENSE', ('100.00', 'BRL'), True), ('2026-11', 'EXPENSE', ('100.00', 'BRL'), False),
            ('2026-12', 'EXPENSE', ('100.00', 'BRL'), False)])
        # Overdue months count today, never earlier.
        self.assertEqual(today.native.amount - today.recorded_native.amount, D('2000.00') - D('100.00'))
        self.assertEqual((past.native, past.expected), (past.recorded_native, ()))
        self.assertEqual(recorded.expected, ())

    def test_realized_spending_excludes_expected_and_full_months_include_it(self):
        october = Period.month(2026, 10)
        with read_only():
            reader = self.reader()
            realized = reader.spending(october, Basis.STATEMENT, through=TODAY)
            full = reader.spending(october, Basis.STATEMENT)
            income = reader.income(october, through=TODAY)
            full_income = reader.income(october)
        # The October gym statement (55.00) is realized; the expected rent is not.
        self.assertEqual((exact(realized.total), exact(full.total)), (('55.00', 'BRL'), ('155.00', 'BRL')))
        self.assertEqual((exact(income.total), exact(full_income.total)), (('0.00', 'BRL'), ('1000.00', 'BRL')))

    def test_commitment_rows_carry_the_occurrence_status(self):
        with read_only():
            rows = self.reader().commitments(date(2026, 9, 1), 3, basis=Basis.STATEMENT).rows
        statuses = {row.key: row.status for row in rows}
        self.assertEqual(statuses[f'transaction:{self.rent.pk}:recurring:2026-09'], schedule.CONFIRMED)
        self.assertEqual(statuses[f'transaction:{self.rent.pk}:recurring:2026-10'], schedule.EXPECTED)
        self.assertEqual(statuses[f'transaction:{self.gym.pk}:recurring:2026-09'], schedule.SCHEDULED)
        by_key = {row.key: row for row in rows}
        self.assertEqual(exact(by_key[f'transaction:{self.rent.pk}:recurring:2026-09'].native), ('105.00', 'BRL'))
        self.assertNotIn('status', by_key[f'transaction:{self.gym.pk}:recurring:2026-09'].to_json())
        self.assertEqual(by_key[f'transaction:{self.rent.pk}:recurring:2026-10'].to_json()['status'], 'EXPECTED')

    def test_expected_marks_months_awaiting_confirmation(self):
        with read_only():
            reader = self.reader()
            now = reader.expected()
            later = reader.expected(date(2026, 11, 30))
        self.assertEqual(now.as_of, TODAY)
        # Transaction model order (-date, -created_at), then month order.
        self.assertEqual([(row.title.value, row.reference_month, row.cash_date, row.awaiting) for row in now.rows], [
            ('Rent', date(2026, 10, 1), date(2026, 10, 10), True),
            ('Pay', date(2026, 9, 1), date(2026, 9, 5), True), ('Pay', date(2026, 10, 1), date(2026, 10, 5), True)])
        self.assertEqual([(row.key.rsplit(':', 1)[1], row.awaiting) for row in later.rows if not row.awaiting],
                         [('2026-11', False), ('2026-11', False)])
        self.assertTrue(now.completeness.complete)
        self.assertEqual(now.to_json()['rows'][0]['title'], {'record_text': 'Rent'})

    def test_expected_stops_at_the_cash_date_inside_the_month(self):
        # November: the salary is due on the 5th and the rent on the 10th.
        def november(as_of):
            with read_only():
                rows = self.reader().expected(as_of).rows
            return [row.title.value for row in rows if row.reference_month == date(2026, 11, 1)]
        self.assertEqual(november(date(2026, 11, 4)), [])
        self.assertEqual(november(date(2026, 11, 5)), ['Pay'])
        self.assertEqual(november(date(2026, 11, 9)), ['Pay'])
        self.assertEqual(november(date(2026, 11, 10)), ['Rent', 'Pay'])

    def test_json_omits_the_new_default_fields(self):
        with read_only():
            balance = self.reader(self.b).balances(date(2026, 12, 31), projected=True).accounts[0]
            with_expected = self.reader().balances(date(2026, 12, 31), projected=True).accounts[0]
        self.assertNotIn('expected', balance.to_json())
        self.assertEqual(len(with_expected.to_json()['expected']), 7)

    def test_query_counts_without_rows_are_unchanged_and_rows_add_two(self):
        def count(owner, read):
            reader = self.reader(owner)
            reader.sources.accounts, reader.sources.debit_cards, reader.sources.credit_cards
            reader.sources.categories
            with CaptureQueriesContext(connection) as queries:
                read(reader)
            return len(queries)
        self.assertEqual(count(self.b, lambda reader: reader.sources.transactions), 1)
        self.assertEqual(count(self.a, lambda reader: reader.sources.transactions), 3)
        # Projected balances of an owner without confirmation sources: the documented 6 queries,
        # less the accounts load above. The EXISTS check finds no source, so the
        # transactions do not load; with loaded transactions it costs nothing.
        self.assertEqual(count(self.b, lambda reader: reader.balances(date(2026, 12, 31), projected=True)), 5)

        def after_transactions(reader):
            reader.sources.transactions
            with CaptureQueriesContext(connection) as queries:
                reader.balances(date(2026, 12, 30), projected=True)
            return len(queries)
        self.assertEqual(after_transactions(self.reader(self.b)), after_transactions(self.reader(self.a)))

    def test_rows_of_another_owner_raise_ownership_error(self):
        row = ScheduleAmount.objects.get(transaction=self.gym)
        corrupt(ScheduleAmount, row.pk, user_id=self.b.user.pk)
        with read_only(), self.assertRaises(OwnershipError):
            self.reader().sources.transactions


class ExpectedAwaitingBoundaryTests(ClockMixin, TestCase):
    """An expected occurrence awaits its confirmation only after its cash date."""

    TODAY = date(2026, 10, 10)

    @classmethod
    def setUpTestData(cls):
        owner = build_owner('awaiting')
        cls.user = owner.user
        confirmation = {'is_fixed': True, 'requires_confirmation': True, 'confirmation_start': date(2026, 10, 1)}
        add_transaction(owner, '100.00', date(2026, 1, 9), title='Before', **confirmation)
        add_transaction(owner, '100.00', date(2026, 1, 10), title='Today', **confirmation)
        add_transaction(owner, '100.00', date(2026, 1, 11), title='After', **confirmation)

    def test_awaiting_starts_the_day_after_the_cash_date(self):
        with read_only():
            rows = FinanceReader(self.user, base_currency='BRL').expected(date(2026, 10, 31)).rows
        self.assertEqual({row.title.value: (row.cash_date, row.awaiting) for row in rows}, {
            'Before': (date(2026, 10, 9), True), 'Today': (date(2026, 10, 10), False),
            'After': (date(2026, 10, 11), False)})
