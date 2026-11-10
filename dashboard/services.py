"""Dashboard and Analytics adapters over the read layer (docs/apps/dashboard.md#overview).

Since package 2.2 these functions calculate no spending, income or balance.
They read ``queries.reader.FinanceReader`` and keep the dict shapes of the
dashboard: presentation stays here (the top rows, shares, bar widths, the
flags of each month and the period of the selected month).

Terms:

- The *basis* (``queries.types.Basis``) selects the month that receives a
  card expense: the due month of its statement (``PAYMENT``) or its
  statement month (``STATEMENT``). The views always give it: Home uses
  ``PAYMENT`` (R9) and Analytics the parsed ``basis`` query. The public
  functions default to ``STATEMENT``, the basis of their callers before
  package 2.2.
- A *reader* belongs to one request and one user. A function without
  ``reader`` creates its own; a reader of another user raises ``ValueError``.

Each reader read uses the ledger rows as they are. The views call the
read-only ``transactions.services.read_ledger_state`` and never synchronize;
the triggers of ``transactions.ledger_state`` keep the rows current.
"""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from django.utils.translation import gettext_lazy as _

from queries.forecast import investment_flows
from queries.reader import FinanceReader
from queries.spending import instrument_activity, month_flows
from queries.types import Basis, Breakdown, Period
from queries.valuation import month_end


ZERO = Decimal('0.00')
OUTLOOK_MONTHS = 6
EVOLUTION_MONTHS = 12
EVOLUTION_PAST_MONTHS = 5
TOP_CATEGORIES = 6
TOP_INSTRUMENTS = 8
DASHBOARD_PREVIEW_LIMIT = 5
FLOW_KEYS = ('income', 'expenses', 'investments', 'withdrawals', 'balance')
ONE_USER = 'Reporting reads belong to exactly one user.'


def add_months(year, month, offset):
    index = year * 12 + month - 1 + offset
    return index // 12, index % 12 + 1


def _shift(month, offset):
    """Return the first day of the month ``offset`` months after the month of ``month``."""
    return date(*add_months(month.year, month.month, offset), 1)


def _reader(user, *, reader=None, conversion=None, today=None):
    """Return the ``FinanceReader`` of ``user`` for one read.

    - ``reader``: the reader of the request. It must belong to ``user``.
    - ``conversion``: the ``ConversionContext`` of a caller without a reader;
      a new reader uses its base currency.
    - ``today``: the financial date of the read. When it differs from the date
      of ``reader``, a new reader with the same base currency is returned.
    """
    if conversion is not None:
        conversion.check_user(user)
    if reader is None:
        base = None if conversion is None else conversion.base_currency
        return FinanceReader(user, today=today, base_currency=base)
    if reader.user.pk != user.pk:
        raise ValueError(ONE_USER)
    if today is not None and today != reader.today:
        return FinanceReader(user, today=today, base_currency=reader.base_currency)
    return reader


def _months(year, month, months, today):
    """Return the months of a report read: ``months`` months back from today, or one month."""
    if year is None or month is None:
        return Period.trailing(today.replace(day=1), months)
    return Period.month(year, month)


# Monthly flows.


def _empty_flow():
    return {
        'income': ZERO,
        'expenses': ZERO,
        'investments': ZERO,
        'withdrawals': ZERO,
        'balance': ZERO,
        'missing_currencies': [],
    }


def _remaining_flow(full_month, through_cutoff):
    remaining = {
        key: full_month[key] - through_cutoff[key]
        for key in FLOW_KEYS
    }
    remaining['missing_currencies'] = full_month['missing_currencies']
    return remaining


def _flows(reader, month, basis, *, through=None):
    """Return the flows of one month: income, expenses (bank costs included), investments, withdrawals, balance.

    ``balance`` is ``income + withdrawals - expenses - investments``, in this
    operand order. ``missing_currencies`` lists the currencies without a rate
    of these five values only.
    """
    flows = month_flows(reader, month, basis, through=through)
    missing = set(flows.missing)
    investments, withdrawals = investment_flows(reader, (month,), missing, through=through)
    income, expenses = flows.income.amount, flows.expenses.amount
    return {
        'income': income,
        'expenses': expenses,
        'investments': investments,
        'withdrawals': withdrawals,
        'balance': income + withdrawals - expenses - investments,
        'missing_currencies': sorted(missing),
    }


