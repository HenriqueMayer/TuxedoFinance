# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Quick add on the transaction list and the edit of one row in place."""
from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from banking.models import Bank, BankAccount, BankMovement, CreditCard
from categories.models import Category
from core import clock
from transactions.models import Transaction, TransactionSplit
from transactions.services import sync_user_ledger

D = Decimal
HX = {'HX-Request': 'true'}
QUICK = {'X-Quick-Add': '1'}


class Base(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user('quick')
        self.client.force_login(self.user)
        bank = Bank.objects.create(user=self.user, name='Bank')
        self.account = BankAccount.objects.create(user=self.user, bank=bank, name='Cash', currency='BRL')
        self.card = CreditCard.objects.create(user=self.user, account=self.account, name='Card', closing_day=31, due_day=30)
        self.food = Category.objects.create(user=self.user, name='Food', transaction_type='EXPENSE')
        self.rent = Category.objects.create(user=self.user, name='Rent', transaction_type='EXPENSE')
        self.salary = Category.objects.create(user=self.user, name='Salary', transaction_type='INCOME')
        self.today = clock.today()

    def item(self, **overrides):
        values = {'user': self.user, 'title': 'Lunch', 'amount': D('50.00'), 'transaction_type': 'EXPENSE',
                  'category': self.food, 'payment_channel': 'ACCOUNT', 'bank_account': self.account, 'date': self.today}
        item = Transaction.objects.create(**{**values, **overrides})
        sync_user_ledger(self.user)
        return item


class QuickAddTests(Base):
    url = reverse('transactions:quick_create')

    def data(self, **changes):
        return {'transaction_type': 'EXPENSE', 'title': 'Coffee', 'amount': '12.50', 'date': self.today.isoformat(),
                'category': self.food.pk, 'instrument': f'account:{self.account.pk}', **changes}

    def test_the_list_offers_the_short_form(self):
        response = self.client.get(reverse('transactions:list'))
        self.assertContains(response, 'data-quick-add')
        form = response.context['quick_form']
        self.assertEqual(form.initial['transaction_type'], 'EXPENSE')
        self.assertContains(response, 'id="quick_instrument"')

    def test_a_native_save_records_the_ledger_and_returns_to_the_list(self):
        response = self.client.post(self.url, self.data())
        self.assertRedirects(response, reverse('transactions:list'), fetch_redirect_response=False)
        item = Transaction.objects.get()
        self.assertEqual((item.title, item.amount, item.payment_channel, item.bank_account), ('Coffee', D('12.50'), 'ACCOUNT', self.account))
        self.assertEqual(BankMovement.objects.filter(user=self.user).count(), 1)

    def test_a_card_uses_the_credit_channel(self):
        self.client.post(self.url, self.data(instrument=f'credit:{self.card.pk}'))
        item = Transaction.objects.get()
        self.assertEqual((item.payment_channel, item.credit_card, item.bank_account), ('CREDIT_CARD', self.card, None))

    def test_a_script_save_answers_a_new_form_and_the_last_instrument(self):
        response = self.client.post(self.url, self.data(instrument=f'credit:{self.card.pk}'), headers=QUICK)
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'transactions/_quick_add.html')
        self.assertTemplateNotUsed(response, 'base.html')
        self.assertContains(response, 'data-quick-saved')
        self.assertContains(response, 'Coffee')
        self.assertFalse(response.context['form'].is_bound)
        self.assertEqual(response.context['form'].initial['instrument'], f'credit:{self.card.pk}')

    def test_invalid_data_keeps_the_values_and_saves_nothing(self):
        response = self.client.post(self.url, self.data(amount='', title='Keep me'), headers=QUICK)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'value="Keep me"')
        self.assertContains(response, 'aria-invalid="true"')
        self.assertFalse(Transaction.objects.exists())

    def test_an_instrument_error_shows_on_the_instrument(self):
        response = self.client.post(self.url, self.data(instrument=''), headers=QUICK)
        self.assertContains(response, 'data-quick-instrument-error')
        response = self.client.post(self.url, self.data(transaction_type='INCOME', category=self.salary.pk,
                                                        instrument=f'credit:{self.card.pk}'), headers=QUICK)
        self.assertContains(response, 'data-quick-instrument-error')
        self.assertFalse(Transaction.objects.exists())

    def test_a_foreign_instrument_is_refused(self):
        other = get_user_model().objects.create_user('quick-other')
        bank = Bank.objects.create(user=other, name='Other')
        account = BankAccount.objects.create(user=other, bank=bank, name='Other', currency='BRL')
        self.client.post(self.url, self.data(instrument=f'account:{account.pk}'), headers=QUICK)
        self.assertFalse(Transaction.objects.exists())

    def test_invalid_without_javascript_opens_the_full_form_with_the_values(self):
        response = self.client.post(self.url, self.data(amount=''))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'transactions/form.html')
        self.assertContains(response, 'value="Coffee"')
        self.assertFalse(Transaction.objects.exists())

    def test_more_options_opens_the_full_form_filled_and_saves_nothing(self):
        response = self.client.post(self.url, self.data(quick_more='1'))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'transactions/form.html')
        self.assertFalse(response.context['form'].is_bound)
        self.assertContains(response, 'value="Coffee"')
        self.assertEqual(response.context['form'].initial['bank_account'], self.account.pk)
        self.assertFalse(Transaction.objects.exists())

    def test_anonymous_and_get_are_refused(self):
        self.assertEqual(self.client.get(self.url).status_code, 405)
        self.client.logout()
        self.assertEqual(self.client.post(self.url, self.data()).status_code, 302)
        self.assertFalse(Transaction.objects.exists())


