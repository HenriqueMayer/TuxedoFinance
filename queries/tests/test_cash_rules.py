# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Rules of the cash and obligation reads without an existing equal (design 2.1, sections 5.2 and 5.5).

- Partial months: a balance after the end of the stored projections.
- ``forecast``: the ``accounts`` subset and its refusal, refused
  adjustments and the checks of its arguments.
- Ownership refusal: one test for each link that a cash read checks. The
  affected method raises ``OwnershipError`` with the constant message.
- ``commitments`` in another base currency than BRL, and on both bases.
- The A4 identity of ``available_total``.
- Paid and remaining amounts of invoices, overdue manual obligations,
  unknown openings and missing rates.
- A negative cash pot outside planning in ``redeemable_pots``.
"""
from datetime import date, timedelta
from decimal import Decimal

from django.test import TestCase

from banking.models import BankAccount, BankMovement, CardInvoice, CardInvoiceCredit, ExchangeRate, InvoicePayment
from banking.models import CreditCard, LoyaltyEntry, LoyaltyProgram, RewardRedemption
from investments.models import Asset, Investment, InvestmentProduct, PositionPlanningSetting
from queries.reader import FinanceReader
from queries.tests.fixtures import ClockMixin, MATRIX_TODAY, add_transaction, build_owner, corrupt, exact
from queries.types import Basis, Money, OwnershipError
from sandbox.planning import commitment_snapshot
from transactions import schedule
from transactions.models import Transaction
from transactions.projection import projection_horizon
from transactions.services import sync_user_ledger


D = Decimal
TODAY = MATRIX_TODAY


class OwnersMixin(ClockMixin):
    """Two owners; the card of each closes on the 25th and is due on the 5th of the next month."""

    TODAY = TODAY

    @classmethod
    def setUpTestData(cls):
        cls.a = build_owner('cash-a')
        cls.b = build_owner('cash-b')

    def reader(self, owner=None, **values):
        return FinanceReader((owner or self.a).user, **{'base_currency': 'BRL', **values})


class PartialMonthTests(OwnersMixin, TestCase):
    """A balance after ``projection_horizon(today)`` lacks the stored projections of the later days.

    The tests read the horizon from ``transactions.projection``, so they
    hold for the to-the-day horizon and for a horizon at a month end.
    """

    def first_partial_day(self):
        return projection_horizon(self.TODAY) + timedelta(days=1)

    def test_a_balance_after_the_stored_projections_is_partial(self):
        reader = self.reader()
        horizon, after = projection_horizon(self.TODAY), self.first_partial_day()
        self.assertEqual(reader.balances(horizon).completeness.partial_months, ())
        self.assertEqual(reader.balances(after).completeness.partial_months, (after.replace(day=1),))
        self.assertFalse(reader.balances(after).completeness.complete)

    def test_a_forecast_through_the_first_partial_month_marks_only_that_month(self):
        partial = self.first_partial_day().replace(day=1)
        start = schedule.month_at(schedule.month_index(partial) - 11)
        forecast = self.reader().forecast(12, start=start)
        self.assertEqual(forecast.months[-1].month, partial)
        self.assertEqual([month.completeness.partial_months for month in forecast.months], [()] * 11 + [(partial,)])
        self.assertEqual(forecast.completeness.partial_months, (partial,))
        self.assertTrue(self.reader().forecast(6).completeness.complete)


class ForecastArgumentTests(OwnersMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        a = cls.a
        cls.savings = BankAccount.objects.create(user=a.user, bank=a.bank, name='Savings', currency='BRL',
                                                 opening_balance=D('500.00'), opening_date=date(2020, 1, 1))
        add_transaction(a, '100.00', date(2026, 11, 20))
        add_transaction(a, '900.00', date(2026, 12, 5), kind='INCOME')
        add_transaction(a, '40.00', date(2026, 11, 2), channel='CREDIT_CARD')
        sync_user_ledger(a.user)

    def test_accounts_limit_only_the_balances(self):
        everything = self.reader().forecast(3)
        savings = self.reader().forecast(3, accounts=[self.savings.pk])
        main = self.reader().forecast(3, accounts={self.a.account.pk})
        self.assertEqual(savings.accounts, (self.savings.pk,))
        self.assertIsNone(everything.accounts)
        for whole, part, other in zip(everything.months, savings.months, main.months):
            self.assertEqual(exact(part.closing), ('500.00', 'BRL'))
            self.assertEqual(exact(part.closing + other.closing), exact(whole.closing))
            for field in ('income', 'spending', 'investments', 'withdrawals', 'result'):
                self.assertEqual(exact(getattr(part, field)), exact(getattr(whole, field)))
        # The card purchase of 2 November is due on 5 December (payment basis).
        self.assertEqual([exact(month.spending) for month in everything.months],
                         [('100.00', 'BRL'), ('40.00', 'BRL'), ('0.00', 'BRL')])
        self.assertEqual(exact(self.reader().forecast(3, accounts=()).months[0].closing), ('0.00', 'BRL'))

    def test_an_unowned_account_is_refused(self):
        for accounts in ([self.b.account.pk], [self.savings.pk, self.b.account.pk], [10 ** 9]):
            with self.subTest(accounts=accounts), self.assertRaises(OwnershipError) as caught:
                self.reader().forecast(3, accounts=accounts)
            self.assertEqual(str(caught.exception), OwnershipError.MESSAGE)
        with self.assertRaises(TypeError):
            self.reader().forecast(3, accounts=[str(self.savings.pk)])
        with self.assertRaises(TypeError):
            self.reader().forecast(3, accounts=self.savings.pk)

    def test_adjustments_are_refused(self):
        with self.assertRaises(ValueError):
            self.reader().forecast(3, adjustments=({'month': '2026-12', 'amount': '10.00'},))

    def test_months_and_start_are_checked(self):
        for months in (0, 13, '6', 6.0):
            with self.subTest(months=months), self.assertRaises(ValueError):
                self.reader().forecast(months)
        for start in (date(2026, 11, 2), '2026-11-01', date(1, 1, 1), date(9999, 12, 1)):
            with self.subTest(start=start), self.assertRaises(ValueError):
                self.reader().forecast(2, start=start)
        self.assertEqual(self.reader().forecast(1, start=date(9999, 12, 1)).months[0].month, date(9999, 12, 1))


class OwnershipRefusalTests(OwnersMixin, TestCase):
    """Each test corrupts one link of owner A to a record of owner B (design 5.5)."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        a = cls.a
        cls.pix = add_transaction(a, '30.00', date(2026, 10, 12))
        cls.purchase = add_transaction(a, '100.00', date(2026, 10, 10), channel='CREDIT_CARD')
        cls.credit = CardInvoiceCredit.objects.create(
            user=a.user, card=a.credit_card, category=a.expense, title='Refund', amount=D('20.00'),
            date=date(2026, 10, 30), reference_month=date(2026, 10, 1),
        )
        program = LoyaltyProgram.objects.create(user=a.user, name='Miles')
        cls.points = LoyaltyEntry.objects.create(
            user=a.user, program=program, direction='CREDIT', kind='PURCHASE', amount=D('1000.00'),
            date=date(2026, 10, 15), funding_credit_card=a.credit_card, cash_amount=D('40.00'),
        )
        cls.iof = RewardRedemption.objects.create(
            user=a.user, program=program, points=D('100.00'), target_account=a.account,
            target_amount=D('10.00'), iof_amount=D('1.50'), iof_account=a.account, date=date(2026, 10, 20),
        )
        product = InvestmentProduct.objects.create(user=a.user, bank=a.bank, name='Fund')
        asset = Asset.objects.create(user=a.user, name='Fund asset', code='FUND', asset_class='FIXED_INCOME',
                                     currency='BRL', valuation_mode='MONETARY')
        cls.deposit = Investment.objects.create(
            user=a.user, product=product, asset=asset, kind='DEPOSIT', amount=D('100.00'),
            cash_amount=D('100.00'), source_account=a.account, date=date(2026, 11, 3),
        )
        cls.pot_product = InvestmentProduct.objects.create(user=a.user, bank=a.bank, name='Cash box',
                                                           purpose='MONTHLY_CASH')
        Asset.objects.create(user=a.user, name='Cash', code='CASH', asset_class='LIQUIDITY', currency='BRL',
                             valuation_mode='MONETARY', opening_balance=D('250.00'), opening_product=cls.pot_product,
                             opening_date=date(2026, 1, 1))
        cls.manual = CardInvoice.objects.create(
            user=a.user, card=a.credit_card, reference_month=date(2026, 10, 1), due_date=date(2026, 11, 5),
            amount=D('80.00'), manual_settlement=True,
        )
        cls.payment = InvoicePayment.objects.create(
            user=a.user, invoice=cls.manual, account=a.account, amount=D('50.00'), date=date(2026, 11, 6),
        )
        cls.automatic = CardInvoice.objects.create(
            user=a.user, card=a.credit_card, reference_month=date(2026, 9, 1), due_date=date(2026, 10, 5),
            amount=D('70.00'), status='PAID',
        )
        cls.settlement = BankMovement.objects.create(
            user=a.user, account=a.account, direction='DEBIT', kind='INVOICE', amount=D('70.00'),
            effective_date=date(2026, 10, 5), invoice=cls.automatic,
        )

    def assert_refused(self, *reads):
        """Each read of a new reader raises ``OwnershipError`` with the constant message."""
        for read in reads:
            with self.subTest(read=read.__name__):
                with self.assertRaises(OwnershipError) as caught:
                    read(self.reader())
                self.assertEqual(str(caught.exception), OwnershipError.MESSAGE)

    def test_each_read_loads_only_its_collections(self):
        loads = {
            'balances': (balances, {'accounts', 'accounts_by_id', 'account_ids'}),
            'availability': (availability, set()),
            'invoices': (invoices, {'accounts', 'accounts_by_id', 'account_ids', 'banks', 'credit_cards', 'invoices'}),
        }
        for name, (read, expected) in loads.items():
            with self.subTest(read=name):
                reader = self.reader()
                read(reader)
                loaded = {key for key in vars(reader.sources) if not key.startswith('_')} - {'user', 'user_id'}
                self.assertLessEqual(loaded, expected)
                self.assertNotIn('transactions', loaded)
        reader = self.reader()
        forecast(reader)
        self.assertNotIn('invoices', vars(reader.sources))

    def test_the_clean_fixture_reads(self):
        reader = self.reader()
        self.assertEqual(len(reader.invoices(open_only=False).rows), 2)
        self.assertTrue(reader.card_debt(date(2026, 10, 31)).rows)
        self.assertTrue(reader.commitments(date(2026, 10, 1), basis=Basis.STATEMENT).rows)
        self.assertEqual(exact(reader.forecast(1).months[0].investments), ('100.00', 'BRL'))
        self.assertEqual(len(reader.availability().cash_pots), 1)
        self.assertEqual(len(reader.balances(date(2026, 11, 30), projected=True).accounts[0].obligations), 1)

    # Ledger movements and manual obligations: balances and forecast.

    def test_movement_of_the_owner_on_an_account_of_another_owner(self):
        BankMovement.objects.create(user=self.a.user, account=self.b.account, direction='CREDIT',
                                    kind='ADJUSTMENT', amount=D('10.00'), effective_date=date(2026, 11, 1))
        self.assert_refused(balances, forecast, availability)

    def test_movement_of_another_user_on_an_owned_account(self):
        BankMovement.objects.create(user=self.b.user, account=self.a.account, direction='CREDIT',
                                    kind='ADJUSTMENT', amount=D('10.00'), effective_date=date(2026, 11, 1))
        self.assert_refused(balances, forecast, availability)

    def test_manual_obligation_on_a_card_of_another_owner(self):
        CardInvoice.objects.create(user=self.a.user, card=self.b.credit_card, reference_month=date(2026, 11, 1),
                                   due_date=date(2026, 12, 5), amount=D('35.00'), manual_settlement=True)
        self.assert_refused(projected_balances, forecast, invoices)
        # A read that needs no obligation does not load them.
        self.assertEqual(len(self.reader().balances().accounts), 1)

    # Invoices: invoices and card_debt.

    def test_invoice_on_a_card_of_another_owner(self):
        corrupt(CardInvoice, self.automatic.pk, card=self.b.credit_card)
        self.assert_refused(invoices, card_debt)

    def test_payment_on_an_account_of_another_owner(self):
        corrupt(InvoicePayment, self.payment.pk, account=self.b.account)
        self.assert_refused(invoices, card_debt, projected_balances, forecast)

    def test_payment_of_another_user(self):
        corrupt(InvoicePayment, self.payment.pk, user=self.b.user)
        self.assert_refused(invoices, card_debt, projected_balances, forecast)

    def test_payment_of_another_user_that_settles_the_manual_invoice(self):
        # The payment covers the whole statement, so the invoice is no longer
        # a manual obligation; the refusal must not depend on that.
        corrupt(InvoicePayment, self.payment.pk, user=self.b.user, amount=D('80.00'))
        self.assert_refused(projected_balances, forecast)
        # The recorded balance does not read payments.
        self.assertEqual(len(self.reader().balances().accounts), 1)

    def test_settlement_movement_on_an_account_of_another_owner(self):
        corrupt(BankMovement, self.settlement.pk, account=self.b.account)
        self.assert_refused(invoices, card_debt, balances)

    def test_unowned_card_id(self):
        for card_id in (self.b.credit_card.pk, 10 ** 9):
            with self.subTest(card_id=card_id), self.assertRaises(OwnershipError):
                self.reader().invoices(card_id=card_id)
        with self.assertRaises(TypeError):
            self.reader().invoices(card_id=str(self.a.credit_card.pk))

    # Engine sources: card_debt, commitments and forecast.

    def test_transaction_on_an_account_of_another_owner(self):
        corrupt(Transaction, self.pix.pk, bank_account=self.b.account)
        self.assert_refused(card_debt, commitments, forecast)

    def test_transaction_on_a_card_of_another_owner(self):
        corrupt(Transaction, self.purchase.pk, credit_card=self.b.credit_card)
        self.assert_refused(card_debt, commitments, forecast)

    def test_credit_on_a_card_of_another_owner(self):
        corrupt(CardInvoiceCredit, self.credit.pk, card=self.b.credit_card)
        self.assert_refused(card_debt, commitments, forecast)

    def test_points_purchase_on_a_card_of_another_owner(self):
        corrupt(LoyaltyEntry, self.points.pk, funding_credit_card=self.b.credit_card)
        self.assert_refused(card_debt, commitments, forecast)

    def test_redemption_iof_on_an_account_of_another_owner(self):
        corrupt(RewardRedemption, self.iof.pk, iof_account=self.b.account)
        self.assert_refused(commitments, forecast)

    def test_card_on_an_account_of_another_owner(self):
        corrupt(CreditCard, self.a.credit_card.pk, account=self.b.account)
        self.assert_refused(invoices, card_debt, commitments, forecast)

    def test_investment_from_an_account_of_another_owner(self):
        corrupt(Investment, self.deposit.pk, source_account=self.b.account)
        self.assert_refused(forecast)

    # Availability.

    def test_account_on_a_bank_of_another_owner(self):
        corrupt(BankAccount, self.a.account.pk, bank=self.b.bank)
        self.assert_refused(availability, balances)

    def test_cash_pot_on_a_bank_of_another_owner(self):
        corrupt(InvestmentProduct, self.pot_product.pk, bank=self.b.bank)
        self.assert_refused(availability)


