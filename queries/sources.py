# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Owner-checked collections of one owner's records (docs/apps/queries.md#ownership).

``OwnedSources`` generalizes ``planning.cash_engine._owned_sources``. Each
collection is loaded when a read first needs it, with one SQL query (the
invoices with their payments use two), and is then kept. Each account, bank,
card and category is loaded once and attached to the records that refer to
it, instead of a join for each record. A reference to a record of another
owner raises ``OwnershipError`` when the collection loads.

Each collection is a superset in model order. A read filters it in Python
with its own exact predicate; a filter of a loaded tuple keeps the order of
the SQL query.
"""
from functools import cached_property

from django.db.models import Exists, OuterRef, prefetch_related_objects

from banking.credit_reporting import InvoiceCreditOccurrence
from banking.models import (
    BankAccount,
    CardInvoice,
    CardInvoiceCredit,
    CreditCard,
    DebitCard,
    LoyaltyEntry,
    RewardRedemption,
)
from categories.models import Category
from investments.models import Investment, InvestmentProduct
from transactions.models import Transaction, attach_schedule_rows

from queries.types import OwnershipError


def _owned(found, pk):
    """Return the record with ``pk`` from an owned collection, or raise ``OwnershipError``."""
    try:
        return found[pk]
    except KeyError:
        raise OwnershipError() from None


class OwnedSources:
    """The lazily loaded, owner-checked records of one user.

    A value belongs to one reader, so to one request and one user. It never
    writes. The records that it attaches are shared: two transactions on one
    account refer to the same ``BankAccount`` instance.
    """

    def __init__(self, user):
        self.user = user
        self.user_id = user.pk
        self._splits_loaded = False

    # Accounts, cards and categories.

    @cached_property
    def accounts(self):
        """The owner's bank accounts in model order (``bank__name, name, currency``)."""
        accounts = tuple(BankAccount.objects.filter(user=self.user).select_related('bank'))
        banks = {}
        for account in accounts:
            if account.bank.user_id != self.user_id:
                raise OwnershipError()
            # One Bank instance for all accounts of a bank.
            account.bank = banks.setdefault(account.bank_id, account.bank)
        return accounts

    @cached_property
    def accounts_by_id(self):
        """The owner's bank accounts by primary key."""
        return {account.pk: account for account in self.accounts}

    @cached_property
    def account_ids(self):
        """The primary keys of the owner's bank accounts."""
        return frozenset(self.accounts_by_id)

    @cached_property
    def banks(self):
        """The banks of the owner's accounts by primary key."""
        return {account.bank_id: account.bank for account in self.accounts}

    def _cards(self, model):
        accounts = self.accounts_by_id
        cards = {card.pk: card for card in model.objects.filter(user=self.user)}
        for card in cards.values():
            card.account = _owned(accounts, card.account_id)
        return cards

    @cached_property
    def debit_cards(self):
        """The owner's debit cards by primary key, each with its owned account attached."""
        return self._cards(DebitCard)

    @cached_property
    def credit_cards(self):
        """The owner's credit cards by primary key, each with its owned account attached."""
        return self._cards(CreditCard)

    @cached_property
    def categories(self):
        """The owner's categories by primary key."""
        return {category.pk: category for category in Category.objects.filter(user=self.user)}

    # Engine sources.

    @cached_property
    def transactions(self):
        """The owner's transactions in model order (``-date, -created_at``).

        This is the SQL order of the old dashboard reads (``dashboard.services._transactions``, deleted in package 2.2).
        The category, the account and the cards of each transaction are
        attached; the split rows load only with ``load_splits()``. The R4
        rows (amount changes and month overrides) are attached too: the
        ``with_schedule_flags`` annotation is in the same SELECT, and the
        rows of flagged transactions add at most two queries. A row of
        another owner raises ``OwnershipError``.
        """
        accounts, debit_cards, credit_cards = self.accounts_by_id, self.debit_cards, self.credit_cards
        categories = self.categories
        items = tuple(attach_schedule_rows(Transaction.objects.filter(user=self.user).with_schedule_flags(),
                                           user_id=self.user_id, error=OwnershipError))
        for item in items:
            item.category = _owned(categories, item.category_id)
            if item.bank_account_id is not None:
                item.bank_account = _owned(accounts, item.bank_account_id)
            if item.debit_card_id is not None:
                item.debit_card = _owned(debit_cards, item.debit_card_id)
            if item.credit_card_id is not None:
                item.credit_card = _owned(credit_cards, item.credit_card_id)
            if item.payment_account is None:
                raise OwnershipError()
        return items

    @cached_property
    def confirmation_sources(self):
        """The owner's transactions that require confirmation of each month (R4), in model order.

        When ``transactions`` is already loaded, this filters it without a
        query. Otherwise one ``EXISTS`` query looks for such a transaction
        first, so an owner without one never loads the whole collection.
        """
        if 'transactions' not in self.__dict__ and not Transaction.objects.filter(
                user=self.user, requires_confirmation=True).exists():
            return ()
        return tuple(item for item in self.transactions if item.requires_confirmation)

    def load_splits(self):
        """Load the category split rows of all transactions once (one query).

        ``Transaction.schedule_source(splits=True)`` and the category reads
        then read the rows without a query. Each split category is owned and
        attached.
        """
        if self._splits_loaded:
            return
        items = self.transactions
        categories = self.categories
        prefetch_related_objects(list(items), 'splits')
        for item in items:
            for split in item.splits.all():
                split.category = _owned(categories, split.category_id)
        self._splits_loaded = True

    @cached_property
    def credits(self):
        """The owner's invoice credits in model order (``-date, -pk``), with card and category attached."""
        credit_cards, categories = self.credit_cards, self.categories
        credits = tuple(CardInvoiceCredit.objects.filter(user=self.user))
        for credit in credits:
            credit.card = _owned(credit_cards, credit.card_id)
            credit.category = _owned(categories, credit.category_id)
        return credits

    @cached_property
    def report_items(self):
        """The transactions, then an ``InvoiceCreditOccurrence`` for each credit.

        This is the order of the old ``dashboard.services._transactions`` (deleted in package 2.2).
        """
        return self.transactions + tuple(InvoiceCreditOccurrence(credit) for credit in self.credits)

    # Bank costs.

    @cached_property
    def loyalty_purchases(self):
        """The owner's points purchases in any direction, in model order (``-date, -pk``).

        The program and the funding account or card are owned and attached.
        An entry with a cash amount and no funding instrument raises
        ``OwnershipError``, because its cash has no owned account.
        """
        accounts, credit_cards = self.accounts_by_id, self.credit_cards
        entries = tuple(LoyaltyEntry.objects.filter(
            user=self.user, kind=LoyaltyEntry.Kind.PURCHASE,
        ).select_related('program'))
        for entry in entries:
            if entry.program.user_id != self.user_id:
                raise OwnershipError()
            if entry.funding_account_id is not None:
                entry.funding_account = _owned(accounts, entry.funding_account_id)
            if entry.funding_credit_card_id is not None:
                entry.funding_credit_card = _owned(credit_cards, entry.funding_credit_card_id)
            if entry.cash_amount is not None and entry.funding_account_id is None and entry.funding_credit_card_id is None:
                raise OwnershipError()
        return entries

    @cached_property
    def reward_iof(self):
        """The owner's reward redemptions with IOF, in model order (``-date, -created_at``).

        The IOF account or card is owned and attached. ``has_iof_transaction``
        tells whether a generated IOF transaction exists: the expense reads
        count only redemptions without it, because the transaction already
        counts the IOF (the old ``dashboard.services._banking_expenses_for_month``).
        """
        accounts, credit_cards = self.accounts_by_id, self.credit_cards
        redemptions = tuple(RewardRedemption.objects.filter(
            user=self.user, iof_amount__gt=0,
        ).annotate(has_iof_transaction=Exists(Transaction.objects.filter(reward_redemption=OuterRef('pk')))))
        for redemption in redemptions:
            if redemption.iof_account_id is not None:
                redemption.iof_account = _owned(accounts, redemption.iof_account_id)
            if redemption.iof_credit_card_id is not None:
                redemption.iof_credit_card = _owned(credit_cards, redemption.iof_credit_card_id)
            if redemption.iof_account_id is None and redemption.iof_credit_card_id is None:
                raise OwnershipError()
        return redemptions

    # Investments and invoices.

    @cached_property
    def investment_cash_legs(self):
        """Deposits and withdrawals of investment products, in model order (``-date, -created_at``).

        The source and destination accounts are owned and attached.
        """
        accounts = self.accounts_by_id
        operations = tuple(Investment.objects.filter(
            user=self.user,
            product__purpose=InvestmentProduct.Purpose.INVESTMENT,
            kind__in=(Investment.Kind.DEPOSIT, Investment.Kind.WITHDRAWAL),
        ))
        for operation in operations:
            if operation.source_account_id is not None:
                operation.source_account = _owned(accounts, operation.source_account_id)
            if operation.destination_account_id is not None:
                operation.destination_account = _owned(accounts, operation.destination_account_id)
        return operations

    @cached_property
    def invoices(self):
        """The owner's card invoices in model order (``-reference_month, card__name``).

        Two queries: the invoices with their settlement movements, then their
        payments. The card, each payment and its account, and the settlement
        movement and its account are owned and attached.
        """
        accounts, credit_cards = self.accounts_by_id, self.credit_cards
        invoices = tuple(CardInvoice.objects.filter(user=self.user)
                         .select_related('settlement_movement').prefetch_related('payments'))
        for invoice in invoices:
            invoice.card = _owned(credit_cards, invoice.card_id)
            for payment in invoice.payments.all():
                if payment.user_id != self.user_id:
                    raise OwnershipError()
                payment.account = _owned(accounts, payment.account_id)
            movement = getattr(invoice, 'settlement_movement', None)
            if movement is not None:
                if movement.user_id != self.user_id:
                    raise OwnershipError()
                movement.account = _owned(accounts, movement.account_id)
        return invoices
