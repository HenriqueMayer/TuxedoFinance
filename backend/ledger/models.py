from collections import defaultdict
from dataclasses import replace
from datetime import date
from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.utils.formats import date_format
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy

from banking.models import BankAccount, CreditCard, DebitCard
from config import clock
from ledger import schedule
from ledger.categories import Category
from ledger.projection import ProjectionLimitExceeded, validate_occurrences

# The payment channels of a source that can require confirmation of each month.
CONFIRMATION_CHANNELS = ("ACCOUNT", "PIX", "DEBIT_CARD")
# The schedule rows of a source without R4 rows: (amount changes, overrides).
NO_SCHEDULE_ROWS = ((), ())


# The bits of the ``schedule_row_flags`` annotation (``with_schedule_flags``).
AMOUNT_ROWS_FLAG = 1
OVERRIDE_ROWS_FLAG = 2


class TransactionQuerySet(models.QuerySet):
    def with_schedule_flags(self):
        """Annotate ``schedule_row_flags``: the kinds of R4 rows of each transaction.

        The value is a sum of bits: ``AMOUNT_ROWS_FLAG`` for amount changes
        and ``OVERRIDE_ROWS_FLAG`` for month overrides. Only a commitment
        source (fixed, one installment) gets bits, because the engine ignores
        the rows of other sources. The two ``Exists`` probes are in the same
        SELECT, so they add no query. One integer column without a database
        converter costs less for each row than two boolean columns.
        ``attach_schedule_rows`` then loads only the rows of flagged
        transactions.
        """
        commitment = models.Q(is_fixed=True, installments=1)

        def flag(model, bit):
            rows = models.Exists(model.objects.filter(transaction=models.OuterRef("pk")))
            return models.Case(
                models.When(commitment & rows, then=models.Value(bit)), default=models.Value(0)
            )

        return self.annotate(
            schedule_row_flags=flag(ScheduleAmount, AMOUNT_ROWS_FLAG)
            + flag(OccurrenceOverride, OVERRIDE_ROWS_FLAG)
        )


def _wanted_rows(item):
    """Return ``(amounts, overrides)``: whether ``item`` can have each kind of R4 row.

    Without the ``with_schedule_flags`` annotation, both are True.
    """
    flags = item.__dict__.get("schedule_row_flags")
    if flags is None:
        return True, True
    return bool(flags & AMOUNT_ROWS_FLAG), bool(flags & OVERRIDE_ROWS_FLAG)


class RecurringIncome(models.Model):
    """An income that the owner receives every month: a salary, a rent.

    It has one part or more. A part is a repeating income entry
    (``Transaction.recurring_income``) with its day of the month and its
    amount, so the schedule, the forecast and the balances count it as any
    repeating entry. The rules are in ``ledger.incomes``.

    ``gross`` and ``advance_percent`` are what the owner typed to calculate
    the parts of a CLT salary. They are kept to calculate again; no amount is
    read from them.
    """

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="recurring_incomes"
    )
    name = models.CharField(max_length=150)
    gross = models.DecimalField(
        max_digits=16,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(Decimal("0.01"))],
    )
    advance_percent = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(Decimal("0.01")), MaxValueValidator(Decimal("99.99"))],
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name", "pk"]

    def __str__(self):
        return self.name


