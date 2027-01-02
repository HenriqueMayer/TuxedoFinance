import { useSuspenseQuery } from "@tanstack/react-query";
import { useNavigate } from "@tanstack/react-router";
import { type FormEvent, useState } from "react";
import {
  fileContent,
  type ImportDecision,
  type ImportDetail,
  type ImportMapping,
  type ImportRow,
  importQuery,
  importsQuery,
  useConfirmImport,
  useDiscardImport,
  useSaveDecisions,
  useSetMapping,
  useUndoImport,
  useUpload,
} from "../data/imports";
import { type Category, categoriesQuery, type Instrument, instrumentsQuery } from "../data/ledger";
import { useLanguage, useMessages } from "../i18n";
import { formatDate, monthLabel, monthOf, todayIso } from "../lib/dates";
import { fieldMessages, formMessage } from "../lib/errors";
import { amountExample, formatAmount, parseAmount } from "../lib/money";
import { useDateOrder } from "../session";
import { AmountInput } from "../ui/AmountInput";
import { DateField } from "../ui/DateField";
import { Field } from "../ui/Field";
import { FileField } from "../ui/FileField";
import { Select } from "../ui/Select";
import { categoryChoices } from "./entry";
import { OpenWindow } from "./host";
import { NewCategory } from "./new-category";
import { Alert, ConfirmButton, values } from "./wallet";

type Action = ImportDecision["action"];

