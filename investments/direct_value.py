# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Record the current value of a position from one field.

A monetary position records a yield of the difference, through the final
balance mode of ``InvestmentForm``. A unit position records the unit price of
today, through ``PriceObservationForm``. Each kind therefore keeps its rules:
a lower monetary balance is still a withdrawal and needs its own account.
"""
from decimal import Decimal, InvalidOperation

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils.translation import gettext as _

from core import clock
from investments.forms import InvestmentForm, PriceObservationForm
from investments.models import Asset, Investment, PriceObservation
from investments.positions import validate_position_history
from investments.services import YIELD_INPUT_ENDING_BALANCE, refresh_fx_snapshot, sync_investment_ledger


class RefusedValue(Exception):
    """The value cannot be recorded; ``str(error)`` is safe to show."""


def _first_error(form):
    for items in form.errors.values():
        return str(items[0])
    return _('Enter a valid value.')


def _record_price(user, asset, value):
    today = clock.today()
    current = PriceObservation.objects.filter(user=user, asset=asset, date=today).first()
    form = PriceObservationForm({'asset': asset.pk, 'date': today.isoformat(), 'unit_price': value,
                                 'source': current.source if current else _('Typed in the position list')},
                                user=user, instance=current)
    if not form.is_valid():
        raise RefusedValue(_first_error(form))
    form.save()


def _record_yield(user, product, asset, value, current):
    if value == current:
        return
    form = InvestmentForm({'product': product.pk, 'asset': asset.pk, 'kind': Investment.Kind.YIELD,
                           'yield_input_mode': YIELD_INPUT_ENDING_BALANCE, 'ending_balance': value,
                           'date': clock.today().isoformat(), 'fees': '0'}, user=user)
    if not form.is_valid():
        raise RefusedValue(_first_error(form))
    try:
        with transaction.atomic():
            form.refresh_yield_amount(lock=True)
            form.instance.full_clean()
            operation = form.save()
            refresh_fx_snapshot(operation)
            sync_investment_ledger(operation)
            validate_position_history(user, [(product.pk, asset.pk)])
    except ValidationError as error:
        raise RefusedValue(error.messages[0]) from error


def record_current_value(user, product, asset, raw, current):
    """Apply ``raw`` to the position, or raise ``RefusedValue`` without saving."""
    try:
        value = Decimal(str(raw).strip())
    except InvalidOperation:
        raise RefusedValue(_('Enter a valid value.')) from None
    if not value.is_finite() or value <= 0:
        raise RefusedValue(_('Enter a value greater than zero.'))
    if asset.is_archived:
        raise RefusedValue(_('This asset is archived. Restore it to record new operations.'))
    if asset.valuation_mode == Asset.ValuationMode.UNITS:
        _record_price(user, asset, value)
    else:
        _record_yield(user, product, asset, value, current)
