"""Plan operations of the API: limits, savings, goals, the months ahead and the calculators.

An operation reads a schema and calls ``planning.limits``, ``planning.saving``,
``planning.goals``, ``planning.ahead``, ``planning.sheet`` or ``planning.tools``. The amounts that it returns are
calculated there.
"""

import datetime as dt
from decimal import Decimal
from typing import Annotated, Literal

from django.core.exceptions import ValidationError
from django.utils.translation import gettext as _
from ninja import Router, Schema
from pydantic import Field

from config import clock
from config.limits import Amount, Day
from config.ownership import owned, owned_choice
from config.validation import renamed
from config.versions import check_version, version_of
from ledger.categories import Category
from ledger.consultation import requested_billed_month
from ledger.services import ensure_ledger_current
from planning import ahead, goals, limits, saving, sheet, tools
from planning.models import FinancialGoal, SavedSheet

router = Router()


class Budget(Schema):
    category_id: int
    name: str
    limit: Decimal
    #: The expenses of the category and of its subcategories in the month.
    spent: Decimal
    left: Decimal


class BudgetSuggestion(Schema):
    category_id: int
    name: str
    spent: Decimal
    #: The average expense of the three months before.
    average: Decimal


class MonthPlanOut(Schema):
    month: dt.date
    is_current: bool
    income: Decimal
    expenses: Decimal
    limit: Decimal | None
    #: The limit minus the expenses. Null without a limit.
    left: Decimal | None
    #: What is left for each day until the end of the current month.
    per_day: Decimal | None
    budgets: list[Budget]
    #: Top-level expense categories with expenses and without a budget.
    suggestions: list[BudgetSuggestion]


class LimitIn(Schema):
    #: The first day of the month from which the limit holds. The current month when omitted.
    month: Day | None = None
    #: Null ends the limit from that month on.
    amount: Amount | None = None
    #: Null: the limit of the month. Otherwise the budget of this category.
    category_id: int | None = None


class Reservation(Schema):
    source: str
    label: str
    amount: Decimal
    #: The part of the amount that the balance of the source covers.
    backed: Decimal


GoalStatus = Literal["reached", "overdue", "dated", "open"]


class GoalOut(Schema):
    id: int
    name: str
    target_amount: Decimal
    target_date: dt.date | None
    is_archived: bool
    #: The value for ``If-Match`` when the record changes (``config.versions``).
    version: str
    #: The backed reservations.
    saved: Decimal
    remaining: Decimal
    percent: int
    status: GoalStatus
    #: For a goal with a later date: what each month through that date must add.
    monthly_needed: Decimal | None
    reservations: list[Reservation]


class GoalSource(Schema):
    #: ``account:<id>`` or ``investment:<id>``.
    key: str
    label: str
    balance: Decimal
    #: The positive balance that no active goal reserves.
    free: Decimal


class GoalsOut(Schema):
    goals: list[GoalOut]
    sources: list[GoalSource]


class GoalIn(Schema):
    name: str
    target_amount: Amount
    target_date: Day | None = None


class GoalEdit(Schema):
    name: str
    target_amount: Amount
    target_date: Day | None = None
    is_archived: bool = False


class ReservationIn(Schema):
    source: str
    #: Zero removes the reservation.
    amount: Amount


class Created(Schema):
    id: int


def _month(value):
    requested = requested_billed_month(value.strip())
    return dt.date(*requested, 1) if requested else clock.today().replace(day=1)


@router.get("/month", response=MonthPlanOut, summary="Read the limit and the budgets of a month")
def read_month(request, month: str = ""):
    return limits.month_plan(request.user, _month(month), clock.today())


@router.put("/limit", response=MonthPlanOut, summary="Set or end a limit from a month on")
def set_limit(request, payload: LimitIn):
    user = request.user
    month = payload.month or clock.today().replace(day=1)
    category = None
    if payload.category_id is not None:
        category = owned_choice(Category, user, payload.category_id, "category_id")
    try:
        limits.set_limit(user, month, payload.amount, category)
    except ValidationError as error:
        raise renamed(error, {"category": "category_id", "start_month": "month"}) from None
    return limits.month_plan(user, month, clock.today())


