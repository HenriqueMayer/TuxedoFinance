# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Support fixtures of the queries tests; this module has no test classes.

Test modules import these names explicitly. The names are:

- ``ClockMixin``: a fixed financial date, strictly increasing ``created_at``
  values and English translations for a whole test class.
- ``seed_benchmark``, ``seed_demo`` and the R1 matrix (``build_matrix``,
  ``FixedClock``, ``MATRIX_TODAY``): the three equality fixtures.
- ``build_owner`` and ``add_transaction``: small owners for rule tests.
- ``exact``, ``assert_no_ties``, ``read_only``, ``writes`` and ``corrupt``.
"""
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone as dt_timezone
from decimal import Decimal
from unittest import mock

from django.contrib.auth import get_user_model
from django.db import connection
from django.utils import timezone, translation

from demo.profile import seed_demo_profile
from banking.models import Bank, BankAccount, CreditCard, DebitCard
from categories.models import Category
from queries.types import Money
# The R1 matrix (transactions/tests/test_schedule_characterization.py). Importing
# these names does not register the test class of that module again.
from transactions.tests.test_schedule_characterization import FixedClock, TODAY as MATRIX_TODAY, build_matrix
from transactions.models import Transaction
from transactions.services import sync_user_ledger
from transactions.tests.queries import writes


__all__ = [
    'ClockMixin', 'DEMO_AS_OF', 'FixedClock', 'MATRIX_TODAY', 'Owner', 'SteppingClock',
    'add_transaction', 'assert_no_ties', 'build_matrix', 'build_owner', 'corrupt', 'exact',
    'read_only', 'seed_benchmark', 'seed_demo', 'writes',
]

DEMO_AS_OF = date(2026, 9, 28)
_REAL_LOCALDATE = timezone.localdate


class SteppingClock:
    """Return a fixed financial date and strictly increasing datetimes.

    This is ``FixedClock`` of the R1 matrix for any date: ``now()`` starts at
    12:00 UTC of ``today`` and advances one microsecond for each call, so the
    ``created_at`` values of a fixture have no ties.
    """

    def __init__(self, today):
        self.today = today
        self.current = datetime(today.year, today.month, today.day, 12, 0, tzinfo=dt_timezone.utc)

    def now(self):
        self.current += timedelta(microseconds=1)
        return self.current

    def localdate(self, value=None, timezone=None):
        return self.today if value is None else _REAL_LOCALDATE(value, timezone)


class ClockMixin:
    """Patch the clock for a whole ``TestCase`` class, as ``ScheduleCharacterizationTests`` does.

    ``TODAY`` is the financial date (``core.clock.today()``) of the class,
    also during ``setUpTestData``. Put the mixin before ``TestCase``.
    """

    TODAY = MATRIX_TODAY

    @classmethod
    def setUpClass(cls):
        cls.clock = SteppingClock(cls.TODAY)
        cls.enterClassContext(mock.patch('django.utils.timezone.now', cls.clock.now))
        cls.enterClassContext(mock.patch('django.utils.timezone.localdate', cls.clock.localdate))
        cls.enterClassContext(translation.override('en'))
        super().setUpClass()


def seed_benchmark(user, count, today, *, closing_day=20, due_day=28):
    """Create the records of the reporting benchmark for ``user``, then synchronize the ledger.

    This copies the seeding of ``scripts/benchmark_reporting.py`` (``_measure``,
    lines 93-117), which cannot be imported because it is inline. The
    original card closes on the 20th and is due on the 28th, in its
    statement month; ``due_day=5`` moves the due date to the next month and
    makes the payment basis differ from the statement basis.

    Return the created account, card and category in a ``dict``.
    """
    start = date(today.year - 5, today.month, 1)
    span = (today - start).days + 1
    bank = Bank.objects.create(user=user, name='Synthetic bank')
    account = BankAccount.objects.create(user=user, bank=bank, name='Synthetic cash', currency='BRL',
                                         opening_balance=Decimal('1000000'), opening_date=start)
    card = CreditCard.objects.create(user=user, account=account, name='Synthetic card',
                                     closing_day=closing_day, due_day=due_day)
    category = Category.objects.filter(user=user).first()
    Category.objects.create(user=user, name='Synthetic daily expenses', transaction_type='EXPENSE')
    records = []
    for index in range(count):
        fixed = index < min(12, count)
        credit = not fixed and index % 10 == 0
        records.append(Transaction(user=user, title=f'Synthetic expense {index}',
                                   amount=Decimal('10.01'), transaction_type='EXPENSE', category=category,
                                   date=start if fixed else start + timedelta(days=index % span),
                                   is_fixed=fixed, installments=6 if credit else 1,
                                   payment_channel='CREDIT_CARD' if credit else 'ACCOUNT',
                                   bank_account=None if credit else account, credit_card=card if credit else None))
    Transaction.objects.bulk_create(records, batch_size=500)
    sync_user_ledger(user)
    return {'bank': bank, 'account': account, 'card': card, 'category': category}


def seed_demo(as_of=DEMO_AS_OF, *, username='queries-demo'):
    """Create the English demo profile (``demo.profile.seed_demo_profile``) and return its user."""
    return seed_demo_profile(language='en', username=username,
                             password='Isolated-queries-test-password-29', as_of=as_of)


@dataclass
class Owner:
    """A small owner: one bank, one account, one debit card, one credit card and two categories."""

    user: object
    bank: Bank
    account: BankAccount
    debit_card: DebitCard
    credit_card: CreditCard
    expense: Category
    income: Category


def build_owner(username, *, currency='BRL', closing_day=25, due_day=5, opening_date=date(2020, 1, 1)):
    """Create an ``Owner``. The default card closes on the 25th and is due on the 5th of the next month."""
    user = get_user_model().objects.create_user(username)
    bank = Bank.objects.create(user=user, name=f'{username} bank')
    account = BankAccount.objects.create(user=user, bank=bank, name=f'{username} account', currency=currency,
                                         opening_balance=Decimal('1000.00'), opening_date=opening_date)
    return Owner(
        user, bank, account,
        DebitCard.objects.create(user=user, account=account, name=f'{username} debit'),
        CreditCard.objects.create(user=user, account=account, name=f'{username} card',
                                  closing_day=closing_day, due_day=due_day),
        Category.objects.create(user=user, name=f'{username} expenses', transaction_type='EXPENSE'),
        Category.objects.create(user=user, name=f'{username} income', transaction_type='INCOME'),
    )


def add_transaction(owner, amount, when, *, channel='PIX', kind='EXPENSE', category=None, title='Entry', **values):
    """Create a transaction of ``owner`` on its account (PIX, ACCOUNT), debit card or credit card.

    The row is saved with ``objects.create``: model validation does not run.
    """
    instrument = {
        'PIX': {'bank_account': owner.account}, 'ACCOUNT': {'bank_account': owner.account},
        'DEBIT_CARD': {'debit_card': owner.debit_card}, 'CREDIT_CARD': {'credit_card': owner.credit_card},
    }[channel]
    if category is None:
        category = owner.income if kind == 'INCOME' else owner.expense
    return Transaction.objects.create(
        user=owner.user, title=title, amount=Decimal(amount), transaction_type=kind, category=category,
        payment_channel=channel, date=when, **instrument, **values,
    )


def exact(value):
    """Return ``(str(amount), currency)`` of a Money, ``str()`` of a Decimal, or None.

    Exact comparisons check the value and the exponent of each Decimal.
    """
    if value is None:
        return None
    if isinstance(value, Money):
        return str(value.amount), value.currency
    if type(value) is Decimal:
        return str(value)
    raise TypeError(f'exact() takes a Money, a Decimal or None, not {type(value).__name__}.')


def assert_no_ties(user):
    """Fail when two transactions of ``user`` have the same ``(date, created_at)``.

    Equal values can come back in another order from two queries, so a tie
    would show as a wrong number instead of a fixture failure.
    """
    keys = list(Transaction.objects.filter(user=user).values_list('date', 'created_at'))
    if len(set(keys)) != len(keys):
        raise AssertionError('Two transactions of the fixture have the same date and created_at.')


def _select_only(execute, sql, params, many, context):
    if not sql.lstrip().upper().startswith('SELECT'):
        raise AssertionError(f'A read issued a statement other than SELECT: {sql.split(None, 1)[0]}')
    return execute(sql, params, many, context)


@contextmanager
def read_only():
    """Fail on any SQL statement other than SELECT inside the block.

    This is the runtime guard planned for the assistant tools (docs/v2/assistant.md).
    """
    with connection.execute_wrapper(_select_only):
        yield


def corrupt(model, pk, **fields):
    """Change fields of one row with ``QuerySet.update``, which bypasses ``clean()``."""
    if model.objects.filter(pk=pk).update(**fields) != 1:
        raise AssertionError(f'No {model.__name__} row to corrupt.')
