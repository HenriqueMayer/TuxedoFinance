# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The payment basis of the spending reads (docs/apps/queries.md#spending-bases).

On ``Basis.PAYMENT`` a credit-card item counts in the month of the due date
of its statement (A8), and another item in the month of its cash date. A
payment-basis item is realized from the later of its due date and its
economic date (Q2). Its exchange-rate date follows the activity rule for its
payment month and that realized date (Q3).

No dashboard reader uses this basis. These tests cover:

- the worked examples of the design (package 2.1, section 5.4);
- two invariants: without card sources both bases give equal reads, and on
  the benchmark the payment months up to a month L plus the card statements
  of L or earlier that are due after L equal the statement months up to L;
- equality with the two existing payment-basis totals where the design says
  that it holds: ``sandbox.planning.snapshot_total`` of a
  ``commitment_snapshot(..., month_basis='payment_date')`` when every row is in BRL,
  and the cash-plan consumption of ``calculate_cash_flow`` for automatic
  cards whose statements are not negative;
- the legacy, date-limit and manual-settlement cases, and the documented
  differences: from the snapshot for legacy account installments (Q5), and
  from the cash plan for statements whose credits exceed their purchases
  (Q4) and for overdue manual invoices.

The worked-example card closes on the 25th and is due on the 5th of the
next month. All amounts are BRL unless a test says otherwise.
"""
from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase

from banking.models import (
    BankAccount,
    CardInvoice,
    CardInvoiceCredit,
    CreditCard,
    ExchangeRate,
    InvoicePayment,
    LoyaltyEntry,
    LoyaltyProgram,
    RewardRedemption,
)
from banking.services import ConversionContext
from categories.models import Category
from queries.reader import FinanceReader
from queries.spending import month_flows
from queries.tests.fixtures import (
    ClockMixin,
    DEMO_AS_OF,
    MATRIX_TODAY,
    add_transaction,
    assert_no_ties,
    build_owner,
    corrupt,
    exact,
    read_only,
    seed_benchmark,
    seed_demo,
)
from queries.types import Basis, Breakdown, Money, Period
from queries.valuation import month_end
from sandbox.cash_flow import calculate_cash_flow, capture_snapshot
from sandbox.planning import commitment_snapshot, snapshot_total
from transactions.models import Transaction
from transactions.services import sync_user_ledger


D = Decimal
ZERO = D('0.00')
STATEMENT, PAYMENT = Basis.STATEMENT, Basis.PAYMENT
CATEGORY, INSTRUMENT, RECURRENCE = Breakdown.CATEGORY, Breakdown.INSTRUMENT, Breakdown.RECURRENCE
OCT, NOV, DEC, JAN = date(2026, 10, 1), date(2026, 11, 1), date(2026, 12, 1), date(2027, 1, 1)


def text(money):
    return str(money.amount)


def rows(spent):
    return [(str(row.label), text(row.total)) for row in spent.rows]


def total(reader, month, basis, **values):
    return text(reader.spending(Period((month,)), basis, **values).total)


def add_credit(owner, amount, reference, posted, category=None):
    return CardInvoiceCredit.objects.create(
        user=owner.user, card=owner.credit_card, category=category or owner.expense, title='Refund',
        amount=D(amount), date=posted, reference_month=reference,
    )


def add_points(owner, cash, when, **funding):
    program, _created = LoyaltyProgram.objects.get_or_create(user=owner.user, name='Miles')
    return LoyaltyEntry.objects.create(
        user=owner.user, program=program, direction='CREDIT', kind='PURCHASE', amount=D('1000.00'),
        date=when, cash_amount=D(cash), **(funding or {'funding_credit_card': owner.credit_card}),
    )


def add_legacy_iof(owner, iof, when, **funding):
    """Add a reward redemption with IOF and without its generated IOF transaction (a legacy row)."""
    program, _created = LoyaltyProgram.objects.get_or_create(user=owner.user, name='Miles')
    return RewardRedemption.objects.create(
        user=owner.user, program=program, points=D('100.00'), target_account=owner.account,
        target_amount=D('10.00'), iof_amount=D(iof), date=when,
        **(funding or {'iof_credit_card': owner.credit_card}),
    )


def without_basis(result):
    values = result.to_json()
    values.pop('basis')
    return values


class WorkedExampleTests(ClockMixin, TestCase):
    """The worked examples of the design (section 5.4)."""

    TODAY = MATRIX_TODAY

    @classmethod
    def setUpTestData(cls):
        cls.shift = shift = build_owner('payment-shift')
        cls.food = Category.objects.create(user=shift.user, name='Food', transaction_type='EXPENSE')
        transport = Category.objects.create(user=shift.user, name='Transport', transaction_type='EXPENSE')
        add_transaction(shift, '100.00', date(2026, 10, 10), channel='CREDIT_CARD', category=cls.food)
        add_transaction(shift, '30.00', date(2026, 10, 12), category=transport)
        add_transaction(shift, '50.00', date(2026, 10, 27), channel='CREDIT_CARD', category=cls.food)

        cls.costs = costs = build_owner('payment-costs')
        food = Category.objects.create(user=costs.user, name='Food', transaction_type='EXPENSE')
        add_transaction(costs, '100.00', date(2026, 10, 10), channel='CREDIT_CARD', category=food)
        add_credit(costs, '20.00', OCT, date(2026, 10, 30), category=food)
        add_points(costs, '40.00', date(2026, 10, 15))

        cls.plan = plan = build_owner('payment-installments')
        add_transaction(plan, '100.00', date(2026, 10, 10), channel='CREDIT_CARD', installments=3)

        cls.excess = excess = build_owner('payment-excess')
        add_transaction(excess, '100.00', date(2026, 10, 10), channel='CREDIT_CARD')
        add_credit(excess, '150.00', OCT, date(2026, 10, 20))
        for owner in (shift, costs, plan, excess):
            assert_no_ties(owner.user)

    def reader(self, owner, **values):
        return FinanceReader(owner.user, base_currency='BRL', **values)

    def test_a8_shift(self):
        reader = self.reader(self.shift)
        with read_only():
            october = reader.spending(Period.month(2026, 10), STATEMENT, CATEGORY)
            self.assertEqual(text(october.total), '130.00')
            self.assertEqual(rows(october), [('Food', '100.00'), ('Transport', '30.00')])
            self.assertEqual(total(reader, NOV, STATEMENT), '50.00')
            self.assertEqual(rows(reader.spending(Period.month(2026, 10), PAYMENT, CATEGORY)), [('Transport', '30.00')])
            self.assertEqual(total(reader, OCT, PAYMENT), '30.00')
            self.assertEqual(rows(reader.spending(Period.month(2026, 11), PAYMENT, CATEGORY)), [('Food', '100.00')])
            self.assertEqual(rows(reader.spending(Period.month(2026, 12), PAYMENT, CATEGORY)), [('Food', '50.00')])
            # The card row moves with its statement; the PIX row stays in its month.
            self.assertEqual([(row.key, text(row.total)) for row in
                              reader.spending(Period.month(2026, 11), PAYMENT, INSTRUMENT).rows],
                             [(f'cc:{self.shift.credit_card.pk}', '100.00')])
            # A window that holds every payment month keeps the whole amount.
            window = Period.window(OCT, 3)
            self.assertEqual([text(reader.spending(window, basis).total) for basis in (STATEMENT, PAYMENT)],
                             ['180.00', '180.00'])
            self.assertEqual(text(month_flows(reader, NOV, PAYMENT).expenses), '100.00')
        # PAYMENT is the default basis.
        self.assertEqual(text(reader.spending(Period.month(2026, 12)).total), '50.00')

    def test_realized_date(self):
        reader = self.reader(self.shift)
        with read_only():
            self.assertEqual(total(reader, NOV, PAYMENT, through=date(2026, 11, 4)), '0.00')
            self.assertEqual(total(reader, NOV, PAYMENT, through=date(2026, 11, 5)), '100.00')
            self.assertEqual(text(month_flows(reader, NOV, PAYMENT, through=date(2026, 11, 4)).expenses), '0.00')
            # The statement basis realizes the purchase on its own date.
            self.assertEqual(total(reader, OCT, STATEMENT, through=date(2026, 10, 10)), '100.00')
            self.assertEqual(total(reader, OCT, STATEMENT, through=date(2026, 10, 12)), '130.00')
            self.assertEqual(total(reader, OCT, PAYMENT, through=date(2026, 10, 11)), '0.00')
            self.assertEqual(total(reader, OCT, PAYMENT, through=date(2026, 10, 12)), '30.00')

    def test_credit_and_bank_costs(self):
        reader = self.reader(self.costs)
        with read_only():
            november = reader.spending(Period.month(2026, 11), PAYMENT, CATEGORY)
            october = reader.spending(Period.month(2026, 10), STATEMENT, CATEGORY)
            self.assertEqual(text(reader.spending(Period.month(2026, 10), PAYMENT).total), '0.00')
            for spent in (november, october):
                self.assertEqual(rows(spent), [('Food', '80.00')])
                self.assertEqual((text(spent.sources_total), text(spent.bank_costs), text(spent.total)),
                                 ('80.00', '40.00', '120.00'))
            # The credit and the points purchase are realized on the due date.
            self.assertEqual(total(reader, NOV, PAYMENT, through=date(2026, 11, 4)), '0.00')
            self.assertEqual(total(reader, NOV, PAYMENT, through=date(2026, 11, 5)), '120.00')
            flows = month_flows(reader, NOV, PAYMENT)
            self.assertEqual((text(flows.sources_expenses), text(flows.bank_costs), text(flows.expenses)),
                             ('80.00', '40.00', '120.00'))

    def test_installments(self):
        reader = self.reader(self.plan)
        with read_only():
            self.assertEqual([total(reader, month, PAYMENT) for month in Period.window(OCT, 5).months],
                             ['0.00', '33.34', '33.33', '33.33', '0.00'])
            self.assertEqual([total(reader, month, STATEMENT) for month in Period.window(OCT, 4).months],
                             ['33.34', '33.33', '33.33', '0.00'])
            buckets = reader.spending(Period.month(2026, 11), PAYMENT, RECURRENCE)
            self.assertEqual([(row.key, text(row.total)) for row in buckets.rows],
                             [('installment', '33.34'), ('fixed', '0.00'), ('one_off', '0.00')])

    def test_credits_above_the_purchases_keep_the_signed_sum(self):
        # Q4: the payment basis keeps the signed sum in the due month. The cash
        # plan floors the invoice at zero, so it is not an equal here.
        reader = self.reader(self.excess)
        self.assertEqual(total(reader, NOV, PAYMENT), '-50.00')
        self.assertEqual(total(reader, OCT, STATEMENT), '-50.00')
        plan = calculate_cash_flow(capture_snapshot(self.excess.user, date(2026, 10, 31), 1, currency='BRL'))
        self.assertEqual([(row['month'], str(row['consumption'])) for row in plan['months']], [('2026-11', '0.00')])


class PaymentRuleTests(ClockMixin, TestCase):
    """Due dates before the purchase, foreign cards, legacy rows, the date limit and manual settlement."""

    TODAY = MATRIX_TODAY

    @classmethod
    def setUpTestData(cls):
        # Closes on the 20th and is due on the 28th of the statement month.
        cls.early = early = build_owner('payment-early', closing_day=20, due_day=28)
        add_transaction(early, '100.00', date(2026, 10, 29), channel='CREDIT_CARD',
                        billing_override=Transaction.BillChoice.CURRENT)

        cls.dollar = dollar = build_owner('payment-dollar', currency='USD')
        add_transaction(dollar, '100.00', date(2026, 10, 10), channel='CREDIT_CARD')
        add_transaction(dollar, '10.00', date(2026, 9, 10), channel='CREDIT_CARD')
        for when, rate in ((date(2026, 10, 31), '5.00'), (date(2026, 11, 30), '6.00')):
            ExchangeRate.objects.create(user=dollar.user, from_currency='USD', to_currency='BRL', rate=D(rate),
                                        effective_date=when)

        cls.legacy = legacy = build_owner('payment-legacy')
        item = add_transaction(legacy, '100.00', date(2026, 10, 12))
        # Model validation allows installments only on cards; update() bypasses it.
        corrupt(Transaction, item.pk, installments=3)

        cls.limit = limit = build_owner('payment-limit')
        add_transaction(limit, '70.00', date(9999, 11, 10), channel='CREDIT_CARD')
        add_transaction(limit, '100.00', date(9999, 12, 10), channel='CREDIT_CARD')
        add_credit(limit, '10.00', date(9999, 12, 1), date(9999, 12, 15))
        add_points(limit, '40.00', date(9999, 12, 10))

        cls.manual = manual = build_owner('payment-manual')
        CreditCard.objects.filter(pk=manual.credit_card.pk).update(manual_settlement_from=date(2026, 11, 1))
        add_transaction(manual, '100.00', date(2026, 10, 10), channel='CREDIT_CARD')
        sync_user_ledger(manual.user)
        cls.manual_invoice = CardInvoice.objects.get(card=manual.credit_card, reference_month=OCT)
        InvoicePayment.objects.create(user=manual.user, invoice=cls.manual_invoice, account=manual.account,
                                      amount=D('40.00'), date=date(2026, 11, 20))
        for owner in (early, dollar, legacy, limit, manual):
            assert_no_ties(owner.user)

    def reader(self, owner, **values):
        return FinanceReader(owner.user, base_currency='BRL', **values)

    def test_a_due_date_before_the_purchase(self):
        # The current-bill choice puts a purchase of 29 October in the October
        # statement, which is due on 28 October.
        reader = self.reader(self.early)
        self.assertEqual(total(reader, OCT, PAYMENT), '100.00')
        self.assertEqual(total(reader, OCT, PAYMENT, through=date(2026, 10, 28)), '0.00')
        self.assertEqual(total(reader, OCT, PAYMENT, through=date(2026, 10, 29)), '100.00')
        self.assertEqual(total(reader, OCT, STATEMENT, through=date(2026, 10, 28)), '0.00')

    def test_a_foreign_card_uses_the_rate_date_of_its_payment_month(self):
        conversion = ConversionContext(self.dollar.user, base_currency='BRL')

        def value(as_of):
            return str(conversion.convert(D('100.00'), 'USD', as_of=as_of))

        october_rate, november_rate = value(date(2026, 10, 31)), value(date(2026, 11, 30))
        self.assertEqual((D(october_rate), D(november_rate)), (D('500'), D('600')))
        reader = self.reader(self.dollar)
        self.assertEqual(total(reader, OCT, STATEMENT), october_rate)
        # Today (10 November) is earlier than the month end, and the statement
        # was due on 5 November, so today's rate applies: the 31 October rate.
        self.assertEqual(total(reader, NOV, PAYMENT), october_rate)
        later = self.reader(self.dollar, today=date(2026, 12, 15))
        self.assertEqual(total(later, OCT, STATEMENT), october_rate)
        self.assertEqual(total(later, NOV, PAYMENT), november_rate)
        self.assertEqual(total(later, NOV, PAYMENT, through=date(2026, 11, 20)), october_rate)
        # The September statement has no rate on 30 September. It is due on
        # 5 October and is valued at the 31 October rate on the payment basis.
        september = reader.spending(Period.month(2026, 9), STATEMENT)
        self.assertEqual((text(september.total), september.completeness.missing_currencies), ('0.00', ('USD',)))
        october = reader.spending(Period.month(2026, 10), PAYMENT)
        self.assertEqual(october.total.amount, D('50'))
        self.assertEqual(october.completeness.missing_currencies, ())

    def test_legacy_account_installments(self):
        # Q5: a legacy installment row on an account counts one installment in
        # each reference month on both bases, although its cash date is always
        # the source date.
        reader = self.reader(self.legacy)
        months = Period.window(OCT, 4).months
        for basis in (STATEMENT, PAYMENT):
            self.assertEqual([total(reader, month, basis) for month in months], ['33.34', '33.33', '33.33', '0.00'])
            self.assertEqual(total(reader, DEC, basis, through=date(2026, 10, 12)), '33.33')
        # The commitment snapshot puts the three installments on the cash date.
        # This is the documented difference of Q5.
        snapshot = commitment_snapshot(self.legacy.user, OCT, month_basis='payment_date')
        self.assertEqual([str(snapshot_total(snapshot, f'{month:%Y-%m}')) for month in months],
                         ['100.00', '0.00', '0.00', '0.00'])

    def test_a_due_date_after_the_date_limit(self):
        # Q6: the December 9999 statement is due in January 10000, so it has no
        # payment month. The November 9999 statement is due on 5 December 9999.
        reader = self.reader(self.limit)
        december = Period.month(9999, 12)
        statement = reader.spending(december, STATEMENT)
        self.assertEqual((text(statement.sources_total), text(statement.bank_costs), text(statement.total)),
                         ('90.00', '40.00', '130.00'))
        self.assertEqual(total(reader, date(9999, 11, 1), STATEMENT), '70.00')
        payment = reader.spending(december, PAYMENT, CATEGORY)
        self.assertEqual((text(payment.total), text(payment.bank_costs)), ('70.00', '0.00'))
        self.assertEqual(total(reader, date(9999, 11, 1), PAYMENT), '0.00')
        self.assertTrue(payment.completeness.complete)

    def test_a_manual_card_counts_the_whole_statement_on_its_due_date(self):
        # Q1 (A8): the payment basis counts the statement in its due month in
        # either settlement mode. A confirmed payment does not move it.
        self.assertTrue(self.manual_invoice.manual_settlement)
        reader = self.reader(self.manual)
        self.assertEqual(total(reader, NOV, PAYMENT), '100.00')
        self.assertEqual(total(reader, NOV, PAYMENT, through=date(2026, 11, 4)), '0.00')
        self.assertEqual(total(reader, NOV, PAYMENT, through=self.TODAY), '100.00')
        later = self.reader(self.manual, today=date(2026, 11, 25))
        self.assertEqual(total(later, NOV, PAYMENT, through=date(2026, 11, 25)), '100.00')
        self.assertEqual(total(later, DEC, PAYMENT), '0.00')
        # invoices() shows the confirmed part: payments dated through the reader's today.
        card = self.manual.credit_card.pk
        for current, paid, remaining in ((reader, '0.00', '100.00'), (later, '40.00', '60.00')):
            (row,) = current.invoices(open_only=False, card_id=card).rows
            self.assertEqual((row.invoice_id, row.manual_settlement, exact(row.amount), exact(row.paid),
                              exact(row.remaining)),
                             (self.manual_invoice.pk, True, ('100.00', 'BRL'), (paid, 'BRL'), (remaining, 'BRL')))


class WithoutCardsTests(ClockMixin, TestCase):
    """Without card sources, every payment-basis read equals the statement-basis read exactly."""

    TODAY = MATRIX_TODAY

    @classmethod
    def setUpTestData(cls):
        owner = build_owner('payment-no-cards')
        cls.user = owner.user
        dollar = BankAccount.objects.create(user=owner.user, bank=owner.bank, name='Dollar', currency='USD',
                                            opening_balance=D('0.00'), opening_date=date(2020, 1, 1))
        for when, rate in ((date(2026, 9, 1), '5.10'), (date(2026, 10, 15), '5.25'), (date(2026, 11, 20), '5.75')):
            ExchangeRate.objects.create(user=owner.user, from_currency='USD', to_currency='BRL', rate=D(rate),
                                        effective_date=when)
        add_transaction(owner, '30.00', date(2026, 10, 12))
        add_transaction(owner, '12.00', date(2026, 11, 14), channel='DEBIT_CARD')
        add_transaction(owner, '1800.00', date(2026, 1, 31), channel='ACCOUNT', is_fixed=True)
        add_transaction(owner, '7500.00', date(2026, 1, 30), channel='ACCOUNT', kind='INCOME', is_fixed=True)
        Transaction.objects.create(user=owner.user, title='Cloud', amount=D('20.00'), transaction_type='EXPENSE',
                                   category=owner.expense, payment_channel='ACCOUNT', bank_account=dollar,
                                   date=date(2026, 8, 31), is_fixed=True)
        Transaction.objects.create(user=owner.user, title='Conference', amount=D('150.00'),
                                   transaction_type='EXPENSE', category=owner.expense, payment_channel='ACCOUNT',
                                   bank_account=dollar, date=date(2026, 11, 25))
        legacy = add_transaction(owner, '100.00', date(2026, 10, 3))
        corrupt(Transaction, legacy.pk, installments=3)
        add_points(owner, '25.00', date(2026, 10, 16), funding_account=owner.account)
        add_legacy_iof(owner, '1.50', date(2026, 11, 4), iof_account=owner.account)
        assert_no_ties(owner.user)

    def test_both_bases_give_equal_reads(self):
        reader = FinanceReader(self.user, base_currency='BRL')
        periods = [Period((month,)) for month in Period.window(date(2026, 9, 1), 4).months]
        periods += [Period.window(date(2026, 9, 1), 4), Period.trailing(NOV, 6)]
        compared = 0
        with read_only():
            for period in periods:
                for by in (None, CATEGORY, INSTRUMENT, RECURRENCE):
                    for through in (None, date(2026, 10, 15), self.TODAY, date(2026, 11, 30)):
                        with self.subTest(period=period.months[0], count=len(period.months), by=by, through=through):
                            statement = reader.spending(period, STATEMENT, by, through=through)
                            payment = reader.spending(period, PAYMENT, by, through=through)
                            self.assertEqual(without_basis(payment), without_basis(statement))
                            compared += bool(statement.total.amount)
            for month in Period.window(date(2026, 9, 1), 4).months:
                for through in (None, self.TODAY):
                    self.assertEqual(month_flows(reader, month, PAYMENT, through=through).to_json(),
                                     month_flows(reader, month, STATEMENT, through=through).to_json())
        self.assertGreater(compared, 0)


class BenchmarkPaymentChecks:
    """Payment-basis checks on the reporting benchmark (``seed_benchmark``)."""

    START = date(2021, 11, 1)
    SNAPSHOT_STARTS = (date(2021, 11, 1), date(2026, 10, 1))

    def reader(self):
        return FinanceReader(self.user, base_currency='BRL')

    def test_payment_totals_equal_the_commitment_snapshot(self):
        reader = self.reader()
        for start in self.SNAPSHOT_STARTS:
            snapshots = {basis: commitment_snapshot(self.user, start, month_basis=name)
                         for basis, name in ((PAYMENT, 'payment_date'), (STATEMENT, 'reference_month'))}
            for month in Period.window(start, 12).months:
                for basis, snapshot in snapshots.items():
                    with self.subTest(start=start, month=month, basis=basis):
                        self.assertEqual(total(reader, month, basis),
                                         str(snapshot_total(snapshot, f'{month:%Y-%m}')))


class BenchmarkPaymentTests(BenchmarkPaymentChecks, ClockMixin, TestCase):
    """The benchmark card with ``due_day=5``: each statement is due in the next month."""

    TODAY = MATRIX_TODAY
    # The card statements of the benchmark run from December 2021 to July 2022.
    CONSERVATION_MONTHS = (date(2021, 12, 1), date(2022, 1, 1), date(2022, 3, 1), date(2022, 7, 1),
                           date(2022, 8, 1), date(2026, 11, 1))

    @classmethod
    def setUpTestData(cls):
        cls.user = get_user_model().objects.create_user('payment-benchmark')
        seed_benchmark(cls.user, 60, cls.TODAY, due_day=5)
        assert_no_ties(cls.user)

    def test_conservation(self):
        """Σ PAYMENT(M ≤ L) + the statements of L or earlier that are due after L = Σ STATEMENT(M ≤ L).

        The statements in transit come from the stored invoices of the
        synchronizer, which is independent of the reader. The benchmark has
        no invoice credit, so each invoice amount is the statement total.
        """
        reader = self.reader()
        in_transit = []
        for last in self.CONSERVATION_MONTHS:
            with self.subTest(last=last):
                count = (last.year - self.START.year) * 12 + last.month - self.START.month + 1
                period = Period.window(self.START, count)
                transit = sum(CardInvoice.objects.filter(
                    user=self.user, reference_month__lte=last, due_date__gt=month_end(last),
                ).values_list('amount', flat=True), ZERO)
                in_transit.append(transit)
                payment = reader.spending(period, PAYMENT).total
                self.assertEqual(text(payment + Money(transit, 'BRL')), text(reader.spending(period, STATEMENT).total))
        self.assertTrue(any(in_transit))

    def test_payment_totals_equal_the_cash_plan_consumption(self):
        """The cash-plan consumption equals PAYMENT after its cutoff.

        For the months after the cutoff month, it equals the full payment
        total. For the cutoff month, it equals the full total less the total
        realized through the cutoff.
        """
        reader = self.reader()
        for cutoff in (self.TODAY, date(2021, 12, 10), date(2022, 1, 31)):
            plan = calculate_cash_flow(capture_snapshot(self.user, cutoff, 6, currency='BRL'))
            for row in plan['months']:
                month = row['month_start']
                with self.subTest(cutoff=cutoff, month=month):
                    expected = reader.spending(Period((month,)), PAYMENT).total
                    if month == cutoff.replace(day=1):
                        expected -= reader.spending(Period((month,)), PAYMENT, through=cutoff).total
                    self.assertEqual(str(row['consumption']), text(expected))


class SameMonthBenchmarkPaymentTests(BenchmarkPaymentChecks, ClockMixin, TestCase):
    """The original benchmark card is due in its statement month, so both bases give equal month totals."""

    TODAY = MATRIX_TODAY

    @classmethod
    def setUpTestData(cls):
        cls.user = get_user_model().objects.create_user('payment-benchmark-same-month')
        seed_benchmark(cls.user, 60, cls.TODAY)
        assert_no_ties(cls.user)

    def test_month_totals_are_equal_on_both_bases(self):
        reader = self.reader()
        for month in Period.window(self.START, 12).months:
            with self.subTest(month=month):
                self.assertEqual(total(reader, month, PAYMENT), total(reader, month, STATEMENT))


class RecordedOwnerPaymentTests(ClockMixin, TestCase):
    """A BRL owner with card purchases, installments, a credit, points purchases and legacy IOF.

    The commitment snapshot and the cash plan read each source kind of the
    payment basis, so both must equal the reader for this owner.
    """

    TODAY = MATRIX_TODAY

    @classmethod
    def setUpTestData(cls):
        cls.owner = owner = build_owner('payment-recorded')
        add_transaction(owner, '100.00', date(2026, 10, 10), channel='CREDIT_CARD')
        add_transaction(owner, '30.00', date(2026, 10, 12))
        add_transaction(owner, '50.00', date(2026, 10, 27), channel='CREDIT_CARD')
        add_transaction(owner, '100.00', date(2026, 9, 26), channel='CREDIT_CARD', installments=3)
        add_transaction(owner, '49.90', date(2026, 6, 15), channel='CREDIT_CARD', is_fixed=True)
        add_credit(owner, '20.00', OCT, date(2026, 10, 30))
        add_points(owner, '40.00', date(2026, 10, 15))
        add_legacy_iof(owner, '2.50', date(2026, 10, 21))
        assert_no_ties(owner.user)

    def test_payment_totals_equal_the_commitment_snapshot(self):
        # The account-funded points purchase and the account IOF are not in the
        # cash plan without a synchronization, so they are added here only.
        add_points(self.owner, '25.00', date(2026, 11, 16), funding_account=self.owner.account)
        add_legacy_iof(self.owner, '1.50', date(2026, 10, 20), iof_account=self.owner.account)
        reader = FinanceReader(self.owner.user, base_currency='BRL')
        start = date(2026, 9, 1)
        snapshots = {basis: commitment_snapshot(self.owner.user, start, month_basis=name)
                     for basis, name in ((PAYMENT, 'payment_date'), (STATEMENT, 'reference_month'))}
        amounts = set()
        for month in Period.window(start, 12).months:
            for basis, snapshot in snapshots.items():
                with self.subTest(month=month, basis=basis):
                    value = total(reader, month, basis)
                    self.assertEqual(value, str(snapshot_total(snapshot, f'{month:%Y-%m}')))
                    amounts.add((basis, month, value))
        self.assertIn((PAYMENT, NOV, '230.74'), amounts)

    def test_payment_totals_equal_the_cash_plan_consumption(self):
        reader = FinanceReader(self.owner.user, base_currency='BRL')
        for cutoff in (date(2026, 9, 30), date(2026, 10, 20), date(2026, 11, 4)):
            plan = calculate_cash_flow(capture_snapshot(self.owner.user, cutoff, 4, currency='BRL'))
            for row in plan['months']:
                month = row['month_start']
                with self.subTest(cutoff=cutoff, month=month):
                    expected = reader.spending(Period((month,)), PAYMENT).total
                    if month == cutoff.replace(day=1):
                        expected -= reader.spending(Period((month,)), PAYMENT, through=cutoff).total
                    self.assertEqual(str(row['consumption']), text(expected))


class DemoPaymentTests(ClockMixin, TestCase):
    """The demo profile: three automatic cards, one manual card, points purchases and IOF.

    The design expects no equality on the demo, because the commitment
    snapshot values foreign rows at today's rate and the cash plan contains
    manual invoices. From the demo month on, the snapshot holds only BRL rows,
    so it equals the reader there. The cash plan differs only by the overdue
    manual invoices, which it moves to its first month without a date.
    """

    TODAY = DEMO_AS_OF
    START = date(2026, 9, 1)

    @classmethod
    def setUpTestData(cls):
        cls.user = seed_demo()
        assert_no_ties(cls.user)

    def test_payment_totals_equal_the_commitment_snapshot_of_brl_rows(self):
        reader = FinanceReader(self.user)
        snapshot = commitment_snapshot(self.user, self.START, month_basis='payment_date')
        self.assertEqual({row['currency'] for row in snapshot['rows']}, {'BRL'})
        self.assertGreater(len({row['instrument'] for row in snapshot['rows']}), 3)
        for month in Period.window(self.START, 12).months:
            with self.subTest(month=month):
                self.assertEqual(total(reader, month, PAYMENT), str(snapshot_total(snapshot, f'{month:%Y-%m}')))

    def test_the_cash_plan_differs_only_by_overdue_manual_invoices(self):
        reader = FinanceReader(self.user)
        cutoff = self.TODAY
        plan = calculate_cash_flow(capture_snapshot(self.user, cutoff, 6, currency='BRL'))
        overdue = ZERO
        for row in plan['months']:
            month = row['month_start']
            with self.subTest(month=month):
                expected = reader.spending(Period((month,)), PAYMENT).total
                if month == cutoff.replace(day=1):
                    expected -= reader.spending(Period((month,)), PAYMENT, through=cutoff).total
                # A manual invoice due on or before the cutoff and not fully
                # paid has no payment date in the plan. The payment basis
                # counted it in its due month (A8).
                undated = sum((event['amount'] for event in row['events'] if event['date'] is None), ZERO)
                overdue += undated
                self.assertEqual(str(row['consumption'] - undated), text(expected))
        self.assertGreater(overdue, ZERO)
