# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Zero cash needs no FX, while a reserve shortfall still does.

Package 4.5 removed ``planning.monthly``. Its unpaid foreign invoice case is
covered by ``queries/tests/test_plan_month.py``
(``test_a_missing_rate_gives_none_never_zero``) and the payment-basis
tests of manual invoices.
"""
from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase

from banking.models import Bank, BankAccount
from investments.models import Asset, InvestmentProduct
from queries.availability import get_planning_availability


class ZeroFxPlanningTests(TestCase):
    def setUp(self):
        self.day = date(2026, 10, 16)
        self.user = get_user_model().objects.create_user('zero-fx-planning')
        self.bank = Bank.objects.create(user=self.user, name='Local')
        self.account = BankAccount.objects.create(user=self.user, bank=self.bank, name='Empty USD', currency='USD')
        product = InvestmentProduct.objects.create(user=self.user, bank=self.bank, name='Empty cash pot', purpose='MONTHLY_CASH')
        Asset.objects.create(user=self.user, name='Empty cash', code='ZEROUSD', currency='USD',
                             asset_class='LIQUIDITY', valuation_mode='MONETARY', opening_product=product)

    def test_zero_account_and_cash_pot_do_not_require_a_rate(self):
        available = get_planning_availability(self.user, self.day)
        self.assertEqual(available['missing_currencies'], [])
        self.assertEqual(available['bank_total'], Decimal('0'))
        self.assertEqual(available['pot_total'], Decimal('0'))
        self.assertEqual(available['account_rows'][0]['converted_balance'], Decimal('0'))
        self.assertEqual(available['cash_pots'][0]['base_balance'], Decimal('0'))

    def test_zero_cash_does_not_hide_a_nonzero_reserve_shortfall(self):
        self.account.reserved_amount = Decimal('10')
        self.account.save(update_fields=['reserved_amount'])
        available = get_planning_availability(self.user, self.day)
        row = available['account_rows'][0]
        self.assertEqual(row['converted_balance'], Decimal('0'))
        self.assertEqual(row['shortfall'], Decimal('10'))
        self.assertIsNone(row['converted_shortfall'])
        self.assertEqual(available['missing_currencies'], ['USD'])
