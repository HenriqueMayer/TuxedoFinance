# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Keys and rules of the Transactions review list (planning.review, package 4.4).

The duplicate and subscription keys must stay byte-identical to the keys of
the old Alerts page (``planning.services.local_signals``, removed in package
4.5), so decisions that the owner made on that page stay valid.
``planning/tests/data/review_keys.json`` holds the items that the old page
gave on a fixed data set (``KEY_DATA``), captured before its removal. The ``priceincrease`` kind reads the amount
changes of recurring expenses (``ScheduleAmount``).
"""
from datetime import date, datetime, timedelta, timezone as dt_timezone
from decimal import Decimal
import json
from pathlib import Path

from django.contrib.auth import get_user_model
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.utils import translation
from django.utils.formats import date_format, number_format
from django.utils.text import capfirst

from banking.models import Bank, BankAccount
from categories.models import Category
from planning.models import SignalDecision, SignalSettings
from planning.review import DUPLICATES, PRICE_INCREASE, SUBSCRIPTION_INCREASE, review_items
from planning.tests.fixtures import PlanningFixture
from transactions.commitments import change_amount_from
from transactions.models import Transaction
from transactions.tests.queries import writes

D = Decimal


def amounts(before, after):
    """Return the amount pair of a price text in the active language."""
    return f'{number_format(D(before), 2)} → {number_format(D(after), 2)}'


PATTERN_KINDS = (DUPLICATES, SUBSCRIPTION_INCREASE)
KEYS_PATH = Path(__file__).resolve().parent / 'data' / 'review_keys.json'
# The fixed data set of the stored keys. A key reads the primary key, amount,
# date and updated_at of each transaction, so all of them are fixed here.
KEY_AS_OF = date(2026, 11, 10)
KEY_UPDATED_AT = datetime(2026, 11, 10, 12, 0, tzinfo=dt_timezone.utc)
KEY_DATA = [
    (4511, 'owner', '  Local subscription ', '100.00', date(2026, 11, 9)),
    (4512, 'owner', 'local   subscription', '100.00', date(2026, 11, 10)),
    (4513, 'owner', 'Streaming', '30.00', date(2026, 10, 11)),
    (4514, 'owner', 'streaming', '36.00', date(2026, 11, 10)),
    # Another owner's identical row never produces an item of this owner.
    (4515, 'other', 'local subscription', '100.00', date(2026, 11, 10)),
]


class StoredKeyTests(TestCase):
    """The review list gives the items that the old Alerts page gave on ``KEY_DATA``."""

    @classmethod
    def setUpTestData(cls):
        User = get_user_model()
        cls.user = User.objects.create_user('review-keys', pk=4501)
        other = User.objects.create_user('review-keys-other', pk=4502)
        records = {}
        for pk, owner, name in ((4501, cls.user, 'owner'), (4502, other, 'other')):
            bank = Bank.objects.create(pk=pk, user=owner, name=f'Bank {name}')
            records[name] = (owner, BankAccount.objects.create(pk=pk, user=owner, bank=bank, name=f'Cash {name}',
                                                               currency='BRL'),
                             Category.objects.create(pk=pk, user=owner, name=f'Expenses {name}',
                                                     transaction_type='EXPENSE'))
        for pk, name, title, amount, day in KEY_DATA:
            owner, account, category = records[name]
            Transaction.objects.create(pk=pk, user=owner, category=category, bank_account=account, title=title,
                                       amount=D(amount), transaction_type='EXPENSE', payment_channel='ACCOUNT',
                                       date=day)
        Transaction.objects.filter(pk__in=[row[0] for row in KEY_DATA]).update(updated_at=KEY_UPDATED_AT)
        cls.stored = json.loads(KEYS_PATH.read_text(encoding='utf-8'))

    def items(self):
        with translation.override('en'):
            return [{'kind': item.kind, 'key': item.key, 'title': str(item.title), 'explanation': item.explanation,
                     'sources': [source.url for source in item.sources]}
                    for item in review_items(self.user, as_of=KEY_AS_OF).items if item.kind in PATTERN_KINDS]

    def test_the_default_settings_give_the_stored_items(self):
        self.assertEqual(sorted(row['kind'] for row in self.stored['default']), [DUPLICATES, SUBSCRIPTION_INCREASE])
        self.assertEqual(self.items(), self.stored['default'])

    def test_other_thresholds_give_the_stored_items(self):
        SignalSettings.objects.create(user=self.user, duplicate_days=1, subscription_increase_percent=D('20.00'),
                                      budgetoverspend_enabled=False, futurecashshortage_enabled=False)
        self.assertEqual(self.items(), self.stored['thresholds'])
        self.assertNotEqual({row['key'] for row in self.stored['thresholds']},
                            {row['key'] for row in self.stored['default']})

    def test_a_decision_of_the_old_page_applies_to_the_review_list(self):
        key = next(row['key'] for row in self.stored['default'] if row['kind'] == DUPLICATES)
        SignalDecision.objects.create(user=self.user, key=key, action=SignalDecision.Action.DISMISSED)
        review = review_items(self.user, as_of=KEY_AS_OF)
        reviewed = next(item for item in review.items if item.key == key)
        self.assertEqual(reviewed.decision.action, SignalDecision.Action.DISMISSED)
        self.assertNotIn(key, [item.key for item in review.open_items])


class ReviewKeyTests(PlanningFixture):
    def pattern_data(self):
        self.expense(title='  Local subscription ', date=self.today - timedelta(days=1))
        self.expense(title='local   subscription', date=self.today)
        self.expense(title='Streaming', amount=D('30.00'), date=self.today - timedelta(days=30))
        self.expense(title='streaming', amount=D('36.00'), date=self.today)
        # Another owner's identical rows never produce an item of this owner.
        self.expense(user=self.other, category=self.private_category, bank_account=self.private_account,
                     title='local subscription', date=self.today)

    def new_keys(self, **values):
        return [(item.kind, item.key, item.explanation)
                for item in review_items(self.user, **values).items if item.kind in PATTERN_KINDS]

    def test_the_keys_are_stable_and_change_with_the_evidence(self):
        self.pattern_data()
        first = self.new_keys()
        self.assertEqual(sorted(kind for kind, _key, _text in first), [DUPLICATES, SUBSCRIPTION_INCREASE])
        self.assertEqual(self.new_keys(), first)
        SignalSettings.objects.create(user=self.user, duplicate_days=1, subscription_increase_percent=D('20.00'))
        self.assertEqual(len(self.new_keys()), 2)
        self.assertTrue(set(self.new_keys()).isdisjoint(first))

    def test_disabled_checks_give_no_items(self):
        self.pattern_data()
        SignalSettings.objects.create(user=self.user, duplicates_enabled=False, subscriptionincrease_enabled=False)
        self.assertEqual(review_items(self.user).items, ())

    def test_review_items_write_nothing(self):
        self.pattern_data()
        with CaptureQueriesContext(connection) as queries:
            review_items(self.user)
        self.assertEqual(writes(queries), [])
        self.assertFalse(SignalSettings.objects.filter(user=self.user).exists())


class PriceIncreaseTests(PlanningFixture):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.month = cls.today.replace(day=1)

    def recurring(self, amount='100.00', **values):
        return self.expense(title='Gym', amount=D(amount), is_fixed=True,
                            date=self.month - timedelta(days=200), **values)

    def change(self, item, month, amount):
        change_amount_from(item, month, D(amount), user=self.user, synchronize=False)

    def price_items(self, **values):
        return [item for item in review_items(self.user, **values).items if item.kind == PRICE_INCREASE]

    def next_month(self, months=1):
        value = self.month
        for _ in range(months):
            value = (value + timedelta(days=32)).replace(day=1)
        return value

    def test_an_increase_of_at_least_the_threshold_gives_one_item(self):
        gym = self.recurring()
        self.change(gym, self.month, '110.00')
        [item] = self.price_items()
        self.assertIn(f'{number_format(D("10.00"), 2)}%', item.explanation)
        self.assertIn(amounts('100.00', '110.00'), item.explanation)
        self.assertEqual([source.url for source in item.sources], [f'/transactions/{gym.pk}/schedule/'])

    def test_each_change_compares_with_the_amount_before_it(self):
        gym = self.recurring()
        self.change(gym, self.month, '120.00')
        # 120 → 125 is 4.17%: below the default threshold of 10%.
        self.change(gym, self.next_month(), '125.00')
        # A decrease is never an item.
        self.change(gym, self.next_month(2), '90.00')
        # 90 → 99 is exactly 10%: a planned increase in a later month.
        self.change(gym, self.next_month(3), '99.00')
        texts = [item.explanation for item in self.price_items()]
        self.assertEqual(len(texts), 2)
        self.assertIn(amounts('100.00', '120.00'), texts[0])
        self.assertIn(amounts('90.00', '99.00'), texts[1])

    def test_changes_before_the_window_give_no_item(self):
        gym = self.recurring()
        old = (self.today - timedelta(days=150)).replace(day=1)
        self.change(gym, old, '150.00')
        self.assertEqual(self.price_items(), [])

    def test_the_window_starts_on_the_first_day_of_the_month_90_days_before(self):
        # On 10 Nov 2026, 90 days before is 12 Aug 2026: the window starts on 1 Aug 2026.
        as_of = date(2026, 11, 10)
        changes = {'July': date(2026, 7, 1), 'August': date(2026, 8, 1), 'September': date(2026, 9, 1)}
        for title, month in changes.items():
            item = self.expense(title=title, amount=D('100.00'), is_fixed=True, date=date(2026, 1, 5))
            self.change(item, month, '150.00')
        titles = sorted(item.sources[0].title for item in self.price_items(as_of=as_of))
        # July is before the window; August is its first month; September is about 60 days before as_of.
        self.assertEqual(titles, ['August', 'September'])
        # One day later the window still starts in August; on 1 Dec 2026 it starts on 1 Sep 2026.
        self.assertEqual(len(self.price_items(as_of=date(2026, 11, 11))), 2)
        self.assertEqual([item.sources[0].title for item in self.price_items(as_of=date(2026, 12, 1))],
                         ['September'])

    def test_the_text_uses_the_active_language_and_the_key_does_not(self):
        gym = self.recurring()
        self.change(gym, self.month, '130.00')
        texts, keys = {}, set()
        for language in ('en', 'pt-br'):
            with translation.override(language):
                [item] = self.price_items()
                self.assertIn(capfirst(date_format(self.month, 'F Y')), item.explanation)
                self.assertIn(amounts('100.00', '130.00'), item.explanation)
                self.assertNotIn(f'{self.month:%Y-%m}', item.explanation)
                texts[language] = item.explanation
                keys.add(item.key)
        self.assertEqual(len(keys), 1)
        with translation.override('en'):
            english_month = date_format(self.month, 'F Y')
        with translation.override('pt-br'):
            self.assertNotEqual(date_format(self.month, 'F Y'), english_month)

    def test_the_key_changes_with_the_evidence(self):
        gym = self.recurring()
        self.change(gym, self.month, '120.00')
        [first] = self.price_items()
        self.change(gym, self.month, '130.00')
        [second] = self.price_items()
        self.assertTrue(first.key.startswith('priceincrease:'))
        self.assertNotEqual(first.key, second.key)
        settings = SignalSettings.objects.create(user=self.user, subscription_increase_percent=D('5.00'))
        [third] = self.price_items(settings=settings)
        self.assertNotEqual(third.key, second.key)

    def test_the_threshold_and_the_switch_apply(self):
        gym = self.recurring()
        self.change(gym, self.month, '105.00')
        self.assertEqual(self.price_items(), [])
        settings = SignalSettings.objects.create(user=self.user, subscription_increase_percent=D('5.00'))
        self.assertEqual(len(self.price_items(settings=settings)), 1)
        settings.subscriptionincrease_enabled = False
        settings.save()
        self.assertEqual(self.price_items(), [])

    def test_income_and_other_owners_give_no_item(self):
        salary = self.expense(title='Salary', transaction_type='INCOME', amount=D('100.00'), is_fixed=True,
                              date=self.month - timedelta(days=200))
        self.change(salary, self.month, '200.00')
        self.assertEqual(self.price_items(), [])
        private = self.expense(user=self.other, category=self.private_category, bank_account=self.private_account,
                               title='Private gym', amount=D('100.00'), is_fixed=True,
                               date=self.month - timedelta(days=200))
        change_amount_from(private, self.month, D('200.00'), user=self.other, synchronize=False)
        self.assertEqual(self.price_items(), [])
