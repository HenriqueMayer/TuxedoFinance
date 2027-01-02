import { useQuery, useSuspenseQuery } from "@tanstack/react-query";
import { type ReactNode, useRef, useState } from "react";
import { type Category, categoriesQuery } from "../data/ledger";
import {
  choiceOf,
  isOpen,
  type Line,
  type LineRow,
  type Refused,
  reviewQuery,
  type Sheet,
  useApprove,
  useChoose,
  useReviewAgain,
  useUndoApproval,
} from "../data/review";
import { useLanguage, useMessages } from "../i18n";
import { formatDate, monthLabel, monthOf } from "../lib/dates";
import { formMessage } from "../lib/errors";
import { formatAmount } from "../lib/money";
import { useDateOrder } from "../session";
import { LoadFailed } from "../ui/Boundary";
import { ChevronDownIcon } from "../ui/icons";
import { type Choice, Select } from "../ui/Select";
import { categoryChoices } from "./entry";
import { OpenWindow } from "./host";
import { NewCategory } from "./new-category";
import { Alert, ConfirmButton } from "./wallet";

type Step = 0 | 1 | 2;

/**
 * Every open review of the banks, in three steps: what only moves, the category
 * of each place, and the result. Each choice is saved at once; one button records all.
 */
export function ReviewWindow(props: { onDone: () => void }) {
  const t = useMessages();
  const [step, setStep] = useState<Step>(0);
  const [refused, setRefused] = useState<Refused[]>([]);
  const sheet = useQuery(reviewQuery(refused));
  const again = useReviewAgain();
  const approve = useApprove();
  const root = useRef<HTMLDivElement>(null);

  function go(next: Step) {
    setStep(next);
    approve.reset();
    if (next === 2) again(); // The choices changed the result.
    root.current?.parentElement?.scrollTo(0, 0);
  }

  if (approve.data) return <Approved result={approve.data} onDone={props.onDone} />;
  if (sheet.isError) return <LoadFailed error={sheet.error} retry={() => sheet.refetch()} />;
  if (!sheet.data) {
    return (
      <p role="status" className="text-muted">
        {t.review.working}
      </p>
    );
  }
  const data = sheet.data;
  if (data.reviews.length === 0) return <p>{t.review.nothing}</p>;
  const names = [t.review.check, t.review.places, t.review.approve];
  return (
    <div ref={root} className="grid grid-cols-1 gap-6">
      <ol className="flex flex-wrap gap-2">
        {names.map((name, index) => (
          <li key={name}>
            <button
              type="button"
              className="chip"
              aria-pressed={index === step}
              onClick={() => go(index as Step)}
            >
              {index + 1}. {name}
            </button>
          </li>
        ))}
      </ol>
      {step === 0 && <Check sheet={data} refused={refused} onRefused={setRefused} />}
      {step === 1 && <Places sheet={data} />}
      {step === 2 && <Outcome sheet={data} working={sheet.isFetching} onPlaces={() => go(1)} />}
      <div className="sticky -bottom-5 -mx-5 -mb-5 grid gap-2 border-line border-t bg-surface px-5 py-3">
        <Alert message={formMessage(approve.error, t)} />
        <div className="flex items-center justify-between gap-3">
          {step > 0 ? (
            <button type="button" className="button-quiet" onClick={() => go((step - 1) as Step)}>
              {t.review.back}
            </button>
          ) : (
            <span />
          )}
          {step < 2 ? (
            <button type="button" className="button-primary" onClick={() => go((step + 1) as Step)}>
              {step === 0 ? t.review.toPlaces : t.review.toApprove}
            </button>
          ) : (
            <button
              type="button"
              className="button-primary"
              disabled={data.undecided > 0 || sheet.isFetching || approve.isPending}
              onClick={() => approve.mutate({ digest: data.digest, refused })}
            >
              {approve.isPending ? t.review.approving : t.review.approveAll}
            </button>
          )}
        </div>
      </div>
    </div>
  );
}

function Block(props: { title: string; help?: string; action?: ReactNode; children: ReactNode }) {
  return (
    <section aria-label={props.title} className="grid grid-cols-1 gap-2">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h3 className="font-semibold">{props.title}</h3>
        {props.action}
      </div>
      {props.help && <p className="max-w-prose text-sm text-muted">{props.help}</p>}
      {props.children}
    </section>
  );
}