class Transaction(models.Model):
    MAX_INSTALLMENTS = 48

    class TransactionType(models.TextChoices):
        INCOME = "INCOME", gettext_lazy("Income")
        EXPENSE = "EXPENSE", gettext_lazy("Expense")

    class PaymentChannel(models.TextChoices):
        ACCOUNT = "ACCOUNT", gettext_lazy("Bank account")
        PIX = "PIX", gettext_lazy("PIX")
        DEBIT_CARD = "DEBIT_CARD", gettext_lazy("Debit card")
        CREDIT_CARD = "CREDIT_CARD", gettext_lazy("Credit card")

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="transactions"
    )
    title = models.CharField(max_length=150)
    amount = models.DecimalField(
        max_digits=16,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0.01"))],
    )
    transaction_type = models.CharField(max_length=20, choices=TransactionType.choices)
    category = models.ForeignKey(Category, on_delete=models.PROTECT, related_name="transactions")
    payment_channel = models.CharField(max_length=20, choices=PaymentChannel.choices)
    bank_account = models.ForeignKey(
        BankAccount,
        on_delete=models.PROTECT,
        related_name="transactions",
        null=True,
        blank=True,
    )
    debit_card = models.ForeignKey(
        DebitCard,
        on_delete=models.PROTECT,
        related_name="transactions",
        null=True,
        blank=True,
    )
    credit_card = models.ForeignKey(
        CreditCard,
        on_delete=models.PROTECT,
        related_name="transactions",
        null=True,
        blank=True,
    )
    installments = models.PositiveSmallIntegerField(
        default=1,
        validators=[MinValueValidator(1), MaxValueValidator(MAX_INSTALLMENTS)],
    )
    is_fixed = models.BooleanField(default=False)
    fixed_until = models.DateField(null=True, blank=True)
    date = models.DateField()
    notes = models.TextField(blank=True)
    # A credit on a credit card for a purchase that was returned. The amount is
    # positive; it is an expense that subtracts (``signed_amount``).
    is_refund = models.BooleanField(default=False)
    # The recurring income that this entry is a part of. The income changes
    # and deletes the entry; the transaction operations refuse both.
    recurring_income = models.ForeignKey(
        RecurringIncome,
        on_delete=models.CASCADE,
        related_name="parts",
        null=True,
        blank=True,
        editable=False,
    )
    # R4: each month from confirmation_start (the first day of a reference
    # month) is expected until the owner confirms it. Only fixed sources with
    # one installment that do not use a credit card can require confirmation.
    requires_confirmation = models.BooleanField(default=False)
    # A receipt of a recurring income can belong to the month before its date:
    # the rest of a salary paid on 5 January is of December (decision 0013).
    month_before = models.BooleanField(default=False, editable=False)
    confirmation_start = models.DateField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = TransactionQuerySet.as_manager()

    class Meta:
        ordering = ["-date", "-created_at"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(amount__gt=0),
                name="ledger_amount_gt_zero",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(
                        payment_channel__in=["ACCOUNT", "PIX"],
                        bank_account__isnull=False,
                        debit_card__isnull=True,
                        credit_card__isnull=True,
                    )
                    | models.Q(
                        payment_channel="DEBIT_CARD",
                        bank_account__isnull=True,
                        debit_card__isnull=False,
                        credit_card__isnull=True,
                    )
                    | models.Q(
                        payment_channel="CREDIT_CARD",
                        bank_account__isnull=True,
                        debit_card__isnull=True,
                        credit_card__isnull=False,
                    )
                ),
                name="ledger_coherent_payment_instrument",
            ),
            models.CheckConstraint(
                condition=models.Q(requires_confirmation=False)
                | models.Q(confirmation_start__isnull=False),
                name="ledger_confirmation_has_start",
            ),
            models.CheckConstraint(
                condition=models.Q(requires_confirmation=False)
                | models.Q(
                    is_fixed=True, installments=1, payment_channel__in=CONFIRMATION_CHANNELS
                ),
                name="ledger_confirmation_scope",
            ),
            models.CheckConstraint(
                condition=models.Q(is_refund=False)
                | models.Q(
                    transaction_type="EXPENSE",
                    payment_channel="CREDIT_CARD",
                    is_fixed=False,
                    installments=1,
                ),
                name="ledger_refund_scope",
            ),
            models.CheckConstraint(
                condition=models.Q(month_before=False)
                | models.Q(
                    recurring_income__isnull=False,
                    transaction_type="INCOME",
                    is_fixed=True,
                    installments=1,
                    payment_channel="ACCOUNT",
                ),
                name="ledger_month_before_scope",
            ),
        ]

    def __str__(self):
        return f"{self.title} ({self.get_transaction_type_display()})"

    def clean(self):
        errors = {}
        instruments = {
            "bank_account": self.bank_account if self.bank_account_id else None,
            "debit_card": self.debit_card if self.debit_card_id else None,
            "credit_card": self.credit_card if self.credit_card_id else None,
        }
        expected = {
            self.PaymentChannel.ACCOUNT: "bank_account",
            self.PaymentChannel.PIX: "bank_account",
            self.PaymentChannel.DEBIT_CARD: "debit_card",
            self.PaymentChannel.CREDIT_CARD: "credit_card",
        }.get(self.payment_channel)
        selected = [name for name, instrument in instruments.items() if instrument]
        if expected and selected != [expected]:
            errors["payment_channel"] = _("%(payment_channel)s requires only %(instrument)s.") % {
                "payment_channel": self.get_payment_channel_display(),
                "instrument": self._meta.get_field(expected).verbose_name,
            }

        owned = {"category": self.category if self.category_id else None, **instruments}
        for field, related in owned.items():
            if related and self.user_id and related.user_id != self.user_id:
                errors[field] = _("This selection must belong to the transaction owner.")

        if (
            self.category_id
            and self.category.transaction_type
            and self.category.transaction_type != self.transaction_type
        ):
            errors["category"] = _(
                "This category is available only for %(transaction_type)s transactions."
            ) % {"transaction_type": self.category.get_transaction_type_display().lower()}

        if self.transaction_type == self.TransactionType.INCOME and self.payment_channel in {
            self.PaymentChannel.DEBIT_CARD,
            self.PaymentChannel.CREDIT_CARD,
        }:
            errors["payment_channel"] = _("Income must be received in a bank account or by PIX.")
        if self.is_refund and not (
            self.is_credit_card
            and self.transaction_type == self.TransactionType.EXPENSE
            and self.installments == 1
            and not self.is_fixed
        ):
            errors["is_refund"] = _(
                "A refund is a credit on a credit card, without installments and without repetition."
            )
        if self.installments and self.installments > 1:
            if not self.is_credit_card:
                errors["installments"] = _("Installments are only available for credit cards.")
            if self.is_fixed:
                errors["installments"] = _("A fixed transaction cannot use installments.")
        if self.fixed_until:
            if not self.is_fixed:
                errors["fixed_until"] = _("Only fixed transactions can have an end date.")
            elif self.date and (self.fixed_until.year, self.fixed_until.month) < (
                self.date.year,
                self.date.month,
            ):
                errors["fixed_until"] = _("The end month cannot precede the start month.")
        if self.confirmation_start is not None and self.confirmation_start.day != 1:
            # SQLite cannot check the day in a database constraint outside
            # Django connections; CardInvoice.reference_month has the same rule.
            errors["confirmation_start"] = _("Use the first day of the month.")
        if self.requires_confirmation:
            if not self.can_require_confirmation:
                errors["requires_confirmation"] = _(
                    "Confirmation is available only for monthly recurring transactions paid from "
                    "an account, by PIX or by debit card."
                )
            elif self.confirmation_start is None:
                errors["confirmation_start"] = _("Choose the first month to confirm.")
        account = self.payment_account
        if account and account.predates_opening(self._cash_date()):
            errors["date"] = _("The transaction cannot precede the account opening balance date.")
        try:
            validate_occurrences(self)
        except ProjectionLimitExceeded as error:
            errors["date"] = error
        if errors:
            raise ValidationError(errors)

    def _cash_date(self):
        """Return the day on which the money leaves: a card purchase is paid with its invoice."""
        if not self.credit_card_id or not isinstance(self.date, date):
            return self.date
        return self.credit_card.due_date_for(self.credit_card.statement_month(self.date))

    @property
    def signed_amount(self):
        """Return what the entry adds to its flow: a refund subtracts from the expenses."""
        return -self.amount if self.is_refund else self.amount

    @property
    def is_credit_card(self):
        return self.payment_channel == self.PaymentChannel.CREDIT_CARD

    @property
    def payment_account(self):
        if self.bank_account_id:
            return self.bank_account
        if self.debit_card_id:
            return self.debit_card.account
        if self.credit_card_id:
            return self.credit_card.account
        return None

    @property
    def is_commitment_source(self):
        """Return whether amount changes and month overrides apply: a fixed source with one installment."""
        return self.is_fixed and self.installments == 1

    @property
    def can_require_confirmation(self):
        """Return whether the source can require confirmation: a commitment source without a credit card."""
        return self.is_commitment_source and self.payment_channel in CONFIRMATION_CHANNELS

    @property
    def billing_offset(self):
        if self.month_before:
            return -1
        if not self.is_credit_card or not self.credit_card_id:
            return 0
        return schedule.billing_offset(self.date, self.credit_card.closing_day)

    @property
    def last_fixed_offset(self):
        return schedule.last_fixed_offset(self.is_fixed, self.date, self.fixed_until)

    @property
    def billed_month(self):
        return schedule.offset_month(self.date, self.billing_offset)

    def schedule_rows(self):
        """Return ``(amounts, overrides)``: the R4 rows of this source as engine values.

        ``amounts`` holds ``(effective_month, amount)`` pairs and ``overrides``
        holds ``schedule.Override`` values, both in month order. The rows come
        from ``attach_schedule_rows``. Without attached rows, a saved
        commitment source reads them with at most two queries, once for each
        instance; the ``with_schedule_flags`` annotation skips a query for a
        source without rows. A row of another owner raises a
        ``ValidationError``, as in ``attach_schedule_rows``. An unsaved
        transaction and a source to which the rows do not apply have no rows.
        """
        rows = self.__dict__.get("_schedule_rows")
        if rows is not None:
            return rows
        if self.id is None or self._state.adding or not self.is_commitment_source:
            # Not cached: a form can make the source fixed before it reads the rows.
            return NO_SCHEDULE_ROWS
        wants_amounts, wants_overrides = _wanted_rows(self)
        amounts = overrides = ()
        if wants_amounts:
            amounts = tuple(_owned_values(self, ScheduleAmount, ("effective_month", "amount")))
        if wants_overrides:
            overrides = tuple(
                schedule.Override(*values)
                for values in _owned_values(
                    self, OccurrenceOverride, ("month", "status", "amount", "date")
                )
            )
        rows = (amounts, overrides) if amounts or overrides else NO_SCHEDULE_ROWS
        self._schedule_rows = rows
        return rows

    def clear_schedule_rows(self):
        """Forget the loaded R4 rows, so that the next read loads them again."""
        self.__dict__.pop("_schedule_rows", None)

    def schedule_source(self):
        """Return the occurrence-engine value of this transaction (``schedule.ScheduleSource``).

        The value uses the loaded instrument objects. The R4 fields come from
        ``schedule_rows()`` and from the confirmation setting.
        """
        account = self.payment_account
        card = self.credit_card if self.is_credit_card and self.credit_card_id else None
        # ``id`` is the primary key of both models; the ``pk`` property is
        # slower, and synchronization calls this for every source.
        instrument = schedule.instrument(
            self.payment_channel,
            self.bank_account_id or self.debit_card_id or self.credit_card_id,
            account.id if account is not None else None,
            card.closing_day if card is not None else None,
            card.due_day if card is not None else None,
        )
        amounts, overrides = self.schedule_rows()
        confirmation = self.confirmation_start if self.requires_confirmation else None
        shift = -1 if self.month_before else 0
        if amounts or overrides or confirmation is not None:
            return schedule.ScheduleSource(
                schedule.TRANSACTION,
                self.id,
                self.date,
                self.signed_amount,
                self.transaction_type,
                instrument,
                self.is_fixed,
                self.fixed_until,
                self.installments,
                self.category_id,
                amounts,
                overrides,
                confirmation,
                shift,
            )
        return schedule.ScheduleSource(
            schedule.TRANSACTION,
            self.id,
            self.date,
            self.signed_amount,
            self.transaction_type,
            instrument,
            self.is_fixed,
            self.fixed_until,
            self.installments,
            self.category_id,
            month_shift=shift,
        )


