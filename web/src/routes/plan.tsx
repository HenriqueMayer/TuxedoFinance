import { useQuery } from "@tanstack/react-query";
import { type Income, incomesQuery } from "../data/incomes";
import {
  type Budget,
  type Goal,
  goalsQuery,
  type MonthPlan,
  planQuery,
  type Saving,
  savedSheetsQuery,
  savingQuery,
} from "../data/plan";
import { useLanguage, useMessages } from "../i18n";
import type { Messages } from "../i18n/en";
import { monthLabel, monthOf, shortMonthLabel } from "../lib/dates";
import { formatAmount, formatPercent } from "../lib/money";
import { LoadFailed } from "../ui/Boundary";
import { ChevronRightIcon, PlusIcon } from "../ui/icons";
import { Meter } from "../ui/Meter";
import { savingRule } from "../windows/ahead";
import { OpenWindow } from "../windows/host";

const CARD = "block rounded-(--radius-window) border border-line bg-surface p-5 card-open";

/** What the owner intends: the limit of the month, the category budgets and the goals. */
export function PlanPage() {
  const t = useMessages();
  const language = useLanguage();
  const plan = useQuery(planQuery);
  const goals = useQuery(goalsQuery);
  const saving = useQuery(savingQuery);
  const incomes = useQuery(incomesQuery);

  return (
    <>
      <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
        <h1 className="text-2xl font-semibold tracking-tight">{t.nav.plan}</h1>
        {plan.data && (
          <p className="text-muted">{monthLabel(monthOf(plan.data.month), language)}</p>
        )}
      </div>
      {plan.isPending && <p className="py-10 text-muted">{t.common.loading}</p>}
      {(plan.isError || goals.isError) && (
        <LoadFailed
          error={plan.error ?? goals.error}
          retry={() => {
            plan.refetch();
            goals.refetch();
          }}
          className="py-10"
        />
      )}
      {plan.data && <MonthLimit plan={plan.data} />}
      {saving.data && <SavingCard saving={saving.data} />}
      {plan.data && <Budgets plan={plan.data} />}
      {goals.data && <Goals goals={goals.data.goals} />}
      {incomes.data && <Incomes items={incomes.data.items} total={incomes.data.total} />}
      {plan.data && <Simulations />}
      {plan.data && <Tools />}
    </>
  );
}

/** The limit of the month and what is left of it. The card opens the limit. */
function MonthLimit(props: { plan: MonthPlan }) {
  const t = useMessages();
  const { plan } = props;
  const money = formatAmount;
  if (plan.limit === null || plan.left === null) {
    return (
      <OpenWindow w="limit" className={`${CARD} mt-6`}>
        <span className="block text-lg font-medium">{t.plan.month.noLimit}</span>
        <span className="mt-1 block max-w-prose text-muted">{t.plan.month.noLimitHelp}</span>
        <span className="mt-4 flex flex-wrap items-baseline justify-between gap-3">
          <span className="action">
            <PlusIcon />
            {t.plan.month.setLimit}
          </span>
          <span className="text-sm">
            <span className="text-muted">{t.plan.month.spent} </span>
            <span className="amount font-medium">{money(plan.expenses)}</span>
          </span>
        </span>
      </OpenWindow>
    );
  }
  const over = Number(plan.left) < 0;
  return (
    <OpenWindow w="limit" className={`${CARD} mt-6`}>
      <span className="block text-sm font-medium text-muted">
        {over ? t.plan.month.over : t.plan.month.left}
      </span>
      <span
        className={`amount mt-2 block text-4xl font-semibold tracking-tight ${over ? "text-negative" : ""}`}
      >
        {money(plan.left.replace("-", ""))}
      </span>
      <span className="mt-4 block">
        <Meter value={plan.expenses} total={plan.limit} />
      </span>
      <span className="mt-3 flex flex-wrap gap-x-8 gap-y-1 text-sm text-muted">
        <span>{t.plan.month.spentOf(money(plan.expenses), money(plan.limit))}</span>
        {plan.per_day !== null && <span>{t.plan.month.perDay(money(plan.per_day))}</span>}
      </span>
    </OpenWindow>
  );
}

