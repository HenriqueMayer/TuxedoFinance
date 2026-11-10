# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Accounts visible in the bank list, with a balance check in one step."""
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from banking.models import BalanceCheckpoint, Bank, BankAccount, BankMovement
from core import clock


class AccountOverviewTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user('overview')
        self.client.force_login(self.user)
        self.bank = Bank.objects.create(user=self.user, name='Main bank')
        self.account = BankAccount.objects.create(user=self.user, bank=self.bank, name='Checking', currency='BRL',
                                                  opening_balance=Decimal('250.00'), opening_date=clock.today())
        self.create_url = reverse('banking:checkpoint_create', args=[self.account.pk])

    def test_the_list_shows_the_account_without_opening_the_bank(self):
        response = self.client.get(reverse('banking:list'))
        self.assertContains(response, 'Checking')
        self.assertContains(response, 'data-bank-account')
        self.assertContains(response, f'action="{self.create_url}"')
        self.assertContains(response, f'value="{clock.today().isoformat()}"')
        self.assertContains(response, 'name="statement_balance"')

    def test_one_field_records_the_check_without_adjusting_the_ledger(self):
        before = BankMovement.objects.filter(user=self.user).count()
        response = self.client.post(self.create_url, {'date': clock.today().isoformat(), 'statement_balance': '300.00'}, follow=True)
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'banking/reconciliation.html')
        checkpoint = BalanceCheckpoint.objects.get(account=self.account)
        self.assertEqual(checkpoint.statement_balance, Decimal('300.00'))
        self.assertIsNone(checkpoint.adjustment_id)
        self.assertContains(response, reverse('banking:checkpoint_adjustment', args=[checkpoint.pk]))
        self.assertEqual(BankMovement.objects.filter(user=self.user).count(), before)

    def test_an_invalid_value_opens_the_full_form_with_the_error(self):
        response = self.client.post(self.create_url, {'date': clock.today().isoformat(), 'statement_balance': ''})
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'banking/form.html')
        self.assertFalse(BalanceCheckpoint.objects.exists())
