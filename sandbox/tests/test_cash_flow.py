# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Cash scenarios reconcile sources without posting or inventing payment dates."""
from copy import deepcopy
from datetime import date
from decimal import Decimal
import json
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext

from banking.models import Bank, BankAccount, BankMovement, CardInvoice, CardInvoiceCredit, CreditCard, ExchangeRate, InvoicePayment
from banking.services import create_transfer
from banking.settlements import save_invoice_payment
from categories.models import Category
from planning.models import FinancialGoal, GoalAllocation
from sandbox.cash_flow import calculate_cash_flow, capture_snapshot, compare_snapshots
from transactions.models import Transaction
from transactions.services import sync_user_ledger


D = Decimal
CUTOFF = date(2026, 10, 15)


class CashFlowTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = get_user_model().objects.create_user('cash-plan-owner')
        cls.other = get_user_model().objects.create_user('cash-plan-other')
        cls.bank = Bank.objects.create(user=cls.user, name='Bank')
        cls.account = BankAccount.objects.create(user=cls.user, bank=cls.bank, name='Cash', currency='BRL',
                                                opening_balance='1000', opening_date=date(2026, 1, 1))
        cls.category = Category.objects.create(user=cls.user, name='Spending')

    def source(self, amount='100', day=date(2026, 10, 20), **values):
        fields = dict(user=self.user, category=self.category, title='Known spending', amount=D(amount),
                      date=day, transaction_type='EXPENSE', payment_channel='ACCOUNT', bank_account=self.account)
        fields.update(values)
        return Transaction.objects.create(**fields)

    def snapshot(self, **values):
        return capture_snapshot(self.user, CUTOFF, months=2, **values)

    def card(self, manual=False):
        return CreditCard.objects.create(user=self.user, account=self.account, name='Card', closing_day=24, due_day=31,
                                         manual_settlement_from=date(2026, 1, 1) if manual else None)

    def card_purchase(self, card, **values):
        return self.source(payment_channel='CREDIT_CARD', bank_account=None, credit_card=card, **values)

    def test_capture_uses_pure_sources_and_only_selects(self):
        self.source(amount='80', day=date(2026, 10, 10))
        self.source(amount='120')
        with CaptureQueriesContext(connection) as queries:
            snapshot = self.snapshot()
        self.assertTrue(all(query['sql'].lstrip().upper().startswith('SELECT') for query in queries))
        self.assertFalse(BankMovement.objects.exists())
        self.assertFalse(CardInvoice.objects.exists())
        self.assertEqual(snapshot['opening_balance'], '920.00')
        self.assertEqual(snapshot['events'][0]['amount'], '120.00')
        json.dumps(snapshot)

    def test_expected_occurrences_stay_cash_events_of_the_plan(self):
        # R4: a monthly rent that requires confirmation from September. Its
        # September and October months are not bank cash yet: September
        # (before the cutoff) belongs to the first planned month without a
        # day, October keeps its date. November is the second planned month.
        rent = self.source(amount='300', day=date(2026, 1, 5), is_fixed=True, requires_confirmation=True,
                           confirmation_start=date(2026, 9, 1))
        snapshot = self.snapshot()
        expected = [event for event in snapshot['events'] if event['evidence_kind'] == 'expected']
        self.assertEqual([(event['source_key'], event['date'], event['month'], event['amount'], event['direction'])
                          for event in expected], [
            (f'transaction:{rent.pk}:2026-09', None, '2026-10', '300.00', 'out'),
            (f'transaction:{rent.pk}:2026-10', None, '2026-10', '300.00', 'out'),
            (f'transaction:{rent.pk}:2026-11', '2026-11-05', '2026-11', '300.00', 'out'),
        ])
        # The opening balance contains the eight posted months only.
        self.assertEqual(snapshot['opening_balance'], '-1400.00')
        self.assertEqual({event['cash_class'] for event in expected}, {'consumption'})
        result = calculate_cash_flow(snapshot, {})
        self.assertEqual([month['closing'] for month in result['months']], [D('-2000'), D('-2300')])

    def test_carry_forward_and_earmark_do_not_manufacture_expenses(self):
        self.source(amount='500', is_fixed=True)
        result = calculate_cash_flow(self.snapshot(), {
            'incomes': [{'id': 'pay', 'amount': '2000', 'date': '2026-10-20', 'recurrence': 'monthly'}],
            'expenses': [{'amount': '100', 'date': '2026-10-25', 'recurrence': 'monthly'}],
            'reserves': [{'amount': '300', 'date': '2026-10-20', 'recurrence': 'monthly'}],
        })
        first, second = result['months']
        self.assertEqual((first['closing'], first['reserved'], first['available']), (D('2400'), D('300'), D('2100')))
        self.assertEqual((second['opening'], second['closing'], second['reserved']), (D('2400'), D('3800'), D('600')))
        self.assertFalse(BankMovement.objects.exists())

    def test_zero_target_replaces_pending_consumption_without_a_fake_date(self):
        self.source(amount='100')
        result = calculate_cash_flow(self.snapshot(), {'consumption_targets': {'2026-10': '0', '2026-11': ''}})
        row = result['months'][0]
        self.assertEqual((row['consumption_baseline'], row['consumption'], row['closing']), (D('100'), D('0'), D('1000')))
        self.assertEqual(row['consumption_adjustment'], D('-100'))
        self.assertFalse(row['daily_complete'])
        self.assertIsNone(row['minimum_daily_cash'])
        self.assertIsNone(row['first_shortage_date'])
        self.assertIsNone(result['daily'][0]['balance'])
        self.assertTrue(result['months'][1]['daily_complete'])

    def test_equal_monthly_target_does_not_reuse_old_daily_dates(self):
        self.source(amount='1500')
        snapshot = self.snapshot()
        inherited = calculate_cash_flow(snapshot)
        self.assertTrue(inherited['months'][0]['daily_complete'])
        self.assertEqual(inherited['months'][0]['minimum_daily_cash'], D('-500'))
        result = calculate_cash_flow(snapshot, {'consumption_targets': {'2026-10': '1500', '2026-11': '0'}})
        self.assertEqual(result['closing'], inherited['closing'])
        for row in result['months']:
            self.assertTrue(row['consumption_target_applied'])
            self.assertEqual(row['consumption_adjustment'], D('0'))
            self.assertFalse(row['daily_complete'])
            self.assertIsNone(row['minimum_daily_cash'])
            self.assertIsNone(row['first_shortage_date'])
            self.assertTrue(row['warnings'])
        self.assertIsNone(result['daily'][0]['balance'])

    def test_paid_amount_is_in_opening_and_cannot_be_excluded(self):
        paid = self.source(amount='200', day=date(2026, 10, 10))
        self.source(amount='100')
        snapshot = self.snapshot()
        self.assertEqual(snapshot['opening_balance'], '800.00')
        result = calculate_cash_flow(snapshot, {'consumption_targets': {'2026-10': '0'}})
        self.assertEqual(result['months'][0]['closing'], D('800'))
        with self.assertRaises(ValidationError):
            calculate_cash_flow(snapshot, {'excluded_source_keys': [f'transaction:{paid.pk}:2026-10']})

    def test_income_replacement_is_explicit_and_cannot_replace_expense(self):
        income = self.source(amount='2000', transaction_type='INCOME')
        expense = self.source(amount='100')
        snapshot = self.snapshot()
        adjustment = {'incomes': [{'amount': '2500', 'date': '2026-10-25',
                                   'replace_source_keys': [f'transaction:{income.pk}:2026-10']}]}
        self.assertEqual(calculate_cash_flow(snapshot, adjustment)['months'][0]['income'], D('2500'))
        adjustment['incomes'][0]['replace_source_keys'] = [f'transaction:{expense.pk}:2026-10']
        with self.assertRaises(ValidationError):
            calculate_cash_flow(snapshot, adjustment)

    def test_full_cash_carries_even_when_reserve_is_insufficient(self):
        result = calculate_cash_flow(self.snapshot(), {
            'expenses': [{'amount': '1200', 'date': '2026-10-20'}],
            'reserves': [{'amount': '500', 'date': '2026-10-20'}]})
        first, second = result['months']
        self.assertEqual((first['closing'], first['reserved'], first['reserve_shortfall']), (D('-200'), D('0'), D('500')))
        self.assertEqual((second['opening'], second['available']), (D('-200'), D('-200')))

    def test_manual_and_named_reserve_use_greater_not_sum(self):
        self.account.reserved_amount = D('300')
        self.account.save()
        goal = FinancialGoal.objects.create(user=self.user, name='Reserve', target_amount='1000', currency='BRL')
        allocation = GoalAllocation.objects.create(user=self.user, goal=goal, bank_account=self.account, amount='200')
        GoalAllocation.objects.filter(pk=allocation.pk).update(created_at='2026-10-01T12:00:00Z')
        self.assertEqual(self.snapshot()['existing_reserve'], '300.00')

    def test_explicit_cash_scope_does_not_inherit_legacy_monthly_exclusion(self):
        self.account.planning_enabled = False
        self.account.reserved_amount = Decimal('200')
        self.account.save()
        snapshot = self.snapshot(account_ids=[self.account.pk])
        self.assertEqual(snapshot['opening_balance'], '1000.00')
        self.assertEqual(snapshot['existing_reserve'], '200.00')
        self.assertEqual(calculate_cash_flow(snapshot)['months'][0]['available'], Decimal('800'))

    def test_internal_transfer_neutral_and_scope_crossing_visible(self):
        other = BankAccount.objects.create(user=self.user, bank=self.bank, name='Other account', currency='BRL')
        create_transfer(user=self.user, source_account=self.account, destination_account=other,
                        source_amount=D('100'), destination_amount=D('100'), date=date(2026, 10, 20))
        result = calculate_cash_flow(self.snapshot(), {'consumption_targets': {'2026-10': '0'}})
        self.assertEqual((result['closing'], result['months'][0]['other_inflow'], result['months'][0]['other_outflow']),
                         (D('1000'), D('100'), D('100')))
        scoped = calculate_cash_flow(self.snapshot(account_ids=[self.account.pk]))
        self.assertEqual(scoped['closing'], D('900'))

    def test_investment_cash_leg_survives_consumption_replacement(self):
        BankMovement.objects.create(user=self.user, account=self.account, direction='DEBIT', kind='INVESTMENT',
                                    amount='250', effective_date=date(2026, 10, 20), source_key='investment:1')
        self.source(amount='100')
        result = calculate_cash_flow(self.snapshot(), {'consumption_targets': {'2026-10': '0'}})
        self.assertEqual(result['months'][0]['other_outflow'], D('250'))
        self.assertEqual(result['closing'], D('750'))

    def test_internal_cross_currency_transfer_explains_reference_difference_without_income(self):
        usd = BankAccount.objects.create(user=self.user, bank=self.bank, name='USD account', currency='USD')
        self.account.opening_balance = Decimal('500')
        self.account.save()
        ExchangeRate.objects.create(user=self.user, from_currency='USD', to_currency='BRL',
                                    rate='6', effective_date=date(2026, 10, 1))
        transfer = create_transfer(user=self.user, source_account=self.account, destination_account=usd,
                                   source_amount=Decimal('50'), destination_amount=Decimal('10'), date=date(2026, 10, 20))
        snapshot = self.snapshot()
        self.assertEqual(len(snapshot['events']), 2)
        self.assertTrue(all(event['transfer_internal'] and event['transfer_id'] == transfer.pk
                            for event in snapshot['events']))
        self.assertTrue(all(event['transfer_fx']['rate'] == '0.20000000' for event in snapshot['events']))
        row = calculate_cash_flow(snapshot)['months'][0]
        self.assertEqual((row['income'], row['consumption']), (Decimal('0'), Decimal('0')))
        self.assertEqual((row['other_inflow'], row['other_outflow'], row['transfer_fx_difference']),
                         (Decimal('60'), Decimal('50'), Decimal('10')))
        self.assertEqual(row['closing'], Decimal('510'))
        boundary = calculate_cash_flow(self.snapshot(account_ids=[self.account.pk]))['months'][0]
        self.assertEqual(boundary['closing'], Decimal('450'))
        self.assertEqual(boundary['transfer_fx_difference'], Decimal('0'))

    def test_card_purchase_and_automatic_invoice_count_once_and_keep_identity(self):
        card = self.card()
        self.card_purchase(card, amount='300', day=date(2026, 10, 10))
        before = self.snapshot()
        self.assertEqual(len(before['events']), 1)
        self.assertEqual(before['events'][0]['source_key'], f'card:{card.pk}:invoice:2026-10')
        self.assertEqual(before['events'][0]['incurred_amount'], '300.00')
        self.assertEqual(calculate_cash_flow(before)['closing'], D('700'))
        sync_user_ledger(self.user, through_date=CUTOFF)
        after = self.snapshot()
        self.assertEqual([row['source_key'] for row in after['events']], [row['source_key'] for row in before['events']])
        self.assertEqual(calculate_cash_flow(after)['closing'], D('700'))

    def test_future_recurring_card_occurrence_is_not_incurred_debt(self):
        card = self.card()
        self.card_purchase(card, amount='100', day=date(2026, 10, 20), is_fixed=True)
        snapshot = self.snapshot()
        self.assertTrue(snapshot['events'])
        self.assertTrue(all(row['incurred_amount'] == '0.00' for row in snapshot['events']))
        self.assertEqual(calculate_cash_flow(snapshot)['months'][0]['obligation_total'], D('0'))

    def test_partial_manual_payment_enters_opening_and_only_remainder_is_forecast(self):
        card = self.card(manual=True)
        self.card_purchase(card, amount='300', day=date(2026, 10, 10))
        sync_user_ledger(self.user, through_date=CUTOFF)
        invoice = CardInvoice.objects.get(card=card, reference_month=date(2026, 10, 1))
        with patch('django.utils.timezone.localdate', return_value=CUTOFF):
            save_invoice_payment(InvoicePayment(user=self.user, invoice=invoice, account=self.account,
                                               amount=D('100'), date=date(2026, 10, 12)))
        snapshot = self.snapshot()
        self.assertEqual(snapshot['opening_balance'], '900.00')
        self.assertEqual(snapshot['events'][0]['amount'], '200.00')
        result = calculate_cash_flow(snapshot, {'consumption_targets': {'2026-10': '100'}})
        self.assertEqual(result['months'][0]['obligation_gap'], D('100'))
        self.assertEqual(result['closing'], D('800'))

    def test_overdue_manual_invoice_remains_undated_not_paid_or_due_tomorrow(self):
        card = self.card(manual=True)
        self.card_purchase(card, amount='300', day=date(2026, 9, 10))
        snapshot = self.snapshot()
        self.assertEqual(snapshot['opening_balance'], '1000.00')
        self.assertIsNone(snapshot['events'][0]['date'])
        self.assertEqual(snapshot['events'][0]['month'], '2026-10')
        result = calculate_cash_flow(snapshot)
        self.assertEqual(result['closing'], D('700'))
        self.assertFalse(result['months'][0]['daily_complete'])

    def test_excluding_an_invoice_does_not_hide_incurred_obligation_warning(self):
        card = self.card(manual=True)
        self.card_purchase(card, amount='300', day=date(2026, 10, 10))
        snapshot = self.snapshot()
        result = calculate_cash_flow(snapshot, {'excluded_source_keys': [snapshot['events'][0]['source_key']]})
        self.assertEqual(result['months'][0]['obligation_gap'], D('300'))

    def test_confirmed_payment_after_historical_cutoff_is_never_replaced_or_doubled(self):
        card = self.card(manual=True)
        self.card_purchase(card, amount='300', day=date(2026, 10, 10))
        sync_user_ledger(self.user, through_date=CUTOFF)
        invoice = CardInvoice.objects.get(card=card, reference_month=date(2026, 10, 1))
        with patch('django.utils.timezone.localdate', return_value=date(2026, 10, 25)):
            save_invoice_payment(InvoicePayment(user=self.user, invoice=invoice, account=self.account,
                                               amount=D('100'), date=date(2026, 10, 20)))
        snapshot = self.snapshot()
        result = calculate_cash_flow(snapshot, {'consumption_targets': {'2026-10': '0'}})
        self.assertEqual(result['closing'], D('900'))
        self.assertEqual(result['months'][0]['confirmed_consumption'], D('100'))
        self.assertEqual(result['months'][0]['obligation_gap'], D('200'))
        confirmed = next(row for row in snapshot['events'] if row['evidence_kind'] == 'confirmed_payment')
        with self.assertRaises(ValidationError):
            calculate_cash_flow(snapshot, {'excluded_source_keys': [confirmed['source_key']]})

    def test_future_card_credit_does_not_erase_historical_cash(self):
        card = self.card()
        self.card_purchase(card, amount='300', day=date(2026, 9, 10))
        CardInvoiceCredit.objects.create(user=self.user, card=card, category=self.category, title='Later refund',
                                        amount='100', date=date(2026, 10, 10), reference_month=date(2026, 9, 1))
        self.assertEqual(self.snapshot()['opening_balance'], '700.00')

    def test_confirmation_beyond_historical_horizon_keeps_end_debt_without_fake_cash(self):
        card = self.card(manual=True)
        self.card_purchase(card, amount='300', day=date(2026, 10, 10))
        sync_user_ledger(self.user, through_date=CUTOFF)
        invoice = CardInvoice.objects.get(card=card, reference_month=date(2026, 10, 1))
        with patch('django.utils.timezone.localdate', return_value=date(2026, 12, 15)):
            save_invoice_payment(InvoicePayment(user=self.user, invoice=invoice, account=self.account,
                                               amount=D('100'), date=date(2026, 10, 12)))
            save_invoice_payment(InvoicePayment(user=self.user, invoice=invoice, account=self.account,
                                               amount=D('200'), date=date(2026, 12, 10)))
        with CaptureQueriesContext(connection) as queries:
            snapshot = self.snapshot()
        self.assertTrue(all(item['sql'].lstrip().upper().startswith('SELECT') for item in queries))
        self.assertEqual(snapshot['opening_balance'], '900.00')
        self.assertEqual(snapshot['events'], [])
        json.dumps(snapshot)
        debt = snapshot['obligations_after_end'][0]
        self.assertEqual((debt['native_amount'], debt['amount'], debt['as_of']), ('200.00', '200.00', '2026-11-30'))
        self.assertEqual((debt['settlements'][0]['date'], debt['settlements'][0]['amount']), ('2026-12-10', '200.00'))
        result = calculate_cash_flow(snapshot, {'consumption_targets': {'2026-10': '0', '2026-11': '0'}})
        self.assertEqual(result['closing'], D('900'))
        self.assertEqual(result['daily'], [])
        self.assertTrue(result['warnings'])
        self.assertEqual(result['obligations_after_end'], snapshot['obligations_after_end'])
        extended = capture_snapshot(self.user, CUTOFF, months=3)
        self.assertEqual(extended['obligations_after_end'], [])
        self.assertEqual(calculate_cash_flow(extended)['closing'], D('700'))
        self.assertIn('obligations_after_end', [row['field'] for row in compare_snapshots(snapshot, extended)['context_changed']])

    def test_fx_is_frozen_at_capture_and_missing_is_not_zero(self):
        self.account.currency = 'USD'
        self.account.save()
        self.source(amount='100')
        missing = self.snapshot(currency='BRL')
        self.assertFalse(calculate_cash_flow(missing)['complete'])
        self.assertIsNone(missing['accounts'][0]['balance'])
        ExchangeRate.objects.create(user=self.user, from_currency='USD', to_currency='BRL', rate='5', effective_date=date(2026, 10, 1))
        ExchangeRate.objects.create(user=self.user, from_currency='USD', to_currency='BRL', rate='9', effective_date=date(2026, 11, 1))
        snapshot = self.snapshot(currency='BRL')
        self.assertEqual((snapshot['opening_balance'], snapshot['events'][0]['amount']), ('5000.00', '500.00'))
        self.assertEqual(snapshot['events'][0]['fx']['effective_date'], '2026-10-01')
        self.assertEqual(calculate_cash_flow(snapshot)['closing'], D('4500'))

    def test_zero_foreign_account_requires_no_rate(self):
        self.account.currency, self.account.opening_balance = 'USD', D('0')
        self.account.save()
        self.assertTrue(self.snapshot(currency='BRL')['complete'])

    def test_ownership_and_invalid_selection_are_rejected(self):
        foreign_bank = Bank.objects.create(user=self.other, name='Private')
        foreign = BankAccount.objects.create(user=self.other, bank=foreign_bank, name='Private', currency='BRL')
        with self.assertRaises(ValidationError):
            self.snapshot(account_ids=[foreign.pk])
        self.source(bank_account=foreign)
        with self.assertRaises(ValidationError):
            self.snapshot()

    def test_compare_ignores_timestamp_but_detects_cash_reserve_fx_and_sources(self):
        first = self.snapshot()
        self.assertFalse(compare_snapshots(first, self.snapshot())['has_changes'])
        self.source()
        self.account.reserved_amount = D('100')
        self.account.save()
        change = compare_snapshots(first, self.snapshot())
        self.assertEqual(len(change['added']), 1)
        self.assertIn('existing_reserve', [item['field'] for item in change['context_changed']])
        self.assertEqual(compare_snapshots(self.snapshot(), first)['removed'][0]['amount'], '100.00')

    def test_legacy_foreign_payment_account_or_linked_movement_is_rejected(self):
        card = self.card(manual=True)
        self.card_purchase(card, amount='300', day=date(2026, 10, 10))
        sync_user_ledger(self.user, through_date=CUTOFF)
        invoice = CardInvoice.objects.get(card=card, reference_month=date(2026, 10, 1))
        with patch('django.utils.timezone.localdate', return_value=CUTOFF):
            payment = save_invoice_payment(InvoicePayment(user=self.user, invoice=invoice, account=self.account,
                                                         amount=D('100'), date=date(2026, 10, 12)))
        foreign_bank = Bank.objects.create(user=self.other, name='Private bank')
        foreign = BankAccount.objects.create(user=self.other, bank=foreign_bank, name='Private account', currency='BRL')
        InvoicePayment.objects.filter(pk=payment.pk).update(account=foreign)
        with self.assertRaises(ValidationError):
            self.snapshot()
        InvoicePayment.objects.filter(pk=payment.pk).update(account=self.account)
        BankMovement.objects.filter(pk=payment.movement_id).update(user=self.other, account=foreign)
        with self.assertRaises(ValidationError):
            self.snapshot()

    def test_scenario_inputs_are_bounded_and_input_snapshot_is_unchanged(self):
        snapshot = self.snapshot()
        original = deepcopy(snapshot)
        for amount in ('NaN', 'Infinity', '-1', '0.001', '1000000000000'):
            with self.assertRaises(ValidationError):
                calculate_cash_flow(snapshot, {'expenses': [{'amount': amount, 'date': '2026-10-20'}]})
        with self.assertRaises(ValidationError):
            calculate_cash_flow(snapshot, {'expenses': [{'amount': '10', 'date': '2026-10-14'}]})
        with self.assertRaises(ValidationError):
            capture_snapshot(self.user, CUTOFF, months=13)
        calculate_cash_flow(snapshot, {'incomes': [{'amount': '10', 'date': '2026-10-31', 'recurrence': 'monthly'}]})
        self.assertEqual(snapshot, original)

    def test_recurring_date_clamps_at_month_end_and_retains_original_day(self):
        snapshot = capture_snapshot(self.user, date(2026, 1, 15), months=3)
        result = calculate_cash_flow(snapshot, {'incomes': [{'amount': '10', 'date': '2026-01-31', 'recurrence': 'monthly'}]})
        self.assertEqual([row['date'] for row in result['daily']], ['2026-01-31', '2026-02-28', '2026-03-31'])

    def test_same_day_income_and_payment_do_not_invent_intraday_shortage(self):
        self.source(amount='1500')
        result = calculate_cash_flow(self.snapshot(), {'incomes': [{'amount': '2000', 'date': '2026-10-20'}]})
        self.assertEqual([row['balance'] for row in result['daily']], [Decimal('1500'), Decimal('1500')])
        self.assertIsNone(result['months'][0]['first_shortage_date'])
        self.assertEqual(result['months'][0]['minimum_daily_cash'], Decimal('1000'))

    def test_known_daily_shortage_precedes_positive_month_end(self):
        self.source(amount='1500')
        result = calculate_cash_flow(self.snapshot(), {'incomes': [{'amount': '2000', 'date': '2026-10-25'}]})
        self.assertEqual(result['months'][0]['closing'], Decimal('1500'))
        self.assertEqual(result['months'][0]['minimum_daily_cash'], Decimal('-500'))
        self.assertEqual(result['months'][0]['first_shortage_date'], '2026-10-20')

    def test_negative_opening_is_visible_even_without_later_movements(self):
        self.account.opening_balance = Decimal('-100')
        self.account.save()
        result = calculate_cash_flow(self.snapshot())
        self.assertEqual(result['months'][0]['first_shortage_date'], CUTOFF.isoformat())
        self.assertEqual(result['months'][0]['minimum_daily_cash'], Decimal('-100'))

    def test_old_monthly_schedule_only_projects_occurrences_after_opening_cutoff(self):
        result = calculate_cash_flow(self.snapshot(), {'incomes': [
            {'id': 'advance', 'amount': '2000', 'date': '2020-01-10', 'recurrence': 'monthly'},
            {'id': 'remainder', 'amount': '3000', 'date': '2020-01-25', 'recurrence': 'monthly'}]})
        self.assertEqual([row['income'] for row in result['months']], [Decimal('3000'), Decimal('5000')])
        self.assertEqual([row['date'] for row in result['daily']], ['2026-10-25', '2026-11-10', '2026-11-25'])

    def test_recurring_reserve_does_not_backfill_past_or_duplicate_captured_reserve(self):
        self.account.reserved_amount = Decimal('100')
        self.account.save()
        result = calculate_cash_flow(self.snapshot(), {'reserves': [
            {'amount': '50', 'date': '2020-01-10', 'recurrence': 'monthly'}]})
        self.assertEqual([row['reserve_requested'] for row in result['months']], [Decimal('100'), Decimal('150')])
        self.assertEqual([row['closing'] for row in result['months']], [Decimal('1000'), Decimal('1000')])


