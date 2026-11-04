# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Adjustments survive ledger synchronization, count in every reader and are never automatic (R8)."""
from datetime import date, datetime, timedelta, timezone as dt_timezone
from decimal import Decimal
from io import StringIO
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.template.defaultfilters import floatformat
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse

from accounts.models import UserPreference
from banking.models import BalanceCheckpoint, BankMovement, CardInvoice, CreditCard
from banking.reconciliation import delete_checkpoint, difference, record_adjustment, remove_adjustment, save_checkpoint, statuses
from banking.tests.factories import make_account
from categories.models import Category
from ingestion.services import confirm_batch, decision_digest, map_csv_batch, save_review, stage_statement
from ingestion.tests.samples import MAPPING
from queries.reader import FinanceReader
from sandbox.cash_flow import capture_snapshot
from transactions.ledger_state import WATCHED_MODELS, synchronize_outdated_rules
from transactions.models import LedgerSyncState, Transaction
from transactions.services import LEDGER_RULES_VERSION, sync_user_ledger


NOW = datetime(2026, 11, 3, 15, 0, tzinfo=dt_timezone.utc)
TODAY = date(2026, 11, 3)
CHECK_DATE = date(2026, 10, 31)
D = Decimal


class CheckpointLedgerCase(TestCase):
    def setUp(self):
        clock = patch('django.utils.timezone.now', return_value=NOW)
        self.clock = clock.start()
        self.addCleanup(clock.stop)
        self.user = get_user_model().objects.create_user('checkpoint-ledger', password='checkpoint-ledger')
        UserPreference.objects.create(user=self.user, base_currency='BRL', date_format='DMY')
        self.account = make_account(self.user, opening='1000.00')
        self.account.opening_date = date(2026, 10, 1)
        self.account.save()
        self.expense = Category.objects.create(user=self.user, name='Expenses', transaction_type='EXPENSE')
        self.income = Category.objects.create(user=self.user, name='Income', transaction_type='INCOME')
        self.card = CreditCard.objects.create(user=self.user, account=self.account, name='Card',
                                              closing_day=10, due_day=17)
        self.rent = self.source('Rent', '200.00', date(2026, 10, 5))
        self.source('Salary', '3000.00', date(2026, 10, 31), transaction_type='INCOME', category=self.income)
        self.source('Market', '50.00', date(2026, 11, 2))
        self.purchase = self.source('Purchase', '80.00', date(2026, 10, 20), payment_channel='CREDIT_CARD',
                                    bank_account=None, credit_card=self.card)
        sync_user_ledger(self.user)
        self.checkpoint = save_checkpoint(user=self.user, account=self.account, date=CHECK_DATE,
                                          statement_balance=D('3780.00'))
        self.movement = record_adjustment(user=self.user, checkpoint_id=self.checkpoint.pk,
                                          expected_difference=D('-20.00'))

    def source(self, title, amount, on, **values):
        values = {'transaction_type': 'EXPENSE', 'category': self.expense, 'payment_channel': 'ACCOUNT',
                  'bank_account': self.account, **values}
        item = Transaction(user=self.user, title=title, amount=D(amount), date=on, **values)
        item.full_clean()
        item.save()
        return item

    def adjustment_state(self):
        return BankMovement.objects.filter(pk=self.movement.pk).values_list(
            'pk', 'amount', 'direction', 'effective_date', 'updated_at').get()

    def adjustments(self):
        return BankMovement.objects.filter(kind=BankMovement.Kind.ADJUSTMENT).count()


class SynchronizationSurvivalTests(CheckpointLedgerCase):
    def test_adjustment_survives_source_edits_stale_invoice_and_repairs(self):
        before = self.adjustment_state()
        # A later clock gives a re-saved movement a new updated_at.
        self.clock.return_value = NOW + timedelta(hours=1)
        self.rent.amount = D('210.00')
        self.rent.save()
        sync_user_ledger(self.user)
        self.rent.date = date(2026, 10, 6)
        self.rent.save()
        sync_user_ledger(self.user)
        self.rent.delete()
        sync_user_ledger(self.user)
        # Removing the only purchase makes its invoice stale.
        invoice_ids = list(CardInvoice.objects.filter(card=self.card).values_list('pk', flat=True))
        self.assertTrue(invoice_ids)
        self.purchase.delete()
        sync_user_ledger(self.user)
        self.assertFalse(CardInvoice.objects.filter(pk__in=invoice_ids, amount__gt=0).exists())
        call_command('reconcile_ledger', stdout=StringIO())
        LedgerSyncState.objects.filter(user=self.user).update(rules_version=LEDGER_RULES_VERSION - 1)
        synchronize_outdated_rules(sender=None, plan=[], stdout=StringIO())
        self.assertEqual(LedgerSyncState.objects.get(user=self.user).rules_version, LEDGER_RULES_VERSION)
        self.assertEqual(self.adjustment_state(), before)
        self.checkpoint.refresh_from_db()
        self.assertEqual(self.checkpoint.adjustment_id, self.movement.pk)

    def test_checks_are_not_ledger_inputs(self):
        self.assertNotIn(BalanceCheckpoint, WATCHED_MODELS)
        sync_user_ledger(self.user)
        state = LedgerSyncState.objects.get(user=self.user)
        self.assertIsNotNone(state.synced_on)
        other = save_checkpoint(user=self.user, account=self.account, date=date(2026, 10, 10),
                                statement_balance=D('800.00'), note='Not an input')
        remove_adjustment(user=self.user, checkpoint_id=self.checkpoint.pk)
        delete_checkpoint(user=self.user, checkpoint_id=other.pk)
        state.refresh_from_db()
        self.assertIsNotNone(state.synced_on)