def _month_text(month):
    return date_format(month, "YEAR_MONTH_FORMAT")


def _source_errors(item):
    """Return the error of a source to which amount changes and overrides do not apply, or None."""
    if item.installments > 1:
        return _("Installment plans keep their amounts.")
    if not item.is_fixed:
        return _("Only monthly recurring transactions have a monthly schedule.")
    return None


def _first_of_month_error(value):
    return None if value is None or value.day == 1 else _("Use the first day of the month.")


class ScheduleAmount(models.Model):
    """An amount change of a recurring source.

    ``amount`` applies from ``effective_month`` (the first day of a reference
    month) until the next row of the source. ``Transaction.amount`` applies
    before the first row. ``user`` repeats the owner of the transaction, so
    the ledger-input receiver and the owner checks can read it.
    """

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="schedule_amounts"
    )
    transaction = models.ForeignKey(
        Transaction, on_delete=models.CASCADE, related_name="schedule_amounts"
    )
    effective_month = models.DateField()
    amount = models.DecimalField(
        max_digits=16, decimal_places=2, validators=[MinValueValidator(Decimal("0.01"))]
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        # transaction_id, not transaction: ordering by the relation would join
        # Transaction for its own ordering.
        ordering = ["transaction_id", "effective_month"]
        constraints = [
            models.UniqueConstraint(
                fields=["transaction", "effective_month"],
                name="ledger_unique_schedule_amount_month",
            ),
            models.CheckConstraint(
                condition=models.Q(amount__gt=0), name="ledger_schedule_amount_gt_zero"
            ),
        ]

    def clean(self):
        errors = {}
        month_error = _first_of_month_error(self.effective_month)
        if month_error:
            errors["effective_month"] = month_error
        if self.transaction_id is None:
            if errors:
                raise ValidationError(errors)
            return
        item = self.transaction
        # Validate against the stored rows, not rows that the instance loaded earlier.
        item.clear_schedule_rows()
        if self.user_id != item.user_id:
            errors["transaction"] = _("This selection must belong to the transaction owner.")
        source_error = _source_errors(item)
        if source_error:
            errors["transaction"] = source_error
        if errors or self.effective_month is None:
            if errors:
                raise ValidationError(errors)
            return
        source = item.schedule_source()
        first = schedule.amount_steps(replace(source, amounts=()))[0][0]
        index = schedule.month_index(self.effective_month)
        if index <= schedule.month_index(first):
            errors["effective_month"] = _(
                "Choose a month after the first month of this schedule. To change every month, "
                "edit the transaction."
            )
        else:
            last = schedule.last_fixed_offset(True, item.date, item.fixed_until)
            if last is not None and index > schedule.month_index(first) + last:
                errors["effective_month"] = _("This month is after the end of the schedule.")
        if not errors and self.amount is not None:
            others = tuple(row for row in source.amounts if row[0] != self.effective_month)
            if self.amount == schedule.scheduled_amount(
                replace(source, amounts=others), self.effective_month
            ):
                errors["amount"] = _("This amount already applies from that month.")
        if errors:
            raise ValidationError(errors)


class OccurrenceOverride(models.Model):
    """The change of one month of a recurring source.

    ``month`` is the first day of the reference month: the statement month
    for a credit card. A source has at most one override for each month; a
    new action replaces it, and "undo" deletes it.

    - ``SKIPPED``: the month has no occurrence.
    - ``CONFIRMED``: the owner confirmed the month of a source that requires
      confirmation, with the actual amount and date. The date can be in a
      later month, but not after today.

    A row of a bank statement proves a month too, also of a source that does not
    ask for confirmation and of a source with a credit card
    (``commitments.record_statement_month`` sets ``proved``).

    A source with a credit card has no ``date``: its statement does not move.
    """

    #: The save comes from a reviewed row of a bank statement.
    proved = False

    class Status(models.TextChoices):
        SKIPPED = schedule.SKIPPED, gettext_lazy("Skipped")
        CONFIRMED = schedule.CONFIRMED, gettext_lazy("Confirmed")

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="occurrence_overrides"
    )
    transaction = models.ForeignKey(
        Transaction, on_delete=models.CASCADE, related_name="occurrence_overrides"
    )
    month = models.DateField()
    status = models.CharField(max_length=10, choices=Status.choices)
    amount = models.DecimalField(
        max_digits=16,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(Decimal("0.01"))],
    )
    date = models.DateField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["transaction_id", "month"]
        constraints = [
            models.UniqueConstraint(
                fields=["transaction", "month"], name="ledger_unique_override_month"
            ),
            models.CheckConstraint(
                condition=models.Q(status__in=["SKIPPED", "CONFIRMED"]),
                name="ledger_override_status_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(amount__isnull=True) | models.Q(amount__gt=0),
                name="ledger_override_amount_gt_zero",
            ),
            models.CheckConstraint(
                condition=~models.Q(status="SKIPPED")
                | models.Q(amount__isnull=True, date__isnull=True),
                name="ledger_override_skip_has_no_values",
            ),
        ]

    def scheduled_occurrence(self):
        """Return the occurrence of ``month`` without this month's override and confirmation, or None."""
        source = self.transaction.schedule_source()
        source = replace(
            source,
            overrides=tuple(row for row in source.overrides if row.month != self.month),
            confirmation_start=None,
        )
        found = schedule.expand((source,), schedule.Window.months(self.month))
        return found[0] if found else None

    def clean(self):
        errors = {}
        month_error = _first_of_month_error(self.month)
        if month_error:
            errors["month"] = month_error
        if self.transaction_id is None:
            if errors:
                raise ValidationError(errors)
            return
        item = self.transaction
        # Validate against the stored rows, not rows that the instance loaded earlier.
        item.clear_schedule_rows()
        if self.user_id != item.user_id:
            errors["transaction"] = _("This selection must belong to the transaction owner.")
        source_error = _source_errors(item)
        if source_error:
            errors["transaction"] = source_error
        if errors or self.month is None:
            if errors:
                raise ValidationError(errors)
            return
        scheduled = self.scheduled_occurrence()
        if scheduled is None:
            raise ValidationError({"month": _("This month has no occurrence of the schedule.")})
        month = _month_text(self.month)
        if self.status == self.Status.CONFIRMED:
            if self.proved and item.is_credit_card:
                pass
            elif not self.proved and (
                not item.requires_confirmation or item.confirmation_start is None
            ):
                errors["status"] = _("This transaction does not ask for confirmation.")
            elif not self.proved and self.month < item.confirmation_start:
                errors["month"] = _("This month is before the first month to confirm.")
            else:
                # The services pass their ``today``; other callers use the financial date.
                today = getattr(self, "validation_today", None) or clock.today()
                when = scheduled.cash_date if self.date is None else self.date
                # A month after today has no valid confirmation date.
                if when > today or self.month > today:
                    errors["date"] = _("A confirmation date cannot be in the future.")
                elif when < self.month:
                    errors["date"] = _("The confirmation date cannot precede %(month)s.") % {
                        "month": month
                    }
        if self.date is not None and "date" not in errors:
            account = item.payment_account
            if account and account.predates_opening(self.date):
                errors["date"] = _(
                    "The transaction cannot precede the account opening balance date."
                )
        if errors:
            raise ValidationError(errors)

    @property
    def override(self):
        """Return the engine value of this row (``schedule.Override``)."""
        return schedule.Override(self.month, self.status, self.amount, self.date)


