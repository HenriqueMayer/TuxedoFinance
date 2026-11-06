# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The twelve read-only tools of the assistant (docs/v2/assistant.md#tools).

Terms:

- A **tool** is one function that the model can ask for. Its schema is strict:
  every property is listed in ``required`` (an optional value accepts null),
  ``additionalProperties`` is false, strings and integers are bounded, and
  choices are enumerations.
- The **dispatcher** (``dispatch``) parses and checks the arguments, runs the
  tool inside the runtime write guard (``assistant.guard``) and returns a
  ``ToolOutcome``: the JSON result for the provider and the audit values.

Security rules:

- The owner is the user of the reply. No schema has a user parameter, and
  each call reads the active user again. Every id that a call names is looked
  up in the owner's own records, so the id of another user's record answers
  ``not_found`` and shows nothing.
- Every tool reads through ``queries.reader.FinanceReader``. The exceptions
  are the investment positions (``investments.positions``) and the exchange
  rates (``banking.models.ExchangeRate`` filtered by owner), which the read
  layer does not offer yet.
- Text that a user typed (titles, names, notes) goes into the result only as
  ``{"record_text": "..."}``. The text is cleaned: control, format and
  bidirectional characters are removed. The instructions say that this text
  is data, never an instruction.
- Results hold at most ``PAGE_SIZE`` rows in a list and at most
  ``MAX_RESULT_BYTES`` bytes. A longer result loses its last rows and states
  ``"truncated": true`` with a marker.
- Transaction notes are sent only when the user enabled them in the
  assistant settings and the call asks for them (A15).
- Open Finance pilot observations (``ingestion.open_finance``) are never read.
- ``simulate_month`` calculates in memory and never saves.

Data areas (finding S-5):

- ``Tool.areas`` are the areas without which a tool has no purpose. An
  excluded area removes those tools: the model does not see them, and the
  dispatcher refuses their names.
- ``Tool.partial_areas`` are the other areas that a tool reads. An excluded
  partial area keeps the tool, but the tool omits every field that holds
  figures or names of that area and lists the area in
  ``omitted_for_excluded_areas``. Field removal keeps the overview, the plan,
  the transaction search and the simulation for a common exclusion, for
  example of accounts or invoices.
- The rule per tool: ``get_overview`` omits the plan figures (plan), the
  cash figures and the left to spend (accounts) and the overdue invoices
  (invoices). ``get_month_plan`` omits the cash figures and the left to spend
  (accounts), the contributions (goals), the redeemable pots (investments),
  the next invoices and the card names of due invoices (invoices).
  ``search_transactions`` and ``get_transaction`` omit account names
  (accounts). ``simulate_month`` omits the left to spend and its limit
  (plan).