def _month_rows(reader, start, count, basis):
    """Return ``(month, flows, closing)`` for ``count`` months from ``start``, and their missing currencies.

    ``closing`` is the projected balance at the month end. The missing
    currencies are those of the flows and of the closings; the flows of each
    row keep only their own.
    """
    rows = []
    missing = set()
    # One read of all months expands each source once over their reference
    # months; the reads of each month below then use the month cache of the
    # reader instead of a new expansion for each month.
    reader.report_sources.occurrences(Period.window(start, count).months, basis)
    for step in range(count):
        month = _shift(start, step)
        flows = _flows(reader, month, basis)
        closing = reader.balances(month_end(month), projected=True)
        missing.update(flows['missing_currencies'])
        missing.update(closing.completeness.missing_currencies)
        rows.append((month, flows, closing.total.amount))
    return rows, missing


def _period(today, year, month):
    """Return the period keys of the selected month.

    The cutoff is today for the current month, the month end for a past month
    and None for a future month.
    """
    selected = date(year, month, 1)
    is_current_month = (year, month) == (today.year, today.month)
    is_future_month = (year, month) > (today.year, today.month)
    if is_future_month:
        period_kind, cutoff = 'future', None
    elif is_current_month:
        period_kind, cutoff = 'current', today
    else:
        # An explicitly back-referenced credit can be posted after month end.
        # It adjusts the statement, but was not realized at this dated cutoff.
        period_kind, cutoff = 'past', month_end(selected)
    return {
        'selected_year': year,
        'selected_month': month,
        'selected_month_date': selected,
        'period_kind': period_kind,
        'period_cutoff': cutoff,
        'is_current_month': is_current_month,
        'is_future_month': is_future_month,
    }


def _performance(reader, period, basis):
    month = period['selected_month_date']
    full_month = _flows(reader, month, basis)
    through_cutoff = _empty_flow() if period['is_future_month'] else _flows(
        reader, month, basis, through=period['period_cutoff'],
    )
    return {
        'through_cutoff': through_cutoff,
        'remaining': _remaining_flow(full_month, through_cutoff),
        'full_month': full_month,
    }


# Category rows.


def _category_rows(spent, *, limit=TOP_CATEGORIES):
    """Return the category rows of a ``Spending`` read with ``by=CATEGORY``, in ranked order.

    A row is ``{id, name, total, share, bar_width}``. ``share`` is the share
    of the positive category totals, in percent with one decimal place.
    """
    rows = [{'id': row.ref_id, 'name': str(row.label), 'total': row.total.amount} for row in spent.rows]
    positive_total = sum((max(ZERO, row['total']) for row in rows), ZERO)
    shown = rows if limit is None else rows[:limit]
    for row in shown:
        row['share'] = round(float(max(ZERO, row['total']) / positive_total) * 100, 1) if positive_total else 0
        # Geometry and the displayed percentage share one denominator. Credits
        # keep their signed amount but cannot become a positive spending bar.
        row['bar_width'] = row['share']
    return shown


def _month_categories(reader, period, basis):
    """Return the category keys of the selected month and their missing currencies.

    The categories count only realized amounts through the cutoff of a
    current or past month.
    """
    spent = reader.spending(Period((period['selected_month_date'],)), basis, Breakdown.CATEGORY,
                            through=period['period_cutoff'])
    rows = _category_rows(spent, limit=None)
    shown, remaining = rows[:TOP_CATEGORIES], rows[TOP_CATEGORIES:]
    category_total = spent.rows_total.amount
    positive_total = sum((max(ZERO, row['total']) for row in rows), ZERO)
    other_positive = sum((max(ZERO, row['total']) for row in remaining), ZERO)
    other = {
        'total': sum((row['total'] for row in remaining), ZERO),
        'positive_total': other_positive,
        'share': round(float(other_positive / positive_total) * 100, 1) if positive_total else 0,
        'count': len(remaining),
    } if remaining else None
    return {
        'expense_categories': shown,
        'expense_categories_other': other,
        'expense_category_total': category_total,
        'expense_category_positive_total': positive_total,
        'expense_category_credit_total': category_total - positive_total,
    }, set(spent.completeness.missing_currencies)


