# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The incurred part of a card statement in a cash capture comes from engine occurrences.

The incurred amount of a statement through a date counts its occurrences with
an economic date on or before that date. These tests name the cutoff day, the
event date of a fixed card source, a legacy fixed row with installments and
the legacy rule for a stored invoice whose reference month is not the first
day of a month.
"""
from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase

from banking.models import Bank, BankAccount, CardInvoice, CreditCard, InvoicePayment, LoyaltyEntry, LoyaltyProgram
from categories.models import Category
from sandbox.cash_flow import capture_snapshot
from transactions.models import Transaction


D = Decimal


class IncurredStatementTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = get_user_model().objects.create_user('incurred-statements')
        bank = Bank.objects.create(user=cls.user, name='Bank')
        cls.account = BankAccount.objects.create(user=cls.user, bank=bank, name='Cash', currency='BRL',
                                                 opening_balance=D('1000.00'), opening_date=date(2026, 1, 1))
        cls.category = Category.objects.create(user=cls.user, name='Spending', transaction_type='EXPENSE')

    def card(self, closing_day, due_day, **values):
        return CreditCard.objects.create(user=self.user, account=self.account, name='Card', closing_day=closing_day,
                                         due_day=due_day, **values)

    def purchase(self, card, amount, day, **values):
        return Transaction.objects.create(
            user=self.user, title='Card purchase', amount=D(amount), transaction_type='EXPENSE',
            category=self.category, payment_channel='CREDIT_CARD', credit_card=card, date=day, **values,
        )

    def test_statement_counts_occurrences_through_the_cutoff_by_economic_date(self):
        card = self.card(24, 31)
        # The day is after the closing day: the October statement holds the
        # event of 28 September and is due on 31 October, after the cutoff.
        self.purchase(card, '100.00', date(2026, 1, 28), is_fixed=True)
        # A purchase on the cutoff day is incurred by the cutoff.
        self.purchase(card, '7.00', date(2026, 10, 15))
        snapshot = capture_snapshot(self.user, date(2026, 10, 15), months=2)
        events = {event['source_key']: event for event in snapshot['events']}
        october = events[f'card:{card.pk}:invoice:2026-10']
        self.assertEqual((october['native_amount'], october['incurred_amount'], october['evidence_kind']),
                         ('107.00', '107.00', 'incurred_obligation'))
        # The November statement holds the event of 28 October, after the cutoff.
        november = events[f'card:{card.pk}:invoice:2026-11']
        self.assertEqual((november['native_amount'], november['incurred_amount'], november['evidence_kind']),
                         ('100.00', '0.00', 'scheduled'))

    def test_legacy_fixed_row_with_installments_is_incurred_from_its_first_month(self):
        # Model validation rejects this row. Its amounts follow the fixed rule
        # from September 2026, although synchronization starts it at its
        # installment_start (November). The statement of October also holds a
        # purchase after the cutoff, so its movement is more than the incurred part.
        card = self.card(24, 31)
        self.purchase(card, '50.00', date(2026, 9, 10), is_fixed=True, installments=3, installment_start=3)
        self.purchase(card, '100.00', date(2026, 10, 20))
        snapshot = capture_snapshot(self.user, date(2026, 10, 15), months=2)
        events = {event['source_key']: event for event in snapshot['events']}
        october = events[f'card:{card.pk}:invoice:2026-10']
        self.assertEqual((october['native_amount'], october['incurred_amount'], october['evidence_kind']),
                         ('100.00', '50.00', 'incurred_obligation'))

    def test_legacy_invoice_day_counts_transactions_by_month_and_no_points_purchase(self):
        # CardInvoice.clean requires the first day of a month; a legacy stored
        # invoice can have another day. With a confirmed payment it stays in
        # the plan, and points purchases never counted in it.
        card = self.card(5, 20, manual_settlement_from=date(2026, 1, 1))
        self.purchase(card, '100.00', date(2026, 10, 2))
        program = LoyaltyProgram.objects.create(user=self.user, name='Miles')
        LoyaltyEntry.objects.create(user=self.user, program=program, direction='CREDIT', kind='PURCHASE',
                                    amount=D('1000'), cash_amount=D('40.00'), funding_credit_card=card,
                                    date=date(2026, 10, 3))
        invoice = CardInvoice.objects.bulk_create([CardInvoice(
            user=self.user, card=card, reference_month=date(2026, 10, 15), due_date=date(2026, 10, 20),
            amount=D('100.00'), manual_settlement=True,
        )])[0]
        # A payment after the plan end keeps the debt at the end as evidence.
        InvoicePayment.objects.bulk_create([InvoicePayment(user=self.user, invoice=invoice, account=self.account,
                                                           amount=D('5.00'), date=date(2026, 11, 5))])
        snapshot = capture_snapshot(self.user, date(2026, 9, 30), months=1)
        obligations = [(row['reference_month'], row['native_amount']) for row in snapshot['obligations_after_end']]
        self.assertEqual(obligations, [('2026-10-15', '100.00')])