// 1. What only moves

function Check(props: {
  sheet: Sheet;
  refused: Refused[];
  onRefused: (refused: Refused[]) => void;
}) {
  const t = useMessages();
  const language = useLanguage();
  const order = useDateOrder();
  const { sheet, refused } = props;
  const choose = useChoose();
  const refuse = (id: number) => choose.mutate({ row_ids: [id], refused: true });
  const move = (id: number, title: string, hint: string, amount: string) => (
    <li key={id} className="flex flex-wrap items-center gap-x-4 gap-y-1 py-2.5">
      <span className="min-w-0 flex-1 basis-52">
        <span className="block">{title}</span>
        <span className="block text-sm text-muted">{hint}</span>
      </span>
      <span className="amount font-medium">{formatAmount(amount)}</span>
      <button
        type="button"
        className="action"
        aria-label={`${t.review.notThis}: ${title}`}
        disabled={choose.isPending}
        onClick={() => refuse(id)}
      >
        {t.review.notThis}
      </button>
    </li>
  );
  return (
    <>
      <p className="max-w-prose text-sm text-muted">{t.review.checkHelp}</p>
      <Alert message={formMessage(choose.error, t)} />
      <Block title={t.review.transfers}>
        {sheet.transfers.length === 0 && (
          <p className="text-sm text-muted">{t.review.noTransfers}</p>
        )}
        <ul className="divide-y divide-line">
          {sheet.transfers.map((item) =>
            move(
              item.row_id,
              `${item.source} → ${item.destination}`,
              formatDate(item.date, order),
              item.amount,
            ),
          )}
        </ul>
      </Block>
      <Block title={t.review.payments}>
        {sheet.payments.length === 0 && <p className="text-sm text-muted">{t.review.noPayments}</p>}
        <ul className="divide-y divide-line">
          {sheet.payments.map((item) =>
            move(
              item.row_id,
              t.review.payment(item.card, monthLabel(monthOf(item.month), language)),
              `${item.account} · ${formatDate(item.date, order)}`,
              item.amount,
            ),
          )}
        </ul>
      </Block>
      {sheet.earlier.length > 0 && (
        <Block title={t.review.earlier} help={t.review.earlierHelp}>
          <ul className="divide-y divide-line">
            {sheet.earlier.map((item) => {
              const same = (other: Refused) =>
                other.card_id === item.card_id && other.month === item.month;
              const out = refused.some(same);
              const title = t.review.payment(
                item.card_name,
                monthLabel(monthOf(item.month), language),
              );
              return (
                <li
                  key={`${item.card_id}-${item.month}`}
                  className="flex flex-wrap items-center gap-x-4 gap-y-1 py-2.5"
                >
                  <span className="min-w-0 flex-1 basis-52">
                    <span className="block">{title}</span>
                    <span className="block text-sm text-muted">
                      {out
                        ? t.review.earlierOut
                        : t.review.earlierSums(formatAmount(item.bill), formatAmount(item.here))}
                    </span>
                  </span>
                  <span className={`amount font-medium ${out ? "text-muted line-through" : ""}`}>
                    {formatAmount(item.missing)}
                  </span>
                  <button
                    type="button"
                    className="action"
                    aria-label={`${out ? t.review.record : t.review.leaveOut}: ${title}`}
                    onClick={() =>
                      props.onRefused(
                        out
                          ? refused.filter((other) => !same(other))
                          : [...refused, { card_id: item.card_id, month: item.month }],
                      )
                    }
                  >
                    {out ? t.review.record : t.review.leaveOut}
                  </button>
                </li>
              );
            })}
          </ul>
        </Block>
      )}
    </>
  );
}

// 2. Places

const COLUMNS =
  "grid grid-cols-[1.5rem_minmax(0,1fr)_auto] items-center gap-x-3 gap-y-2 sm:grid-cols-[1.5rem_minmax(0,1fr)_4.5rem_8rem_15rem]";