def _outlook(reader, period, basis):
    """Return the six outlook rows from the selected month and their missing currencies."""
    today = reader.today
    rows, missing = _month_rows(reader, period['selected_month_date'], OUTLOOK_MONTHS, basis)
    return [
        {
            'year': month.year,
            'month': month.month,
            'date': month,
            'is_current_month': (month.year, month.month) == (today.year, today.month),
            'is_selected_month': offset == 0,
            **flows,
            'projected_balance': closing,
        }
        for offset, (month, flows, closing) in enumerate(rows)
    ], missing


# Live panels.


@dataclass(frozen=True)
class InvoiceLink:
    """A manual card invoice that a projected balance subtracts.

    ``str()`` is the label of ``CardInvoice``: ``<card name> - YYYY-MM``.
    """

    pk: int
    card_name: str
    reference_month: date
    due_date: date

    def __str__(self):
        return f'{self.card_name} - {self.reference_month:%Y-%m}'


@dataclass(frozen=True)
class OpenInvoice:
    """One row of the Home list of open invoices, from ``FinanceReader.invoices``.

    ``card`` is the owned card instance of the reader. ``status`` is the
    status as of the reader's today; ``confirmed_amount`` is the sum of the
    payments through that date.
    """

    pk: int
    card: object
    reference_month: date
    due_date: date
    manual_settlement: bool
    status: str
    amount: Decimal
    confirmed_amount: Decimal
    remaining_amount: Decimal

    def __str__(self):
        return f'{self.card.name} - {self.reference_month:%Y-%m}'


def _account_rows(reader, found):
    """Return the account rows of a ``Balances`` read, each with its owned ``BankAccount`` instance."""
    accounts = reader.sources.accounts_by_id
    rows = []
    for row in found.accounts:
        account = accounts[row.account_id]
        rows.append({
            'account': account,
            'label': f'{account.bank.name} > {account.name}',
            'currency': row.currency,
            'native_balance': row.native.amount,
            'converted_balance': None if row.value is None else row.value.amount,
            'recorded_native_balance': row.recorded_native.amount,
            'recorded_converted_balance': None if row.recorded_value is None else row.recorded_value.amount,
            'invoice_obligations': [
                {
                    'invoice': InvoiceLink(item.invoice_id, str(item.card_name), item.reference_month, item.due_date),
                    'native_amount': item.native.amount,
                    'converted_amount': None if item.value is None else item.value.amount,
                }
                for item in row.obligations
            ],
            'opening_date_unknown': row.opening_date_unknown,
        })
    return rows


def _open_invoices(reader, through=None):
    """Return the ``OpenInvoice`` rows of the unpaid invoices.

    ``through`` is None (all rows), or the first day of the last statement
    month to keep.
    """
    cards = reader.sources.credit_cards
    return [
        OpenInvoice(row.invoice_id, cards[row.card_id], row.reference_month, row.due_date, row.manual_settlement,
                    row.status, row.amount.amount, row.paid.amount, row.remaining.amount)
        for row in reader.invoices(open_only=True).rows
        if through is None or row.reference_month.replace(day=1) <= through
    ]


def _availability(reader):
    """Return the keys of ``templates/banking/_availability.html`` from ``FinanceReader.availability``."""
    found = reader.availability()
    return {
        'as_of': found.as_of,
        'base_currency': reader.base_currency,
        'available_total': found.available_total.amount,
        'bank_total': found.bank_total.amount,
        'pot_total': found.pot_total.amount,
        'reserved_total': found.reserved_total.amount,
        'reserve_shortfall': found.reserve_shortfall.amount,
        'missing_currencies': list(found.completeness.missing_currencies),
    }


def live_panels(reader, *, current=None, statements_through=None):
    """Return the Home panels that do not depend on the selected month.

    These are the planning availability, the account balances today and the
    open invoices as of today. ``current`` is the ``Balances`` read of today
    when the caller has it. ``statements_through`` is None, or the first day
    of the last statement month of the open invoices; the Home view gives the
    last month of the forecast window.
    """
    current = reader.balances() if current is None else current
    accounts = _account_rows(reader, current)
    invoices = _open_invoices(reader, statements_through)
    account_preview = accounts[:DASHBOARD_PREVIEW_LIMIT]
    invoice_preview = invoices[:DASHBOARD_PREVIEW_LIMIT]
    return {
        'current_balance': current.total.amount,
        'planning_availability': _availability(reader),
        'account_balances': accounts,
        'account_balances_preview': account_preview,
        'account_balances_hidden': max(0, len(accounts) - len(account_preview)),
        'open_invoices': invoices,
        'open_invoices_preview': invoice_preview,
        'open_invoices_hidden': max(0, len(invoices) - len(invoice_preview)),
        'next_invoice': invoices[0] if invoices else None,
    }


