# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The month plan and the per-account projected paths (docs/apps/queries.md#month-plan).

``plan_month`` answers "How much can I still spend this month?"
(docs/v2/plan-area.md). ``account_paths`` gives the projected daily path of
each account; ``plan_month`` and the attention items of ``planning`` read it.

Terms (docs/v2/plan-area.md#terms):

- *Paid* is the payment-basis spending of the month realized through the
  earlier of today and the month end. *Due* is the rest of the month's
  payment-basis spending. In the current month, due also contains the
  remainder of manual invoices due before the month (invariant 3, decision
  D4-10) and the expected expenses of earlier months that wait for their
  confirmation (decision D4-09).
- The *earmark* of an account on a day is ``min(requested, max(balance, 0))``,
  where *requested* is the larger of its manual reserve and its goal
  allocations (invariant 6). An account outside planning earmarks all of its
  positive balance, as ``queries.availability`` does.
- The *available money* of a day is the sum of ``balance - earmark`` of the
  bank accounts, in the base currency. Cash pots are not part of it (A4).
- The *cash remainder* is the lowest available money from the start of the
  path to the month end, minus the planned goal contributions that are not
  reserved yet. When a due amount has no date (an overdue invoice or an
  occurrence that waits for its confirmation), the path is not complete: the
  cash remainder then uses the month-end value.
- *Left to spend* is the lower of the plan remainder (target - paid - due)
  and the cash remainder. Without a target, it is the cash remainder (A1).

Results contain no model instances. These reads never write.
"""
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from categories.hierarchy import descendants
from planning.models import CategoryBudget, SpendingTarget
from transactions import schedule
from transactions.models import Transaction

from queries import ledger as ledger_reads
from queries.occurrences import realized_by, realized_date
from queries.types import Basis, Breakdown, Completeness, Money, OwnershipError, Period, RecordText, Result
from queries.valuation import convert_or_missing, month_end, occurrence_value


ZERO = Decimal('0.00')
CENTS = Decimal('0.01')
ONE = Decimal('1')
EXPENSE = Transaction.TransactionType.EXPENSE

PAST, CURRENT, FUTURE = 'past', 'current', 'future'
LIMITED_BY_CASH, LIMITED_BY_PLAN = 'cash', 'plan'
# DueItem.kind values.
DUE_EXPENSE = 'expense'
DUE_INVOICE = 'invoice'
DUE_EXPECTED = 'expected'
DUE_AWAITING = 'awaiting'
DUE_OVERDUE_INVOICE = 'overdue_invoice'
DUE_BANK_COSTS = 'bank_costs'


# --- Per-account paths ---------------------------------------------------


@dataclass(frozen=True, slots=True)
class PathPoint(Result):
    """The projected state of one account on ``date``, in the account currency.

    ``available_value`` is ``available`` in the base currency, as
    ``queries.availability`` converts it: the balance and the earmark are
    converted and rounded to cents separately. It is None without a rate.
    """

    date: date
    balance: Money
    earmark: Money
    available: Money
    available_value: Money | None


@dataclass(frozen=True, slots=True)
class AccountPath(Result):
    """The projected path of one bank account.

    ``requested`` is the earmark that the account asks for (zero outside
    planning, where all of the positive balance is earmarked).
    ``first_shortage_date`` and ``first_shortage_amount`` are the first point
    with a negative balance, or None.
    """

    account_id: int
    bank_id: int
    bank_name: RecordText
    account_name: RecordText
    currency: str
    planning_enabled: bool
    requested: Money
    points: tuple
    first_shortage_date: date | None
    first_shortage_amount: Money | None


@dataclass(frozen=True, slots=True)
class DayAvailable(Result):
    """The available money of all bank accounts on ``date``; None when a rate is missing."""

    date: date
    available: Money | None


@dataclass(frozen=True, slots=True)
class AccountPaths(Result):
    """The projected paths from ``start`` to ``end``.

    The points are the ``queries.ledger.change_dates``: between two points
    no balance changes. ``daily_complete`` is False when the path from today
    contains an amount without a date (an overdue manual obligation or an
    expected occurrence that waits for its confirmation): the projection
    then applies the amount on today, which is not its payment date.
    """

    start: date
    end: date
    accounts: tuple
    days: tuple
    daily_complete: bool
    completeness: Completeness

    @property
    def lowest(self):
        """Return the first ``DayAvailable`` with the lowest amount, or None when a day has no amount."""
        if not self.days or any(day.available is None for day in self.days):
            return None
        return min(self.days, key=lambda day: day.available.amount)


def _in_base(conversion, amount, currency, as_of, rates, missing):
    """Convert and round to cents, as ``get_planning_availability`` does; None without a rate."""
    if not amount:
        return ZERO
    if currency not in rates:
        rates[currency] = convert_or_missing(conversion, ONE, currency, as_of, missing)
    rate = rates[currency]
    return None if rate is None else (amount * rate).quantize(CENTS)


def account_paths(reader, start, end):
    """Return the ``AccountPaths`` of the reader's bank accounts from ``start`` to ``end``.

    Each point uses ``balances(day, projected=True)``. The requested
    earmarks are those of today: goal allocations are current records.
    """
    if type(start) is not date or type(end) is not date:
        raise TypeError('start and end must be dates.')
    if end < start:
        raise ValueError('end must not be before start.')
    today = reader.today
    days = ledger_reads.change_dates(reader, start, end)
    # The goal allocations of each account, as reserved_by_source adds them
    # (active goals only), from the goal plans that the reader keeps.
    named = {}
    for plan in reader.goals().rows:
        if plan.is_archived:
            continue
        for source in plan.sources:
            if source.account_id is not None:
                named[source.account_id] = named.get(source.account_id, ZERO) + source.declared.amount
    accounts = reader.sources.accounts_by_id
    points = {account_id: [] for account_id in accounts}
    totals = []
    missing = set()
    completeness = Completeness()
    for day in days:
        balances = reader.balances(day, projected=True)
        completeness = completeness.merge(balances.completeness)
        rates = {}
        total = ZERO
        known = True
        for row in balances.accounts:
            account = accounts.get(row.account_id)
            if account is None:
                raise OwnershipError()
            balance = row.native.amount
            positive = max(balance, ZERO)
            if account.planning_enabled:
                earmark = min(max(account.reserved_amount, named.get(account.pk, ZERO)), positive)
            else:
                earmark = positive
            balance_value = _in_base(reader.conversion, balance, account.currency, day, rates, missing)
            earmark_value = _in_base(reader.conversion, earmark, account.currency, day, rates, missing)
            value = None if balance_value is None or earmark_value is None else balance_value - earmark_value
            if value is None:
                known = False
            else:
                total += value
            points[account.pk].append(PathPoint(
                day, Money(balance, account.currency), Money(earmark, account.currency),
                Money(balance - earmark, account.currency),
                None if value is None else Money(value, reader.base_currency),
            ))
        totals.append(DayAvailable(day, Money(total, reader.base_currency) if known else None))
    paths = []
    for account in reader.sources.accounts:
        requested = max(account.reserved_amount, named.get(account.pk, ZERO)) if account.planning_enabled else ZERO
        found = next((point for point in points[account.pk] if point.balance.amount < ZERO), None)
        paths.append(AccountPath(
            account.pk, account.bank_id, RecordText(account.bank.name), RecordText(account.name),
            account.currency, account.planning_enabled, Money(requested, account.currency),
            tuple(points[account.pk]),
            None if found is None else found.date, None if found is None else found.balance,
        ))
    daily = reader.daily_balances
    undated = False
    if end >= today and start <= today:
        undated = any(invoice.due_date < today for invoice in daily.manual_obligations(today)) or any(
            occurrence.cash_date < today for _item, occurrence in daily.expected_occurrences(end.replace(day=1)))
    return AccountPaths(start, end, tuple(paths), tuple(totals), not undated,
                        completeness.merge(Completeness(missing)))


# --- Month plan ----------------------------------------------------------


@dataclass(frozen=True, slots=True)
class GoalContribution(Result):
    """The planned contribution of one goal in the month, in the goal currency.

    ``unreserved`` is ``planned - reserved``, at least zero and at most the
    remaining amount of the goal.
    """

    goal_id: int
    name: RecordText
    planned: Money
    reserved: Money
    unreserved: Money


@dataclass(frozen=True, slots=True)
class DueItem(Result):
    """One amount that is still due in the month, in the base currency.

    - ``kind``: ``expense`` (an item without a card), ``invoice`` (the card
      purchases of one card that are due on one date), ``expected`` and
      ``awaiting`` (an occurrence that waits for its confirmation; awaiting:
      its date is before today), ``overdue_invoice`` (a manual invoice due
      before the month) or ``bank_costs``.
    - ``date``: the payment date, or None for an amount without a date
      (``overdue_invoice``, ``bank_costs`` and earlier ``awaiting`` months).
    - ``label``: the item title or the card name; None for bank costs.
    - ``card_id``: the card of an ``invoice`` or ``overdue_invoice`` row.
    - ``source_id``: the transaction id, or the invoice id of an
      ``overdue_invoice`` row.
    """

    date: date | None
    kind: str
    label: RecordText | None
    amount: Money
    card_id: int | None
    source_id: int | None


@dataclass(frozen=True, slots=True)
class LimitRow(Result):
    """One category limit of the month, in the limit currency (decision D4-01).

    ``used`` is the payment-basis spending of the category and its
    subcategories through today; ``due`` is the rest of the month.
    ``remaining`` is ``limit - used``. ``over`` is ``used > limit`` and
    ``forecast_over`` is ``used + due > limit``. ``start_month`` and
    ``end_month`` are the range of the limit row.
    """

    budget_id: int
    category_id: int
    name: RecordText
    currency: str
    limit: Money
    used: Money
    due: Money
    remaining: Money
    over: bool
    forecast_over: bool
    completeness: Completeness
    start_month: date
    end_month: date | None


@dataclass(frozen=True, slots=True)
class NextInvoice(Result):
    """The first open invoice of a card that is due after the month.

    ``so_far`` is the stored invoice amount; ``counts_in`` is the month of
    its due date, the month in which its purchases count (A8).
    """

    card_id: int
    name: RecordText
    so_far: Money
    due_date: date
    counts_in: date


@dataclass(frozen=True, slots=True)
class PlanMonth(Result):
    """The plan of one month (docs/v2/plan-area.md#this-month).

    Amounts are in the reader's base currency unless a field says
    otherwise. ``target`` is in its own currency. A value that needs a
    missing rate is None, never zero. ``state`` is ``past``, ``current`` or
    ``future``. A past month has no cash values and no Left to spend
    (decision D4-21); a future month starts its path on its first day.
    ``unreserved_contributions`` holds the unreserved contributions of the
    month; ``earlier_contributions`` holds those of the earlier months from
    the current month on (zero for the current month). The cash remainder
    subtracts both.
    """

    month: date
    as_of: date
    state: str
    projection: bool
    available_now: Money
    redeemable_pots: Money
    target: Money | None
    paid: Money
    due: Money
    plan_remainder: Money | None
    cash_remainder: Money | None
    lowest_point: date | None
    daily_complete: bool
    left_to_spend: Money | None
    limited_by: str | None
    contributions: tuple
    unreserved_contributions: Money | None
    earlier_contributions: Money | None
    due_items: tuple
    limits: tuple
    next_invoices: tuple
    completeness: Completeness


def _state(month, today):
    if month_end(month) < today:
        return PAST
    if month > today:
        return FUTURE
    return CURRENT


def _due_items(reader, month, through, missing):
    """Return the unrealized occurrences of the month as ``DueItem`` rows, before the extra current-month rows."""
    today = reader.today
    cards = reader.sources.credit_cards
    groups = {}
    rows = []
    occurrences = reader.report_sources.occurrences(
        (month,), Basis.PAYMENT, include=lambda item: item.transaction_type == EXPENSE)
    for item, months_of_item in occurrences.values():
        entry = months_of_item.get(month)
        if entry is None:
            continue
        occurrence = entry[0]
        if realized_by(occurrence, Basis.PAYMENT, through):
            continue
        value = occurrence_value(reader, item, occurrence, month, missing, basis=Basis.PAYMENT)
        if not value:
            continue
        when = realized_date(occurrence)
        instrument = occurrence.instrument
        if instrument.is_credit_card:
            key = (instrument.instrument_id, when)
            if key not in groups:
                card = cards.get(instrument.instrument_id)
                if card is None:
                    raise OwnershipError()
                groups[key] = [when, card, ZERO]
            groups[key][2] += value
            continue
        status = getattr(occurrence, 'status', None)
        if status == schedule.EXPECTED:
            kind = DUE_AWAITING if when is not None and when < today else DUE_EXPECTED
        else:
            kind = DUE_EXPENSE
        rows.append(DueItem(when, kind, RecordText(item.title), Money(value, reader.base_currency), None, item.pk))
    for when, card, value in groups.values():
        rows.append(DueItem(when, DUE_INVOICE, RecordText(card.name), Money(value, reader.base_currency),
                            card.pk, None))
    return rows


def _limit_rows(reader, month, through, limits):
    if not limits:
        return ()
    parents = {pk: category.parent_category_id for pk, category in reader.sources.categories.items()}
    reads = {}
    rows = []
    period = Period((month,))
    for budget in limits:
        if budget.category_id not in parents:
            raise OwnershipError()
        currency = budget.currency
        if currency not in reads:
            other = reader.for_currency(currency)
            used_read = other.spending(period, Basis.PAYMENT, Breakdown.CATEGORY, through=through)
            full_read = other.spending(period, Basis.PAYMENT, Breakdown.CATEGORY)
            reads[currency] = (
                {row.ref_id: row.total.amount for row in used_read.rows},
                {row.ref_id: row.total.amount for row in full_read.rows},
                used_read.completeness.merge(full_read.completeness),
            )
        used_rows, full_rows, completeness = reads[currency]
        below = descendants(parents, budget.category_id)
        used = sum((used_rows.get(pk, ZERO) for pk in below), ZERO)
        full = sum((full_rows.get(pk, ZERO) for pk in below), ZERO)
        due = full - used
        rows.append(LimitRow(
            budget.pk, budget.category_id, RecordText(budget.category.name), currency,
            Money(budget.amount, currency), Money(used, currency), Money(due, currency),
            Money(budget.amount - used, currency), used > budget.amount, full > budget.amount,
            completeness, budget.month, budget.end_month,
        ))
    rows.sort(key=lambda row: (row.name.value.casefold(), row.currency, row.budget_id))
    return tuple(rows)


def _next_invoices(reader, end):
    found = {}
    for row in reader.invoices(open_only=True).rows:
        if row.due_date > end and row.card_id not in found:
            found[row.card_id] = NextInvoice(row.card_id, row.card_name, row.amount, row.due_date,
                                             row.due_date.replace(day=1))
    return tuple(found.values())


def _contributions(reader, month, state, missing):
    """Return ``(GoalContribution rows, unreserved total, earlier total)``.

    The totals are in the base currency, or None when a rate is missing.

    Rule for a future month (fix round of package 4.1, as decision D4-07 does
    for the Next months baseline): the plan earmarks the planned
    contributions cumulatively. The *earlier total* is the unreserved part of
    the current month plus the planned contributions of the months between
    the current month and ``month``. The *unreserved total* is the
    contribution of ``month``. The cumulative amount of one goal is at most
    its remaining amount. For the current month the earlier total is zero.
    """
    if state == PAST:
        return (), None, None
    rows = []
    total = earlier_total = ZERO
    known = True
    gap = schedule.month_index(month) - schedule.month_index(reader.today.replace(day=1))
    for plan in reader.goals().rows:
        if plan.is_archived or plan.contribution is None or plan.remaining is None:
            continue
        if state == CURRENT:
            reserved, unreserved = plan.reserved_this_month, plan.unreserved_this_month
            earlier = ZERO
        else:
            reserved = Money.zero(plan.currency)
            now = plan.unreserved_this_month.amount
            step = plan.contribution.amount
            remaining = plan.remaining.amount
            earlier = min(now + step * (gap - 1), remaining)
            unreserved = Money(min(now + step * gap, remaining) - earlier, plan.currency)
        rows.append(GoalContribution(plan.goal_id, plan.name, plan.contribution, reserved, unreserved))
        value = convert_or_missing(reader.conversion, unreserved.amount, plan.currency, reader.today, missing)
        before = convert_or_missing(reader.conversion, earlier, plan.currency, reader.today, missing)
        if value is None or before is None:
            known = False
        else:
            total += value
            earlier_total += before
    if not known:
        return tuple(rows), None, None
    return tuple(rows), Money(total, reader.base_currency), Money(earlier_total, reader.base_currency)


def plan_month(reader, month=None):
    """Return the ``PlanMonth`` of ``month`` (the first day of a month; the current month by default)."""
    today = reader.today
    month = today.replace(day=1) if month is None else month
    if type(month) is not date or month.day != 1:
        raise ValueError('month must be the first day of a month.')
    user = reader.user
    currency = reader.base_currency
    end = month_end(month)
    state = _state(month, today)
    through = min(today, end)
    period = Period((month,))
    missing = set()
    full = reader.spending(period, Basis.PAYMENT)
    paid_read = reader.spending(period, Basis.PAYMENT, through=through)
    paid = paid_read.total
    due = full.total - paid
    due_items = _due_items(reader, month, through, missing)
    costs = full.bank_costs.amount - paid_read.bank_costs.amount
    if costs:
        due_items.append(DueItem(None, DUE_BANK_COSTS, None, Money(costs, currency), None, None))
    if state == CURRENT:
        daily = reader.daily_balances
        for invoice in daily.manual_obligations(today):
            if invoice.due_date >= month:
                continue
            value = convert_or_missing(reader.conversion, invoice.remaining_amount_at_cutoff,
                                       invoice.card.account.currency, today, missing)
            if value:
                due += Money(value, currency)
                due_items.append(DueItem(None, DUE_OVERDUE_INVOICE, RecordText(invoice.card.name),
                                         Money(value, currency), invoice.card_id, invoice.pk))
        for row in reader.expected(today).rows:
            if row.flow != EXPENSE or row.cash_date >= month:
                continue
            value = convert_or_missing(reader.conversion, row.native.amount, row.native.currency, today, missing)
            if value:
                due += Money(value, currency)
                due_items.append(DueItem(None, DUE_AWAITING, row.title, Money(value, currency), None,
                                         row.transaction_id))
    due_items.sort(key=lambda row: (row.date is not None, row.date or month, row.kind,
                                    '' if row.label is None else row.label.value.casefold()))
    availability = reader.availability(today)
    target_row = SpendingTarget.objects.effective(user, month).first()
    target = plan_remainder = None
    if target_row is not None:
        target = Money(target_row.amount, target_row.currency)
        value = convert_or_missing(reader.conversion, target_row.amount, target_row.currency, through, missing)
        if value is not None:
            plan_remainder = Money(value, currency) - paid - due
    contributions, unreserved, earlier = _contributions(reader, month, state, missing)
    cash_remainder = lowest_point = None
    daily_complete = True
    completeness = full.completeness.merge(paid_read.completeness, availability.completeness)
    if state != PAST:
        paths = account_paths(reader, max(today, month), end)
        completeness = completeness.merge(paths.completeness)
        daily_complete = paths.daily_complete
        if daily_complete:
            lowest = paths.lowest
            if lowest is not None:
                lowest_point = lowest.date
        else:
            lowest = paths.days[-1] if paths.days and paths.days[-1].available is not None else None
        if lowest is not None and unreserved is not None:
            cash_remainder = lowest.available - earlier - unreserved
    left_to_spend = limited_by = None
    # A target without a rate gives an unknown plan remainder, so the lower
    # of the two remainders is unknown too: Left to spend is None.
    target_known = target_row is None or plan_remainder is not None
    if state != PAST and cash_remainder is not None and target_known:
        if plan_remainder is not None and plan_remainder.amount < cash_remainder.amount:
            left_to_spend, limited_by = plan_remainder, LIMITED_BY_PLAN
        else:
            left_to_spend, limited_by = cash_remainder, LIMITED_BY_CASH
    limits = _limit_rows(reader, month, through, list(
        CategoryBudget.objects.effective(user, month).select_related('category')))
    for row in limits:
        completeness = completeness.merge(row.completeness)
    goal_completeness = reader.goals().completeness if state != PAST else Completeness()
    return PlanMonth(
        month, today, state, state != PAST, Money(availability.available_bank.amount, currency),
        Money(availability.redeemable_pots.amount, currency), target, paid, due, plan_remainder,
        cash_remainder, lowest_point, daily_complete, left_to_spend, limited_by, contributions, unreserved,
        earlier, tuple(due_items), limits, _next_invoices(reader, end) if state != PAST else (),
        completeness.merge(Completeness(missing), goal_completeness),
    )
