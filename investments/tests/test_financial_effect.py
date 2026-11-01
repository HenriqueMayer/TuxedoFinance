"""Native effect previews keep position and cash persistence deliberate."""
from unittest.mock import patch

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from banking.models import BankMovement, LoyaltyEntry
from investments.models import Investment
from investments.tests.fixtures import InvestmentFixtureMixin


class FinancialEffectTests(InvestmentFixtureMixin, TestCase):
    def setUp(self):
        self.client.force_login(self.user)
        self.payload = {
            'product': self.product.pk, 'asset': self.asset.pk, 'kind': 'DEPOSIT',
            'quantity': '2', 'unit_price': '40', 'fees': '2',
            'funding_source': 'ACCOUNT', 'source_account': self.account.pk,
            'cash_amount': '82', 'date': timezone.localdate().isoformat(),
        }

    @patch('investments.views.operations.sync_investment_ledger')
    @patch('investments.views.operations.refresh_fx_snapshot')
    def test_preview_is_validated_without_operation_ledger_or_fx_writes(self, fx, sync):
        loyalty_count = LoyaltyEntry.objects.count()
        response = self.client.post(reverse('investments:create'), {
            **self.payload, 'review_effect': '1',
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'data-unsaved-preview')
        self.assertContains(response, '82,00')
        self.assertContains(response, 'Fees do not change the shown bank amount.')
        self.assertFalse(Investment.objects.exists())
        self.assertFalse(BankMovement.objects.exists())
        self.assertEqual(LoyaltyEntry.objects.count(), loyalty_count)
        fx.assert_not_called()
        sync.assert_not_called()

    def test_invalid_preview_keeps_field_recovery_and_saved_effect_is_read_only(self):
        response = self.client.post(reverse('investments:create'), {
            **self.payload, 'review_effect': '1', 'quantity': '-1',
        })
        self.assertContains(response, 'data-error-field="quantity"')
        self.assertNotContains(response, 'data-unsaved-preview')
        self.assertFalse(Investment.objects.exists())
        saved = self.client.post(reverse('investments:create'), self.payload)
        self.assertEqual(saved.status_code, 302)
        operation = Investment.objects.get()
        movement = BankMovement.objects.get()
        response = self.client.get(reverse('investments:update', args=[operation.pk]))
        self.assertContains(response, 'investment-financial-effect')
        self.assertContains(response, 'This explanation uses the current saved operation.')
        self.assertNotContains(response, 'data-unsaved-preview')
        self.assertEqual(BankMovement.objects.get().pk, movement.pk)
        self.assertEqual(str(BankMovement.objects.get().amount), '82.00')
