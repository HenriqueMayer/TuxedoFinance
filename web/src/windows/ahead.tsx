import { useSuspenseQuery } from "@tanstack/react-query";
import { type FormEvent, useState } from "react";
import {
  type ForecastLine,
  forecastPartsQuery,
  type Saving,
  savingQuery,
  useSetSaving,
} from "../data/plan";
import { useLanguage, useMessages } from "../i18n";
import type { Messages } from "../i18n/en";
import { formatDate, isMonth, monthLabel, shiftMonth, todayIso } from "../lib/dates";
import { fieldMessages, formMessage } from "../lib/errors";
import { editableAmount, formatAmount, formatPercent, parseAmount } from "../lib/money";
import { useDateOrder } from "../session";
import { AmountInput } from "../ui/AmountInput";
import { Field } from "../ui/Field";
import { Segmented } from "../ui/Segmented";
import { autofocus } from "../ui/Window";
import { OpenWindow, type WindowId } from "./host";
import { Alert, values } from "./wallet";

/** The name of the window with the parts of one value of the months ahead. */
export function aheadId(row: string, month: string): `ahead:${string}` {
  return `ahead:${month}:${row}`;
}

/** The name of a value or of a line. A card brings its own name. */
function nameOf(kind: string, label: string, t: Messages): string {
  if (label) return label;
  const names: Record<string, string> = { ...t.plan.ahead.rows, ...t.plan.ahead.lines };
  return names[kind] ?? kind;
}

/** What one value of one month is made of. The id is "ahead:month:row". */
export function AheadWindow(props: { id: string }) {
  const t = useMessages();
  const language = useLanguage();
  const [, text = "", ...rest] = props.id.split(":");
  const month = isMonth(text) ? text : todayIso().slice(0, 7);
  const { data } = useSuspenseQuery(forecastPartsQuery(rest.join(":"), month));
  const help = (t.plan.ahead.help as Record<string, string>)[data.row];
  return (
    <div className="grid grid-cols-1 gap-5">
      <div>
        <p className="text-sm text-muted">{monthLabel(month, language)}</p>
        <p className="flex flex-wrap items-baseline justify-between gap-x-4 text-lg font-semibold">
          <span>{nameOf(data.row, data.label, t)}</span>
          <span className="amount">{formatAmount(data.total)}</span>
        </p>
        {help && <p className="mt-1 max-w-prose text-sm text-muted">{help}</p>}
      </div>
      {data.lines.length === 0 ? (
        <p className="text-muted">{t.plan.ahead.nothing}</p>
      ) : (
        <ul className="divide-y divide-line border-t border-line">
          {data.lines.map((line) => (
            <li key={`${line.kind}-${line.id}-${line.date}-${line.amount}`}>
              <Line line={line} month={month} />
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

/** The window that a line opens: a record, the saving rule or the parts of another value. */
function targetOf(line: ForecastLine, month: string, t: Messages): WindowId | null {
  if (line.kind === "entry") return `transaction:${line.id ?? 0}`;
  if (line.kind === "account") return `account:${line.id ?? 0}`;
  if (line.kind === "investment") return `investment:${line.id ?? 0}`;
  if (line.kind === "rule") return "saving";
  if (line.kind === "previous") return aheadId("balance", shiftMonth(month, -1));
  if (line.kind.startsWith("card:") || line.kind in t.plan.ahead.rows) {
    return aheadId(line.kind, month);
  }
  return null;
}

function Line(props: { line: ForecastLine; month: string }) {
  const t = useMessages();
  const order = useDateOrder();
  const { line } = props;
  const target = targetOf(line, props.month, t);
  const details = [
    line.date && formatDate(line.date, order),
    line.installment_number !== null &&
      line.installment_count !== null &&
      t.analysis.installment(line.installment_number, line.installment_count),
  ].filter(Boolean);
  const content = (
    <>
      <span className="min-w-0 flex-1">
        <span className="block truncate font-medium">{nameOf(line.kind, line.label, t)}</span>
        {details.length > 0 && (
          <span className="block truncate text-sm text-muted">{details.join(" · ")}</span>
        )}
      </span>
      <span className={`amount font-semibold ${Number(line.amount) < 0 ? "text-negative" : ""}`}>
        {formatAmount(line.amount)}
      </span>
    </>
  );
  if (target === null) return <div className="flex items-center gap-3 py-2">{content}</div>;
  return (
    <OpenWindow
      w={target}
      className="-mx-2 flex items-center gap-3 rounded-(--radius-control) px-2 py-2 hover:bg-ink/5"
    >
      {content}
    </OpenWindow>
  );
}

/** What the owner saves each month: a part of the income or a fixed amount. */
export function SavingWindow(props: { onDone: () => void }) {
  const { data } = useSuspenseQuery(savingQuery);
  return <SavingForm saving={data} onDone={props.onDone} />;
}

function SavingForm(props: { saving: Saving; onDone: () => void }) {
  const t = useMessages();
  const text = t.plan.saving;
  const { saving } = props;
  const save = useSetSaving();
  const [kind, setKind] = useState<"percent" | "amount">(
    saving.amount !== null ? "amount" : "percent",
  );
  const [invalid, setInvalid] = useState(false);
  const current = saving[kind];

  function submit(event: FormEvent<HTMLFormElement>) {
    const typed = parseAmount(values(event).value ?? "");
    setInvalid(typed === null);
    if (typed === null) return;
    save.mutate({ percent: null, amount: null, [kind]: typed }, { onSuccess: props.onDone });
  }

  return (
    <form onSubmit={submit} className="grid gap-5" noValidate>
      <p className="max-w-prose text-sm text-muted">{text.help}</p>
      <Segmented
        label={text.kind}
        value={kind}
        options={[
          { value: "percent", label: text.percent },
          { value: "amount", label: text.amount },
        ]}
        onChange={(value) => {
          setKind(value);
          setInvalid(false);
          save.reset();
        }}
      />
      <Field
        label={kind === "percent" ? text.percentLabel : text.amountLabel}
        errors={invalid ? [text.invalid] : fieldMessages(save.error, kind)}
        help={text.from}
        className="max-w-sm"
      >
        {(control) => (
          <AmountInput
            {...control}
            {...autofocus}
            key={kind}
            name="value"
            className="field amount"
            defaultValue={current ? editableAmount(current) : ""}
          />
        )}
      </Field>
      <p className="text-sm text-muted">
        {text.now(
          formatAmount(saving.saved),
          saving.saved_percent === null ? null : formatPercent(saving.saved_percent),
          formatAmount(saving.to_spend),
        )}
      </p>
      <Alert message={formMessage(save.error, t)} />
      <div className="flex flex-wrap items-center justify-between gap-3">
        {saving.since ? (
          <button
            type="button"
            className="button-quiet"
            disabled={save.isPending}
            onClick={() =>
              save.mutate({ percent: null, amount: null }, { onSuccess: props.onDone })
            }
          >
            {text.remove}
          </button>
        ) : (
          <span />
        )}
        <button type="submit" className="button-primary" disabled={save.isPending}>
          {t.common.save}
        </button>
      </div>
    </form>
  );
}

/** The rule in words, for the card of the Plan page. */
export function savingRule(saving: Saving, t: Messages): string {
  if (saving.percent !== null) return t.plan.saving.rulePercent(formatPercent(saving.percent));
  if (saving.amount !== null) return t.plan.saving.ruleAmount(formatAmount(saving.amount));
  return t.plan.saving.none;
}
