# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Owner-checked collections and reader construction (queries/sources.py, queries/reader.py).

The rules (docs/apps/queries.md#ownership):

- Each collection loads with one SQL query (the invoices with two) when a
  read first needs it, and costs no query when it is read again.
- Accounts, banks, cards and categories are loaded once and attached, so
  records share one instance of each.
- A reference to a record of another owner raises ``OwnershipError`` with
  one constant message. Each link of the collection table of the design has
  one test below.
- A reader never writes: every read here runs inside ``read_only()``.
"""
from datetime import date
from decimal import Decimal
from pathlib import Path
import subprocess
import sys

from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser
from django.test import TestCase

from accounts.models import UserPreference
from banking.models import (
    BankAccount,
    BankMovement,
    CardInvoice,
    CardInvoiceCredit,
    CreditCard,
    DebitCard,
    InvoicePayment,
    LoyaltyEntry,
    LoyaltyProgram,
    RewardRedemption,
)
from categories.models import Category
from investments.models import Asset, Investment, InvestmentProduct
from queries.reader import FinanceReader
from queries.sources import OwnedSources
from queries.tests.fixtures import (
    ClockMixin,
    MATRIX_TODAY,
    add_transaction,
    assert_no_ties,
    build_owner,
    corrupt,
    read_only,
)
from queries.types import Basis, Breakdown, OwnershipError, Period
from transactions.models import Transaction, TransactionSplit


ROOT = Path(__file__).resolve().parents[2]
D = Decimal
# Each collection and its number of queries once its dependencies are loaded.
COLLECTIONS = (
    ('accounts', 1), ('accounts_by_id', 0), ('account_ids', 0), ('banks', 0),
    ('debit_cards', 1), ('credit_cards', 1), ('categories', 1), ('transactions', 1), ('credits', 1),
    ('report_items', 0), ('loyalty_purchases', 1), ('reward_iof', 1), ('investment_cash_legs', 1),
    ('invoices', 2),
)


class OwnedSourcesTests(ClockMixin, TestCase):
    TODAY = MATRIX_TODAY

    @classmethod
    def setUpTestData(cls):
        cls.a = a = build_owner('owner-a')
        cls.b = b = build_owner('owner-b')
        cls.savings = BankAccount.objects.create(user=a.user, bank=a.bank, name='Savings', currency='BRL',
                                                 opening_balance=D('0.00'), opening_date=date(2020, 1, 1))
        cls.groceries = Category.objects.create(user=a.user, name='Split groceries', transaction_type='EXPENSE')
        cls.pix = add_transaction(a, '30.00', date(2026, 10, 12))
        cls.debit = add_transaction(a, '12.00', date(2026, 10, 14), channel='DEBIT_CARD')
        cls.card = add_transaction(a, '100.00', date(2026, 10, 10), channel='CREDIT_CARD')
        cls.salary = add_transaction(a, '900.00', date(2026, 10, 5), kind='INCOME')
        add_transaction(b, '55.00', date(2026, 10, 12))
        cls.split = TransactionSplit.objects.create(transaction=cls.card, category=a.expense, amount=D('60.00'))
        TransactionSplit.objects.create(transaction=cls.card, category=cls.groceries, amount=D('40.00'))
        cls.credit = CardInvoiceCredit.objects.create(
            user=a.user, card=a.credit_card, category=a.expense, title='Refund', amount=D('20.00'),
            date=date(2026, 10, 30), reference_month=date(2026, 10, 1),
        )
        cls.program = LoyaltyProgram.objects.create(user=a.user, name='Miles')
        cls.other_program = LoyaltyProgram.objects.create(user=b.user, name='Other miles')
        cls.card_points = LoyaltyEntry.objects.create(
            user=a.user, program=cls.program, direction='CREDIT', kind='PURCHASE', amount=D('1000.00'),
            date=date(2026, 10, 15), funding_credit_card=a.credit_card, cash_amount=D('40.00'),
        )
        cls.account_points = LoyaltyEntry.objects.create(
            user=a.user, program=cls.program, direction='CREDIT', kind='PURCHASE', amount=D('500.00'),
            date=date(2026, 10, 16), funding_account=a.account, cash_amount=D('25.00'),
        )
        cls.account_iof = RewardRedemption.objects.create(
            user=a.user, program=cls.program, points=D('100.00'), target_account=a.account,
            target_amount=D('10.00'), iof_amount=D('1.50'), iof_account=a.account, date=date(2026, 10, 20),
        )
        cls.card_iof = RewardRedemption.objects.create(
            user=a.user, program=cls.program, points=D('200.00'), target_account=a.account,
            target_amount=D('20.00'), iof_amount=D('2.50'), iof_credit_card=a.credit_card, date=date(2026, 10, 21),
        )
        product = InvestmentProduct.objects.create(user=a.user, bank=a.bank, name='Fund')
        asset = Asset.objects.create(user=a.user, name='Fund asset', code='FUND', asset_class='FIXED_INCOME',
                                     currency='BRL', valuation_mode='MONETARY')
        cls.deposit = Investment.objects.create(
            user=a.user, product=product, asset=asset, kind='DEPOSIT', amount=D('100.00'),
            cash_amount=D('100.00'), source_account=a.account, date=date(2026, 10, 3),
        )
        cls.withdrawal = Investment.objects.create(
            user=a.user, product=product, asset=asset, kind='WITHDRAWAL', amount=D('40.00'),
            cash_amount=D('40.00'), destination_account=cls.savings, date=date(2026, 10, 25),
        )
        cls.manual_invoice = CardInvoice.objects.create(
            user=a.user, card=a.credit_card, reference_month=date(2026, 10, 1), due_date=date(2026, 11, 5),
            amount=D('80.00'), manual_settlement=True,
        )
        cls.payment = InvoicePayment.objects.create(
            user=a.user, invoice=cls.manual_invoice, account=a.account, amount=D('50.00'), date=date(2026, 11, 6),
        )
        cls.automatic_invoice = CardInvoice.objects.create(
            user=a.user, card=a.credit_card, reference_month=date(2026, 9, 1), due_date=date(2026, 10, 5),
            amount=D('70.00'),
        )
        cls.settlement = BankMovement.objects.create(
            user=a.user, account=a.account, direction='DEBIT', kind='INVOICE', amount=D('70.00'),
            effective_date=date(2026, 10, 5), invoice=cls.automatic_invoice,
        )
        assert_no_ties(a.user)

    def reader(self):
        return FinanceReader(self.a.user, base_currency='BRL')

    # Query cost and lazy loading.

    def test_each_collection_costs_one_query_and_then_none(self):
        sources = OwnedSources(self.a.user)
        for name, count in COLLECTIONS:
            with self.subTest(collection=name):
                with self.assertNumQueries(count):
                    getattr(sources, name)
                with self.assertNumQueries(0):
                    getattr(sources, name)
        with self.assertNumQueries(1):
            sources.load_splits()
        with self.assertNumQueries(0):
            sources.load_splits()

    def test_attached_records_cost_no_query(self):
        sources = OwnedSources(self.a.user)
        for name, _count in COLLECTIONS:
            getattr(sources, name)
        sources.load_splits()
        with self.assertNumQueries(0):
            for item in sources.report_items:
                account = item.payment_account
                str(account.bank.name), str(item.category.name)
            for item in sources.transactions:
                for split in item.splits.all():
                    str(split.category.name), split.transaction.pk
            for entry in sources.loyalty_purchases:
                str((entry.funding_account or entry.funding_credit_card.account).currency), entry.program.name
            for redemption in sources.reward_iof:
                str((redemption.iof_account or redemption.iof_credit_card.account).currency)
                redemption.has_iof_transaction
            for operation in sources.investment_cash_legs:
                str((operation.source_account or operation.destination_account).currency)
            for invoice in sources.invoices:
                str(invoice.card.account.bank.name)
                for payment in invoice.payments.all():
                    str(payment.account.currency), payment.invoice.pk
                movement = getattr(invoice, 'settlement_movement', None)
                if movement is not None:
                    str(movement.account.currency)

    def test_collections_load_only_when_a_read_needs_them(self):
        with self.assertNumQueries(0):
            reader = self.reader()
            reader.sources
        with self.assertNumQueries(1):
            reader.sources.accounts
        with self.assertNumQueries(1):
            reader.sources.credit_cards
        reader.income(Period.month(2026, 10))
        loaded = set(vars(reader.sources))
        self.assertIn('transactions', loaded)
        self.assertFalse(loaded & {'loyalty_purchases', 'reward_iof', 'investment_cash_legs', 'invoices'})
        self.assertFalse(reader.sources._splits_loaded)
        reader.spending(Period.month(2026, 10), Basis.STATEMENT, Breakdown.CATEGORY)
        self.assertTrue(reader.sources._splits_loaded)
        self.assertFalse(set(vars(reader.sources)) & {'investment_cash_legs', 'invoices'})

    def test_a_second_read_on_the_same_reader_costs_no_query(self):
        reader = self.reader()
        period = Period.window(date(2026, 9, 1), 3)
        for basis in Basis:
            for by in (None, *Breakdown):
                reader.spending(period, basis, by)
        with self.assertNumQueries(0):
            for basis in Basis:
                for by in (None, *Breakdown):
                    reader.spending(period, basis, by)
            reader.income(period, Breakdown.INSTRUMENT)

    # Order and shared instances.

    def test_report_items_have_the_order_of_the_dashboard_read(self):
        # The order of the old dashboard read: the transactions in model order
        # (-date, -created_at), then the invoice credits in model order.
        def identity(items):
            return [(type(item).__name__, item.pk) for item in items]

        user = self.a.user
        expected = [('Transaction', pk) for pk in Transaction.objects.filter(user=user).values_list('pk', flat=True)]
        expected += [('InvoiceCreditOccurrence', pk)
                     for pk in CardInvoiceCredit.objects.filter(user=user).values_list('pk', flat=True)]
        self.assertTrue(any(name == 'InvoiceCreditOccurrence' for name, _pk in expected))
        self.assertEqual(identity(OwnedSources(user).report_items), expected)

    def test_attached_records_are_shared(self):
        sources = OwnedSources(self.a.user)
        by_pk = {item.pk: item for item in sources.transactions}
        account = sources.accounts_by_id[self.a.account.pk]
        self.assertIs(by_pk[self.pix.pk].bank_account, by_pk[self.salary.pk].bank_account)
        self.assertIs(by_pk[self.pix.pk].bank_account, account)
        self.assertIs(by_pk[self.debit.pk].debit_card.account, account)
        self.assertIs(by_pk[self.card.pk].credit_card.account, account)
        self.assertIs(account.bank, sources.accounts_by_id[self.savings.pk].bank)
        self.assertIs(by_pk[self.pix.pk].category, by_pk[self.card.pk].category)
        credit = sources.credits[0]
        self.assertIs(credit.card, by_pk[self.card.pk].credit_card)
        self.assertIs(credit.category, sources.categories[self.a.expense.pk])
        sources.load_splits()
        self.assertIs(by_pk[self.card.pk].splits.all()[0].category, sources.categories[self.a.expense.pk])
        self.assertIs(sources.invoices[0].card, credit.card)

    def test_collections_contain_only_the_owner_rows(self):
        sources = OwnedSources(self.a.user)
        self.assertEqual({item.user_id for item in sources.transactions}, {self.a.user.pk})
        self.assertEqual(len(sources.transactions), 4)
        self.assertEqual(sources.account_ids, {self.a.account.pk, self.savings.pk})
        self.assertEqual([entry.pk for entry in sources.loyalty_purchases],
                         [self.account_points.pk, self.card_points.pk])
        self.assertEqual([item.pk for item in sources.reward_iof], [self.card_iof.pk, self.account_iof.pk])
        self.assertEqual([item.has_iof_transaction for item in sources.reward_iof], [False, False])
        self.assertEqual([item.pk for item in sources.investment_cash_legs], [self.withdrawal.pk, self.deposit.pk])
        self.assertEqual([item.pk for item in sources.invoices], [self.manual_invoice.pk, self.automatic_invoice.pk])

    def test_a_generated_iof_transaction_is_flagged(self):
        add_transaction(self.a, '1.50', date(2026, 10, 20), reward_redemption=self.account_iof)
        flags = {item.pk: item.has_iof_transaction for item in OwnedSources(self.a.user).reward_iof}
        self.assertEqual(flags, {self.account_iof.pk: True, self.card_iof.pk: False})

    # Reader construction.

    def test_reader_needs_a_saved_authenticated_user(self):
        for user in (None, AnonymousUser(), get_user_model()(username='unsaved')):
            with self.subTest(user=user), self.assertRaises(ValueError):
                FinanceReader(user)

    def test_reader_checks_the_base_currency_and_the_date(self):
        with self.assertRaises(ValueError):
            FinanceReader(self.a.user, base_currency='XYZ')
        with self.assertRaises(TypeError):
            FinanceReader(self.a.user, today='2026-11-10')
        self.assertEqual(FinanceReader(self.a.user).today, MATRIX_TODAY)
        self.assertEqual(FinanceReader(self.a.user, today=date(2026, 1, 31)).today, date(2026, 1, 31))

    def test_base_currency_reads_the_preference_without_a_write(self):
        reader = FinanceReader(self.a.user)
        with read_only(), self.assertNumQueries(1):
            self.assertEqual(reader.base_currency, 'BRL')
            self.assertEqual(reader.conversion.base_currency, 'BRL')
        self.assertFalse(UserPreference.objects.filter(user=self.a.user).exists())
        UserPreference.objects.create(user=self.a.user, base_currency='USD')
        with self.assertNumQueries(1):
            self.assertEqual(FinanceReader(self.a.user).conversion.base_currency, 'USD')
        with self.assertNumQueries(0):
            self.assertEqual(FinanceReader(self.a.user, base_currency='EUR').conversion.base_currency, 'EUR')

    # No writes.

    def test_every_read_is_select_only(self):
        reader = FinanceReader(self.a.user)
        with read_only():
            for name, _count in COLLECTIONS:
                getattr(reader.sources, name)
            reader.sources.load_splits()
            for basis in Basis:
                for by in (None, *Breakdown):
                    reader.spending(Period.trailing(date(2026, 11, 1), 3), basis, by, through=date(2026, 11, 5))
            reader.income(Period.month(2026, 10), Breakdown.INSTRUMENT)
        self.assertFalse(UserPreference.objects.filter(user=self.a.user).exists())

    def test_read_only_refuses_a_write(self):
        with read_only(), self.assertRaises(AssertionError):
            Category.objects.filter(pk=self.groceries.pk).update(name='Changed')

    def test_import_needs_no_django_setup(self):
        code = ('import queries, queries.apps, queries.types\n'
                'from django.apps import apps\n'
                'assert not apps.ready')
        subprocess.run([sys.executable, '-B', '-c', code], cwd=ROOT, check=True, capture_output=True, timeout=60)

    # Ownership refusal: one test for each link.

    def assert_refused(self, collection):
        reader = self.reader()
        with self.assertRaises(OwnershipError) as caught:
            if collection == 'splits':
                reader.sources.load_splits()
            else:
                getattr(reader.sources, collection)
        self.assertEqual(str(caught.exception), OwnershipError.MESSAGE)

    def test_account_to_bank(self):
        corrupt(BankAccount, self.savings.pk, bank=self.b.bank)
        self.assert_refused('accounts')

    def test_debit_card_to_account(self):
        corrupt(DebitCard, self.a.debit_card.pk, account=self.b.account)
        self.assert_refused('debit_cards')

    def test_credit_card_to_account(self):
        corrupt(CreditCard, self.a.credit_card.pk, account=self.b.account)
        self.assert_refused('credit_cards')

    def test_transaction_to_category(self):
        corrupt(Transaction, self.pix.pk, category=self.b.expense)
        self.assert_refused('transactions')

    def test_transaction_to_account(self):
        corrupt(Transaction, self.pix.pk, bank_account=self.b.account)
        self.assert_refused('transactions')

    def test_transaction_to_debit_card(self):
        corrupt(Transaction, self.debit.pk, debit_card=self.b.debit_card)
        self.assert_refused('transactions')

    def test_transaction_to_credit_card(self):
        corrupt(Transaction, self.card.pk, credit_card=self.b.credit_card)
        self.assert_refused('transactions')

    def test_split_to_category(self):
        corrupt(TransactionSplit, self.split.pk, category=self.b.expense)
        self.assert_refused('splits')

    def test_credit_to_card(self):
        corrupt(CardInvoiceCredit, self.credit.pk, card=self.b.credit_card)
        self.assert_refused('credits')

    def test_credit_to_category(self):
        corrupt(CardInvoiceCredit, self.credit.pk, category=self.b.expense)
        self.assert_refused('credits')

    def test_points_purchase_to_program(self):
        corrupt(LoyaltyEntry, self.card_points.pk, program=self.other_program)
        self.assert_refused('loyalty_purchases')

    def test_points_purchase_to_funding_account(self):
        corrupt(LoyaltyEntry, self.account_points.pk, funding_account=self.b.account)
        self.assert_refused('loyalty_purchases')

    def test_points_purchase_to_funding_card(self):
        corrupt(LoyaltyEntry, self.card_points.pk, funding_credit_card=self.b.credit_card)
        self.assert_refused('loyalty_purchases')

    def test_points_purchase_with_cash_and_no_funding(self):
        corrupt(LoyaltyEntry, self.card_points.pk, funding_credit_card=None)
        self.assert_refused('loyalty_purchases')

    def test_redemption_to_iof_account(self):
        corrupt(RewardRedemption, self.account_iof.pk, iof_account=self.b.account)
        self.assert_refused('reward_iof')

    def test_redemption_to_iof_card(self):
        corrupt(RewardRedemption, self.card_iof.pk, iof_credit_card=self.b.credit_card)
        self.assert_refused('reward_iof')

    def test_redemption_iof_without_an_instrument(self):
        corrupt(RewardRedemption, self.account_iof.pk, iof_account=None)
        self.assert_refused('reward_iof')

    def test_investment_to_source_account(self):
        corrupt(Investment, self.deposit.pk, source_account=self.b.account)
        self.assert_refused('investment_cash_legs')

    def test_investment_to_destination_account(self):
        corrupt(Investment, self.withdrawal.pk, destination_account=self.b.account)
        self.assert_refused('investment_cash_legs')

    def test_invoice_to_card(self):
        corrupt(CardInvoice, self.manual_invoice.pk, card=self.b.credit_card)
        self.assert_refused('invoices')

    def test_payment_to_user(self):
        corrupt(InvoicePayment, self.payment.pk, user=self.b.user)
        self.assert_refused('invoices')

    def test_payment_to_account(self):
        corrupt(InvoicePayment, self.payment.pk, account=self.b.account)
        self.assert_refused('invoices')

    def test_settlement_movement_to_account(self):
        corrupt(BankMovement, self.settlement.pk, account=self.b.account)
        self.assert_refused('invoices')

    def test_settlement_movement_to_user(self):
        corrupt(BankMovement, self.settlement.pk, user=self.b.user)
        self.assert_refused('invoices')

    def test_a_refusal_fails_the_whole_read(self):
        corrupt(Transaction, self.card.pk, credit_card=self.b.credit_card)
        with self.assertRaises(OwnershipError):
            self.reader().spending(Period.month(2026, 10), Basis.STATEMENT)
        with self.assertRaises(OwnershipError):
            self.reader().income(Period.month(2026, 10))