class ViewSynchronizationTests(CheckpointLedgerCase):
    """A balance check POST synchronizes the ledger before it calls its service.

    In a TestCase the on-commit synchronization of a Transaction change does
    not run. Thus the derived movement keeps the old amount until a view
    synchronizes. The rent changes from 200.00 to 210.00 in each test.
    """

    def setUp(self):
        super().setUp()
        self.client.force_login(self.user)
        self.early = save_checkpoint(user=self.user, account=self.account, date=date(2026, 10, 10),
                                     statement_balance=D('780.00'))

    def change_rent(self):
        self.rent.amount = D('210.00')
        self.rent.save()

    def test_record_post_compares_with_the_synchronized_difference(self):
        self.change_rent()
        url = reverse('banking:checkpoint_adjustment', args=[self.early.pk])
        response = self.client.post(url, {'expected_difference': '-20.00'})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'name="expected_difference" value="-10.00"')
        self.assertEqual(self.adjustments(), 1)

    def test_save_post_takes_the_baseline_from_the_synchronized_ledger(self):
        self.change_rent()
        response = self.client.post(reverse('banking:checkpoint_create', args=[self.account.pk]), {
            'date': '15/10/2026', 'statement_balance': '780.00', 'note': ''})
        self.assertEqual(response.status_code, 302)
        created = BalanceCheckpoint.objects.get(account=self.account, date=date(2026, 10, 15))
        self.assertEqual(created.checked_difference, D('-10.00'))

    def test_remove_post_takes_the_baseline_from_the_synchronized_ledger(self):
        self.change_rent()
        url = reverse('banking:checkpoint_adjustment_remove', args=[self.checkpoint.pk])
        self.assertEqual(self.client.post(url).status_code, 302)
        self.checkpoint.refresh_from_db()
        self.assertIsNone(self.checkpoint.adjustment_id)
        self.assertEqual(self.checkpoint.checked_difference, D('-10.00'))


class AdjustedCheckChangedLaterTests(CheckpointLedgerCase):
    """An adjusted check whose difference changed later is not adjusted again."""

    def setUp(self):
        super().setUp()
        self.client.force_login(self.user)
        self.rent.amount = D('190.00')
        self.rent.save()
        sync_user_ledger(self.user)
        self.checkpoint.refresh_from_db()

    def test_no_record_action_and_get_confirmation_redirects(self):
        self.assertEqual(difference(self.checkpoint), D('-10.00'))
        row, = statuses(self.account, BalanceCheckpoint.objects.filter(pk=self.checkpoint.pk).select_related('adjustment'))
        self.assertFalse(row.needs_adjustment)
        record = reverse('banking:checkpoint_adjustment', args=[self.checkpoint.pk])
        page = self.client.get(reverse('banking:account_reconciliation', args=[self.account.pk]))
        self.assertNotContains(page, f'href="{record}"')
        self.assertContains(page, reverse('banking:checkpoint_adjustment_remove', args=[self.checkpoint.pk]))
        response = self.client.get(record)
        self.assertEqual(response.status_code, 302)
        self.assertContains(self.client.get(record, follow=True), 'This balance check already has an adjustment.')
        self.assertEqual(self.adjustments(), 1)

    def test_changed_line_signs_both_values(self):
        self.checkpoint.checked_difference = D('5.00')
        self.checkpoint.save(update_fields=['checked_difference'])
        self.rent.amount = D('210.00')
        self.rent.save()
        sync_user_ledger(self.user)
        page = self.client.get(reverse('banking:account_reconciliation', args=[self.account.pk]))
        self.assertContains(page, f'Changed after the check: +{floatformat(D("5.00"), 2)} on ')
        self.assertContains(page, f', now +{floatformat(D("10.00"), 2)}.')
        self.checkpoint.checked_difference = D('-5.00')
        self.checkpoint.save(update_fields=['checked_difference'])
        page = self.client.get(reverse('banking:account_reconciliation', args=[self.account.pk]))
        self.assertContains(page, f'Changed after the check: {floatformat(D("-5.00"), 2)} on ')