# Page reads.


def month_performance(reader, year, month, *, basis):
    """Return the Home month keys: the period, ``performance`` and its missing currencies.

    ``performance`` has the flows of the full month, through the cutoff and
    the remaining part. ``missing_currencies`` covers only these flows: the
    other Home panels show native amounts or their own warning.
    """
    period = _period(reader.today, year, month)
    performance = _performance(reader, period, Basis(basis))
    missing = set(performance['full_month']['missing_currencies'])
    missing.update(performance['through_cutoff']['missing_currencies'])
    return {**period, 'performance': performance, 'missing_currencies': sorted(missing)}


def month_analysis(reader, year, month, *, basis):
    """Return the keys of the monthly Analytics island: the period, the categories and the outlook.

    ``missing_currencies`` covers the categories, the outlook flows and the
    projected balances of the outlook.
    """
    basis = Basis(basis)
    period = _period(reader.today, year, month)
    categories, missing = _month_categories(reader, period, basis)
    outlook, outlook_missing = _outlook(reader, period, basis)
    performance = _performance(reader, period, basis)
    performance_missing = {*performance['full_month']['missing_currencies'], *performance['through_cutoff']['missing_currencies']}
    return {**period, **categories, 'outlook': outlook, 'performance': performance,
            'missing_currencies': sorted(missing | outlook_missing | performance_missing)}


def get_dashboard_summary(user, year=None, month=None, *, conversion=None, basis=Basis.STATEMENT, reader=None):
    """Return all month keys of Home and Analytics and the live panels, in one dict.

    This is the adapter for direct callers. The views read only the parts
    that they render (``month_performance``, ``month_analysis`` and
    ``live_panels``). ``missing_currencies`` is the union of all parts.
    """
    basis = Basis(basis)
    reader = _reader(user, reader=reader, conversion=conversion)
    today = reader.today
    year = year or today.year
    month = month or today.month
    period = _period(today, year, month)
    performance = _performance(reader, period, basis)
    selected = performance['full_month']
    categories, category_missing = _month_categories(reader, period, basis)
    outlook, outlook_missing = _outlook(reader, period, basis)
    current = reader.balances(today)
    # The month end before the current month adds only its missing currencies.
    current_period_start = reader.balances(month_end(_shift(today, -1)))
    period_start = reader.balances(month_end(_shift(period['selected_month_date'], -1)), projected=True)
    period_start_total = period_start.total.amount
    projected_total = outlook[0]['projected_balance']
    missing = set(current.completeness.missing_currencies)
    missing.update(current_period_start.completeness.missing_currencies)
    missing.update(period_start.completeness.missing_currencies)
    missing.update(category_missing, outlook_missing, selected['missing_currencies'])
    if period['is_future_month']:
        cash_change_through_cutoff = ZERO
    elif period['is_current_month']:
        cash_change_through_cutoff = current.total.amount - period_start_total
    else:
        cash_change_through_cutoff = projected_total - period_start_total
    return {
        **period,
        **live_panels(reader, current=current),
        'period_opening_balance': period_start_total,
        'period_closing_balance': projected_total,
        'cash_change_through_cutoff': cash_change_through_cutoff,
        'balance_change_full_month': projected_total - period_start_total,
        'cash_change_full_month': projected_total - period_start_total,
        'performance': performance,
        'projected_balance': projected_total,
        'income_month': selected['income'],
        'expense_month': selected['expenses'],
        'investment_month': selected['investments'],
        'withdrawal_month': selected['withdrawals'],
        # This card reconciles with the two balance cards: cash closing
        # follows invoice due dates on both bases.
        'balance_month': projected_total - period_start_total,
        **categories,
        'missing_currencies': sorted(missing),
        'outlook': outlook,
    }


