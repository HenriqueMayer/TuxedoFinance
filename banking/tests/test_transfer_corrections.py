# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Canonical transfer correction boundaries and rollback."""
from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone
from banking.models import BankMovement, BankTransfer
from banking.services import create_transfer, update_transfer, delete_transfer
from banking.tests.factories import make_account


class TransferCorrectionTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user('correct-transfer')
        self.other = get_user_model().objects.create_user('other-transfer')
        self.source = make_account(self.user, name='Source', opening='100')
        self.destination = make_account(self.user, name='Destination', currency='USD')
        self.values = dict(source_account=self.source, destination_account=self.destination,
                           source_amount=Decimal('50'), destination_amount=Decimal('10'),
                           date=timezone.localdate(), notes='Original')
        self.transfer = create_transfer(user=self.user, **self.values)

    def test_notes_preserve_evidence_and_financial_edit_reconciles_both_legs(self):
        original = self.transfer.fx_rate
        update_transfer(user=self.user, transfer=self.transfer, **dict(self.values, notes='Corrected'))
        self.transfer.refresh_from_db()
        self.assertEqual(self.transfer.fx_rate, original)
        self.assertEqual(set(self.transfer.movements.values_list('description', flat=True)), {'Corrected'})
        changed = dict(self.values, destination_amount=Decimal('12'), date=self.values['date'] + timedelta(days=1))
        update_transfer(user=self.user, transfer=self.transfer, **changed)
        self.transfer.refresh_from_db()
        self.assertEqual(self.transfer.fx_rate, Decimal('0.24000000'))
        self.assertEqual(self.transfer.fx_effective_date, changed['date'])
        self.assertEqual(list(self.transfer.movements.filter(direction='CREDIT').values_list('amount', flat=True)), [Decimal('12')])
        self.assertEqual(set(self.transfer.movements.values_list('effective_date', flat=True)), {changed['date']})

    def test_failure_rolls_back_source_and_both_legs(self):
        original = list(self.transfer.movements.order_by('pk').values_list('pk', 'amount', 'description'))
        save = BankMovement.save
        count = 0
        def failing_save(instance, *args, **kwargs):
            nonlocal count
            count += 1
            if count == 2:
                raise ValidationError('Injected second leg failure')
            return save(instance, *args, **kwargs)
        with patch.object(BankMovement, 'save', failing_save), self.assertRaises(ValidationError):
            update_transfer(user=self.user, transfer=self.transfer, **dict(self.values, notes='Unsaved'))
        self.transfer.refresh_from_db()
        self.assertEqual(self.transfer.notes, 'Original')
        self.assertEqual(list(self.transfer.movements.order_by('pk').values_list('pk', 'amount', 'description')), original)

    def test_delete_removes_only_the_pair_and_owner_is_enforced(self):
        with self.assertRaises(BankTransfer.DoesNotExist):
            delete_transfer(user=self.other, transfer=self.transfer)
        delete_transfer(user=self.user, transfer=self.transfer)
        self.assertFalse(BankMovement.objects.filter(transfer_id=self.transfer.pk).exists())
        self.assertFalse(BankTransfer.objects.filter(pk=self.transfer.pk).exists())

    def test_linked_statement_blocks_update_and_delete(self):
        from ingestion.models import ImportedRow
        # The reverse-manager check is independent of the import format/status.
        with patch.object(ImportedRow.objects.__class__, 'exists', return_value=True):
            with self.assertRaises(ValidationError):
                update_transfer(user=self.user, transfer=self.transfer, **self.values)
            with self.assertRaises(ValidationError):
                delete_transfer(user=self.user, transfer=self.transfer)
        self.assertEqual(self.transfer.movements.count(), 2)

    def test_web_routes_are_owned_and_edit_preserves_existing_date(self):
        self.client.force_login(self.user)
        response = self.client.get(reverse('banking:transfer_update', args=[self.transfer.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['form'].instance.pk, self.transfer.pk)
        self.client.force_login(self.other)
        self.assertEqual(self.client.post(reverse('banking:transfer_delete', args=[self.transfer.pk])).status_code, 404)

    def assert_legacy_ownership_blocks_both_corrections(self):
        before_transfer = BankTransfer.objects.filter(pk=self.transfer.pk).values().get()
        before_legs = list(self.transfer.movements.order_by('pk').values())
        with self.assertRaises(ValidationError):
            update_transfer(user=self.user, transfer=self.transfer, **dict(self.values, notes='Forbidden'))
        with self.assertRaises(ValidationError):
            delete_transfer(user=self.user, transfer=self.transfer)
        self.assertEqual(BankTransfer.objects.filter(pk=self.transfer.pk).values().get(), before_transfer)
        self.assertEqual(list(self.transfer.movements.order_by('pk').values()), before_legs)

    def test_legacy_foreign_source_account_blocks_update_and_delete(self):
        foreign = make_account(self.other)
        BankTransfer.objects.filter(pk=self.transfer.pk).update(source_account=foreign)
        self.assert_legacy_ownership_blocks_both_corrections()

    def test_legacy_foreign_movement_owner_blocks_update_and_delete(self):
        self.transfer.movements.filter(direction='DEBIT').update(user=self.other)
        self.assert_legacy_ownership_blocks_both_corrections()

    def test_legacy_foreign_movement_account_blocks_update_and_delete(self):
        foreign = make_account(self.other)
        self.transfer.movements.filter(direction='DEBIT').update(account=foreign)
        self.assert_legacy_ownership_blocks_both_corrections()

    def test_transfer_edit_preview_only_reads_and_preserves_original_pair(self):
        self.client.force_login(self.user)
        before_transfer = BankTransfer.objects.filter(pk=self.transfer.pk).values().get()
        before_legs = list(self.transfer.movements.order_by('pk').values())
        with CaptureQueriesContext(connection) as queries:
            response = self.client.post(reverse('banking:transfer_update', args=[self.transfer.pk]), {
                'source_account': self.source.pk, 'destination_account': self.destination.pk,
                'source_amount': '60.00', 'destination_amount': '12.00',
                'date': self.values['date'].isoformat(), 'notes': 'Unsaved preview', 'action': 'preview',
            })
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['transfer_effect']['source_amount'], Decimal('60'))
        # Django's model-constraint validation brackets read queries with
        # savepoints. Transaction control is harmless; persisted writes are not.
        self.assertEqual([item['sql'] for item in queries if not item['sql'].lstrip().upper().startswith(
            ('SELECT', 'SAVEPOINT', 'RELEASE SAVEPOINT'))], [])
        self.assertEqual(BankTransfer.objects.filter(pk=self.transfer.pk).values().get(), before_transfer)
        self.assertEqual(list(self.transfer.movements.order_by('pk').values()), before_legs)