function Places(props: { sheet: Sheet }) {
  const t = useMessages();
  const { data: categories } = useSuspenseQuery(categoriesQuery);
  const all = useChoose();
  const { lines, proposed } = props.sheet;
  const inside = (section: Line["section"]) => lines.filter((line) => line.section === section);
  const needs = inside("needs");
  const ready = inside("ready");
  const out = inside("out");
  const open = lines.filter((line) => line.rows.some(isOpen)).length;
  const unseen = ready.flatMap((line) => line.rows).filter((row) => !row.checked);
  const list = (found: Line[]) => (
    <>
      <div
        aria-hidden="true"
        className={`${COLUMNS} border-line border-b pb-1.5 text-muted text-xs max-sm:hidden`}
      >
        <span>{t.review.ok}</span>
        <span>{t.review.place}</span>
        <span className="text-right">{t.review.count}</span>
        <span className="text-right">{t.review.total}</span>
        <span>{t.entry.category}</span>
      </div>
      <ul className="divide-y divide-line border-line border-b">
        {found.map((line) => (
          <LineItem key={line.key} line={line} categories={categories} proposed={proposed} />
        ))}
      </ul>
    </>
  );
  return (
    <>
      <div className="grid gap-1">
        <p className="max-w-prose text-sm text-muted">{t.review.placesHelp}</p>
        <p role="status" className={open > 0 ? "font-medium" : "text-muted"}>
          {open > 0 ? t.review.open(open) : t.review.allChosen}
        </p>
      </div>
      {needs.length > 0 && <Block title={t.review.needs}>{list(needs)}</Block>}
      {ready.length > 0 && (
        <Block
          title={t.review.ready}
          action={
            <button
              type="button"
              className="action"
              disabled={all.isPending || unseen.length === 0}
              onClick={() => all.mutate({ row_ids: unseen.map((row) => row.id), checked: true })}
            >
              {t.review.okAll}
            </button>
          }
        >
          <Alert message={formMessage(all.error, t)} />
          {list(ready)}
        </Block>
      )}
      {out.length > 0 && (
        <details>
          <summary className="action w-fit">{t.review.out(out.length)}</summary>
          <div className="mt-3">{list(out)}</div>
        </details>
      )}
    </>
  );
}

type Proposed = Sheet["proposed"];

function LineItem(props: { line: Line; categories: Category[]; proposed: Proposed }) {
  const t = useMessages();
  const { line } = props;
  const [open, setOpen] = useState(false);
  const check = useChoose();
  const [pressed, setPressed] = useState<boolean | null>(null);
  const ids = line.rows.map((row) => row.id);
  const checked = line.rows.every((row) => row.checked);
  const waits = line.rows.some(isOpen);
  const hints = [
    line.refund && t.review.refund,
    line.installments > 1 && t.review.installments(line.installments),
  ].filter(Boolean);
  return (
    <li className="py-2.5">
      <div className={COLUMNS}>
        <input
          type="checkbox"
          className="size-4.5"
          aria-label={`${t.review.ok}: ${line.name}`}
          // The press shows at once; the answer of the server confirms it.
          checked={pressed ?? checked}
          // Nothing to agree with yet.
          disabled={waits}
          onChange={(event) => {
            const value = event.target.checked;
            setPressed(value);
            check.mutate({ row_ids: ids, checked: value }, { onSettled: () => setPressed(null) });
          }}
        />
        <button
          type="button"
          aria-expanded={open}
          className="flex min-w-0 cursor-pointer items-center gap-2 text-left"
          onClick={() => setOpen(!open)}
        >
          <span className="min-w-0">
            <span className="block truncate font-medium">{line.name}</span>
            <span className="block truncate text-sm text-muted">
              <span className="sm:hidden">{t.review.rows(line.rows.length)}</span>
              {hints.length > 0 && <span className="sm:hidden"> · </span>}
              {hints.join(" · ")}
            </span>
          </span>
          <span
            className={`shrink-0 text-muted transition-transform duration-150 ${open ? "rotate-180" : ""}`}
          >
            <ChevronDownIcon />
          </span>
        </button>
        <span className="text-right text-muted max-sm:hidden">{line.rows.length}</span>
        <Money amount={line.total} />
        <div className="min-w-0 max-sm:col-span-2 max-sm:col-start-2">
          <CategoryOf {...props} rows={line.rows} name={line.name} />
        </div>
      </div>
      <Alert message={formMessage(check.error, t)} />
      {open && <Rows {...props} />}
    </li>
  );
}

