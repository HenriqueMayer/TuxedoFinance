# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
from datetime import date
from decimal import Decimal
from unittest.mock import patch

from django.urls import reverse

from accounts.models import UserPreference
from banking.models import BankMovement
from planning.forms import GoalAllocationForm, GoalCreationForm
from planning.models import CategoryBudget, FinancialGoal, GoalAllocation, SignalDecision
from planning.services import goal_sources
from planning.tests.fixtures import PlanningFixture


class PlanningWorkspaceUXTests(PlanningFixture):
    def setUp(self):
        self.client.force_login(self.user)

    def payload(self, **changes):
        return {'name': 'Connected target', 'target_amount': '2000', 'currency': 'BRL',
            'reserve_now': 'on', 'source': f'account:{self.account.pk}', 'reserved_amount': '200', **changes}

    def test_overview_exposes_owned_limits_goals_and_plan_tabs(self):
        CategoryBudget.objects.create(user=self.user, category=self.category, month=self.month, amount='100', currency='BRL')
        self.goal()
        FinancialGoal.objects.create(user=self.other, name='Private target', target_amount='100', currency='BRL')
        response = self.client.get(reverse('planning:index'))
        self.assertEqual(len(response.context['plan'].limits), 1)
        self.assertContains(response, 'data-plan-limits')
        for name in ['planning:goals', 'planning:edit', 'planning:attention_settings']:
            self.assertContains(response, reverse(name))
        self.assertNotContains(response, reverse('sandbox:simulation'))
        self.assertNotContains(response, 'Private target')

    def test_edit_plan_keeps_its_selected_month(self):
        for route in ('planning:budgets', 'planning:index'):
            with self.subTest(route=route):
                response = self.client.get(reverse(route), {'month': '2024-03'}, follow=True)
                self.assertContains(response, reverse('planning:edit') + '?month=2024-03')

    def test_edit_plan_cancel_keeps_its_month_even_on_invalid_post(self):
        path = reverse('planning:edit')
        expected = reverse('planning:index') + '?month=2024-02'
        response = self.client.get(path, {'month': '2024-02'})
        self.assertEqual(response.context['cancel_url'], expected)
        response = self.client.post(path, {'month': '2024-02', 'target_amount': '-1', 'target_currency': 'BRL',
            'target_scope': 'forward', 'limit_scope': 'forward', 'limits-TOTAL_FORMS': '1',
            'limits-INITIAL_FORMS': '0', 'contributions-TOTAL_FORMS': '0', 'contributions-INITIAL_FORMS': '0'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['cancel_url'], expected)
        self.assertEqual(response.context['form']['target_amount'].value(), '-1')
        origin = reverse('planning:index') + '?month=2024-02'
        response = self.client.get(path, {'month': '2024-02', 'next': origin})
        self.assertEqual(response.context['cancel_url'], origin)

    def test_unavailable_reservation_source_is_rendered_but_cannot_be_funded(self):
        allocation = self.reserve(amount='100', bank_account=None, product=self.product, asset=self.asset)
        with patch('planning.forms.goal_sources', return_value={}):
            form = GoalAllocationForm(user=self.user, goal=allocation.goal, instance=allocation)
            self.assertIn((allocation.source_key, allocation.source_label), list(form.fields['source'].widget.choices))
            self.assertIn(f'value="{allocation.source_key}" selected', form['source'].as_widget())
            bound = GoalAllocationForm({'source': allocation.source_key, 'amount': '200'}, user=self.user, goal=allocation.goal, instance=allocation)
            self.assertFalse(bound.is_valid())
            self.assertIn('source', bound.errors)
        allocation.refresh_from_db()
        self.assertEqual(allocation.amount, Decimal('100'))
        self.assertFalse(BankMovement.objects.exists())

    def test_goal_and_real_bank_or_pot_reservation_save_in_one_native_submission(self):
        for source in [f'account:{self.account.pk}', f'pot:{self.product.pk}:{self.asset.pk}']:
            response = self.client.post(reverse('planning:goal_create'), self.payload(name=source, source=source))
            goal = FinancialGoal.objects.get(name=source)
            self.assertRedirects(response, reverse('planning:goal_detail', args=[goal.pk]))
            self.assertEqual(goal.allocations.get().amount, Decimal('200'))
        self.assertEqual(BankMovement.objects.count(), 0)
        self.account.refresh_from_db()
        self.assertEqual(self.account.opening_balance, Decimal('1000'))

    def test_goal_creation_rolls_back_when_capacity_changes_at_commit(self):
        exhausted = goal_sources(self.user)
        exhausted[f'account:{self.account.pk}']['balance'] = Decimal('0')
        with patch('planning.services.goal_sources', return_value=exhausted):
            response = self.client.post(reverse('planning:goal_create'), self.payload())
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'reservation exceeds')
        self.assertContains(response, 'value="200"')
        self.assertFalse(FinancialGoal.objects.filter(name='Connected target').exists())
        self.assertFalse(GoalAllocation.objects.exists())

    def test_invalid_and_foreign_reservations_do_not_leave_a_target(self):
        for overrides in [{'reserved_amount': '1500'}, {'source': f'account:{self.private_account.pk}'}, {'source': '', 'reserved_amount': ''}]:
            response = self.client.post(reverse('planning:goal_create'), self.payload(**overrides))
            self.assertEqual(response.status_code, 200)
            self.assertContains(response, 'role="alert"')
            self.assertFalse(FinancialGoal.objects.filter(name='Connected target').exists())
        self.assertFalse(GoalAllocation.objects.exists())

    def test_unchecked_reservation_ignores_inactive_controls_and_safe_origin_returns(self):
        origin = reverse('planning:goals') + '?archived=1#goals'
        response = self.client.post(reverse('planning:goal_create'), self.payload(reserve_now='', source='foreign', reserved_amount='invalid', next=origin))
        self.assertRedirects(response, origin)
        self.assertFalse(GoalAllocation.objects.exists())
        self.assertEqual(FinancialGoal.objects.get().target_amount, Decimal('2000'))
        response = self.client.post(reverse('planning:goal_create'), self.payload(name='Unsafe origin', reserve_now='', next='//external.example/path'))
        goal = FinancialGoal.objects.get(name='Unsafe origin')
        self.assertRedirects(response, reverse('planning:goal_detail', args=[goal.pk]))

    def test_source_choices_report_remaining_shared_capacity(self):
        self.reserve(amount='250')
        response = self.client.get(reverse('planning:goal_create'))
        self.assertContains(response, 'BRL 750.00')
        self.assertNotContains(response, 'Private cash')
        self.assertFalse(response.context['form']['reserve_now'].value())

    def test_creation_and_standalone_reservation_show_the_same_remaining_capacity(self):
        self.reserve(amount='250')
        self.reserve(amount='100', bank_account=None, product=self.product, asset=self.asset)
        goal = self.goal('Next goal')
        created = GoalCreationForm(user=self.user)
        standalone = GoalAllocationForm(user=self.user, goal=goal)
        self.assertEqual(created.fields['source'].choices, standalone.fields['source'].choices)
        choices = dict(standalone.fields['source'].choices)
        self.assertIn('BRL 750.00', choices[f'account:{self.account.pk}'])
        self.assertIn('BRL 400.00', choices[f'pot:{self.product.pk}:{self.asset.pk}'])
        # A manual reserve already describes this cash; it is not deducted again.
        self.assertFalse(BankMovement.objects.exists())

    def test_editing_capacity_excludes_its_saved_claim_but_keeps_other_goals(self):
        self.reserve(amount='250')
        edited = self.reserve(amount='100')
        form = GoalAllocationForm(user=self.user, goal=edited.goal, instance=edited)
        self.assertIn('BRL 750.00', dict(form.fields['source'].choices)[edited.source_key])
        bound = GoalAllocationForm({'source': edited.source_key, 'amount': '750.01'},
                                   user=self.user, goal=edited.goal, instance=edited)
        self.assertFalse(bound.is_valid())
        self.assertIn('Available: BRL 750.00', str(bound.errors))
        self.assertEqual(bound['amount'].value(), '750.01')
        edited.refresh_from_db()
        self.assertEqual(edited.amount, Decimal('100'))
        self.assertFalse(BankMovement.objects.exists())

    def test_goal_summary_uses_the_preferred_date_independently_of_language(self):
        goal = self.goal(target_date=date(2031, 12, 24))
        preference = UserPreference.for_user(self.user)
        self.client.cookies['django_language'] = 'pt-br'
        for order, expected, other in [('DMY', '24/12/2031', '12/24/2031'), ('MDY', '12/24/2031', '24/12/2031')]:
            preference.date_format = order
            preference.save(update_fields=['date_format'])
            response = self.client.get(reverse('planning:goal_detail', args=[goal.pk]))
            self.assertContains(response, expected)
            self.assertNotContains(response, other)

    def test_reservation_sources_open_the_exact_owned_balance_without_editing_it(self):
        goal = self.goal()
        self.reserve(goal=goal)
        self.reserve(goal=goal, amount='100', bank_account=None, product=self.product, asset=self.asset)
        sources = goal_sources(self.user)
        bank_url = reverse('banking:detail', args=[self.bank.pk]) + f'#account-row-{self.account.pk}'
        pot_url = reverse('investments:position_detail', args=[self.product.pk, self.asset.pk])
        self.assertEqual(sources[f'account:{self.account.pk}']['url'], bank_url)
        self.assertEqual(sources[f'pot:{self.product.pk}:{self.asset.pk}']['url'], pot_url)
        response = self.client.get(reverse('planning:goal_detail', args=[goal.pk]))
        self.assertContains(response, f'href="{bank_url}" hx-swap="innerHTML show:none"')
        self.assertContains(response, f'href="{pot_url}"')
        self.assertEqual(self.client.get(pot_url).status_code, 200)
        self.assertNotIn(f'account:{self.private_account.pk}', sources)
        self.assertFalse(BankMovement.objects.exists())

    def test_attention_settings_and_reviews_keep_the_validated_origin(self):
        CategoryBudget.objects.create(user=self.user, category=self.category, month=self.month, amount='10', currency='BRL')
        self.expense(amount='50.00')
        origin = reverse('planning:index') + f'?month={self.month:%Y-%m}'
        settings_url = reverse('planning:attention_settings')
        payload = {'budgetoverspend_enabled': 'on', 'futurecashshortage_enabled': 'on', 'goalbehind_enabled': 'on',
                   'forecast_days': '30', 'next': origin}
        response = self.client.get(settings_url, {'next': origin})
        self.assertEqual(response.context['cancel_url'], origin)
        response = self.client.post(settings_url, {**payload, 'forecast_days': '99'})
        self.assertEqual(response.context['return_url'], origin)
        self.assertEqual(response.context['form']['forecast_days'].value(), '99')
        self.assertRedirects(self.client.post(settings_url, payload), origin)
        response = self.client.get(origin)
        key = next(item.key for item in response.context['attention'].items if item.kind == 'budgetoverspend')
        review_url = reverse('planning:attention_review')
        self.assertRedirects(self.client.post(review_url, {'key': key, 'action': 'ACK', 'next': origin}), origin)
        self.assertTrue(SignalDecision.objects.filter(user=self.user, key=key).exists())
        self.assertRedirects(self.client.post(review_url, {'key': key, 'action': 'REOPEN', 'next': origin}), origin)
        self.assertFalse(SignalDecision.objects.filter(user=self.user, key=key).exists())
        self.assertRedirects(self.client.post(settings_url, {**payload, 'next': '//outside.example/'}),
                             reverse('planning:index'))
        self.assertRedirects(self.client.post(review_url, {'key': key, 'action': 'DISMISS',
                                                           'next': 'https://outside.example/'}), origin)
        self.assertFalse(BankMovement.objects.exists())
