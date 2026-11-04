# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Cash shortage and transaction checks on the planning fixture.

Package 4.5 removed ``planning.services.local_signals``. These cases come
from its tests and now read the attention items of the Plan area
(``planning.attention``) and the Transactions review list
(``planning.review``). The removed cases and the tests that cover them:

- a historical cutoff of the cash signal: the attention items read only
  today (``FinanceReader.account_paths``), so no earlier cutoff exists;
- the budget explanation: ``planning/tests/test_attention.py``
  (``test_j3_a_limit_over_its_amount``, ``test_a_limit_forecast_over_its_amount``);
- disabled kinds and the ownership of a decision:
  ``test_attention.py`` (``test_disabled_kinds``) and
  ``test_attention_views.py`` (``test_unknown_keys_actions_and_other_owners_are_refused``).
"""
from datetime import timedelta
from decimal import Decimal

from django.urls import reverse

from banking.models import BankMovement, CreditCard
from banking.services import account_balance
from planning.attention import FUTURE_CASH_SHORTAGE, attention_items
from planning.models import SignalDecision, SignalSettings
from planning.review import DUPLICATES, SUBSCRIPTION_INCREASE, review_items
from planning.tests.fixtures import PlanningFixture
from queries.reader import FinanceReader
from transactions.models import Transaction


class SignalTests(PlanningFixture):
    def shortages(self):
        reader = FinanceReader(self.user)
        return [item for item in attention_items(self.user, reader, reader.today.replace(day=1)).items
                if item.kind == FUTURE_CASH_SHORTAGE]

    def review(self, kind):
        return [item for item in review_items(self.user).items if item.kind == kind]

    def test_cash_shortage_includes_a_manual_remainder_without_a_debit(self):
        from banking.models import CardInvoice, InvoicePayment
        from banking.settlements import save_invoice_payment
        from transactions.services import sync_user_ledger
        self.account.opening_balance = Decimal('100')
        self.account.save()
        card = CreditCard.objects.create(user=self.user, account=self.account, name='Manual', closing_day=31,
                                         due_day=31, manual_settlement_from=self.today)
        self.expense(amount=150, payment_channel='CREDIT_CARD', bank_account=None, credit_card=card)
        sync_user_ledger(self.user)
        SignalSettings.objects.create(user=self.user, forecast_days=90)
        invoice = CardInvoice.objects.get(card=card)
        [shortage] = self.shortages()
        self.assertIn('-50.00', shortage.explanation)
        self.assertEqual(account_balance(self.account), 100)
        self.assertFalse(BankMovement.objects.filter(account=self.account).exists())
        save_invoice_payment(InvoicePayment(user=self.user, invoice=invoice, account=self.account, amount=40,
                                            date=self.today))
        [shortage] = self.shortages()
        self.assertIn('-50.00', shortage.explanation)
        self.assertEqual(account_balance(self.account), 60)

    def test_cash_shortage_includes_months_that_wait_for_confirmation(self):
        # R4: the month of today is expected, so synchronization posts no
        # movement; the item still counts it on its cash date.
        from transactions.services import sync_user_ledger
        self.account.opening_balance = Decimal('100')
        self.account.save()
        self.expense(amount=Decimal('150.00'), is_fixed=True, requires_confirmation=True,
                     confirmation_start=self.month)
        sync_user_ledger(self.user)
        self.assertFalse(BankMovement.objects.filter(account=self.account).exists())
        SignalSettings.objects.create(user=self.user, forecast_days=20)
        [shortage] = self.shortages()
        self.assertIn('-50.00', shortage.explanation)
        self.assertEqual(account_balance(self.account), 100)

    def test_cash_shortage_names_its_date_and_account(self):
        BankMovement.objects.create(user=self.user, account=self.account, direction='DEBIT', kind='EXPENSE',
                                    amount='1200', effective_date=self.today + timedelta(days=2))
        [shortage] = self.shortages()
        self.assertIn('-200.00', shortage.explanation)
        self.assertIn(str(self.today + timedelta(days=2)), shortage.explanation)
        self.assertEqual([source.url for source in shortage.sources],
                         [reverse('banking:detail', args=[self.bank.pk])])

    def test_duplicates_are_owned_stable_and_a_decision_does_not_change_the_sources(self):
        self.expense(title='  Local subscription ', date=self.today - timedelta(days=1))
        latest = self.expense(title='local   subscription', date=self.today)
        self.expense(user=self.other, category=self.private_category, bank_account=self.private_account,
                     title='local subscription', date=self.today)
        [duplicate] = self.review(DUPLICATES)
        self.assertEqual(len(duplicate.sources), 2)
        self.assertEqual(self.review(DUPLICATES)[0].key, duplicate.key)
        before = list(Transaction.objects.values('pk', 'amount', 'updated_at'))
        movements = list(BankMovement.objects.values())
        SignalDecision.objects.create(user=self.user, key=duplicate.key, action='ACK')
        self.assertEqual(list(Transaction.objects.values('pk', 'amount', 'updated_at')), before)
        self.assertEqual(list(BankMovement.objects.values()), movements)
        self.assertEqual(self.review(DUPLICATES)[0].decision.action, 'ACK')
        latest.title = 'A different record'
        latest.save()
        self.assertEqual(self.review(DUPLICATES), [])

    def test_subscription_threshold_and_fixed_templates(self):
        self.expense(title='Streaming', amount='100', date=self.today - timedelta(days=30))
        self.expense(title='streaming', amount='115')
        self.expense(title='Fixed template', amount='900', is_fixed=True)
        [increase] = self.review(SUBSCRIPTION_INCREASE)
        self.assertIn('15.00%', increase.explanation)
        SignalSettings.objects.create(user=self.user, subscription_increase_percent='20')
        self.assertEqual(self.review(SUBSCRIPTION_INCREASE), [])

    def test_reads_write_no_settings_or_decisions(self):
        self.expense(title='Duplicate')
        self.expense(title='Duplicate')
        self.shortages()
        self.review(DUPLICATES)
        self.assertFalse(SignalSettings.objects.filter(user=self.user).exists())
        self.assertFalse(SignalDecision.objects.exists())
