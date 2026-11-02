from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy

from banking.models import BankAccount, CreditCard, DebitCard
from categories.models import Category
from transactions import schedule
from transactions.projection import validate_occurrences, ProjectionLimitExceeded


class Transaction(models.Model):
    MAX_INSTALLMENTS = 48

    class TransactionType(models.TextChoices):
        INCOME = 'INCOME', gettext_lazy('Income')
        EXPENSE = 'EXPENSE', gettext_lazy('Expense')

    class PaymentChannel(models.TextChoices):
        ACCOUNT = 'ACCOUNT', gettext_lazy('Bank account')
        PIX = 'PIX', gettext_lazy('PIX')
        DEBIT_CARD = 'DEBIT_CARD', gettext_lazy('Debit card')
        CREDIT_CARD = 'CREDIT_CARD', gettext_lazy('Credit card')

    class BillChoice(models.IntegerChoices):
        CURRENT = 0, gettext_lazy('Current bill')
        NEXT = 1, gettext_lazy('Next bill')

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='transactions'
    )
    title = models.CharField(max_length=150)
    amount = models.DecimalField(
        max_digits=16,
        decimal_places=2,
        validators=[MinValueValidator(Decimal('0.01'))],
    )
    transaction_type = models.CharField(max_length=20, choices=TransactionType.choices)
    category = models.ForeignKey(
        Category, on_delete=models.PROTECT, related_name='transactions'
    )
    payment_channel = models.CharField(max_length=20, choices=PaymentChannel.choices)
    bank_account = models.ForeignKey(
        BankAccount,
        on_delete=models.PROTECT,
        related_name='transactions',
        null=True,
        blank=True,
    )
    debit_card = models.ForeignKey(
        DebitCard,
        on_delete=models.PROTECT,
        related_name='transactions',
        null=True,
        blank=True,
    )
    credit_card = models.ForeignKey(
        CreditCard,
        on_delete=models.PROTECT,
        related_name='transactions',
        null=True,
        blank=True,
    )
    installments = models.PositiveSmallIntegerField(
        default=1,
        validators=[MinValueValidator(1), MaxValueValidator(MAX_INSTALLMENTS)],
    )
    installment_start = models.PositiveSmallIntegerField(
        default=1,
        validators=[MinValueValidator(1), MaxValueValidator(MAX_INSTALLMENTS)],
    )
    billing_override = models.PositiveSmallIntegerField(
        choices=BillChoice.choices, null=True, blank=True, default=None
    )
    is_fixed = models.BooleanField(default=False)
    fixed_until = models.DateField(null=True, blank=True)
    date = models.DateField()
    notes = models.TextField(blank=True)
    reward_redemption = models.OneToOneField(
        'banking.RewardRedemption', on_delete=models.CASCADE,
        related_name='iof_transaction', null=True, blank=True, editable=False,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-date', '-created_at']
        constraints = [
            models.CheckConstraint(
                condition=models.Q(amount__gt=0),
                name='transactions_amount_gt_zero',
            ),
            models.CheckConstraint(
                condition=models.Q(installment_start__gte=1, installment_start__lte=models.F('installments')),
                name='transactions_installment_start_range',
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(
                        payment_channel__in=['ACCOUNT', 'PIX'],
                        bank_account__isnull=False,
                        debit_card__isnull=True,
                        credit_card__isnull=True,
                    )
                    | models.Q(
                        payment_channel='DEBIT_CARD',
                        bank_account__isnull=True,
                        debit_card__isnull=False,
                        credit_card__isnull=True,
                    )
                    | models.Q(
                        payment_channel='CREDIT_CARD',
                        bank_account__isnull=True,
                        debit_card__isnull=True,
                        credit_card__isnull=False,
                    )
                ),
                name='transactions_coherent_payment_instrument',
            ),
        ]

    def __str__(self):
        return f'{self.title} ({self.get_transaction_type_display()})'

    @property
    def display_title(self):
        return _('IOF on reward redemption') if self.reward_redemption_id else self.title

    @property
    def native_currency(self):
        account = self.payment_account
        return account.currency if account else ''

    def clean(self):
        errors = {}
        instruments = {
            'bank_account': self.bank_account if self.bank_account_id else None,
            'debit_card': self.debit_card if self.debit_card_id else None,
            'credit_card': self.credit_card if self.credit_card_id else None,
        }
        expected = {
            self.PaymentChannel.ACCOUNT: 'bank_account',
            self.PaymentChannel.PIX: 'bank_account',
            self.PaymentChannel.DEBIT_CARD: 'debit_card',
            self.PaymentChannel.CREDIT_CARD: 'credit_card',
        }.get(self.payment_channel)
        selected = [name for name, instrument in instruments.items() if instrument]
        if expected and selected != [expected]:
            errors['payment_channel'] = _(
                '%(payment_channel)s requires only %(instrument)s.'
            ) % {
                'payment_channel': self.get_payment_channel_display(),
                'instrument': self._meta.get_field(expected).verbose_name,
            }

        owned = {'category': self.category if self.category_id else None, **instruments}
        for field, related in owned.items():
            if related and self.user_id and related.user_id != self.user_id:
                errors[field] = _('This selection must belong to the transaction owner.')

        if (
            self.category_id
            and self.category.transaction_type
            and self.category.transaction_type != self.transaction_type
        ):
            errors['category'] = _(
                'This category is available only for %(transaction_type)s transactions.'
            ) % {'transaction_type': self.category.get_transaction_type_display().lower()}

        if self.transaction_type == self.TransactionType.INCOME and self.payment_channel in {
            self.PaymentChannel.DEBIT_CARD,
            self.PaymentChannel.CREDIT_CARD,
        }:
            errors['payment_channel'] = _(
                'Income must be received in a bank account or by PIX.'
            )
        if (
            self.payment_channel == self.PaymentChannel.PIX
            and self.bank_account_id
            and not self.bank_account.pix_enabled
        ):
            errors['bank_account'] = _('PIX is disabled for this account.')
        if self.installments and self.installments > 1:
            if not self.is_credit_card:
                errors['installments'] = _(
                    'Installments are only available for credit cards.'
                )
            if self.is_fixed:
                errors['installments'] = _(
                    'A fixed transaction cannot use installments.'
                )
        if self.installment_start and self.installments and self.installment_start > self.installments:
            errors['installment_start'] = _('The first tracked installment cannot exceed the installment count.')
        if self.installment_start and self.installment_start > 1 and (not self.is_credit_card or self.is_fixed):
            errors['installment_start'] = _('A later starting installment requires a non-recurring credit-card purchase.')
        if self.billing_override is not None and not self.is_credit_card:
            errors['billing_override'] = _(
                'Bill choice is only available for credit cards.'
            )
        if self.fixed_until:
            if not self.is_fixed:
                errors['fixed_until'] = _(
                    'Only fixed transactions can have an end date.'
                )
            elif self.date and (self.fixed_until.year, self.fixed_until.month) < (
                self.date.year,
                self.date.month,
            ):
                errors['fixed_until'] = _(
                    'The end month cannot precede the start month.'
                )
        account = self.payment_account
        if account and account.predates_opening(self.date):
            errors['date'] = _('The transaction cannot precede the account opening balance date.')
        try:
            validate_occurrences(self)
        except ProjectionLimitExceeded as error:
            errors['date'] = error
        if errors:
            raise ValidationError(errors)

    @property
    def transaction_date(self):
        """Read-only transition alias for projection consumers."""
        return self.date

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
    def payment_name(self):
        instrument = self.bank_account or self.debit_card or self.credit_card
        return instrument.name if instrument else ''

    @property
    def payment_label(self):
        account = self.payment_account
        if self.bank_account_id and account:
            return f'{account.bank.name} > {account.name}'
        if account:
            return f'{account.bank.name} > {account.name} / {self.payment_name}'
        return self.payment_name

    @property
    def is_installment_plan(self):
        return self.installments > 1

    # The schedule helpers below are thin wrappers over the rule functions of
    # the occurrence engine, transactions.schedule. Each one calculates one
    # month directly, without a visit to the earlier months. The exception is
    # category_allocations_for_month: for a split installment plan it replays
    # the split of each earlier installment (at most 47; a legacy fixed row
    # with installments replays once per month of its offset). The readers in
    # dashboard, planning and sandbox use schedule.expand; the helpers stay for
    # the banking views, invoice credits and tests
    # (docs/apps/transactions.md#occurrence-engine).

    @property
    def installment_amount(self):
        return schedule.installment_amount(self.amount, self.installments)

    @property
    def first_installment_amount(self):
        return schedule.first_installment_amount(self.amount, self.installments)

    def calendar_months_to(self, year, month):
        return schedule.months_between(self.date, year, month)

    @property
    def billing_offset(self):
        if not self.is_credit_card or not self.credit_card_id:
            return 0
        return schedule.billing_offset(self.date, self.credit_card.closing_day, self.billing_override)

    def months_from_start(self, year, month):
        return schedule.months_between(self.date, year, month) - self.billing_offset

    @property
    def last_fixed_offset(self):
        return schedule.last_fixed_offset(self.is_fixed, self.date, self.fixed_until)

    @property
    def billed_month(self):
        return schedule.offset_month(self.date, self.billing_offset)

    @property
    def payment_date(self):
        if not self.is_credit_card:
            return self.date
        billed = self.billed_month
        return self.credit_card.due_date_for(billed) if billed else None

    def amount_for_month(self, year, month):
        is_fixed = self.is_fixed
        return schedule.amount_at(
            self.months_from_start(year, month), self.amount, is_fixed,
            self.last_fixed_offset if is_fixed else None, self.installments, self.installment_start,
        )

    def amount_through_month(self, year, month):
        is_fixed = self.is_fixed
        return schedule.amount_through(
            self.months_from_start(year, month), self.amount, is_fixed,
            self.last_fixed_offset if is_fixed else None, self.installments, self.installment_start,
        )

    @staticmethod
    def _split_amount(amount, capacities):
        return schedule.split_amount(amount, capacities)

    def category_allocations_for(self, amount):
        """Allocate one event with deterministic largest-remainder cents."""
        rows = list(self.splits.all()) if self.pk else []
        if not rows:
            return [(self.category, amount)]
        return [(row.category, value) for row, value in zip(rows, schedule.split_amount(amount, [row.amount for row in rows]))]

    def category_allocations_for_month(self, year, month):
        amount = self.amount_for_month(year, month)
        if not self.is_installment_plan or not amount:
            return self.category_allocations_for(amount)
        rows = list(self.splits.all()) if self.pk else []
        if not rows:
            return [(self.category, amount)]
        values = schedule.installment_split(
            self.months_from_start(year, month), [row.amount for row in rows],
            self.first_installment_amount, self.installment_amount,
        )
        return [(row.category, value) for row, value in zip(rows, values)]

    def schedule_source(self, *, splits=False):
        """Return the occurrence-engine value of this transaction (``schedule.ScheduleSource``).

        The value uses the loaded instrument objects. ``splits=True`` adds the
        split capacities for ``schedule.expand(..., allocations=True)``; it
        reads ``self.splits``, so prefetch them for many transactions. An
        unsaved transaction has no split rows.
        """
        account = self.payment_account
        card = self.credit_card if self.is_credit_card and self.credit_card_id else None
        # ``id`` is the primary key of both models; the ``pk`` property is
        # slower, and synchronization calls this for every source.
        instrument = schedule.instrument(
            self.payment_channel, self.bank_account_id or self.debit_card_id or self.credit_card_id,
            account.id if account is not None else None,
            card.closing_day if card is not None else None, card.due_day if card is not None else None,
        )
        capacities = None
        if splits:
            capacities = tuple((row.category_id, row.amount) for row in self.splits.all()) if self.id else ()
        return schedule.ScheduleSource(
            schedule.TRANSACTION, self.id, self.date, self.amount,
            account.currency if account is not None else '', self.transaction_type, instrument,
            self.is_fixed, self.fixed_until, self.installments, self.installment_start,
            self.billing_override, self.category_id, capacities,
        )


