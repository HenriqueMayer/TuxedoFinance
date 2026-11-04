"""Read-only commitment snapshots and deterministic hypothetical yield."""
from datetime import date
from decimal import Decimal, InvalidOperation, localcontext

from django.core.exceptions import ValidationError
from django.utils import timezone
from django.utils.translation import gettext as _

from banking.models import CardInvoiceCredit, LoyaltyEntry, RewardRedemption
from banking.services import MissingExchangeRate, convert
from core import clock
from sandbox.services import money
from transactions import schedule
from transactions.models import Transaction, attach_schedule_rows


ZERO = Decimal('0')
MAX_MONEY = Decimal('999999999999.99')
MAX_COMMITMENTS = 2000


def _check_snapshot_capacity(rows):
    if len(rows) >= MAX_COMMITMENTS:
        raise ValidationError(_('A snapshot supports at most %(limit)s commitments. Your previous snapshot has been kept.') % {'limit': MAX_COMMITMENTS})


def add_months(month, offset):
    year, index = divmod(month.year * 12 + month.month - 1 + offset, 12)
    return date(year, index + 1, 1)


def _installment_number(item, occurrence):
    """Return the installment number of an occurrence of a transaction with more than one installment.

    ``Occurrence.installment`` is None for a legacy fixed row with more than
    one installment (model validation rejects new ones). Its rows keep the
    offset of the occurrence plus one: the number of months from the first
    month of the schedule, which can be greater than the installment count.
    """
    if occurrence.installment is not None:
        return occurrence.installment[0]
    reference = occurrence.reference_month
    billing = schedule.billing_offset(item.date, occurrence.instrument.closing_day, item.billing_override)
    return schedule.months_between(item.date, reference.year, reference.month) - billing + 1


def commitment_snapshot(user, start_month, *, month_basis="payment_date"):
    """Expand economic sources once, by the requested month basis; never write a ledger.

    Amounts are a BRL planning snapshot at capture time. Missing FX is explicit;
    invoices are not added because their individual economic sources are here.
    """
    end = add_months(start_month, 12)
    captured = clock.today()
    rows = []
    rates = {}

    def append(key, label, amount, currency, due, reference, instrument, kind, installment=''):
        if not start_month <= (reference if month_basis == "reference_month" else due) < end:
            return
        _check_snapshot_capacity(rows)
        if currency not in rates:
            try:
                rates[currency] = convert(user, Decimal('1'), currency, 'BRL', as_of=captured)
            except MissingExchangeRate:
                rates[currency] = None
        converted = money(amount * rates[currency]) if rates[currency] is not None else None
        rows.append({
            'key': key, 'label': label, 'native_amount': str(amount), 'currency': currency,
            'amount': str(converted) if converted is not None else None,
            'payment_date': due.isoformat(), 'reference_month': reference.strftime('%Y-%m'),
            'instrument': instrument, 'kind': kind, 'installment': installment,
            'included': True, 'override': '',
        })

    # Keep the existing iof:<id> identity and scenario overrides after migration.
    # The R4 rows apply through the engine: skipped months have no row, and
    # amount changes and adjustments change the amounts. The row format of
    # stored snapshots does not change.
    transactions = attach_schedule_rows(Transaction.objects.filter(
        user=user, transaction_type='EXPENSE', reward_redemption__isnull=True,
    ).with_schedule_flags().select_related(
        'bank_account__bank', 'debit_card__account__bank', 'credit_card__account__bank',
    ), user_id=user.pk)
    if transactions:
        # The 13 reference months from the month before start_month: a card
        # statement of that month can be due in start_month.
        window = schedule.Window.months(add_months(start_month, -1), add_months(start_month, 11))
        by_id = {item.id: item for item in transactions}
        # The occurrences come in queryset order, then in month order.
        for occurrence in schedule.expand([item.schedule_source() for item in transactions], window):
            item = by_id[occurrence.source_id]
            reference = occurrence.reference_month
            # Stored scenario snapshots and overrides use these row keys:
            # transaction:{pk}:installment:N, transaction:{pk}:recurring:YYYY-MM
            # (the event month) and transaction:{pk}:once.
            if item.is_installment_plan:
                number = _installment_number(item, occurrence)
                identity, kind, installment = f'installment:{number}', 'installment', f'{number}/{item.installments}'
            elif item.is_fixed:
                identity, kind, installment = f'recurring:{occurrence.economic_date:%Y-%m}', 'recurring', ''
            else:
                identity, kind, installment = 'once', 'oneoff', ''
            # The payment date is Occurrence.cash_date: the statement due date
            # for a card. ``end`` exists only for a start month before 9999,
            # so the window ends in November 9999 at the latest and each due
            # date exists (cash_date is not None).
            append(f'transaction:{item.pk}:{identity}', item.title, occurrence.amount,
                   occurrence.currency, occurrence.cash_date, reference, item.payment_label, kind, installment)

    for credit in CardInvoiceCredit.objects.filter(user=user).select_related('card__account__bank'):
        # Scenario overrides remain positive magnitudes. The distinct source
        # kind applies the reduction once without masquerading as income.
        reference = credit.reference_month
        append(f'invoice-credit:{credit.pk}', credit.title, credit.amount,
               credit.card.account.currency, credit.card.due_date_for(reference),
               reference, str(credit.card), 'invoice_credit')

    purchases = LoyaltyEntry.objects.filter(
        user=user, kind=LoyaltyEntry.Kind.PURCHASE, direction=LoyaltyEntry.Direction.CREDIT,
        cash_amount__gt=0,
    ).select_related('funding_account', 'funding_credit_card__account', 'program')
    for item in purchases:
        card = item.funding_credit_card
        account = item.funding_account or card.account
        reference = card.statement_month(item.date) if card else item.date.replace(day=1)
        due = card.due_date_for(reference) if card else item.date
        append(f'points:{item.pk}', _('Points purchase: %(name)s') % {'name': item.program.name},
               item.cash_amount, account.currency, due, reference, account.name, 'oneoff')
    redemptions = RewardRedemption.objects.filter(user=user, iof_amount__gt=0).select_related(
        'iof_account', 'iof_credit_card__account',
    )
    for item in redemptions:
        card = item.iof_credit_card
        account = item.iof_account or card.account
        reference = card.statement_month(item.date) if card else item.date.replace(day=1)
        due = card.due_date_for(reference) if card else item.date
        append(f'iof:{item.pk}', _('Redemption IOF'), item.iof_amount, account.currency,
               due, reference, account.name, 'oneoff')
    return {'user_id': user.pk, 'start_month': start_month.strftime('%Y-%m'), 'currency': 'BRL',
            'month_basis': month_basis, 'captured_at': timezone.now().isoformat(), 'rows': sorted(rows, key=lambda row: (row['payment_date'], row['key']))}


