"""The months ahead: one reading for the first screen, its parts and the sheet.

Each month is whole. It has every amount that belongs to it by the rule of
the other screens (``reports.home``), also what was already received or paid.
The accounts today hold that part already, so the first month starts from
``start``: the accounts, plus what earlier months still have open, less what
these months already moved. The balance of a month is then what is left when
everything that belongs to it is done, also when some of it is paid later.

A transfer between accounts does not count. Money that goes to an investment
is saved (``planning.saving``), and money that comes back is not income.
"""

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.utils.translation import gettext as _

from banking.models import BankMovement, CardInvoice, CreditCard
from banking.services import account_balances
from banking.settlements import attach_invoice_states
from config.ownership import owned
from ledger import schedule
from ledger.models import Transaction, attach_schedule_rows
from planning import saving
from reports import analysis, home

ZERO = Decimal("0.00")
MONTHS = 12
INCOME, EXPENSE = "income", "expense"
OTHER = {INCOME: "other:income", EXPENSE: "other:expense"}
#: The values of a month that have parts. ``card:<id>`` is one more.
ROWS = (
    "income",
    "saved",
    "to_spend",
    "expenses",
    "outside",
    "result",
    "from_investments",
    "balance",
)


def _amounts():
    return defaultdict(lambda: ZERO)


@dataclass(frozen=True)
class Source:
    """One row of amounts: a repeating entry, a later entry, a card or the single entries."""

    key: str
    label: str
    section: str
    amounts: dict


@dataclass(frozen=True)
class Reading:
    """What the records say about ``months``."""

    months: list
    #: The balance of each account today: ``{"account", "balance"}``.
    accounts: list
    #: What the months before still have to receive, less what they have to pay.
    earlier: Decimal
    sources: list
    #: What is already in the accounts, by month and section.
    done: dict
    #: To and from investments, by month: all of it, and the part up to today.
    invested: dict
    invested_done: dict
    returned: dict
    returned_done: dict
    rules: saving.Rules

    @property
    def opening(self):
        return sum((row["balance"] for row in self.accounts), ZERO)

    def moved(self, month):
        """Return what ``month`` already changed in the accounts."""
        return (
            self.done[INCOME][month]
            - self.done[EXPENSE][month]
            + self.returned_done[month]
            - self.invested_done[month]
        )

    @property
    def start(self):
        return self.opening + self.earlier - sum((self.moved(m) for m in self.months), ZERO)

    def total(self, section, month):
        return sum((row.amounts[month] for row in self.sources if row.section == section), ZERO)

    def saved(self, month, income):
        """Return what ``month`` saves from ``income``."""
        return max(self.rules.amount(month, income), self.invested[month])


def _earlier(user, today, first):
    """Return what the months before ``first`` still have open: to receive, less to pay."""
    total = ZERO
    # An invoice and a receipt move cash at most one month after their month.
    end = schedule.offset_month(first, 2) - timedelta(days=1)
    movements = (
        BankMovement.objects.filter(user=user, effective_date__gt=today, effective_date__lte=end)
        .exclude(kind__in=(BankMovement.Kind.TRANSFER, BankMovement.Kind.INVESTMENT))
        .select_related("invoice")
    )
    for movement in movements:
        if movement.invoice_id:
            month = movement.invoice.reference_month
        elif movement.source_key.startswith("transaction:"):
            # The key ends with the month of the occurrence (``ledger.schedule``).
            month = date.fromisoformat(f"{movement.source_key.rpartition(':')[2]}-01")
        else:
            month = movement.effective_date
        if month < first:
            credit = movement.direction == BankMovement.Direction.CREDIT
            total += movement.amount if credit else -movement.amount

    # The credit that the refunds of a card leave to its first invoice of these months.
    credits = dict(
        CardInvoice.objects.filter(user=user, reference_month__lt=first)
        .order_by("reference_month")
        .values_list("card_id", "credit")
    )
    total += sum(credits.values(), ZERO)

    # An invoice that waits for a confirmed payment has no movement yet.
    invoices = attach_invoice_states(
        CardInvoice.objects.filter(user=user, reference_month__lt=first, amount__gt=0)
        .select_related("card__account")
        .prefetch_related("payments"),
        as_of=today,
    )
    for invoice in invoices:
        if invoice.current_state.manual_settlement:
            total -= invoice.current_state.remaining_amount

    # A month that waits for confirmation never becomes a movement by itself.
    waiting = attach_schedule_rows(
        Transaction.objects.filter(user=user, is_fixed=True, requires_confirmation=True)
        .exclude(payment_channel="CREDIT_CARD")
        .select_related("bank_account", "debit_card__account")
        .with_schedule_flags()
        .order_by("pk")
    )
    sources = tuple(item.schedule_source() for item in waiting)
    for occurrence in schedule.expand(sources, schedule.Window.through(end)):
        if occurrence.status == schedule.EXPECTED and occurrence.reference_month < first:
            total += occurrence.amount if occurrence.flow == "INCOME" else -occurrence.amount
    return total


