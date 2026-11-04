# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""BalanceCheckpoint model rules, movement label and account guards (R8)."""
from datetime import date, timedelta
from decimal import Decimal
from unittest.mock import patch

from django.contrib import admin
from django.contrib.auth import get_user_model
from django.core.exceptions import NON_FIELD_ERRORS, ValidationError
from django.db import IntegrityError, transaction
from django.db.models.deletion import ProtectedError
from django.test import RequestFactory, TestCase
from django.utils.translation import override

from banking.forms import BankAccountForm
from banking.models import BalanceCheckpoint, BankMovement
from banking.reconciliation import record_adjustment, save_checkpoint
from banking.services import create_movement
from banking.tests.factories import make_account


TODAY = date(2026, 11, 3)


class CheckpointModelTests(TestCase):
    def setUp(self):
        clock = patch('django.utils.timezone.localdate', return_value=TODAY)
        clock.start()
        self.addCleanup(clock.stop)
        self.user = get_user_model().objects.create_user('checkpoint-model')
        self.account = make_account(self.user, opening='100.00')
        self.account.opening_date = date(2026, 10, 1)
        self.account.save()

    def checkpoint(self, **values):
        values = {'user': self.user, 'account': self.account, 'date': date(2026, 10, 31),
                  'statement_balance': Decimal('90.00'), **values}
        return BalanceCheckpoint(**values)

    def errors(self, checkpoint):
        with self.assertRaises(ValidationError) as caught:
            checkpoint.full_clean()
        return caught.exception.message_dict

    def test_one_check_per_account_and_date(self):
        self.checkpoint().save()
        other_account = make_account(self.user, name='Savings')
        self.checkpoint(account=other_account).save()
        other_user = get_user_model().objects.create_user('checkpoint-model-other')
        foreign = make_account(other_user, bank_name='Other bank')
        self.checkpoint(user=other_user, account=foreign).save()
        self.assertEqual(self.errors(self.checkpoint())['date'],
                         ['This account already has a balance check on this date.'])
        with transaction.atomic(), self.assertRaises(IntegrityError):
            self.checkpoint().save()

    def test_clean_refuses_foreign_account_future_date_and_date_before_opening(self):
        other_user = get_user_model().objects.create_user('checkpoint-model-intruder')
        foreign = make_account(other_user, bank_name='Foreign')
        self.assertEqual(self.errors(self.checkpoint(account=foreign))[NON_FIELD_ERRORS],
                         ['The account must belong to the balance check owner.'])
        self.assertEqual(self.errors(self.checkpoint(date=TODAY + timedelta(days=1)))['date'],
                         ['The check date cannot be after today.'])
        self.assertEqual(self.errors(self.checkpoint(date=date(2026, 9, 30)))['date'],
                         ['The check cannot precede the account opening balance date.'])
        self.checkpoint(date=TODAY, statement_balance=Decimal('-5.00')).full_clean()

    def test_clean_refuses_a_mismatched_adjustment_link(self):
        checkpoint = self.checkpoint()
        checkpoint.save()
        wrong = [
            {'kind': 'EXPENSE', 'source_key': f'checkpoint:{checkpoint.pk}', 'effective_date': checkpoint.date},
            {'kind': 'ADJUSTMENT', 'source_key': 'checkpoint:0', 'effective_date': checkpoint.date},
            {'kind': 'ADJUSTMENT', 'source_key': f'checkpoint:{checkpoint.pk}', 'effective_date': date(2026, 10, 30)},
        ]
        for values in wrong:
            with self.subTest(values=values):
                movement = BankMovement.objects.create(user=self.user, account=self.account, direction='DEBIT',
                                                       amount=Decimal('1.00'), **values)
                checkpoint.adjustment = movement
                self.assertIn('The adjustment movement does not match this balance check.',
                              self.errors(checkpoint)[NON_FIELD_ERRORS])
                checkpoint.adjustment = None
                movement.delete()

    def test_protect_on_account_and_linked_movement(self):
        checkpoint = save_checkpoint(user=self.user, account=self.account, date=date(2026, 10, 31),
                                     statement_balance=Decimal('90.00'))
        movement = record_adjustment(user=self.user, checkpoint_id=checkpoint.pk, expected_difference=Decimal('-10.00'))
        with self.assertRaises(ProtectedError):
            movement.delete()
        with self.assertRaises(ProtectedError):
            self.account.delete()
        empty = make_account(self.user, name='Only checks')
        BalanceCheckpoint.objects.create(user=self.user, account=empty, date=date(2026, 10, 2),
                                         statement_balance=Decimal('0.00'))
        with self.assertRaises(ProtectedError):
            empty.delete()

    def test_adjustment_label_is_fixed_and_translated(self):
        checkpoint = self.checkpoint()
        checkpoint.save()
        movement = create_movement(user=self.user, account=self.account, direction='CREDIT', kind='ADJUSTMENT',
                                   amount=Decimal('1.00'), effective_date=checkpoint.date,
                                   source_key=f'checkpoint:{checkpoint.pk}')
        self.assertEqual(movement.description, '')
        with override('en'):
            self.assertEqual(movement.label, 'Balance check adjustment')
        with override('pt-br'):
            self.assertEqual(movement.label, 'Ajuste de conferência de saldo')
        plain = create_movement(user=self.user, account=self.account, direction='CREDIT', kind='ADJUSTMENT',
                                amount=Decimal('1.00'), effective_date=checkpoint.date, description='Legacy')
        self.assertEqual(plain.label, 'Legacy')

    def test_admin_is_inspection_only(self):
        owner = admin.site._registry[BalanceCheckpoint]
        request = RequestFactory().get('/admin/')
        request.user = get_user_model().objects.create_superuser('checkpoint-admin', 'c@example.test', 'test')
        self.assertTrue(owner.has_view_permission(request))
        self.assertFalse(owner.has_add_permission(request))
        self.assertFalse(owner.has_change_permission(request))
        self.assertFalse(owner.has_delete_permission(request))
        self.assertEqual(owner.list_select_related, ('account__bank',))


