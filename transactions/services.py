from decimal import Decimal

from django.db import transaction
from django.db.models import Q

from banking.models import BankMovement, CardInvoice, CardInvoiceCredit, LoyaltyEntry, RewardRedemption
from core import clock
from transactions.models import LedgerSyncState, Transaction
from transactions.projection import projection_horizon, validate_occurrences
from transactions.projection_plan import build_projection_plan
from banking.services import sync_redemption_iof_transaction


ZERO = Decimal('0.00')

# Increase this number in a change that makes the synchronization derive other
# rows from unchanged inputs, for example a new due-date or settlement rule. A
# state recorded by other rules is not current, so the next page load of each
# user synchronizes once (docs/apps/transactions.md#synchronization-state).
LEDGER_RULES_VERSION = 1


def _sources(user):
    return Transaction.objects.filter(user=user).select_related(
        'bank_account__bank', 'debit_card__account__bank', 'credit_card__account__bank',
    )


def _save_derived_changes(instance, values):
    """Keep a projection's identity and timestamp when its source is unchanged."""
    changed = []
    for field, value in values.items():
        if getattr(instance, field) != value:
            setattr(instance, field, value)
            changed.append(field)
    if changed:
        instance.save(update_fields=[*changed, 'updated_at'])
    return instance


def _project_movement(user, existing, source_key, values):
    movement = existing.get(source_key)
    if movement is None:
        movement = BankMovement.objects.create(user=user, source_key=source_key, **values)
        existing[source_key] = movement
        return movement
    return _save_derived_changes(movement, values)


def ensure_ledger_current(user):
    """Synchronize the ledger for a page load only when it is not current.

    The ledger is current when its ``LedgerSyncState`` records a
    synchronization as of today in the financial time zone, by the current
    ``LEDGER_RULES_VERSION``, with a horizon that reaches
    ``projection_horizon(today)``. Then this call issues one SELECT and no
    write. Otherwise it calls ``sync_user_ledger(user)``. Return True when the
    call synchronized.
    """
    today = clock.today()
    state = LedgerSyncState.objects.filter(user=user).values_list(
        'synced_on', 'horizon_end', 'rules_version').first()
    if state is not None:
        synced_on, horizon_end, rules_version = state
        if (synced_on == today and rules_version == LEDGER_RULES_VERSION
                and horizon_end is not None and horizon_end >= projection_horizon(today)):
            return False
    sync_user_ledger(user)
    return True


def mark_ledger_stale(user_id):
    """Make the next page load of the user synchronize the ledger.

    One UPDATE; a user without a state row needs no change, because a missing
    state is stale too. The ledger-input signal receivers in
    ``transactions.ledger_state`` call this in the transaction of the change.
    """
    LedgerSyncState.objects.filter(user_id=user_id, synced_on__isnull=False).update(synced_on=None)


def _record_sync_state(user, through_date, horizon):
    # Only a synchronization as of today makes the ledger current. A
    # synchronization as of another date, for example demo seeding, leaves it
    # stale, so the next page load synchronizes as of today. Compare before
    # the write: a repeated synchronization keeps its "no unchanged writes"
    # property. This runs last, after the writes of the synchronization, which
    # can mark the ledger stale (the IOF backfill saves a Transaction).
    synced_on = through_date if through_date == clock.today() else None
    values = {'synced_on': synced_on, 'horizon_end': horizon, 'rules_version': LEDGER_RULES_VERSION}
    recorded = LedgerSyncState.objects.filter(user=user).values(*values).first()
    if recorded is None:
        LedgerSyncState.objects.create(user=user, **values)
    elif recorded != values:
        LedgerSyncState.objects.filter(user=user).update(**values)


