# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Cash available for planning (docs/apps/queries.md#methods).

Package 2.4 (R7) moved the availability rules here from ``banking.services``
and the named-reserve read from ``planning.services``. Two forms of one
calculation are available:

- ``get_planning_availability`` returns a dict with model instances in its
  rows. The bank pages and ``planning.monthly`` render these rows.
- ``availability`` returns the typed ``Availability`` result through
  ``FinanceReader.availability()``. New callers use this form.

Terms:

- A *cash pot* is a monetary position of a monthly-cash investment product.
- The *reserve* of an account is the larger of its legacy reserved amount
  and its named goal allocations, limited to its positive balance. An account
  or a pot outside planning reserves all of its positive balance.
- The *shortfall* is the part of a reserve that the positive balance does
  not cover.

Row amounts are native. ``*_value`` fields and the totals are in the base
currency, rounded to cents by the banking rule; a value without a rate is
None and its currency is in ``completeness.missing_currencies``.
"""
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from django.db.models import Sum

from accounts.models import UserPreference
from banking.services import ConversionContext, MissingExchangeRate, account_balances
from core import clock
from investments.models import PositionPlanningSetting
from investments.services import get_monthly_cash_positions
from planning.models import GoalAllocation

from queries.types import Completeness, Money, OwnershipError, RecordText, Result


ZERO = Decimal('0.00')


def reserved_by_source(user, as_of=None):
    """Declared native reserves, keyed by account pk or (product pk, asset pk).

    Allocations are named portions of an existing reserve, not another debit:
    account callers use max(legacy reserve, these totals). Past reads exclude
    allocations created later, but edits are current records, not historical
    reserve snapshots. Consumers must cap backing at real positive balances.
    """
    rows = GoalAllocation.objects.filter(user=user, goal__user=user, goal__is_archived=False)
    if as_of is not None:
        rows = rows.filter(created_at__date__lte=as_of, goal__created_at__date__lte=as_of)
    accounts = dict(rows.filter(bank_account__isnull=False).values('bank_account_id').annotate(total=Sum('amount')).values_list('bank_account_id', 'total'))
    pots = {(row['product_id'], row['asset_id']): row['total'] for row in rows.filter(product__isnull=False).values('product_id', 'asset_id').annotate(total=Sum('amount'))}
    return {'accounts': accounts, 'cash_pots': pots}


def get_planning_availability(user, as_of=None, *, conversion=None):
    """Cash usable for planning, without changing balances or hiding deficits.

    Row amounts are native currency; aggregate amounts are in the user's base
    currency. Missing conversions remain None in rows and are flagged explicitly.
    The caller owns ledger synchronization; this calculation never writes it.
    """
    as_of = as_of or clock.today()
    if conversion is None:
        # This read service also works before a preference row is initialized.
        base = UserPreference.objects.filter(user=user).values_list('base_currency', flat=True).first() or 'BRL'
        conversion = ConversionContext(user, base_currency=base)
    else:
        conversion.check_user(user)
        base = conversion.base_currency
    named_reserves = reserved_by_source(user, as_of)
    missing = set()
    rates = {}

    def in_base(amount, currency):
        if not amount:
            return ZERO
        if currency not in rates:
            try:
                rates[currency] = conversion.convert(Decimal('1'), currency, as_of=as_of)
            except MissingExchangeRate:
                rates[currency] = None
                missing.add(currency)
        return None if rates[currency] is None else (amount * rates[currency]).quantize(Decimal('0.01'))

    result = {
        'as_of': as_of, 'base_currency': base, 'account_rows': [], 'cash_pots': [],
        'bank_total': ZERO, 'pot_total': ZERO, 'reserved_total': ZERO,
        'available_total': ZERO, 'reserve_shortfall': ZERO,
    }
    for row in account_balances(user, as_of):
        account, balance = row['account'], row['balance']
        positive = max(balance, ZERO)
        named = named_reserves['accounts'].get(account.pk, ZERO)
        # Named goals label the existing reserve rather than reserving it twice.
        requested = max(account.reserved_amount, named)
        reserved = min(requested, positive) if account.planning_enabled else positive
        shortfall = max(requested - positive, ZERO) if account.planning_enabled else ZERO
        row.update(currency=account.currency, reserved=reserved, available=balance-reserved, shortfall=shortfall)
        for key, total_key in (
            ('balance', 'bank_total'), ('reserved', 'reserved_total'),
            ('shortfall', 'reserve_shortfall'),
        ):
            value = in_base(row[key], account.currency)
            row[f'converted_{key}'] = value
            if value is not None:
                result[total_key] += value
        row['converted_available'] = (
            None if row['converted_balance'] is None
            else row['converted_balance'] - row['converted_reserved']
        )
        if row['converted_available'] is not None:
            result['available_total'] += row['converted_available']
        result['account_rows'].append(row)
    position_settings = {
        (setting.product_id, setting.asset_id): setting.planning_enabled
        for setting in PositionPlanningSetting.objects.filter(
            user=user, product__user=user, asset__user=user)
    }
    for row in get_monthly_cash_positions(user, as_of):
        row['planning_enabled'] = position_settings.get((row['product'].pk, row['asset'].pk), True)
        requested = named_reserves['cash_pots'].get((row['product'].pk, row['asset'].pk), ZERO)
        positive = max(row['balance'], ZERO)
        row['reserved'] = min(requested, positive) if row['planning_enabled'] else positive
        row['available'] = row['balance'] - row['reserved']
        row['shortfall'] = max(requested - positive, ZERO) if row['planning_enabled'] else ZERO
        row['base_balance'] = in_base(row['balance'], row['currency'])
        row['base_reserved'] = in_base(row['reserved'], row['currency'])
        row['base_shortfall'] = in_base(row['shortfall'], row['currency'])
        row['base_available'] = (
            None if row['base_balance'] is None
            else row['base_balance'] - row['base_reserved']
        )
        if row['base_balance'] is not None:
            result['pot_total'] += row['base_balance']
            result['reserved_total'] += row['base_reserved']
            result['reserve_shortfall'] += row['base_shortfall']
            result['available_total'] += row['base_available']
        result['cash_pots'].append(row)
    result['included_account_rows'] = [row for row in result['account_rows'] if row['account'].planning_enabled]
    result['reserved_account_rows'] = [row for row in result['account_rows'] if not row['account'].planning_enabled]
    result['included_cash_pots'] = [row for row in result['cash_pots'] if row['planning_enabled']]
    result['reserved_cash_pots'] = [row for row in result['cash_pots'] if not row['planning_enabled']]
    result['missing_currencies'] = sorted(missing)
    return result


@dataclass(frozen=True, slots=True)
class AvailableAccount(Result):
    """The planning availability of one bank account."""

    account_id: int
    bank_name: RecordText
    account_name: RecordText
    currency: str
    planning_enabled: bool
    balance: Money
    reserved: Money
    available: Money
    shortfall: Money
    balance_value: Money | None
    reserved_value: Money | None
    available_value: Money | None
    shortfall_value: Money | None


@dataclass(frozen=True, slots=True)
class CashPot(Result):
    """The planning availability of one monthly-cash position (product and asset)."""

    product_id: int
    asset_id: int
    bank_name: RecordText
    product_name: RecordText
    asset_name: RecordText
    currency: str
    planning_enabled: bool
    balance: Money
    reserved: Money
    available: Money
    shortfall: Money
    balance_value: Money | None
    reserved_value: Money | None
    available_value: Money | None
    shortfall_value: Money | None


@dataclass(frozen=True, slots=True)
class Availability(Result):
    """The cash available for planning on ``as_of``.

    - ``available_total``: the legacy total, bank accounts and cash pots.
    - ``available_bank``: the available amount of the bank accounts.
    - ``redeemable_pots``: the available amount of the cash pots (A4).

    ``available_total`` equals ``available_bank + redeemable_pots``, because
    each term is in cents.
    """

    as_of: date
    accounts: tuple
    cash_pots: tuple
    bank_total: Money
    pot_total: Money
    reserved_total: Money
    reserve_shortfall: Money
    available_total: Money
    available_bank: Money
    redeemable_pots: Money
    completeness: Completeness


def _value(amount, currency):
    return None if amount is None else Money(amount, currency)


def availability(reader, as_of=None):
    """Return the ``Availability`` on ``as_of`` (today by default).

    Each field equals ``get_planning_availability(user, as_of,
    conversion=reader.conversion)``. That function loads its own rows; this
    function checks that each row and its bank belong to the owner, and
    refuses the movements that ``balances`` refuses (Q13).
    """
    user = reader.user
    as_of = reader.today if as_of is None else as_of
    if type(as_of) is not date:
        raise TypeError('as_of must be a date.')
    reader.daily_balances.check_movement_owners()
    data = get_planning_availability(user, as_of, conversion=reader.conversion)
    base = reader.base_currency
    accounts = []
    unknown = []
    available_bank = ZERO
    for row in data['account_rows']:
        account = row['account']
        if account.user_id != user.pk or account.bank.user_id != user.pk:
            raise OwnershipError()
        if account.opening_date is None and account.opening_balance:
            unknown.append(account.pk)
        native = account.currency
        accounts.append(AvailableAccount(
            account.pk, RecordText(account.bank.name), RecordText(account.name), native,
            account.planning_enabled,
            Money(row['balance'], native), Money(row['reserved'], native),
            Money(row['available'], native), Money(row['shortfall'], native),
            _value(row['converted_balance'], base), _value(row['converted_reserved'], base),
            _value(row['converted_available'], base), _value(row['converted_shortfall'], base),
        ))
        if row['converted_available'] is not None:
            available_bank += row['converted_available']
    pots = []
    redeemable = ZERO
    for row in data['cash_pots']:
        product, asset = row['product'], row['asset']
        if product.user_id != user.pk or asset.user_id != user.pk or product.bank.user_id != user.pk:
            raise OwnershipError()
        native = row['currency']
        pots.append(CashPot(
            product.pk, asset.pk, RecordText(product.bank.name), RecordText(product.name), RecordText(asset.name),
            native, row['planning_enabled'],
            Money(row['balance'], native), Money(row['reserved'], native),
            Money(row['available'], native), Money(row['shortfall'], native),
            _value(row['base_balance'], base), _value(row['base_reserved'], base),
            _value(row['base_available'], base), _value(row['base_shortfall'], base),
        ))
        # get_planning_availability adds a pot to the totals only when its balance has a rate.
        if row['base_balance'] is not None:
            redeemable += row['base_available']
    return Availability(
        as_of, tuple(accounts), tuple(pots),
        Money(data['bank_total'], base), Money(data['pot_total'], base), Money(data['reserved_total'], base),
        Money(data['reserve_shortfall'], base), Money(data['available_total'], base),
        Money(available_bank, base), Money(redeemable, base),
        Completeness(data['missing_currencies'], unknown),
    )
