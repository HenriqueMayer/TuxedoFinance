"""Fast entry preserves deliberate dates, ownership and settlement boundaries."""
from datetime import date
from decimal import Decimal
from urllib.parse import parse_qs, urlsplit

from django.urls import reverse

from banking.models import BankMovement
from transactions.models import Transaction, TransactionSplit
from transactions.tests.fixtures import TransactionFixture


class RecordingFlowTests(TransactionFixture):
    def setUp(self):
        self.client.force_login(self.user)
        self.payload = {
            'title': 'Fresh purchase', 'amount': '35.50', 'transaction_type': 'EXPENSE',
            'category': str(self.category.pk), 'payment_channel': 'ACCOUNT',
            'bank_account': str(self.account.pk), 'date': '2026-01-16', 'installments': '1',
            'next': '/transactions/?q=fresh&month=2026-01',
        }

    def test_save_another_keeps_only_owned_context_and_validated_origin(self):
        response = self.client.post(reverse('transactions:create'), {**self.payload, 'save_another': '1'})
        self.assertEqual(response.status_code, 302)
        target = urlsplit(response.url)
        query = parse_qs(target.query)
        self.assertEqual(target.path, reverse('transactions:create'))
        self.assertEqual(query['next'], [self.payload['next']])
        self.assertEqual(query['account'], [str(self.account.pk)])
        self.assertEqual(Transaction.objects.filter(user=self.user).count(), 1)
        self.assertEqual(BankMovement.objects.filter(user=self.user).count(), 1)
        next_response = self.client.get(response.url)
        form = next_response.context['form']
        self.assertFalse(form['title'].value())
        self.assertFalse(form['amount'].value())
        self.assertFalse(form['date'].value())
        self.assertEqual(form['category'].value(), self.category.pk)
        self.assertContains(next_response, 'Review financial effect')
        # Each save produces one confirmation carrying the effect link.
        notices = [str(message) for message in next_response.context['messages']]
        self.assertEqual(len(notices), 1)
        self.assertIn(reverse('transactions:effect', args=[Transaction.objects.get(user=self.user).pk]), notices[0])

    def test_duplicate_requires_new_date_and_payment_and_never_clones_relationships(self):
        source = self.make_transaction(is_fixed=True, fixed_until=date(2026, 3, 1))
        TransactionSplit.objects.create(transaction=source, category=self.category, amount=source.amount)
        url = reverse('transactions:duplicate', args=[source.pk])
        response = self.client.get(url)
        form = response.context['form']
        self.assertEqual(form['title'].value(), source.title)
        self.assertEqual(form['amount'].value(), source.amount)
        for name in ('date', 'payment_channel', 'bank_account', 'debit_card', 'credit_card',
                     'fixed_until', 'billing_override', 'split_categories', 'is_fixed'):
            self.assertFalse(form[name].value(), name)
        self.assertEqual(form['installments'].value(), 1)
        self.assertContains(response, 'The original is split across 1 category.')
        invalid = self.client.post(url, {**self.payload, 'date': '', 'bank_account': '', 'payment_channel': ''})
        self.assertEqual(invalid.status_code, 200)
        self.assertContains(invalid, 'data-form-error-summary')
        self.assertEqual(Transaction.objects.filter(user=self.user).count(), 1)
        saved = self.client.post(url, self.payload)
        self.assertEqual(saved.status_code, 302)
        duplicate = Transaction.objects.exclude(pk=source.pk).get(user=self.user)
        self.assertEqual(duplicate.date, date(2026, 1, 16))
        self.assertFalse(duplicate.is_fixed)
        self.assertFalse(duplicate.splits.exists())
        self.assertIsNone(duplicate.reward_redemption_id)
        self.assertNotEqual(duplicate.pk, source.pk)

    def test_duplicate_and_effect_are_owner_scoped_and_effect_is_read_only(self):
        private = self.make_transaction(user=self.other, category=self.other_category,
                                        bank_account=self.other_account)
        for name in ('duplicate', 'effect'):
            self.assertEqual(self.client.get(reverse('transactions:' + name, args=[private.pk])).status_code, 404)
        source = self.make_transaction()
        url = reverse('transactions:effect', args=[source.pk])
        response = self.client.get(url)
        self.assertContains(response, 'Financial effect')
        self.assertEqual(response.context['effect']['item'].amount, Decimal('120.00'))
        self.assertEqual(self.client.post(url).status_code, 405)
        self.assertFalse(BankMovement.objects.exists())

    def test_preview_checks_forms_but_does_not_save_or_sync(self):
        response = self.client.post(reverse('transactions:create'), {**self.payload, 'review_effect': '1'})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'data-unsaved-preview')
        self.assertNotContains(response, 'data-form-error-summary')
        self.assertEqual(response.context['effect']['item'].amount, Decimal('35.50'))
        self.assertFalse(Transaction.objects.filter(user=self.user).exists())
        self.assertFalse(BankMovement.objects.filter(user=self.user).exists())
        response = self.client.post(reverse('transactions:create'), {**self.payload, 'review_effect': '1', 'amount': 'bad'})
        self.assertContains(response, 'data-error-field="amount"')
        self.assertNotContains(response, 'data-unsaved-preview')
        self.assertFalse(Transaction.objects.filter(user=self.user).exists())

    def test_continuation_rejects_foreign_category_and_open_redirect(self):
        response = self.client.get(reverse('transactions:create'), {
            'transaction_type': 'EXPENSE', 'category': str(self.other_category.pk),
        })
        self.assertFalse(response.context['form']['category'].value())
        saved = self.client.post(reverse('transactions:create'), {
            **self.payload, 'save_another': '1', 'next': '//outside.example/',
        })
        self.assertEqual(parse_qs(urlsplit(saved.url).query)['next'], [reverse('transactions:list')])

    def test_effect_starts_at_first_tracked_installment_not_an_omitted_invoice(self):
        source = self.make_transaction(payment_channel='CREDIT_CARD', bank_account=None,
                                       credit_card=self.credit, installments=12, installment_start=9)
        response = self.client.get(reverse('transactions:effect', args=[source.pk]))
        self.assertEqual(response.context['effect']['billed_month'], date(2026, 9, 1))
        self.assertEqual(response.context['effect']['payment_date'], date(2026, 9, 30))
        self.assertContains(response, 'First tracked reference month')
        self.assertContains(response, 'Tracking starts at installment 9')
        self.assertFalse(BankMovement.objects.exists())