def _instrument_rows(found):
    """Return the dict of an instrument read: the rows in ranked order, the top rows with their shares.

    ``missing_currencies`` is the completeness of the whole read. For an
    expense read it also names the currency of a bank cost without a rate,
    although no row contains bank costs (docs/apps/dashboard.md#coverage-of-expense-breakdowns).
    """
    rows = [{'key': row.key, 'label': str(row.label), 'total': row.total.amount} for row in found.rows]
    positive_total = sum((max(ZERO, row['total']) for row in rows), ZERO)
    shown = rows[:TOP_INSTRUMENTS]
    for row in shown:
        row['share'] = round(float(max(ZERO, row['total']) / positive_total) * 100, 1) if positive_total else 0
    return {
        'total': found.rows_total.amount,
        'instruments': shown,
        'shown': len(shown),
        'used': len(rows),
        'missing_currencies': list(found.completeness.missing_currencies),
    }


def get_expenses_by_instrument(user, year=None, month=None, months=1, *, conversion=None, basis=Basis.STATEMENT,
                               reader=None):
    """Return the expenses of each account or card: one month, or ``months`` months back from today."""
    reader = _reader(user, reader=reader, conversion=conversion)
    period = _months(year, month, months, reader.today)
    return _instrument_rows(reader.spending(period, basis, Breakdown.INSTRUMENT))


def get_income_by_account(user, year=None, month=None, months=1, *, conversion=None, reader=None):
    """Return the income of each account: one month, or ``months`` months back from today."""
    reader = _reader(user, reader=reader, conversion=conversion)
    period = _months(year, month, months, reader.today)
    return _instrument_rows(reader.income(period, Breakdown.INSTRUMENT))


def get_instrument_activity(user, year=None, month=None, months=1, *, window=None, conversion=None,
                            basis=Basis.STATEMENT, reader=None):
    """Return the largest accounts and cards, ranked by all money moved (expenses and income).

    ``window`` lists ``(year, month)`` pairs in addition order. A month
    before year 1 has no amount and is left out.
    """
    reader = _reader(user, reader=reader, conversion=conversion)
    if window is not None:
        months_of_window = tuple(date(year, month, 1) for year, month in window if year >= 1)
        period = Period(months_of_window) if months_of_window else None
    else:
        period = _months(year, month, months, reader.today)
    if period is None:
        return {'instruments': [], 'expense_total': ZERO, 'income_total': ZERO, 'shown': 0, 'used': 0,
                'missing_currencies': []}
    activity = instrument_activity(reader, period, basis)
    rows = [
        {
            'key': row.key,
            'label': str(row.label),
            'short_label': str(row.short_label),
            'bank_label': str(row.group_label),
            'expense_total': row.expenses.amount,
            'income_total': row.income.amount,
        }
        for row in activity.rows
    ]
    # A stable sort: equal totals keep the first-touch order of the read.
    ranked = sorted(rows, key=lambda row: row['expense_total'] + row['income_total'], reverse=True)
    shown = ranked[:TOP_INSTRUMENTS]
    for row in shown:
        row['total_moved'] = row['expense_total'] + row['income_total']
    bank_totals = {}
    for row in shown:
        bank_totals[row['bank_label']] = (
            bank_totals.get(row['bank_label'], ZERO) + row['total_moved']
        )
    shown.sort(
        key=lambda row: (
            -bank_totals[row['bank_label']],
            row['bank_label'].casefold(),
            -row['total_moved'],
            row['short_label'].casefold(),
        )
    )
    return {
        'instruments': shown,
        'expense_total': activity.expenses.amount,
        'income_total': activity.income.amount,
        'shown': len(shown),
        'used': len(ranked),
        'missing_currencies': list(activity.completeness.missing_currencies),
    }


