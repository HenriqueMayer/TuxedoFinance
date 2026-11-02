# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Invoice status and outstanding amounts are calculated when a page is read (R3 step B).

``banking.settlements.invoice_state`` calculates the state of an invoice as
of a date; ``CardInvoice.current_status`` and ``status_label`` use today.
The stored ``status`` and ``paid_at`` columns are a cache of the last
synchronization, so a page shows the right state on a later day without a
write. The clock is fixed: ``NOW`` is 2026-11-10 12:00 in the default
financial time zone (America/Sao_Paulo).
"""
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from accounts.models import UserPreference
from banking.credits import save_invoice_credit
from banking.models import Bank, BankAccount, CardInvoice, CardInvoiceCredit, CreditCard, InvoicePayment
from banking.settlements import attach_invoice_states, future_credit_keys, invoice_state, save_invoice_payment
from categories.models import Category
from core import clock
from transactions.models import Transaction
from transactions.services import _sync_user_ledger, sync_user_ledger


NOW = datetime(2026, 11, 10, 15, 0, tzinfo=UTC)
TODAY = clock.local_date(NOW)
DUE = date(2026, 11, 17)
OPENING = date(2026, 1, 1)
SCHEDULED, PARTIAL, OVERDUE, PAID = (CardInvoice.Status.SCHEDULED, CardInvoice.Status.PARTIAL,
                                     CardInvoice.Status.OVERDUE, CardInvoice.Status.PAID)


def at(day):
    """Return 12:00 of a financial day as an aware instant."""
    return datetime(day.year, day.month, day.day, 15, 0, tzinfo=UTC)


class InvoiceStateFixture(TestCase):
    """An automatic invoice due 2026-11-17 and an overdue manual invoice, synchronized on ``TODAY``."""

    @classmethod
    def setUpClass(cls):
        # The clock must be fixed before setUpTestData synchronizes the fixture.
        clock_patch = patch('django.utils.timezone.now', return_value=NOW)
        clock_patch.start()
        cls.addClassCleanup(clock_patch.stop)
        super().setUpClass()

    @classmethod
    def setUpTestData(cls):
        cls.user = get_user_model().objects.create_user('invoice-state-owner')
        UserPreference.objects.create(user=cls.user, base_currency='BRL', date_format='DMY')
        cls.expense = Category.objects.create(user=cls.user, name='State expenses', transaction_type='EXPENSE')
        cls.bank = Bank.objects.create(user=cls.user, name='State bank')
        cls.account = BankAccount.objects.create(user=cls.user, bank=cls.bank, name='Checking', currency='BRL',
                                                 opening_balance=Decimal('5000.00'), opening_date=OPENING)
        cls.card = CreditCard.objects.create(user=cls.user, account=cls.account, name='Automatic card',
                                             closing_day=10, due_day=17)
        cls.manual_card = CreditCard.objects.create(user=cls.user, account=cls.account, name='Manual card',
                                                    closing_day=5, due_day=12, manual_settlement_from=OPENING)
        # After the closing day: the 2026-11 statement, due 2026-11-17.
        cls.purchase(cls.card, '120.00', date(2026, 10, 15))
        # The 2026-10 statement of the manual card, due 2026-10-12.
        cls.purchase(cls.manual_card, '150.00', date(2026, 9, 20))
        sync_user_ledger(cls.user)
        cls.automatic = CardInvoice.objects.get(card=cls.card)
        cls.manual = CardInvoice.objects.get(card=cls.manual_card)

    @classmethod
    def purchase(cls, card, amount, day):
        return Transaction.objects.create(user=cls.user, title='State purchase', amount=Decimal(amount),
                                          transaction_type='EXPENSE', category=cls.expense,
                                          payment_channel='CREDIT_CARD', credit_card=card, date=day)

    def setUp(self):
        self.client.force_login(self.user)

    def get_counting(self, url, data=None):
        """GET ``url``; return the response, the write statements and the synchronizations."""
        with patch('transactions.services._sync_user_ledger', wraps=_sync_user_ledger) as synchronization:
            with CaptureQueriesContext(connection) as queries:
                response = self.client.get(url, data or {})
        statements = [query['sql'] for query in queries
                      if query['sql'].lstrip().upper().startswith(('INSERT', 'UPDATE', 'DELETE'))
                      and '"django_session"' not in query['sql']]
        return response, statements, synchronization.call_count

    def fresh(self, invoice):
        return CardInvoice.objects.select_related('card').prefetch_related('payments').get(pk=invoice.pk)

    def pay(self, invoice, amount, day=None):
        return save_invoice_payment(InvoicePayment(user=self.user, invoice=self.fresh(invoice), account=self.account,
                                                   amount=Decimal(amount), date=day or TODAY))

    def credit(self, amount, day):
        """Save a credit of the 2026-10 statement of the manual card, dated ``day``."""
        return save_invoice_credit(CardInvoiceCredit(
            user=self.user, card=self.manual_card, category=self.expense, title='Refund', amount=Decimal(amount),
            date=day, reference_month=date(2026, 10, 1)), user=self.user)


class AutomaticInvoiceStateTests(InvoiceStateFixture):
    def test_status_changes_on_the_due_date_on_every_page_without_a_write(self):
        pages = {
            'list': (reverse('banking:card_invoices', args=[self.card.pk]), None),
            'detail': (reverse('banking:invoice_detail', args=[self.automatic.pk]), None),
            'bank detail': (reverse('banking:detail', args=[self.bank.pk]), None),
        }
        for moment, expected in ((NOW, 'Scheduled'), (at(DUE - timedelta(days=1)), 'Scheduled'),
                                 (at(DUE), 'Paid'), (at(DUE + timedelta(days=3)), 'Paid')):
            with patch('django.utils.timezone.now', return_value=moment):
                for page, (url, data) in pages.items():
                    with self.subTest(moment=moment, page=page):
                        response, statements, synchronizations = self.get_counting(url, data)
                        self.assertEqual((response.status_code, statements, synchronizations), (200, [], 0))
                        if page == 'detail':
                            shown = response.context['invoice']
                        else:
                            shown = next(item for item in response.context['invoices'] if item.pk == self.automatic.pk)
                        self.assertEqual(shown.status_label, expected)
                        if page == 'bank detail':
                            self.assertContains(response, f'Due 17/11/2026 - {expected}')
                        else:
                            self.assertContains(response, f'<span class="status-badge">{expected}</span>', html=True)
                paid = self.get_counting(reverse('banking:card_invoices', args=[self.card.pk]), {'status': 'PAID'})[0]
                self.assertEqual(list(paid.context['invoices']) == [self.automatic], expected == 'Paid')
                cards = self.get_counting(reverse('banking:invoices'), {'status': 'PAID'})[0]
                self.assertEqual([(card.pk, card.invoice_count) for card in cards.context['cards']],
                                 [(self.card.pk, 1)] if expected == 'Paid' else [])
        self.automatic.refresh_from_db()
        self.assertEqual((self.automatic.status, self.automatic.paid_at), (SCHEDULED, None))

    def test_remaining_amount_and_overdue_follow_the_calculated_status(self):
        invoice = self.fresh(self.automatic)
        self.assertEqual((invoice.remaining_amount, invoice.is_overdue), (Decimal('120.00'), False))
        with patch('django.utils.timezone.now', return_value=at(DUE)):
            self.assertEqual((invoice.current_status, invoice.remaining_amount, invoice.is_overdue),
                             (PAID, Decimal('0.00'), False))
        self.assertEqual(invoice.status, SCHEDULED)

    def test_the_state_amounts_of_an_automatic_invoice_ignore_the_cached_status(self):
        invoice = self.fresh(self.automatic)
        before, due = invoice_state(invoice, DUE - timedelta(days=1)), invoice_state(invoice, DUE)
        self.assertEqual((before.status, before.remaining_amount), (SCHEDULED, Decimal('120.00')))
        self.assertEqual((due.status, due.remaining_amount, due.confirmed_amount, due.overpaid_amount),
                         (PAID, Decimal('0.00'), Decimal('0.00'), Decimal('0.00')))
        # A cache that stores Paid does not settle an earlier date.
        with patch('django.utils.timezone.now', return_value=at(DUE)):
            sync_user_ledger(self.user)
        invoice = self.fresh(self.automatic)
        self.assertEqual(invoice.status, PAID)
        self.assertEqual(invoice_state(invoice, DUE - timedelta(days=1)).remaining_amount, Decimal('120.00'))

    def test_an_attached_state_is_used_only_on_its_date(self):
        invoice = attach_invoice_states([self.fresh(self.automatic)])[0]
        with self.assertNumQueries(0):
            self.assertEqual(invoice.current_status, SCHEDULED)
        with patch('django.utils.timezone.now', return_value=at(DUE)):
            self.assertEqual(invoice.current_status, PAID)

    def test_attach_requires_one_owner(self):
        other = get_user_model().objects.create_user('invoice-state-other')
        foreign = CardInvoice(user=other, card=self.card, reference_month=date(2026, 12, 1), due_date=DUE, amount=1)
        with self.assertRaisesMessage(ValueError, 'one owner'):
            attach_invoice_states([self.fresh(self.automatic), foreign])
        self.assertEqual(attach_invoice_states([]), [])


class ManualInvoiceStateTests(InvoiceStateFixture):
    def test_overdue_without_payment(self):
        invoice = self.fresh(self.manual)
        state = invoice.current_state
        self.assertEqual((state.status, state.is_overdue, state.remaining_amount, state.paid_at),
                         (OVERDUE, True, Decimal('150.00'), None))
        response = self.client.get(reverse('banking:detail', args=[self.bank.pk]))
        self.assertContains(response, 'Due 12/10/2026 - Overdue')
        # The status label already says Overdue, so the badge is not repeated.
        self.assertNotContains(response, '>Overdue</strong>')

    def test_partial_payment_keeps_the_overdue_badge(self):
        self.pay(self.manual, '50.00')
        invoice = self.fresh(self.manual)
        self.assertEqual((invoice.current_status, invoice.is_overdue, invoice.remaining_amount),
                         (PARTIAL, True, Decimal('100.00')))
        response = self.client.get(reverse('banking:detail', args=[self.bank.pk]))
        self.assertContains(response, 'Due 12/10/2026 - Partially paid')
        self.assertContains(response, '<strong class="text-caramel-ink dark:text-caramel-light">Overdue</strong>',
                            html=True)
        detail = self.client.get(reverse('banking:invoice_detail', args=[self.manual.pk]))
        self.assertContains(detail, '<span class="status-badge">Partially paid</span>', html=True)

    def test_full_payment_is_paid_with_paid_at_on_the_payment_date(self):
        self.pay(self.manual, '50.00', date(2026, 11, 2))
        self.pay(self.manual, '100.00', date(2026, 11, 9))
        state = self.fresh(self.manual).current_state
        self.assertEqual((state.status, state.is_overdue, state.remaining_amount, state.confirmed_amount),
                         (PAID, False, Decimal('0.00'), Decimal('150.00')))
        self.assertEqual(state.paid_at, datetime(2026, 11, 9, tzinfo=UTC))
        # On an earlier date, only the first payment counts.
        earlier = invoice_state(self.fresh(self.manual), date(2026, 11, 5))
        self.assertEqual((earlier.status, earlier.paid_at, earlier.confirmed_amount), (PARTIAL, None, Decimal('50.00')))

    def test_a_future_credit_settles_only_from_its_date(self):
        self.credit('30.00', date(2026, 11, 20))
        self.pay(self.manual, '120.00')
        invoice = self.fresh(self.manual)
        self.assertEqual(invoice.amount, Decimal('120.00'))
        # Today the statement is still 150.00: the credit is a forecast.
        self.assertEqual(invoice.current_status, PARTIAL)
        self.assertEqual(invoice_state(invoice, date(2026, 11, 19)).status, PARTIAL)
        self.assertEqual(invoice_state(self.fresh(self.manual), date(2026, 11, 20)).status, PAID)
        with patch('django.utils.timezone.now', return_value=at(date(2026, 11, 20))):
            response = self.client.get(reverse('banking:invoice_detail', args=[self.manual.pk]))
            self.assertEqual(response.context['invoice'].status_label, 'Paid')
        self.assertContains(response, '<span class="status-badge">Paid</span>', html=True)

    def test_a_future_credit_of_the_whole_statement_uses_the_zero_amount_rule_from_its_date(self):
        self.credit('150.00', date(2026, 11, 20))
        invoice = self.fresh(self.manual)
        self.assertEqual(invoice.amount, Decimal('0.00'))
        self.assertEqual(invoice.current_status, OVERDUE)
        # A zero statement without payments is paid.
        later = invoice_state(self.fresh(self.manual), date(2026, 11, 20))
        self.assertEqual((later.status, later.paid_at), (PAID, None))

    def test_future_credit_keys_select_the_credits_after_the_date_on_manual_cards(self):
        self.credit('30.00', date(2026, 11, 20))
        self.credit('10.00', TODAY)
        automatic = self.fresh(self.automatic)
        invoices = list(CardInvoice.objects.filter(user=self.user).select_related('card'))
        with self.assertNumQueries(0):
            self.assertEqual(future_credit_keys(self.user.pk, [automatic], TODAY), frozenset())
        with self.assertNumQueries(1):
            self.assertEqual(future_credit_keys(self.user.pk, invoices, TODAY),
                             {(self.manual_card.pk, date(2026, 10, 1))})
        # A credit dated on the date is evidence, not a forecast.
        self.assertEqual(future_credit_keys(self.user.pk, invoices, date(2026, 11, 20)), frozenset())
        other = get_user_model().objects.create_user('invoice-state-keys-other')
        self.assertEqual(future_credit_keys(other.pk, invoices, TODAY), frozenset())

    def test_pages_show_overdue_before_a_future_credit_of_the_whole_statement(self):
        # The pages use attach_invoice_states, which preloads the keys of the
        # owner's future credits. Before the credit date, the gross statement
        # is unpaid, although the stored amount is 0.00.
        self.credit('150.00', date(2026, 11, 20))
        invoice = self.fresh(self.manual)
        self.assertEqual(invoice.amount, Decimal('0.00'))
        future = {(self.manual_card.pk, date(2026, 10, 1))}
        self.assertEqual(invoice_state(invoice, TODAY, future_credits=future).status, OVERDUE)
        attached = attach_invoice_states([self.fresh(self.manual)])[0]
        self.assertEqual((attached.current_status, attached.is_overdue), (OVERDUE, True))
        list_url = reverse('banking:card_invoices', args=[self.manual_card.pk])
        pages = {
            'list': self.client.get(list_url),
            'overdue filter': self.client.get(list_url, {'status': 'OVERDUE'}),
            'detail': self.client.get(reverse('banking:invoice_detail', args=[self.manual.pk])),
            'bank detail': self.client.get(reverse('banking:detail', args=[self.bank.pk])),
        }
        for page, response in pages.items():
            with self.subTest(page=page):
                if page == 'detail':
                    shown = [response.context['invoice']]
                else:
                    shown = [item for item in response.context['invoices'] if item.pk == self.manual.pk]
                self.assertEqual([item.status_label for item in shown], ['Overdue'])
        self.assertContains(pages['detail'], '<span class="status-badge">Overdue</span>', html=True)
        self.assertContains(pages['bank detail'], 'Due 12/10/2026 - Overdue')
        self.assertEqual(self.client.get(list_url, {'status': 'PAID'}).context['paginator'].count, 0)
        overview = self.client.get(reverse('banking:invoices'), {'status': 'OVERDUE'})
        self.assertEqual([(card.pk, card.invoice_count) for card in overview.context['cards']],
                         [(self.manual_card.pk, 1)])

    def test_calculated_state_equals_the_cache_after_a_synchronization_of_the_same_day(self):
        self.pay(self.manual, '50.00')
        for moment in (NOW, at(DUE), at(date(2026, 12, 20))):
            with self.subTest(moment=moment), patch('django.utils.timezone.now', return_value=moment):
                sync_user_ledger(self.user)
                invoices = attach_invoice_states(CardInvoice.objects.filter(user=self.user).select_related('card'))
                self.assertEqual([(item.current_status, item.current_state.paid_at) for item in invoices],
                                 [(item.status, item.paid_at) for item in invoices])


class InvoiceListStateTests(InvoiceStateFixture):
    def test_status_filter_paginates_the_matching_invoices_and_counts_them_by_card(self):
        for number in range(33):
            year, month = 2023 + number // 12, 1 + number % 12
            # Automatic invoices due before today: Paid, although they store Scheduled.
            CardInvoice.objects.create(user=self.user, card=self.card, reference_month=date(year, month, 1),
                                       due_date=date(year, month, 17), amount=Decimal(number + 1))
        url = reverse('banking:card_invoices', args=[self.card.pk])
        first = self.client.get(url, {'status': 'PAID'})
        self.assertEqual((first.context['paginator'].count, len(first.context['invoices'])), (33, 30))
        second = self.client.get(url, {'status': 'PAID', 'page': '2'})
        self.assertEqual(len(second.context['invoices']), 3)
        self.assertTrue(all(invoice.current_status == PAID for invoice in second.context['invoices']))
        self.assertEqual(self.client.get(url, {'status': 'SCHEDULED'}).context['paginator'].count, 1)
        overview = self.client.get(reverse('banking:invoices'), {'status': 'PAID'})
        self.assertEqual([(card.pk, card.invoice_count) for card in overview.context['cards']], [(self.card.pk, 33)])
        overdue = self.client.get(reverse('banking:invoices'), {'status': 'OVERDUE'})
        self.assertEqual([(card.pk, card.invoice_count) for card in overdue.context['cards']],
                         [(self.manual_card.pk, 1)])

    def query_counts(self):
        counts = []
        for data in ({}, {'status': 'OVERDUE'}):
            with CaptureQueriesContext(connection) as queries:
                self.assertEqual(self.client.get(reverse('banking:card_invoices', args=[self.manual_card.pk]),
                                                 data).status_code, 200)
            counts.append(len(queries))
        for url, data in ((reverse('banking:detail', args=[self.bank.pk]), {}),
                          (reverse('banking:invoices'), {'status': 'PARTIAL'})):
            with CaptureQueriesContext(connection) as queries:
                self.assertEqual(self.client.get(url, data).status_code, 200)
            counts.append(len(queries))
        return counts

    def add_manual_invoices(self, count, start):
        for number in range(start, start + count):
            year, month = 2024 + number // 12, 1 + number % 12
            invoice = CardInvoice.objects.create(user=self.user, card=self.manual_card,
                                                 reference_month=date(year, month, 1),
                                                 due_date=date(year, month, 12), amount=Decimal('10.00'),
                                                 manual_settlement=True)
            InvoicePayment.objects.create(user=self.user, invoice=invoice, account=self.account,
                                          amount=Decimal('4.00'), date=date(year, month, 12))

    def test_query_count_does_not_grow_with_the_number_of_invoices(self):
        self.add_manual_invoices(4, 0)
        five = self.query_counts()
        self.add_manual_invoices(15, 4)
        self.assertEqual(CardInvoice.objects.filter(card=self.manual_card).count(), 20)
        self.assertEqual(self.query_counts(), five)


class InvoiceAdminStateTests(InvoiceStateFixture):
    def setUp(self):
        self.admin_user = get_user_model().objects.create_superuser('invoice-state-admin', 'admin@example.test', 'x')
        self.client.force_login(self.admin_user)

    def test_changelist_and_change_view_show_the_calculated_status(self):
        with patch('django.utils.timezone.now', return_value=at(DUE)):
            changelist = self.client.get(reverse('admin:banking_cardinvoice_changelist'))
            change = self.client.get(reverse('admin:banking_cardinvoice_change', args=[self.automatic.pk]))
        self.assertEqual(changelist.status_code, 200)
        self.assertContains(changelist, '<td class="field-current_status_label">Paid</td>', html=True)
        self.assertContains(changelist, '<td class="field-current_status_label">Overdue</td>', html=True)
        self.assertNotContains(changelist, 'status__exact')
        # The change view shows the calculated status, not the cached columns.
        self.assertContains(change, 'field-current_status_label')
        self.assertContains(change, 'Paid')
        self.assertNotRegex(change.content.decode(), r'field-(status|paid_at)\b')

    def test_changelist_reads_a_future_credit_of_the_whole_statement(self):
        self.credit('150.00', date(2026, 11, 20))
        changelist = self.client.get(reverse('admin:banking_cardinvoice_changelist'))
        self.assertContains(changelist, '<td class="field-current_status_label">Overdue</td>', html=True)
        self.assertNotContains(changelist, '<td class="field-current_status_label">Paid</td>', html=True)