class AutomaticEffectPreviewTests(TransactionFixture):
    """The header-driven preview renders only the effect and never saves."""

    setUp = RecordingFlowTests.setUp

    def card_payload(self, **values):
        payload = {**self.payload, 'payment_channel': 'CREDIT_CARD', 'bank_account': '',
                   'credit_card': str(self.credit.pk), 'installments': '3'}
        payload.update(values)
        return payload

    def test_card_preview_returns_only_effect_without_saving_even_for_save_submits(self):
        for extra in ({}, {'save_another': '1'}, {'add_split': '1'}):
            with self.subTest(extra=sorted(extra)):
                response = self.client.post(reverse('transactions:create'), self.card_payload(**extra),
                                            HTTP_X_EFFECT_PREVIEW='1')
                self.assertEqual(response.status_code, 200)
                content = response.content.decode()
                self.assertTrue(content.lstrip().startswith('<section class="financial-effect"'))
                self.assertIn('First tracked invoice due date', content)
                self.assertNotIn('<html', content)
        self.assertFalse(Transaction.objects.exists())
        self.assertFalse(BankMovement.objects.exists())

    def test_incomplete_preview_shows_no_effect_and_no_errors_page(self):
        response = self.client.post(reverse('transactions:create'), self.card_payload(amount=''),
                                    HTTP_X_EFFECT_PREVIEW='1')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Complete the amount, date and payment instrument to see the effect.')
        self.assertNotContains(response, '<html')
        self.assertFalse(Transaction.objects.exists())

    def test_update_preview_leaves_saved_source_unchanged(self):
        item = self.make_transaction()
        response = self.client.post(reverse('transactions:update', args=[item.pk]),
                                    self.card_payload(amount='999.00'), HTTP_X_EFFECT_PREVIEW='1')
        self.assertEqual(response.status_code, 200)
        item.refresh_from_db()
        self.assertEqual(item.amount, Decimal('120.00'))
        self.assertEqual(item.payment_channel, 'ACCOUNT')

    def test_form_loads_preview_script_and_keeps_native_button(self):
        response = self.client.get(reverse('transactions:create'))
        self.assertContains(response, 'js/effect-preview')
        self.assertContains(response, 'id="financial-effect-region" aria-live="polite"')
        self.assertContains(response, 'name="review_effect"')
