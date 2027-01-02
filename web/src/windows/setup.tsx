import { useQuery, useSuspenseQuery } from "@tanstack/react-query";
import { useNavigate } from "@tanstack/react-router";
import { type FormEvent, type ReactNode, useState } from "react";
import { type SetupItem, setupQuery, useSetup } from "../data/connections";
import { instrumentsQuery } from "../data/ledger";
import { useMessages } from "../i18n";
import { shiftDay, todayIso } from "../lib/dates";
import { fieldMessages, formMessage } from "../lib/errors";
import { amountExample, editableAmount, formatAmount } from "../lib/money";
import { releaseAll } from "../lib/unsaved";
import { AmountInput } from "../ui/AmountInput";
import { LoadFailed } from "../ui/Boundary";
import { DateField } from "../ui/DateField";
import { Field } from "../ui/Field";
import { Select } from "../ui/Select";
import { Alert, parseBalance } from "./wallet";

type FieldName = "bank_name" | "name" | "opening_balance" | "account" | "closing_day" | "due_day";

/** What the bank says for a field, as the field writes it. Empty when it says nothing. */
function said(item: SetupItem, field: FieldName): string {
  const value = item[field];
  if (value === null) return "";
  return field === "opening_balance" ? editableAmount(String(value)) : String(value);
}

/**
 * The accounts and cards that the connected banks need here, as the banks say
 * them. The owner checks, changes and fills them before anything is created.
 * `id` is one account of a bank: only it, and the account that pays it, start chosen.
 */
