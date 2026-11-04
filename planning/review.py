# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Review list of Transactions (docs/apps/transactions.md#review-list).

A *review item* is a pattern in recorded transactions that the owner must
check. It never proves an error, and a review never changes a financial
record. Each item has a *key*: its kind, a colon and the SHA-256 digest of
its evidence list (``planning.attention.signal_key``). A ``SignalDecision``
with the same key records an acknowledgement or a dismissal; changed
evidence gives a new key, so the item shows again. The kinds are:

- ``duplicates``: two expenses with the same description, currency, payment
  instrument and amount within ``SignalSettings.duplicate_days`` days.
- ``subscriptionincrease``: two similar expenses 20 to 45 days apart, where
  the later amount is at least ``subscription_increase_percent`` higher.
- ``priceincrease``: an amount change of a recurring expense
  (``transactions.models.ScheduleAmount``, R4) that is at least
  ``subscription_increase_percent`` higher than the amount before it.

The first two kinds copy the rules, evidence lists and texts of the old
Alerts page (removed in package 4.5), so their keys are byte-identical and
old decisions stay valid. ``planning/tests/data/review_keys.json`` holds
keys that the old page gave. ``subscriptionincrease_enabled`` controls both
increase kinds. These functions read only: they never save settings or
decisions.
"""
from collections import defaultdict
from dataclasses import dataclass
import datetime
from datetime import timedelta
from decimal import Decimal

from django.urls import reverse
from django.utils.formats import date_format, number_format
from django.utils.text import capfirst
from django.utils.translation import gettext as _

from core import clock
from planning.attention import signal_key
from planning.models import SignalDecision
from planning.services import signal_settings
from transactions.models import ScheduleAmount, Transaction

CENT = Decimal('0.01')
DUPLICATES = 'duplicates'
SUBSCRIPTION_INCREASE = 'subscriptionincrease'
PRICE_INCREASE = 'priceincrease'
KINDS = (DUPLICATES, SUBSCRIPTION_INCREASE, PRICE_INCREASE)
# The transaction checks read the latest expenses of this window, as the old Alerts page did.
WINDOW_DAYS = 90
CANDIDATE_LIMIT = 1000
ITEM_LIMIT = 100


@dataclass(frozen=True)
class ReviewSource:
    """A record that supports an item.

    ``title`` and ``date`` identify a transaction: the template shows the
    date in the reader's preferred format. ``label`` is the plain text for
    other sources. ``editable`` sources open with the consultation origin.
    """

    url: str
    label: str
    title: str = ''
    date: datetime.date | None = None
    editable: bool = False


@dataclass(frozen=True)
class ReviewItem:
    """One review item. ``decision`` is the owner's ``SignalDecision`` or None (open)."""

    key: str
    kind: str
    title: str
    explanation: str
    sources: tuple
    decision: object = None

    @property
    def is_open(self):
        return self.decision is None


@dataclass(frozen=True)
class Review:
    """The review items on ``as_of`` in kind order, the notices and the settings that applied."""

    as_of: datetime.date
    items: tuple
    notices: tuple
    settings: object

    @property
    def open_items(self):
        return tuple(item for item in self.items if item.is_open)

    def has_key(self, key):
        return any(item.key == key for item in self.items)


def _transactions(user):
    """Return the user's expenses with the related rows that the sources show."""
    return Transaction.objects.filter(user=user).select_related(
        'category', 'bank_account__bank', 'debit_card__account__bank', 'credit_card__account__bank',
    )


def _transaction_source(operation):
    # Presentation data stays out of the evidence list.
    return ReviewSource(reverse('transactions:update', args=[operation.pk]),
                        f'{operation.title} · {operation.date.isoformat()}', operation.title, operation.date, True)


def _fingerprint(operation):
    return (operation.pk, operation.amount, operation.date, operation.updated_at)