class SavingIn(Schema):
    #: The first month of the rule. The current month when it is not given.
    month: dt.date | None = None
    #: A part of the income of the month. Without it and ``amount``, the rule ends.
    percent: Decimal | None = None
    amount: Decimal | None = None


class SavingOut(Schema):
    month: dt.date
    #: The rule of the month: a percentage, an amount or neither.
    percent: Decimal | None
    amount: Decimal | None
    #: The first month of the rule.
    since: dt.date | None
    income: Decimal
    #: What the month saves: the rule, or what was invested when that is more.
    saved: Decimal
    #: ``saved`` as a part of the income. Null without an income.
    saved_percent: Decimal | None
    #: What already left an account for an investment, or has a date in the month.
    invested: Decimal
    #: The income less what is saved.
    to_spend: Decimal


@router.get("/saving", response=SavingOut, summary="Read what a month saves")
def read_saving(request, month: str = ""):
    return saving.month_saving(request.user, _month(month))


@router.put("/saving", response=SavingOut, summary="Set or end the saving rule from a month on")
def set_saving(request, payload: SavingIn):
    month = payload.month or clock.today().replace(day=1)
    saving.set_rule(request.user, month, percent=payload.percent, amount=payload.amount)
    return saving.month_saving(request.user, month)


@router.get("/goals", response=GoalsOut, summary="List the goals and the balances they can reserve")
def list_goals(request):
    return goals.read(request.user, clock.today())


@router.post("/goals", response=Created, summary="Create a goal")
def create_goal(request, payload: GoalIn):
    user = request.user
    goal = goals.create_goal(
        user,
        name=payload.name,
        target_amount=payload.target_amount,
        target_date=payload.target_date,
    )
    return {"id": goal.pk}


@router.put("/goals/{goal_id}", response=Created, summary="Change or archive a goal")
def update_goal(request, goal_id: int, payload: GoalEdit):
    goal = owned(FinancialGoal, request.user, goal_id)
    check_version(request, version_of(goal))
    goals.change_goal(
        goal,
        name=payload.name,
        target_amount=payload.target_amount,
        target_date=payload.target_date,
        is_archived=payload.is_archived,
    )
    return {"id": goal.pk}


@router.delete("/goals/{goal_id}", response={204: None}, summary="Delete a goal")
def delete_goal(request, goal_id: int):
    owned(FinancialGoal, request.user, goal_id).delete()
    return 204, None


@router.put(
    "/goals/{goal_id}/reservations",
    response=Created,
    summary="Reserve a part of a balance for a goal",
)
def set_reservation(request, goal_id: int, payload: ReservationIn):
    goal = owned(FinancialGoal, request.user, goal_id)
    goals.set_reservation(goal, payload.source, payload.amount)
    return {"id": goal.pk}


# The months ahead and the sheet

