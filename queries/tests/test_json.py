# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The JSON form of every result type (design 2.1, section 5.2).

On the demo profile, for each result of ``FinanceReader``:

- ``to_json()`` survives ``json.dumps(..., allow_nan=False)`` and
  ``json.loads`` unchanged;
- the JSON value contains only dict, list, str, int, bool and None;
- each Money amount parses back to the same ``Decimal.as_tuple()``, so
  value and exponent are kept;
- text from records appears only as ``{'record_text': ...}``;
- ``to_json()`` and the access to every attribute issue no SQL query.
"""
from dataclasses import fields, is_dataclass
from datetime import date
from decimal import Decimal
import json

from django.test import TestCase

from banking.models import Bank, BankAccount, CardInvoiceCredit, CreditCard, DebitCard, LoyaltyProgram
from categories.models import Category
from investments.models import Asset, InvestmentProduct
from queries.reader import FinanceReader
from queries.spending import bank_cost_sources, instrument_activity, month_flows
from queries.tests.fixtures import ClockMixin, DEMO_AS_OF, seed_demo
from queries.types import Basis, Breakdown, Completeness, Money, Period, RecordText, Result
from transactions.models import Transaction


JSON_TYPES = (dict, list, str, int, bool, type(None))


def results(reader):
    """Return ``(name, result)`` for each result type and read option of the reader."""
    today = reader.today
    month = Period.month(today.year, today.month)
    window = Period.window(date(today.year, 1, 1), 12)
    found = []
    for basis in Basis:
        for by in (None, *Breakdown):
            found.append((f'spending {basis} {by}', reader.spending(window, basis, by, through=today)))
    found += [
        ('income', reader.income(month)),
        ('income by instrument', reader.income(window, Breakdown.INSTRUMENT)),
        ('income by category', reader.income(month, Breakdown.CATEGORY)),
        ('month flows', month_flows(reader, month.months[0], Basis.PAYMENT)),
        ('instrument activity', instrument_activity(reader, window, Basis.PAYMENT)),
        *((f'bank cost source {index}', cost) for index, cost in enumerate(
            cost for start in window.months for cost in bank_cost_sources(reader, start, Basis.STATEMENT, set()))),
        ('balances', reader.balances()),
        ('projected balances', reader.balances(date(2026, 12, 31), projected=True)),
        ('availability', reader.availability()),
        ('open invoices', reader.invoices()),
        ('invoices', reader.invoices(open_only=False)),
        ('card debt', reader.card_debt()),
        ('commitments', reader.commitments()),
        ('statement commitments', reader.commitments(basis=Basis.STATEMENT)),
        ('forecast', reader.forecast(12, start=date(2026, 6, 1))),
        ('statement forecast', reader.forecast(6, basis=Basis.STATEMENT, accounts=reader.sources.account_ids)),
    ]
    return found


class ResultJsonTests(ClockMixin, TestCase):
    TODAY = DEMO_AS_OF

    @classmethod
    def setUpTestData(cls):
        cls.user = seed_demo()

    def record_names(self):
        """Return the text of the owner's records that a result can contain."""
        user = self.user
        names = set()
        for model, field in (
            (Bank, 'name'), (BankAccount, 'name'), (DebitCard, 'name'), (CreditCard, 'name'), (Category, 'name'),
            (Transaction, 'title'), (CardInvoiceCredit, 'title'), (LoyaltyProgram, 'name'),
            (InvestmentProduct, 'name'), (Asset, 'name'),
        ):
            names.update(model.objects.filter(user=user).values_list(field, flat=True))
        return names

    def walk(self, data, names, path='result'):
        """Check the JSON types and that record text is only in its own object."""
        self.assertIsInstance(data, JSON_TYPES, path)
        if isinstance(data, dict):
            self.assertTrue(all(type(key) is str for key in data), path)
            if 'record_text' in data:
                self.assertEqual(set(data), {'record_text'}, path)
                self.assertIs(type(data['record_text']), str, path)
                return 1
            return sum(self.walk(value, names, f'{path}.{key}') for key, value in data.items())
        if isinstance(data, list):
            return sum(self.walk(value, names, f'{path}[{index}]') for index, value in enumerate(data))
        if type(data) is str:
            self.assertNotIn(data, names, f'{path}: record text outside a record_text object')
        return 0

    def pair(self, value, data, path='result'):
        """Compare a result value with its JSON form, field by field; return the number of Money values."""
        if isinstance(value, Money):
            self.assertEqual(Decimal(data['amount']).as_tuple(), value.amount.as_tuple(), path)
            self.assertEqual(Money.from_json(data), value, path)
            return 1
        if isinstance(value, RecordText):
            self.assertEqual(data, {'record_text': value.value}, path)
            return 0
        if isinstance(value, (Completeness, Period)):
            self.assertEqual(data, value.to_json(), path)
            return 0
        if isinstance(value, Result):
            # A field with JSON_OMIT_DEFAULT metadata is left out at its default value (R4).
            shown = [field for field in fields(value) if not (
                field.metadata.get('json_omit_default') and getattr(value, field.name) == field.default)]
            self.assertEqual(list(data), [field.name for field in shown], path)
            return sum(self.pair(getattr(value, field.name), data[field.name], f'{path}.{field.name}')
                       for field in shown)
        if isinstance(value, tuple):
            self.assertEqual(len(value), len(data), path)
            return sum(self.pair(item, part, f'{path}[{index}]') for index, (item, part) in enumerate(zip(value, data)))
        if type(value) is Decimal:
            self.assertEqual(Decimal(data).as_tuple(), value.as_tuple(), path)
        elif type(value) is date:
            self.assertEqual(date.fromisoformat(data), value, path)
        else:
            self.assertEqual(data, getattr(value, 'value', value), path)
        return 0

    def touch(self, value):
        """Read every attribute of a result recursively."""
        if is_dataclass(value):
            for field in fields(value):
                self.touch(getattr(value, field.name))
        elif isinstance(value, tuple):
            for item in value:
                self.touch(item)
        else:
            str(value)

    def test_every_result_has_a_lossless_json_form(self):
        reader = FinanceReader(self.user)
        names = self.record_names()
        found = results(reader)
        self.assertEqual(
            {type(result).__name__ for _name, result in found},
            {'Spending', 'Income', 'MonthFlows', 'InstrumentActivity', 'BankCostSource', 'Balances',
             'Availability', 'Invoices', 'CardDebt', 'Commitments', 'Forecast'},
        )
        money_values = record_texts = 0
        for name, result in found:
            with self.subTest(result=name):
                with self.assertNumQueries(0):
                    data = result.to_json()
                    self.touch(result)
                self.assertEqual(json.loads(json.dumps(data, allow_nan=False)), data)
                record_texts += self.walk(data, names)
                money_values += self.pair(result, data)
        # The demo has record text and many amounts, so the checks above are not empty.
        self.assertGreater(record_texts, 100)
        self.assertGreater(money_values, 500)

    def test_converted_values_keep_their_exponent(self):
        reader = FinanceReader(self.user)
        balances = reader.balances()
        exponents = {row.value.amount.as_tuple().exponent for row in balances.accounts if row.value is not None}
        # USD and EUR balances are converted with 8-place rates.
        self.assertIn(-10, exponents)
        data = json.loads(json.dumps(balances.to_json()))
        self.assertEqual(Decimal(data['total']['amount']).as_tuple(), balances.total.amount.as_tuple())
        for value in (Decimal('4E+2'), Decimal('0E-10'), Decimal('-0.00')):
            with self.subTest(value=value):
                money = Money(value, 'BRL')
                self.assertEqual(Money.from_json(json.loads(json.dumps(money.to_json()))).amount.as_tuple(),
                                 value.as_tuple())
