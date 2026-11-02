# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Commitment snapshot rows keep their keys while they come from the occurrence engine.

Scenario snapshots and overrides store the row keys
``transaction:{pk}:installment:N``, ``transaction:{pk}:recurring:YYYY-MM`` and
``transaction:{pk}:once``. The characterization snapshot has no legacy fixed
row with installments; these tests also name the event month of a recurring
card row directly.
"""
from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase

from banking.models import Bank, BankAccount, CreditCard
from categories.models import Category
from sandbox.planning import commitment_snapshot
from transactions.models import Transaction


D = Decimal


class CommitmentOccurrenceTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = get_user_model().objects.create_user('commitment-occurrences')
        bank = Bank.objects.create(user=cls.user, name='Bank')
        cls.account = BankAccount.objects.create(user=cls.user, bank=bank, name='Checking', currency='BRL')
        # Closes on the 24th and is due on the 1st of the next month.
        cls.card = CreditCard.objects.create(user=cls.user, account=cls.account, name='Card', closing_day=24,
                                             due_day=1)
        cls.category = Category.objects.create(user=cls.user, name='Bills', transaction_type='EXPENSE')

    def card_expense(self, **values):
        fields = dict(user=self.user, title='Card bill', amount=D('100.00'), transaction_type='EXPENSE',
                      category=self.category, payment_channel='CREDIT_CARD', credit_card=self.card)
        fields.update(values)
        return Transaction.objects.create(**fields)

    def rows(self, item, start, basis):
        snapshot = commitment_snapshot(self.user, start, month_basis=basis)
        prefix = f'transaction:{item.pk}:'
        return [row for row in snapshot['rows'] if row['key'].startswith(prefix)]

    def test_legacy_fixed_row_with_installments_keeps_installment_keys_after_its_count(self):
        # Model validation rejects this row. Its amounts follow the fixed rule;
        # its rows keep the installment kind, and the number counts months
        # from the first statement (September 2026), also after the count.
        item = self.card_expense(date=date(2026, 8, 25), is_fixed=True, installments=3)
        rows = self.rows(item, date(2026, 10, 1), 'reference_month')
        self.assertEqual([row['key'] for row in rows],
                         [f'transaction:{item.pk}:installment:{number}' for number in range(2, 14)])
        self.assertEqual([row['installment'] for row in rows], [f'{number}/3' for number in range(2, 14)])
        self.assertEqual({(row['kind'], row['native_amount']) for row in rows}, {('installment', '100.00')})
        self.assertEqual((rows[0]['reference_month'], rows[0]['payment_date']), ('2026-10', '2026-11-01'))

    def test_installment_rows_keep_numbers_from_the_first_tracked_installment(self):
        item = self.card_expense(date=date(2026, 8, 10), amount=D('1000.00'), installments=10,
                                 installment_start=4)
        rows = self.rows(item, date(2026, 10, 1), 'payment_date')
        # Installments 4 to 10 are in the statements from November 2026; the
        # statement of a month is due on the 1st of the next month.
        self.assertEqual([row['installment'] for row in rows], [f'{number}/10' for number in range(4, 11)])
        self.assertEqual(rows[0]['key'], f'transaction:{item.pk}:installment:4')
        self.assertEqual((rows[0]['reference_month'], rows[0]['payment_date']), ('2026-11', '2026-12-01'))
        self.assertEqual({row['native_amount'] for row in rows}, {'100.00'})

    def test_recurring_card_key_names_the_event_month_and_the_window_starts_one_month_early(self):
        # The day is after the closing day: the event of September is in the
        # October statement, due on 1 November.
        item = self.card_expense(date=date(2026, 1, 28), is_fixed=True)
        rows = self.rows(item, date(2026, 11, 1), 'payment_date')
        first = rows[0]
        self.assertEqual(first['key'], f'transaction:{item.pk}:recurring:2026-09')
        self.assertEqual((first['reference_month'], first['payment_date'], first['kind'], first['installment']),
                         ('2026-10', '2026-11-01', 'recurring', ''))
        self.assertEqual(len(rows), 12)
        single = self.card_expense(date=date(2026, 10, 3))
        self.assertEqual([(row['key'], row['kind'], row['payment_date']) for row in self.rows(
            single, date(2026, 11, 1), 'payment_date')], [(f'transaction:{single.pk}:once', 'oneoff', '2026-11-01')])