def sync_user_ledger(user, through_date=None, projection_months=12):
    """Idempotently project transactions into account movements and invoices.

    The synchronization also records its date and horizon in
    ``LedgerSyncState`` (see ``ensure_ledger_current``).
    """
    through_date = through_date or clock.today()
    horizon = projection_horizon(through_date, projection_months)
    # Reject legacy/direct-ORM workloads before acquiring SQLite's writer.
    # Existing callers may already own an atomic source mutation; it rolls back
    # if this guard fails, and no derived projection is partially reconciled.
    # Only fixed schedules can exceed the occurrence budget. This pass needs
    # their calendar fields, not every account/bank object in the full history.
    preflight = Transaction.objects.filter(user=user, is_fixed=True).select_related('credit_card').only(
        'id', 'user_id', 'date', 'payment_channel', 'credit_card_id', 'installments',
        'installment_start', 'billing_override', 'is_fixed', 'fixed_until',
        'credit_card__closing_day',
    )
    for item in preflight.iterator(chunk_size=500):
        validate_occurrences(item, horizon)
    return _sync_user_ledger(user, through_date, horizon)


@transaction.atomic
def _sync_user_ledger(user, through_date, horizon):
    transactions = list(_sources(user).select_for_update())
    # Recheck locked source state before even backfilling legacy IOF expenses.
    for item in transactions:
        validate_occurrences(item, horizon)
    # Legacy sources and direct ORM imports gain the same derived expense.
    redemptions = list(RewardRedemption.objects.filter(
        user=user, iof_amount__gt=ZERO, iof_transaction__isnull=True,
    ))
    for redemption in redemptions:
        sync_redemption_iof_transaction(redemption)
    if redemptions:
        transactions = list(_sources(user).select_for_update())
    # Reconcile actual source values on every call rather than trusting a
    # timestamp cache: direct ORM imports and changes to card dates also count.
    existing_movements = {
        movement.source_key: movement
        for movement in BankMovement.objects.select_for_update().filter(user=user).filter(
            Q(source_key__startswith='transaction:') | Q(source_key__startswith='invoice:')
        )
    }

    loyalty_purchases = list(
        LoyaltyEntry.objects.filter(
            user=user,
            kind=LoyaltyEntry.Kind.PURCHASE,
            funding_credit_card__isnull=False,
            cash_amount__gt=ZERO,
        ).select_related('funding_credit_card')
    )
    invoice_credits = list(CardInvoiceCredit.objects.select_for_update().filter(
        user=user,
    ).select_related('card__account'))
    existing = list(
        CardInvoice.objects.select_for_update().filter(user=user)
        .select_related('card__account').prefetch_related('payments')
    )
    plan = build_projection_plan(
        transactions, loyalty_purchases, invoice_credits, existing, through_date, horizon,
    )
    desired_keys = set(plan['transaction_movements'])
    for source_key, values in plan['transaction_movements'].items():
        _project_movement(user, existing_movements, source_key, values)
    stale_transaction_ids = [
        movement.pk for key, movement in existing_movements.items()
        if key.startswith('transaction:') and key not in desired_keys
    ]
    if stale_transaction_ids:
        BankMovement.objects.filter(user=user, pk__in=stale_transaction_ids).delete()

    desired_invoice_keys = set()
    for (card_id, reference_month), target in plan['invoices'].items():
        invoice = target['invoice']
        values = target['values']
        if invoice is None:
            invoice = CardInvoice(user=user, card=target['card'], reference_month=reference_month, **values)
            invoice.save()
        else:
            _save_derived_changes(invoice, values)
        if target['movement_values'] is not None:
            source_key = f'invoice:{invoice.pk}'
            desired_invoice_keys.add(source_key)
            _project_movement(user, existing_movements, source_key,
                              {**target['movement_values'], 'invoice_id': invoice.pk})

    stale_ids = [invoice.pk for invoice in existing
                 if (invoice.card_id, invoice.reference_month) not in plan['retained_invoice_keys']]
    if stale_ids:
        BankMovement.objects.filter(user=user, invoice_id__in=stale_ids).delete()
        CardInvoice.objects.filter(user=user, pk__in=stale_ids).delete()
    stale_invoice_movement_ids = [
        movement.pk for key, movement in existing_movements.items()
        if key.startswith('invoice:') and key not in desired_invoice_keys
    ]
    if stale_invoice_movement_ids:
        BankMovement.objects.filter(user=user, pk__in=stale_invoice_movement_ids).delete()
    _record_sync_state(user, through_date, horizon)