def get_account_evolution(user, offset=0, *, conversion=None, basis=Basis.STATEMENT, reader=None, categories=True):
    """Return twelve months of flows and projected closing balances around the anchor month.

    The anchor is the month ``offset`` months from today; the window starts
    ``EVOLUTION_PAST_MONTHS`` months before it. ``categories=False`` skips the
    twelve-month category rows, which Analytics does not render;
    ``expenses_by_category`` is then empty.
    """
    basis = Basis(basis)
    reader = _reader(user, reader=reader, conversion=conversion)
    today = reader.today
    anchor_year, anchor_month = add_months(today.year, today.month, offset)
    start = _shift(date(anchor_year, anchor_month, 1), -EVOLUTION_PAST_MONTHS)
    rows, missing = _month_rows(reader, start, EVOLUTION_MONTHS, basis)
    months = [
        {
            'year': month.year,
            'month': month.month,
            'date': month,
            'is_current_month': (month.year, month.month) == (anchor_year, anchor_month),
            'is_live_month': (month.year, month.month) == (today.year, today.month),
            'is_future': (month.year, month.month) > (today.year, today.month),
            **flows,
            'closing_balance': closing,
        }
        for month, flows, closing in rows
    ]
    opening = reader.balances(month_end(_shift(start, -1)), projected=True)
    missing.update(opening.completeness.missing_currencies)
    current = next(row for row in months if row['is_current_month'])
    category_rows = []
    if categories:
        spent = reader.spending(Period.window(start, EVOLUTION_MONTHS), basis, Breakdown.CATEGORY)
        category_rows = _category_rows(spent)
        missing.update(spent.completeness.missing_currencies)
    balance_today = reader.balances(today)
    missing.update(balance_today.completeness.missing_currencies)
    opening_total = opening.total.amount
    return {
        'months': months,
        'current_month': current,
        'anchor_year': anchor_year,
        'anchor_month': anchor_month,
        'anchor_date': date(anchor_year, anchor_month, 1),
        'is_anchored_today': offset == 0,
        'balance_today': balance_today.total.amount,
        'opening_balance': opening_total,
        'closing_balance': months[-1]['closing_balance'],
        'net_change': months[-1]['closing_balance'] - opening_total,
        'best_month': max(months, key=lambda row: row['balance']),
        'worst_month': min(months, key=lambda row: row['balance']),
        'expenses_by_category': category_rows,
        'missing_currencies': sorted(missing),
    }


def get_expenses_by_recurrence(user, year=None, month=None, months=1, *, conversion=None, basis=Basis.STATEMENT,
                               reader=None):
    """Return the expenses of installments, fixed sources and one-off sources as pie slices.

    The total is the sum of the three buckets; it excludes bank costs.
    ``missing_currencies`` is the completeness of the whole read, so it also
    names the currency of a bank cost without a rate
    (docs/apps/dashboard.md#coverage-of-expense-breakdowns).
    """
    reader = _reader(user, reader=reader, conversion=conversion)
    spent = reader.spending(_months(year, month, months, reader.today), basis, Breakdown.RECURRENCE)
    buckets = {row.key: row.total.amount for row in spent.rows}
    order = (
        ('installment', _('Installments')),
        ('fixed', _('Fixed')),
        ('one_off', _('One-off')),
    )
    slices = []
    # A credit-only bucket is still part of the signed total. Pie geometry can
    # only represent positive slices; composition retains its signed sources.
    positive_total = sum((max(ZERO, value) for value in buckets.values()), ZERO)
    for key, name in order:
        share = round(float(max(ZERO, buckets[key]) / positive_total) * 100, 1) if positive_total else 0
        slices.append(
            {
                'name': name,
                'tone': key,
                'value': buckets[key],
                'share': share,
                'draw': buckets[key] > ZERO,
            }
        )
    drawn = [row for row in slices if row['draw']]
    if drawn:
        correction = round(100 - sum(row['share'] for row in drawn), 1)
        drawn[-1]['share'] = round(drawn[-1]['share'] + correction, 1)
    return {
        'total': spent.rows_total.amount,
        'slices': slices,
        'missing_currencies': list(spent.completeness.missing_currencies),
    }


def get_ledger_snapshot(user, as_of, *, conversion=None, projected=False, forecast_from=None, reader=None):
    """Return the native account balances on ``as_of`` and their converted total.

    With ``projected`` and ``as_of`` on or after ``forecast_from`` (today by
    default), the manual obligations of that date that are due through
    ``as_of`` reduce the balances. Each obligation keeps the key ``invoice``:
    an ``InvoiceLink`` with ``pk``, ``due_date`` and the invoice label.
    """
    reader = _reader(user, reader=reader, conversion=conversion, today=forecast_from)
    found = reader.balances(as_of, projected=projected)
    return {
        'as_of': as_of,
        'total': found.total.amount,
        'accounts': _account_rows(reader, found),
        'missing_currencies': list(found.completeness.missing_currencies),
    }
