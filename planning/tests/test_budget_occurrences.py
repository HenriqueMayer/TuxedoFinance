# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Budget progress reads transaction occurrences from the occurrence engine.

These cases are not in the characterization snapshot: the cutoff day of
recorded spending, the event date of a fixed card source, the split of a
legacy fixed row with installments and months without an occurrence.
"""
from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase

from banking.models import Bank, BankAccount, CreditCard
from categories.models import Category
from planning.models import CategoryBudget
from planning.services import budget_progress
from transactions.models import OccurrenceOverride, Transaction, TransactionSplit


D = Decimal


class BudgetOccurrenceTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = get_user_model().objects.create_user('budget-occurrences')
        bank = Bank.objects.create(user=cls.user, name='Bank')
        cls.account = BankAccount.objects.create(user=cls.user, bank=bank, name='Cash', currency='BRL')
        cls.euro = BankAccount.objects.create(user=cls.user, bank=bank, name='Euro', currency='EUR')
        # Closes on the 10th and is due on the 20th of the statement month.
        cls.card = CreditCard.objects.create(user=cls.user, account=cls.account, name='Card', closing_day=10,
                                             due_day=20)
        cls.euro_card = CreditCard.objects.create(user=cls.user, account=cls.euro, name='Euro card', closing_day=10,
                                                  due_day=20)
        cls.food = Category.objects.create(user=cls.user, name='Food', transaction_type='EXPENSE')
        cls.home = Category.objects.create(user=cls.user, name='Home', transaction_type='EXPENSE')

    def expense(self, category=None, **values):
        fields = dict(user=self.user, title='Expense', amount=D('100.00'), transaction_type='EXPENSE',
                      category=category or self.food, payment_channel='ACCOUNT', bank_account=self.account)
        fields.update(values)
        return Transaction.objects.create(**fields)

    def budget(self, month, category=None):
        return CategoryBudget.objects.create(user=self.user, category=category or self.food, month=month,
                                             currency='BRL', amount=D('1000.00'))

    def progress(self, month, as_of):
        return {row['budget'].category.name: row for row in budget_progress(self.user, month, as_of=as_of)}

    def test_spending_on_the_cutoff_day_is_recorded_and_a_later_day_is_forecast(self):
        month = date(2026, 11, 1)
        self.budget(month)
        self.expense(date=date(2026, 1, 5), is_fixed=True)
        self.assertEqual(self.progress(month, date(2026, 11, 5))['Food']['actual'], D('100.00'))
        row = self.progress(month, date(2026, 11, 4))['Food']
        self.assertEqual((row['actual'], row['forecast']), (D('0.00'), D('100.00')))

    def test_an_expected_month_is_forecast_but_not_recorded(self):
        # R4: a month that waits for its confirmation is not actual spending.
        month = date(2026, 11, 1)
        self.budget(month)
        item = self.expense(date=date(2026, 1, 5), is_fixed=True, requires_confirmation=True,
                            confirmation_start=date(2026, 11, 1))
        row = self.progress(month, date(2026, 11, 20))['Food']
        self.assertEqual((row['actual'], row['forecast']), (D('0.00'), D('100.00')))
        OccurrenceOverride.objects.create(user=self.user, transaction=item, month=month, status='CONFIRMED',
                                          amount=D('90.00'), date=date(2026, 11, 6))
        row = self.progress(month, date(2026, 11, 20))['Food']
        self.assertEqual((row['actual'], row['forecast']), (D('90.00'), D('90.00')))

    def test_fixed_card_source_is_recorded_on_its_event_date_before_the_statement_is_due(self):
        # The purchase day is after the closing day, so the November statement
        # holds the occurrence of the event on 15 October; it is due on 20 November.
        month = date(2026, 11, 1)
        self.budget(month)
        self.expense(date=date(2026, 1, 15), is_fixed=True, payment_channel='CREDIT_CARD', bank_account=None,
                     credit_card=self.card)
        row = self.progress(month, date(2026, 11, 5))['Food']
        self.assertEqual((row['actual'], row['forecast']), (D('100.00'), D('100.00')))
        # The October statement holds the event of 15 September.
        self.budget(date(2026, 10, 1))
        row = self.progress(date(2026, 10, 1), date(2026, 10, 1))['Food']
        self.assertEqual((row['actual'], row['forecast']), (D('100.00'), D('100.00')))

    def test_legacy_fixed_row_with_installments_keeps_the_installment_split(self):
        # Model validation rejects this row; a legacy database can contain it.
        # Its amounts follow the fixed rule, and its split replays the
        # installments 33.34 and 33.33 against the remaining capacities.
        item = self.expense(date=date(2026, 9, 5), is_fixed=True, installments=3)
        TransactionSplit.objects.create(transaction=item, category=self.food, amount=D('60.00'))
        TransactionSplit.objects.create(transaction=item, category=self.home, amount=D('40.00'))
        expected = {
            date(2026, 9, 1): (D('20.00'), D('13.34')),
            date(2026, 10, 1): (D('20.00'), D('13.33')),
            date(2026, 11, 1): (D('20.00'), D('13.33')),
            date(2026, 12, 1): (D('0.00'), D('0.00')),
        }
        for month, values in expected.items():
            self.budget(month)
            self.budget(month, self.home)
            with self.subTest(month=month):
                rows = self.progress(month, date(2027, 1, 31))
                self.assertEqual((rows['Food']['forecast'], rows['Home']['forecast']), values)

    def test_month_without_an_occurrence_has_no_missing_rate(self):
        # A euro installment plan without a euro rate: only months with an
        # installment make the budget partial.
        self.expense(date=date(2026, 9, 5), amount=D('90.00'), installments=3, payment_channel='CREDIT_CARD',
                     bank_account=None, credit_card=self.euro_card)
        for month, missing in ((date(2026, 11, 1), ['EUR']), (date(2026, 12, 1), [])):
            self.budget(month)
            with self.subTest(month=month):
                row = self.progress(month, date(2026, 12, 31))['Food']
                self.assertEqual((row['missing_currencies'], row['complete']), (missing, not missing))
                self.assertEqual(row['forecast'], D('0.00'))