class CashFixture:
    """Reuse the owner fixture and helpers without rerunning inherited tests."""

    setUpTestData = classmethod(CashFlowTests.setUpTestData.__func__)
    source = CashFlowTests.source
    snapshot = CashFlowTests.snapshot
    card = CashFlowTests.card
    card_purchase = CashFlowTests.card_purchase


class CashPlanPeriodAndSummaryTests(CashFixture, TestCase):
    """Month-end cutoffs, legacy snapshots and the headline summary."""

    def test_month_end_cutoff_starts_with_the_following_month(self):
        snapshot = capture_snapshot(self.user, date(2026, 9, 30), months=2)
        self.assertEqual(snapshot['start_month'], '2026-10-01')
        self.assertEqual(snapshot['end_date'], '2026-11-30')
        result = calculate_cash_flow(snapshot)
        self.assertEqual([row['month'] for row in result['months']], ['2026-10', '2026-11'])

    def test_mid_month_cutoff_keeps_its_partial_month(self):
        snapshot = self.snapshot()
        self.assertEqual(snapshot['start_month'], '2026-10-01')
        self.assertEqual(snapshot['end_date'], '2026-11-30')

    def test_legacy_month_end_snapshot_without_start_month_still_calculates(self):
        snapshot = capture_snapshot(self.user, date(2026, 9, 30), months=2)
        legacy = {**snapshot, 'end_date': '2026-10-31'}
        del legacy['start_month']
        result = calculate_cash_flow(legacy)
        self.assertEqual([row['month'] for row in result['months']], ['2026-09', '2026-10'])

    def test_overdue_invoice_after_month_end_cutoff_belongs_to_first_planned_month(self):
        card = self.card(manual=True)
        self.card_purchase(card, amount='300', day=date(2026, 8, 10))
        snapshot = capture_snapshot(self.user, date(2026, 9, 30), months=2)
        self.assertIsNone(snapshot['events'][0]['date'])
        self.assertEqual(snapshot['events'][0]['month'], '2026-10')
        self.assertEqual(calculate_cash_flow(snapshot)['closing'], D('700'))

    def test_summary_reports_final_available_shortage_and_attention_months(self):
        self.source(amount='1500')
        result = calculate_cash_flow(self.snapshot(), {
            'incomes': [{'amount': '2000', 'date': '2026-10-25'}],
            'reserves': [{'amount': '5000', 'date': '2026-11-10'}],
        })
        summary = result['summary']
        self.assertEqual(summary['final_month'], date(2026, 11, 1))
        self.assertEqual(summary['closing'], D('1500'))
        self.assertEqual(summary['available'], D('0'))
        self.assertEqual(summary['first_shortage_date'], '2026-10-20')
        self.assertEqual(summary['lowest_daily_cash'], D('-500'))
        self.assertEqual(summary['attention_months'], [date(2026, 11, 1)])
        self.assertFalse(summary['incomplete_daily'])

    def test_capture_skips_unselected_card_history(self):
        other_bank = BankAccount.objects.create(user=self.user, bank=self.bank, name='Other', currency='BRL',
                                                opening_balance='0', opening_date=date(2026, 1, 1))
        card = CreditCard.objects.create(user=self.user, account=other_bank, name='Other card', closing_day=24, due_day=31)
        self.card_purchase(card, amount='300', day=date(2026, 10, 10))
        snapshot = self.snapshot(account_ids=[self.account.pk])
        self.assertEqual(snapshot['events'], [])