/** Choose an account and a statement file. The file is read for review; nothing is recorded. */
export function ImportStartWindow() {
  const t = useMessages();
  const order = useDateOrder();
  const navigate = useNavigate();
  const { data: instruments } = useSuspenseQuery(instrumentsQuery);
  const { data: imports } = useSuspenseQuery(importsQuery);
  const sources = instruments.filter((item) => item.kind === "account" || item.kind === "credit");
  const upload = useUpload();
  const [chosen, setChosen] = useState<string>();
  const onCard = (chosen ?? sources[0]?.id)?.startsWith("credit:") ?? false;
  const [missing, setMissing] = useState(false);
  const [balanceInvalid, setBalanceInvalid] = useState(false);

  if (sources.length === 0) return <p className="text-muted">{t.imports.noAccounts}</p>;

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const file = form.get("file");
    const source = sources.find((item) => item.id === (chosen ?? sources[0]?.id));
    const typed = String(form.get("balance") ?? "").trim();
    // The balance of a statement can be negative.
    const balance = typed === "" ? null : parseAmount(typed);
    const sign = typed.startsWith("-") ? "-" : "";
    const noFile = !(file instanceof File) || file.size === 0;
    setMissing(noFile);
    setBalanceInvalid(typed !== "" && balance === null);
    if (noFile || !source || (typed !== "" && balance === null)) return;
    upload.mutate(
      {
        [source.kind === "credit" ? "card_id" : "account_id"]: Number(source.id.split(":")[1]),
        file_name: file.name,
        content: await fileContent(file),
        closing_balance: balance === null || onCard ? null : `${sign}${balance}`,
        closing_date: balance === null || onCard ? null : String(form.get("date") || todayIso()),
      },
      {
        // The review takes the place of this window, so Back still closes it.
        onSuccess: (staged) =>
          navigate({
            to: ".",
            search: (previous) => ({ ...previous, w: `import:${staged.id}` }),
            replace: true,
            resetScroll: false,
            state: (state) => state,
          }),
      },
    );
  }

  return (
    <div className="grid grid-cols-1 gap-6">
      <form onSubmit={submit} className="grid gap-5" noValidate>
        <p className="max-w-prose text-sm text-muted">{t.imports.help}</p>
        <Field
          label={t.imports.account}
          errors={[
            ...fieldMessages(upload.error, "account_id"),
            ...fieldMessages(upload.error, "card_id"),
          ]}
        >
          {(control) => (
            <Select
              {...control}
              value={chosen ?? sources[0]?.id ?? ""}
              onChange={setChosen}
              options={sources.map((item) => {
                const name = `${item.bank_name} · ${item.name}`;
                return {
                  value: item.id,
                  label: item.kind === "credit" ? t.imports.cardOption(name) : name,
                };
              })}
            />
          )}
        </Field>
        <Field
          label={t.imports.file}
          errors={missing ? [t.imports.fileMissing] : fieldMessages(upload.error, "content")}
        >
          {(control) => <FileField {...control} name="file" accept=".ofx,.qfx,.csv,text/csv" />}
        </Field>
        {/* The balance of a card is a debt: there is no account balance to compare. */}
        <details hidden={onCard}>
          <summary className="action w-fit">{t.imports.check}</summary>
          <div className="mt-4 flex flex-wrap gap-4">
            <Field
              label={t.imports.closingBalance}
              errors={balanceInvalid ? [t.entry.amountInvalid(amountExample())] : []}
              className="w-48"
            >
              {(control) => <AmountInput {...control} name="balance" className="field amount" />}
            </Field>
            <Field label={t.imports.closingDate}>
              {(control) => (
                <DateField {...control} name="date" empty={t.dates.none} max={todayIso()} />
              )}
            </Field>
          </div>
        </details>
        <Alert message={formMessage(upload.error, t)} />
        <button
          type="submit"
          className="button-primary w-fit justify-self-end"
          disabled={upload.isPending}
        >
          {t.imports.upload}
        </button>
      </form>
      {imports.length > 0 && (
        <section>
          <h3 className="border-b border-line pb-2 text-sm font-medium text-muted">
            {t.imports.recent}
          </h3>
          <ul className="divide-y divide-line">
            {imports.map((item) => (
              <li key={item.id}>
                <OpenWindow
                  w={`import:${item.id}`}
                  className="-mx-2 flex items-center gap-3 rounded-(--radius-control) px-2 py-2.5 hover:bg-sheet"
                >
                  <span className="min-w-0 flex-1">
                    <span className="block truncate font-medium">{item.file_name}</span>
                    <span className="block truncate text-sm text-muted">
                      {item.account_name} · {formatDate(item.created_at.slice(0, 10), order)}
                    </span>
                  </span>
                  <span className="text-sm text-muted">{t.imports.status[item.status]}</span>
                </OpenWindow>
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}

/** One import: its columns, its review, or its result. */
export function ImportWindow(props: { id: number; onDone: () => void }) {
  const t = useMessages();
  const { data } = useSuspenseQuery(importQuery(props.id));
  const open = data.status === "STAGED" || data.status === "READY";
  return (
    <div className="grid grid-cols-1 gap-6">
      <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
        <p className="min-w-0 truncate font-medium">{data.file_name}</p>
        <p className="text-sm text-muted">
          {data.account_name} · {t.imports.status[data.status]}
        </p>
      </div>
      {open && data.needs_opening_date && data.account_id !== null && (
        <p role="alert" className="rounded-(--radius-control) bg-sheet p-4 text-sm">
          {t.imports.openingDate}{" "}
          <OpenWindow w={`account:${data.account_id}`} className="action">
            {t.imports.openAccount}
          </OpenWindow>
        </p>
      )}
      {data.status === "STAGED" && <Columns batch={data} />}
      {data.status === "READY" && <Review batch={data} onDone={props.onDone} />}
      {data.status === "CONFIRMED" && <Result batch={data} onDone={props.onDone} />}
      {data.status === "UNDONE" && <p className="text-muted">{t.imports.undone}</p>}
    </div>
  );
}

const DATE_FORMATS: [string, string][] = [
  ["%d/%m/%Y", "31/12/2026"],
  ["%Y-%m-%d", "2026-12-31"],
  ["%m/%d/%Y", "12/31/2026"],
  ["%d-%m-%Y", "31-12-2026"],
  ["%d.%m.%Y", "31.12.2026"],
  ["%Y/%m/%d", "2026/12/31"],
];

/** The columns of a CSV file. The server proposes them; the owner confirms. */
function Columns(props: { batch: ImportDetail }) {
  const t = useMessages();
  const { batch } = props;
  const proposal = batch.mapping;
  const save = useSetMapping(batch.id);
  const [positive, setPositive] = useState(proposal?.purchases_positive ?? false);
  const [two, setTwo] = useState(Boolean(proposal && !proposal.amount_column));

  function submit(event: FormEvent<HTMLFormElement>) {
    const typed = values(event);
    const mapping: ImportMapping = {
      date_column: typed.date ?? "",
      description_column: typed.description ?? "",
      amount_column: two ? "" : (typed.amount ?? ""),
      debit_column: two ? (typed.debit ?? "") : "",
      credit_column: two ? (typed.credit ?? "") : "",
      id_column: typed.id ?? "",
      date_format: typed.format ?? "%Y-%m-%d",
      decimal_mark: typed.mark === "," ? "," : ".",
      purchases_positive: !two && positive,
    };
    save.mutate(mapping);
  }

  const column = (name: string, label: string, value: string | undefined, optional = false) => (
    <Field label={label} className="min-w-40">
      {(control) => (
        <Select
          {...control}
          name={name}
          defaultValue={value ?? ""}
          empty={optional ? t.imports.none : undefined}
          placeholder={!optional && !value ? t.common.choose : undefined}
          options={batch.headers.map((header) => ({ value: header, label: header }))}
        />
      )}
    </Field>
  );

  return (
    <form onSubmit={submit} className="grid gap-5" noValidate>
      <div>
        <h3 className="font-medium">{t.imports.columns}</h3>
        <p className="mt-1 max-w-prose text-sm text-muted">{t.imports.columnsHelp}</p>
      </div>
      <div className="flex flex-wrap gap-4">
        {column("date", t.imports.dateColumn, proposal?.date_column)}
        {column("description", t.imports.descriptionColumn, proposal?.description_column)}
        {!two && column("amount", t.imports.amountColumn, proposal?.amount_column)}
        {two && column("debit", t.imports.debitColumn, proposal?.debit_column)}
        {two && column("credit", t.imports.creditColumn, proposal?.credit_column)}
        {column("id", t.imports.idColumn, proposal?.id_column, true)}
      </div>
      <label className="flex items-center gap-3">
        <input
          type="checkbox"
          className="size-4"
          checked={two}
          onChange={(event) => setTwo(event.target.checked)}
        />
        <span>{t.imports.twoColumns}</span>
      </label>
      {batch.card_id !== null && !two && (
        <label className="flex items-center gap-3">
          <input
            type="checkbox"
            className="size-4"
            checked={positive}
            onChange={(event) => setPositive(event.target.checked)}
          />
          <span>{t.imports.purchasesPositive}</span>
        </label>
      )}
      <div className="flex flex-wrap gap-4">
        <Field label={t.imports.dateFormat}>
          {(control) => (
            <Select
              {...control}
              name="format"
              defaultValue={proposal?.date_format}
              options={DATE_FORMATS.map(([format, example]) => ({ value: format, label: example }))}
            />
          )}
        </Field>
        <Field label={t.imports.decimalMark}>
          {(control) => (
            <Select
              {...control}
              name="mark"
              defaultValue={proposal?.decimal_mark}
              options={[
                { value: ",", label: t.imports.comma },
                { value: ".", label: t.imports.point },
              ]}
            />
          )}
        </Field>
      </div>
      <section>
        <h4 className="text-sm font-medium text-muted">{t.imports.sample}</h4>
        <div className="mt-2 overflow-x-auto">
          <table className="w-full border-collapse text-sm">
            <thead>
              <tr className="border-b border-line">
                {batch.headers.map((header) => (
                  <th key={header} scope="col" className="px-2 py-1.5 text-left font-medium">
                    {header}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {batch.sample.map((row, index) => (
                // biome-ignore lint/suspicious/noArrayIndexKey: the sample rows have no identity and never reorder.
                <tr key={index} className="border-b border-line">
                  {batch.headers.map((header) => (
                    <td key={header} className="px-2 py-1.5 whitespace-nowrap">
                      {row[header]}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
      <Alert message={formMessage(save.error, t)} />
      <button
        type="submit"
        className="button-primary w-fit justify-self-end"
        disabled={save.isPending}
      >
        {t.imports.readRows}
      </button>
    </form>
  );
}

/** The rows of the statement, each with its decision, and the confirmation. */
function Review(props: { batch: ImportDetail; onDone: () => void }) {
  const t = useMessages();
  const { batch } = props;
  const { data: categories } = useSuspenseQuery(categoriesQuery);
  const { data: instruments } = useSuspenseQuery(instrumentsQuery);
  const others = instruments.filter(
    (item) => item.kind === "account" && item.id !== `account:${batch.account_id}`,
  );
  const save = useSaveDecisions(batch.id);
  const confirm = useConfirmImport(batch.id);
  const discard = useDiscardImport(batch.id);
  const waiting = batch.rows.filter((row) => !row.action);

  return (
    <>
      <div>
        <h3 className="font-medium">{t.imports.review}</h3>
        <p className="mt-1 max-w-prose text-sm text-muted">{t.imports.reviewHelp}</p>
      </div>
      <ul className="divide-y divide-line border-y border-line">
        {batch.rows.map((row) => (
          <li key={row.id} className="py-3">
            <RowDecision
              // The key shows the saved decision when the server answers.
              key={`${row.action}-${row.category_id}-${matchOf(row)}-${row.invoice_id}-${row.counterparty_account_id}`}
              batch={batch}
              row={row}
              categories={categories}
              others={others}
            />
          </li>
        ))}
      </ul>
      <div className="grid gap-3">
        <p className={batch.undecided > 0 ? "font-medium" : "text-muted"}>
          {batch.undecided > 0 ? t.imports.undecided(batch.undecided) : t.imports.allDecided}
        </p>
        <Alert
          message={
            formMessage(save.error, t) ??
            formMessage(confirm.error, t) ??
            formMessage(discard.error, t)
          }
        />
        <div className="flex flex-wrap items-center justify-between gap-3">
          <ConfirmButton
            label={t.imports.discard}
            pending={discard.isPending}
            onConfirm={() => discard.mutate(undefined, { onSuccess: props.onDone })}
          />
          <div className="flex flex-wrap gap-3">
            {waiting.length > 0 && (
              <button
                type="button"
                className="button-quiet"
                disabled={save.isPending}
                onClick={() =>
                  save.mutate(waiting.map((row) => ({ row_id: row.id, action: "SKIP" as const })))
                }
              >
                {t.imports.skipRest}
              </button>
            )}
            <button
              type="button"
              className="button-primary"
              disabled={batch.undecided > 0 || confirm.isPending}
              onClick={() => confirm.mutate(batch.digest)}
            >
              {t.imports.confirm}
            </button>
          </div>
        </div>
      </div>
    </>
  );
}

/** The record that a row is: a movement of an account or a purchase of a card. */
function matchOf(row: ImportRow) {
  if (row.matched_movement_id !== null) return String(row.matched_movement_id);
  if (row.matched_transaction_id === null) return "";
  return recordOf({ id: row.matched_transaction_id, month: row.matched_month });
}

/** The value of a record in a list: its number, and its month when it has one. */
function recordOf(item: { id: number; month: string | null }) {
  return item.month ? `${item.id}|${item.month}` : String(item.id);
}

/** The name of a decision. On a credit of a card, the new entry is a refund. */
function actionLabel(action: Action, refund: boolean, t: ReturnType<typeof useMessages>) {
  return refund && action === "CREATE" ? t.imports.createRefund : t.imports.actions[action];
}

/** One row. A complete decision is saved at once; an incomplete one waits for its value. */
function RowDecision(props: {
  batch: ImportDetail;
  row: ImportRow;
  categories: Category[];
  others: Instrument[];
}) {
  const t = useMessages();
  const language = useLanguage();
  const order = useDateOrder();
  const { batch, row } = props;
  const save = useSaveDecisions(batch.id);
  const [action, setAction] = useState<Action | "">(row.action);
  const [account, setAccount] = useState(
    row.counterparty_account_id ? `account:${row.counterparty_account_id}` : "",
  );
  // The name of a category that the owner is creating for this row.
  const [named, setNamed] = useState<string | null>(null);
  const income = !row.amount.startsWith("-");
  const absolute = row.amount.replace("-", "");
  const onCard = batch.card_id !== null;
  // A credit on a card is a refund: it lowers the expenses.
  const refund = onCard && income;
  const kind = income && !onCard ? "INCOME" : "EXPENSE";
  const choices = props.categories.filter(
    (item) => item.transaction_type === null || item.transaction_type === kind,
  );

  const offered: Action[] = [];
  if (!row.only_skip) {
    if (row.installments) offered.push("PLAN");
    offered.push("CREATE");
    if (row.joins !== null) offered.push("JOIN");
    if (row.expected.length > 0) offered.push("EXPECTED");
    if (row.matches.length > 0) offered.push("MATCH");
    if (!onCard && !income && batch.invoices.length > 0) offered.push("PAY_INVOICE");
    if (!onCard && props.others.length > 0) offered.push("TRANSFER");
  }
  offered.push("SKIP");

  // A record of a card can be one month of an entry, so its choice has the month too.
  const match = (value: string) => {
    const [id, month] = value.split("|");
    return onCard || action === "EXPECTED"
      ? { matched_transaction_id: Number(id), matched_month: month || null }
      : { matched_movement_id: Number(id) };
  };
  const why = row.date > todayIso() ? "future" : "before";
  const note = row.only_skip
    ? t.imports.onlySkip[why]
    : row.earlier
      ? t.imports.earlier[row.earlier]
      : row.matches[0] && row.matches[0].date !== row.date && action !== "MATCH"
        ? t.imports.near
        : !action && row.expected.length > 0
          ? t.imports.expectedNear
          : action === "PLAN" && row.installments && row.installment
            ? t.imports.plan(row.installments - row.installment + 1)
            : refund
              ? t.imports.cardCredit
              : undefined;

  function send(decision: Omit<ImportDecision, "row_id">) {
    save.mutate([{ row_id: row.id, ...decision }]);
  }

  function choose(next: Action) {
    setAction(next);
    save.reset();
    if (next === "SKIP") send({ action: "SKIP" });
    // One recorded movement can only be that one.
    const only = row.matches.length === 1 ? row.matches[0] : undefined;
    if (next === "MATCH" && only) send({ action: "MATCH", ...match(recordOf(only)) });
    if (next === "JOIN") send({ action: "JOIN", joined_row_id: row.joins });
  }

  const label = t.imports.action(row.description);
  return (
    <div className="grid gap-2">
      <div className="flex items-baseline gap-3">
        <span className="min-w-0 flex-1">
          <span className="block truncate font-medium">{row.description}</span>
          <span className="block text-sm text-muted">
            {formatDate(row.date, order)}
            {row.installment !== null && row.installments !== null && row.bill_month !== null && (
              <>
                {" · "}
                {t.imports.installment(
                  row.installment,
                  row.installments,
                  monthLabel(monthOf(row.bill_month), language),
                )}
              </>
            )}
          </span>
        </span>
        <span className={`amount font-semibold ${income ? "text-positive" : ""}`}>
          {income ? "+" : "−"}
          {formatAmount(absolute)}
        </span>
      </div>
      <div className="flex flex-wrap items-center gap-3">
        <Select
          compact
          aria-label={label}
          value={action}
          disabled={save.isPending}
          placeholder={t.imports.choose}
          options={offered.map((item) => ({ value: item, label: actionLabel(item, refund, t) }))}
          onChange={(value) => choose(value as Action)}
        />
        {(action === "CREATE" || action === "PLAN") && (
          <Select
            compact
            aria-label={`${t.entry.category}: ${row.description}`}
            defaultValue={row.category_id ? String(row.category_id) : ""}
            disabled={save.isPending}
            placeholder={t.entry.chooseCategory}
            options={categoryChoices(choices, props.categories)}
            onChange={(value) => {
              setNamed(null);
              send({ action, category_id: Number(value) });
            }}
            fresh={{ label: t.categories.fresh, onChoose: setNamed }}
          />
        )}
        {row.suggested_by && action === row.action && (
          <span className="text-sm text-muted">{t.imports.suggestedBy[row.suggested_by]}</span>
        )}
        {action === "MATCH" && (
          <Select
            compact
            aria-label={`${t.imports.movement}: ${row.description}`}
            defaultValue={matchOf(row)}
            disabled={save.isPending}
            placeholder={t.imports.choose}
            options={row.matches.map((item) => ({
              value: recordOf(item),
              label: t.imports.matchOption(item.label, formatDate(item.date, order)),
            }))}
            onChange={(value) => send({ action: "MATCH", ...match(value) })}
          />
        )}
        {action === "EXPECTED" && (
          <Select
            compact
            aria-label={`${t.imports.expectedMonth}: ${row.description}`}
            defaultValue={matchOf(row)}
            disabled={save.isPending}
            placeholder={t.imports.choose}
            options={row.expected.map((item) => ({
              value: recordOf(item),
              label: t.imports.expectedOption(
                item.label,
                monthLabel(monthOf(item.month), language),
                formatAmount(item.amount),
              ),
            }))}
            onChange={(value) => send({ action: "EXPECTED", ...match(value) })}
          />
        )}
        {action === "PAY_INVOICE" && (
          <Select
            compact
            aria-label={`${t.imports.invoice}: ${row.description}`}
            defaultValue={row.invoice_id ? String(row.invoice_id) : ""}
            disabled={save.isPending}
            placeholder={t.imports.choose}
            options={batch.invoices.map((item) => ({
              value: String(item.id),
              label: t.imports.invoiceOption(
                item.card_name,
                monthLabel(monthOf(item.month), language),
                formatAmount(item.remaining),
              ),
            }))}
            onChange={(value) => send({ action: "PAY_INVOICE", invoice_id: Number(value) })}
          />
        )}
        {action === "TRANSFER" && (
          <Select
            compact
            aria-label={`${t.imports.otherAccount}: ${row.description}`}
            value={account}
            disabled={save.isPending}
            placeholder={t.imports.choose}
            options={props.others.map((item) => ({
              value: item.id,
              label: `${item.bank_name} · ${item.name}`,
            }))}
            onChange={(value) => {
              setAccount(value);
              send({
                action: "TRANSFER",
                counterparty_account_id: Number(value.split(":")[1]),
              });
            }}
          />
        )}
      </div>
      {named !== null && (action === "CREATE" || action === "PLAN") && (
        <NewCategory
          key={named}
          name={named}
          kind={kind}
          parents={choices}
          all={props.categories}
          onCreated={(id) => {
            setNamed(null);
            send({ action, category_id: id });
          }}
          onCancel={() => setNamed(null)}
        />
      )}
      {note && <p className="text-sm text-muted">{note}</p>}
      <Alert message={formMessage(save.error, t)} />
    </div>
  );
}

/** A confirmed import: what it did, the balance check, and the undo. */
function Result(props: { batch: ImportDetail; onDone: () => void }) {
  const t = useMessages();
  const order = useDateOrder();
  const { batch } = props;
  const undo = useUndoImport(batch.id);
  const skipped = batch.rows.filter((row) => row.action === "SKIP").length;
  const check = batch.reconciliation;
  const money = formatAmount;
  return (
    <>
      <div className="grid gap-1">
        <p className="text-lg font-medium">{t.imports.confirmed(batch.rows.length - skipped)}</p>
        {skipped > 0 && <p className="text-muted">{t.imports.skipped(skipped)}</p>}
        {check && (
          <p className={Number(check.difference) === 0 ? "text-muted" : ""}>
            {Number(check.difference) === 0
              ? t.imports.balanceMatches(formatDate(check.date, order))
              : t.imports.balanceDiffers(
                  formatDate(check.date, order),
                  money(check.expected),
                  money(check.actual),
                )}
          </p>
        )}
      </div>
      <ul className="divide-y divide-line border-y border-line">
        {batch.rows.map((row) => (
          <li key={row.id} className="flex items-baseline gap-3 py-2">
            <span className="min-w-0 flex-1">
              <span className="block truncate">{row.description}</span>
              <span className="block text-sm text-muted">
                {formatDate(row.date, order)} ·{" "}
                {row.action
                  ? actionLabel(
                      row.action,
                      batch.card_id !== null && !row.amount.startsWith("-"),
                      t,
                    )
                  : ""}
              </span>
            </span>
            <span className="amount">{money(row.amount)}</span>
          </li>
        ))}
      </ul>
      <div className="grid gap-2">
        <p className="text-sm text-muted">{t.imports.undoHelp}</p>
        <Alert message={formMessage(undo.error, t)} />
        <div className="flex flex-wrap items-center justify-between gap-3">
          <button
            type="button"
            className="button-quiet"
            disabled={undo.isPending}
            onClick={() => undo.mutate()}
          >
            {t.imports.undo}
          </button>
          <button type="button" className="button-primary" onClick={props.onDone}>
            {t.imports.done}
          </button>
        </div>
      </div>
    </>
  );
}
