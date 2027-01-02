from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Case, DecimalField, F, Sum, Value, When
from django.db.models.functions import Coalesce
from django.utils.translation import gettext

from banking.models import (
    Bank,
    BankAccount,
    BankMovement,
    BankTransfer,
    CreditCard,
)
from config import clock
from config.validation import renamed

ZERO = Decimal("0.00")
CENTS = Decimal("0.01")


@transaction.atomic
def open_account(user, bank_name, name, opening_balance, opening_date=None):
    """Create an account. A bank with this name is reused or created."""
    bank_name = bank_name.strip()
    bank = Bank.objects.filter(user=user, name__iexact=bank_name).first()
    if bank is None:
        bank = Bank(user=user, name=bank_name)
        try:
            bank.full_clean()
        except ValidationError as error:
            raise renamed(error, {"name": "bank_name"}) from None
        bank.save()
    account = BankAccount(
        user=user,
        bank=bank,
        name=name.strip(),
        opening_balance=opening_balance,
        opening_date=opening_date,
    )
    account.full_clean()
    account.save()
    return account


def open_card(user, account, name, closing_day, due_day, *, confirm_from=None):
    """Create a credit card that ``account`` pays."""
    card = CreditCard(
        user=user,
        account=account,
        name=name.strip(),
        closing_day=closing_day,
        due_day=due_day,
        manual_settlement_from=confirm_from,
    )
    card.full_clean()
    card.save()
    return card


def opening_balance_as_of(account, as_of):
    """Return the opening balance that applies on ``as_of``.

    An undated legacy opening always applies. A dated opening applies from its
    date, so it does not appear in periods before that date.
    """
    return (
        account.opening_balance
        if account.opening_date is None or account.opening_date <= as_of
        else ZERO
    )


def account_balance(account, as_of=None):
    as_of = as_of or clock.today()
    queryset = account.movements.filter(effective_date__lte=as_of)
    amount_field = DecimalField(max_digits=16, decimal_places=2)
    movement_total = queryset.aggregate(
        total=Coalesce(
            Sum(
                Case(
                    When(direction=BankMovement.Direction.CREDIT, then=F("amount")),
                    default=-F("amount"),
                    output_field=amount_field,
                )
            ),
            Value(ZERO),
            output_field=amount_field,
        )
    )["total"]
    # SQLite adds with more decimal places; amounts are whole cents.
    return (opening_balance_as_of(account, as_of) + movement_total).quantize(CENTS)


def account_balances(user, as_of=None):
    """Read all balances with one grouped movement query."""
    as_of = as_of or clock.today()
    amount_field = DecimalField(max_digits=20, decimal_places=2)
    movements = BankMovement.objects.filter(user=user, effective_date__lte=as_of)
    totals = dict(
        movements.order_by()
        .values("account_id")
        .annotate(
            total=Sum(
                Case(
                    When(direction=BankMovement.Direction.CREDIT, then=F("amount")),
                    default=-F("amount"),
                    output_field=amount_field,
                )
            )
        )
        .values_list("account_id", "total")
    )
    return [
        {
            "account": account,
            # SQLite returns a sum with more decimal places; amounts are whole cents.
            "balance": (
                opening_balance_as_of(account, as_of) + totals.get(account.pk, ZERO)
            ).quantize(CENTS),
        }
        for account in BankAccount.objects.filter(user=user).select_related("bank")
    ]


def create_movement(
    *,
    user,
    account,
    direction,
    kind,
    amount,
    effective_date,
    description="",
    source_key="",
    **links,
):
    movement = BankMovement(
        user=user,
        account=account,
        direction=direction,
        kind=kind,
        amount=amount,
        effective_date=effective_date,
        description=description,
        source_key=source_key,
        **links,
    )
    movement.full_clean()
    movement.save()
    return movement


@transaction.atomic
def create_transfer(*, user, source_account, destination_account, amount, date, notes=""):
    account_ids = sorted([source_account.pk, destination_account.pk])
    locked = {
        account.pk: account
        for account in BankAccount.objects.select_for_update().filter(
            user=user,
            pk__in=account_ids,
        )
    }
    if len(locked) != len(set(account_ids)):
        raise ValidationError(gettext("One or more transfer accounts no longer exist."))
    transfer = BankTransfer(
        user=user,
        source_account=locked[source_account.pk],
        destination_account=locked[destination_account.pk],
        amount=amount,
        date=date,
        notes=notes,
    )
    transfer.full_clean()
    transfer.save()
    # Ledger labels are bounded summaries; the transfer keeps the full notes
    # (including imported statement evidence) for review and undo checks.
    movement_description = notes[: BankMovement._meta.get_field("description").max_length]
    create_movement(
        user=user,
        account=transfer.source_account,
        direction=BankMovement.Direction.DEBIT,
        kind=BankMovement.Kind.TRANSFER,
        amount=amount,
        effective_date=date,
        description=movement_description,
        transfer=transfer,
    )
    create_movement(
        user=user,
        account=transfer.destination_account,
        direction=BankMovement.Direction.CREDIT,
        kind=BankMovement.Kind.TRANSFER,
        amount=amount,
        effective_date=date,
        description=movement_description,
        transfer=transfer,
    )
    return transfer


def _locked_transfer(user, pk):
    transfer = BankTransfer.objects.select_for_update().get(user=user, pk=pk)
    movements = list(transfer.movements.select_for_update().order_by("pk"))
    if transfer.statement_provenance.exists() or any(
        movement.statement_matches.exists() for movement in movements
    ):
        raise ValidationError(
            gettext(
                "This transfer is linked to a bank statement. Resolve its import or reconciliation before correcting it."
            )
        )
    if (
        transfer.source_account.user_id != user.pk
        or transfer.destination_account.user_id != user.pk
        or len(movements) != 2
        or {row.direction for row in movements} != {"CREDIT", "DEBIT"}
        or any(
            row.user_id != user.pk
            or row.account.user_id != user.pk
            or row.kind != BankMovement.Kind.TRANSFER
            for row in movements
        )
    ):
        raise ValidationError(
            gettext(
                "The transfer movement pair is inconsistent. Review its sources before correcting it."
            )
        )
    return transfer, movements


@transaction.atomic
def delete_transfer(*, user, transfer):
    """Undo both legs, or leave the complete operation untouched on failure."""
    current, movements = _locked_transfer(user, transfer.pk)
    for movement in movements:
        movement.delete()
    current.delete()