/** One row for each budget, and the categories that could have one. */
function Budgets(props: { plan: MonthPlan }) {
  const t = useMessages();
  const { plan } = props;
  const money = formatAmount;
  return (
    <section className="mt-10">
      <div className="flex flex-wrap items-end justify-between gap-3 border-b border-line pb-2">
        <h2 className="font-medium">{t.plan.budgets.title}</h2>
        <OpenWindow w="new-budget" className="action">
          <PlusIcon />
          {t.plan.budgets.new}
        </OpenWindow>
      </div>
      {plan.budgets.length === 0 && <p className="py-4 text-muted">{t.plan.budgets.empty}</p>}
      <ul className="divide-y divide-line">
        {plan.budgets.map((budget) => (
          <li key={budget.category_id}>
            <BudgetRow budget={budget} money={money} />
          </li>
        ))}
      </ul>
      {plan.suggestions.length > 0 && (
        <p className="mt-4 flex flex-wrap items-center gap-2 text-sm">
          <span className="text-muted">{t.plan.budgets.suggestions}</span>
          {plan.suggestions.map((row) => (
            <OpenWindow
              key={row.category_id}
              w={`budget:${row.category_id}`}
              className="rounded-full border border-dashed border-control px-3 py-1 hover:bg-surface"
            >
              {row.name}
              {Number(row.average) > 0 && (
                <span className="text-muted"> · {t.plan.budgets.average(money(row.average))}</span>
              )}
            </OpenWindow>
          ))}
        </p>
      )}
    </section>
  );
}

function BudgetRow(props: { budget: Budget; money: (amount: string) => string }) {
  const t = useMessages();
  const { budget, money } = props;
  const over = Number(budget.left) < 0;
  return (
    <OpenWindow
      w={`budget:${budget.category_id}`}
      className="-mx-2 block rounded-(--radius-control) px-2 py-3 hover:bg-surface"
    >
      <span className="flex flex-wrap items-baseline justify-between gap-x-4">
        <span className="truncate font-medium">{budget.name}</span>
        <span className="amount text-sm">
          {t.plan.budgets.of(money(budget.spent), money(budget.limit))}
        </span>
      </span>
      <span className="mt-2 block">
        <Meter value={budget.spent} total={budget.limit} />
      </span>
      <span className={`amount mt-1.5 block text-sm ${over ? "text-negative" : "text-muted"}`}>
        {over
          ? t.plan.budgets.over(money(budget.left.replace("-", "")))
          : t.plan.budgets.left(money(budget.left))}
      </span>
    </OpenWindow>
  );
}

/** What the goal still needs, in words. */
export function goalStatus(goal: Goal | GoalBrief, t: Messages, language: string): string {
  const status = t.plan.goals.status;
  const money = formatAmount;
  if (goal.status === "reached") return status.reached;
  if (goal.status === "dated" && goal.monthly_needed && goal.target_date) {
    return status.dated(
      money(goal.monthly_needed),
      shortMonthLabel(monthOf(goal.target_date), language),
    );
  }
  if (goal.status === "overdue") return status.overdue(money(goal.remaining));
  return status.open(money(goal.remaining));
}

type GoalBrief = Pick<Goal, "status" | "monthly_needed" | "target_date" | "remaining">;

function Goals(props: { goals: Goal[] }) {
  const t = useMessages();
  const active = props.goals.filter((goal) => !goal.is_archived);
  const archived = props.goals.filter((goal) => goal.is_archived);
  return (
    <section className="mt-10">
      <h2 className="border-b border-line pb-2 font-medium">{t.plan.goals.title}</h2>
      {active.length === 0 && (
        <p className="mt-4 max-w-prose text-muted">{t.plan.goals.emptyHelp}</p>
      )}
      <ul className="mt-4 grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
        {active.map((goal) => (
          <li key={goal.id}>
            <GoalCard goal={goal} />
          </li>
        ))}
        <li>
          <OpenWindow
            w="new-goal"
            className="flex h-full min-h-24 items-center justify-center rounded-(--radius-window) border border-dashed border-control p-4 font-medium hover:bg-surface"
          >
            {t.plan.goals.new}
          </OpenWindow>
        </li>
      </ul>
      {archived.length > 0 && (
        <p className="mt-4 flex flex-wrap gap-x-4 gap-y-1 text-sm">
          <span className="text-muted">{t.plan.goals.archivedList}</span>
          {archived.map((goal) => (
            <OpenWindow key={goal.id} w={`goal:${goal.id}`} className="action">
              {goal.name}
            </OpenWindow>
          ))}
        </p>
      )}
    </section>
  );
}

function GoalCard(props: { goal: Goal }) {
  const t = useMessages();
  const language = useLanguage();
  const { goal } = props;
  const money = formatAmount;
  return (
    <OpenWindow w={`goal:${goal.id}`} className={CARD}>
      <span className="block truncate font-medium">{goal.name}</span>
      <span className="amount mt-3 block text-xl font-semibold">{money(goal.saved)}</span>
      <span className="amount block text-sm text-muted">
        {t.plan.goals.savedOf(`${goal.percent}%`, money(goal.target_amount))}
      </span>
      <span className="mt-3 block">
        <Meter value={goal.saved} total={goal.target_amount} />
      </span>
      <span className="mt-2 block text-sm text-muted">{goalStatus(goal, t, language)}</span>
    </OpenWindow>
  );
}

