import { useQuery } from "@tanstack/react-query";
import { type Forecast, forecastQuery } from "../data/plan";
import { useLanguage, useMessages } from "../i18n";
import { monthLabel, monthOf, shortMonthLabel } from "../lib/dates";
import { editableAmount, formatAmount, formatPercent } from "../lib/money";
import { LoadFailed } from "../ui/Boundary";
import { aheadId } from "../windows/ahead";
import { OpenWindow } from "../windows/host";

const LABEL = "sticky left-0 z-10 bg-surface py-1 pr-3 pl-4 text-left font-normal";

type Row = {
  /** The name of the value in the API: it opens the parts of the value. */
  row: string;
  name: string;
  amounts: string[];
  strong?: boolean;
  /** A thin line above: the row is the result of the rows before it. */
  line?: boolean;
  /** A small text under each amount. */
  notes?: (string | null)[];
};

/** The current month and the eleven after it. Each value opens what it is made of. */
export function MonthsAhead() {
  const t = useMessages();
  const language = useLanguage();
  const query = useQuery(forecastQuery);
  const text = t.plan.ahead;
  const forecast = query.data;
  const lowest = forecast?.months.find((month) => month.month === forecast.lowest);

  return (
    <section className="mt-6 rounded-(--radius-window) border border-line bg-surface py-5">
      <div className="flex flex-wrap items-baseline justify-between gap-x-6 gap-y-1 px-4">
        <h2 className="font-medium">{text.title}</h2>
        {forecast && (
          <p className="text-sm text-muted">
            {text.today(formatAmount(forecast.opening_balance))}
            {Number(forecast.earlier) !== 0 && ` · ${text.earlier(formatAmount(forecast.earlier))}`}
          </p>
        )}
      </div>
      {query.isPending && <p className="px-4 pt-4 text-muted">{t.common.loading}</p>}
      {query.isError && (
        <LoadFailed error={query.error} retry={() => query.refetch()} className="px-4 pt-4" />
      )}
      {forecast && lowest && (
        <>
          <p className="px-4 pt-1 text-sm">
            {text.lowest(monthLabel(monthOf(lowest.month), language), formatAmount(lowest.balance))}
          </p>
          <Table forecast={forecast} />
        </>
      )}
    </section>
  );
}

function rowsOf(forecast: Forecast, t: ReturnType<typeof useMessages>): Row[] {
  const text = t.plan.ahead.rows;
  const { months, cards } = forecast;
  const column = (name: "income" | "saved" | "to_spend" | "outside" | "result" | "balance") =>
    months.map((month) => month[name]);
  const returned = months.map((month) => month.from_investments);
  return [
    { row: "income", name: text.income, amounts: column("income") },
    {
      row: "saved",
      name: text.saved,
      amounts: column("saved"),
      notes: months.map((month) =>
        month.saved_percent !== null && Number(month.saved) !== 0
          ? formatPercent(month.saved_percent)
          : null,
      ),
    },
    { row: "to_spend", name: text.to_spend, amounts: column("to_spend"), strong: true, line: true },
    ...cards.map((card) => ({ row: `card:${card.id}`, name: card.name, amounts: card.amounts })),
    { row: "outside", name: text.outside, amounts: column("outside") },
    { row: "result", name: text.result, amounts: column("result"), strong: true, line: true },
    ...(returned.some((amount) => Number(amount) !== 0)
      ? [{ row: "from_investments", name: text.from_investments, amounts: returned }]
      : []),
    { row: "balance", name: text.balance, amounts: column("balance"), strong: true },
  ];
}

function Table(props: { forecast: Forecast }) {
  const t = useMessages();
  const language = useLanguage();
  const { months } = props.forecast;
  const names = months.map((month) => shortMonthLabel(monthOf(month.month), language));
  return (
    // biome-ignore lint/a11y/noNoninteractiveTabindex: a keyboard scrolls the table when it is focused.
    <section className="mt-3 overflow-x-auto" aria-label={t.plan.ahead.title} tabIndex={0}>
      <table className="w-full border-collapse text-xs">
        <thead>
          <tr className="border-b border-line text-muted">
            <th scope="col" className={LABEL}>
              R$
            </th>
            {months.map((month, index) => (
              <th
                key={month.month}
                scope="col"
                className="px-1.5 py-1 text-right font-medium whitespace-nowrap last:pr-4"
              >
                {names[index]}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rowsOf(props.forecast, t).map((row) => (
            <tr key={row.row} className={row.line ? "border-t border-control" : ""}>
              <th scope="row" className={`${LABEL} ${row.strong ? "font-semibold" : ""}`}>
                <span className="block max-w-32 truncate sm:max-w-40">{row.name}</span>
              </th>
              {months.map((month, index) => {
                const amount = row.amounts[index] ?? "0.00";
                const note = row.notes?.[index];
                const empty = Number(amount) === 0;
                return (
                  <td key={month.month} className="p-0 text-right last:pr-2.5">
                    <OpenWindow
                      w={aheadId(row.row, monthOf(month.month))}
                      aria-label={t.plan.ahead.cell(
                        row.name,
                        names[index] ?? "",
                        formatAmount(amount),
                      )}
                      className={`amount block rounded-(--radius-control) px-1.5 py-1.5 whitespace-nowrap hover:bg-ink/5 ${
                        row.strong ? "font-semibold" : ""
                      } ${Number(amount) < 0 ? "text-negative" : empty ? "text-muted" : ""}`}
                    >
                      {empty && !row.strong ? "–" : editableAmount(amount)}
                      {note && <span className="block text-muted">{note}</span>}
                    </OpenWindow>
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}
