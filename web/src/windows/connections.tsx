import { useQueryClient, useSuspenseQuery } from "@tanstack/react-query";
import { type FormEvent, useState } from "react";
import {
  type Connection,
  connectionsQuery,
  type LinkedAccount,
  removeConnection,
  useConnect,
  useLink,
  useReadBank,
  useReadBanks,
  useSeen,
} from "../data/connections";
import { instrumentsQuery } from "../data/ledger";
import { useMessages } from "../i18n";
import { formatDate, monthOf, todayIso } from "../lib/dates";
import { fieldMessages, formMessage } from "../lib/errors";
import { formatAmount } from "../lib/money";
import { useDateOrder } from "../session";
import { DateField } from "../ui/DateField";
import { Field } from "../ui/Field";
import { PlusIcon, RefreshIcon } from "../ui/icons";
import { Select } from "../ui/Select";
import { OpenWindow } from "./host";
import { Title, useInstant, WithPassword } from "./security";
import { Alert, values } from "./wallet";

/** Open Finance writes a consent without an end as a day of the year 9999. */
const NO_END = "2200";

/** The banks that a service reads: their state, their accounts, and a new one. */
export function ConnectionsWindow() {
  const t = useMessages();
  const { data } = useSuspenseQuery(connectionsQuery);
  const [adding, setAdding] = useState(false);
  return (
    <div className="grid grid-cols-1 gap-8">
      <p className="max-w-prose text-sm text-muted">{t.connections.help}</p>
      {data.connections.length > 0 && <RefreshBanks />}
      <Unlinked />
      <Changes />
      {data.connections.map((connection) => (
        <Bank key={connection.id} connection={connection} />
      ))}
      {data.services.length > 0 &&
        (adding || data.connections.length === 0 ? (
          <NewConnection onDone={() => setAdding(false)} />
        ) : (
          <button type="button" className="action w-fit" onClick={() => setAdding(true)}>
            {t.connections.add}
          </button>
        ))}
    </div>
  );
}

/** An account of a bank that is an account or a card here, so it is read. */
const isLinked = (account: LinkedAccount) => account.target !== null;
/** The banks that have something to read. */
export const linkedBanks = (banks: Connection[]) =>
  banks.filter((bank) => bank.accounts.some(isLinked));

/** One button that reads every linked bank, and how it went. */
export function RefreshBanks() {
  const t = useMessages();
  const { data } = useSuspenseQuery(connectionsQuery);
  const read = useReadBanks();
  const linked = linkedBanks(data.connections);
  const failed = linked.filter((bank) => read.data?.includes(bank.id)).map((bank) => bank.name);
  const quiet =
    data.changed.length === 0 &&
    linked.every((bank) => !bank.problem && bank.accounts.every((item) => !item.reviews.length));
  return (
    <div className="grid grid-cols-1 gap-2">
      <button
        type="button"
        className="button-quiet w-fit"
        disabled={linked.length === 0 || read.isPending}
        onClick={() => read.mutate(linked.map((bank) => bank.id))}
      >
        <RefreshIcon />
        {read.isPending ? t.connections.reading : t.connections.refresh}
      </button>
      {linked.length === 0 && <p className="text-sm text-muted">{t.connections.nothingToRead}</p>}
      <Alert
        message={
          formMessage(read.error, t) ??
          (failed.length > 0 ? t.connections.notReached(failed.join(", ")) : undefined)
        }
      />
      <p role="status" className="text-sm text-muted">
        {read.isSuccess && failed.length === 0 && quiet && t.connections.nothingNew}
      </p>
    </div>
  );
}

/** The accounts of the banks that are nothing here yet, and the way to create them. */
function Unlinked() {
  const t = useMessages();
  const { data } = useSuspenseQuery(connectionsQuery);
  const count = data.connections
    .flatMap((bank) => bank.accounts)
    .filter((a) => !isLinked(a)).length;
  if (count === 0) return null;
  return (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-2 text-sm">
      <span>{t.connections.unlinked(count)}</span>
      <OpenWindow w="setup" className="action">
        <PlusIcon />
        {t.setup.title}
      </OpenWindow>
    </div>
  );
}

/** Amounts that a bank changed after the review. The records stay as they were. */
function Changes() {
  const t = useMessages();
  const order = useDateOrder();
  const { data } = useSuspenseQuery(connectionsQuery);
  const seen = useSeen();
  if (data.changed.length === 0) return null;
  return (
    <section className="grid grid-cols-1 gap-3">
      <Title>{t.connections.changed}</Title>
      <p className="text-sm text-muted">{t.connections.changedHelp}</p>
      <ul className="divide-y divide-line border-y border-line">
        {data.changed.map((row) => (
          <li key={row.id} className="flex flex-wrap items-center justify-between gap-3 py-3">
            <div className="min-w-0">
              <p className="truncate font-medium">{row.description}</p>
              <p className="text-sm text-muted">
                {row.account_name} · {formatDate(row.date, order)}
              </p>
              <p className="amount text-sm">
                {t.connections.fromTo(formatAmount(row.amount), formatAmount(row.bank_amount))}
              </p>
            </div>
            <button
              type="button"
              className="action shrink-0"
              disabled={seen.isPending}
              aria-label={t.connections.seenOf(row.description)}
              onClick={() => seen.mutate(row.id)}
            >
              {t.connections.seen}
            </button>
          </li>
        ))}
      </ul>
      <Alert message={formMessage(seen.error, t)} />
    </section>
  );
}