export function SetupWindow(props: { id?: number }) {
  const t = useMessages();
  const navigate = useNavigate();
  const [since, setSince] = useState(() => shiftDay(todayIso(), -30));
  const preview = useQuery(setupQuery(since));
  const { data: instruments } = useSuspenseQuery(instrumentsQuery);
  const create = useSetup();
  const [typed, setTyped] = useState<Record<string, string>>({});
  const [chosen, setChosen] = useState<Record<number, boolean>>({});
  const [empty, setEmpty] = useState(false);
  const [missing, setMissing] = useState<Record<string, string>>({});

  const items = preview.data?.items ?? [];
  const asked = items.find((item) => item.linked_id === props.id);
  const isIn = (item: SetupItem) =>
    chosen[item.linked_id] ??
    (!asked || item === asked || asked.account === `new:${item.linked_id}`);
  const included = items.filter(isIn);
  const valueIn = (item: SetupItem, field: FieldName) =>
    typed[`${item.linked_id}.${field}`] ?? said(item, field);

  const payers = [
    ...instruments
      .filter((item) => item.kind === "account")
      .map((item) => ({ value: item.id, label: `${item.bank_name} · ${item.name}` })),
    ...included
      .filter((item) => item.kind === "ACCOUNT")
      .map((item) => ({
        value: `new:${item.linked_id}`,
        label: t.setup.newAccount(`${valueIn(item, "bank_name")} · ${valueIn(item, "name")}`),
      })),
  ];
  const payerOf = (item: SetupItem) => {
    const value = valueIn(item, "account");
    return payers.some((payer) => payer.value === value) ? value : "";
  };

  function changeDay(day: string) {
    setSince(day);
    // The balance of another day is another balance.
    setTyped((now) =>
      Object.fromEntries(Object.entries(now).filter(([key]) => !key.endsWith(".opening_balance"))),
    );
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setEmpty(included.length === 0);
    if (included.length === 0) return;
    const absent: Record<string, string> = {};
    for (const item of included) {
      if (item.kind !== "ACCOUNT") continue;
      const text = valueIn(item, "opening_balance").trim();
      // An empty balance is not zero: the owner has to say it.
      if (text === "") absent[`${item.linked_id}.opening_balance`] = t.setup.required;
      else if (parseBalance(text) === null) {
        absent[`${item.linked_id}.opening_balance`] = t.entry.amountInvalid(amountExample());
      }
    }
    for (const item of included) {
      if (item.kind !== "CARD") continue;
      if (!payerOf(item)) absent[`${item.linked_id}.account`] = t.setup.required;
      for (const field of ["closing_day", "due_day"] as const) {
        if (!valueIn(item, field)) absent[`${item.linked_id}.${field}`] = t.setup.required;
      }
    }
    setMissing(absent);
    if (Object.keys(absent).length > 0) return;
    create.mutate(
      {
        since,
        accounts: included
          .filter((item) => item.kind === "ACCOUNT")
          .map((item) => ({
            linked_id: item.linked_id,
            bank_name: valueIn(item, "bank_name"),
            name: valueIn(item, "name"),
            opening_balance: parseBalance(valueIn(item, "opening_balance")) ?? "0",
          })),
        cards: included
          .filter((item) => item.kind === "CARD")
          .map((item) => ({
            linked_id: item.linked_id,
            account: payerOf(item),
            name: valueIn(item, "name"),
            closing_day: Number(valueIn(item, "closing_day")) || 0,
            due_day: Number(valueIn(item, "due_day")) || 0,
          })),
      },
      {
        // The banks take the place of this window: the next step is to read them.
        onSuccess: () => {
          releaseAll(); // What was typed is saved.
          navigate({
            to: ".",
            search: (previous) => ({ ...previous, w: "connections" }),
            replace: true,
            resetScroll: false,
            state: (state) => state,
          });
        },
      },
    );
  }

  return (
    <form
      onSubmit={submit}
      className="grid grid-cols-1 gap-6"
      noValidate
      data-unsaved={Object.keys(typed).length > 0 ? "" : undefined}
    >
      <p className="max-w-prose text-sm text-muted">{t.setup.help}</p>
      <Field
        label={t.setup.since}
        help={t.setup.sinceHelp}
        errors={fieldMessages(create.error, "since")}
      >
        {(control) => (
          <DateField {...control} value={since} onChange={changeDay} max={todayIso()} />
        )}
      </Field>
      {preview.isPending && (
        <p role="status" className="text-muted">
          {t.setup.asking}
        </p>
      )}
      {preview.isError && <LoadFailed error={preview.error} retry={() => preview.refetch()} />}
      {preview.data && items.length === 0 && <p>{t.setup.nothing}</p>}
      {items.map((item) => (
        <Item
          key={item.linked_id}
          item={item}
          on={isIn(item)}
          onInclude={(on) => setChosen((now) => ({ ...now, [item.linked_id]: on }))}
          value={(field) => (field === "account" ? payerOf(item) : valueIn(item, field))}
          onChange={(field, value) =>
            setTyped((now) => ({ ...now, [`${item.linked_id}.${field}`]: value }))
          }
          errors={(field) => {
            const key = `${item.linked_id}.${field}`;
            return missing[key] ? [missing[key]] : fieldMessages(create.error, key);
          }}
          payers={payers}
        />
      ))}
      <Alert
        message={empty && included.length === 0 ? t.setup.includeOne : formMessage(create.error, t)}
      />
      {items.length > 0 && (
        <button
          type="submit"
          className="button-primary w-fit justify-self-end"
          disabled={create.isPending}
        >
          {create.isPending ? t.setup.creating : t.setup.submit(included.length)}
        </button>
      )}
    </form>
  );
}

