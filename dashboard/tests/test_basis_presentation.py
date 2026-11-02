# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Spending-basis presentation in Analytics and Home (design 2.2, sections 3 and 4.2).

The spending basis selects the month of a card purchase. On the payment
basis, the purchase counts in the month its invoice is due; on the statement
basis, it counts in its statement month. Home always uses the payment basis.
Analytics uses the payment basis by default and offers ``?basis=statement``.

These tests cover markup, links, captions, help and translations. The amounts
of each basis belong to ``test_spending_basis``. Fixtures use a fixed clock and
call ``sync_user_ledger`` after ORM writes.
"""
from datetime import date, datetime, timezone as dt_timezone
from decimal import Decimal
from html.parser import HTMLParser
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from django.template.loader import render_to_string
from django.test import RequestFactory
from django.urls import reverse
from django.utils import translation

from dashboard.tests.fixtures import DashboardFixture
from transactions.services import sync_user_ledger


TODAY = date(2026, 9, 20)
CURSORS = ('month', 'charts_offset', 'instrument_month', 'installment_month')


class _Elements(HTMLParser):
    """Collect start tags with their attributes, in document order."""

    def __init__(self):
        super().__init__()
        self.elements = []

    def handle_starttag(self, tag, attrs):
        self.elements.append((tag, dict(attrs)))

    handle_startendtag = handle_starttag


def elements(html, tag=None, **required):
    parser = _Elements()
    parser.feed(html)
    return [attrs for name, attrs in parser.elements
            if (tag is None or name == tag)
            and all(attrs.get(key) == value if value is not True else key in attrs
                    for key, value in required.items())]


def query(url):
    return parse_qs(urlsplit(url).query, keep_blank_values=True)


@patch('django.utils.timezone.localdate', return_value=TODAY)
class AnalyticsBasisControlTests(DashboardFixture):
    def analytics(self, params=None, **headers):
        return self.client.get(reverse('analytics:index'), params or {}, **headers)

    def test_form_is_a_live_native_get_with_one_checked_radio(self, localdate):
        for value, checked in ((None, 'payment'), ('payment', 'payment'), ('statement', 'statement'),
                               ('STATEMENT', 'statement'), ('', 'payment'), ('bogus', 'payment')):
            with self.subTest(basis=value):
                response = self.analytics({} if value is None else {'basis': value})
                self.assertEqual(response.status_code, 200)
                html = response.content.decode()
                [form] = elements(html, 'form', id='analytics-basis')
                self.assertEqual(form['method'], 'get')
                self.assertEqual(form['action'], reverse('analytics:index'))
                self.assertEqual(form['autocomplete'], 'off')
                self.assertEqual(form['data-live-results'], 'finance-analytics-results')
                self.assertEqual(form['hx-boost'], 'false')
                for key in ('data-live-filters', 'data-analytics-criteria'):
                    self.assertIn(key, form)
                radios = elements(html, 'input', name='basis')
                self.assertEqual([radio['value'] for radio in radios], ['payment', 'statement'])
                self.assertEqual([radio['value'] for radio in radios if 'checked' in radio], [checked])
                for radio in radios:
                    self.assertEqual(radio['type'], 'radio')
                    self.assertEqual(radio['data-live-default'], 'payment')
                    self.assertIn('data-live-change', radio)
                self.assertContains(response, '<legend class="field-label">Count expenses by</legend>', html=True)
                self.assertEqual(len(elements(html, 'button', type='submit', **{'data-live-submit': True})), 1)

    def test_hidden_cursors_follow_the_query_and_absent_values_are_disabled(self, localdate):
        response = self.analytics({'month': '2026-08', 'installment_month': 'ALL', 'basis': 'statement'})
        cursors = elements(response.content.decode(), 'input', **{'data-analytics-cursor': True})
        self.assertEqual([field['name'] for field in cursors], list(CURSORS))
        by_name = {field['name']: field for field in cursors}
        self.assertEqual(by_name['month']['value'], '2026-08')
        self.assertEqual(by_name['installment_month']['value'], 'ALL')
        self.assertNotIn('disabled', by_name['month'])
        self.assertNotIn('disabled', by_name['installment_month'])
        for name in ('charts_offset', 'instrument_month'):
            self.assertIn('disabled', by_name[name])
            self.assertEqual(by_name[name]['value'], '')
        for field in cursors:
            self.assertEqual(field['type'], 'hidden')

    def test_results_wrapper_holds_both_islands_and_partials_omit_the_form(self, localdate):
        html = self.analytics().content.decode()
        start = html.index('id="finance-analytics-results"')
        form = html.index('id="analytics-basis"')
        self.assertLess(form, start, 'The form must stay outside the replaced results.')
        results = html[start:]
        self.assertIn('id="finance-monthly-analysis"', results)
        self.assertIn('id="reports-charts"', results)
        self.assertNotIn('id="analytics-basis"', results)
        for target in ('finance-monthly-analysis', 'reports-charts'):
            with self.subTest(target=target):
                partial = self.analytics({'basis': 'statement'}, HTTP_HX_REQUEST='true', HTTP_HX_TARGET=target)
                self.assertContains(partial, f'id="{target}"')
                self.assertNotContains(partial, 'id="analytics-basis"')
                self.assertNotContains(partial, 'id="finance-analytics-results"')

    def test_every_cursor_link_family_keeps_the_statement_basis(self, localdate):
        response = self.analytics({'basis': 'statement', 'month': '2026-08', 'charts_offset': '-1',
                                   'instrument_month': '2026-08', 'installment_month': '2026-08'})
        links = elements(response.content.decode(), 'a', **{'data-analytics-param': True})
        identifiers = {link.get('id') for link in links}
        for expected in ('analytics-month-previous', 'analytics-month-next', 'analytics-month-current',
                         'report-balance-previous', 'report-balance-next', 'report-balance-today',
                         'instrument-previous', 'instrument-next', 'instrument-current', 'instrument-all',
                         'installment-previous', 'installment-next', 'installment-current', 'installment-all'):
            self.assertIn(expected, identifiers)
        for link in links:
            for attribute in ('href', 'hx-get'):
                if attribute in link:
                    with self.subTest(link=link.get('id'), attribute=attribute):
                        self.assertEqual(query(link[attribute]).get('basis'), ['statement'])

    def test_payment_links_carry_no_basis_and_home_shortcut_has_none(self, localdate):
        response = self.analytics({'month': '2026-08'})
        for link in elements(response.content.decode(), 'a', **{'data-analytics-param': True}):
            self.assertNotIn('basis', query(link['href']))
        home = self.client.get(reverse('dashboard:index'), {'month': '2026-08', 'basis': 'statement'})
        self.assertContains(home, 'href="/analytics/?month=2026-08"')

    def test_captions_and_help_follow_the_basis(self, localdate):
        self.transaction(date=date(2026, 9, 5), amount=Decimal('20.00'))
        sync_user_ledger(self.user)
        variants = {
            'payment': ('By payment month', 'Activity by payment month; bank closing balances follow payment due dates.',
                        'Card purchases count in the month their invoice is due.',
                        'Card expenses follow their invoice due month.'),
            'statement': ('By statement month', 'Activity by statement month; bank closing balances follow payment due dates.',
                          'Card purchases count in their statement month.',
                          'Card expenses follow their statement month.'),
        }
        for basis, texts in variants.items():
            with self.subTest(basis=basis):
                response = self.analytics({'basis': basis})
                self.assertEqual(response.context['spending_basis'], basis)
                self.assertContains(response, f'Recorded through today · BRL · {texts[0]}')
                for text in texts[1:]:
                    self.assertContains(response, text)
                other = variants['statement' if basis == 'payment' else 'payment']
                for text in other:
                    self.assertNotContains(response, text)
                self.assertContains(response, 'Bank closing balances follow payment due dates.')
                self.assertNotContains(response, '<th scope="col">Basis</th>', html=True)
                self.assertContains(response, '<th scope="col">Evidence</th>', count=2, html=True)
                self.assertContains(response, 'Income, balances and investments are the same on both bases.')

    def test_island_partials_render_the_requested_basis(self, localdate):
        self.transaction(date=date(2026, 9, 5), amount=Decimal('20.00'))
        sync_user_ledger(self.user)
        monthly = self.analytics({'basis': 'statement'}, HTTP_HX_REQUEST='true',
                                 HTTP_HX_TARGET='finance-monthly-analysis')
        self.assertContains(monthly, 'By statement month')
        self.assertContains(monthly, 'Card purchases count in their statement month.')
        reports = self.analytics({'basis': 'statement'}, HTTP_HX_REQUEST='true', HTTP_HX_TARGET='reports-charts')
        self.assertContains(reports, 'Card expenses follow their statement month.')
        self.assertContains(reports, 'Everything after September 2026 is projected')


class BasisControlTemplateTests(DashboardFixture):
    """The partial renders from the context contract alone (design 2.2, section 6)."""

    def render(self, **context):
        request = RequestFactory().get('/analytics/')
        request.user = self.user
        return render_to_string('analytics/_basis_control.html', context, request=request)

    def test_context_contract_drives_the_checked_choice_and_cursor_state(self):
        fields = [{'name': 'month', 'value': '2026-07'}, {'name': 'charts_offset', 'value': None},
                  {'name': 'instrument_month', 'value': '0'}, {'name': 'installment_month', 'value': ''}]
        html = self.render(spending_basis='statement', basis_cursor_fields=fields)
        checked = [radio['value'] for radio in elements(html, 'input', name='basis') if 'checked' in radio]
        self.assertEqual(checked, ['statement'])
        cursors = {field['name']: field for field in elements(html, 'input', **{'data-analytics-cursor': True})}
        self.assertEqual(cursors['month']['value'], '2026-07')
        self.assertNotIn('disabled', cursors['month'])
        self.assertIn('disabled', cursors['charts_offset'])
        # A present empty or zero value is still a parameter of the location.
        self.assertEqual(cursors['instrument_month']['value'], '0')
        self.assertNotIn('disabled', cursors['instrument_month'])
        self.assertNotIn('disabled', cursors['installment_month'])
        payment = self.render(spending_basis='payment', basis_cursor_fields=[])
        self.assertEqual([radio['value'] for radio in elements(payment, 'input', name='basis') if 'checked' in radio],
                         ['payment'])
        self.assertIn('id="analytics-basis-help"', payment)


@patch('django.utils.timezone.localdate', return_value=TODAY)
class HomeBasisPresentationTests(DashboardFixture):
    def test_expenses_caption_and_performance_help_in_every_period(self, localdate):
        old_help = 'available cash changes when account movements and card invoices are settled'
        for month in ('2026-08', '2026-09', '2026-10'):
            with self.subTest(month=month):
                response = self.client.get(reverse('dashboard:index'), {'month': month, 'basis': 'statement'})
                self.assertContains(response, 'By payment month', count=1)
                self.assertNotContains(response, 'By statement month')
                self.assertContains(response, 'Expenses count in the month they are paid: a card purchase counts in '
                                              'the month its invoice is due.')
                self.assertNotContains(response, old_help)
                self.assertNotContains(response, 'id="analytics-basis"')


class FinancialCalendarMonthTests(DashboardFixture):
    @patch('django.utils.timezone.now', return_value=datetime(2026, 11, 2, 12, tzinfo=dt_timezone.utc))
    @patch('django.utils.timezone.localdate', return_value=TODAY)
    def test_balance_help_takes_the_month_from_the_financial_clock(self, localdate, now):
        response = self.client.get(reverse('analytics:index'))
        self.assertEqual(response.context['current_month_date'], date(2026, 9, 1))
        self.assertContains(response, 'Everything after September 2026 is projected from your fixed transactions '
                                      'and open installment plans.')
        # Other charts show November 2026 as a month of their window; the help
        # must not take it from the patched timezone.now().
        self.assertNotContains(response, 'Everything after November 2026')


@patch('django.utils.timezone.localdate', return_value=TODAY)
class BrazilianPortugueseBasisTests(DashboardFixture):
    def setUp(self):
        super().setUp()
        self.client.cookies['django_language'] = 'pt-br'

    def test_basis_copy_is_translated(self, localdate):
        self.transaction(date=date(2026, 9, 5), amount=Decimal('20.00'))
        sync_user_ledger(self.user)
        payment = self.client.get(reverse('analytics:index')).content.decode()
        for text in ('Contar despesas por', 'Mês do pagamento', 'Mês da fatura', 'Pelo mês do pagamento',
                     'O Início usa esta base.', 'Receitas, saldos e investimentos são iguais nas duas bases.',
                     'Movimentações por mês do pagamento; os saldos bancários ao final do mês seguem as datas de vencimento.',
                     'Compras no cartão contam no mês de vencimento da fatura.',
                     'Despesas de cartão seguem o mês de vencimento da fatura.',
                     'Os saldos bancários ao final do mês seguem as datas de vencimento.',
                     'Evidência'):
            with self.subTest(text=text):
                self.assertIn(text, payment)
        with translation.override('pt-br'):
            month = render_to_string('dashboard/_balance_evolution_help.html',
                                     {'current_month_date': date(2026, 9, 1)})
        self.assertIn('Seu saldo no fechamento de cada mês. Tudo após', month)
        self.assertIn('é projetado com base em suas transações fixas e parcelamentos em aberto.', month)
        statement = self.client.get(reverse('analytics:index'), {'basis': 'statement'}).content.decode()
        for text in ('Pelo mês da fatura', 'Compras no cartão contam no mês da fatura.'):
            self.assertIn(text, statement)
        home = self.client.get(reverse('dashboard:index')).content.decode()
        self.assertIn('Pelo mês do pagamento', home)
        self.assertIn('As despesas contam no mês em que são pagas: uma compra no cartão conta no mês de vencimento '
                      'da fatura. Aportes e resgates de investimentos permanecem separados.', home)