function Money(props: { amount: string }) {
  const income = !props.amount.startsWith("-");
  return (
    <span className={`amount text-right font-medium ${income ? "text-positive" : ""}`}>
      {income ? "+" : "−"}
      {formatAmount(props.amount.replace("-", ""))}
    </span>
  );
}

/** The rows of a line. One of them can have another category than the place. */
function Rows(props: { line: Line; categories: Category[]; proposed: Proposed }) {
  const t = useMessages();
  const order = useDateOrder();
  const { line } = props;
  const single = line.rows.length > 1 && line.installments === 1;
  return (
    <ul className="mt-2 ml-9 divide-y divide-line rounded-(--radius-control) bg-sheet px-3">
      {line.rows.map((row) => (
        <li key={row.id} className="grid gap-2 py-2.5 text-sm">
          <div className="flex flex-wrap items-center gap-x-4 gap-y-1">
            <span className="min-w-0 flex-1 basis-52">
              <span className="block break-words">{row.description}</span>
              <span className="block text-muted">
                {formatDate(row.date, order)} · {row.source}
              </span>
            </span>
            <Money amount={row.amount} />
          </div>
          <div className="flex flex-wrap items-center gap-3">
            {single && (
              <div className="w-60 max-w-full">
                <CategoryOf
                  {...props}
                  rows={[row]}
                  name={`${row.description}, ${formatDate(row.date, order)}`}
                />
              </div>
            )}
            <OpenWindow above w={`import:${row.import_id}`} className="action">
              {t.review.other}
            </OpenWindow>
          </div>
        </li>
      ))}
    </ul>
  );
}

/** The category of some rows. Choosing it is also the agreement of the owner. */
function CategoryOf(props: {
  line: Line;
  rows: LineRow[];
  name: string;
  categories: Category[];
  proposed: Proposed;
}) {
  const t = useMessages();
  const { rows, line } = props;
  const choose = useChoose();
  const [named, setNamed] = useState<string | null>(null);
  const ids = rows.map((row) => row.id);
  const choice = choiceOf(rows);
  const fits = props.categories.filter(
    (item) => item.transaction_type === null || item.transaction_type === line.kind,
  );
  const options: Choice[] = [
    ...props.proposed
      .filter((item) => item.kind === line.kind)
      .map((item) => ({
        value: `new:${item.key}`,
        label: t.review.isNew(item.parent ? `${item.parent} › ${item.name}` : item.name),
        group: t.review.groupNew,
      })),
    ...categoryChoices(fits, props.categories).map((item) => ({
      ...item,
      group: t.review.groupOwn,
    })),
    { value: "skip", label: t.review.skip, group: t.review.groupOut },
  ];

  function pick(value: string) {
    setNamed(null);
    if (value === "skip") choose.mutate({ row_ids: ids, skip: true });
    else if (value.startsWith("new:")) {
      choose.mutate({ row_ids: ids, new_category: value.slice(4) });
    } else choose.mutate({ row_ids: ids, category_id: Number(value) });
  }

  const origin = rows.every((row) => row.suggested_by === rows[0]?.suggested_by && !row.checked)
    ? rows[0]?.suggested_by
    : "";
  return (
    <div className="grid grid-cols-1 gap-1">
      <Select
        compact
        className="w-full"
        aria-label={`${t.entry.category}: ${props.name}`}
        value={choice}
        disabled={choose.isPending}
        placeholder={
          choice === "mixed"
            ? t.review.mixed
            : choice === "recorded"
              ? t.review.recorded
              : t.entry.chooseCategory
        }
        options={options}
        onChange={pick}
        fresh={{ label: t.categories.fresh, onChoose: setNamed }}
      />
      {origin && <span className="text-muted text-xs">{t.imports.suggestedBy[origin]}</span>}
      {named !== null && (
        <NewCategory
          key={named}
          name={named}
          kind={line.kind}
          parents={fits}
          all={props.categories}
          onCreated={(id) => pick(String(id))}
          onCancel={() => setNamed(null)}
        />
      )}
      <Alert message={formMessage(choose.error, t)} />
    </div>
  );
}

// 3. The result