def _statements_done(user, today, first, statements):
    """Return ``{month: amount}``: what is paid of the statements of ``first`` and later.

    ``statements`` is ``{(card id, month): [amount, due date]}``.
    """
    invoices = {
        (invoice.card_id, invoice.reference_month): invoice
        for invoice in attach_invoice_states(
            CardInvoice.objects.filter(user=user, reference_month__gte=first)
            .select_related("card__account")
            .prefetch_related("payments"),
            as_of=today,
        )
    }
    done = _amounts()
    for (card_id, month), (amount, due) in statements.items():
        invoice = invoices.get((card_id, month))
        # What leaves the account: a credit of the statement before pays a part.
        amount = invoice.amount if invoice else max(ZERO, amount)
        if invoice and invoice.current_state.manual_settlement:
            done[month] += min(invoice.current_state.confirmed_amount, amount)
        elif due is not None and due <= today:
            done[month] += amount
    return done


def read(user, today, months=MONTHS):
    """Return the ``Reading`` of the ``months`` months that start with the month of ``today``."""
    first = today.replace(day=1)
    columns = [schedule.offset_month(first, offset) for offset in range(months)]
    last = columns[-1]

    items = home.transactions(user, first, last)
    titles = {item.pk: item.title for item in items}
    singles = {item.pk for item in items if not item.is_fixed and item.installments == 1}
    cards = dict(CreditCard.objects.filter(user=user).values_list("pk", "name"))
    # Every card has a row, so the sheet can receive a typed invoice.
    amounts = {f"card:{pk}": _amounts() for pk in cards}
    meta = {f"card:{pk}": (name, EXPENSE) for pk, name in cards.items()}
    done = {INCOME: _amounts(), EXPENSE: _amounts()}
    statements = {}
    for occurrence in schedule.expand(
        tuple(item.schedule_source() for item in items), schedule.Window.months(first, last)
    ):
        month, amount = occurrence.reference_month, occurrence.amount
        section = INCOME if occurrence.flow == "INCOME" else EXPENSE
        if occurrence.instrument.is_credit_card:
            card_id = occurrence.instrument.instrument_id
            key = f"card:{card_id}"
            statement = statements.setdefault((card_id, month), [ZERO, occurrence.cash_date])
            statement[0] += amount
        else:
            is_done = occurrence.status != schedule.EXPECTED and occurrence.cash_date <= today
            if is_done:
                done[section][month] += amount
            if is_done and occurrence.source_id in singles:
                key = OTHER[section]
                meta[key] = ("", section)
            else:
                key = f"transaction:{occurrence.source_id}"
                meta[key] = (titles[occurrence.source_id], section)
        amounts.setdefault(key, _amounts())[month] += amount
    for month, amount in _statements_done(user, today, first, statements).items():
        done[EXPENSE][month] += amount

    movements = list(saving.investment_movements(user, first, last))
    returned, returned_done = _amounts(), _amounts()
    for movement in movements:
        if movement.direction != BankMovement.Direction.CREDIT:
            continue
        month = movement.effective_date.replace(day=1)
        returned[month] += movement.amount
        if movement.effective_date <= today:
            returned_done[month] += movement.amount

    sources = [Source(key, *meta[key], amounts[key]) for key in amounts]
    sources.sort(key=lambda row: (row.section != INCOME, row.label.casefold(), row.key))
    return Reading(
        months=columns,
        accounts=account_balances(user, as_of=today),
        earlier=_earlier(user, today, first),
        sources=sources,
        done=done,
        invested=saving.invested(movements),
        invested_done=saving.invested(m for m in movements if m.effective_date <= today),
        returned=returned,
        returned_done=returned_done,
        rules=saving.Rules(user),
    )


def forecast(user, today):
    """Return the twelve months of the first screen."""
    reading = read(user, today)
    balance = reading.start
    rows = []
    for month in reading.months:
        income, expenses = reading.total(INCOME, month), reading.total(EXPENSE, month)
        saved = reading.saved(month, income)
        on_cards = sum(
            (row.amounts[month] for row in reading.sources if row.key.startswith("card:")), ZERO
        )
        result = income - saved - expenses
        balance += result + reading.returned[month]
        rows.append(
            {
                "month": month,
                "income": income,
                "saved": saved,
                "saved_percent": saving.percent_of(saved, income),
                "to_spend": income - saved,
                "expenses": expenses,
                "outside": expenses - on_cards,
                "result": result,
                "from_investments": reading.returned[month],
                "balance": balance,
            }
        )
    return {
        "today": today,
        "opening_balance": reading.opening,
        "earlier": reading.earlier,
        "start": reading.start,
        "lowest": min(rows, key=lambda row: row["balance"])["month"],
        "months": rows,
        "cards": [
            {
                "id": int(row.key.partition(":")[2]),
                "name": row.label,
                "amounts": [row.amounts[month] for month in reading.months],
            }
            for row in reading.sources
            if row.key.startswith("card:") and any(row.amounts.values())
        ],
    }


