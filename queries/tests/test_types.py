# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Value types of the read layer (queries/types.py, docs/apps/queries.md#types).

The exponent rule: ``Money`` never quantizes, and ``to_json()`` uses
``str()``, which keeps the exponent. The R1 characterization compares exact
Decimal strings, so a value of the read layer must keep its exponent too.
"""
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
import json

from django.template import Context, Template
from django.test import SimpleTestCase

from queries.types import (
    MAX_PERIOD_MONTHS,
    Basis,
    Breakdown,
    Completeness,
    Money,
    OwnershipError,
    Period,
    RecordText,
    Result,
)


D = Decimal


def add_months(year, month, offset):
    """The month arithmetic of dashboard.services.add_months."""
    index = year * 12 + month - 1 + offset
    return index // 12, index % 12 + 1


class MoneyTests(SimpleTestCase):
    def test_amount_must_be_a_finite_decimal(self):
        for amount in (1.5, 1, '1.00', True, None):
            with self.subTest(amount=amount), self.assertRaises(TypeError):
                Money(amount, 'BRL')
        for amount in (D('NaN'), D('Infinity'), D('-Infinity'), D('sNaN')):
            with self.subTest(amount=amount), self.assertRaises(ValueError):
                Money(amount, 'BRL')

    def test_currency_must_be_supported(self):
        for currency in ('XYZ', 'brl', '', None, 986):
            with self.subTest(currency=currency), self.assertRaises(ValueError):
                Money(D('1.00'), currency)

    def test_zero_has_two_decimal_places(self):
        self.assertEqual(str(Money.zero('USD').amount), '0.00')
        self.assertEqual(Money.zero('USD').currency, 'USD')

    def test_arithmetic_keeps_the_exact_exponent(self):
        total = Money(D('1.10'), 'BRL') + Money(D('2.205'), 'BRL')
        self.assertEqual(str(total.amount), '3.305')
        self.assertEqual(str((Money.zero('BRL') + Money(D('4E+2'), 'BRL')).amount), '400.00')
        self.assertEqual(str((Money(D('5.00'), 'BRL') - Money(D('0.0000000001'), 'BRL')).amount), '4.9999999999')
        self.assertEqual(str((-Money(D('2.50'), 'BRL')).amount), '-2.50')

    def test_arithmetic_refuses_other_currencies_and_types(self):
        with self.assertRaises(ValueError):
            Money(D('1.00'), 'BRL') + Money(D('1.00'), 'USD')
        with self.assertRaises(ValueError):
            Money(D('1.00'), 'BRL') - Money(D('1.00'), 'USD')
        with self.assertRaises(TypeError):
            Money(D('1.00'), 'BRL') + D('1.00')
        with self.assertRaises(TypeError):
            sum([Money(D('1.00'), 'BRL')])

    def test_equality_compares_values_and_exact_strings_compare_exponents(self):
        self.assertEqual(Money(D('1.0'), 'BRL'), Money(D('1.00'), 'BRL'))
        self.assertNotEqual(Money(D('1.00'), 'BRL'), Money(D('1.00'), 'USD'))
        self.assertNotEqual(Money(D('1.0'), 'BRL').to_json(), Money(D('1.00'), 'BRL').to_json())

    def test_rounded_is_half_up_for_display_only(self):
        self.assertEqual(str(Money(D('2.345'), 'BRL').rounded().amount), '2.35')
        self.assertEqual(str(Money(D('-2.345'), 'BRL').rounded().amount), '-2.35')
        self.assertEqual(str(Money(D('4E+2'), 'BRL').rounded().amount), '400.00')
        self.assertEqual(str(Money(D('2.3449'), 'BRL').rounded(3).amount), '2.345')

    def test_json_uses_str_not_format(self):
        for text, formatted in (('0E-10', '0.0000000000'), ('4E+2', '400'), ('1.2345678901234567890123456789', None)):
            with self.subTest(text=text):
                value = D(text)
                data = Money(value, 'EUR').to_json()
                self.assertEqual(data, {'amount': text, 'currency': 'EUR'})
                if formatted is not None:
                    self.assertEqual(format(value, 'f'), formatted)
                    self.assertNotEqual(data['amount'], formatted)
                self.assertEqual(D(data['amount']).as_tuple(), value.as_tuple())
                self.assertEqual(Money.from_json(json.loads(json.dumps(data))).amount.as_tuple(), value.as_tuple())

    def test_from_json_refuses_other_shapes(self):
        with self.assertRaises(TypeError):
            Money.from_json({'amount': 1.5, 'currency': 'BRL'})
        with self.assertRaises(ValueError):
            Money.from_json({'amount': '1.00'})
        with self.assertRaises(ValueError):
            Money.from_json({'amount': 'NaN', 'currency': 'BRL'})

    def test_money_is_frozen(self):
        value = Money(D('1.00'), 'BRL')
        with self.assertRaises(AttributeError):
            value.amount = D('2.00')


class PeriodTests(SimpleTestCase):
    def test_order_is_kept(self):
        months = (date(2026, 3, 1), date(2026, 1, 1), date(2026, 2, 1))
        period = Period(months)
        self.assertEqual(period.months, months)
        self.assertEqual(period.first, date(2026, 1, 1))
        self.assertEqual(period.last, date(2026, 3, 1))
        self.assertEqual(Period(list(months)).months, months)

    def test_month(self):
        self.assertEqual(Period.month(2026, 11).months, (date(2026, 11, 1),))

    def test_window_equals_the_dashboard_window(self):
        expected = [add_months(2025, 8, offset) for offset in range(12)]
        period = Period.window(date(2025, 8, 1), 12)
        self.assertEqual([(month.year, month.month) for month in period.months], expected)

    def test_trailing_equals_the_rolling_year_targets(self):
        expected = [add_months(2026, 2, -step) for step in range(12)]
        period = Period.trailing(date(2026, 2, 1), 12)
        self.assertEqual([(month.year, month.month) for month in period.months], expected)

    def test_limits(self):
        for months in ((), (date(2026, 1, 2),), (datetime(2026, 1, 1),), (date(2026, 1, 1), date(2026, 1, 1))):
            with self.subTest(months=months), self.assertRaises(ValueError):
                Period(months)
        with self.assertRaises(TypeError):
            Period(date(2026, 1, 1))
        with self.assertRaises(ValueError):
            Period.window(date(2026, 1, 15), 2)
        with self.assertRaises(ValueError):
            Period.window(date(2026, 1, 1), 0)
        self.assertEqual(len(Period.window(date(1900, 1, 1), MAX_PERIOD_MONTHS).months), MAX_PERIOD_MONTHS)
        with self.assertRaises(ValueError):
            Period.window(date(1900, 1, 1), MAX_PERIOD_MONTHS + 1)

    def test_months_before_year_one_and_after_9999_do_not_exist(self):
        with self.assertRaises(ValueError):
            Period.trailing(date(1, 1, 1), 2)
        with self.assertRaises(ValueError):
            Period.window(date(9999, 12, 1), 2)

    def test_json(self):
        self.assertEqual(Period.window(date(2026, 12, 1), 2).to_json(), {'months': ['2026-12-01', '2027-01-01']})


class CompletenessTests(SimpleTestCase):
    def test_fields_are_sorted_and_unique(self):
        value = Completeness(['USD', 'EUR', 'USD'], {3, 1}, [date(2027, 2, 1), date(2027, 1, 1), date(2027, 2, 1)])
        self.assertEqual(value.missing_currencies, ('EUR', 'USD'))
        self.assertEqual(value.unknown_opening_accounts, (1, 3))
        self.assertEqual(value.partial_months, (date(2027, 1, 1), date(2027, 2, 1)))
        self.assertFalse(value.complete)
        self.assertTrue(Completeness().complete)

    def test_merge(self):
        merged = Completeness(['USD']).merge(Completeness(unknown_opening_accounts=[7]), Completeness(['EUR', 'USD']))
        self.assertEqual(merged, Completeness(['EUR', 'USD'], [7]))
        self.assertEqual(Completeness().merge(), Completeness())

    def test_values_are_checked(self):
        with self.assertRaises(TypeError):
            Completeness('USD')
        with self.assertRaises(TypeError):
            Completeness(unknown_opening_accounts=[True])
        with self.assertRaises(TypeError):
            Completeness(partial_months=[date(2027, 1, 2)])

    def test_json(self):
        self.assertEqual(Completeness(['USD'], [2], [date(2027, 1, 1)]).to_json(), {
            'missing_currencies': ['USD'], 'unknown_opening_accounts': [2],
            'partial_months': ['2027-01-01'], 'complete': False,
        })


class EnumerationAndTextTests(SimpleTestCase):
    def test_string_enumeration_values(self):
        self.assertEqual([member.value for member in Basis], ['payment', 'statement'])
        self.assertEqual([member.value for member in Breakdown], ['category', 'instrument', 'recurrence'])
        self.assertEqual(str(Basis.PAYMENT), 'payment')
        self.assertIs(Basis('statement'), Basis.STATEMENT)

    def test_record_text_renders_escaped(self):
        text = RecordText('<b>Food & drink</b>')
        self.assertEqual(str(text), '<b>Food & drink</b>')
        self.assertEqual(Template('{{ value }}').render(Context({'value': text})), '&lt;b&gt;Food &amp; drink&lt;/b&gt;')
        self.assertEqual(text.to_json(), {'record_text': '<b>Food & drink</b>'})
        with self.assertRaises(TypeError):
            RecordText(None)

    def test_ownership_error_has_one_constant_message(self):
        error = OwnershipError()
        self.assertIsInstance(error, ValueError)
        self.assertEqual(str(error), OwnershipError.MESSAGE)


@dataclass(frozen=True, slots=True)
class _Sample(Result):
    money: Money
    text: RecordText
    month: date
    basis: Basis
    rows: tuple
    count: int
    flag: bool
    missing: object
    amount: Decimal


class ResultJsonTests(SimpleTestCase):
    def sample(self, **values):
        fields = dict(
            money=Money(D('0E-10'), 'BRL'), text=RecordText('Card'), month=date(2026, 11, 1),
            basis=Basis.PAYMENT, rows=(Money(D('1.00'), 'USD'), None), count=3, flag=True,
            missing=Completeness(['USD']), amount=D('4E+2'),
        )
        fields.update(values)
        return _Sample(**fields)

    def test_fields_in_order(self):
        data = self.sample().to_json()
        self.assertEqual(list(data), ['money', 'text', 'month', 'basis', 'rows', 'count', 'flag', 'missing', 'amount'])
        self.assertEqual(data, {
            'money': {'amount': '0E-10', 'currency': 'BRL'}, 'text': {'record_text': 'Card'},
            'month': '2026-11-01', 'basis': 'payment', 'rows': [{'amount': '1.00', 'currency': 'USD'}, None],
            'count': 3, 'flag': True,
            'missing': {'missing_currencies': ['USD'], 'unknown_opening_accounts': [], 'partial_months': [],
                        'complete': False},
            'amount': '4E+2',
        })
        self.assertIs(type(data['basis']), str)
        self.assertEqual(json.loads(json.dumps(data, allow_nan=False)), data)

    def test_other_types_are_refused(self):
        for value in (1.5, datetime(2026, 11, 1), object(), {'a': 1}):
            with self.subTest(value=value), self.assertRaises(TypeError):
                self.sample(missing=value).to_json()
