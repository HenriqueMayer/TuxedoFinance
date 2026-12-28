"""Investment ledger synchronization and portfolio aggregation."""

from dataclasses import dataclass
from decimal import Decimal
from uuid import uuid4

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q
from django.utils.translation import gettext as _

from banking.models import BankMovement
from banking.services import create_movement
from investments.models import Asset, Investment, InvestmentProduct, PositionPlanningSetting

ZERO = Decimal("0.00")
CENTS = Decimal("0.01")
YIELD_INPUT_ENDING_BALANCE = "ENDING_BALANCE"
YIELD_INPUT_AMOUNT = "YIELD_AMOUNT"


@transaction.atomic
def create_guided_investment(user, values):
    """Create owned configuration/opening evidence together, never a cash debit."""
    from django.contrib.auth import get_user_model

    from banking.models import Bank

    get_user_model().objects.select_for_update().get(pk=user.pk)
    if values["new_institution"]:
        bank = Bank(user=user, name=values["institution_name"])
        bank.full_clean()
        bank.save()
    else:
        bank = Bank.objects.get(user=user, pk=values["institution"].pk)
    product = InvestmentProduct(
        user=user, bank=bank, name=values["name"], purpose=values["purpose"]
    )
    product.full_clean()
    product.save()
    asset = Asset(
        user=user,
        name=values["name"],
        code=values["code"] or f"APP-{uuid4().hex[:12].upper()}",
        asset_class=values.get("asset_class") or Asset.AssetClass.OTHER,
        valuation_mode=values["valuation_mode"],
        opening_product=product,
        opening_balance=values["opening_balance"],
        opening_quantity=values["opening_quantity"],
        opening_unit_price=values["opening_unit_price"],
        opening_date=values["opening_date"],
    )
    asset.full_clean()
    asset.save()
    if product.purpose == InvestmentProduct.Purpose.MONTHLY_CASH:
        setting = PositionPlanningSetting(
            user=user, product=product, asset=asset, planning_enabled=values["planning_enabled"]
        )
        setting.full_clean()
        setting.save()
    return product, asset


@dataclass(frozen=True)
class MonetaryYieldCalculation:
    previous_balance: Decimal
    yield_amount: Decimal
    ending_balance: Decimal


def _description(operation):
    return _("Investment %(id)s: %(product)s") % {
        "id": operation.pk,
        "product": operation.product.name,
    }


@transaction.atomic
def sync_investment_ledger(operation):
    """Create or replace exactly the banking side owned by an operation."""
    if not operation.pk:
        raise ValueError(_("The investment operation must be saved before synchronization."))
    operation.full_clean()
    from investments.positions import validate_position_history

    validate_position_history(operation.user, [(operation.product_id, operation.asset_id)])
    available = (
        available_value(operation)
        if operation.asset.valuation_mode == Asset.ValuationMode.MONETARY
        else available_quantity(operation)
    )
    requested = (
        operation.gross_value
        if operation.asset.valuation_mode == Asset.ValuationMode.MONETARY
        else operation.quantity
    )
    if operation.kind == Investment.Kind.WITHDRAWAL and available < requested:
        raise ValidationError(
            {"amount": _("Withdrawal exceeds the available position on this date.")}
        )
    source_key = f"investment:{operation.pk}"
    wants_movement = operation.kind == Investment.Kind.WITHDRAWAL or (
        operation.kind == Investment.Kind.DEPOSIT and operation.source_account_id
    )

    if wants_movement:
        movement = operation.bank_movement
        if movement is None:
            movement = BankMovement.objects.filter(
                user=operation.user, source_key=source_key
            ).first()
        account = (
            operation.source_account
            if operation.kind == Investment.Kind.DEPOSIT
            else operation.destination_account
        )
        direction = (
            BankMovement.Direction.DEBIT
            if operation.kind == Investment.Kind.DEPOSIT
            else BankMovement.Direction.CREDIT
        )
        if movement is None:
            movement = create_movement(
                user=operation.user,
                account=account,
                direction=direction,
                kind=BankMovement.Kind.INVESTMENT,
                amount=operation.cash_amount,
                effective_date=operation.date,
                description=_description(operation),
                source_key=source_key,
            )
        else:
            movement.account = account
            movement.direction = direction
            movement.kind = BankMovement.Kind.INVESTMENT
            movement.amount = operation.cash_amount
            movement.effective_date = operation.date
            movement.description = _description(operation)
            movement.source_key = source_key
            movement.full_clean()
            movement.save()
        if operation.bank_movement_id != movement.pk:
            operation.bank_movement = movement
            operation.save(update_fields=["bank_movement"])
    elif operation.bank_movement_id:
        movement = operation.bank_movement
        operation.bank_movement = None
        operation.save(update_fields=["bank_movement"])
        movement.delete()

    return operation