def balances(reader):
    return reader.balances()


def projected_balances(reader):
    return reader.balances(date(2026, 12, 31), projected=True)


def forecast(reader):
    return reader.forecast(3)


def invoices(reader):
    return reader.invoices(open_only=False)


def card_debt(reader):
    return reader.card_debt()


def commitments(reader):
    return reader.commitments(date(2026, 10, 1))


def availability(reader):
    return reader.availability()


class CommitmentRuleTests(OwnersMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        a = cls.a
        add_transaction(a, '100.00', date(2026, 10, 10), channel='CREDIT_CARD', title='October purchase')
        add_transaction(a, '50.00', date(2026, 10, 27), channel='CREDIT_CARD', title='Late purchase')
        add_transaction(a, '30.00', date(2026, 11, 12), title='Pix')
        add_transaction(a, '90.00', date(2026, 11, 3), channel='CREDIT_CARD', installments=3, title='Plan')
        ExchangeRate.objects.create(user=a.user, from_currency='BRL', to_currency='USD', rate=D('0.18000000'),
                                    effective_date=date(2026, 11, 1))

    def rows(self, commitments):
        """Return the rows by label, after a check of the snapshot order (payment date, then key)."""
        rows = commitments.rows
        self.assertEqual(list(rows), sorted(rows, key=lambda row: (row.payment_date, row.key)))
        return {str(row.label): (row.key.split(':', 2)[2], row.kind, exact(row.native), row.payment_date,
                                 row.reference_month, row.installment) for row in rows}

    def test_the_payment_basis_uses_the_due_date(self):
        payment = self.reader().commitments(date(2026, 11, 1), 1)
        self.assertEqual(self.rows(payment), {
            'October purchase': ('once', 'oneoff', ('100.00', 'BRL'), date(2026, 11, 5), date(2026, 10, 1), None),
            'Pix': ('once', 'oneoff', ('30.00', 'BRL'), date(2026, 11, 12), date(2026, 11, 1), None),
        })
        statement = self.reader().commitments(date(2026, 11, 1), 1, basis=Basis.STATEMENT)
        self.assertEqual(self.rows(statement), {
            'Plan': ('installment:1', 'installment', ('30.00', 'BRL'), date(2026, 12, 5), date(2026, 11, 1), (1, 3)),
            'Late purchase': ('once', 'oneoff', ('50.00', 'BRL'), date(2026, 12, 5), date(2026, 11, 1), None),
            'Pix': ('once', 'oneoff', ('30.00', 'BRL'), date(2026, 11, 12), date(2026, 11, 1), None),
        })
        self.assertEqual(str(statement.rows[0].instrument), 'cash-a bank > cash-a account')
        self.assertEqual(str(statement.rows[1].instrument), 'cash-a bank > cash-a account / cash-a card')

    def test_values_use_the_base_currency_of_the_reader(self):
        usd = self.reader(base_currency='USD').commitments(date(2026, 11, 1), 3)
        snapshot = commitment_snapshot(self.a.user, date(2026, 11, 1))
        self.assertEqual([row.key for row in usd.rows], [row['key'] for row in snapshot['rows'][:len(usd.rows)]])
        # 100.00 BRL × 0.18 = 18.00 USD; the sandbox snapshot keeps BRL.
        self.assertEqual(exact(usd.rows[0].value), ('18.00', 'USD'))
        self.assertEqual(snapshot['rows'][0]['amount'], '100.00')
        self.assertEqual({row.value.currency for row in usd.rows}, {'USD'})
        self.assertEqual({row.native.currency for row in usd.rows}, {'BRL'})
        # 30.00 BRL × 0.18 = 5.40 for each installment due in the three months.
        self.assertEqual([exact(row.value) for row in usd.rows if row.kind == 'installment'],
                         [('5.40', 'USD')] * 2)
        self.assertTrue(usd.completeness.complete)

    def test_a_missing_rate_is_none_and_reported(self):
        eur = self.reader(base_currency='EUR').commitments(date(2026, 11, 1), 1)
        self.assertTrue(eur.rows)
        self.assertEqual({row.value for row in eur.rows}, {None})
        self.assertEqual(eur.completeness.missing_currencies, ('BRL',))

    def test_months_and_start_are_checked(self):
        for months in (0, 121, '12'):
            with self.subTest(months=months), self.assertRaises(ValueError):
                self.reader().commitments(date(2026, 11, 1), months)
        for start in (date(2026, 11, 2), '2026-11-01', date(9999, 12, 1)):
            with self.subTest(start=start), self.assertRaises(ValueError):
                self.reader().commitments(start, 2)
        self.assertEqual(self.reader().commitments().start_month, date(2026, 11, 1))


class AvailabilityRuleTests(OwnersMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        a = cls.a
        BankAccount.objects.filter(pk=a.account.pk).update(reserved_amount=D('100.00'))
        BankAccount.objects.create(user=a.user, bank=a.bank, name='Kept apart', currency='BRL',
                                   opening_balance=D('300.00'), opening_date=date(2020, 1, 1), planning_enabled=False)
        BankAccount.objects.create(user=a.user, bank=a.bank, name='Dollars', currency='USD',
                                   opening_balance=D('10.00'), opening_date=date(2020, 1, 1))
        ExchangeRate.objects.create(user=a.user, from_currency='USD', to_currency='BRL', rate=D('5.12345678'),
                                    effective_date=date(2026, 11, 1))
        for name, code, currency, amount in (('Cash box', 'CASH', 'BRL', '250.00'),
                                             ('Euro box', 'EURO', 'EUR', '40.00'),
                                             ('Dollar box', 'USDB', 'USD', '7.77')):
            product = InvestmentProduct.objects.create(user=a.user, bank=a.bank, name=name, purpose='MONTHLY_CASH')
            Asset.objects.create(user=a.user, name=name, code=code, asset_class='LIQUIDITY', currency=currency,
                                 valuation_mode='MONETARY', opening_balance=D(amount), opening_product=product,
                                 opening_date=date(2026, 1, 1))

    def test_the_available_total_is_the_bank_part_plus_the_redeemable_pots(self):
        result = self.reader().availability()
        self.assertEqual(exact(result.available_total), exact(result.available_bank + result.redeemable_pots))
        # 1000.00 - 100.00 reserved; the account outside planning reserves all; 10 USD × 5.12345678 = 51.23.
        self.assertEqual(exact(result.available_bank), ('951.23', 'BRL'))
        # 250.00 BRL and 7.77 USD × 5.12345678 = 39.81; the EUR pot has no rate and stays out of the totals.
        self.assertEqual(exact(result.redeemable_pots), ('289.81', 'BRL'))
        self.assertEqual(result.completeness.missing_currencies, ('EUR',))
        euro = next(pot for pot in result.cash_pots if pot.currency == 'EUR')
        self.assertIsNone(euro.available_value)
        self.assertEqual(exact(euro.available), ('40.00', 'EUR'))
        kept = next(row for row in result.accounts if not row.planning_enabled)
        self.assertEqual((exact(kept.reserved), exact(kept.available)), (('300.00', 'BRL'), ('0.00', 'BRL')))

    def test_a_negative_pot_outside_planning_counts_in_the_redeemable_pots(self):
        # A pot outside planning reserves only a positive balance, so a negative
        # pot keeps its negative available amount in available_total. Only a
        # direct database edit makes a pot negative: the opening validator and
        # the investment ledger refuse it.
        a = self.a
        product = InvestmentProduct.objects.create(user=a.user, bank=a.bank, name='Overdrawn box',
                                                   purpose='MONTHLY_CASH')
        asset = Asset.objects.create(user=a.user, name='Overdrawn', code='OVER', asset_class='LIQUIDITY',
                                     currency='BRL', valuation_mode='MONETARY', opening_balance=D('-25.00'),
                                     opening_product=product, opening_date=date(2026, 1, 1))
        PositionPlanningSetting.objects.create(user=a.user, product=product, asset=asset, planning_enabled=False)
        result = self.reader().availability()
        pot = next(pot for pot in result.cash_pots if pot.product_id == product.pk)
        self.assertFalse(pot.planning_enabled)
        self.assertEqual((exact(pot.reserved), exact(pot.available)), (('0.00', 'BRL'), ('-25.00', 'BRL')))
        # 289.81 of the other pots (see the test above) - 25.00.
        self.assertEqual(exact(result.redeemable_pots), ('264.81', 'BRL'))
        self.assertEqual(exact(result.available_total), exact(result.available_bank + result.redeemable_pots))


class BalanceRuleTests(OwnersMixin, TestCase):
    def test_an_overdue_manual_bill_is_an_obligation_from_today(self):
        a = self.a
        invoice = CardInvoice.objects.create(user=a.user, card=a.credit_card, reference_month=date(2026, 9, 1),
                                             due_date=date(2026, 10, 5), amount=D('80.00'), manual_settlement=True,
                                             status='OVERDUE')
        InvoicePayment.objects.create(user=a.user, invoice=invoice, account=a.account, amount=D('30.00'),
                                      date=date(2026, 11, 9))
        reader = self.reader()
        before = reader.balances(date(2026, 11, 9), projected=True).accounts[0]
        self.assertEqual((exact(before.native), before.obligations), (('1000.00', 'BRL'), ()))
        current = reader.balances(projected=True).accounts[0]
        self.assertEqual(exact(current.recorded_native), ('1000.00', 'BRL'))
        self.assertEqual(exact(current.native), ('950.00', 'BRL'))
        self.assertEqual([(item.invoice_id, exact(item.native), item.due_date) for item in current.obligations],
                         [(invoice.pk, ('50.00', 'BRL'), date(2026, 10, 5))])
        self.assertEqual(exact(reader.balances().accounts[0].native), ('1000.00', 'BRL'))
        # The status is calculated as of today: the payment makes it partial,
        # although the stored cache says overdue.
        row = reader.invoices().rows[0]
        self.assertEqual((row.status, exact(row.paid), exact(row.remaining)),
                         ('PARTIAL', ('30.00', 'BRL'), ('50.00', 'BRL')))

    def test_paid_counts_only_payments_through_today(self):
        a = self.a
        invoice = CardInvoice.objects.create(user=a.user, card=a.credit_card, reference_month=date(2026, 10, 1),
                                             due_date=date(2026, 11, 5), amount=D('100.00'), manual_settlement=True,
                                             status='PARTIAL')
        for amount, when in (('30.00', date(2026, 11, 6)), ('20.00', date(2026, 11, 12))):
            InvoicePayment.objects.create(user=a.user, invoice=invoice, account=a.account, amount=D(amount), date=when)
        other_card = CreditCard.objects.create(user=a.user, account=a.account, name='Second card',
                                               closing_day=10, due_day=20)
        CardInvoice.objects.create(user=a.user, card=other_card, reference_month=date(2026, 9, 1),
                                   due_date=date(2026, 9, 20), amount=D('15.00'), status='PAID')
        reader = self.reader()
        row = reader.invoices(card_id=a.credit_card.pk).rows[0]
        self.assertEqual((exact(row.amount), exact(row.paid), exact(row.remaining)),
                         (('100.00', 'BRL'), ('30.00', 'BRL'), ('70.00', 'BRL')))
        self.assertEqual([row.card_id for row in reader.invoices(open_only=False).rows],
                         [a.credit_card.pk, other_card.pk])
        self.assertEqual(reader.invoices(card_id=other_card.pk).rows, ())
        paid = reader.invoices(open_only=False, card_id=other_card.pk).rows[0]
        self.assertEqual((paid.status, exact(paid.remaining)), ('PAID', ('0.00', 'BRL')))

    def test_status_is_calculated_as_of_today_and_ignores_the_stored_cache(self):
        a = self.a
        # Automatic and due before today: paid, although the cache says scheduled.
        due = CardInvoice.objects.create(user=a.user, card=a.credit_card, reference_month=date(2026, 9, 1),
                                         due_date=TODAY - timedelta(days=1), amount=D('40.00'), status='SCHEDULED')
        # Manual and overdue: the whole 60.00 statement has a credit after today.
        add_transaction(a, '60.00', date(2026, 10, 10), channel='CREDIT_CARD')
        manual = CardInvoice.objects.create(user=a.user, card=a.credit_card, reference_month=date(2026, 10, 1),
                                            due_date=TODAY - timedelta(days=2), amount=D('0.00'),
                                            manual_settlement=True, status='PAID')
        CardInvoiceCredit.objects.create(user=a.user, card=a.credit_card, category=a.expense, title='Refund',
                                         amount=D('60.00'), date=TODAY + timedelta(days=5),
                                         reference_month=date(2026, 10, 1))
        rows = {row.invoice_id: row for row in self.reader().invoices(open_only=False).rows}
        self.assertEqual((rows[due.pk].status, exact(rows[due.pk].remaining)), ('PAID', ('0.00', 'BRL')))
        self.assertEqual(rows[manual.pk].status, 'OVERDUE')
        self.assertEqual([row.invoice_id for row in self.reader().invoices().rows], [manual.pk])

    def test_paid_includes_a_payment_dated_today(self):
        # Design 4.2: paid is the sum of the payments dated on or before
        # today, as CardInvoice.confirmed_amount with the clock on TODAY.
        a = self.a
        invoice = CardInvoice.objects.create(user=a.user, card=a.credit_card, reference_month=date(2026, 10, 1),
                                             due_date=date(2026, 11, 5), amount=D('100.00'), manual_settlement=True,
                                             status='PARTIAL')
        for amount, when in (('25.00', TODAY), ('20.00', TODAY + timedelta(days=1))):
            InvoicePayment.objects.create(user=a.user, invoice=invoice, account=a.account, amount=D(amount), date=when)
        (row,) = self.reader().invoices(card_id=a.credit_card.pk).rows
        self.assertEqual((exact(row.paid), exact(row.remaining)), (('25.00', 'BRL'), ('75.00', 'BRL')))
        invoice = CardInvoice.objects.get(pk=invoice.pk)
        self.assertEqual((row.paid.amount, row.remaining.amount), (invoice.confirmed_amount, invoice.remaining_amount))

    def test_unknown_openings_and_missing_rates_are_reported(self):
        unknown = BankAccount.objects.create(user=self.a.user, bank=self.a.bank, name='Old', currency='USD',
                                             opening_balance=D('5.00'), opening_date=None)
        reader = self.reader()
        result = reader.balances()
        row = next(row for row in result.accounts if row.account_id == unknown.pk)
        self.assertTrue(row.opening_date_unknown)
        self.assertIsNone(row.value)
        self.assertEqual(exact(row.native), ('5.00', 'USD'))
        self.assertEqual(exact(result.total), ('1000.00', 'BRL'))
        self.assertEqual(result.completeness.missing_currencies, ('USD',))
        self.assertEqual(result.completeness.unknown_opening_accounts, (unknown.pk,))
        self.assertEqual(reader.forecast(2).completeness.unknown_opening_accounts, (unknown.pk,))
        self.assertEqual(reader.availability().completeness.unknown_opening_accounts, (unknown.pk,))
        main = next(row for row in result.accounts if row.account_id == self.a.account.pk)
        self.assertEqual(exact(main.value), ('1000.00', 'BRL'))
        self.assertEqual(main.value, Money(D('1000'), 'BRL'))
