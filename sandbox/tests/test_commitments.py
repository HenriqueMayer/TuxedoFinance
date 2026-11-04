"""Commitment snapshots of ``sandbox.planning`` (the reference of the queries equality tests, D4-26)."""

from decimal import Decimal
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import TestCase
from sandbox.models import ScenarioDraft


D = Decimal


User = get_user_model()


class CommitmentProjectionTests(TestCase):
    def setUp(self):
        from datetime import date
        from banking.models import Bank, BankAccount, CreditCard
        from categories.models import Category
        from transactions.models import Transaction
        self.user = User.objects.create_user('commitments', password='test')
        self.client.force_login(self.user)
        self.bank = Bank.objects.create(user=self.user, name='Bank')
        self.account = BankAccount.objects.create(user=self.user, bank=self.bank, name='Checking', currency='BRL')
        self.card = CreditCard.objects.create(user=self.user, account=self.account, name='Card', closing_day=24, due_day=1)
        self.category = Category.objects.filter(user=self.user).first()
        self.purchase = Transaction.objects.create(user=self.user, title='Three payments', amount=D('100'),
            transaction_type='EXPENSE', category=self.category, payment_channel='CREDIT_CARD',
            credit_card=self.card, installments=3, date=date(2026, 8, 25))

    def test_payment_month_remainders_card_costs_and_no_invoice_duplication_or_writes(self):
        from datetime import date
        from banking.models import CardInvoice, LoyaltyEntry, LoyaltyProgram
        from sandbox.planning import commitment_snapshot
        CardInvoice.objects.create(user=self.user, card=self.card, reference_month=date(2026, 9, 1), due_date=date(2026, 10, 1), amount=999)
        program = LoyaltyProgram.objects.create(user=self.user, name='Miles', unit_name='points')
        LoyaltyEntry.objects.create(user=self.user, program=program, direction='CREDIT', kind='PURCHASE', amount=100,
            cash_amount=50, funding_credit_card=self.card, date=date(2026, 9, 5))
        snapshot = commitment_snapshot(self.user, date(2026, 10, 1))
        installments = [row for row in snapshot['rows'] if row['kind'] == 'installment']
        self.assertEqual([row['amount'] for row in installments], ['33.34', '33.33', '33.33'])
        self.assertEqual([row['payment_date'] for row in installments], ['2026-10-01', '2026-11-01', '2026-12-01'])
        self.assertEqual(len(snapshot['rows']), 4)
        self.assertEqual(sum(D(row['amount']) for row in snapshot['rows']), D('150'))
        self.assertEqual(self.user.bank_movements.count(), 0)
        self.assertEqual(CardInvoice.objects.get().amount, D('999'))

        reference_snapshot = commitment_snapshot(
            self.user, date(2026, 9, 1), month_basis='reference_month',
        )
        from sandbox.planning import snapshot_total
        self.assertEqual(snapshot_total(reference_snapshot, '2026-09'), D('83.34'))
        self.assertEqual(snapshot_total(reference_snapshot, '2026-10'), D('33.33'))
        self.assertEqual(snapshot_total(reference_snapshot, '2026-11'), D('33.33'))
        self.assertEqual(snapshot_total(reference_snapshot, '2026-12'), D('0'))

    def test_reference_month_matches_report_across_card_due_months(self):
        # The removed salary workspace read this forecast (package 4.5); the
        # reference-month total still equals the instrument report.
        from datetime import date
        from dashboard.services import get_instrument_activity
        from sandbox.planning import commitment_snapshot, snapshot_total
        from transactions.models import Transaction
        self.purchase.delete()
        for title, amount, month, card in [
            ('September Black', '3732.71', 9, True),
            ('September Roxinho', '613.84', 9, True),
            ('September Visa', '499.36', 9, True),
            ('September account', '75', 9, False),
            ('October Black', '1275.30', 10, True),
            ('October Roxinho', '613.84', 10, True),
        ]:
            Transaction.objects.create(
                user=self.user, title=title, amount=D(amount), transaction_type='EXPENSE',
                category=self.category, payment_channel='CREDIT_CARD' if card else 'ACCOUNT',
                credit_card=self.card if card else None, bank_account=None if card else self.account,
                date=date(2026, month, 5),
            )
        for month, expected, count in [(9, '4920.91', 4), (10, '1889.14', 2), (11, '0', 0)]:
            with self.subTest(month=month):
                start = date(2026, month, 1)
                snapshot = commitment_snapshot(self.user, start, month_basis='reference_month')
                key = start.strftime('%Y-%m')
                rows = [row for row in snapshot['rows'] if row['reference_month'].startswith(key)]
                self.assertEqual(snapshot_total(snapshot, key), D(expected))
                self.assertEqual(len(rows), count)
                report = get_instrument_activity(self.user, 2026, month)
                self.assertEqual(snapshot_total(snapshot, key), report['expense_total'])
        self.assertFalse(ScenarioDraft.objects.exists())

    def test_missing_fx_marks_the_snapshot_incomplete(self):
        from datetime import date
        from sandbox.planning import commitment_snapshot, snapshot_total
        self.account.currency = 'USD'
        self.account.save()
        snapshot = commitment_snapshot(self.user, date(2026, 10, 1))
        self.assertIsNone(snapshot['rows'][0]['amount'])
        with self.assertRaises(ValidationError):
            snapshot_total(snapshot, '2026-10')