function Bank(props: { connection: Connection }) {
  const t = useMessages();
  const order = useDateOrder();
  const instant = useInstant();
  const queryClient = useQueryClient();
  const { connection } = props;
  const read = useReadBank(connection.id);
  const [removing, setRemoving] = useState(false);
  const linked = connection.accounts.some(isLinked);
  return (
    <section aria-label={connection.name} className="grid grid-cols-1 gap-3">
      <Title>{connection.name}</Title>
      <div className="text-sm text-muted">
        <p>
          {connection.good_at
            ? t.connections.goodAt(instant(connection.good_at))
            : t.connections.neverRead}
        </p>
        {connection.consent_until && (
          <p>
            {connection.consent_until >= NO_END
              ? t.connections.noEnd
              : t.connections.consentUntil(formatDate(connection.consent_until, order))}
          </p>
        )}
      </div>
      <Alert message={connection.problem} />
      <ul className="divide-y divide-line border-y border-line">
        {connection.accounts.map((account) => (
          <Account key={account.id} account={account} />
        ))}
      </ul>
      {!linked && <p className="text-sm">{t.connections.noneLinked}</p>}
      <Alert message={formMessage(read.error, t)} />
      <div className="flex flex-wrap items-center gap-3">
        <button
          type="button"
          className="button-primary"
          disabled={!linked || read.isPending}
          onClick={() => read.mutate(undefined)}
        >
          {read.isPending ? t.connections.reading : t.connections.read}
        </button>
        <button type="button" className="action" onClick={() => setRemoving(!removing)}>
          {t.connections.remove}
        </button>
      </div>
      {removing && (
        <WithPassword
          danger
          help={t.connections.removeHelp}
          submit={t.connections.confirmRemove}
          action={(password) => removeConnection(connection.id, password)}
          onDone={(state) => queryClient.setQueryData(connectionsQuery.queryKey, state)}
        />
      )}
    </section>
  );
}

/** One account of the bank, and which account or card here it is. */
function Account(props: { account: LinkedAccount }) {
  const t = useMessages();
  const { account } = props;
  const { data: instruments } = useSuspenseQuery(instrumentsQuery);
  const link = useLink(account.id);
  const [open, setOpen] = useState(false);
  const [target, setTarget] = useState(account.target ?? "");
  const kind = account.kind === "ACCOUNT" ? "account" : "credit";
  const choices = instruments
    .filter((item) => item.kind === kind)
    .map((item) => ({ value: item.id, label: `${item.bank_name} · ${item.name}` }));
  const here = choices.find((item) => item.value === account.target);

  function submit(event: FormEvent<HTMLFormElement>) {
    const { since } = values(event);
    link.mutate(target ? { target, since: since || null } : { target: null }, {
      onSuccess: () => setOpen(false),
    });
  }

  return (
    <li className="grid grid-cols-1 gap-3 py-3">
      <div className="flex items-center justify-between gap-4">
        <div className="min-w-0">
          <p className="truncate font-medium">{account.name}</p>
          <p className="truncate text-sm text-muted">
            {here ? t.connections.linkedTo(here.label) : t.connections.notRead}
          </p>
          {account.pending > 0 && (
            <p className="text-sm text-muted">{t.connections.pending(account.pending)}</p>
          )}
        </div>
        <button
          type="button"
          className="action shrink-0"
          aria-label={t.connections.linkOf(account.name)}
          aria-expanded={open}
          onClick={() => setOpen(!open)}
        >
          {t.connections.link}
        </button>
      </div>
      {account.reviews.map((review) => (
        <OpenWindow key={review.id} w={`import:${review.id}`} className="action w-fit">
          {t.connections.review(review.rows)}
        </OpenWindow>
      ))}
      {open && !here && (
        <p className="flex flex-wrap items-center gap-x-3 gap-y-2 text-sm">
          {choices.length === 0 &&
            (kind === "account" ? t.connections.noAccountHere : t.connections.noCardHere)}
          <OpenWindow w={`setup:${account.id}`} className="action">
            <PlusIcon />
            {kind === "account" ? t.connections.createAccount : t.connections.createCard}
          </OpenWindow>
        </p>
      )}
      {open && choices.length > 0 && (
        <form onSubmit={submit} className="grid gap-4" noValidate>
          <Field label={t.connections.target} errors={fieldMessages(link.error, "target")}>
            {(control) => (
              <Select
                {...control}
                value={target}
                onChange={setTarget}
                empty={t.connections.notRead}
                options={choices}
              />
            )}
          </Field>
          {target && (
            <Field
              label={t.connections.since}
              help={t.connections.sinceHelp}
              errors={fieldMessages(link.error, "since")}
            >
              {(control) => (
                <DateField
                  {...control}
                  name="since"
                  defaultValue={account.since ?? `${monthOf(todayIso())}-01`}
                  max={todayIso()}
                />
              )}
            </Field>
          )}
          <Alert message={formMessage(link.error, t)} />
          <button type="submit" className="button-primary w-fit" disabled={link.isPending}>
            {t.common.save}
          </button>
        </form>
      )}
    </li>
  );
}

