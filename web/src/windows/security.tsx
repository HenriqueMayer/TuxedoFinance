import { useSuspenseQuery } from "@tanstack/react-query";
import { type FormEvent, useState } from "react";
import * as auth from "../api/auth";
import { useLanguage, useMessages } from "../i18n";
import { deviceName } from "../lib/device";
import { fieldMessages, formMessage } from "../lib/errors";
import { securityQuery, useEndSessions, useSecurityChange } from "../session";
import { Field } from "../ui/Field";
import { PasswordInput } from "../ui/PasswordInput";
import { Alert, values } from "./wallet";

/** The access of the owner: the password, the second factor, the open sessions, what happened. */
export function SecurityWindow() {
  return (
    <div className="grid grid-cols-1 gap-8">
      <Password />
      <SecondFactor />
      <Sessions />
      <Events />
    </div>
  );
}

export function Title(props: { children: string }) {
  return <h3 className="font-semibold">{props.children}</h3>;
}

function PasswordField(props: { label: string; name: string; isNew?: boolean; errors: string[] }) {
  return (
    <Field label={props.label} errors={props.errors}>
      {(control) => (
        <PasswordInput
          {...control}
          name={props.name}
          autoComplete={props.isNew ? "new-password" : "current-password"}
        />
      )}
    </Field>
  );
}

function Password() {
  const t = useMessages();
  const change = useSecurityChange(auth.changePassword);

  function submit(event: FormEvent<HTMLFormElement>) {
    const form = event.currentTarget;
    const { current = "", next = "" } = values(event);
    change.mutate(
      { current_password: current, new_password: next },
      { onSuccess: () => form.reset() },
    );
  }

  return (
    <section className="grid gap-3">
      <Title>{t.security.password}</Title>
      <form onSubmit={submit} className="grid gap-4" noValidate>
        <PasswordField
          label={t.security.current}
          name="current"
          errors={fieldMessages(change.error, "current_password")}
        />
        <PasswordField
          label={t.security.next}
          name="next"
          isNew
          errors={fieldMessages(change.error, "new_password")}
        />
        <Alert message={formMessage(change.error, t)} />
        {change.isSuccess && (
          <p role="status" className="text-sm text-positive">
            {t.security.passwordChanged}
          </p>
        )}
        <button type="submit" className="button-primary w-fit" disabled={change.isPending}>
          {t.security.changePassword}
        </button>
      </form>
    </section>
  );
}

type Setup = Awaited<ReturnType<typeof auth.startSecondFactor>>;

/** `onKept` runs when the owner has the recovery codes, at the end of the setup. */
export function SecondFactor(props: { onKept?: () => void }) {
  const t = useMessages();
  const { data } = useSuspenseQuery(securityQuery);
  const [setup, setSetup] = useState<Setup | null>(null);
  // The recovery codes are shown once: they stay here until the owner says that they are kept.
  const [codes, setCodes] = useState<string[] | null>(null);
  const [action, setAction] = useState<"codes" | "off" | null>(null);

  let content = null;
  if (codes) {
    const kept = props.onKept ?? (() => setCodes(null));
    content = <Codes codes={codes} onKept={kept} />;
  } else if (setup) {
    content = (
      <FinishSetup
        setup={setup}
        onDone={(created) => {
          setSetup(null);
          setAction(null);
          setCodes(created);
        }}
      />
    );
  } else if (!data.second_factor) {
    content = (
      <>
        <p className="text-sm text-muted">{t.security.factorHelp}</p>
        <WithPassword
          key="on"
          submit={t.security.turnOn}
          action={auth.startSecondFactor}
          onDone={setSetup}
        />
      </>
    );
  } else {
    content = (
      <>
        <p className="text-sm text-muted">
          {data.codes_left === null ? t.security.keyMissing : t.security.codesLeft(data.codes_left)}
        </p>
        <div className="flex flex-wrap gap-2">
          <button type="button" className="action" onClick={() => setAction("codes")}>
            {t.security.newCodes}
          </button>
          {!data.second_factor_required && (
            <button type="button" className="action" onClick={() => setAction("off")}>
              {t.security.turnOff}
            </button>
          )}
        </div>
        {action === "codes" && (
          <WithPassword
            key="codes"
            help={t.security.newCodesHelp}
            submit={t.security.newCodes}
            action={auth.newRecoveryCodes}
            onDone={(created) => {
              setAction(null);
              setCodes(created);
            }}
          />
        )}
        {action === "off" && (
          <WithPassword
            key="off"
            help={t.security.turnOffHelp}
            submit={t.security.confirmOff}
            action={auth.removeSecondFactor}
            onDone={() => setAction(null)}
          />
        )}
      </>
    );
  }

  return (
    <section className="grid grid-cols-1 gap-3">
      <Title>{data.second_factor ? t.security.factorOn : t.security.factor}</Title>
      {content}
    </section>
  );
}