def _line(kind, amount, **values):
    return {
        "kind": kind,
        "id": None,
        "label": "",
        "date": None,
        "installment_number": None,
        "installment_count": None,
        "amount": amount,
        **values,
    }


def _entry_lines(user, month, wanted):
    return [
        _line(
            "entry",
            row["amount"],
            id=row["transaction_id"],
            label=row["title"],
            date=row["date"],
            installment_number=row["installment_number"],
            installment_count=row["installment_count"],
        )
        for row in analysis.entries(user, month)
        if wanted(row)
    ]


def _investment_lines(user, month, direction):
    return [
        _line(
            "investment",
            movement.amount,
            id=movement.investment_operation.asset_id,
            label=movement.investment_operation.asset.name,
            date=movement.effective_date,
        )
        for movement in saving.investment_movements(user, month, month)
        .filter(direction=direction)
        .select_related("investment_operation__asset")
    ]


def _balance_lines(user, today, index, rows):
    """Return the lines of the balance of month ``index``.

    The first month starts from the accounts today. Each later month starts
    from the balance of the month before it.
    """
    row = rows["months"][index]
    if index:
        flows = (("income", 1), ("saved", -1), ("expenses", -1), ("from_investments", 1))
        return [
            _line("previous", rows["months"][index - 1]["balance"]),
            *(_line(name, sign * row[name]) for name, sign in flows if row[name]),
        ]
    reading = read(user, today)
    month = row["month"]
    lines = [
        _line("account", item["balance"], id=item["account"].pk, label=item["account"].name)
        for item in reading.accounts
    ]
    others = (
        ("earlier", reading.earlier),
        (
            "to_receive",
            row["income"]
            + row["from_investments"]
            - reading.done[INCOME][month]
            - reading.returned_done[month],
        ),
        ("to_pay", reading.done[EXPENSE][month] - row["expenses"]),
        ("to_save", reading.invested_done[month] - row["saved"]),
        # Already paid or received for a later month: it counts in that month.
        ("later", -sum((reading.moved(other) for other in reading.months[1:]), ZERO)),
    )
    return lines + [_line(kind, amount) for kind, amount in others if amount]


def parts(user, today, row, month):
    """Return what the value of ``row`` in ``month`` is made of. The lines add up to the value."""
    card = None
    kind, _separator, text = row.partition(":")
    if kind == "card" and text.isdecimal():
        card = owned(CreditCard, user, int(text))
    elif row not in ROWS:
        raise ValidationError({"row": _("Choose a value of the table.")})
    rows = forecast(user, today)
    index = next((n for n, item in enumerate(rows["months"]) if item["month"] == month), None)
    if index is None:
        raise ValidationError({"month": _("Choose one of the twelve months.")})
    values = rows["months"][index]
    on_cards = [
        _line(f"card:{item['id']}", item["amounts"][index], label=item["name"])
        for item in rows["cards"]
        if item["amounts"][index]
    ]
    outside = [_line("outside", values["outside"])] if values["outside"] else []

    if card is not None:
        lines = _entry_lines(user, month, lambda entry: entry["card_id"] == card.pk)
        total = next((i["amounts"][index] for i in rows["cards"] if i["id"] == card.pk), ZERO)
    else:
        total = values[row]
        if row == "income":
            lines = _entry_lines(user, month, lambda entry: entry["flow"] == "INCOME")
        elif row == "outside":
            lines = _entry_lines(
                user,
                month,
                lambda entry: entry["flow"] == "EXPENSE" and entry["card_id"] is None,
            )
        elif row == "expenses":
            lines = on_cards + outside
        elif row == "saved":
            lines = _investment_lines(user, month, BankMovement.Direction.DEBIT)
            rest = total - sum((line["amount"] for line in lines), ZERO)
            if rest:
                lines.append(_line("rule", rest))
        elif row == "from_investments":
            lines = _investment_lines(user, month, BankMovement.Direction.CREDIT)
        elif row == "to_spend":
            lines = [_line("income", values["income"]), _line("saved", -values["saved"])]
        elif row == "result":
            lines = [
                _line("to_spend", values["to_spend"]),
                *({**line, "amount": -line["amount"]} for line in on_cards + outside),
            ]
        else:
            lines = _balance_lines(user, today, index, rows)
    return {
        "row": row,
        "month": month,
        "label": card.name if card else "",
        "total": total,
        "lines": lines,
    }