class ReaderTests(CheckpointLedgerCase):
    def test_readers_count_the_adjustment(self):
        # Tracked on 11-03: 1,000 - 200 + 3,000 - 50 - 20 (adjustment). The
        # card invoice of 10-20 is due on 11-17.
        reader = FinanceReader(self.user, today=TODAY)
        row, = reader.balances().accounts
        self.assertEqual(row.recorded_native.amount, D('3730.00'))
        projected, = FinanceReader(self.user, today=TODAY).balances(date(2026, 11, 30), projected=True).accounts
        self.assertEqual(projected.recorded_native.amount, D('3650.00'))
        available, = FinanceReader(self.user, today=TODAY).availability().accounts
        self.assertEqual(available.balance.amount, D('3730.00'))
        forecast = FinanceReader(self.user, today=TODAY).forecast(months=1)
        # November opens with the balance at the end of October, after the adjustment.
        self.assertEqual(forecast.months[0].month, date(2026, 11, 1))
        self.assertEqual(forecast.months[0].opening.amount, D('3780.00'))
        remove_adjustment(user=self.user, checkpoint_id=self.checkpoint.pk)
        row, = FinanceReader(self.user, today=TODAY).balances().accounts
        self.assertEqual(row.recorded_native.amount, D('3750.00'))

    def test_cash_plan_capture_shows_an_adjustment_event(self):
        snapshot = capture_snapshot(self.user, date(2026, 10, 30), months=2, account_ids=[self.account.pk])
        event, = [item for item in snapshot['events'] if item['source_key'] == f'movement:{self.movement.pk}']
        self.assertEqual((event['cash_class'], event['label'], event['direction'], event['native_amount']),
                         ('adjustment', 'Balance check adjustment', 'out', '20.00'))

    def test_home_balance_counts_the_adjustment(self):
        self.client.force_login(self.user)
        response = self.client.get(reverse('dashboard:index'))
        self.assertEqual(response.context['current_balance'], D('3730.00'))


class NoAutomaticAdjustmentTests(CheckpointLedgerCase):
    def test_check_writes_sync_sign_in_and_pages_add_no_adjustment(self):
        count = self.adjustments()
        other = save_checkpoint(user=self.user, account=self.account, date=date(2026, 11, 2),
                                statement_balance=D('1.00'))
        save_checkpoint(user=self.user, account=self.account, checkpoint=other, date=date(2026, 11, 1),
                        statement_balance=D('2.00'), note='Edited')
        sync_user_ledger(self.user)
        self.assertTrue(self.client.login(username='checkpoint-ledger', password='checkpoint-ledger'))
        for url in (reverse('banking:detail', args=[self.account.bank_id]),
                    reverse('banking:account_reconciliation', args=[self.account.pk]),
                    reverse('banking:checkpoint_adjustment', args=[other.pk]),
                    reverse('dashboard:index')):
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 200)
        delete_checkpoint(user=self.user, checkpoint_id=other.pk)
        self.assertEqual(self.adjustments(), count)

    def test_statement_import_with_closing_difference_adds_no_adjustment(self):
        count = self.adjustments()
        batch, _created = stage_statement(self.user, self.account.pk,
                                          b'Date,Text,Amount,Id\n2026-11-01,Fee,-3.00,check-fee\n', 'fee.csv', 'CSV')
        map_csv_batch(self.user, batch.pk, MAPPING)
        row = batch.rows.get()
        save_review(self.user, batch.pk, {row.pk: {
            'action': 'CREATE', 'category_id': self.expense.pk, 'matched_movement_id': None, 'invoice_id': None,
            'counterparty_account_id': None, 'counterparty_amount': None}})
        batch.refresh_from_db()
        batch.closing_balance, batch.closing_date = D('9999.00'), date(2026, 11, 1)
        batch.save(update_fields=['closing_balance', 'closing_date'])
        confirm_batch(self.user, batch.pk, decision_digest(batch))
        batch.refresh_from_db()
        self.assertNotEqual(batch.reconciliation_at_confirmation.get('difference'), '0.00')
        self.assertEqual(self.adjustments(), count)