/** An action that asks for the password again. */
export function WithPassword<Result>(props: {
  /** The action destroys something. */
  danger?: boolean;
  help?: string;
  submit: string;
  action: (password: string) => Promise<Result>;
  onDone: (result: Result) => void;
}) {
  const t = useMessages();
  const change = useSecurityChange(props.action);
  return (
    <form
      onSubmit={(event) => {
        change.mutate(values(event).password ?? "", { onSuccess: props.onDone });
      }}
      className="grid gap-4"
      noValidate
    >
      {props.help && <p className="text-sm text-muted">{props.help}</p>}
      <PasswordField
        label={t.security.current}
        name="password"
        errors={fieldMessages(change.error, "password")}
      />
      <Alert message={formMessage(change.error, t)} />
      <button
        type="submit"
        className={`${props.danger ? "button-danger" : "button-primary"} w-fit`}
        disabled={change.isPending}
      >
        {props.submit}
      </button>
    </form>
  );
}

function FinishSetup(props: { setup: Setup; onDone: (codes: string[]) => void }) {
  const t = useMessages();
  const finish = useSecurityChange(auth.finishSecondFactor);
  return (
    <form
      onSubmit={(event) =>
        finish.mutate(values(event).code?.trim() ?? "", { onSuccess: props.onDone })
      }
      className="grid grid-cols-1 gap-4"
      noValidate
    >
      <p className="text-sm text-muted">{t.security.scan}</p>
      {/* A camera needs dark squares on white, in both themes. */}
      <img
        src={`data:image/svg+xml,${encodeURIComponent(props.setup.svg)}`}
        alt={t.security.picture}
        className="size-48 rounded-(--radius-control) bg-white p-2"
      />
      <p className="text-sm text-muted">
        {t.security.typeInstead}{" "}
        <code className="font-medium break-all text-ink select-all">{props.setup.secret}</code>
      </p>
      <Field label={t.security.codeOfApp} errors={fieldMessages(finish.error, "code")}>
        {(control) => (
          <input
            {...control}
            name="code"
            inputMode="numeric"
            autoComplete="one-time-code"
            className="field w-40"
          />
        )}
      </Field>
      <Alert message={formMessage(finish.error, t)} />
      <button type="submit" className="button-primary w-fit" disabled={finish.isPending}>
        {t.security.finish}
      </button>
    </form>
  );
}

function Codes(props: { codes: string[]; onKept: () => void }) {
  const t = useMessages();
  return (
    <div className="grid gap-4">
      <p className="text-sm">{t.security.keepCodes}</p>
      <ul className="amount grid grid-cols-2 gap-x-6 gap-y-1 rounded-(--radius-control) bg-sheet p-4 select-all">
        {props.codes.map((code) => (
          <li key={code}>{code}</li>
        ))}
      </ul>
      <button type="button" className="button-primary w-fit" onClick={props.onKept}>
        {t.security.kept}
      </button>
    </div>
  );
}

/** Write an instant in the language of the owner, with the hour. */
export function useInstant() {
  const language = useLanguage();
  const format = new Intl.DateTimeFormat(language, { dateStyle: "short", timeStyle: "short" });
  return (iso: string) => format.format(new Date(iso));
}

function Sessions() {
  const t = useMessages();
  const instant = useInstant();
  const { data } = useSuspenseQuery(securityQuery);
  const end = useEndSessions();
  const others = data.sessions.filter((row) => !row.is_current);
  return (
    <section className="grid grid-cols-1 gap-3">
      <Title>{t.security.sessions}</Title>
      <ul className="divide-y divide-line border-y border-line">
        {data.sessions.map((row) => (
          <li key={row.id} className="flex items-center justify-between gap-4 py-3">
            <div className="min-w-0">
              <p className="truncate font-medium">
                {deviceName(row.user_agent) || t.security.unknownDevice}
                {row.is_current && ` · ${t.security.thisOne}`}
              </p>
              <p className="text-sm text-muted">
                {t.security.lastSeen(instant(row.last_seen_at), row.ip)}
              </p>
              <p className="text-sm text-muted">{t.security.endsAt(instant(row.ends_at))}</p>
            </div>
            {!row.is_current && (
              <button
                type="button"
                className="action shrink-0"
                disabled={end.isPending}
                onClick={() => end.mutate(row.id)}
              >
                {t.security.end}
              </button>
            )}
          </li>
        ))}
      </ul>
      <Alert message={formMessage(end.error, t)} />
      {others.length > 1 && (
        <button
          type="button"
          className="action w-fit"
          disabled={end.isPending}
          onClick={() => end.mutate(null)}
        >
          {t.security.endOthers}
        </button>
      )}
    </section>
  );
}

function Events() {
  const t = useMessages();
  const instant = useInstant();
  const { data } = useSuspenseQuery(securityQuery);
  if (data.events.length === 0) return null;
  return (
    <section className="grid grid-cols-1 gap-3">
      <Title>{t.security.events}</Title>
      <ul className="divide-y divide-line border-y border-line">
        {data.events.map((event) => (
          <li key={`${event.at}-${event.kind}`} className="py-2.5">
            <p className="font-medium">{t.security.kinds[event.kind]}</p>
            <p className="text-sm text-muted">
              {[
                instant(event.at),
                event.ip === null ? t.security.byCommand : deviceName(event.user_agent),
                event.ip,
              ]
                .filter(Boolean)
                .join(" · ")}
            </p>
          </li>
        ))}
      </ul>
    </section>
  );
}
