# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The admin cannot bypass canonical financial operations."""
from datetime import date
from decimal import Decimal
from unittest.mock import patch
from django.contrib import admin
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import TestCase, RequestFactory
from django.urls import reverse
from banking.credits import delete_invoice_credit, save_invoice_credit
from banking.models import (BalanceCheckpoint, Bank, BankAccount, BankMovement, BankTransfer, CardInvoice,
                            CardInvoiceCredit, CreditCard, DebitCard, ExchangeRate,
                            LoyaltyEntry, LoyaltyProgram, RewardRedemption)
from banking.tests.factories import make_account
from categories.models import Category
from investments.models import Asset, Investment, InvestmentProduct, PriceObservation
from transactions.models import Transaction


class FinancialAdminBoundaryTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_superuser('finance-admin', 'a@example.test', 'test')
        self.account = make_account(self.user)
        self.client.force_login(self.user)

    def test_financial_models_are_inspection_only_even_for_superuser(self):
        request = RequestFactory().get('/admin/')
        request.user = self.user
        for model in (BalanceCheckpoint, Bank, BankAccount, BankMovement, BankTransfer, CardInvoice, CreditCard, DebitCard,
                      ExchangeRate, LoyaltyEntry, LoyaltyProgram, RewardRedemption, Category,
                      Asset, Investment, InvestmentProduct, PriceObservation, Transaction):
            with self.subTest(model=model.__name__):
                owner = admin.site._registry[model]
                self.assertTrue(owner.has_view_permission(request))
                self.assertFalse(owner.has_add_permission(request))
                self.assertFalse(owner.has_change_permission(request))
                self.assertFalse(owner.has_delete_permission(request))
                self.assertEqual(owner.get_actions(request), {})
                self.assertEqual(self.client.post(reverse(f'admin:{model._meta.app_label}_{model._meta.model_name}_add'), {}).status_code, 403)

    def test_direct_change_delete_and_bulk_posts_cannot_mutate(self):
        meta = self.account._meta
        self.assertEqual(self.client.post(reverse(f'admin:{meta.app_label}_{meta.model_name}_change', args=[self.account.pk]), {'name': 'Bad'}).status_code, 403)
        self.assertEqual(self.client.post(reverse(f'admin:{meta.app_label}_{meta.model_name}_delete', args=[self.account.pk]), {'post':'yes'}).status_code, 403)
        self.client.post(reverse(f'admin:{meta.app_label}_{meta.model_name}_changelist'), {'action':'delete_selected', '_selected_action':[self.account.pk], 'post':'yes'})
        self.account.refresh_from_db()
        self.assertNotEqual(self.account.name, 'Bad')
        self.assertTrue(admin.site.is_registered(get_user_model()))

    def test_credit_owner_is_immutable_on_existing_record(self):
        owner = admin.site._registry[CardInvoiceCredit]
        self.assertIn('user', owner.get_readonly_fields(None, CardInvoiceCredit(pk=1)))
        self.assertNotIn('user', owner.get_readonly_fields(None))


class InvoiceCreditAdminBoundaryTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_superuser('credit-admin', 'credit@example.test', 'test')
        self.other = get_user_model().objects.create_user('credit-other')
        self.account = make_account(self.user)
        self.card = CreditCard.objects.create(user=self.user, account=self.account, name='Card', closing_day=24, due_day=1)
        self.category = Category.objects.create(user=self.user, name='Expense', transaction_type='EXPENSE')
        Transaction.objects.create(user=self.user, title='Purchase', amount=Decimal('100'),
                                   date=date(2026, 10, 1), transaction_type='EXPENSE', category=self.category,
                                   payment_channel='CREDIT_CARD', credit_card=self.card)
        self.clock = patch('django.utils.timezone.localdate', return_value=date(2026, 10, 20))
        self.clock.start()
        self.addCleanup(self.clock.stop)
        self.first = self.credit('10')
        self.second = self.credit('20')
        self.client.force_login(self.user)

    def credit(self, amount):
        return save_invoice_credit(CardInvoiceCredit(user=self.user, card=self.card, category=self.category,
                                   title='Invoice credit', amount=Decimal(amount), date=date(2026, 10, 5),
                                   reference_month=date(2026, 10, 1)), user=self.user)

    def test_crafted_owner_post_cannot_move_existing_credit_to_another_user(self):
        response = self.client.post(reverse('admin:banking_cardinvoicecredit_change', args=[self.first.pk]), {
            'user': self.other.pk, 'card': self.card.pk, 'category': self.category.pk,
            'title': 'Corrected title', 'amount': '10.00', 'date': '2026-10-05',
            'reference_month': '2026-10-01', 'notes': '', '_save': 'Save',
        })
        self.assertEqual(response.status_code, 302)
        self.first.refresh_from_db()
        self.assertEqual(self.first.user_id, self.user.pk)
        self.assertEqual(self.first.title, 'Corrected title')
        self.assertFalse(CardInvoiceCredit.objects.filter(user=self.other).exists())
        self.assertEqual(CardInvoice.objects.get(card=self.card).amount, Decimal('70'))

    def test_bulk_delete_rolls_back_first_reconciled_credit_when_second_fails(self):
        before_credits = list(CardInvoiceCredit.objects.order_by('pk').values())
        before_invoices = list(CardInvoice.objects.order_by('pk').values())
        before_movements = list(BankMovement.objects.order_by('pk').values())
        calls = []

        def delete_then_fail(credit, *, user):
            calls.append(credit.pk)
            if len(calls) == 2:
                self.assertFalse(CardInvoiceCredit.objects.filter(pk=calls[0]).exists())
                self.assertNotEqual(list(CardInvoice.objects.order_by('pk').values()), before_invoices)
                removed_amount = next(row['amount'] for row in before_credits if row['id'] == calls[0])
                self.assertEqual(CardInvoice.objects.get(card=self.card).amount, Decimal('70') + removed_amount)
                raise ValidationError('Injected second credit failure')
            return delete_invoice_credit(credit, user=user)

        with patch('banking.credits.delete_invoice_credit', side_effect=delete_then_fail):
            with self.assertRaisesMessage(ValidationError, 'Injected second credit failure'):
                self.client.post(reverse('admin:banking_cardinvoicecredit_changelist'), {
                    'action': 'delete_selected', '_selected_action': [self.first.pk, self.second.pk],
                    'select_across': '0', 'post': 'yes',
                })
        self.assertEqual(len(calls), 2)
        self.assertEqual(list(CardInvoiceCredit.objects.order_by('pk').values()), before_credits)
        self.assertEqual(list(CardInvoice.objects.order_by('pk').values()), before_invoices)
        self.assertEqual(list(BankMovement.objects.order_by('pk').values()), before_movements)