function Item(props: {
  item: SetupItem;
  on: boolean;
  onInclude: (on: boolean) => void;
  value: (field: FieldName) => string;
  onChange: (field: FieldName, value: string) => void;
  errors: (field: FieldName | "target") => string[];
  payers: { value: string; label: string }[];
}) {
  const t = useMessages();
  const { item, value, onChange, errors } = props;

  const differs = (field: FieldName) => {
    const before = said(item, field);
    const now = value(field).trim();
    if (before === "" || now === "" || before === now) return false;
    if (field !== "opening_balance") return true;
    return Number(parseBalance(now) ?? Number.NaN) !== Number(item.opening_balance);
  };
  const warning = (field: FieldName, critical: string | null) =>
    differs(field) && (
      <Warning
        title={critical ? t.setup.critical : t.setup.renamed}
        critical={critical !== null}
        change={`${said(item, field)} → ${value(field).trim()}`}
        onUndo={() => onChange(field, said(item, field))}
      >
        {critical ?? t.setup.renamedHelp}
      </Warning>
    );
  const text = (field: "bank_name" | "name", label: string) => (
    <div className="grid grid-cols-1 gap-2">
      <Field label={label} errors={errors(field)}>
        {(control) => (
          <input
            {...control}
            className="field"
            value={value(field)}
            onChange={(event) => onChange(field, event.target.value)}
            autoComplete="off"
          />
        )}
      </Field>
      {warning(field, null)}
    </div>
  );
  const day = (field: "closing_day" | "due_day", label: string) => (
    <Field
      label={label}
      help={item[field] === null ? t.setup.dayMissing : undefined}
      errors={errors(field)}
    >
      {(control) => (
        <input
          {...control}
          type="number"
          min={1}
          max={31}
          className="field"
          value={value(field)}
          onChange={(event) => onChange(field, event.target.value)}
        />
      )}
    </Field>
  );

  return (
    <section
      aria-label={`${item.bank_name} · ${item.name}`}
      className="grid grid-cols-1 gap-4 border-t border-line pt-5"
    >
      <div className="flex items-center justify-between gap-4">
        <div className="min-w-0">
          <h3 className="truncate font-semibold">{item.name}</h3>
          <p className="truncate text-sm text-muted">
            {item.bank_name} · {item.kind === "ACCOUNT" ? t.wallet.account : t.wallet.card}
          </p>
        </div>
        <button
          type="button"
          className="action shrink-0"
          onClick={() => props.onInclude(!props.on)}
        >
          {props.on ? t.setup.exclude : t.setup.include}
        </button>
      </div>
      <Alert message={errors("target")[0] ?? item.problem} />
      <p className="text-sm text-muted">{props.on ? t.setup.included : t.setup.left}</p>
      {props.on && item.kind === "ACCOUNT" && (
        <>
          {text("bank_name", t.firstAccount.bank)}
          {text("name", t.firstAccount.name)}
          <div className="grid grid-cols-1 gap-2">
            <Field
              label={`${t.wallet.openingBalance} (R$)`}
              help={item.opening_balance === null ? t.setup.openingMissing : t.setup.openingHelp}
              errors={errors("opening_balance")}
            >
              {(control) => (
                <AmountInput
                  signed
                  {...control}
                  className="field amount"
                  value={value("opening_balance")}
                  onChange={(next) => onChange("opening_balance", next)}
                />
              )}
            </Field>
            {item.bank_balance !== null && (
              <p className="amount text-sm">
                {t.setup.bankBalance(formatAmount(item.bank_balance))}
              </p>
            )}
            {warning("opening_balance", t.setup.balanceHelp)}
          </div>
        </>
      )}
      {props.on && item.kind === "CARD" && (
        <>
          {text("name", t.wallet.cardName)}
          <Field label={t.setup.payer} errors={errors("account")}>
            {(control) => (
              <Select
                {...control}
                value={value("account")}
                onChange={(next) => onChange("account", next)}
                placeholder={t.common.choose}
                options={props.payers}
              />
            )}
          </Field>
          <div className="grid items-start gap-5 sm:grid-cols-2">
            {day("closing_day", t.wallet.closingDay)}
            {day("due_day", t.wallet.dueDay)}
          </div>
          {warning("closing_day", t.setup.dayHelp)}
          {warning("due_day", t.setup.dayHelp)}
        </>
      )}
    </section>
  );
}

/** A value that is no longer the one of the bank: what changed, and what happens because of it. */
function Warning(props: {
  title: string;
  critical: boolean;
  change: string;
  onUndo: () => void;
  children: ReactNode;
}) {
  const t = useMessages();
  return (
    <div
      role="status"
      className={`grid grid-cols-1 gap-1 rounded-(--radius-control) border p-3 text-sm ${
        props.critical ? "border-negative" : "border-line"
      }`}
    >
      <p className={`font-semibold ${props.critical ? "text-negative" : ""}`}>{props.title}</p>
      <p className="amount font-medium break-words">{props.change}</p>
      <p className="text-muted">{props.children}</p>
      <button type="button" className="action mt-1 w-fit" onClick={props.onUndo}>
        {t.setup.useBank}
      </button>
    </div>
  );
}
