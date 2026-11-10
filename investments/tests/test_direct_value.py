# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Current value typed directly on the position list."""
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.contrib.messages import get_messages
from django.test import TestCase
from django.urls import reverse

from banking.models import Bank, BankAccount, BankMovement
from core import clock
from investments.models import Asset, Investment, InvestmentProduct, PriceObservation
from investments.positions import get_portfolio_valuation

D = Decimal
HX = {'HX-Request': 'true'}


class DirectValueTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user('value')
        self.client.force_login(self.user)
        self.today = clock.today()
        self.bank = Bank.objects.create(user=self.user, name='Broker')
        self.account = BankAccount.objects.create(user=self.user, bank=self.bank, name='Cash', currency='BRL', opening_balance=D('5000'))
        self.product = InvestmentProduct.objects.create(user=self.user, bank=self.bank, name='Wallet')
        self.fund = Asset.objects.create(user=self.user, name='Fund', code='FND', currency='BRL', valuation_mode='MONETARY',
                                         opening_product=self.product, opening_date=self.today, opening_balance=D('1000.00'))
        self.stock = Asset.objects.create(user=self.user, name='Stock', code='STK', currency='BRL', valuation_mode='UNITS',
                                          opening_product=self.product, opening_date=self.today,
                                          opening_quantity=D('10'), opening_unit_price=D('10'))

    def url(self, asset):
        return reverse('investments:position_value', args=[self.product.pk, asset.pk])

    def value(self, asset):
        rows = get_portfolio_valuation(self.user)['positions']
        return next(row for row in rows if row['asset'].pk == asset.pk)['valuation']

    def test_the_list_offers_one_field_per_position_and_the_row_menu(self):
        response = self.client.get(reverse('investments:list'))
        self.assertContains(response, f'action="{self.url(self.fund)}"')
        self.assertContains(response, f'action="{self.url(self.stock)}"')
        self.assertContains(response, f'id="value-position-{self.product.pk}-{self.fund.pk}"')
        self.assertContains(response, f'id="value-position-{self.product.pk}-{self.fund.pk}-mobile"')
        self.assertContains(response, 'kind=DEPOSIT')
        self.assertContains(response, 'kind=WITHDRAWAL')

    def test_a_monetary_position_records_the_difference_as_yield(self):
        response = self.client.post(self.url(self.fund), {'value': '1100.50'})
        self.assertEqual(response.status_code, 302)
        operation = Investment.objects.get(asset=self.fund, kind='YIELD')
        self.assertEqual((operation.amount, operation.date), (D('100.50'), self.today))
        self.assertEqual(self.value(self.fund), D('1100.50'))
        self.assertFalse(BankMovement.objects.filter(user=self.user, description__icontains='Fund').exists())

    def test_a_lower_balance_keeps_the_rule_and_saves_nothing(self):
        response = self.client.post(self.url(self.fund), {'value': '900'}, headers=HX)
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'investments/_position_value.html')
        self.assertContains(response, 'Record a withdrawal instead')
        self.assertContains(response, 'value="900"')
        self.assertFalse(Investment.objects.filter(kind='YIELD').exists())
        self.assertEqual(self.value(self.fund), D('1000.00'))

    def test_the_same_balance_changes_nothing(self):
        response = self.client.post(self.url(self.fund), {'value': '1000.00'}, headers=HX)
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Investment.objects.filter(kind='YIELD').exists())
        self.assertEqual(response['HX-Trigger'], 'position-value-saved')

    def test_a_unit_position_records_todays_price(self):
        response = self.client.post(self.url(self.stock), {'value': '12.5'}, headers=HX)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['HX-Trigger'], 'position-value-saved')
        self.assertEqual(response['HX-Reswap'], 'none')
        price = PriceObservation.objects.get(asset=self.stock)
        self.assertEqual((price.date, price.unit_price), (self.today, D('12.5')))
        self.assertEqual(self.value(self.stock), D('125.00'))

    def test_a_second_price_on_the_same_day_replaces_the_first(self):
        self.client.post(self.url(self.stock), {'value': '12.5'}, headers=HX)
        self.client.post(self.url(self.stock), {'value': '13'}, headers=HX)
        self.assertEqual(PriceObservation.objects.get(asset=self.stock).unit_price, D('13'))

    def test_invalid_values_save_nothing(self):
        for value in ('', 'abc', '-1', '0'):
            for asset in (self.fund, self.stock):
                response = self.client.post(self.url(asset), {'value': value}, headers=HX)
                self.assertContains(response, 'data-position-value-error')
        self.assertFalse(PriceObservation.objects.exists())
        self.assertFalse(Investment.objects.filter(kind='YIELD').exists())

    def test_native_failure_returns_to_the_row_with_the_message(self):
        response = self.client.post(self.url(self.fund), {'value': '900'})
        self.assertEqual(response.status_code, 302)
        self.assertIn(f'#position-{self.product.pk}-{self.fund.pk}', response['Location'])
        self.assertIn('Record a withdrawal instead', ' '.join(str(item) for item in get_messages(response.wsgi_request)))

    def test_owner_archive_and_method_are_enforced(self):
        self.assertEqual(self.client.get(self.url(self.fund)).status_code, 405)
        self.fund.is_archived = True
        self.fund.save()
        response = self.client.post(self.url(self.fund), {'value': '1200'}, headers=HX)
        self.assertContains(response, 'data-position-value-error')
        self.assertFalse(Investment.objects.filter(kind='YIELD').exists())
        self.client.force_login(get_user_model().objects.create_user('value-other'))
        self.assertEqual(self.client.post(self.url(self.stock), {'value': '1'}).status_code, 404)
        self.assertFalse(PriceObservation.objects.exists())
