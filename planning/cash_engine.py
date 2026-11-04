# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Captured cash evidence and bounded, non-persistent cash-flow scenarios.

Bank cash, consumption, transfers, investments and earmarks retain different
meanings. Monthly consumption replacements have no invented payment date.
Capture and calculation never write. Next months captures again on each
request, in memory (decision D4-08); only an explicit save writes a draft.

Package 4.2 moved this engine from ``sandbox/cash_flow.py``, which now only
re-exports the public names (docs/apps/sandbox.md#cash-engine). The results
did not change: ``sandbox/tests/test_cash_engine_move.py`` compares them
with a golden file that was recorded before the move. ``account_checks`` is
an addition: it replays a result for each account and does not change
``calculate_cash_flow``.
"""

from calendar import monthrange
from collections import defaultdict
from copy import deepcopy
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import hashlib
import json

from django.core.exceptions import ValidationError
from django.db.models import Prefetch
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext as _

from accounts.models import UserPreference
from banking.models import (
    BankAccount,
    BankMovement,
    CardInvoice,
    CardInvoiceCredit,
    InvoicePayment,
    LoyaltyEntry,
    RewardRedemption,
)
from banking.services import latest_exchange_rate
from core.currencies import CURRENCIES, DEFAULT_CURRENCY
from queries.availability import reserved_by_source
from queries.sources import OwnedSources
from queries.types import OwnershipError
from transactions import schedule
from transactions.models import Transaction
from transactions.projection_plan import build_projection_plan, loyalty_purchase_source


ZERO = Decimal('0.00')
CENT = Decimal('.01')
MAX_AMOUNT = Decimal('999999999999.99')
MAX_EVENTS = 20000
MAX_ADJUSTMENTS = 100


def _money(value, *, signed=False):
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        raise ValidationError(_('Enter a valid finite amount with at most two decimal places.')) from None
    if (
        not number.is_finite()
        or abs(number) > MAX_AMOUNT
        or number.as_tuple().exponent < -2
        or (not signed and number < ZERO)
    ):
        raise ValidationError(_('Enter a valid finite amount with at most two decimal places.'))
    return number.quantize(CENT, rounding=ROUND_HALF_UP)


def _date(value):
    try:
        parsed = value if type(value) is date else date.fromisoformat(value)
    except (TypeError, ValueError):
        raise ValidationError(_('Enter a complete ISO date.')) from None
    if not 1901 <= parsed.year <= 9988:
        raise ValidationError(_('Dates must be between 1901 and 9988.'))
    return parsed


def _month(value, offset=0):
    year, month = divmod(value.year * 12 + value.month - 1 + offset, 12)
    return date(year, month + 1, 1)


def plan_start(cutoff):
    """First month containing a day after the opening cutoff.

    A month-end cutoff therefore starts with the following month instead of an
    empty partial month. Snapshots without ``start_month`` keep their original
    cutoff-month layout, so saved drafts reopen unchanged.
    """
    return _month(cutoff + timedelta(days=1))


def snapshot_start(snapshot):
    start = snapshot.get('start_month')
    return _date(start) if start else _month(_date(snapshot['cutoff']))


def plan_months(snapshot):
    start = snapshot_start(snapshot)
    return [_month(start, index) for index in range(snapshot['months'])]


def _stamp(value):
    return format(value.quantize(CENT, rounding=ROUND_HALF_UP), 'f')


def _digest(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode()
    ).hexdigest()


def _ownership_error():
    return ValidationError(_('A financial source has inconsistent ownership. Review it before planning.'))


def _owned(user, *objects):
    if any(obj is not None and getattr(obj, 'user_id', None) != user.pk for obj in objects):
        raise _ownership_error()


def _owned_sources(user):
    """Load every owned transaction with shared, owner-checked instruments.

    ``queries.sources.OwnedSources`` loads each account, bank, card and
    category once and attaches them to the sources, with the R4 rows. A
    reference to an object of another user, or a missing instrument, rejects
    the capture with the message of this engine. The capture appends the
    unsaved IOF transactions, so the result is a new list.
    """
    try:
        return list(OwnedSources(user).transactions)
    except OwnershipError:
        raise _ownership_error() from None


def _statement_months(source):
    """Return the first and the last month index that can hold an occurrence of a card source.

    The range can be wider than the occurrences; ``schedule.expand`` decides
    each month. It only lets a statement skip the sources that cannot have an
    amount in it, so the cost of a statement does not grow with the history
    of the card. No statement month is before the month of the source date,
    because the billing offset and the schedule offsets are not negative.
    The last month is the end of the occurrence window through ``date.max``.
    For a legacy fixed row with installments, that window starts
    ``installment_start - 1`` months after the first amount and also ends
    that much later, so it does not end before the last amount. An empty
    window gives no upper limit.
    """
    first, count = schedule.occurrence_window(source, date.max)
    last = schedule.month_index(first) + count - 1 if count else schedule.LAST_MONTH_INDEX
    return schedule.month_index(source.date), last


def capture_snapshot(user, cutoff, months=6, account_ids=None, currency=None):
    """Capture bank cash and pure source projections, without refreshing the DB.

    FX is frozen at capture cutoff for the entire scenario. Future rates and
    automatic cash-pot liquidation are never assumed. Source keys do not depend
    on the existence of a generated movement or invoice row.
    """
    cutoff = _date(cutoff)
    if type(months) is not int or not 1 <= months <= 12:
        raise ValidationError(_('Choose between 1 and 12 months.'))
    if not getattr(user, 'is_authenticated', False) or not user.is_active:
        raise ValidationError(_('Sign in to read your financial sources.'))
    currency = (
        currency
        or UserPreference.objects.filter(user=user).values_list('base_currency', flat=True).first()
        or DEFAULT_CURRENCY
    )
    if currency not in CURRENCIES:
        raise ValidationError(_('Choose a supported currency.'))
    start = plan_start(cutoff)
    end = _month(start, months) - timedelta(days=1)
    if end.year > 9988:
        raise ValidationError(_('Dates must be between 1901 and 9988.'))
    accounts = list(BankAccount.objects.filter(user=user).select_related('bank').order_by('pk'))
    if account_ids is not None:
        if (
            not isinstance(account_ids, (list, tuple))
            or any(type(pk) is not int or pk <= 0 for pk in account_ids)
            or len(set(account_ids)) != len(account_ids)
        ):
            raise ValidationError(_('Select valid owned accounts.'))
        wanted = set(account_ids)
        accounts = [account for account in accounts if account.pk in wanted]
        if {account.pk for account in accounts} != wanted:
            raise ValidationError(_('Select valid owned accounts.'))
    selected = {account.pk: account for account in accounts}
    for account in accounts:
        _owned(user, account, account.bank)
    sources = _owned_sources(user)
    # The normal synchronizer backfills these sources; a capture must not do so.
    for reward in RewardRedemption.objects.filter(
        user=user, iof_amount__gt=0, iof_transaction__isnull=True
    ).select_related('iof_credit_card__account__bank', 'iof_account__bank'):
        if reward.iof_credit_card_id:
            _owned(
                user,
                reward,
                reward.iof_credit_card,
                reward.iof_credit_card.account,
                reward.iof_credit_card.account.bank,
            )
            sources.append(
                Transaction(
                    user=user,
                    title=_('Redemption IOF'),
                    amount=reward.iof_amount,
                    transaction_type='EXPENSE',
                    payment_channel='CREDIT_CARD',
                    credit_card=reward.iof_credit_card,
                    date=reward.date,
                    reward_redemption=reward,
                )
            )
    purchases = list(
        LoyaltyEntry.objects.filter(
            user=user, kind='PURCHASE', funding_credit_card__isnull=False, cash_amount__gt=0
        ).select_related('program', 'funding_credit_card__account__bank')
    )
    for item in purchases:
        _owned(
            user,
            item,
            item.program,
            item.funding_credit_card,
            item.funding_credit_card.account,
            item.funding_credit_card.account.bank,
        )
    credits = list(CardInvoiceCredit.objects.filter(user=user).select_related('category', 'card__account__bank'))
    for item in credits:
        _owned(user, item, item.category, item.card, item.card.account, item.card.account.bank)
    payments = InvoicePayment.objects.select_related('account__bank', 'movement__account__bank')
    invoices = list(
        CardInvoice.objects.filter(user=user)
        .select_related('card__account__bank')
        .prefetch_related(Prefetch('payments', queryset=payments))
    )
    for item in invoices:
        _owned(user, item, item.card, item.card.account, item.card.account.bank)
        for payment in item.payments.all():
            _owned(user, payment, payment.account, payment.account.bank, payment.movement)
            if payment.movement_id:
                _owned(user, payment.movement.account, payment.movement.account.bank)
    plan = build_projection_plan(sources, purchases, credits, invoices, cutoff, end, max_targets=MAX_EVENTS)
    permanent = list(
        BankMovement.objects.filter(user=user, account_id__in=selected, effective_date__lte=end)
        .exclude(source_key__startswith='transaction:')
        .exclude(source_key__startswith='invoice:')
        .select_related(
            'account__bank', 'transfer__source_account__bank', 'transfer__destination_account__bank', 'invoice__card'
        )
    )
    # A legacy movement attached to an owned account must not silently alter its balance.
    if BankMovement.objects.filter(account_id__in=selected).exclude(user=user).exists():
        raise ValidationError(_('A financial source has inconsistent ownership. Review it before planning.'))
    raw = []
    transaction_ids = {item.pk for item in sources if item.pk and not item.reward_redemption_id}
    for key, values in plan['transaction_movements'].items():
        pk = int(key.split(':')[1])
        # Resolve editor URLs only for retained events; most history folds
        # into the opening balance and never needs a link.
        raw.append((key, values, 'scheduled', ('transactions:update', pk) if pk in transaction_ids else ''))
    for key, values in plan['expected_occurrences'].items():
        # A month that waits for its confirmation (R4) is not bank cash yet.
        # As an overdue manual invoice, it never folds into the opening
        # balance: a cash date on or before the cutoff belongs to the first
        # planned month, without a payment day.
        due = values['cash_date']
        raw.append((key, {
            'account_id': values['account_id'], 'direction': values['direction'], 'kind': values['kind'],
            'amount': values['amount'], 'description': values['description'],
            'effective_date': due if due > cutoff else None,
            'month': start.strftime('%Y-%m') if due <= cutoff else due.strftime('%Y-%m'),
        }, 'expected', ('transactions:update', values['transaction_id'])))
    for movement in permanent:
        _owned(user, movement, movement.account, movement.account.bank, movement.transfer, movement.invoice)
        transfer_data = {}
        if movement.transfer_id:
            transfer = movement.transfer
            _owned(
                user,
                transfer.source_account,
                transfer.source_account.bank,
                transfer.destination_account,
                transfer.destination_account.bank,
            )
            transfer_data = {
                'transfer_id': transfer.pk,
                'transfer_internal': transfer.source_account_id in selected
                and transfer.destination_account_id in selected,
                'transfer_fx': {
                    'source': transfer.fx_source_currency,
                    'target': transfer.fx_target_currency,
                    'rate': str(transfer.fx_rate) if transfer.fx_rate is not None else None,
                    'effective_date': transfer.fx_effective_date.isoformat() if transfer.fx_effective_date else None,
                    'status': transfer.fx_snapshot_status,
                },
            }
        raw.append(
            (
                f'movement:{movement.pk}',
                {
                    'account_id': movement.account_id,
                    'direction': movement.direction,
                    'kind': movement.kind,
                    'amount': movement.amount,
                    'effective_date': movement.effective_date,
                    'description': movement.label,
                    **transfer_data,
                },
                'confirmed_payment' if movement.source_key.startswith('invoice-payment:') else 'scheduled',
                reverse('banking:detail', args=[movement.account.bank_id]) + f'#account-row-{movement.account_id}',
            )
        )

    sources_by_card, purchases_by_card, credits_by_key = defaultdict(list), defaultdict(list), defaultdict(list)
    for item in sources:
        if item.is_credit_card:
            sources_by_card[item.credit_card_id].append(item)
    for item in purchases:
        purchases_by_card[item.funding_credit_card_id].append(item)
    for item in credits:
        credits_by_key[(item.card_id, item.reference_month)].append(item)

    engine_sources, statement_occurrences, incurred_cache = {}, {}, {}

    def card_statement(card_id, reference):
        """Return the occurrences of one card statement: transactions, then points purchases.

        The engine sources of a card are built once, when the first of its
        statements needs them. Each statement is expanded once and keeps the
        source order. The sources include the unsaved card IOF transactions
        (source id None); only the card and the month group them.
        """
        key = (card_id, reference)
        if key not in statement_occurrences:
            if card_id not in engine_sources:
                engine_sources[card_id] = [
                    (*_statement_months(source), source)
                    for source in [*(item.schedule_source() for item in sources_by_card[card_id]),
                                   *(loyalty_purchase_source(item) for item in purchases_by_card[card_id])]
                ]
            month = schedule.month_index(reference)
            # A legacy stored invoice can have another day than the first.
            # Transactions count by month there, but points purchases never
            # did, because their rule compared the exact date. The plan builder
            # keeps the same rule for the gross total.
            with_points = reference.day == 1
            card_sources = [
                source for first, last, source in engine_sources[card_id]
                if first <= month <= last and (with_points or source.source_type != schedule.LOYALTY_PURCHASE)
            ]
            statement_occurrences[key] = schedule.expand(card_sources, schedule.Window.months(reference))
        return statement_occurrences[key]

    def incurred_statement(card_id, reference, as_of):
        """Return the part of a statement that has an economic date on or before ``as_of``, less its credits."""
        key = (card_id, reference, as_of)
        if key in incurred_cache:
            return incurred_cache[key]
        # The gross statement rule of the plan builder (schedule.statement_totals),
        # limited to the occurrences with an economic date through as_of.
        # Stored amounts have at most 16 digits, so each Decimal addition is
        # exact: one sum of the transactions and the points purchases equals
        # the two separate sums before the engine.
        incurred = (item for item in card_statement(card_id, reference) if item.economic_date <= as_of)
        amount = schedule.statement_totals(incurred).get((card_id, reference.replace(day=1)), ZERO)
        amount -= sum((item.amount for item in credits_by_key[(card_id, reference)] if item.date <= as_of), ZERO)
        incurred_cache[key] = amount
        return amount

    raw_obligations = []
    for (card_id, reference), entry in plan['invoices'].items():
        if entry['card'].account_id not in selected:
            # Events for unselected accounts are discarded below. Skipping them
            # here avoids rebuilding statement totals for the whole history.
            continue
        stored = entry['invoice']
        source_url = (
            reverse('banking:invoice_detail', args=[stored.pk])
            if stored
            else reverse('banking:card_invoices', args=[card_id])
        )
        key = f'card:{card_id}:invoice:{reference:%Y-%m}'
        payments = list(stored.payments.all()) if stored else []
        paid = sum((payment.amount for payment in payments), ZERO)

        def incurred():
            # Only obligations that remain inside the plan need the incurred
            # amount. Settled history is folded into the opening balance.
            return max(ZERO, incurred_statement(card_id, reference, cutoff) - paid)

        later_payments = sorted(
            (payment for payment in payments if payment.date > end), key=lambda item: (item.date, item.pk)
        )
        if entry['values']['manual_settlement'] and entry['card'].account_id in selected and later_payments:
            # Confirmed future cash keeps its actual date, even outside a
            # historical plan. Preserve the debt that still existed at its end
            # as separate evidence, never a fabricated earlier cash payment.
            outstanding = max(
                ZERO,
                incurred_statement(card_id, reference, end)
                - sum((payment.amount for payment in payments if payment.date <= end), ZERO),
            )
            if outstanding:
                raw_obligations.append(
                    {
                        'source_key': key,
                        'label': _('%(card)s unpaid invoice') % {'card': entry['card'].name},
                        'reference_month': reference.isoformat(),
                        'due_date': entry['values']['due_date'].isoformat(),
                        'as_of': end.isoformat(),
                        'currency': entry['card'].account.currency,
                        'native_amount': outstanding,
                        'source_url': source_url,
                        'settlements': [
                            {'date': payment.date.isoformat(), 'native_amount': payment.amount}
                            for payment in later_payments
                        ],
                    }
                )
        movement = entry['movement_values']
        if movement:
            # The plan stores an automatic settlement without a description.
            # Its event shows the label of the bank page (BankMovement.label).
            movement = {**movement, 'description': BankMovement.invoice_label(entry['card'].name, reference)}
            if movement['effective_date'] <= cutoff or movement['effective_date'] > end:
                # Folded into the opening or outside the period: no obligation
                # evidence is read from this movement.
                raw.append((key, {**movement, 'incurred_amount': ZERO}, 'scheduled', source_url))
                continue
            owed = incurred()
            raw.append(
                (
                    key,
                    {**movement, 'incurred_amount': min(owed, movement['amount'])},
                    'incurred_obligation' if owed else 'scheduled',
                    source_url,
                )
            )
        elif entry['values']['manual_settlement']:
            # All known confirmations keep their own dated cash movements. A
            # later payment must not also remain in the projected obligation.
            remaining = max(ZERO, entry['statement_at_cutoff'] - paid)
            if remaining:
                due = entry['values']['due_date']
                owed = incurred()
                raw.append(
                    (
                        key,
                        {
                            'account_id': entry['card'].account_id,
                            'direction': 'DEBIT',
                            'kind': 'INVOICE',
                            'amount': remaining,
                            'incurred_amount': min(owed, remaining),
                            'effective_date': due if due > cutoff else None,
                            # An overdue amount has no payment day. It
                            # belongs to the first planned month.
                            'month': start.strftime('%Y-%m') if due <= cutoff else due.strftime('%Y-%m'),
                            'description': _('%(card)s unpaid invoice') % {'card': entry['card'].name},
                        },
                        'incurred_obligation' if owed else 'scheduled',
                        source_url,
                    )
                )
    if len(raw) > MAX_EVENTS:
        raise ValidationError(_('This plan has too many cash events. Reduce its accounts or duration.'))
    native_opening = {
        account.pk: (
            account.opening_balance if account.opening_date is None or account.opening_date <= cutoff else ZERO
        )
        for account in accounts
    }
    # Dated opening balances in the future are evidence, not income.
    for account in accounts:
        if account.opening_date and cutoff < account.opening_date <= end and account.opening_balance:
            raw.append(
                (
                    f'account:{account.pk}:opening',
                    {
                        'account_id': account.pk,
                        'direction': 'CREDIT' if account.opening_balance > ZERO else 'DEBIT',
                        'kind': 'ADJUSTMENT',
                        'amount': abs(account.opening_balance),
                        'effective_date': account.opening_date,
                        'description': _('Dated opening balance'),
                    },
                    'scheduled',
                    reverse('banking:detail', args=[account.bank_id]) + f'#account-row-{account.pk}',
                )
            )
    missing, rates = set(), {}

    def converted(amount, native_currency):
        if not amount:
            return ZERO, {
                'source': native_currency,
                'target': currency,
                'rate': None,
                'effective_date': None,
                'cutoff': cutoff.isoformat(),
            }
        if native_currency not in rates:
            if native_currency == currency:
                rates[native_currency] = (Decimal('1'), None, None, False)
            else:
                direct = latest_exchange_rate(user, native_currency, currency, cutoff)
                inverse = None if direct else latest_exchange_rate(user, currency, native_currency, cutoff)
                observation = direct or inverse
                rates[native_currency] = (
                    (direct.rate if direct else Decimal('1') / inverse.rate if inverse else None),
                    observation.effective_date if observation else None,
                    observation.pk if observation else None,
                    bool(inverse),
                )
        rate, effective, identifier, inverse = rates[native_currency]
        if rate is None:
            missing.add(native_currency)
        return (None if rate is None else (amount * rate).quantize(CENT, rounding=ROUND_HALF_UP)), {
            'source': native_currency,
            'target': currency,
            'rate': str(rate) if rate is not None else None,
            'effective_date': effective.isoformat() if effective else None,
            'rate_id': identifier,
            'inverse': inverse,
            'cutoff': cutoff.isoformat(),
        }

    events = []
    for key, values, evidence, source_url in raw:
        account = selected.get(values['account_id'])
        if account is None:
            continue
        incoming = values['direction'] == 'CREDIT'
        amount, day = values['amount'], values['effective_date']
        if day is not None and day <= cutoff:
            native_opening[account.pk] += amount if incoming else -amount
            continue
        if day is not None and day > end:
            continue
        if isinstance(source_url, tuple):
            source_url = reverse(source_url[0], args=[source_url[1]])
        value, fx = converted(amount, account.currency)
        incurred_value, _fx = converted(values.get('incurred_amount', ZERO), account.currency)
        kind = {
            'INCOME': 'income',
            'REWARD': 'income',
            'EXPENSE': 'consumption',
            'INVOICE': 'consumption',
            'TRANSFER': 'transfer',
            'INVESTMENT': 'investment',
        }.get(values['kind'], 'adjustment')
        events.append(
            {
                'source_key': key,
                'label': str(values['description']),
                'date': day.isoformat() if day else None,
                'date_precision': 'day' if day else 'month',
                'month': day.strftime('%Y-%m') if day else values['month'],
                'amount': _stamp(value) if value is not None else None,
                'incurred_amount': _stamp(incurred_value) if incurred_value is not None else None,
                'native_amount': _stamp(amount),
                'currency': account.currency,
                'account_id': account.pk,
                'direction': 'in' if incoming else 'out',
                'cash_class': kind,
                'evidence_kind': evidence,
                'source_url': source_url,
                'fx': fx,
                **{
                    field: values[field]
                    for field in ('transfer_id', 'transfer_internal', 'transfer_fx')
                    if field in values
                },
            }
        )
    named_reserves = reserved_by_source(user, cutoff)['accounts']
    rows, opening, reserve = [], ZERO, ZERO
    for account in accounts:
        native = native_opening[account.pk]
        # This plan owns its explicit account scope. The older monthly-view
        # participation flag must not reserve an otherwise selected account.
        requested = max(account.reserved_amount, named_reserves.get(account.pk, ZERO))
        value, fx = converted(native, account.currency)
        reserved, reserve_fx = converted(requested, account.currency)
        opening += value or ZERO
        reserve += reserved or ZERO
        rows.append(
            {
                'account_id': account.pk,
                'label': account.name,
                'bank': account.bank.name,
                'currency': account.currency,
                'native_balance': _stamp(native),
                'balance': _stamp(value) if value is not None else None,
                'fx': fx,
                'existing_reserve': _stamp(reserved) if reserved is not None else None,
                'reserve_fx': reserve_fx,
                'opening_date_unknown': bool(account.opening_balance and account.opening_date is None),
            }
        )
    obligations_after_end = []
    for obligation in raw_obligations:
        value, fx = converted(obligation['native_amount'], obligation['currency'])
        settlements = []
        for payment in obligation['settlements']:
            payment_value, payment_fx = converted(payment['native_amount'], obligation['currency'])
            settlements.append(
                {
                    **payment,
                    'native_amount': _stamp(payment['native_amount']),
                    'amount': _stamp(payment_value) if payment_value is not None else None,
                    'fx': payment_fx,
                }
            )
        obligations_after_end.append(
            {
                **obligation,
                'native_amount': _stamp(obligation['native_amount']),
                'amount': _stamp(value) if value is not None else None,
                'fx': fx,
                'settlements': settlements,
            }
        )
    snapshot = {
        'schema_version': 1,
        'user_id': user.pk,
        'cutoff': cutoff.isoformat(),
        'start_month': start.isoformat(),
        'end_date': end.isoformat(),
        'months': months,
        'currency': currency,
        'account_ids': sorted(selected),
        'accounts': rows,
        'opening_balance': _stamp(opening),
        'existing_reserve': _stamp(reserve),
        'events': sorted(events, key=lambda item: (item['month'], item['date'] or '', item['source_key'])),
        'obligations_after_end': sorted(obligations_after_end, key=lambda item: (item['due_date'], item['source_key'])),
        'missing_currencies': sorted(missing),
        'complete': not missing,
    }
    snapshot['fingerprint'] = _digest(snapshot)
    snapshot['captured_at'] = timezone.now().isoformat()
    return snapshot


def _scenario_entries(entries, kind, cutoff, end):
    if not isinstance(entries, list) or len(entries) > MAX_ADJUSTMENTS:
        raise ValidationError(_('A plan supports at most 100 adjustments of each kind.'))
    result, identifiers = [], set()
    for index, item in enumerate(entries):
        if not isinstance(item, dict):
            raise ValidationError(_('Invalid scenario adjustment.'))
        identifier = str(item.get('id', index))
        if identifier in identifiers or len(identifier) > 80:
            raise ValidationError(_('Adjustment identifiers must be unique.'))
        identifiers.add(identifier)
        amount = _money(item.get('amount'))
        day = _date(item.get('date'))
        recurrence = item.get('recurrence', 'once')
        label = item.get('label', '')
        if recurrence not in ('once', 'monthly') or not isinstance(label, str) or len(label) > 160:
            raise ValidationError(_('Invalid scenario adjustment.'))
        if day > end or (recurrence == 'once' and day <= cutoff):
            raise ValidationError(
                _('Scenario adjustments must fall after the opening balance date and within the plan.')
            )
        # A salary/reserve schedule may have started before this partial month.
        # Jump arithmetically to the cutoff month; past occurrences already
        # belong to captured cash/reserves and are never replayed as hypotheses.
        first_offset = (
            max(0, (cutoff.year - day.year) * 12 + cutoff.month - day.month) if recurrence == 'monthly' else 0
        )
        for offset in range(first_offset, first_offset + (12 if recurrence == 'monthly' else 1)):
            month = _month(day, offset)
            occurrence = month.replace(day=min(day.day, monthrange(month.year, month.month)[1]))
            if occurrence > end:
                break
            if occurrence <= cutoff:
                continue
            result.append(
                {
                    'source_key': f'scenario:{kind}:{identifier}:{occurrence:%Y-%m}',
                    'label': label,
                    'date': occurrence.isoformat(),
                    'month': occurrence.strftime('%Y-%m'),
                    'amount': amount,
                    'direction': 'in' if kind == 'income' else 'out',
                    'cash_class': kind,
                    'evidence_kind': 'hypothetical',
                }
            )
    return result


def calculate_cash_flow(snapshot, adjustments=None):
    """Calculate monthly carry-forward and dated evidence, never database state."""
    if not isinstance(snapshot, dict) or snapshot.get('schema_version') != 1:
        raise ValidationError(_('Unsupported cash-plan snapshot.'))
    adjustments = {} if adjustments is None else adjustments
    if not isinstance(adjustments, dict):
        raise ValidationError(_('Invalid cash-plan adjustments.'))
    cutoff, end = _date(snapshot['cutoff']), _date(snapshot['end_date'])
    count = snapshot.get('months')
    if type(count) is not int or not 1 <= count <= 12:
        raise ValidationError(_('Invalid cash-plan period.'))
    start = snapshot_start(snapshot)
    if start not in (_month(cutoff), plan_start(cutoff)) or end != _month(start, count) - timedelta(days=1):
        raise ValidationError(_('Invalid cash-plan period.'))
    source_events = snapshot.get('events', [])
    if not isinstance(source_events, list) or len(source_events) > MAX_EVENTS:
        raise ValidationError(_('Invalid cash-plan sources.'))
    by_key = {event['source_key']: event for event in source_events}
    if len(by_key) != len(source_events):
        raise ValidationError(_('Cash-plan source identities must be unique.'))
    excluded = adjustments.get('excluded_source_keys', [])
    if not isinstance(excluded, list) or any(not isinstance(key, str) or key not in by_key for key in excluded):
        raise ValidationError(_('An excluded source no longer belongs to this snapshot. Review the source update.'))
    excluded = set(excluded)
    if any(by_key[key].get('evidence_kind') == 'confirmed_payment' for key in excluded):
        raise ValidationError(_('A confirmed payment cannot be removed by a scenario adjustment.'))
    incomes = adjustments.get('incomes', [])
    for item in incomes if isinstance(incomes, list) else []:
        replacements = item.get('replace_source_keys', []) if isinstance(item, dict) else []
        if not isinstance(replacements, list) or any(
            not isinstance(key, str) or key not in by_key or by_key[key]['cash_class'] != 'income'
            for key in replacements
        ):
            raise ValidationError(_('Choose only captured income sources to replace.'))
        excluded.update(replacements)
    extra = _scenario_entries(incomes, 'income', cutoff, end)
    extra += _scenario_entries(adjustments.get('expenses', []), 'extra_expense', cutoff, end)
    reserve_events = _scenario_entries(adjustments.get('reserves', []), 'reserve', cutoff, end)
    events, missing = [], set(snapshot.get('missing_currencies', []))
    for source in source_events:
        if source['source_key'] in excluded:
            continue
        if source['amount'] is None:
            missing.add(source['currency'])
            continue
        day = _date(source['date']) if source['date'] is not None else None
        if day is not None and not cutoff < day <= end:
            raise ValidationError(_('A source falls outside the captured cash period.'))
        events.append({**source, 'amount': _money(source['amount'])})
    events += extra
    targets = adjustments.get('consumption_targets', {})
    months = [_month(start, index).strftime('%Y-%m') for index in range(count)]
    if not isinstance(targets, dict) or set(targets) - set(months):
        raise ValidationError(_('Choose a month inside the cash plan.'))
    targets = {key: _money(value) for key, value in targets.items() if value not in ('', None)}
    grouped, reserved_by_month = defaultdict(list), defaultdict(list)
    obligations_by_month = defaultdict(lambda: ZERO)
    for event in source_events:
        if event.get('evidence_kind') == 'incurred_obligation' and event.get('incurred_amount') is not None:
            # A scenario can omit a source, but it cannot erase the real debt
            # against which its proposed consumption budget must be compared.
            obligations_by_month[event['month']] += _money(event.get('incurred_amount') or '0')
    for event in events:
        grouped[event['month']].append(event)
    for event in reserve_events:
        reserved_by_month[event['month']].append(event)
    balance = _money(snapshot['opening_balance'], signed=True)
    requested = _money(snapshot['existing_reserve'])
    rows, daily, warnings = [], [], []
    if missing:
        warnings.append(_('Some captured amounts have no exchange rate. Totals are partial.'))
    if any(row.get('opening_date_unknown') for row in snapshot.get('accounts', [])):
        warnings.append(_('Some accounts have an undated opening balance.'))
    if snapshot.get('obligations_after_end'):
        warnings.append(
            _(
                'Some invoice debt was still open at the plan end. Its later confirmed payments remain outside this cash period.'
            )
        )
    for month in months:
        month_events = sorted(grouped[month], key=lambda item: (item['date'] or '', item['source_key']))
        row = {
            'month': month,
            'opening': balance,
            'income': ZERO,
            'consumption': ZERO,
            'confirmed_consumption': ZERO,
            'extra_expenses': ZERO,
            'other_inflow': ZERO,
            'other_outflow': ZERO,
            'transfer_fx_difference': ZERO,
            'obligation_total': obligations_by_month[month],
            'events': month_events,
            'warnings': [],
        }
        internal_transfers = defaultdict(list)
        for event in month_events:
            amount, kind = event['amount'], event['cash_class']
            if kind == 'income' and event['direction'] == 'in':
                row['income'] += amount
            elif kind == 'consumption' and event['direction'] == 'out':
                if event['evidence_kind'] == 'confirmed_payment':
                    row['confirmed_consumption'] += amount
                else:
                    row['consumption'] += amount
            elif kind == 'extra_expense':
                row['extra_expenses'] += amount
            else:
                row['other_inflow' if event['direction'] == 'in' else 'other_outflow'] += amount
            if kind == 'transfer' and event.get('transfer_internal'):
                internal_transfers[event['transfer_id']].append(event)
        for pair in internal_transfers.values():
            if len(pair) == 2 and {event['direction'] for event in pair} == {'in', 'out'}:
                # These native legs already belong to the other cash flows.
                # Their reference-rate difference is explanatory attribution,
                # never additional income, expense or a third cash movement.
                row['transfer_fx_difference'] += sum(
                    (event['amount'] if event['direction'] == 'in' else -event['amount'] for event in pair), ZERO
                )
        baseline = row['consumption']
        pending = targets.get(month, baseline)
        row['consumption'] = row['confirmed_consumption'] + pending
        row['consumption_baseline'] = baseline
        row['consumption_adjustment'] = pending - baseline
        row['consumption_target_applied'] = month in targets
        # Replacing a month declares a total, not its dates. Equal totals and
        # explicit zero must not silently reuse the captured payment schedule.
        row['daily_complete'] = (
            not missing and not row['consumption_target_applied'] and all(event['date'] for event in month_events)
        )
        row['obligation_gap'] = max(ZERO, row['obligation_total'] - pending)
        if row['obligation_gap']:
            row['warnings'].append(_('This scenario does not cover all recorded invoice obligations.'))
        if row['consumption_target_applied']:
            row['warnings'].append(
                _('The monthly consumption adjustment has no payment date. Daily cash availability is incomplete.')
            )
        if any(event['date'] is None for event in month_events):
            row['warnings'].append(
                _('An overdue invoice has no confirmed future payment date. Daily cash availability is incomplete.')
            )
        day_balance = balance
        by_day = defaultdict(list)
        for event in month_events:
            by_day[event['date']].append(event)
        minimum = balance if row['daily_complete'] else None
        # A negative opening is already a shortage at the cutoff itself.
        first_shortage = (
            (cutoff.isoformat() if month == months[0] else month + '-01')
            if row['daily_complete'] and balance < ZERO
            else None
        )
        for day in sorted(by_day, key=lambda value: value or ''):
            dated_events = by_day[day]
            day_balance += sum(
                (event['amount'] if event['direction'] == 'in' else -event['amount'] for event in dated_events), ZERO
            )
            if row['daily_complete']:
                minimum = min(minimum, day_balance)
                if first_shortage is None and day_balance < ZERO:
                    first_shortage = day
            # Sources have calendar dates, not intraday execution times. Every
            # source on a date therefore shows the same end-of-day cash value.
            for event in dated_events:
                daily.append(
                    {
                        **event,
                        'balance': day_balance if row['daily_complete'] else None,
                        'daily_complete': bool(row['daily_complete']),
                    }
                )
        balance += (
            row['income'] + row['other_inflow'] - row['consumption'] - row['extra_expenses'] - row['other_outflow']
        )
        if abs(balance) > MAX_AMOUNT:
            raise ValidationError(_('The projected balance exceeds the supported amount.'))
        requested += sum((event['amount'] for event in reserved_by_month[month]), ZERO)
        reserved = min(requested, max(balance, ZERO))
        row.update(
            closing=balance,
            reserve_requested=requested,
            reserved=reserved,
            reserve_shortfall=requested - reserved,
            available=balance - reserved,
            reserve_events=reserved_by_month[month],
            daily_complete=bool(row['daily_complete']),
            minimum_daily_cash=minimum,
            first_shortage_date=first_shortage,
            complete=not missing,
        )
        row['month_start'] = _month(_date(month + '-01'))
        rows.append(row)
    shortages = [row['first_shortage_date'] for row in rows if row['first_shortage_date']]
    complete_minimums = [row['minimum_daily_cash'] for row in rows if row['minimum_daily_cash'] is not None]
    summary = {
        'final_month': rows[-1]['month_start'],
        'closing': balance,
        'available': rows[-1]['available'],
        'first_shortage_date': min(shortages) if shortages else None,
        'lowest_daily_cash': min(complete_minimums) if complete_minimums else None,
        # Negative available money, uncovered known invoices or uncovered reserves.
        'attention_months': [
            row['month_start']
            for row in rows
            if row['available'] < ZERO or row['obligation_gap'] or row['reserve_shortfall']
        ],
        'incomplete_daily': not all(row['daily_complete'] for row in rows),
    }
    return {
        'months': rows,
        'summary': summary,
        'daily': daily,
        'currency': snapshot['currency'],
        'cutoff': cutoff,
        'end_date': end,
        'closing': balance,
        'available': rows[-1]['available'],
        'complete': not missing,
        'daily_complete': all(row['daily_complete'] for row in rows),
        'missing_currencies': sorted(missing),
        'warnings': warnings,
        'obligations_after_end': deepcopy(snapshot.get('obligations_after_end', [])),
        'excluded_source_keys': sorted(excluded),
        'fingerprint': snapshot.get('fingerprint', ''),
    }


def compare_snapshots(old, new):
    """Compare source identity, amounts, opening/reserve/FX and account scope.

    Capture timestamps are intentionally excluded, so checking fresh sources
    never changes a draft or reports a false financial update.
    """
    before = {row['source_key']: row for row in old.get('events', [])}
    after = {row['source_key']: row for row in new.get('events', [])}
    changes = [
        {'source_key': key, 'before': before[key], 'after': after[key]}
        for key in sorted(before.keys() & after.keys())
        if before[key] != after[key]
    ]
    fields = (
        'accounts',
        'account_ids',
        'opening_balance',
        'existing_reserve',
        'currency',
        'cutoff',
        'end_date',
        'months',
        'missing_currencies',
        'obligations_after_end',
    )
    context = [
        {'field': key, 'before': old.get(key), 'after': new.get(key)} for key in fields if old.get(key) != new.get(key)
    ]
    added = [after[key] for key in sorted(after.keys() - before.keys())]
    removed = [before[key] for key in sorted(before.keys() - after.keys())]
    return {
        'added': added,
        'changed': changes,
        'removed': removed,
        'context_changed': context,
        'has_changes': bool(added or changes or removed or context),
    }


@dataclass(frozen=True)
class AccountCheck:
    """The cash of one account in one month of a calculated plan (``account_checks``).

    Amounts are in the plan currency. ``earmark`` is the part of the closing
    cash that the requested reserves of the account hold:
    ``min(requested, max(closing, 0))``. ``available`` is ``closing - earmark``.
    ``lowest``, ``first_shortage_date`` and ``first_shortage_amount`` come from
    the end-of-day cash of the account; they are ``None`` when the daily path of
    the month is incomplete. An account without an exchange rate for its
    opening balance or reserve is incomplete: its amounts are ``None``.
    """

    account_id: int
    label: str
    opening: Decimal | None
    closing: Decimal | None
    earmark: Decimal | None
    available: Decimal | None
    lowest: Decimal | None
    first_shortage_date: date | None
    first_shortage_amount: Decimal | None
    daily_complete: bool
    complete: bool


def _signed(event):
    return event['amount'] if event['direction'] == 'in' else -event['amount']


def _default_account(rows, default_account_id):
    if default_account_id is not None:
        if default_account_id not in {row['account_id'] for row in rows}:
            raise ValidationError(_('Select valid owned accounts.'))
        return default_account_id
    known = [row for row in rows if row['balance'] is not None] or rows
    # The account with the most cash at the cutoff; the lower key on a tie.
    return max(known, key=lambda row: (_money(row['balance'] or '0', signed=True), -row['account_id']))['account_id']


def account_checks(snapshot, result, *, default_account_id=None):
    """Replay a ``calculate_cash_flow`` result for each account of its snapshot.

    Return a dictionary from each month (``YYYY-MM``) to a tuple of
    ``AccountCheck``, in the account order of the snapshot. The function is
    pure and does not change ``result``.

    Captured events keep their account. Scenario events (incomes, extra
    expenses and reserve additions) have no account: they belong to
    ``default_account_id``. Without it, they belong to the account with the
    most cash at the cutoff. A monthly consumption target replaces the pending
    consumption of the month in that account too, because a target has no
    account and no date. The closing cash of all accounts adds up to the
    closing of the month. The earmarks are limited per account, so their sum
    can be less than the reserve of the month (``reserved``), which the engine
    limits against the total cash.
    """
    rows = snapshot.get('accounts', [])
    months = result['months']
    if not rows:
        return {row['month']: () for row in months}
    default = _default_account(rows, default_account_id)
    order = [row['account_id'] for row in rows]
    complete = {
        row['account_id']: row['balance'] is not None and row.get('existing_reserve') is not None for row in rows
    }
    balances = {row['account_id']: _money(row['balance'] or '0', signed=True) for row in rows}
    requested = {row['account_id']: _money(row.get('existing_reserve') or '0') for row in rows}
    cutoff = result['cutoff']
    checks = {}
    for index, row in enumerate(months):
        target = row['consumption_target_applied']
        changes = defaultdict(lambda: ZERO)
        by_day = defaultdict(lambda: defaultdict(lambda: ZERO))
        for event in row['events']:
            if (target and event['cash_class'] == 'consumption' and event['direction'] == 'out'
                    and event['evidence_kind'] != 'confirmed_payment'):
                continue  # The monthly target replaces this pending consumption.
            account = event.get('account_id', default)
            account = account if account in balances else default
            changes[account] += _signed(event)
            by_day[event['date']][account] += _signed(event)
        if target:
            changes[default] -= row['consumption'] - row['confirmed_consumption']
        for event in row['reserve_events']:
            requested[default] += event['amount']
        month_checks = []
        for account in order:
            opening = balances[account]
            closing = opening + changes[account]
            balances[account] = closing
            earmark = min(requested[account], max(closing, ZERO))
            daily = bool(row['daily_complete']) and complete[account]
            lowest = shortage_day = shortage_amount = None
            if daily:
                lowest = running = opening
                if opening < ZERO:
                    # A negative opening is already a shortage at the cutoff itself.
                    shortage_day = cutoff if index == 0 else row['month_start']
                    shortage_amount = opening
                for day in sorted(day for day in by_day if account in by_day[day]):
                    running += by_day[day][account]
                    lowest = min(lowest, running)
                    if shortage_day is None and running < ZERO:
                        shortage_day, shortage_amount = _date(day), running
            known = complete[account]
            month_checks.append(AccountCheck(
                account_id=account,
                label=next(item['label'] for item in rows if item['account_id'] == account),
                opening=opening if known else None,
                closing=closing if known else None,
                earmark=earmark if known else None,
                available=closing - earmark if known else None,
                lowest=lowest,
                first_shortage_date=shortage_day,
                first_shortage_amount=shortage_amount,
                daily_complete=daily,
                complete=known,
            ))
        checks[row['month']] = tuple(month_checks)
    return checks