function Outcome(props: { sheet: Sheet; working: boolean; onPlaces: () => void }) {
  const t = useMessages();
  const language = useLanguage();
  const { sheet } = props;
  if (props.working) {
    return (
      <p role="status" className="text-muted">
        {t.review.working}
      </p>
    );
  }
  const change = (before: string, after: string) => (
    <td className="amount py-2 pl-4 text-right">
      {before !== after && (
        <span className="block text-muted text-xs">{t.review.before(formatAmount(before))}</span>
      )}
      {formatAmount(after)}
    </td>
  );
  return (
    <>
      {sheet.undecided > 0 ? (
        <div
          role="alert"
          className="flex flex-wrap items-center justify-between gap-3 rounded-(--radius-control) bg-sheet p-4"
        >
          <p className="font-medium">{t.review.undecided(sheet.undecided)}</p>
          <button type="button" className="button-quiet" onClick={props.onPlaces}>
            {t.review.goBack}
          </button>
        </div>
      ) : (
        <p className="max-w-prose text-sm text-muted">{t.review.approveHelp}</p>
      )}
      <Block title={t.review.months}>
        <table className="w-full border-collapse">
          <thead>
            <tr className="border-line border-b text-muted text-sm">
              <th scope="col" className="py-1.5 text-left font-medium">
                {t.review.month}
              </th>
              <th scope="col" className="py-1.5 pl-4 text-right font-medium">
                {t.review.income}
              </th>
              <th scope="col" className="py-1.5 pl-4 text-right font-medium">
                {t.review.expenses}
              </th>
            </tr>
          </thead>
          <tbody>
            {sheet.months.map((item) => (
              <tr key={item.month} className="border-line border-b align-bottom">
                <th scope="row" className="py-2 text-left font-normal">
                  {monthLabel(monthOf(item.month), language)}
                </th>
                {change(item.income_before, item.income)}
                {change(item.expenses_before, item.expenses)}
              </tr>
            ))}
          </tbody>
        </table>
      </Block>
      {sheet.accounts.length > 0 && (
        <Block title={t.review.accounts}>
          <ul className="divide-y divide-line">
            {sheet.accounts.map((item) => (
              <li
                key={item.account_id}
                className="flex flex-wrap items-baseline justify-between gap-x-4 py-2"
              >
                <span>
                  <span className="block">{item.name}</span>
                  <span
                    className={`block text-sm ${Number(item.difference) === 0 ? "text-muted" : "text-negative"}`}
                  >
                    {Number(item.difference) === 0
                      ? t.review.sameBalance
                      : t.review.otherBalance(
                          formatAmount(item.bank_balance),
                          formatAmount(item.difference),
                        )}
                  </span>
                </span>
                <span className="amount font-medium">{formatAmount(item.balance)}</span>
              </li>
            ))}
          </ul>
        </Block>
      )}
      {sheet.new_categories.length > 0 && (
        <Block title={t.review.newCategories}>
          <ul className="flex flex-wrap gap-2">
            {sheet.new_categories.map((item) => (
              <li
                key={`${item.parent}/${item.name}`}
                className="rounded-full border border-line px-3 py-1 text-sm"
              >
                {item.parent ? `${item.parent} › ${item.name}` : item.name}
              </li>
            ))}
          </ul>
        </Block>
      )}
      {sheet.left_out > 0 && (
        <p className="text-sm text-muted">{t.review.leftOut(sheet.left_out)}</p>
      )}
    </>
  );
}

function Approved(props: { result: { approval: string; records: number }; onDone: () => void }) {
  const t = useMessages();
  const undo = useUndoApproval();
  return (
    <div className="grid grid-cols-1 gap-6">
      <div role="status" className="grid gap-1">
        <p className="font-medium text-lg">
          {undo.isSuccess ? t.review.undone : t.review.approved(props.result.records)}
        </p>
        <p className="max-w-prose text-sm text-muted">
          {undo.isSuccess ? t.review.undoneHelp : t.review.approvedHelp}
        </p>
      </div>
      <Alert message={formMessage(undo.error, t)} />
      <div className="flex flex-wrap items-center justify-between gap-3">
        {undo.isSuccess ? (
          <span />
        ) : (
          <ConfirmButton
            label={t.review.undo}
            confirm={t.review.undoConfirm}
            pending={undo.isPending}
            onConfirm={() => undo.mutate(props.result.approval)}
          />
        )}
        <button type="button" className="button-primary" onClick={props.onDone}>
          {t.imports.done}
        </button>
      </div>
    </div>
  );
}
