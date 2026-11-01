"""Chart tables expose the same owned amounts and the omitted category share."""
from datetime import date
from decimal import Decimal
from html import unescape
import re
from unittest.mock import patch

from django.urls import reverse
from categories.models import Category
from dashboard.tests.fixtures import DashboardFixture


def numeric_cells(section):
    cells = re.findall(r'<td>([^<]*)</td>', section)
    return [Decimal(unescape(value).replace('\xa0', '').replace('.', '').replace(',', '.'))
            for value in cells if re.fullmatch(r'[\d.,\s\xa0-]+', unescape(value))]


@patch('django.utils.timezone.localdate', return_value=date(2026, 10, 20))
class ChartEvidenceTests(DashboardFixture):
    def test_categories_show_proportional_top_six_and_reconcilable_remainder(self, today):
        for index in range(1, 9):
            category = Category.objects.create(user=self.user, name=f'Category {index}', transaction_type='EXPENSE')
            self.transaction(category=category, date=date(2026, 10, 15), amount=Decimal(index * 10))
        response = self.client.get(reverse('analytics:index'))
        self.assertEqual(len(response.context['expense_categories']), 6)
        self.assertEqual(response.context['expense_categories_other']['total'], Decimal('30'))
        self.assertEqual(response.context['expense_category_total'], Decimal('360'))
        content = response.content.decode()
        category_table = content.split('id="category-data-table"', 1)[1].split('</details>', 1)[0]
        displayed_amounts = numeric_cells(category_table.split('<tbody>', 1)[1].split('</tbody>', 1)[0])
        self.assertEqual(displayed_amounts, [Decimal(value) for value in ('80', '70', '60', '50', '40', '30', '30')])
        self.assertEqual(sum(displayed_amounts), Decimal('360'))
        bars = [Decimal(value) for value in re.findall(r'style="width: ([\d.]+)%"', content)]
        self.assertEqual(len(bars), 6)
        self.assertLess(bars[0], 23)  # 80/360, not a normalized 100% leading bar.
        self.assertGreater(bars[0], 22)
        self.assertIn('Other categories (2)', content)
        self.assertIn('share of positive category totals', content)

    def test_balance_and_cashflow_tables_keep_distinct_values_and_period_basis(self, today):
        self.transaction(date=date(2026, 10, 15), amount='40')
        self.transaction(date=date(2026, 10, 25), amount='10')
        response = self.client.get(reverse('analytics:index'))
        content = response.content.decode()
        balance_table = content.split('id="balance-data-table"', 1)[1].split('</details>', 1)[0]
        cashflow_table = content.split('id="cashflow-data-table"', 1)[1].split('</details>', 1)[0]
        expected_balances = [row['closing_balance'] for row in response.context['evolution']['months']]
        self.assertEqual(numeric_cells(balance_table), expected_balances)
        expected_flows = [row[key] for row in response.context['evolution']['months']
                          for key in ('income', 'expenses', 'investments', 'withdrawals', 'balance')]
        self.assertEqual(numeric_cells(cashflow_table), expected_flows)
        self.assertIn('Recorded + remaining plan', balance_table)
        self.assertIn('Projected', balance_table)
        self.assertIn('press Ctrl over a mark', content)

        shifted = self.client.get(reverse('analytics:index'), {'charts_offset': '-2'},
                                  HTTP_HX_REQUEST='true', HTTP_HX_TARGET='reports-charts')
        shifted_table = shifted.content.decode().split('id="balance-data-table"', 1)[1].split('</details>', 1)[0]
        current_row = re.search(r'<tr><th scope="row">October 2026</th>(.*?)</tr>', shifted_table, re.S).group(1)
        anchor_row = re.search(r'<tr><th scope="row">August 2026</th>(.*?)</tr>', shifted_table, re.S).group(1)
        self.assertIn('Recorded + remaining plan', current_row)
        self.assertNotIn('remaining plan', anchor_row)
        self.assertIn('Recorded', anchor_row)