class TransactionSplit(models.Model):
    transaction = models.ForeignKey(Transaction, on_delete=models.CASCADE, related_name='splits')
    category = models.ForeignKey(Category, on_delete=models.PROTECT, related_name='transaction_splits')
    amount = models.DecimalField(max_digits=16, decimal_places=2, validators=[MinValueValidator(Decimal('0.01'))])

    class Meta:
        ordering = ['pk']
        constraints = [
            models.CheckConstraint(condition=models.Q(amount__gt=0), name='transactions_split_amount_gt_zero'),
            models.UniqueConstraint(fields=['transaction', 'category'], name='transactions_unique_split_category'),
        ]

    def clean(self):
        if self.transaction_id and self.category_id:
            if self.category.user_id != self.transaction.user_id:
                raise ValidationError({'category': _('This category must belong to the transaction owner.')})
            if self.category.transaction_type and self.category.transaction_type != self.transaction.transaction_type:
                raise ValidationError({'category': _('Choose a category compatible with the transaction type.')})


class LedgerSyncState(models.Model):
    """The last ledger synchronization of one user (docs/apps/transactions.md#synchronization-state).

    ``transactions.services.sync_user_ledger`` writes this row. ``synced_on``
    is the financial date of a synchronization as of that date. It is null
    when the ledger is stale: a ledger input changed after the
    synchronization, or the synchronization used another date.
    ``horizon_end`` is the last date that the synchronization projected.
    ``rules_version`` is the ``transactions.services.LEDGER_RULES_VERSION`` of
    the code that synchronized; a state of other rules is not current.
    """

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                                related_name='ledger_sync_state')
    synced_on = models.DateField(null=True)
    horizon_end = models.DateField(null=True)
    rules_version = models.PositiveSmallIntegerField(default=0)