class CashCaptureReferenceTests(CashFixture, TestCase):
    def test_reference_is_owner_bound_reusable_and_pruned(self):
        from sandbox.cash_captures import RETAIN_PER_USER, load_capture, store_capture
        from sandbox.models import CashCapture
        snapshot = self.snapshot()
        token = store_capture(self.user, snapshot)
        self.assertEqual(load_capture(token, self.user), snapshot)
        self.assertEqual(store_capture(self.user, snapshot) and CashCapture.objects.filter(user=self.user).count(), 1)
        with self.assertRaises(ValidationError):
            load_capture(token, self.other)
        with self.assertRaises(ValidationError):
            load_capture(token[:-1] + ('a' if token[-1] != 'a' else 'b'), self.user)
        for index in range(RETAIN_PER_USER + 2):
            store_capture(self.user, {**snapshot, 'captured_at': f'2026-10-15T00:00:{index:02d}+00:00'})
        self.assertEqual(CashCapture.objects.filter(user=self.user).count(), RETAIN_PER_USER)
        with self.assertRaises(ValidationError):
            load_capture(token, self.user)


class CashCaptureOwnershipTests(CashFixture, TestCase):
    def test_foreign_transaction_instrument_or_category_rejects_capture(self):
        item = self.source(amount='50')
        foreign_bank = Bank.objects.create(user=self.other, name='Private bank')
        foreign = BankAccount.objects.create(user=self.other, bank=foreign_bank, name='Private account', currency='BRL')
        foreign_card = CreditCard.objects.create(user=self.other, account=foreign, name='Private card', closing_day=24, due_day=31)
        foreign_category = Category.objects.create(user=self.other, name='Private category')
        for values in ({'bank_account': foreign}, {'category': foreign_category},
                       {'bank_account': None, 'payment_channel': 'CREDIT_CARD', 'credit_card': foreign_card}):
            with self.subTest(values=sorted(values)):
                Transaction.objects.filter(pk=item.pk).update(**values)
                with self.assertRaises(ValidationError):
                    self.snapshot()
                Transaction.objects.filter(pk=item.pk).update(bank_account=self.account, category=self.category,
                                                              payment_channel='ACCOUNT', credit_card=None)
        self.assertEqual(self.snapshot()['events'][0]['amount'], '50.00')
