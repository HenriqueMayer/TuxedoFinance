"""Ordered position replay, weighted acquisition cost and local valuations.

Cash settlement belongs to services.py. This module never posts movements or
rewrites historical operations, opening positions or fee metadata.
"""

from datetime import date
from decimal import Decimal, localcontext

from django.core.exceptions import ValidationError
from django.db.models import Q
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from config import clock
from investments.models import Asset, Investment, PriceObservation

ZERO = Decimal("0")
CENTS = Decimal(".01")


def replay_positions(assets, operations, as_of=None, *, strict=False):
    """Return independent product/asset positions in date/registration order.

    Unit yields retain their declared entry value. Fee cost is deliberately
    opt-in: old fees remain metadata, and cash_amount is never inferred.
    """
    as_of = as_of or clock.today()
    positions = {}

    def position(product, asset):
        return positions.setdefault(
            (product.pk, asset.pk),
            {
                "product": product,
                "asset": asset,
                "quantity": ZERO,
                "remaining_cost": ZERO,
                "balance": ZERO,
                "realized_gain": ZERO,
                "deposits": ZERO,
                "withdrawals": ZERO,
                "yields": ZERO,
                "fees": ZERO,
                "unapplied_fees": ZERO,
                "baseline_unknown": False,
                "history_errors": [],
            },
        )

    def invalid(row, operation):
        message = _("Operation %(id)s exceeds the available position on %(date)s.") % {
            "id": operation.pk or "—",
            "date": operation.date,
        }
        if strict:
            raise ValidationError({"date": message})
        row["history_errors"].append(str(message))

    with localcontext() as context:
        context.prec = 40
        for asset in assets:
            if not asset.opening_product_id or not asset.has_opening_position:
                continue
            if asset.opening_date and asset.opening_date > as_of:
                continue
            row = position(asset.opening_product, asset)
            value = asset.opening_balance + asset.opening_quantity * asset.opening_unit_price
            row.update(
                quantity=asset.opening_quantity,
                remaining_cost=value,
                balance=value,
                baseline_unknown=asset.opening_date is None,
            )
        for operation in sorted(
            operations,
            key=lambda item: (
                item.date,
                item.created_at or timezone.now(),
                item.pk or float("inf"),
            ),
        ):
            if operation.date > as_of:
                continue
            asset = operation.asset
            row = position(operation.product, asset)
            if (
                asset.opening_product_id == operation.product_id
                and asset.has_opening_position
                and asset.opening_date
                and operation.date < asset.opening_date
            ):
                invalid(row, operation)
            gross = operation.gross_value
            row[
                {"DEPOSIT": "deposits", "WITHDRAWAL": "withdrawals", "YIELD": "yields"}[
                    operation.kind
                ]
            ] += gross
            row["fees"] += operation.fees
            applied_fee = operation.fees if operation.fees_in_asset_currency else ZERO
            if not operation.fees_in_asset_currency:
                row["unapplied_fees"] += operation.fees
            if asset.valuation_mode == Asset.ValuationMode.MONETARY:
                row["balance"] += operation.signed_value
                row["remaining_cost"] = row["balance"]
                if row["balance"] < ZERO:
                    invalid(row, operation)
                continue
            if operation.kind != Investment.Kind.WITHDRAWAL:
                acquired_cost = gross + applied_fee
                row["quantity"] += operation.quantity
                row["remaining_cost"] += acquired_cost
            else:
                before = row["quantity"]
                if before < operation.quantity:
                    invalid(row, operation)
                released = row["remaining_cost"] * operation.quantity / before if before else ZERO
                gain = gross - applied_fee - released
                row["realized_gain"] += gain
                row["quantity"] -= operation.quantity
                row["remaining_cost"] -= released
                if row["quantity"] == ZERO:
                    # A complete disposal releases the complete remaining cost.
                    row["remaining_cost"] = ZERO
            row["balance"] = row["remaining_cost"]
        for row in positions.values():
            row["average_cost"] = (
                row["remaining_cost"] / row["quantity"] if row["quantity"] else ZERO
            )
    return list(positions.values())


def load_position_sources(user):
    assets = Asset.objects.filter(user=user).select_related("opening_product__bank")
    operations = Investment.objects.filter(user=user).select_related("asset", "product__bank")
    prices = (
        PriceObservation.objects.filter(user=user)
        .select_related("asset")
        .order_by("date", "created_at", "pk")
    )
    return list(assets), list(operations), list(prices)


def validate_position_history(user, pairs, *, exclude_pk=None, exclude_pks=None):
    """Check the entire affected sequence, including operations after an edit."""
    pairs = set(pairs)
    if not pairs:
        return
    predicate = Q(pk__in=[])
    for product_id, asset_id in pairs:
        predicate |= Q(product_id=product_id, asset_id=asset_id)
    operations = (
        Investment.objects.filter(user=user)
        .filter(predicate)
        .select_related("asset", "product__bank")
    )
    if exclude_pk:
        operations = operations.exclude(pk=exclude_pk)
    if exclude_pks:
        operations = operations.exclude(pk__in=exclude_pks)
    assets = Asset.objects.filter(user=user, pk__in=[pair[1] for pair in pairs]).select_related(
        "opening_product__bank"
    )
    replay_positions(assets, operations, date.max, strict=True)


def validate_position_candidate(operation):
    """Replay a proposed edit before saving, including its old position."""
    pairs = {(operation.product_id, operation.asset_id)}
    if operation.pk:
        previous = (
            Investment.objects.filter(pk=operation.pk, user=operation.user)
            .values_list("product_id", "asset_id")
            .first()
        )
        if previous:
            pairs.add(previous)
    predicate = Q(pk__in=[])
    for product_id, asset_id in pairs:
        predicate |= Q(product_id=product_id, asset_id=asset_id)
    operations = list(
        Investment.objects.filter(user=operation.user)
        .filter(predicate)
        .exclude(pk=operation.pk)
        .select_related("asset", "product__bank")
    )
    operations.append(operation)
    assets = Asset.objects.filter(
        user=operation.user, pk__in=[pair[1] for pair in pairs]
    ).select_related("opening_product__bank")
    replay_positions(assets, operations, date.max, strict=True)


def value_positions(rows, prices, as_of):
    """Value one replay with the last recorded price of each position.

    Each row receives its ``valuation``, its ``price_observation``, its
    ``unrealized_gain`` and ``market_available``: false for units that are held
    without a recorded price, whose value is then their cost.
    """
    selected = {}
    for observation in prices:
        if observation.date <= as_of:
            selected[observation.asset_id] = observation
    for row in rows:
        asset = row["asset"]
        observation = selected.get(asset.pk)
        units = asset.valuation_mode == Asset.ValuationMode.UNITS
        market_available = not units or not row["quantity"] or observation is not None
        value = row["balance"]
        if units and observation and row["quantity"]:
            value = row["quantity"] * observation.unit_price
        row.update(
            valuation=value,
            price_observation=observation if units else None,
            market_available=market_available,
            unrealized_gain=(value - row["remaining_cost"]) if market_available and units else None,
        )
    return {
        "positions": rows,
        "total": sum((row["valuation"] for row in rows), ZERO).quantize(CENTS),
        "cost_total": sum((row["remaining_cost"] for row in rows), ZERO).quantize(CENTS),
    }


def portfolio_valuation(user, as_of=None):
    """Return the valued positions of ``user``, with the archived ones, and their totals."""
    as_of = as_of or clock.today()
    assets, operations, prices = load_position_sources(user)
    return value_positions(replay_positions(assets, operations, as_of), prices, as_of)