class AccountGuardTests(TestCase):
    def setUp(self):
        clock = patch('django.utils.timezone.localdate', return_value=TODAY)
        clock.start()
        self.addCleanup(clock.stop)
        self.user = get_user_model().objects.create_user('checkpoint-account-guard')
        self.account = make_account(self.user, opening='100.00')
        self.account.opening_date = date(2026, 10, 1)
        self.account.save()
        BalanceCheckpoint.objects.create(user=self.user, account=self.account, date=date(2026, 10, 10),
                                         statement_balance=Decimal('100.00'))

    def form(self, **changes):
        data = {'bank': self.account.bank_id, 'name': self.account.name, 'currency': 'BRL',
                'opening_balance': '100.00', 'opening_date': '2026-10-01', 'pix_enabled': 'on',
                'planning_enabled': 'on', 'reserved_amount': '0', **changes}
        return BankAccountForm(data, instance=self.account, user=self.user)

    def test_currency_and_bank_cannot_change_while_checks_exist(self):
        form = self.form(currency='USD')
        self.assertFalse(form.is_valid())
        self.assertEqual(form.errors['currency'], ['Currency cannot change while this account has balance checks.'])
        other_bank = make_account(self.user, bank_name='Other', name='Other').bank
        form = self.form(bank=other_bank.pk)
        self.assertFalse(form.is_valid())
        self.assertEqual(form.errors['bank'], ['The bank cannot change while this account has balance checks.'])

    def test_opening_date_cannot_move_after_the_earliest_check(self):
        form = self.form(opening_date='2026-10-11')
        self.assertFalse(form.is_valid())
        self.assertEqual(form.errors['opening_date'],
                         ['Review balance checks before changing the opening balance date.'])
        self.assertTrue(self.form(opening_date='2026-10-10').is_valid())
