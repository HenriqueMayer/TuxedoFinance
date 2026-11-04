# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Shared fixture of the ledger state and trigger tests.

``LedgerSyncStateFixture`` has one owner with a row of every watched model
and a current ledger, synchronized under a fixed clock: ``NOW`` is 12:00 in
the default financial time zone (America/Sao_Paulo).
"""
from datetime import date, datetime, timezone as dt_timezone
from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext

from accounts.models import UserPreference
from banking.credits import save_invoice_credit
from banking.models import (
    Bank, BankAccount, CardInvoice, CardInvoiceCredit, CreditCard, DebitCard, InvoicePayment,
    LoyaltyEntry, LoyaltyProgram, RewardRedemption,
)
from banking.services import create_reward_redemption
from banking.settlements import save_invoice_payment
from categories.models import Category
from core import clock
from transactions.models import LedgerSyncState, OccurrenceOverride, ScheduleAmount, Transaction
from transactions.services import _sync_user_ledger, sync_user_ledger
from transactions.tests.queries import writes


NOW = datetime(2026, 10, 20, 15, 0, tzinfo=dt_timezone.utc)
TODAY = clock.local_date(NOW)
OPENING = date(2026, 1, 1)
STATE_TABLE = '"transactions_ledgersyncstate"'


def clean_save(instance):
    instance.full_clean()
    instance.save()
    return instance


class LedgerSyncStateFixture(TestCase):
    """One owner with a row of every watched model and a current ledger."""

    @classmethod
    def setUpClass(cls):
        # The clock must be fixed before setUpTestData synchronizes the fixture.
        clock_patch = patch('django.utils.timezone.now', return_value=NOW)
        clock_patch.start()
        cls.addClassCleanup(clock_patch.stop)
        super().setUpClass()

    @classmethod
    def setUpTestData(cls):
        cls.user = get_user_model().objects.create_user('ledger-state-owner')
        UserPreference.objects.create(user=cls.user, base_currency='BRL', date_format='DMY')
        cls.expense = Category.objects.create(user=cls.user, name='State expenses', transaction_type='EXPENSE')
        cls.bank = Bank.objects.create(user=cls.user, name='State bank')
        cls.account = clean_save(BankAccount(user=cls.user, bank=cls.bank, name='Checking', currency='BRL',
                                             opening_balance=Decimal('5000.00'), opening_date=OPENING))
        cls.spare_account = clean_save(BankAccount(user=cls.user, bank=cls.bank, name='Spare', currency='BRL'))
        cls.debit = clean_save(DebitCard(user=cls.user, account=cls.account, name='State debit'))
        cls.spare_debit = clean_save(DebitCard(user=cls.user, account=cls.account, name='Spare debit'))
        cls.card = clean_save(CreditCard(user=cls.user, account=cls.account, name='Automatic card',
                                         closing_day=10, due_day=17))
        cls.manual_card = clean_save(CreditCard(user=cls.user, account=cls.account, name='Manual card',
                                                closing_day=5, due_day=12, manual_settlement_from=OPENING))
        cls.spare_card = clean_save(CreditCard(user=cls.user, account=cls.account, name='Spare card',
                                               closing_day=3, due_day=9))
        cls.purchase = cls.source('Groceries', '80.00', 'ACCOUNT', date(2026, 10, 5))
        cls.removable = cls.source('Removable purchase', '12.00', 'DEBIT_CARD', date(2026, 10, 6))
        cls.card_purchase = cls.source('Laptop', '300.00', 'CREDIT_CARD', date(2026, 9, 12))
        # After the closing day: the 2026-11 statement, due 2026-11-17.
        cls.source('Headphones', '45.00', 'CREDIT_CARD', date(2026, 10, 15))
        cls.source('Dinner', '150.00', 'CREDIT_CARD', date(2026, 9, 20), credit_card=cls.manual_card)
        # A recurring source with an amount change from September and a skipped August (R4).
        cls.rent = cls.source('Rent', '500.00', 'ACCOUNT', date(2026, 6, 10), is_fixed=True)
        cls.rent_amount = clean_save(ScheduleAmount(user=cls.user, transaction=cls.rent,
                                                    effective_month=date(2026, 9, 1), amount=Decimal('520.00')))
        cls.rent_skip = clean_save(OccurrenceOverride(user=cls.user, transaction=cls.rent,
                                                      month=date(2026, 8, 1), status='SKIPPED'))
        cls.program = clean_save(LoyaltyProgram(user=cls.user, name='State miles', bank=cls.bank))
        clean_save(LoyaltyEntry(user=cls.user, program=cls.program, direction='CREDIT', kind='ADJUSTMENT',
                                amount=Decimal('10000.00'), date=date(2026, 9, 1)))
        cls.points_purchase = clean_save(LoyaltyEntry(
            user=cls.user, program=cls.program, direction='CREDIT', kind='PURCHASE', amount=Decimal('1000.00'),
            date=date(2026, 10, 3), funding_credit_card=cls.card, cash_amount=Decimal('30.00')))
        cls.redemption = create_reward_redemption(
            user=cls.user, program=cls.program, points=Decimal('2000.00'), target_account=cls.account,
            target_amount=Decimal('40.00'), date=date(2026, 10, 1), iof_amount=Decimal('1.50'),
            iof_account=cls.account, notes='State redemption')
        sync_user_ledger(cls.user)
        cls.credit = save_invoice_credit(CardInvoiceCredit(
            user=cls.user, card=cls.card, category=cls.expense, title='Cashback', amount=Decimal('20.00'),
            date=date(2026, 10, 2), reference_month=date(2026, 10, 1)), user=cls.user)
        manual_invoice = CardInvoice.objects.get(card=cls.manual_card, reference_month=date(2026, 10, 1))
        cls.payment = save_invoice_payment(InvoicePayment(
            user=cls.user, invoice=manual_invoice, account=cls.account, amount=Decimal('100.00'),
            date=date(2026, 10, 12)))
        sync_user_ledger(cls.user)
        cls.invoice = CardInvoice.objects.get(card=cls.card, reference_month=date(2026, 10, 1))

    @classmethod
    def source(cls, title, amount, channel, day, **values):
        instruments = {'ACCOUNT': {'bank_account': cls.account}, 'DEBIT_CARD': {'debit_card': cls.debit},
                       'CREDIT_CARD': {'credit_card': cls.card}}
        values = {**instruments[channel], **values}
        return clean_save(Transaction(user=cls.user, title=title, amount=Decimal(amount), transaction_type='EXPENSE',
                                      category=cls.expense, payment_channel=channel, date=day, **values))

    def setUp(self):
        self.client.force_login(self.user)

    def state(self, user=None):
        return LedgerSyncState.objects.filter(user=user or self.user).values_list('synced_on', 'horizon_end').first()

    def get_counting(self, url, method='get', **options):
        """Request ``url``; return the response, the counted writes and the synchronizations.

        The spy wraps ``_sync_user_ledger``, which every ``sync_user_ledger``
        call runs, so it also counts a view that imports ``sync_user_ledger``.
        """
        with patch('transactions.services._sync_user_ledger', wraps=_sync_user_ledger) as synchronization:
            with CaptureQueriesContext(connection) as queries:
                response = getattr(self.client, method)(url, **options)
        return response, writes(queries), synchronization.call_count

    def changes(self):
        """Return ``label -> (model, ORM change)``; each change saves or deletes one row."""
        def save(instance, **values):
            def change():
                for field, value in values.items():
                    setattr(instance, field, value)
                instance.save()
            return change

        return {
            'Transaction save': (Transaction, save(self.purchase, amount=Decimal('81.00'))),
            'Transaction delete': (Transaction, self.removable.delete),
            'BankAccount save': (BankAccount, save(self.account, name='Renamed checking')),
            'BankAccount delete': (BankAccount, self.spare_account.delete),
            'DebitCard save': (DebitCard, save(self.debit, name='Renamed debit')),
            'DebitCard delete': (DebitCard, self.spare_debit.delete),
            'CreditCard save': (CreditCard, save(self.card, due_day=18)),
            'CreditCard delete': (CreditCard, self.spare_card.delete),
            'CardInvoiceCredit save': (CardInvoiceCredit, save(self.credit, amount=Decimal('25.00'))),
            'CardInvoiceCredit delete': (CardInvoiceCredit, self.credit.delete),
            'LoyaltyEntry save': (LoyaltyEntry, save(self.points_purchase, cash_amount=Decimal('35.00'))),
            'LoyaltyEntry delete': (LoyaltyEntry, self.points_purchase.delete),
            'RewardRedemption save': (RewardRedemption, save(self.redemption, iof_amount=Decimal('2.00'))),
            'RewardRedemption delete': (RewardRedemption, self.redemption.delete),
            'InvoicePayment save': (InvoicePayment, save(self.payment, amount=Decimal('90.00'))),
            'InvoicePayment delete': (InvoicePayment, self.payment.delete),
            'ScheduleAmount save': (ScheduleAmount, save(self.rent_amount, amount=Decimal('530.00'))),
            'ScheduleAmount delete': (ScheduleAmount, self.rent_amount.delete),
            'OccurrenceOverride save': (OccurrenceOverride, save(self.rent_skip, status='ADJUSTED',
                                                                 amount=Decimal('450.00'))),
            'OccurrenceOverride delete': (OccurrenceOverride, self.rent_skip.delete),
        }
