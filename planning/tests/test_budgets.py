# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Category limit validation (``CategoryBudget``, ``CategoryBudgetForm`` and the category hook).

Package 4.5 removed ``budget_progress`` and ``copy_previous_budgets``. Their
cases are covered by ``queries/tests/test_plan_month.py`` (subcategories,
currencies and missing rates of a limit), ``queries/tests/test_payment_basis.py``
(installments), ``queries/tests/test_spending_equality.py`` (splits) and
``planning/tests/test_plan_settings.py`` (a limit "from this month on"
replaces the copy of the previous month).
"""

from datetime import date
from django.core.exceptions import ValidationError
from categories.models import Category
from planning.forms import CategoryBudgetForm
from planning.models import CategoryBudget
from planning.services import validate_budget_category_change
from planning.tests.fixtures import PlanningFixture


class BudgetTests(PlanningFixture):
    def test_category_move_or_income_reclassification_cannot_invalidate_limits(self):
        independent = Category.objects.create(user=self.user, name='Movable budget category')
        for category in [self.category, independent]:
            CategoryBudget.objects.create(user=self.user, category=category, month=self.month, currency='BRL', amount='100')
        independent.name = 'Renamed budget category'
        with self.assertNumQueries(1):
            validate_budget_category_change(independent)
        independent.parent_category = self.category
        with self.assertRaises(ValidationError) as error:
            validate_budget_category_change(independent)
        self.assertIn('parent_category', error.exception.message_dict)
        independent.parent_category = None
        independent.transaction_type = 'INCOME'
        with self.assertRaises(ValidationError) as error:
            validate_budget_category_change(independent)
        self.assertIn('transaction_type', error.exception.message_dict)


    def test_hierarchy_overlap_rejected_but_other_month_currency_allowed(self):
        # A single-month limit (end_month = month), as migration 0003 leaves the old rows.
        CategoryBudget.objects.create(user=self.user, category=self.category, month=self.month, end_month=self.month,
                                      currency='BRL', amount='200')
        form = CategoryBudgetForm({'month': self.month.strftime('%Y-%m'), 'category': self.child.pk, 'currency': 'BRL', 'amount': '300'}, user=self.user)
        self.assertFalse(form.is_valid())
        self.assertIn('category', form.errors)
        for currency, month in [('USD', self.month), ('BRL', date(2027, 3, 1))]:
            item = CategoryBudget(user=self.user, category=self.child, month=month, currency=currency, amount='50')
            item.full_clean()
            item.save()

    def test_ownership_income_and_invalid_month_rejected(self):
        income = Category.objects.create(user=self.user, name='Planning income', transaction_type='INCOME')
        for category in [self.private_category, income]:
            form = CategoryBudgetForm({'month': self.month.strftime('%Y-%m'), 'category': category.pk, 'currency': 'BRL', 'amount': '100'}, user=self.user)
            self.assertFalse(form.is_valid())
        form = CategoryBudgetForm({'month': 'bad-month', 'category': self.category.pk, 'currency': 'BRL', 'amount': '-1'}, user=self.user)
        self.assertFalse(form.is_valid())
        self.assertEqual(form['month'].value(), 'bad-month')
        self.assertNotEqual(form.fields['month'].widget.attrs.get('type'), 'month')

    def _edit(self, budget, month):
        data = {'month': month.strftime('%Y-%m'), 'category': budget.category_id, 'currency': budget.currency,
                'amount': str(budget.amount)}
        return CategoryBudgetForm(data, user=self.user, instance=budget)

    def test_editing_the_month_of_a_single_month_limit_moves_its_last_month(self):
        # Migration 0003 gives every old row end_month = month.
        october, november, september = date(2026, 10, 1), date(2026, 11, 1), date(2026, 9, 1)
        for month in [november, september]:
            budget = CategoryBudget.objects.create(user=self.user, category=self.category, month=october,
                                                   end_month=october, currency='BRL', amount='100')
            form = self._edit(budget, month)
            self.assertTrue(form.is_valid(), form.errors)
            form.save()
            budget.refresh_from_db()
            self.assertEqual((budget.month, budget.end_month), (month, month))
            budget.delete()

    def test_editing_an_open_limit_keeps_it_open(self):
        budget = CategoryBudget.objects.create(user=self.user, category=self.category, month=date(2026, 10, 1),
                                               currency='BRL', amount='100')
        form = self._edit(budget, date(2026, 12, 1))
        self.assertTrue(form.is_valid(), form.errors)
        form.save()
        budget.refresh_from_db()
        self.assertEqual((budget.month, budget.end_month), (date(2026, 12, 1), None))

    def test_a_range_error_shows_on_the_month_field(self):
        budget = CategoryBudget.objects.create(user=self.user, category=self.category, month=date(2026, 10, 1),
                                               end_month=date(2026, 11, 1), currency='BRL', amount='100')
        form = self._edit(budget, date(2027, 1, 1))
        self.assertFalse(form.is_valid())
        self.assertIn('month', form.errors)
        budget.refresh_from_db()
        self.assertEqual((budget.month, budget.end_month), (date(2026, 10, 1), date(2026, 11, 1)))

    def test_the_old_edit_page_redirects_to_edit_plan_and_writes_nothing(self):
        # Package 4.3a replaces the old budget editor with Edit plan
        # (decision D4-13); an old POST is a 302 and changes no row.
        from django.urls import reverse
        october = date(2026, 10, 1)
        budget = CategoryBudget.objects.create(user=self.user, category=self.category, month=october,
                                               end_month=october, currency='BRL', amount='100')
        self.client.force_login(self.user)
        response = self.client.post(reverse('planning:budget_update', args=[budget.pk]), {
            'month': '2026-11', 'category': self.category.pk, 'currency': 'BRL', 'amount': '100'})
        self.assertEqual((response.status_code, response['Location']), (302, reverse('planning:edit')))
        budget.refresh_from_db()
        self.assertEqual((budget.month, budget.end_month), (october, october))