def _schedule_owner_error():
    return ValidationError(
        _("A schedule change of a transaction belongs to another owner."), code="owner"
    )


def _owned_values(item, model, fields):
    """Return the ``fields`` tuples of the ``model`` rows of ``item``; raise for a row of another owner."""
    values = []
    for row_user_id, *row in model.objects.filter(transaction_id=item.id).values_list(
        "user_id", *fields
    ):
        if row_user_id != item.user_id:
            raise _schedule_owner_error()
        values.append(tuple(row))
    return values


def attach_schedule_rows(items, *, user_id=None, error=None):
    """Load the R4 rows of ``items`` and attach them for ``Transaction.schedule_rows``.

    Only items that ``with_schedule_flags`` flagged, or that have no flag,
    are loaded: at most one query for amount changes and one for overrides,
    and no query when no item is flagged. Every item gets its rows, an empty
    pair for most. A row whose owner differs from the owner of its
    transaction, or from ``user_id``, raises ``error()`` (a ``ValidationError``
    by default; ``queries`` passes ``OwnershipError``). Return the items.
    """
    items = list(items)
    wanted = {"amounts": set(), "overrides": set()}
    owners = set()
    for item in items:
        if item.id is None or item._state.adding:
            continue
        owners.add(item.user_id)
        wants_amounts, wants_overrides = _wanted_rows(item)
        if wants_amounts:
            wanted["amounts"].add(item.id)
        if wants_overrides:
            wanted["overrides"].add(item.id)
    by_item = {"amounts": defaultdict(list), "overrides": defaultdict(list)}
    loads = (
        ("amounts", ScheduleAmount, ("effective_month", "amount"), tuple),
        (
            "overrides",
            OccurrenceOverride,
            ("month", "status", "amount", "date"),
            lambda values: schedule.Override(*values),
        ),
    )
    owner_of = {item.id: item.user_id for item in items if item.id is not None}
    for name, model, fields, value in loads:
        ids = wanted[name]
        if not ids:
            continue
        rows = model.objects.all()
        # One owner: select by owner, so the query has no long id list.
        rows = (
            rows.filter(transaction__user_id=next(iter(owners)))
            if len(owners) == 1
            else rows.filter(transaction_id__in=ids)
        )
        for transaction_id, row_user_id, *values in rows.values_list(
            "transaction_id", "user_id", *fields
        ):
            if transaction_id not in ids:
                continue
            if row_user_id != owner_of[transaction_id] or (
                user_id is not None and row_user_id != user_id
            ):
                raise (error or _schedule_owner_error)()
            by_item[name][transaction_id].append(value(values))
    amount_rows, override_rows = by_item["amounts"], by_item["overrides"]
    for item in items:
        if item.id in amount_rows or item.id in override_rows:
            item._schedule_rows = (
                tuple(amount_rows.get(item.id, ())),
                tuple(override_rows.get(item.id, ())),
            )
        else:
            item._schedule_rows = NO_SCHEDULE_ROWS
    return items


class LedgerSyncState(models.Model):
    """The last ledger synchronization of one user.

    ``transactions.services.sync_user_ledger`` writes this row. ``synced_on``
    is the financial date of a synchronization as of that date. It is null
    when the ledger is stale: a ledger input changed after the
    synchronization, or the synchronization used another date.
    ``horizon_end`` is the last date that the synchronization projected.
    ``rules_version`` is the ``transactions.services.LEDGER_RULES_VERSION`` of
    the code that synchronized; a state of other rules is not current.
    """

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="ledger_sync_state"
    )
    synced_on = models.DateField(null=True)
    horizon_end = models.DateField(null=True)
    rules_version = models.PositiveSmallIntegerField(default=0)


# Statement-import models live in their own module and belong to this app.
from ledger.statements import ExternalStatementIdentity, ImportBatch, ImportedRow  # noqa: E402, F401