class RowEditTests(Base):
    def url(self, item):
        return reverse('transactions:row_edit', args=[item.pk])

    def post(self, item, **changes):
        values = {'title': item.title, 'amount': str(item.amount), 'date': item.date.isoformat(), 'category': item.category_id}
        return self.client.post(self.url(item), {**values, **changes}, headers=HX)

    def test_the_row_links_to_the_full_form_and_the_inline_editor(self):
        item = self.item()
        response = self.client.get(reverse('transactions:list'))
        self.assertContains(response, f'hx-get="{self.url(item)}"')
        self.assertContains(response, reverse('transactions:update', args=[item.pk]))

    def test_get_opens_the_four_fields(self):
        item = self.item()
        response = self.client.get(self.url(item), headers=HX)
        self.assertTemplateUsed(response, 'transactions/_row_edit.html')
        for name in ('title', 'amount', 'date', 'category'):
            self.assertContains(response, f'name="{name}"')

    def test_save_updates_the_row_and_the_ledger(self):
        item = self.item()
        response = self.post(item, title='Dinner', amount='75.25', category=self.rent.pk)
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'transactions/_row.html')
        self.assertContains(response, 'Dinner')
        item.refresh_from_db()
        self.assertEqual((item.title, item.amount, item.category), ('Dinner', D('75.25'), self.rent))
        movement = BankMovement.objects.get(user=self.user)
        self.assertEqual(abs(movement.amount), D('75.25'))

    def test_other_fields_stay_the_same(self):
        item = self.item(notes='Keep', is_fixed=True)
        self.post(item, title='Changed')
        item.refresh_from_db()
        self.assertEqual((item.notes, item.is_fixed, item.payment_channel), ('Keep', True, 'ACCOUNT'))

    def test_invalid_input_keeps_the_editor_and_saves_nothing(self):
        item = self.item()
        response = self.post(item, title='', amount='-1')
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'transactions/_row_edit.html')
        self.assertContains(response, 'aria-invalid="true"')
        item.refresh_from_db()
        self.assertEqual(item.title, 'Lunch')

    def test_cancel_shows_the_row_again(self):
        item = self.item()
        response = self.client.get(self.url(item), {'cancel': '1'}, headers=HX)
        self.assertTemplateUsed(response, 'transactions/_row.html')

    def test_a_recurring_amount_with_past_months_is_locked_here(self):
        start = date(self.today.year - 1, self.today.month, 1)
        item = self.item(is_fixed=True, date=start, amount=D('100.00'))
        response = self.client.get(self.url(item), headers=HX)
        self.assertNotContains(response, 'name="amount"')
        self.assertContains(response, 'data-row-amount-locked')
        self.post(item, amount='999.00', title='Renamed')
        item.refresh_from_db()
        self.assertEqual((item.amount, item.title), (D('100.00'), 'Renamed'))

    def test_a_split_locks_amount_and_category(self):
        item = self.item()
        TransactionSplit.objects.create(transaction=item, category=self.food, amount=D('20.00'))
        TransactionSplit.objects.create(transaction=item, category=self.rent, amount=D('30.00'))
        response = self.client.get(self.url(item), headers=HX)
        self.assertNotContains(response, 'name="amount"')
        self.assertNotContains(response, 'name="category"')
        self.post(item, amount='999.00', title='Renamed')
        item.refresh_from_db()
        self.assertEqual((item.amount, item.title, item.splits.count()), (D('50.00'), 'Renamed', 2))

    def test_reward_rows_and_other_owners_are_refused(self):
        other = get_user_model().objects.create_user('row-other')
        self.client.force_login(other)
        item = self.item()
        self.assertEqual(self.client.get(self.url(item), headers=HX).status_code, 404)
        self.assertEqual(self.post(item, title='Stolen').status_code, 404)
        item.refresh_from_db()
        self.assertEqual(item.title, 'Lunch')