/** What the month saves before what is left to spend. The card opens the rule. */
function SavingCard(props: { saving: Saving }) {
  const t = useMessages();
  const { saving } = props;
  return (
    <OpenWindow w="saving" className={`${CARD} mt-4`}>
      <span className="block text-sm font-medium text-muted">{t.plan.saving.title}</span>
      <span className="mt-1 flex flex-wrap items-baseline justify-between gap-x-6 gap-y-1">
        <span className="font-medium">{savingRule(saving, t)}</span>
        <span className="text-sm text-muted">
          {t.plan.saving.now(
            formatAmount(saving.saved),
            saving.saved_percent === null ? null : formatPercent(saving.saved_percent),
            formatAmount(saving.to_spend),
          )}
        </span>
      </span>
    </OpenWindow>
  );
}

/** The area of the simulations: each one tries changes on the months ahead and changes no record. */
function Simulations() {
  const t = useMessages();
  const sheets = useQuery(savedSheetsQuery);
  return (
    <section className="mt-10">
      <div className="flex flex-wrap items-end justify-between gap-3 border-b border-line pb-2">
        <h2 className="font-medium">{t.plan.simulations.title}</h2>
        <OpenWindow w="sheet" className="action">
          <PlusIcon />
          {t.plan.simulations.new}
        </OpenWindow>
      </div>
      <p className="mt-3 max-w-prose text-sm text-muted">{t.plan.simulations.help}</p>
      {sheets.data && sheets.data.length > 0 && (
        <ul className="mt-2 divide-y divide-line">
          {sheets.data.map((sheet) => (
            <li key={sheet.id}>
              <OpenWindow
                w={`sheet:${sheet.id}`}
                className="-mx-2 flex items-center justify-between gap-3 rounded-(--radius-control) px-2 py-3 font-medium hover:bg-surface"
              >
                <span className="truncate">{sheet.name}</span>
                <ChevronRightIcon />
              </OpenWindow>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

/** The incomes that arrive every month, each with its receipts. A row opens the income. */
function Incomes(props: { items: Income[]; total: string }) {
  const t = useMessages();
  const text = t.plan.incomes;
  return (
    <section className="mt-10">
      <div className="flex flex-wrap items-end justify-between gap-3 border-b border-line pb-2">
        <h2 className="font-medium">{text.title}</h2>
        <OpenWindow w="new-income" className="action">
          <PlusIcon />
          {text.new}
        </OpenWindow>
      </div>
      {props.items.length === 0 && <p className="max-w-prose py-4 text-muted">{text.empty}</p>}
      <ul className="divide-y divide-line">
        {props.items.map((income) => (
          <li key={income.id}>
            <OpenWindow
              w={`income:${income.id}`}
              className="-mx-2 flex items-center gap-4 rounded-(--radius-control) px-2 py-3 hover:bg-surface"
            >
              <span className="min-w-0 flex-1">
                <span className="block truncate font-medium">{income.name}</span>
                <span className="block text-sm text-muted">
                  {income.account.name}
                  {income.parts.map(
                    (part) =>
                      ` · ${text.part(part.day, formatAmount(part.amount), part.month_before)}`,
                  )}
                </span>
              </span>
              <span className="amount text-right font-semibold text-positive">
                {text.perMonth(formatAmount(income.total))}
              </span>
            </OpenWindow>
          </li>
        ))}
      </ul>
      {props.items.length > 1 && (
        <p className="flex flex-wrap justify-between gap-x-4 border-t border-line pt-3 text-sm">
          <span className="text-muted">{text.total}</span>
          <span className="amount font-medium">{formatAmount(props.total)}</span>
        </p>
      )}
    </section>
  );
}

/** The calculators. They read no record and save nothing. */
function Tools() {
  const t = useMessages();
  return (
    <section className="mt-10">
      <h2 className="border-b border-line pb-2 font-medium">{t.plan.tools.title}</h2>
      <ul className="mt-4 grid gap-4 sm:grid-cols-2">
        <li>
          <OpenWindow w="salary" className={`${CARD} h-full`}>
            <span className="block font-medium">{t.plan.tools.salary}</span>
            <span className="mt-1 block text-sm text-muted">{t.plan.tools.salaryHelp}</span>
          </OpenWindow>
        </li>
        <li>
          <OpenWindow w="growth" className={`${CARD} h-full`}>
            <span className="block font-medium">{t.plan.tools.growth}</span>
            <span className="mt-1 block text-sm text-muted">{t.plan.tools.growthHelp}</span>
          </OpenWindow>
        </li>
      </ul>
    </section>
  );
}
