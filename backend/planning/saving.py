"""What the owner saves in each month, before what is left to spend.

A rule holds from its month on (``planning.models.SavingRule``): a percentage
of the income of the month, or a fixed amount. Money that already left an
account for an investment is part of what is saved. So a month saves the
amount of its rule, or what was invested in it when that is more.
"""

from collections import defaultdict
from decimal import ROUND_HALF_UP, Decimal

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils.translation import gettext as _

from banking.models import BankMovement
from ledger import schedule
from planning.models import SavingRule
from reports import home

ZERO = Decimal("0.00")
CENTS = Decimal("0.01")
TENTH = Decimal("0.1")


class Rules:
    """The saving rules of ``user``, read once."""

    def __init__(self, user):
        self._rows = list(SavingRule.objects.filter(user=user).order_by("start_month"))

    def at(self, month):
        """Return the rule that holds in ``month``, or None."""
        found = None
        for row in self._rows:
            if row.start_month > month:
                break
            found = row
        return found if found and (found.percent or found.amount) else None

    def amount(self, month, income):
        """Return what the rule of ``month`` saves from ``income``."""
        rule = self.at(month)
        if rule is None:
            return ZERO
        if rule.amount is not None:
            return rule.amount
        return (income * rule.percent / 100).quantize(CENTS, ROUND_HALF_UP)


def percent_of(saved, income):
    """Return ``saved`` as a percentage of ``income``, or None without an income."""
    return (saved * 100 / income).quantize(TENTH, ROUND_HALF_UP) if income > ZERO else None


def investment_movements(user, first, last):
    """Return the money between accounts and investments from ``first`` through month ``last``."""
    return BankMovement.objects.filter(
        user=user,
        kind=BankMovement.Kind.INVESTMENT,
        effective_date__gte=first,
        effective_date__lt=schedule.offset_month(last, 1),
    ).order_by("effective_date", "pk")


def invested(movements):
    """Return ``{month: amount}`` for the movements that left an account."""
    totals = defaultdict(lambda: ZERO)
    for movement in movements:
        if movement.direction == BankMovement.Direction.DEBIT:
            totals[movement.effective_date.replace(day=1)] += movement.amount
    return totals


def month_saving(user, month):
    """Return the rule of ``month`` and what it leaves to spend."""
    income = home.flow_totals(home.occurrences(user, month, month))[month]["INCOME"]
    rules = Rules(user)
    rule = rules.at(month)
    already = invested(investment_movements(user, month, month))[month]
    saved = max(rules.amount(month, income), already)
    return {
        "month": month,
        "percent": rule.percent if rule else None,
        "amount": rule.amount if rule else None,
        "since": rule.start_month if rule else None,
        "income": income,
        "saved": saved,
        "saved_percent": percent_of(saved, income),
        "invested": already,
        "to_spend": income - saved,
    }


def month_result(user, month):
    """Return ``reports.home.month_result`` with what is saved taken from what is left."""
    result = home.month_result(user, month)
    if result is None:
        return None
    already = invested(investment_movements(user, month, month))[month]
    saved = max(Rules(user).amount(month, result["income"]), already)
    return {**result, "saved": saved, "left": result["left"] - saved}


@transaction.atomic
def set_rule(user, month, *, percent=None, amount=None):
    """Save ``percent`` of the income, or ``amount``, from ``month`` on.

    Without both, the rule ends in ``month``. The months before ``month``
    keep their rule. A rule that a later month had is replaced.
    """
    if month.day != 1:
        raise ValidationError({"month": _("Choose the first day of a month.")})
    if percent is not None and amount is not None:
        raise ValidationError({"amount": _("Choose a percentage or an amount, not both.")})
    if percent is not None and not ZERO < percent <= 100:
        raise ValidationError({"percent": _("Enter a percentage above 0, up to 100.")})
    if amount is not None and amount <= ZERO:
        raise ValidationError({"amount": _("Enter an amount greater than zero.")})
    rows = SavingRule.objects.filter(user=user)
    rows.filter(start_month__gte=month).delete()
    before = rows.order_by("-start_month").first()
    same = (before.percent, before.amount) if before else (None, None)
    if (percent, amount) == same:
        return  # The earlier rule already says this, or there is no rule to end.
    rule = SavingRule(user=user, start_month=month, percent=percent, amount=amount)
    rule.full_clean()
    rule.save()
