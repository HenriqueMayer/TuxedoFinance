# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The spending basis of Home and Analytics (design 2.2, section 2; R9 and A8).

Terms: on the *payment basis* a card purchase counts in the month its
invoice is due; on the *statement basis* it counts in its statement month.
Other expenses count in the month they are paid on both bases. Home always
uses the payment basis. Analytics uses the ``basis`` query: ``statement`` in
any letter case selects the statement basis, and any other value, or no
value, the payment basis.

The worked example (design 2.1, section 5.4): the card closes on the 25th
and is due on the 5th of the next month, today is 10 November 2026, and the
purchases are a card purchase on 10 October (Food, 100.00), a PIX payment on
12 October (Transport, 30.00) and a card purchase on 27 October (Food, 50.00).

The R9 legs of package 2.2 are here: Home, the Analytics outlook, the
cash-flow chart and ``FinanceReader.spending`` agree on the payment basis,
the category rows of a past month plus its bank costs equal Home, and Home
equals the current cash plan. Two legs are pending for package 4.1: the
budget limits from the payment-basis category families, and the monthly
spending of the new Plan. Until then ``planning:budgets`` stays on the
statement basis, and no test compares it with Home.
"""
from datetime import date
from decimal import Decimal
from unittest import mock

from django.contrib.auth import get_user_model
from django.core import signing
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from banking.models import BankAccount, CardInvoiceCredit, ExchangeRate, LoyaltyEntry, LoyaltyProgram
from categories.models import Category
from queries.reader import FinanceReader
from queries.spending import bank_costs
from queries.tests.fixtures import ClockMixin, MATRIX_TODAY, add_transaction, build_owner, seed_benchmark
from queries.types import Basis, Breakdown, Period
from queries.valuation import month_end
from sandbox.cash_flow import calculate_cash_flow, capture_snapshot
from transactions.models import Transaction, TransactionSplit
from transactions.services import sync_user_ledger
from transactions.tests.queries import writes


D = Decimal
OCT, NOV, DEC = date(2026, 10, 1), date(2026, 11, 1), date(2026, 12, 1)
MONTHLY = {'HTTP_HX_REQUEST': 'true', 'HTTP_HX_TARGET': 'finance-monthly-analysis'}
REPORTS = {'HTTP_HX_REQUEST': 'true', 'HTTP_HX_TARGET': 'reports-charts'}


def shift(month, offset):
    index = month.year * 12 + month.month - 1 + offset
    return date(index // 12, index % 12 + 1, 1)


def categories(response):
    return [(row['name'], row['total']) for row in response.context['expense_categories']]


def expenses_by_month(rows):
    return {row['date']: row['expenses'] for row in rows}


class WorkedExampleTests(ClockMixin, TestCase):
    TODAY = MATRIX_TODAY

    @classmethod
    def setUpTestData(cls):
        cls.owner = owner = build_owner('basis-example')
        cls.food = Category.objects.create(user=owner.user, name='Food', transaction_type='EXPENSE')
        transport = Category.objects.create(user=owner.user, name='Transport', transaction_type='EXPENSE')
        cls.early = add_transaction(owner, '100.00', date(2026, 10, 10), channel='CREDIT_CARD', category=cls.food)
        add_transaction(owner, '30.00', date(2026, 10, 12), category=transport)
        cls.late = add_transaction(owner, '50.00', date(2026, 10, 27), channel='CREDIT_CARD', category=cls.food)
        sync_user_ledger(owner.user)

    def setUp(self):
        self.client.force_login(self.owner.user)

    def home(self, **query):
        return self.client.get(reverse('dashboard:index'), query)

    def analytics(self, *, headers=None, **query):
        return self.client.get(reverse('analytics:index'), query, **(headers or {}))

    def test_the_basis_query_is_parsed(self):
        for value, expected in ((None, 'payment'), ('payment', 'payment'), ('statement', 'statement'),
                                ('STATEMENT', 'statement'), ('', 'payment'), ('bogus', 'payment')):
            with self.subTest(value=value):
                response = self.analytics(**({} if value is None else {'basis': value}))
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.context['spending_basis'], expected)
        plain, ignored = self.home(), self.home(basis='statement')
        self.assertEqual(ignored.context['spending_basis'], 'payment')
        self.assertEqual(ignored.context['performance'], plain.context['performance'])

    def test_home_counts_card_purchases_in_their_due_month(self):
        self.assertEqual(self.home(month='2026-10').context['performance']['full_month']['expenses'], D('30.00'))
        current = self.home().context['performance']
        self.assertEqual((current['through_cutoff']['expenses'], current['remaining']['expenses']),
                         (D('100.00'), D('0.00')))
        self.assertEqual(self.home(month='2026-12').context['performance']['full_month']['expenses'], D('50.00'))

    def test_analytics_on_the_payment_basis(self):
        response = self.analytics()
        self.assertEqual(categories(response), [('Food', D('100.00'))])
        outlook = expenses_by_month(response.context['outlook'])
        self.assertEqual((outlook[NOV], outlook[DEC]), (D('100.00'), D('50.00')))
        evolution = response.context['evolution']
        months = expenses_by_month(evolution['months'])
        self.assertEqual((months[OCT], months[NOV], months[DEC]), (D('30.00'), D('100.00'), D('50.00')))
        # The Monthly result card shows the result of the anchor month.
        self.assertEqual(evolution['current_month']['balance'], D('-100.00'))

    def test_analytics_on_the_statement_basis(self):
        response = self.analytics(basis='statement')
        self.assertEqual(categories(response), [('Food', D('50.00'))])
        months = expenses_by_month(response.context['evolution']['months'])
        self.assertEqual((months[OCT], months[NOV]), (D('130.00'), D('50.00')))

    def test_before_the_due_date(self):
        with mock.patch('django.utils.timezone.localdate', return_value=date(2026, 11, 4)):
            current = self.home().context['performance']
            payment, statement = self.analytics(), self.analytics(basis='statement')
        self.assertEqual((current['through_cutoff']['expenses'], current['remaining']['expenses']),
                         (D('0.00'), D('100.00')))
        self.assertEqual(categories(payment), [])
        self.assertEqual(categories(statement), [('Food', D('50.00'))])

    def test_a_category_composition_before_the_due_date_lists_only_realized_sources(self):
        # On 4 November the card purchase of 10 October is not realized on the
        # payment basis: its invoice is due on 5 November. The Food mark and
        # its composition therefore contain only the PIX payment of 2 November.
        pix = add_transaction(self.owner, '30.00', date(2026, 11, 2), category=self.food)
        sync_user_ledger(self.owner.user)
        with mock.patch('django.utils.timezone.localdate', return_value=date(2026, 11, 4)):
            response = self.analytics()
            self.assertEqual(categories(response), [('Food', D('30.00'))])
            token = response.context['category_selection']['points'][0]['details'][0]
            payload = signing.loads(token.split('token=')[1], salt='chart-details')
            self.assertEqual((payload['basis'], payload['cutoff']), ('payment', '2026-11-04'))
            self.assertEqual(self.details(token),
                             [('Food', '3000', [reverse('transactions:update', args=[pix.pk])])])

    def details(self, url):
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        return [(row['label'], row['cents'], [source['url'] for source in row['sources']])
                for row in response.json()['rows']]

    def test_compositions_list_the_sources_of_the_basis(self):
        early = reverse('transactions:update', args=[self.early.pk])
        late = reverse('transactions:update', args=[self.late.pk])
        card = f'cc:{self.owner.credit_card.pk}'
        for basis, source, cents in (('payment', early, '10000'), ('statement', late, '5000')):
            with self.subTest(basis=basis):
                response = self.analytics(**({'basis': basis} if basis == 'statement' else {}))
                context = response.context
                expected = [('Food', cents, [source])]
                category = context['category_selection']['points'][0]['details'][0]
                self.assertEqual(signing.loads(category.split('token=')[1], salt='chart-details')['basis'], basis)
                self.assertEqual(self.details(category), expected)
                index = [row['date'] for row in context['evolution']['months']].index(NOV)
                self.assertEqual(self.details(context['cashflow_selection']['points'][index]['details'][2]), expected)
                row = [row['key'] for row in context['instrument_activity']['instruments']].index(card)
                self.assertEqual(self.details(context['instrument_selection']['points'][row]['details'][0]), expected)
                self.assertEqual(self.details(context['recurrence_selection']['points'][0]['details'][0]), expected)

    def token(self, **payload):
        values = {'user': self.owner.user.pk, 'scope': 'cashflow', 'series': 'expenses', 'period': '2026-11',
                  **payload}
        return reverse('dashboard:chart_details') + '?token=' + signing.dumps(values, salt='chart-details',
                                                                            compress=True)

    def test_a_token_without_a_basis_is_a_statement_token(self):
        # Every token minted before package 2.2 came from a statement-basis page.
        late = reverse('transactions:update', args=[self.late.pk])
        self.assertEqual(self.details(self.token()), [('Food', '5000', [late])])
        response = self.client.get(self.token(basis='bogus'))
        self.assertEqual((response.status_code, response.json()), (400, {'error': 'invalid_scope'}))

    def test_requests_on_a_current_ledger_do_not_write(self):
        context = self.analytics(basis='statement').context
        token = context['cashflow_selection']['points'][5]['details'][2]
        requests = (
            (reverse('dashboard:index'), {}, {}),
            (reverse('analytics:index'), {}, {}),
            (reverse('analytics:index'), {'basis': 'statement'}, {}),
            (reverse('analytics:index'), {'basis': 'statement'}, MONTHLY),
            (reverse('analytics:index'), {}, REPORTS),
            (token, {}, {}),
        )
        for path, query, headers in requests:
            with self.subTest(path=path[:40], query=query, headers=bool(headers)):
                with CaptureQueriesContext(connection) as captured:
                    self.assertEqual(self.client.get(path, query, **headers).status_code, 200)
                self.assertEqual(writes(captured), [])


class ExchangeRateBannerTests(ClockMixin, TestCase):
    TODAY = MATRIX_TODAY

    @classmethod
    def setUpTestData(cls):
        cls.owner = owner = build_owner('basis-banner')
        # A dollar account without a rate: its balance has no converted value.
        cls.dollar = BankAccount.objects.create(user=owner.user, bank=owner.bank, name='Dollar', currency='USD',
                                                opening_balance=D('100.00'), opening_date=date(2020, 1, 1))
        add_transaction(owner, '30.00', date(2026, 11, 3))
        sync_user_ledger(owner.user)

    def setUp(self):
        self.client.force_login(self.owner.user)

    def test_the_home_banner_covers_only_the_performance_flows(self):
        self.assertEqual(self.client.get(reverse('dashboard:index')).context['missing_currencies'], [])
        monthly = self.client.get(reverse('analytics:index'))
        # The monthly island shows the projected balances of the outlook.
        self.assertEqual(monthly.context['monthly_missing_currencies'], ['USD'])
        Transaction.objects.create(user=self.owner.user, title='Dollar purchase', amount=D('10.00'),
                                   transaction_type='EXPENSE', category=self.owner.expense, payment_channel='PIX',
                                   bank_account=self.dollar, date=date(2026, 11, 4))
        sync_user_ledger(self.owner.user)
        self.assertEqual(self.client.get(reverse('dashboard:index')).context['missing_currencies'], ['USD'])


class PaymentBasisAgreementTests(ClockMixin, TestCase):
    """R9 on the benchmark with a card due on the 5th of the next month, plus a split, a credit,
    a card points purchase and a dollar account with dated rates."""

    TODAY = MATRIX_TODAY
    MONTHS = tuple(shift(MATRIX_TODAY.replace(day=1), offset) for offset in range(-2, 4))

    @classmethod
    def setUpTestData(cls):
        users = get_user_model().objects
        cls.user = user = users.create_user('basis-agreement')
        seeded = seed_benchmark(user, 60, cls.TODAY, due_day=5)
        card, category = seeded['card'], seeded['category']
        other = Category.objects.create(user=user, name='Split share', transaction_type='EXPENSE')
        split = Transaction.objects.create(user=user, title='Split purchase', amount=D('90.00'),
                                           transaction_type='EXPENSE', category=category,
                                           payment_channel='CREDIT_CARD', credit_card=card, date=date(2026, 10, 2))
        TransactionSplit.objects.create(transaction=split, category=category, amount=D('60.00'))
        TransactionSplit.objects.create(transaction=split, category=other, amount=D('30.00'))
        CardInvoiceCredit.objects.create(user=user, card=card, category=category, title='Refund', amount=D('15.00'),
                                         date=date(2026, 10, 18), reference_month=date(2026, 10, 1))
        program = LoyaltyProgram.objects.create(user=user, name='Miles')
        # The card closes on the 20th and is due on the 5th of the next month:
        # this points purchase has the statement month September and the due month October.
        cls.points = LoyaltyEntry.objects.create(user=user, program=program, direction='CREDIT', kind='PURCHASE',
                                                 amount=D('1000.00'), date=date(2026, 9, 14),
                                                 funding_credit_card=card, cash_amount=D('40.00'))
        dollar = BankAccount.objects.create(user=user, bank=seeded['bank'], name='Dollar', currency='USD',
                                            opening_balance=D('50.00'), opening_date=date(2020, 1, 1))
        for effective, rate in ((date(2026, 8, 1), '5.10'), (date(2026, 10, 1), '5.30'), (date(2026, 11, 5), '5.50')):
            ExchangeRate.objects.create(user=user, from_currency='USD', to_currency='BRL', rate=D(rate),
                                        effective_date=effective)
        Transaction.objects.create(user=user, title='Dollar fixed', amount=D('7.00'), transaction_type='EXPENSE',
                                   category=category, payment_channel='PIX', bank_account=dollar,
                                   date=date(2026, 9, 8), is_fixed=True)
        sync_user_ledger(user)
        # A BRL owner with automatic cards: the conditions of the cash-plan equality of package 2.1.
        cls.plan = users.create_user('basis-plan')
        seed_benchmark(cls.plan, 60, cls.TODAY, due_day=5)

    def test_home_outlook_cash_flow_chart_and_reader_agree(self):
        self.client.force_login(self.user)
        reader = FinanceReader(self.user)
        outlook = expenses_by_month(self.client.get(
            reverse('analytics:index'), {'month': f'{self.MONTHS[0]:%Y-%m}'}, **MONTHLY).context['outlook'])
        chart = expenses_by_month(self.client.get(reverse('analytics:index'), **REPORTS).context['evolution']['months'])
        for month in self.MONTHS:
            with self.subTest(month=month):
                home = self.client.get(reverse('dashboard:index'), {'month': f'{month:%Y-%m}'})
                expected = reader.spending(Period((month,)), Basis.PAYMENT).total.amount
                self.assertEqual(home.context['performance']['full_month']['expenses'], expected)
                self.assertEqual(outlook[month], expected)
                self.assertEqual(chart[month], expected)
        # The dollar source and the points purchase count in these months.
        self.assertTrue(any(reader.spending(Period((month,)), Basis.PAYMENT).bank_costs.amount
                            for month in self.MONTHS))

    def test_past_category_rows_and_bank_costs_equal_home(self):
        self.client.force_login(self.user)
        reader = FinanceReader(self.user)
        for month in self.MONTHS[:2]:
            with self.subTest(month=month):
                end = month_end(month)
                rows = reader.spending(Period((month,)), Basis.PAYMENT, Breakdown.CATEGORY, through=end)
                costs = bank_costs(reader, month, Basis.PAYMENT, set(), through=end)
                home = self.client.get(reverse('dashboard:index'), {'month': f'{month:%Y-%m}'})
                self.assertEqual(rows.rows_total.amount + costs, home.context['performance']['full_month']['expenses'])

    def test_cash_flow_compositions_list_bank_costs_in_the_basis_month(self):
        self.client.force_login(self.user)
        entry = reverse('banking:entry_update', args=[self.points.pk])
        september = date(2026, 9, 1)
        for basis, month in ((Basis.PAYMENT, OCT), (Basis.STATEMENT, september)):
            context = self.client.get(reverse('analytics:index'), {'basis': basis.value}, **REPORTS).context
            dates = [row['date'] for row in context['evolution']['months']]
            for shown in (september, OCT):
                with self.subTest(basis=basis, month=shown):
                    # The details of a cash-flow mark are income, withdrawals, expenses and investments.
                    url = context['cashflow_selection']['points'][dates.index(shown)]['details'][2]
                    response = self.client.get(url)
                    self.assertEqual(response.status_code, 200)
                    costs = [(row['cents'], [(source['url'], source['cents']) for source in row['sources']])
                             for row in response.json()['rows'] if row['label'] == 'Bank costs']
                    self.assertEqual(costs, [('4000', [(entry, '4000')])] if shown == month else [])

    def test_home_equals_the_current_cash_plan(self):
        self.client.force_login(self.plan)
        plan = calculate_cash_flow(capture_snapshot(self.plan, self.TODAY, 6, currency='BRL'))
        for index, row in enumerate(plan['months']):
            month = row['month_start']
            with self.subTest(month=month):
                performance = self.client.get(reverse('dashboard:index'), {'month': f'{month:%Y-%m}'}).context[
                    'performance']
                # The plan of the current month starts after today.
                expected = performance['remaining' if index == 0 else 'full_month']['expenses']
                self.assertEqual(str(row['consumption']), str(expected))
        self.assertEqual(plan['months'][0]['month_start'], self.TODAY.replace(day=1))
