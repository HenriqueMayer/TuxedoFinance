# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Synthetic data set S of the Plan area (docs/v2/plan-area.md#acceptance-journeys).

This module has no test classes. Test modules import its names explicitly.
The values are made up for tests. Today is 2026-11-10 and the currency is
BRL:

- Account "Checking" has 4,000.00 today. Its opening balance on 2026-10-01
  is 900.00; rent (1,200.00) on 2026-10-20, the salary (6,000.00) on
  2026-11-05 and the spending without a card since 1 Nov (1,700.00) give
  4,000.00.
- Card A on Checking closes on day 5 and is due on day 15. Its November
  invoice (purchases of 2026-10-20, 1,800.00) is unpaid and due on
  2026-11-15. Its purchases since 5 Nov total 650.00 (December invoice).
- Rent of 1,200.00 is paid by PIX on day 20 of each month (a fixed
  source from 2026-10-20).
- The salary of 6,000.00 arrives on day 5 of each month (a fixed source
  from 2026-11-05).
- The spending without a card since 1 Nov: Restaurants 640.00, Groceries
  820.00 and Other 240.00.
- Goal "Emergency fund": target 6,000.00 by 2027-10-31, 300.00 allocated
  from Checking, a planned contribution of 500.00 per month.
- Spending target: 5,000.00 from November 2026 on. There are no category
  limits; J3 adds one.

``PlanSetMixin`` patches the clock for a whole ``TestCase`` class (put it
before ``TestCase``) and creates S in ``setUpTestData``. ``build_plan_set``
creates S for another user name and returns a ``PlanSet``.
"""
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model

from banking.models import Bank, BankAccount, CreditCard
from categories.models import Category
from planning.models import FinancialGoal, GoalAllocation, SpendingTarget
from planning.services import save_allocation
from queries.tests.fixtures import ClockMixin
from transactions.models import Transaction
from transactions.services import sync_user_ledger


__all__ = ['PLAN_TODAY', 'PlanSet', 'PlanSetMixin', 'build_plan_set', 'record_counts']

PLAN_TODAY = date(2026, 11, 10)
NOVEMBER = date(2026, 11, 1)
DECEMBER = date(2026, 12, 1)
D = Decimal


@dataclass
class PlanSet:
    """The records of data set S."""

    user: object
    bank: Bank
    checking: BankAccount
    card: CreditCard
    restaurants: Category
    groceries: Category
    other: Category
    shopping: Category
    housing: Category
    salary_category: Category
    rent: Transaction
    salary: Transaction
    goal: FinancialGoal
    allocation: GoalAllocation
    target: SpendingTarget

    def expense(self, amount, when, *, category=None, title='Expense', channel='PIX', sync=True):
        """Record an expense of ``amount`` on ``when`` by PIX on Checking or on Card A, then synchronize."""
        values = {'credit_card': self.card} if channel == 'CREDIT_CARD' else {'bank_account': self.checking}
        record = Transaction.objects.create(
            user=self.user, title=title, amount=D(amount), transaction_type='EXPENSE',
            category=category or self.other, payment_channel=channel, date=when, **values)
        if sync:
            sync_user_ledger(self.user)
        return record


def build_plan_set(username='plan-s'):
    """Create data set S for a new user ``username`` and synchronize the ledger; return the ``PlanSet``."""
    user = get_user_model().objects.create_user(username, password='Isolated-plan-test-password-41')
    bank = Bank.objects.create(user=user, name='Bank S')
    checking = BankAccount.objects.create(
        user=user, bank=bank, name='Checking', currency='BRL', opening_balance=D('900.00'),
        opening_date=date(2026, 10, 1))
    card = CreditCard.objects.create(user=user, account=checking, name='Card A', closing_day=5, due_day=15)

    def category(name, kind='EXPENSE'):
        # A new user can already have default categories with these names.
        return Category.objects.update_or_create(
            user=user, name=name, defaults={'transaction_type': kind, 'parent_category': None})[0]

    restaurants, groceries, other = category('Restaurants'), category('Groceries'), category('Other')
    shopping, housing, salary_category = category('Shopping'), category('Housing'), category('Salary', 'INCOME')

    def add(title, amount, when, kind_category, *, kind='EXPENSE', channel='PIX', fixed=False):
        values = {'credit_card': card} if channel == 'CREDIT_CARD' else {'bank_account': checking}
        return Transaction.objects.create(
            user=user, title=title, amount=D(amount), transaction_type=kind, category=kind_category,
            payment_channel=channel, date=when, is_fixed=fixed, **values)

    rent = add('Rent', '1200.00', date(2026, 10, 20), housing, fixed=True)
    salary = add('Salary', '6000.00', date(2026, 11, 5), salary_category, kind='INCOME', fixed=True)
    add('Card purchase', '1800.00', date(2026, 10, 20), shopping, channel='CREDIT_CARD')
    add('Restaurant dinner', '400.00', date(2026, 11, 2), restaurants)
    add('Restaurant lunch', '240.00', date(2026, 11, 9), restaurants)
    add('Market', '820.00', date(2026, 11, 3), groceries)
    add('Pharmacy', '240.00', date(2026, 11, 6), other)
    add('Card purchase', '400.00', date(2026, 11, 7), shopping, channel='CREDIT_CARD')
    add('Card purchase', '250.00', date(2026, 11, 8), shopping, channel='CREDIT_CARD')
    sync_user_ledger(user)
    goal = FinancialGoal.objects.create(
        user=user, name='Emergency fund', target_amount=D('6000.00'), currency='BRL',
        target_date=date(2027, 10, 31), monthly_contribution=D('500.00'))
    allocation = save_allocation(GoalAllocation(user=user, goal=goal, bank_account=checking, amount=D('300.00')))
    target = SpendingTarget.objects.create(user=user, start_month=NOVEMBER, currency='BRL', amount=D('5000.00'))
    return PlanSet(user, bank, checking, card, restaurants, groceries, other, shopping, housing, salary_category,
                   rent, salary, goal, allocation, target)


class PlanSetMixin(ClockMixin):
    """A fixed clock on ``PLAN_TODAY`` and data set S as ``cls.s`` for a whole ``TestCase`` class."""

    TODAY = PLAN_TODAY

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.s = build_plan_set()

    def reader(self, user=None, **values):
        from queries.reader import FinanceReader
        return FinanceReader(user or self.s.user, **{'base_currency': 'BRL', **values})


def record_counts():
    """Return the row count of each financial and draft table, to prove that a call writes nothing."""
    from banking.models import BankMovement, CardInvoice, InvoicePayment
    from sandbox.models import CashCapture, ScenarioDraft
    models = (Transaction, BankMovement, CardInvoice, InvoicePayment, GoalAllocation, ScenarioDraft, CashCapture)
    return {model.__name__: model.objects.count() for model in models}
