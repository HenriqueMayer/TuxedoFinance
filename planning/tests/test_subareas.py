# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
from datetime import date
from decimal import Decimal
from html.parser import HTMLParser
from unittest.mock import PropertyMock, patch

from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import translation

from banking.models import BankMovement
from investments.appearance import save_position_appearance
from investments.models import Asset, Investment, InvestmentProduct
from planning.forms import GoalAllocationForm, GoalCreationForm, AttentionSettingsForm
from planning.models import SignalSettings
from planning.services import goal_progress
from planning.tests.fixtures import PlanningFixture


class ProgressValues(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.values = []
        self.feed(html)

    def handle_starttag(self, tag, attributes):
        if tag == 'progress':
            self.values.append(dict(attributes)['value'])


class PlanningSubareaTests(PlanningFixture):
    def setUp(self):
        self.client.force_login(self.user)

    def test_review_groups_keep_all_fields_and_invalid_disabled_rule_settings(self):
        # Attention settings (package 4.3a) own the Plan rules only.
        form = AttentionSettingsForm(user=self.user)
        names = [field.name for group in form.review_groups
                 for field in [group['enabled'], group['threshold']] if field is not None]
        self.assertCountEqual(names, form.fields)
        self.assertEqual(len(names), len(set(names)))
        path = reverse('planning:attention_settings')
        response = self.client.post(path, {'forecast_days': '99', 'budgetoverspend_enabled': 'on'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['form']['forecast_days'].value(), '99')
        self.assertFalse(response.context['form']['futurecashshortage_enabled'].value())
        self.assertContains(response, 'value="99"')
        self.assertContains(response, 'role="alert"')
        for name in names:
            self.assertContains(response, f'name="{name}"', count=1)
        self.assertFalse(SignalSettings.objects.filter(user=self.user).exists())
        self.assertRedirects(self.client.post(path, {'forecast_days': '45', 'budgetoverspend_enabled': 'on'}),
                             reverse('planning:index'), fetch_redirect_response=False)
        settings = SignalSettings.objects.get(user=self.user)
        self.assertEqual((settings.forecast_days, settings.duplicate_days, settings.subscription_increase_percent,
                          settings.duplicates_enabled), (45, 3, Decimal('10.00'), True))

    def test_cash_source_names_stay_short_but_disambiguate_same_named_assets(self):
        self.asset.name = self.product.name
        self.asset.save(update_fields=['name'])
        key = f'pot:{self.product.pk}:{self.asset.pk}'
        choices = dict(GoalCreationForm(user=self.user).fields['source'].choices)
        self.assertEqual(choices[key], f'💰 {self.product.name} · {self.bank.name} · BRL 500.00')
        self.assertEqual(choices[f'account:{self.account.pk}'], f'{self.account.name} · {self.bank.name} · BRL 1000.00')
        duplicate = Asset.objects.create(user=self.user, name=self.product.name, code='SECOND-CASH',
            currency='BRL', asset_class='LIQUIDITY', valuation_mode='MONETARY', opening_balance='25',
            opening_product=self.product, opening_date=date(2020, 1, 1))
        choices = dict(GoalCreationForm(user=self.user).fields['source'].choices)
        self.assertIn(f'({self.asset.code})', choices[key])
        self.assertIn(f'({duplicate.code})', choices[f'pot:{self.product.pk}:{duplicate.pk}'])

    def test_reservation_choices_use_position_identity_without_changing_sources(self):
        second = InvestmentProduct.objects.create(user=self.user, bank=self.bank,
            name='Another reserve', purpose='MONTHLY_CASH')
        Investment.objects.create(user=self.user, product=second, asset=self.asset,
            kind='YIELD', amount='25', date=self.today)
        initial = list(GoalCreationForm(user=self.user).fields['source'].choices)
        save_position_appearance(self.user, self.product, self.asset, 'reserve')
        save_position_appearance(self.user, second, self.asset, 'home')
        goal = self.goal()
        expected = {
            f'pot:{self.product.pk}:{self.asset.pk}': f'🛟 {self.asset.name} · {self.product.name} · {self.bank.name} · BRL 500.00',
            f'pot:{second.pk}:{self.asset.pk}': f'🏠 {self.asset.name} · {second.name} · {self.bank.name} · BRL 25.00',
            f'account:{self.account.pk}': f'{self.account.name} · {self.bank.name} · BRL 1000.00',
        }
        for form in (GoalCreationForm(user=self.user), GoalAllocationForm(user=self.user, goal=goal)):
            with self.subTest(form=type(form).__name__):
                choices = list(form.fields['source'].choices)
                self.assertEqual([key for key, _ in choices], [key for key, _ in initial])
                self.assertEqual(dict(choices), {**dict(initial), **expected})
                self.assertNotIn(f'account:{self.private_account.pk}', dict(choices))
        self.assertFalse(BankMovement.objects.exists())

    def test_progress_attributes_accept_decimal_context_without_localizing_machine_values(self):
        goal = self.goal(target_amount='400')
        self.reserve(goal=goal, amount='3')
        row = goal_progress(self.user)[0]
        # The current service intentionally rounds percentages to integers.
        # The reusable presentation must also accept a future decimal context.
        row['percent'] = Decimal('0.75')
        with translation.override('pt-br'):
            summary = render_to_string('planning/_goal_summary.html', {'row': row, 'USER_DATE_FORMAT': 'd/m/Y'})
            with patch('planning.views.goals.GoalRow.percent', new_callable=PropertyMock,
                       return_value=Decimal('0.75')):
                response = self.client.get(reverse('planning:goals'))
        for html in [summary, response.content.decode()]:
            self.assertEqual(ProgressValues(html).values, ['0.75'])

    def test_standalone_reservation_identifies_its_goal_and_retains_bound_amount(self):
        goal = self.goal('A named target', target_amount='2000')
        path = reverse('planning:allocation_create', args=[goal.pk])
        response = self.client.post(path, {'source': f'account:{self.account.pk}', 'amount': '1000.01'})
        self.assertContains(response, 'A named target')
        self.assertContains(response, 'value="1000.01"')
        self.assertContains(response, 'role="alert"')
        self.assertFalse(goal.allocations.exists())
