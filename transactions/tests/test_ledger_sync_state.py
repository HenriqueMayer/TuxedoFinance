# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Page loads synchronize the ledger at most once each financial day (R3 step A).

``transactions.services.ensure_ledger_current`` reads ``LedgerSyncState`` and
synchronizes only a stale ledger. The receivers of ``transactions.ledger_state``
mark the ledger stale when a ledger input changes through the ORM; the
``reconcile_ledger`` command repairs changes that send no signal. The clock is
fixed: ``NOW`` is 12:00 in the default financial time zone (America/Sao_Paulo).
"""
from datetime import date, datetime, timedelta, timezone as dt_timezone
from decimal import Decimal
from io import StringIO
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.management import CommandError, call_command
from django.db import connection, transaction
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import translation

from accounts.models import UserPreference
from banking.credits import save_invoice_credit
from banking.models import (
    Bank, BankAccount, BankMovement, CardInvoice, CardInvoiceCredit, CreditCard, DebitCard, InvoicePayment,
    LoyaltyEntry, LoyaltyProgram, RewardRedemption,
)
from banking.services import create_reward_redemption
from banking.settlements import save_invoice_payment
from categories.models import Category
from core import clock
from sandbox.cash_flow import capture_snapshot
from transactions import ledger_state
from transactions.management.commands.reconcile_ledger import error_code
from transactions.models import LedgerSyncState, Transaction
from transactions.projection import projection_horizon
from transactions.services import (
    LEDGER_RULES_VERSION, _sync_user_ledger, ensure_ledger_current, mark_ledger_stale, sync_user_ledger,
)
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


class DailySynchronizationTests(LedgerSyncStateFixture):
    def ensure_routes(self):
        return [
            reverse('dashboard:index'),
            reverse('analytics:index'),
            reverse('dashboard:wealth'),
            reverse('banking:list'),
            reverse('banking:detail', args=[self.bank.pk]),
            reverse('banking:invoices'),
            reverse('banking:card_invoices', args=[self.card.pk]),
            reverse('banking:invoice_detail', args=[self.invoice.pk]),
            reverse('planning:budgets'),
        ]

    def test_fixture_state_is_current(self):
        self.assertEqual(self.state(), (TODAY, projection_horizon(TODAY)))

    @override_settings(REVIEWED_FEATURES=frozenset({'wealth'}))
    def test_current_ledger_issues_no_write_on_get(self):
        for url in self.ensure_routes():
            with self.subTest(url=url):
                response, statements, synchronizations = self.get_counting(url)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(statements, [])
                self.assertEqual(synchronizations, 0)

    def test_current_ledger_check_is_one_select(self):
        with CaptureQueriesContext(connection) as queries:
            self.assertFalse(ensure_ledger_current(self.user))
        self.assertEqual(len(queries), 1)
        self.assertIn(f'FROM {STATE_TABLE}', queries[0]['sql'])

    def test_head_uses_the_daily_check_and_other_methods_synchronize(self):
        url = reverse('planning:budgets')
        response, statements, synchronizations = self.get_counting(url, method='head')
        self.assertEqual((response.status_code, statements, synchronizations), (200, [], 0))
        with patch('planning.views.sync_user_ledger', wraps=sync_user_ledger) as synchronization:
            self.assertEqual(self.client.post(url).status_code, 200)
        self.assertEqual(synchronization.call_count, 1)
        # The POST of a payment form keeps the full synchronization too.
        with patch('banking.views.invoices.sync_user_ledger', wraps=sync_user_ledger) as synchronization:
            self.client.post(reverse('banking:invoice_detail', args=[self.invoice.pk]), {})
        self.assertEqual(synchronization.call_count, 1)

    def test_later_day_synchronizes_once(self):
        later = NOW + timedelta(days=1)
        url = reverse('dashboard:index')
        with patch('django.utils.timezone.now', return_value=later):
            _response, first, first_count = self.get_counting(url)
            _response, second, second_count = self.get_counting(url)
        self.assertEqual(first_count, 1)
        self.assertTrue(any(STATE_TABLE in sql for sql in first), first)
        self.assertEqual((second, second_count), ([], 0))
        self.assertEqual(self.state(), (TODAY + timedelta(days=1), projection_horizon(TODAY + timedelta(days=1))))

    def test_sync_as_of_another_date_leaves_the_ledger_stale(self):
        earlier = TODAY - timedelta(days=30)
        sync_user_ledger(self.user, through_date=earlier)
        self.assertEqual(self.state(), (None, projection_horizon(earlier)))
        self.assertTrue(ensure_ledger_current(self.user))
        self.assertEqual(self.state(), (TODAY, projection_horizon(TODAY)))

    def test_short_horizon_synchronizes(self):
        sync_user_ledger(self.user, projection_months=0)
        self.assertEqual(self.state(), (TODAY, TODAY))
        self.assertTrue(ensure_ledger_current(self.user))
        self.assertEqual(self.state(), (TODAY, projection_horizon(TODAY)))
        self.assertFalse(ensure_ledger_current(self.user))

    def test_missing_state_synchronizes_and_unchanged_sync_writes_nothing(self):
        LedgerSyncState.objects.filter(user=self.user).delete()
        mark_ledger_stale(self.user.pk)  # No row: no error and no row.
        self.assertIsNone(self.state())
        self.assertTrue(ensure_ledger_current(self.user))
        self.assertEqual(self.state(), (TODAY, projection_horizon(TODAY)))
        with CaptureQueriesContext(connection) as queries:
            sync_user_ledger(self.user)
        self.assertEqual(writes(queries), [])

    def test_older_rules_version_synchronizes_once(self):
        # A release that derives other rows from unchanged inputs increases
        # LEDGER_RULES_VERSION; a state of the earlier rules is not current.
        LedgerSyncState.objects.filter(user=self.user).update(rules_version=LEDGER_RULES_VERSION - 1)
        response, statements, synchronizations = self.get_counting(reverse('dashboard:index'))
        self.assertEqual((response.status_code, synchronizations), (200, 1))
        self.assertTrue(any(STATE_TABLE in sql for sql in statements), statements)
        self.assertEqual(LedgerSyncState.objects.get(user=self.user).rules_version, LEDGER_RULES_VERSION)
        self.assertEqual(self.get_counting(reverse('dashboard:index'))[1:], ([], 0))

    def test_user_deletion_removes_the_state(self):
        # Financial rows protect their owner from deletion, so this user has
        # only the state row of its first page load.
        owner = get_user_model().objects.create_user('ledger-state-deleted')
        self.assertTrue(ensure_ledger_current(owner))
        self.assertEqual(self.state(owner), (TODAY, projection_horizon(TODAY)))
        owner.delete()
        self.assertEqual(list(LedgerSyncState.objects.values_list('user_id', flat=True)), [self.user.pk])


class LedgerInputInvalidationTests(LedgerSyncStateFixture):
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
        }

    def test_changes_cover_every_watched_model(self):
        self.assertEqual({model for model, _change in self.changes().values()}, set(ledger_state.WATCHED_MODELS))

    def test_orm_change_of_each_watched_model_makes_the_next_get_synchronize(self):
        url = reverse('banking:list')
        for label, (_model, change) in self.changes().items():
            with self.subTest(change=label), transaction.atomic():
                change()
                self.assertEqual(self.state(), (None, projection_horizon(TODAY)))
                response, _statements, synchronizations = self.get_counting(url)
                self.assertEqual((response.status_code, synchronizations), (200, 1))
                self.assertEqual(self.state(), (TODAY, projection_horizon(TODAY)))
                _response, statements, synchronizations = self.get_counting(url)
                self.assertEqual((statements, synchronizations), ([], 0))
                transaction.set_rollback(True)

    def test_rolled_back_change_keeps_the_ledger_current(self):
        with transaction.atomic():
            self.purchase.save()
            transaction.set_rollback(True)
        self.assertEqual(self.state(), (TODAY, projection_horizon(TODAY)))

    def test_derived_rows_written_by_synchronization_do_not_mark(self):
        BankMovement.objects.filter(source_key=f'invoice:{self.invoice.pk}').update(amount=Decimal('1.00'))
        movement = BankMovement.objects.get(source_key=f'invoice:{self.invoice.pk}')
        movement.save()
        self.invoice.save()
        self.assertEqual(self.state(), (TODAY, projection_horizon(TODAY)))


class LanguageIndependentLabelTests(LedgerSyncStateFixture):
    def automatic_movement(self):
        return BankMovement.objects.select_related('invoice__card').get(source_key=f'invoice:{self.invoice.pk}')

    def test_automatic_invoice_movement_is_stored_without_description(self):
        self.assertEqual(self.automatic_movement().description, '')

    def test_language_change_issues_no_write(self):
        with translation.override('pt-br'):
            sync_user_ledger(self.user)
        with translation.override('en'), CaptureQueriesContext(connection) as queries:
            sync_user_ledger(self.user)
        self.assertEqual(writes(queries), [])

    def test_first_sync_after_upgrade_empties_a_stored_label_once(self):
        # Before 2.0.0, synchronization stored the label in the active language.
        BankMovement.objects.filter(source_key=f'invoice:{self.invoice.pk}').update(
            description='Fatura de Automatic card de 2026-10')
        with CaptureQueriesContext(connection) as queries:
            sync_user_ledger(self.user)
        self.assertEqual(len([sql for sql in writes(queries) if '"banking_bankmovement"' in sql]), 1)
        self.assertEqual(self.automatic_movement().description, '')
        with CaptureQueriesContext(connection) as queries:
            sync_user_ledger(self.user)
        self.assertEqual(writes(queries), [])

    def test_label_is_translated_on_display(self):
        movement = self.automatic_movement()
        with translation.override('en'):
            self.assertEqual(movement.label, 'Automatic card invoice 2026-10')
        with translation.override('pt-br'):
            self.assertEqual(movement.label, 'Fatura de Automatic card de 2026-10')
        self.addCleanup(translation.activate, translation.get_language())
        url = reverse('banking:detail', args=[self.bank.pk])
        self.assertContains(self.client.get(url), 'Automatic card invoice 2026-10')
        self.client.cookies[settings.LANGUAGE_COOKIE_NAME] = 'pt-br'
        self.assertContains(self.client.get(url), 'Fatura de Automatic card de 2026-10')

    def test_cash_capture_labels_the_automatic_settlement_like_the_bank_page(self):
        # The projection plan has no label for this event; the capture adds it.
        key = f'card:{self.card.pk}:invoice:2026-11'
        for language, expected in (('en', 'Automatic card invoice 2026-11'),
                                   ('pt-br', 'Fatura de Automatic card de 2026-11')):
            with self.subTest(language=language), translation.override(language):
                events = {event['source_key']: event for event in capture_snapshot(self.user, TODAY)['events']}
                self.assertEqual(events[key]['label'], expected)

    def test_other_movements_show_their_stored_description(self):
        payment_movement = self.payment.movement
        self.assertEqual(payment_movement.label, payment_movement.description)
        self.assertTrue(payment_movement.label)

    def test_bank_page_labels_add_no_query_for_each_movement(self):
        response = self.client.get(reverse('banking:detail', args=[self.bank.pk]))
        movements = list(response.context['movements'])
        self.assertGreaterEqual(sum(1 for item in movements if item.invoice_id), 2)
        with self.assertNumQueries(0):
            labels = [item.label for item in movements]
        self.assertIn('Automatic card invoice 2026-10', labels)


class ReconcileLedgerCommandTests(LedgerSyncStateFixture):
    def run_command(self, *args):
        out, err = StringIO(), StringIO()
        call_command('reconcile_ledger', *args, stdout=out, stderr=err)
        return out.getvalue(), err.getvalue()

    def assert_no_financial_data(self, output):
        for text in ('Groceries', 'Laptop', '80.00', '93.00', '17.23', 'Checking', 'Automatic card', 'Excessive'):
            self.assertNotIn(text, output)

    def movement_amount(self):
        return BankMovement.objects.get(source_key=f'transaction:{self.purchase.pk}:2026-10').amount

    def test_repairs_a_queryset_update_and_prints_no_financial_data(self):
        Transaction.objects.filter(pk=self.purchase.pk).update(amount=Decimal('93.00'))
        # A queryset update sends no signal: the ledger stays current.
        _response, _statements, synchronizations = self.get_counting(reverse('banking:list'))
        self.assertEqual(synchronizations, 0)
        self.assertEqual(self.movement_amount(), Decimal('80.00'))
        out, err = self.run_command()
        self.assertEqual(self.movement_amount(), Decimal('93.00'))
        self.assertEqual(out.strip(), 'Ledger synchronized for 1 of 1 users.')
        self.assertEqual(err, '')
        self.assert_no_financial_data(out + err)

    def test_reports_a_failing_user_and_continues(self):
        failing = get_user_model().objects.create_user('ledger-state-failing')
        bank = Bank.objects.create(user=failing, name='Failing bank')
        account = BankAccount.objects.create(user=failing, bank=bank, name='Failing account', currency='BRL')
        category = Category.objects.create(user=failing, name='Failing expenses')
        # The ORM path of a legacy import: this fixed source exceeds the
        # occurrence limit, so its synchronization fails.
        Transaction(user=failing, title='Excessive legacy schedule', amount=Decimal('17.23'),
                    transaction_type='EXPENSE', category=category, payment_channel='ACCOUNT',
                    bank_account=account, date=date.min, is_fixed=True).save()
        later = get_user_model().objects.create_user('ledger-state-later')
        Transaction.objects.filter(pk=self.purchase.pk).update(amount=Decimal('93.00'))
        out, err = StringIO(), StringIO()
        with self.assertRaisesMessage(CommandError, 'Ledger synchronization failed for 1 of 3 users.'):
            call_command('reconcile_ledger', stdout=out, stderr=err)
        self.assertEqual(err.getvalue().strip(),
                         'Ledger synchronization failed for user ledger-state-failing: projection_limit')
        self.assertEqual(out.getvalue().strip(), 'Ledger synchronized for 2 of 3 users.')
        self.assertEqual(self.movement_amount(), Decimal('93.00'))
        self.assertEqual(self.state(later), (TODAY, projection_horizon(TODAY)))
        self.assertIsNone(self.state(failing))
        self.assert_no_financial_data(out.getvalue() + err.getvalue())

    def test_error_codes_never_include_messages(self):
        for error, code in (
            (ValidationError('Groceries 80.00', code='projection_limit'), 'projection_limit'),
            (ValidationError({'date': [ValidationError('Groceries 80.00', code='opening_date')]}), 'opening_date'),
            (ValidationError(['Groceries 80.00']), 'invalid'),
            (RuntimeError('Groceries 80.00'), 'RuntimeError'),
        ):
            with self.subTest(code=code):
                self.assertEqual(error_code(error), code)

    def test_selected_users_only(self):
        other = get_user_model().objects.create_user('ledger-state-other')
        out, _err = self.run_command('--user', 'ledger-state-other')
        self.assertEqual(out.strip(), 'Ledger synchronized for 1 of 1 users.')
        self.assertEqual(self.state(other), (TODAY, projection_horizon(TODAY)))
        with self.assertRaisesMessage(CommandError, 'Unknown users: missing-user. No ledger was synchronized.'):
            self.run_command('--user', 'ledger-state-other', '--user', 'missing-user')