def _pattern_items(user, as_of, settings, notices):
    """Return the ``duplicates`` and ``subscriptionincrease`` items (the rules of the old Alerts page)."""
    items = []
    candidates = list(_transactions(user).filter(
        transaction_type='EXPENSE', date__gte=as_of - timedelta(days=WINDOW_DAYS), date__lte=as_of,
        is_fixed=False, reward_redemption__isnull=True,
    ).order_by('-date', '-pk')[:CANDIDATE_LIMIT + 1])
    if len(candidates) > CANDIDATE_LIMIT:
        notices.append(_('Transaction checks use the latest 1,000 expenses in the last 90 days.'))
    candidates = candidates[:CANDIDATE_LIMIT]
    grouped = defaultdict(list)
    for operation in candidates:
        payment = (operation.payment_channel, operation.bank_account_id, operation.debit_card_id,
                   operation.credit_card_id)
        grouped[(' '.join(operation.title.casefold().split()), operation.native_currency, payment)].append(operation)
    for group in grouped.values():
        for index, latest in enumerate(group):
            if settings.duplicates_enabled:
                for earlier in group[index + 1:]:
                    days = (latest.date - earlier.date).days
                    if days > settings.duplicate_days:
                        break
                    if latest.amount == earlier.amount and len(items) < ITEM_LIMIT:
                        items.append(ReviewItem(
                            signal_key(DUPLICATES, [_fingerprint(earlier), _fingerprint(latest),
                                                    settings.duplicate_days]),
                            DUPLICATES, _('Possible duplicate transaction'),
                            _('Same description, payment instrument, currency and amount within %(days)s days. '
                              'Review both records before changing anything.') % {'days': settings.duplicate_days},
                            (_transaction_source(earlier), _transaction_source(latest))))
                        break
            if settings.subscriptionincrease_enabled and index == 0:
                earlier = next((row for row in group[1:] if 20 <= (latest.date - row.date).days <= 45), None)
                if earlier and latest.amount > earlier.amount:
                    increase = (latest.amount / earlier.amount - 1) * 100
                    if increase >= settings.subscription_increase_percent and len(items) < ITEM_LIMIT:
                        items.append(ReviewItem(
                            signal_key(SUBSCRIPTION_INCREASE, [_fingerprint(earlier), _fingerprint(latest),
                                                               settings.subscription_increase_percent]),
                            SUBSCRIPTION_INCREASE, _('Possible subscription increase'),
                            _('Two similar expenses, 20–45 days apart, increased by %(percent)s%% '
                              '(%(currency)s %(before)s → %(after)s). This pattern does not prove a subscription; '
                              'fixed templates have no price history.') % {
                                'percent': increase.quantize(CENT), 'currency': latest.native_currency,
                                'before': earlier.amount, 'after': latest.amount},
                            (_transaction_source(earlier), _transaction_source(latest))))
    return items


def _price_items(user, as_of, settings, room):
    """Return the ``priceincrease`` items: increases between amounts of a recurring expense that follow each other.

    The amounts of a source are ``Transaction.amount`` before its first
    ``ScheduleAmount`` row and then the amount of each row. An item is a
    row whose effective month is on or after the month of
    ``as_of - WINDOW_DAYS`` (later months included: a planned increase is
    also worth a review), and whose amount is at least
    ``subscription_increase_percent`` above the amount before it. The text
    shows the month and the numbers in the active language; the key does
    not depend on the language.
    """
    if room <= 0:
        return []
    first_month = (as_of - timedelta(days=WINDOW_DAYS)).replace(day=1)
    rows = list(ScheduleAmount.objects.filter(
        user=user, transaction__user=user, transaction__transaction_type='EXPENSE',
        transaction__is_fixed=True, transaction__installments=1,
        transaction__reward_redemption__isnull=True,
    ).select_related('transaction').order_by('transaction_id', 'effective_month', 'pk'))
    by_source = defaultdict(list)
    for row in rows:
        by_source[row.transaction_id].append(row)
    items = []
    for source_rows in by_source.values():
        operation = source_rows[0].transaction
        before_month, before = None, operation.amount
        for row in source_rows:
            if row.effective_month >= first_month and row.amount > before:
                increase = (row.amount / before - 1) * 100
                if increase >= settings.subscription_increase_percent and len(items) < room:
                    url = reverse('transactions:schedule', args=[operation.pk])
                    items.append(ReviewItem(
                        signal_key(PRICE_INCREASE, [operation.pk, before_month, before, row.pk, row.effective_month,
                                                    row.amount, row.updated_at,
                                                    settings.subscription_increase_percent]),
                        PRICE_INCREASE, _('Price increase of a recurring expense'),
                        _('From %(month)s, the amount changes by %(percent)s%% (%(currency)s %(before)s → '
                          '%(after)s). Check that the new amount is correct.') % {
                            'month': capfirst(date_format(row.effective_month, 'F Y')),
                            'percent': number_format(increase.quantize(CENT), 2),
                            'currency': operation.native_currency, 'before': number_format(before, 2),
                            'after': number_format(row.amount, 2)},
                        (ReviewSource(url, operation.title, operation.title, None, True),)))
            before_month, before = row.effective_month, row.amount
    return items


def review_items(user, *, as_of=None, settings=None):
    """Return the ``Review`` of ``user`` on ``as_of`` (today by default).

    ``settings`` is the owner's ``SignalSettings`` (read when None, never
    saved). The list holds at most ``ITEM_LIMIT`` items; a notice tells when
    the limit or the candidate limit applies.
    """
    as_of = as_of or clock.today()
    settings = settings or signal_settings(user)
    notices = []
    items = []
    if settings.duplicates_enabled or settings.subscriptionincrease_enabled:
        items.extend(_pattern_items(user, as_of, settings, notices))
    if settings.subscriptionincrease_enabled:
        items.extend(_price_items(user, as_of, settings, ITEM_LIMIT - len(items)))
    if len(items) >= ITEM_LIMIT:
        notices.append(_('Transaction checks show up to 100 suggestions. Review these records before requesting more.'))
    keys = [item.key for item in items]
    decisions = {row.key: row for row in SignalDecision.objects.filter(user=user, key__in=keys)} if keys else {}
    items = tuple(
        item if item.key not in decisions else ReviewItem(
            item.key, item.kind, item.title, item.explanation, item.sources, decisions[item.key])
        for item in items
    )
    return Review(as_of, items, tuple(notices), settings)

