# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The reads that package 2.2 added for the dashboard adapters (design 2.2, section 1.1).

- ``instrument_activity``: the expenses and income of each instrument, with
  rows in first-touch order across both item types (item 7);
- ``bank_cost_sources``: the records of the bank costs of one month (item 8);
- ``instrument_key``: the row key of an item (item 6);
- ``InvoiceObligation.reference_month``: the statement month of a manual
  obligation, for the invoice label of the chart composition (item 5).

The owner of ``build_owner`` has a card that closes on the 25th and is due on
the 5th of the next month, so a card purchase of October is paid in November.
"""
from datetime import date
from decimal import Decimal

from django.test import TestCase

from banking.models import BankAccount, CardInvoice, ExchangeRate, LoyaltyEntry, LoyaltyProgram, RewardRedemption
from queries.reader import FinanceReader
from queries.spending import bank_cost_sources, bank_costs, instrument_activity, instrument_key
from queries.tests.fixtures import ClockMixin, MATRIX_TODAY, add_transaction, assert_no_ties, build_owner, read_only
from queries.types import Basis, Period
from transactions.services import sync_user_ledger


D = Decimal
OCT, NOV, DEC = date(2026, 10, 1), date(2026, 11, 1), date(2026, 12, 1)
STATEMENT, PAYMENT = Basis.STATEMENT, Basis.PAYMENT


def text(money):
    return str(money.amount)


class InstrumentActivityTests(ClockMixin, TestCase):
    TODAY = MATRIX_TODAY

    @classmethod
    def setUpTestData(cls):
        cls.owner = owner = build_owner('activity-owner')
        # List order is the latest date first: the salary, the card purchase,
        # the PIX payment, then the debit purchase.
        add_transaction(owner, '900.00', date(2026, 10, 20), kind='INCOME')
        add_transaction(owner, '100.00', date(2026, 10, 15), channel='CREDIT_CARD')
        add_transaction(owner, '30.00', date(2026, 10, 12))
        add_transaction(owner, '12.00', date(2026, 10, 3), channel='DEBIT_CARD')
        assert_no_ties(owner.user)

    def reader(self):
        return FinanceReader(self.owner.user, base_currency='BRL')

    def test_rows_are_in_first_touch_order_across_expenses_and_income(self):
        owner = self.owner
        with read_only():
            activity = instrument_activity(self.reader(), Period((OCT,)), STATEMENT)
        self.assertEqual(
            [(row.key, row.ref_id, str(row.label), str(row.short_label), str(row.group_label),
              text(row.expenses), text(row.income)) for row in activity.rows],
            [
                (f'account:{owner.account.pk}', owner.account.pk, f'{owner.bank.name} > {owner.account.name}',
                 owner.account.name, owner.bank.name, '30.00', '900.00'),
                (f'cc:{owner.credit_card.pk}', owner.credit_card.pk,
                 f'{owner.bank.name} > {owner.account.name} / {owner.credit_card.name}',
                 owner.credit_card.name, owner.bank.name, '100.00', '0.00'),
                (f'dc:{owner.debit_card.pk}', owner.debit_card.pk,
                 f'{owner.bank.name} > {owner.account.name} / {owner.debit_card.name}',
                 owner.debit_card.name, owner.bank.name, '12.00', '0.00'),
            ],
        )
        self.assertEqual((text(activity.expenses), text(activity.income)), ('142.00', '900.00'))
        self.assertTrue(activity.completeness.complete)

    def test_the_payment_basis_moves_a_card_row_to_its_due_month(self):
        reader = self.reader()
        card = f'cc:{self.owner.credit_card.pk}'
        october = instrument_activity(reader, Period((OCT,)), PAYMENT)
        november = instrument_activity(reader, Period((NOV,)), PAYMENT)
        self.assertNotIn(card, [row.key for row in october.rows])
        self.assertEqual(text(october.expenses), '42.00')
        self.assertEqual([(row.key, text(row.expenses)) for row in november.rows], [(card, '100.00')])

    def test_a_period_without_amounts_has_no_rows(self):
        activity = instrument_activity(self.reader(), Period((DEC,)), STATEMENT)
        self.assertEqual((activity.rows, text(activity.expenses), text(activity.income)), ((), '0.00', '0.00'))

    def test_instrument_key(self):
        owner = self.owner
        items = {item.payment_channel + item.transaction_type: item for item in self.reader().sources.transactions}
        self.assertEqual(instrument_key(items['CREDIT_CARDEXPENSE'], income=False), f'cc:{owner.credit_card.pk}')
        self.assertEqual(instrument_key(items['DEBIT_CARDEXPENSE'], income=False), f'dc:{owner.debit_card.pk}')
        self.assertEqual(instrument_key(items['PIXEXPENSE'], income=False), f'account:{owner.account.pk}')
        self.assertEqual(instrument_key(items['PIXINCOME'], income=True), f'account:{owner.account.pk}')


class BankCostSourceTests(ClockMixin, TestCase):
    TODAY = MATRIX_TODAY

    @classmethod
    def setUpTestData(cls):
        cls.owner = owner = build_owner('cost-owner')
        cls.dollar = BankAccount.objects.create(
            user=owner.user, bank=owner.bank, name='Dollar', currency='USD', opening_balance=D('0.00'),
            opening_date=date(2020, 1, 1))
        program = LoyaltyProgram.objects.create(user=owner.user, name='Miles')
        # A card purchase: statement October, due 5 November.
        cls.card_points = LoyaltyEntry.objects.create(
            user=owner.user, program=program, direction='CREDIT', kind='PURCHASE', amount=D('1000.00'),
            date=date(2026, 10, 15), funding_credit_card=owner.credit_card, cash_amount=D('40.00'))
        # An account purchase in a currency without a rate.
        cls.dollar_points = LoyaltyEntry.objects.create(
            user=owner.user, program=program, direction='CREDIT', kind='PURCHASE', amount=D('100.00'),
            date=date(2026, 10, 16), funding_account=cls.dollar, cash_amount=D('5.00'))
        # A legacy IOF on the account, without its generated transaction.
        cls.iof = RewardRedemption.objects.create(
            user=owner.user, program=program, points=D('100.00'), target_account=owner.account,
            target_amount=D('10.00'), iof_amount=D('1.50'), iof_account=owner.account, date=date(2026, 10, 20))

    def reader(self):
        return FinanceReader(self.owner.user, base_currency='BRL')

    def sources(self, reader, month, basis, **values):
        missing = set()
        found = bank_cost_sources(reader, month, basis, missing, **values)
        return [(row.model, row.record_id, None if row.program_name is None else str(row.program_name),
                 row.date, text(row.value)) for row in found], missing

    def test_sources_follow_the_basis_month_and_equal_the_bank_costs(self):
        reader = self.reader()
        purchase = ('loyaltyentry', self.card_points.pk, 'Miles', date(2026, 10, 15), '40.00')
        iof = ('rewardredemption', self.iof.pk, None, date(2026, 10, 20), '1.50')
        with read_only():
            self.assertEqual(self.sources(reader, OCT, STATEMENT), ([purchase, iof], {'USD'}))
            self.assertEqual(self.sources(reader, OCT, PAYMENT), ([iof], {'USD'}))
            self.assertEqual(self.sources(reader, NOV, PAYMENT), ([purchase], set()))
        for month, basis in ((OCT, STATEMENT), (OCT, PAYMENT), (NOV, PAYMENT)):
            with self.subTest(month=month, basis=basis):
                rows, _missing = self.sources(reader, month, basis)
                self.assertEqual(sum((D(row[-1]) for row in rows), D('0.00')),
                                 bank_costs(reader, month, basis, set()))

    def test_a_cutoff_keeps_only_realized_costs(self):
        reader = self.reader()
        self.assertEqual([row[1] for row in self.sources(reader, OCT, STATEMENT, through=date(2026, 10, 18))[0]],
                         [self.card_points.pk])
        # On the payment basis a card cost is realized on its due date.
        self.assertEqual(self.sources(reader, NOV, PAYMENT, through=date(2026, 11, 4))[0], [])

    def test_a_cost_with_a_rate_is_a_source(self):
        ExchangeRate.objects.create(user=self.owner.user, from_currency='USD', to_currency='BRL', rate=D('5'),
                                    effective_date=date(2026, 10, 1))
        rows, missing = self.sources(self.reader(), OCT, STATEMENT)
        # The stored rate has ten decimal places; the value keeps them. The
        # entries are in model order: the latest date first.
        self.assertEqual(rows[0], ('loyaltyentry', self.dollar_points.pk, 'Miles', date(2026, 10, 16), '25.0000000000'))
        self.assertEqual(missing, set())


class InvoiceObligationTests(ClockMixin, TestCase):
    TODAY = MATRIX_TODAY

    def test_an_obligation_has_the_reference_month_of_its_invoice(self):
        owner = build_owner('obligation-owner')
        card = owner.credit_card
        card.manual_settlement_from = date(2026, 1, 1)
        card.save(update_fields=['manual_settlement_from'])
        add_transaction(owner, '80.00', date(2026, 10, 10), channel='CREDIT_CARD')
        sync_user_ledger(owner.user)
        invoice = CardInvoice.objects.get(card=card, reference_month=OCT)
        self.assertTrue(invoice.manual_settlement)
        found = FinanceReader(owner.user, base_currency='BRL').balances(date(2026, 11, 30), projected=True)
        (obligation,) = [item for row in found.accounts for item in row.obligations]
        self.assertEqual((obligation.invoice_id, obligation.reference_month, obligation.due_date),
                         (invoice.pk, OCT, date(2026, 11, 5)))
        self.assertEqual(obligation.to_json()['reference_month'], '2026-10-01')