@transaction.atomic
def cleanup_investment_ledger(operation):
    movement = operation.bank_movement
    operation.bank_movement = None
    if operation.pk:
        operation.save(update_fields=["bank_movement"])
    if movement:
        movement.delete()


def monetary_position_before(*, user, product, asset, operation_date, operation=None, lock=False):
    """Return a monetary position immediately before an operation.

    Existing same-day operations are ordered by their registration timestamp.
    A new operation therefore follows all operations already registered on its
    date; an edited operation keeps its original place in that ordering.
    """
    if asset.valuation_mode != Asset.ValuationMode.MONETARY:
        raise ValueError("A monetary position requires a monetary asset.")

    queryset = Investment.objects.filter(user=user, product=product, asset=asset)
    if operation and operation.pk and operation.created_at:
        queryset = queryset.filter(
            Q(date__lt=operation_date) | Q(date=operation_date, created_at__lt=operation.created_at)
        )
    else:
        queryset = queryset.filter(date__lte=operation_date)
    queryset = queryset.order_by("date", "created_at", "pk")
    if lock:
        queryset = queryset.select_for_update()

    total = (
        asset.opening_balance
        if asset.opening_product_id == product.pk
        and (not asset.opening_date or asset.opening_date <= operation_date)
        else ZERO
    )
    for item in queryset:
        total += item.signed_value
    return total.quantize(CENTS)


def calculate_monetary_yield(
    *, user, product, asset, operation_date, input_mode, value, operation=None, lock=False
):
    """Calculate a monetary yield from either the final balance or the yield."""
    field = "ending_balance" if input_mode == YIELD_INPUT_ENDING_BALANCE else "amount"
    if value is None:
        message = (
            _("Enter the new investment balance.")
            if input_mode == YIELD_INPUT_ENDING_BALANCE
            else _("Enter the yield amount.")
        )
        raise ValidationError({field: message})

    previous_balance = monetary_position_before(
        user=user,
        product=product,
        asset=asset,
        operation_date=operation_date,
        operation=operation,
        lock=lock,
    )
    if input_mode == YIELD_INPUT_ENDING_BALANCE:
        ending_balance = value.quantize(CENTS)
        yield_amount = (ending_balance - previous_balance).quantize(CENTS)
        if yield_amount == ZERO:
            raise ValidationError(
                {
                    "ending_balance": _(
                        "The new balance must be greater than the previous balance."
                    ),
                }
            )
        if yield_amount < ZERO:
            raise ValidationError(
                {
                    "ending_balance": _(
                        "The new balance is lower than the previous balance. Record a withdrawal instead."
                    ),
                }
            )
    elif input_mode == YIELD_INPUT_AMOUNT:
        yield_amount = value.quantize(CENTS)
        if yield_amount <= ZERO:
            raise ValidationError({"amount": _("Enter a positive yield amount.")})
        ending_balance = (previous_balance + yield_amount).quantize(CENTS)
    else:
        raise ValidationError({"yield_input_mode": _("Choose how to enter the yield.")})

    return MonetaryYieldCalculation(
        previous_balance=previous_balance,
        yield_amount=yield_amount,
        ending_balance=ending_balance,
    )


def available_value(operation):
    """Position value available immediately before this operation."""
    return monetary_position_before(
        user=operation.user,
        product=operation.product,
        asset=operation.asset,
        operation_date=operation.date,
        operation=operation,
        lock=True,
    )


def available_quantity(operation):
    """Unit position available immediately before this operation."""
    queryset = Investment.objects.filter(
        user=operation.user,
        product=operation.product,
        asset=operation.asset,
    )
    if operation.pk and operation.created_at:
        queryset = queryset.filter(
            Q(date__lt=operation.date)
            | Q(date=operation.date, created_at__lt=operation.created_at)
            | Q(date=operation.date, created_at=operation.created_at, pk__lt=operation.pk)
        )
    else:
        queryset = queryset.filter(date__lte=operation.date)
    total = (
        operation.asset.opening_quantity
        if operation.asset.opening_product_id == operation.product_id
        and (not operation.asset.opening_date or operation.asset.opening_date <= operation.date)
        else ZERO
    )
    for item in queryset.select_for_update():
        total += item.signed_quantity
    return total