def merge_snapshot(previous, fresh):
    """Preview refreshed sources while retaining exclusions and manual overrides."""
    old = {row['key']: row for row in (previous or {}).get('rows', [])}
    keys = set()
    for row in fresh['rows']:
        keys.add(row['key'])
        before = old.get(row['key'])
        if before:
            row['included'] = before.get('included', True)
            row['override'] = before.get('override', '')
            row['changed'] = row['amount'] != before['amount'] or row['payment_date'] != before['payment_date']
        else:
            row['new'] = True
    for key, row in old.items():
        if key not in keys:
            _check_snapshot_capacity(fresh['rows'])
            fresh['rows'].append({**row, 'source_removed': True})
    fresh['rows'].sort(key=lambda row: (row['payment_date'], row['key']))
    return fresh


def snapshot_total(snapshot, month):
    total = ZERO
    for row in snapshot.get('rows', []):
        if row.get('included') and row[snapshot.get('month_basis', 'payment_date')].startswith(month):
            raw = row.get('override') or row['amount']
            if raw is None:
                raise ValidationError(_('A selected commitment has no exchange rate. Enter a BRL scenario amount or exclude it.'))
            try:
                value = Decimal(raw)
            except InvalidOperation:
                raise ValidationError(_('Enter a valid commitment amount.'))
            if not value.is_finite() or not ZERO <= value <= MAX_MONEY or value.as_tuple().exponent < -2:
                raise ValidationError(_('Commitment amounts must be nonnegative, finite amounts with at most two decimal places.'))
            total += -value if row.get('kind') == 'invoice_credit' else value
    return money(total)


def simulate_yield(*, initial, start_month, months, rate, rate_period, contribution, withdrawal, overrides):
    rows = []
    balance = initial
    total_yield = total_contributions = total_withdrawals = ZERO
    with localcontext() as context:
        context.prec = 36
        monthly_rate = rate / 100
        if rate_period == 'annual':
            monthly_rate = (1 + monthly_rate) ** (Decimal(1) / 12) - 1
        for index in range(months):
            amount_in, amount_out = overrides.get(index, (contribution, withdrawal))
            gain = money(balance * monthly_rate)
            closing = money(balance + gain + amount_in - amount_out)
            if closing < ZERO:
                raise ValidationError(_('Month %(month)s: the withdrawal exceeds the available simulated balance.') % {'month': index + 1})
            if closing > MAX_MONEY:
                raise ValidationError(_('Month %(month)s: the simulated balance exceeds the supported amount.') % {'month': index + 1})
            rows.append({'month': add_months(start_month, index), 'opening': balance, 'yield': gain,
                         'contribution': amount_in, 'withdrawal': amount_out, 'closing': closing})
            balance = closing
            total_yield += gain
            total_contributions += amount_in
            total_withdrawals += amount_out
    return {'rows': rows, 'ending': balance, 'yield': total_yield, 'contributions': total_contributions,
            'capital': initial + total_contributions,
            'withdrawals': total_withdrawals, 'monthly_rate': monthly_rate * 100}