SheetAmount = Annotated[Decimal, Field(ge=0, le=sheet.MAX_AMOUNT)]
MonthKey = Annotated[str, Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")]
RowKey = Annotated[str, Field(min_length=1, max_length=100)]


class ManualRow(Schema):
    id: Annotated[str, Field(pattern=r"^[a-z0-9]{1,16}$")]
    label: Annotated[str, Field(min_length=1, max_length=80)]
    section: Literal["income", "expense"]
    #: The amount of each month. A changed cell replaces it in its month.
    amount: SheetAmount | None = None


class SheetChanges(Schema):
    #: ``{row key: {"YYYY-MM": amount}}``: a value that replaces the recorded one.
    cells: dict[RowKey, dict[MonthKey, SheetAmount]] = {}
    manual: Annotated[list[ManualRow], Field(max_length=sheet.MAX_MANUAL)] = []


class SheetIn(Schema):
    months: Literal[6, 12] = 6
    changes: SheetChanges = SheetChanges()


class SheetCell(Schema):
    month: dt.date
    #: What the records expect.
    live: Decimal
    #: What the sheet counts: the changed value, or the recorded one.
    value: Decimal
    changed: bool


class SheetRow(Schema):
    #: ``transaction:<id>``, ``card:<id>``, ``other:<section>``, ``saving``,
    #: ``investments`` or ``manual:<id>``.
    key: str
    #: Empty for ``other``, ``saving`` and ``investments``; the client names them.
    label: str
    section: Literal["income", "investments", "saving", "expense"]
    manual: bool
    cells: list[SheetCell]


class SheetTotal(Schema):
    month: dt.date
    income: Decimal
    saved: Decimal
    expenses: Decimal
    #: The income less what is saved and the expenses.
    result: Decimal
    #: What is left after everything that belongs to the month, also when some
    #: of it is paid some days later.
    balance: Decimal
    #: The same balance without the changes of the sheet.
    live_balance: Decimal


class SheetOut(Schema):
    today: dt.date
    #: The balances of the accounts today.
    opening_balance: Decimal
    #: What earlier months still have to receive, less what they have to pay.
    earlier: Decimal
    #: The balance that the first month starts from (``planning.ahead``).
    start: Decimal
    rows: list[SheetRow]
    totals: list[SheetTotal]


class ForecastMonth(Schema):
    month: dt.date
    income: Decimal
    saved: Decimal
    #: ``saved`` as a part of the income. Null without an income.
    saved_percent: Decimal | None
    #: The income less what is saved.
    to_spend: Decimal
    #: The invoices of the cards and the expenses outside them.
    expenses: Decimal
    outside: Decimal
    #: What is to spend less the expenses.
    result: Decimal
    #: Money that comes back from an investment. It is not income.
    from_investments: Decimal
    #: The balance at the end of the month.
    balance: Decimal


class ForecastCard(Schema):
    id: int
    name: str
    #: The invoice of each month, in the order of ``months``.
    amounts: list[Decimal]


class ForecastOut(Schema):
    today: dt.date
    opening_balance: Decimal
    earlier: Decimal
    start: Decimal
    #: The first month with the lowest balance.
    lowest: dt.date
    months: list[ForecastMonth]
    cards: list[ForecastCard]


class ForecastLine(Schema):
    #: ``entry``, ``investment`` and ``account`` name a record with ``id``.
    #: ``rule``, ``previous``, ``earlier``, ``to_receive``, ``to_pay``,
    #: ``to_save`` and ``later`` are amounts that the client names. Any other
    #: kind is a value of the same month that has parts of its own.
    kind: str
    id: int | None
    label: str
    date: dt.date | None
    installment_number: int | None
    installment_count: int | None
    amount: Decimal


class ForecastParts(Schema):
    row: str
    month: dt.date
    #: The name of the card. Empty for the other values.
    label: str
    total: Decimal
    #: The lines add up to ``total``.
    lines: list[ForecastLine]


class SavedSheetIn(Schema):
    name: str
    months: Literal[6, 12] = 6
    changes: SheetChanges = SheetChanges()


class SavedSheetBrief(Schema):
    id: int
    name: str
    updated_at: dt.datetime


class SavedSheetOut(Schema):
    id: int
    name: str
    months: int
    changes: SheetChanges
    #: The value for ``If-Match`` when the record changes (``config.versions``).
    version: str

    @staticmethod
    def resolve_version(item):
        return version_of(item)


@router.get("/forecast", response=ForecastOut, summary="Read the cash of the months ahead")
def read_forecast(request):
    ensure_ledger_current(request.user)
    return ahead.forecast(request.user, clock.today())


@router.get(
    "/forecast/parts",
    response=ForecastParts,
    summary="Read what one value of the months ahead is made of",
)
def read_forecast_parts(request, row: str, month: str):
    ensure_ledger_current(request.user)
    requested = requested_billed_month(month.strip())
    if requested is None:
        raise ValidationError({"month": _("Choose one of the twelve months.")})
    return ahead.parts(request.user, clock.today(), row, dt.date(*requested, 1))


@router.post("/sheet", response=SheetOut, summary="Calculate the sheet with a set of changes")
def compose_sheet(request, payload: SheetIn):
    ensure_ledger_current(request.user)
    return sheet.compose(request.user, clock.today(), payload.months, payload.changes.model_dump())


@router.get("/sheets", response=list[SavedSheetBrief], summary="List the saved sheets")
def list_sheets(request):
    return SavedSheet.objects.filter(user=request.user)


@router.post("/sheets", response=Created, summary="Save a sheet")
def create_sheet(request, payload: SavedSheetIn):
    saved = sheet.save_sheet(
        request.user,
        name=payload.name,
        months=payload.months,
        changes=payload.changes.model_dump(),
    )
    return {"id": saved.pk}


@router.get("/sheets/{sheet_id}", response=SavedSheetOut, summary="Read a saved sheet")
def read_sheet(request, sheet_id: int):
    return owned(SavedSheet, request.user, sheet_id)


@router.put("/sheets/{sheet_id}", response=Created, summary="Replace a saved sheet")
def update_sheet(request, sheet_id: int, payload: SavedSheetIn):
    saved = owned(SavedSheet, request.user, sheet_id)
    check_version(request, version_of(saved))
    sheet.save_sheet(
        request.user,
        name=payload.name,
        months=payload.months,
        changes=payload.changes.model_dump(),
        sheet=saved,
    )
    return {"id": saved.pk}


@router.delete("/sheets/{sheet_id}", response={204: None}, summary="Delete a saved sheet")
def delete_sheet(request, sheet_id: int):
    owned(SavedSheet, request.user, sheet_id).delete()
    return 204, None


# Calculators

Money = Annotated[Decimal, Field(ge=0, le=tools.MAX_AMOUNT)]


class SalaryIn(Schema):
    gross: Annotated[Decimal, Field(gt=0, le=tools.MAX_AMOUNT)]
    dependents: Annotated[int, Field(ge=0, le=30)] = 0
    #: A private pension contribution. It lowers the income-tax base.
    pension: Money = Decimal("0")
    #: The cost of the transport benefit. The employee pays up to 6% of the gross salary.
    transport: Money = Decimal("0")
    food: Money = Decimal("0")
    health: Money = Decimal("0")
    other: Money = Decimal("0")


class PayPeriod(Schema):
    gross: Decimal
    inss: Decimal
    irrf: Decimal
    deductions: Decimal
    net: Decimal


class SalaryOut(Schema):
    #: The year of the tax tables.
    year: int
    #: True when the current year has no table and the latest one was used.
    assumed: bool
    month: PayPeriod
    thirteenth: PayPeriod
    vacation: PayPeriod
    annual_net: Decimal
    annual_fgts: Decimal
    monthly_average_net: Decimal


class GrowthIn(Schema):
    initial: Money = Decimal("0")
    contribution: Money = Decimal("0")
    #: A percentage for each month or for each year.
    rate: Annotated[Decimal, Field(ge=-100, le=1000)]
    rate_period: Literal["monthly", "annual"] = "monthly"
    months: int


class GrowthRow(Schema):
    month: int
    #: The yield of the month.
    gain: Decimal
    contribution: Decimal
    balance: Decimal


class GrowthOut(Schema):
    #: The percentage for each month that the calculation used.
    monthly_rate: Decimal
    ending: Decimal
    #: The initial amount plus the contributions.
    contributed: Decimal
    total_yield: Decimal
    rows: list[GrowthRow]


@router.post("/tools/salary", response=SalaryOut, summary="Calculate the net pay of a CLT salary")
def calculate_salary(request, payload: SalaryIn):
    values = payload.model_dump()
    return tools.salary(values.pop("gross"), clock.today().year, **values)


class SalarySplitIn(SalaryIn):
    #: The part of the gross salary that the advance pays, in percent.
    advance_percent: Annotated[Decimal, Field(gt=0, lt=100)]


class SalarySplitOut(Schema):
    year: int
    assumed: bool
    gross: Decimal
    inss: Decimal
    irrf: Decimal
    deductions: Decimal
    #: The net pay of the month: the two receipts added.
    net: Decimal
    advance: Decimal
    #: The net pay less the advance.
    remainder: Decimal


@router.post(
    "/tools/salary-split",
    response=SalarySplitOut,
    summary="Calculate the advance and the rest of a CLT salary",
)
def calculate_salary_split(request, payload: SalarySplitIn):
    values = payload.model_dump()
    result = tools.salary_split(
        values.pop("gross"), clock.today().year, values.pop("advance_percent"), **values
    )
    if result["remainder"] <= 0:
        raise ValidationError(
            {"advance_percent": _("The advance takes the whole net pay. Choose a smaller part.")}
        )
    return result


@router.post("/tools/growth", response=GrowthOut, summary="Calculate a balance that grows")
def calculate_growth(request, payload: GrowthIn):
    return tools.growth(**payload.model_dump())