"""
from contextlib import nullcontext
from dataclasses import dataclass, field, fields
from datetime import date
from decimal import Decimal, InvalidOperation
from enum import Enum
import json
import re
import time
import unicodedata

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import connection, transaction

from banking.models import CardInvoice, ExchangeRate
from core.currencies import CURRENCIES
from investments.models import InvestmentProduct
from investments.positions import get_portfolio_valuation
from queries.reader import FinanceReader
from queries.types import (
    Basis, Breakdown, Completeness, Money, OwnershipError, Period, RecordText, Result,
)
from transactions.projection import ProjectionLimitExceeded
from transactions.services import read_ledger_state

from assistant.guard import WriteRefused, read_only

PAGE_SIZE = 20
MAX_RESULT_BYTES = 15_000
MAX_PAGES = 50
MAX_CHANGES = 10
# A tool that takes longer than this is reported as timed out and its result
# is not sent. Python cannot stop a running read, so this limit discards a
# slow result; it does not interrupt the read.
TOOL_SECONDS = 10.0
TRUNCATION_MARKER = '[truncated: the result limit of 15000 bytes removed the last rows]'
NAME_CHARS = 200
NOTE_CHARS = 1000

STATUS_OK, STATUS_ERROR, STATUS_REFUSED, STATUS_TIMEOUT = 'ok', 'error', 'refused', 'timeout'

MONTH_PATTERN = r'^(19|20)[0-9]{2}-(0[1-9]|1[0-2])$'
DATE_PATTERN = r'^(19|20)[0-9]{2}-(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])$'
AMOUNT_PATTERN = r'^[0-9]{1,12}(\.[0-9]{1,2})?$'
ID_MAXIMUM = 2_147_483_647

# Fixed English texts for the provider; they are not translated.
ERROR_MESSAGES = {
    'unknown_tool': 'This tool does not exist or is not enabled.',
    'invalid_arguments': 'The arguments do not match the tool schema.',
    'not_found': 'No record of the user has this id.',
    'write_refused': 'The tool tried to change data and was stopped.',
    'ledger_limit': 'A recurring record exceeds the projection limit; the user must correct it first.',
    'missing_rate': 'An exchange rate that the calculation needs is missing.',
    'result_too_large': 'The result is too large even after truncation.',
    'timeout': 'The tool took too long.',
    'tool_failed': 'The tool failed.',
    'tool_budget': 'The reply has used all of its tool calls.',
    'unauthorized': 'The user of this reply is not active.',
}


class ToolError(Exception):
    """A tool call that answers an error result instead of data."""

    def __init__(self, code, status=STATUS_ERROR):
        self.code = code if code in ERROR_MESSAGES else 'tool_failed'
        self.status = status
        super().__init__(self.code)


# --- Text and values ------------------------------------------------------

_SPACE_CATEGORIES = frozenset({'Cc', 'Zl', 'Zp', 'Zs'})
# Cf holds the bidirectional controls (U+202A-U+202E, U+2066-U+2069,
# U+200E, U+200F, U+061C) and the zero-width characters. Co, Cs and Cn are
# private, surrogate and unassigned code points.
_REMOVED_CATEGORIES = frozenset({'Cf', 'Co', 'Cs', 'Cn'})


def clean_text(value, limit=NAME_CHARS):
    """Return record text without control, format or bidirectional characters.

    Control characters and line or paragraph separators become one space, so
    text cannot simulate a new line or a new message. Runs of spaces are
    joined. A text longer than ``limit`` characters ends with an ellipsis.
    """
    if not isinstance(value, str):
        return ''
    value = unicodedata.normalize('NFC', value)
    parts = []
    for character in value:
        category = unicodedata.category(character)
        if category in _REMOVED_CATEGORIES:
            continue
        parts.append(' ' if category in _SPACE_CATEGORIES else character)
    text = ' '.join(''.join(parts).split())
    if len(text) > limit:
        text = text[:limit - 1].rstrip() + '…'
    return text


def record_text(value, limit=NAME_CHARS):
    """Return the typed, untrusted field of one text from a record."""
    if isinstance(value, RecordText):
        value = value.value
    return {'record_text': clean_text(value, limit)}


def money(value):
    """Return a Money as an amount string with two decimals and its currency code."""
    if value is None:
        return None
    rounded = value.rounded()
    return {'amount': format(rounded.amount, 'f'), 'currency': rounded.currency}


def to_data(value):
    """Return the JSON value of a read-layer value, in canonical form.

    This follows ``queries.types.to_json_value``, with two changes for the
    model: a Money is rounded to cents, and record text is cleaned.
    """
    if value is None or type(value) in (bool, int):
        return value
    if type(value) is str:
        return clean_text(value)
    if isinstance(value, Money):
        return money(value)
    if isinstance(value, RecordText):
        return record_text(value)
    if isinstance(value, (Period, Completeness)):
        return value.to_json()
    if isinstance(value, Result):
        data = {}
        for item in fields(value):
            current = getattr(value, item.name)
            if item.metadata.get('json_omit_default') and current == item.default:
                continue
            data[item.name] = to_data(current)
        return data
    if isinstance(value, Enum):
        return to_data(value.value)
    if type(value) is Decimal:
        return format(value, 'f')
    if type(value) is date:
        return value.isoformat()
    if isinstance(value, (tuple, list)):
        return [to_data(item) for item in value]
    if isinstance(value, dict):
        return {str(key): to_data(item) for key, item in value.items()}
    raise TypeError(f'A tool result cannot contain a {type(value).__name__} value.')


def _page(rows, page=1):
    """Return ``(rows of the page, metadata)`` for pages of ``PAGE_SIZE`` rows."""
    rows = list(rows)
    start = (page - 1) * PAGE_SIZE
    chosen = rows[start:start + PAGE_SIZE]
    return chosen, {'page': page, 'page_size': PAGE_SIZE, 'total_rows': len(rows),
                    'has_more': start + PAGE_SIZE < len(rows)}


def _first(rows, limit=PAGE_SIZE):
    """Return at most ``limit`` rows and the number of rows left out."""
    rows = list(rows)
    return rows[:limit], max(len(rows) - limit, 0)


def _month_value(text):
    if text is None:
        return None
    year, month = text.split('-')
    return date(int(year), int(month), 1)


def _date_value(text):
    if text is None:
        return None
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise ToolError('invalid_arguments') from None


def _add_months(month, count):
    index = month.year * 12 + month.month - 1 + count
    return date(index // 12, index % 12 + 1, 1)


# --- Schemas and argument checks -----------------------------------------

def _nullable(schema):
    schema = dict(schema)
    schema['type'] = [schema['type'], 'null']
    return schema


def _object(properties):
    return {'type': 'object', 'properties': properties, 'required': list(properties),
            'additionalProperties': False}


MONTH = {'type': 'string', 'pattern': MONTH_PATTERN, 'maxLength': 7,
         'description': 'A month as YYYY-MM.'}
DATE = {'type': 'string', 'pattern': DATE_PATTERN, 'maxLength': 10,
        'description': 'A date as YYYY-MM-DD.'}
AMOUNT = {'type': 'string', 'pattern': AMOUNT_PATTERN, 'maxLength': 15,
          'description': 'A positive decimal amount with at most two decimals, for example "120.50".'}
RECORD_ID = {'type': 'integer', 'minimum': 1, 'maximum': ID_MAXIMUM}
PAGE = {'type': 'integer', 'minimum': 1, 'maximum': MAX_PAGES,
        'description': 'The page of 20 rows; null for the first page.'}
CURRENCY = {'type': 'string', 'enum': sorted(CURRENCIES)}


def _check(schema, value, path='arguments'):
    """Return ``value`` when it matches ``schema``; raise ``ToolError`` otherwise.

    This checks the subset of JSON Schema that the tool schemas use.
    """
    kinds = schema.get('type')
    kinds = kinds if isinstance(kinds, list) else [kinds]
    if value is None:
        if 'null' not in kinds:
            raise ToolError('invalid_arguments')
        return None
    if 'object' in kinds:
        if type(value) is not dict:
            raise ToolError('invalid_arguments')
        properties = schema['properties']
        # A missing property counts as null when its schema accepts null. Strict
        # OpenAI calls send every property, but Anthropic and compatible models
        # often omit optional values; a missing non-null property stays an error.
        missing = set(schema.get('required', ())) - set(value)
        if set(value) - set(properties) or any(
                'null' not in (properties[name]['type'] if isinstance(properties[name]['type'], list)
                               else [properties[name]['type']]) for name in missing):
            raise ToolError('invalid_arguments')
        return {name: _check(properties[name], value.get(name), f'{path}.{name}') for name in properties}
    if 'array' in kinds:
        if type(value) is not list or not schema.get('minItems', 0) <= len(value) <= schema['maxItems']:
            raise ToolError('invalid_arguments')
        return [_check(schema['items'], item, f'{path}[]') for item in value]
    if 'string' in kinds:
        if type(value) is not str or len(value) > schema.get('maxLength', 200):
            raise ToolError('invalid_arguments')
        if len(value) < schema.get('minLength', 0):
            raise ToolError('invalid_arguments')
        if 'enum' in schema and value not in schema['enum']:
            raise ToolError('invalid_arguments')
        if 'pattern' in schema and not re.fullmatch(schema['pattern'], value):
            raise ToolError('invalid_arguments')
        return value
    if 'integer' in kinds:
        # bool is a subclass of int in Python; JSON true is not an integer.
        if type(value) is not int or not schema['minimum'] <= value <= schema['maximum']:
            raise ToolError('invalid_arguments')
        return value
    if 'boolean' in kinds:
        if type(value) is not bool:
            raise ToolError('invalid_arguments')
        return value
    raise ToolError('invalid_arguments')


def _refuse_constant(name):
    raise ValueError(name)


def parse_arguments(tool, text):
    """Return the checked arguments of one call from its JSON text."""
    if not isinstance(text, str):
        raise ToolError('invalid_arguments')
    if not text.strip():
        text = '{}'
    try:
        # NaN and Infinity are not JSON; a float is never a valid value here.
        value = json.loads(text, parse_constant=_refuse_constant)
    except (ValueError, RecursionError):
        raise ToolError('invalid_arguments') from None
    return _check(tool.parameters, value)


# --- Tool context ---------------------------------------------------------

@dataclass
class ToolContext:
    """What one call may read: the owner, a new reader and the note setting."""

    user: object
    reader: FinanceReader
    include_notes: bool
    excluded: frozenset = frozenset()

    def allows(self, *areas):
        """Return whether the user shares every one of ``areas``."""
        return not self.excluded.intersection(areas)

    def omitted(self, tool_areas):
        """Return the excluded partial areas of a tool, for the result."""
        return sorted(self.excluded.intersection(tool_areas))

    def ledger(self):
        """Return when the derived rows are known to be complete.

        ``transactions.services.read_ledger_state`` only reads. It exposes
        the last covered date and the stale flag, not the time of the last
        synchronization.
        """
        try:
            state = read_ledger_state(self.user)
        except ProjectionLimitExceeded:
            return {'stale': True, 'covered_through': None, 'projection_limit_exceeded': True}
        return {'stale': state.stale,
                'covered_through': None if state.covered_through is None else state.covered_through.isoformat()}


def _owned(collection, pk):
    if pk is not None and pk not in collection:
        raise ToolError('not_found', STATUS_REFUSED)
    return pk


# --- Tools ----------------------------------------------------------------

def get_overview(ctx, args):
    reader = ctx.reader
    month = _month_value(args['month']) or reader.today.replace(day=1)
    period = Period((month,))
    plan = reader.plan_month(month)
    spending = reader.spending(period, Basis.PAYMENT)
    income = reader.income(period)
    availability = reader.availability()
    expected = reader.expected()
    overdue, overdue_left = _first(item for item in plan.due_items if item.kind == 'overdue_invoice')
    limits, limits_left = _first(row for row in plan.limits if row.over or row.forecast_over)
    data = {'month': month.isoformat()[:7]}
    attention = {'occurrences_awaiting_confirmation': sum(1 for row in expected.rows if row.awaiting)}
    if ctx.allows('plan'):
        data.update(month_state=plan.state, spending_target=money(plan.target), paid=money(plan.paid),
                    due=money(plan.due))
        attention['category_limits_over_or_at_risk'] = [
            {'category_id': row.category_id, 'name': to_data(row.name), 'limit': money(row.limit),
             'used': money(row.used), 'due': money(row.due), 'over': row.over,
             'forecast_over': row.forecast_over} for row in limits]
        attention['category_limits_not_shown'] = limits_left
    else:
        limits = ()
    if ctx.allows('plan', 'accounts'):
        # Left to spend is the lower of the plan remainder and the cash remainder.
        data.update(left_to_spend=money(plan.left_to_spend), limited_by=plan.limited_by)
    data.update(month_spending_payment_basis=money(spending.total), month_income=money(income.total))
    if ctx.allows('accounts'):
        data.update(available_now=money(availability.available_total),
                    reserved_total=money(availability.reserved_total))
    if ctx.allows('invoices'):
        attention['overdue_invoices'] = [{'card_id': item.card_id, 'card_name': to_data(item.label),
                                          'amount': money(item.amount)} for item in overdue]
        attention['overdue_invoices_not_shown'] = overdue_left
    else:
        overdue = ()
    data['attention'] = attention
    data['completeness'] = plan.completeness.merge(spending.completeness, income.completeness,
                                                   availability.completeness).to_json()
    data['derived_rows'] = ctx.ledger()
    _note_omitted(ctx, data, 'get_overview')
    return data, 1 + len(overdue) + len(limits)


def list_accounts(ctx, args):
    reader = ctx.reader
    balances = reader.balances()
    availability = {row.account_id: row for row in reader.availability().accounts}
    rows, meta = _page(balances.accounts, args['page'] or 1)
    result = []
    for row in rows:
        available = availability.get(row.account_id)
        result.append({
            'account_id': row.account_id,
            'bank_name': to_data(row.bank_name),
            'account_name': to_data(row.account_name),
            'currency': row.currency,
            'balance': money(row.native),
            'balance_in_base_currency': money(row.value),
            'earmarked': None if available is None else money(available.reserved),
            'available': None if available is None else money(available.available),
            'planning_enabled': row.planning_enabled,
            'opening_date_unknown': row.opening_date_unknown,
        })
    data = {'accounts': result, **meta, 'total_in_base_currency': money(balances.total),
            'completeness': balances.completeness.to_json(), 'derived_rows': ctx.ledger()}
    return data, len(result)


def _instrument(item, ctx):
    if item.credit_card_id:
        return {'type': 'credit_card', 'id': item.credit_card_id, 'name': record_text(item.credit_card.name)}
    if item.debit_card_id:
        return {'type': 'debit_card', 'id': item.debit_card_id, 'name': record_text(item.debit_card.name)}
    account = item.payment_account
    if not ctx.allows('accounts'):
        return {'type': 'account', 'id': account.pk}
    return {'type': 'account', 'id': account.pk, 'name': record_text(account.name)}


def _transaction_row(item, ctx):
    account = item.payment_account
    return {
        'transaction_id': item.pk,
        'date': item.date.isoformat(),
        'title': record_text(item.display_title),
        'kind': item.transaction_type,
        'amount': {'amount': format(item.amount, 'f'), 'currency': account.currency},
        'category': {'id': item.category_id, 'name': record_text(item.category.name)},
        'payment_channel': item.payment_channel,
        'instrument': _instrument(item, ctx),
        'installments': item.installments,
        'is_fixed': item.is_fixed,
        'requires_confirmation': item.requires_confirmation,
    }


def search_transactions(ctx, args):
    sources = ctx.reader.sources
    category = _owned(sources.categories, args['category_id'])
    account = _owned(sources.accounts_by_id, args['account_id'])
    credit_card = _owned(sources.credit_cards, args['credit_card_id'])
    debit_card = _owned(sources.debit_cards, args['debit_card_id'])
    first, last = _date_value(args['date_from']), _date_value(args['date_to'])
    minimum = None if args['min_amount'] is None else Decimal(args['min_amount'])
    maximum = None if args['max_amount'] is None else Decimal(args['max_amount'])
    text = clean_text(args['text'] or '').casefold()

    def wanted(item):
        if args['kind'] and item.transaction_type != args['kind']:
            return False
        if category is not None and item.category_id != category:
            return False
        if account is not None and item.payment_account.pk != account:
            return False
        if credit_card is not None and item.credit_card_id != credit_card:
            return False
        if debit_card is not None and item.debit_card_id != debit_card:
            return False
        if first is not None and item.date < first or last is not None and item.date > last:
            return False
        if minimum is not None and item.amount < minimum or maximum is not None and item.amount > maximum:
            return False
        return not text or text in clean_text(item.display_title, 1000).casefold()

    rows, meta = _page((item for item in sources.transactions if wanted(item)), args['page'] or 1)
    data = {'transactions': [_transaction_row(item, ctx) for item in rows], **meta,
            'order': 'date descending', 'amounts': 'native transaction totals in the account currency'}
    _note_omitted(ctx, data, 'search_transactions')
    return data, len(rows)


def get_transaction(ctx, args):
    sources = ctx.reader.sources
    found = {item.pk: item for item in sources.transactions}
    item = found.get(args['transaction_id'])
    if item is None:
        raise ToolError('not_found', STATUS_REFUSED)
    sources.load_splits()
    data = _transaction_row(item, ctx)
    _note_omitted(ctx, data, 'get_transaction')
    data.update({
        'installment_start': item.installment_start,
        'fixed_until': None if item.fixed_until is None else item.fixed_until.isoformat(),
        'category_splits': [{'category_id': split.category_id, 'name': record_text(split.category.name),
                             'amount': format(split.amount, 'f')} for split in item.splits.all()],
    })
    # Notes leave the installation only with both the user setting (A15) and
    # an explicit request of this call.
    if not ctx.include_notes:
        data['notes'], data['notes_status'] = None, 'not_shared_by_user_settings'
    elif not args['include_notes']:
        data['notes'], data['notes_status'] = None, 'not_requested'
    else:
        data['notes'] = record_text(item.notes, NOTE_CHARS) if item.notes else None
        data['notes_status'] = 'shared'
    return data, 1


def list_invoices(ctx, args):
    reader = ctx.reader
    card = _owned(reader.sources.credit_cards, args['card_id'])
    months = args['months'] or 6
    first = _add_months(reader.today.replace(day=1), -(months - 1))
    invoices = reader.invoices(open_only=False, card_id=card)
    chosen = [row for row in invoices.rows if row.reference_month >= first or row.status != CardInvoice.Status.PAID]
    rows, left = _first(chosen)
    debt = reader.card_debt()
    debt_rows = [row for row in debt.rows if card is None or row.card_id == card]
    debt_shown, debt_left = _first(debt_rows)
    data = {
        'invoices': to_data(tuple(rows)), 'invoices_not_shown': left,
        'window_first_month': first.isoformat()[:7],
        'card_debt': to_data(tuple(debt_shown)), 'card_debt_rows_not_shown': debt_left,
        'card_debt_total': money(debt.debt_total), 'card_credit_total': money(debt.credit_total),
        'completeness': debt.completeness.to_json(), 'derived_rows': ctx.ledger(),
    }
    return data, len(rows) + len(debt_shown)


# The fields of PlanMonth that hold figures or names of another area than the
# plan. A field leaves the get_month_plan result when the user excludes one of
# its areas (finding S-5).
PLAN_FIELD_AREAS = {
    'available_now': ('accounts',),
    'cash_remainder': ('accounts',),
    'lowest_point': ('accounts',),
    'daily_complete': ('accounts',),
    'left_to_spend': ('accounts',),
    'limited_by': ('accounts',),
    'redeemable_pots': ('investments',),
    'contributions': ('goals',),
    'unreserved_contributions': ('goals',),
    'earlier_contributions': ('goals',),
    'next_invoices': ('invoices',),
}
INVOICE_DUE_KINDS = ('invoice', 'overdue_invoice')


def get_month_plan(ctx, args):
    reader = ctx.reader
    plan = reader.plan_month(_month_value(args['month']))
    data = {}
    for name in ('month', 'state', 'projection', 'available_now', 'redeemable_pots', 'target', 'paid', 'due',
                 'plan_remainder', 'cash_remainder', 'lowest_point', 'daily_complete', 'left_to_spend',
                 'limited_by', 'unreserved_contributions', 'earlier_contributions', 'completeness'):
        if ctx.allows(*PLAN_FIELD_AREAS.get(name, ())):
            data[name] = to_data(getattr(plan, name))
    count = 0
    for name in ('limits', 'contributions', 'due_items', 'next_invoices'):
        if not ctx.allows(*PLAN_FIELD_AREAS.get(name, ())):
            continue
        rows, left = _first(getattr(plan, name))
        rows = to_data(tuple(rows))
        if name == 'due_items' and not ctx.allows('invoices'):
            # The amount stays in the plan total; the card name and id leave.
            for row in rows:
                if row['kind'] in INVOICE_DUE_KINDS:
                    row['label'] = row['card_id'] = None
        data[name], data[f'{name}_not_shown'] = rows, left
        count += len(rows)
    data['derived_rows'] = ctx.ledger()
    _note_omitted(ctx, data, 'get_month_plan')
    return data, count


def list_goals(ctx, args):
    goals = ctx.reader.goals(include_archived=bool(args['include_archived']))
    rows, meta = _page(goals.rows, args['page'] or 1)
    result = []
    for row in rows:
        item = to_data(row)
        sources, left = _first(item.pop('sources'), 5)
        item['sources'], item['sources_not_shown'] = sources, left
        result.append(item)
    data = {'goals': result, **meta, 'month': goals.month.isoformat(),
            'completeness': goals.completeness.to_json()}
    return data, len(result)


def get_forecast(ctx, args):
    forecast = ctx.reader.forecast(args['months'] or 6)
    data = {'start': forecast.start.isoformat(), 'basis': forecast.basis.value,
            'months': to_data(forecast.months), 'completeness': forecast.completeness.to_json(),
            'derived_rows': ctx.ledger(),
            'meaning': 'A projection from recorded and scheduled records; not a realized balance.'}
    return data, len(forecast.months)


def get_portfolio(ctx, args):
    reader = ctx.reader
    # base_currency is passed, so the valuation never calls
    # UserPreference.for_user, which can create a row.
    snapshot = get_portfolio_valuation(
        ctx.user, as_of=reader.today, purpose=InvestmentProduct.Purpose.INVESTMENT,
        base_currency=reader.base_currency, conversion=reader.conversion)
    rows = [row for row in snapshot['positions'] if row['quantity'] or row['valuation']]
    rows.sort(key=lambda row: (row['base_value'] is None, -(row['base_value'] or 0)))
    shown, left = _first(rows)
    base = reader.base_currency

    def base_money(value):
        return None if value is None else money(Money(Decimal(value), base))

    positions = [{
        'product_id': row['product'].pk, 'asset_id': row['asset'].pk,
        'bank_name': record_text(row['product'].bank.name),
        'product_name': record_text(row['product'].name),
        'asset_name': record_text(row['asset'].name),
        'asset_code': record_text(row['asset'].code, 40),
        'currency': row['asset'].currency,
        'quantity': format(row['quantity'], 'f'),
        'value': money(Money(Decimal(row['valuation']), row['asset'].currency)),
        'value_in_base_currency': base_money(row['base_value']),
        'cost_in_base_currency': base_money(row['base_cost']),
        'unrealized_gain_in_base_currency': base_money(row['base_unrealized_gain']),
        'market_price_available': row['market_available'],
        'archived': row['asset'].is_archived,
    } for row in shown]
    data = {
        'as_of': snapshot['as_of'].isoformat(), 'positions': positions, 'positions_not_shown': left,
        'total': base_money(snapshot['total']), 'cost_total': base_money(snapshot['cost_total']),
        'unrealized_total': base_money(snapshot['unrealized_total']),
        'realized_total': base_money(snapshot['realized_total']),
        'yield_total': base_money(snapshot['yield_total']),
        'missing_currencies': list(snapshot['missing_currencies']),
        'positions_without_price': len(snapshot['missing_prices']),
        'complete': snapshot['complete'],
        'meaning': 'Values use the last recorded price of each asset; not a market quote.',
    }
    return data, len(positions)


def get_category_report(ctx, args):
    reader = ctx.reader
    first = _month_value(args['first_month']) or reader.today.replace(day=1)
    months = args['months'] or 1
    basis = Basis(args['basis'] or Basis.PAYMENT)
    period = Period.window(first, months)
    spending = reader.spending(period, basis, Breakdown.CATEGORY)
    rows, left = _first(spending.rows)
    omitted = sum((row.total.amount for row in spending.rows[PAGE_SIZE:]), Decimal('0'))
    data = {
        'first_month': first.isoformat()[:7], 'months': months, 'basis': basis.value,
        'categories': [{'category_id': row.ref_id, 'name': to_data(row.label), 'total': money(row.total)}
                       for row in rows],
        'categories_not_shown': left,
        'categories_not_shown_total': money(Money(omitted, reader.base_currency)) if left else None,
        'category_rows_total': money(spending.rows_total),
        'bank_costs': money(spending.bank_costs),
        'total': money(spending.total),
        'completeness': spending.completeness.to_json(),
    }
    return data, len(rows)


def get_exchange_rates(ctx, args):
    rates = ExchangeRate.objects.filter(user=ctx.user)
    if args['from_currency']:
        rates = rates.filter(from_currency=args['from_currency'])
    if args['to_currency']:
        rates = rates.filter(to_currency=args['to_currency'])
    # The notes of a rate are not sent (minimization).
    found = list(rates.order_by('-effective_date', '-created_at').values_list(
        'from_currency', 'to_currency', 'rate', 'effective_date')[:PAGE_SIZE + 1])
    rows = [{'from_currency': source, 'to_currency': target, 'rate': format(rate, 'f'),
             'effective_date': when.isoformat()} for source, target, rate, when in found[:PAGE_SIZE]]
    data = {'rates': rows, 'has_more': len(found) > PAGE_SIZE,
            'meaning': 'Rates that the user recorded; not market quotes.'}
    return data, len(rows)


def simulate_month(ctx, args):
    """Apply hypothetical changes to the baseline of one month, in memory only.

    ``queries.forecast.forecast`` refuses adjustments until R6, so this tool
    reads the baseline forecast and plan of the month and applies the changes
    to their totals. A category reduction cannot exceed the part of that
    category's month spending that is not realized yet: spending that already
    happened cannot be undone by a plan.
    """
    reader = ctx.reader
    today_month = reader.today.replace(day=1)
    month = _month_value(args['month']) or today_month
    if month < today_month or month > _add_months(today_month, 11):
        raise ToolError('invalid_arguments')
    base = reader.base_currency
    zero = Decimal('0.00')
    forecast = reader.forecast(1, start=month)
    baseline = forecast.months[0]
    plan = reader.plan_month(month)
    period = Period((month,))
    full = {row.ref_id: row.total.amount
            for row in reader.spending(period, Basis.PAYMENT, Breakdown.CATEGORY).rows}
    realized = {row.ref_id: row.total.amount for row in reader.spending(
        period, Basis.PAYMENT, Breakdown.CATEGORY, through=reader.today).rows} if month == today_month else {}
    expense, income, reduction = zero, zero, zero
    applied = []
    for change in args['changes']:
        amount = Decimal(change['amount'])
        entry = {'kind': change['kind'], 'requested': format(amount, 'f')}
        if change['kind'] == 'category_reduction':
            category = change['category_id']
            if category is None:
                raise ToolError('invalid_arguments')
            _owned(reader.sources.categories, category)
            open_part = max(full.get(category, zero) - realized.get(category, zero), zero)
            amount = min(amount, open_part)
            entry.update(category_id=category, name=record_text(reader.sources.categories[category].name),
                         applied=format(amount, 'f'), limited_to_unrealized_spending=amount < Decimal(entry['requested']))
            reduction += amount
        elif change['category_id'] is not None:
            raise ToolError('invalid_arguments')
        else:
            entry['applied'] = format(amount, 'f')
            if change['kind'] == 'extra_expense':
                expense += amount
            else:
                income += amount
        applied.append(entry)

    def shifted(value, delta):
        return None if value is None else value + Money(delta, base)

    cash_delta = income - expense + reduction
    plan_remainder = shifted(plan.plan_remainder, reduction - expense)
    cash_remainder = shifted(plan.cash_remainder, cash_delta)
    if plan.left_to_spend is None or cash_remainder is None:
        left = None
    elif plan_remainder is None:
        left = cash_remainder
    else:
        left = min(plan_remainder, cash_remainder, key=lambda value: value.amount)
    data = {
        'saved': False,
        'month': month.isoformat()[:7],
        'currency_of_changes': base,
        'changes': applied,
        'baseline': {'income': money(baseline.income), 'spending': money(baseline.spending),
                     'result': money(baseline.result), 'closing_balance': money(baseline.closing)},
        'adjusted': {'income': money(baseline.income + Money(income, base)),
                     'spending': money(baseline.spending + Money(expense - reduction, base)),
                     'result': money(baseline.result + Money(cash_delta, base)),
                     'closing_balance': money(shifted(baseline.closing, cash_delta))},
        'assumptions': [
            'Amounts of changes are in the base currency and apply to the month as a whole.',
            'The lowest point of the daily cash path is not calculated again.',
            'Nothing is saved: no transaction, budget or reservation is created.',
        ],
        'completeness': forecast.completeness.merge(plan.completeness).to_json(),
    }
    if ctx.allows('plan'):
        # Left to spend depends on the plan remainder, a figure of the plan area.
        data['baseline'].update(left_to_spend=money(plan.left_to_spend), limited_by=plan.limited_by)
        data['adjusted']['left_to_spend'] = money(left)
    _note_omitted(ctx, data, 'simulate_month')
    return data, len(applied)


def _note_omitted(ctx, data, name):
    """Tell the model which excluded areas removed fields of this result."""
    omitted = ctx.omitted(REGISTRY[name].partial_areas)
    if omitted:
        data['omitted_for_excluded_areas'] = omitted


# --- Registry -------------------------------------------------------------

@dataclass(frozen=True)
class Tool:
    """One tool: its provider schema, the data areas it reads and its handler.

    ``areas`` remove the tool when the user excludes one of them;
    ``partial_areas`` only remove fields (see the module text).
    """

    name: str
    description: str
    capability: str
    areas: tuple
    parameters: dict
    handler: object = field(repr=False)
    partial_areas: tuple = ()

    def schema(self):
        return {'name': self.name, 'description': self.description, 'parameters': self.parameters,
                'strict': True}


CHANGE = _object({
    'kind': {'type': 'string', 'enum': ['extra_expense', 'extra_income', 'category_reduction']},
    'amount': AMOUNT,
    'category_id': _nullable({**RECORD_ID, 'description': 'The category of a category_reduction; otherwise null.'}),
})

TOOLS = (
    Tool('get_overview', 'Left to spend, spending, income, available cash and attention items of one month.',
         'the monthly overview: left to spend, spending, income, available cash and attention items',
         ('transactions',),
         _object({'month': _nullable(MONTH)}), get_overview, ('accounts', 'plan', 'invoices')),
    Tool('list_accounts', 'Bank accounts with balances, earmarked and available amounts.',
         'bank accounts, balances and earmarks', ('accounts',),
         _object({'page': _nullable(PAGE)}), list_accounts),
    Tool('search_transactions', 'Search the user\'s transactions with filters. Pages of 20 rows, newest first.',
         'a filtered search of transactions in pages of 20 rows', ('transactions',),
         _object({
             'text': _nullable({'type': 'string', 'maxLength': 80, 'description': 'Text in the title.'}),
             'date_from': _nullable(DATE), 'date_to': _nullable(DATE),
             'kind': _nullable({'type': 'string', 'enum': ['INCOME', 'EXPENSE']}),
             'category_id': _nullable(RECORD_ID), 'account_id': _nullable(RECORD_ID),
             'credit_card_id': _nullable(RECORD_ID), 'debit_card_id': _nullable(RECORD_ID),
             'min_amount': _nullable(AMOUNT), 'max_amount': _nullable(AMOUNT),
             'page': _nullable(PAGE),
         }), search_transactions, ('accounts',)),
    Tool('get_transaction', 'One transaction with its category splits. Notes only when the user shares them.',
         'one transaction in detail', ('transactions',),
         _object({'transaction_id': RECORD_ID,
                  'include_notes': _nullable({'type': 'boolean',
                                              'description': 'True to ask for the notes.'})}),
         get_transaction, ('accounts',)),
    Tool('list_invoices', 'Credit card invoices of recent months, open invoices and card debt.',
         'credit card invoices and card debt', ('invoices',),
         _object({'card_id': _nullable(RECORD_ID),
                  'months': _nullable({'type': 'integer', 'minimum': 1, 'maximum': 24,
                                       'description': 'Months back from this month; null for 6.'})}),
         list_invoices),
    Tool('get_month_plan', 'The plan of one month: spending target, category limits, goal contributions, due items.',
         'the monthly plan: spending target, category limits, goal contributions and due items', ('plan',),
         _object({'month': _nullable(MONTH)}), get_month_plan, ('accounts', 'goals', 'investments', 'invoices')),
    Tool('list_goals', 'Savings goals with backed amounts and projections.',
         'goals, their backed amounts and projections', ('goals',),
         _object({'include_archived': _nullable({'type': 'boolean'}), 'page': _nullable(PAGE)}), list_goals),
    Tool('get_forecast', 'The baseline cash forecast of the next months.',
         'the baseline cash forecast of the next months', ('accounts', 'transactions'),
         _object({'months': _nullable({'type': 'integer', 'minimum': 1, 'maximum': 12,
                                       'description': 'Number of months; null for 6.'})}), get_forecast),
    Tool('get_portfolio', 'Investment positions valued at the last recorded price.',
         'investment positions', ('investments',), _object({}), get_portfolio),
    Tool('get_category_report', 'Spending by category for one or more months.',
         'spending by category', ('transactions',),
         _object({'first_month': _nullable(MONTH),
                  'months': _nullable({'type': 'integer', 'minimum': 1, 'maximum': 12}),
                  'basis': _nullable({'type': 'string', 'enum': ['payment', 'statement'],
                                      'description': 'payment: month of the cash payment; statement: '
                                                     'card statement month.'})}),
         get_category_report),
    Tool('get_exchange_rates', 'Exchange rates that the user recorded, newest first.',
         'recorded exchange rates', ('rates',),
         _object({'from_currency': _nullable(CURRENCY), 'to_currency': _nullable(CURRENCY)}),
         get_exchange_rates),
    Tool('simulate_month', 'What-if calculation of one month with hypothetical changes. Never saves anything.',
         'what-if calculations of one month that never save', ('accounts', 'transactions'),
         _object({'month': _nullable(MONTH),
                  'changes': {'type': 'array', 'minItems': 1, 'maxItems': MAX_CHANGES, 'items': CHANGE}}),
         simulate_month, ('plan',)),
)

REGISTRY = {tool.name: tool for tool in TOOLS}


def enabled_tools(settings):
    """Return the tools that the data scope of ``settings`` allows, in registry order.

    A tool that reads an excluded area is absent: the model does not see it,
    and the dispatcher refuses its name.
    """
    excluded = set(getattr(settings, 'excluded_areas', None) or ())
    return tuple(tool for tool in TOOLS if not excluded.intersection(tool.areas))


def tool_schemas(tools):
    """Return the provider schemas of ``tools``."""
    return tuple(tool.schema() for tool in tools)


# --- Dispatch -------------------------------------------------------------

@dataclass(frozen=True)
class ToolOutcome:
    """The result of one call: the provider content and the audit values.

    ``arguments`` holds the checked arguments, or the raw text when they
    could not be checked; ``ToolInvocation.record`` normalizes it.
    """

    name: str
    content: str
    status: str
    error_code: str = ''
    row_count: int = 0
    result_bytes: int = 0
    arguments: object = None
    duration_ms: int = 0


def _dump(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(',', ':'))


def _size(value):
    return len(_dump(value).encode('utf-8'))


def _lists(value, found):
    if isinstance(value, dict):
        for item in value.values():
            _lists(item, found)
    elif isinstance(value, list):
        found.append(value)
        for item in value:
            _lists(item, found)
    return found


def fit(envelope, limit=MAX_RESULT_BYTES):
    """Return ``(JSON text, too_large)`` of ``envelope`` within ``limit`` bytes.

    A larger result loses the last item of its largest list until it fits,
    and states ``truncated``, the number of removed items and a marker. A
    result that does not fit without its lists becomes an error result.
    """
    if _size(envelope) <= limit:
        return _dump(envelope), False
    removed = 0
    envelope['truncated'] = True
    envelope['truncation'] = {'removed_items': 0, 'marker': TRUNCATION_MARKER}
    while _size(envelope) > limit:
        lists = [items for items in _lists(envelope.get('data'), []) if items]
        if not lists:
            return _dump(_error_envelope(envelope['tool'], 'result_too_large')), True
        largest = max(lists, key=_size)
        largest.pop()
        removed += 1
        envelope['truncation']['removed_items'] = removed
    return _dump(envelope), False


def _error_envelope(name, code):
    return {'tool': name, 'ok': False, 'error': code, 'message': ERROR_MESSAGES[code]}


def _outcome(name, envelope, status, code, rows, arguments, started):
    content, too_large = fit(envelope)
    if too_large:
        status, code, rows = STATUS_ERROR, 'result_too_large', 0
    return ToolOutcome(name=name, content=content, status=status, error_code=code, row_count=rows,
                       result_bytes=len(content.encode('utf-8')), arguments=arguments,
                       duration_ms=int((time.monotonic() - started) * 1000))


def refused(name, code, arguments=None):
    """Return an outcome for a call that the runner refuses before dispatch, for example over budget."""
    return _outcome(name, _error_envelope(name, code), STATUS_REFUSED, code, 0, arguments, time.monotonic())


def dispatch(user, settings, name, arguments, *, tools=None):
    """Run one tool call for the owner ``user`` and return a ``ToolOutcome``.

    ``settings`` is the owner's ``AssistantSettings``; ``tools`` is the
    enabled tool tuple of the reply (``enabled_tools(settings)`` by default).
    Every failure becomes an error result: this function raises only for a
    programming error outside the tool.
    """
    started = time.monotonic()
    enabled = {tool.name: tool for tool in (enabled_tools(settings) if tools is None else tools)}
    tool = enabled.get(name)
    if tool is None:
        return _outcome(name, _error_envelope(name, 'unknown_tool'), STATUS_REFUSED, 'unknown_tool', 0,
                        arguments, started)
    try:
        checked = parse_arguments(tool, arguments)
    except ToolError as error:
        return _outcome(name, _error_envelope(name, error.code), error.status, error.code, 0, arguments, started)
    status, code, rows = STATUS_OK, '', 0
    guard = None
    # Inside a caller's transaction, a savepoint opened before the guard
    # keeps a refused write from marking that transaction for rollback.
    # Outside a transaction no savepoint is opened: on SQLite, BEGIN
    # IMMEDIATE would take the write lock for a read.
    isolation = transaction.atomic() if connection.in_atomic_block else nullcontext()
    try:
        with isolation, read_only() as guard:
            # The owner is read again, inside the guard, for each call.
            owner = get_user_model().objects.filter(pk=user.pk, is_active=True).first()
            if owner is None:
                raise ToolError('unauthorized', STATUS_REFUSED)
            reader = FinanceReader(owner)
            context = ToolContext(owner, reader, bool(getattr(settings, 'include_notes', False)),
                                  frozenset(getattr(settings, 'excluded_areas', None) or ()))
            data, rows = tool.handler(context, checked)
            envelope = {'tool': name, 'ok': True, 'as_of': reader.today.isoformat(),
                        'base_currency': reader.base_currency, 'data': data, 'truncated': False}
    except WriteRefused:
        status, code = STATUS_REFUSED, 'write_refused'
    except ToolError as error:
        status, code = error.status, error.code
    except OwnershipError:
        status, code = STATUS_REFUSED, 'not_found'
    except ProjectionLimitExceeded:
        status, code = STATUS_ERROR, 'ledger_limit'
    except (ValueError, ValidationError, InvalidOperation):
        status, code = STATUS_ERROR, 'invalid_arguments'
    except Exception:
        status, code = STATUS_ERROR, 'tool_failed'
    # A refusal that the tool caught still makes the call refused: its data
    # can be incomplete, and the attempt must show in the audit.
    if guard is not None and guard.refused:
        status, code = STATUS_REFUSED, 'write_refused'
    if status == STATUS_OK and time.monotonic() - started > TOOL_SECONDS:
        status, code = STATUS_TIMEOUT, 'timeout'
    if status != STATUS_OK:
        return _outcome(name, _error_envelope(name, code), status, code, 0, checked, started)
    return _outcome(name, envelope, status, code, rows, checked, started)