export function NewConnection(props: { onDone: () => void }) {
  const t = useMessages();
  const { data } = useSuspenseQuery(connectionsQuery);
  const connect = useConnect();
  const [chosen, setChosen] = useState(data.services[0]?.id ?? "");
  const service = data.services.find((item) => item.id === chosen);
  // Another bank of the same service has the same keys.
  const lender = data.connections.find((item) => item.service === chosen);
  const [newKeys, setNewKeys] = useState(false);
  const lent = lender !== undefined && !newKeys;
  if (!service) return null;
  const fields = service.fields.filter((field) => !(lent && field.shared));

  function submit(event: FormEvent<HTMLFormElement>) {
    const typed = values(event);
    connect.mutate(
      {
        password: typed.password ?? "",
        body: {
          service: chosen,
          values: Object.fromEntries(
            fields.map((field) => [field.name, typed[`value-${field.name}`] ?? ""]),
          ),
          keys_of: lent ? lender.id : null,
        },
      },
      { onSuccess: props.onDone },
    );
  }

  return (
    <section className="grid grid-cols-1 gap-3">
      <Title>{t.connections.add}</Title>
      <form onSubmit={submit} className="grid gap-4" noValidate>
        <Field label={t.connections.service} errors={fieldMessages(connect.error, "service")}>
          {(control) => (
            <Select
              {...control}
              value={chosen}
              onChange={setChosen}
              options={data.services.map((item) => ({ value: item.id, label: item.name }))}
            />
          )}
        </Field>
        {lender && (
          <label className="flex items-center gap-3">
            <input
              type="checkbox"
              className="size-4"
              checked={!newKeys}
              onChange={(event) => setNewKeys(!event.target.checked)}
            />
            <span>{t.connections.sameKeys(lender.name)}</span>
          </label>
        )}
        <Guide service={service.id} fields={fields} />
        {fields.map((field) => (
          <Field
            key={field.name}
            label={field.label}
            errors={fieldMessages(connect.error, field.name)}
          >
            {(control) => (
              <input
                {...control}
                name={`value-${field.name}`}
                type={field.hidden ? "password" : "text"}
                // Not the password of this application: the browser must not offer or keep it.
                autoComplete={field.hidden ? "new-password" : "off"}
                className="field"
              />
            )}
          </Field>
        ))}
        <p className="max-w-prose text-sm text-muted">{t.connections.keysHelp}</p>
        <Field label={t.security.current} errors={fieldMessages(connect.error, "password")}>
          {(control) => (
            <input
              {...control}
              name="password"
              type="password"
              autoComplete="current-password"
              className="field"
            />
          )}
        </Field>
        <Alert
          message={formMessage(connect.error, t) ?? fieldMessages(connect.error, "keys_of")[0]}
        />
        <button type="submit" className="button-primary w-fit" disabled={connect.isPending}>
          {connect.isPending ? t.connections.connecting : t.connections.connect}
        </button>
      </form>
    </section>
  );
}

/** What to copy from the service, and the field where each value goes. */
function Guide(props: { service: string; fields: { name: string; label: string }[] }) {
  const t = useMessages();
  const guide = t.connections.guides[props.service];
  if (!guide) return null;
  return (
    <details>
      <summary className="action w-fit">{t.connections.guide}</summary>
      <div className="mt-3 grid max-w-prose grid-cols-1 gap-4 text-sm">
        <ol className="grid list-decimal gap-1.5 pl-5">
          {guide.steps.map((step) => (
            <li key={step}>{step}</li>
          ))}
        </ol>
        {guide.link && (
          <a href={guide.link.url} target="_blank" rel="noreferrer" className="link w-fit">
            {guide.link.label}
          </a>
        )}
        <dl className="divide-y divide-line border-y border-line">
          {props.fields.map((field) => (
            <div key={field.name} className="py-2">
              <dt className="font-medium">{field.label}</dt>
              <dd className="text-muted">{guide.fields[field.name]}</dd>
            </div>
          ))}
          <div className="py-2">
            <dt className="font-medium">{t.security.current}</dt>
            <dd className="text-muted">{t.connections.guidePassword}</dd>
          </div>
        </dl>
      </div>
    </details>
  );
}
