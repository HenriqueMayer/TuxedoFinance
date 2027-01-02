import { Link, useNavigate } from "@tanstack/react-router";
import { type FormEvent, type ReactNode, useId } from "react";
import { useMessages } from "../i18n";
import type { Messages } from "../i18n/en";
import { fieldMessages, formMessage } from "../lib/errors";
import { type Session, useSendCode, useSignIn, useSignUp } from "../session";
import { Mark } from "../ui/icons";
import { PasswordInput } from "../ui/PasswordInput";

function Field(props: {
  label: string;
  name: string;
  type?: string;
  autoComplete: string;
  errors?: string[];
  optional?: boolean;
  focused?: boolean;
}) {
  const id = useId();
  const errors = props.errors ?? [];
  const control = {
    id,
    name: props.name,
    autoComplete: props.autoComplete,
    required: !props.optional,
    "aria-invalid": errors.length > 0,
    "aria-describedby": errors.length > 0 ? `${id}-error` : undefined,
  };
  return (
    <div className="grid gap-1">
      <label htmlFor={id} className="text-sm font-medium">
        {props.label}
      </label>
      {props.type === "password" ? (
        <PasswordInput {...control} />
      ) : (
        <input
          {...control}
          type={props.type ?? "text"}
          // biome-ignore lint/a11y/noAutofocus: the page shows this one field, and the owner is typing.
          autoFocus={props.focused}
          className="field"
        />
      )}
      {errors.length > 0 && (
        <p id={`${id}-error`} className="text-sm text-negative">
          {errors.join(" ")}
        </p>
      )}
    </div>
  );
}

/** The pages outside the shell share one frame: a single sheet on the jacket. */
export function AuthPage(props: { title: string; children: ReactNode }) {
  const t = useMessages();
  return (
    <main className="grid min-h-dvh place-items-center bg-jacket p-4">
      <div className="grid w-full max-w-sm gap-6 rounded-(--radius-sheet) bg-sheet p-8 text-ink">
        <p className="flex items-center gap-2.5 text-sm font-semibold">
          <Mark />
          {t.app.name}
        </p>
        <h1 className="text-2xl font-semibold tracking-tight">{props.title}</h1>
        {props.children}
      </div>
    </main>
  );
}

function values(event: FormEvent<HTMLFormElement>) {
  event.preventDefault();
  return Object.fromEntries(new FormData(event.currentTarget)) as Record<string, string>;
}

/** The second step of a sign-in, on the page and above a window. */
export function CodeForm(props: { onDone: () => unknown }) {
  const t = useMessages();
  const send = useSendCode();

  function submit(event: FormEvent<HTMLFormElement>) {
    send.mutate(values(event).code?.trim() ?? "", { onSuccess: props.onDone });
  }

  const message = fieldMessages(send.error, "code")[0] ?? formMessage(send.error, t);
  return (
    <form onSubmit={submit} className="grid gap-4" noValidate>
      <p className="text-sm text-muted">{t.login.codeHelp}</p>
      <Field label={t.login.code} name="code" autoComplete="one-time-code" focused />
      {message && (
        <p role="alert" className="text-sm text-negative">
          {message}
        </p>
      )}
      <button type="submit" className="button-primary" disabled={send.isPending}>
        {t.login.submit}
      </button>
    </form>
  );
}

/** What went wrong in the first step. It names no field: it must not say which one is wrong. */
export function signInMessage(error: unknown, t: Messages): string | undefined {
  return fieldMessages(error, "password")[0] ?? formMessage(error, t);
}

export function LoginPage(props: { redirect?: string; session: Session }) {
  const t = useMessages();
  const navigate = useNavigate();
  const signIn = useSignIn();
  const enter = () => navigate({ to: props.redirect ?? "/", replace: true });

  function submit(event: FormEvent<HTMLFormElement>) {
    const { username = "", password = "" } = values(event);
    signIn.mutate(
      { username, password },
      { onSuccess: (step) => (step === "in" ? enter() : undefined) },
    );
  }

  if (signIn.data === "code") {
    return (
      <AuthPage title={t.login.title}>
        <CodeForm onDone={enter} />
      </AuthPage>
    );
  }

  const message = signInMessage(signIn.error, t);
  return (
    <AuthPage title={t.login.title}>
      <form onSubmit={submit} className="grid gap-4" noValidate>
        <Field label={t.login.username} name="username" autoComplete="username" />
        <Field
          label={t.login.password}
          name="password"
          type="password"
          autoComplete="current-password"
        />
        {message && (
          <p role="alert" className="text-sm text-negative">
            {message}
          </p>
        )}
        <button type="submit" className="button-primary" disabled={signIn.isPending}>
          {t.login.submit}
        </button>
      </form>
      {props.session.allow_signups && (
        <p className="text-sm text-muted">
          {t.login.noAccount}{" "}
          <Link to="/signup" className="link">
            {t.login.signUp}
          </Link>
        </p>
      )}
    </AuthPage>
  );
}

export function SignupPage(props: { session: Session }) {
  const t = useMessages();
  const navigate = useNavigate();
  const signUp = useSignUp();

  function submit(event: FormEvent<HTMLFormElement>) {
    const { username = "", email = "", password = "" } = values(event);
    signUp.mutate(
      { username, email, password },
      { onSuccess: () => navigate({ to: "/", replace: true }) },
    );
  }

  const message = formMessage(signUp.error, t);
  return (
    <AuthPage title={t.signup.title}>
      {props.session.allow_signups ? (
        <form onSubmit={submit} className="grid gap-4" noValidate>
          <Field
            label={t.login.username}
            name="username"
            autoComplete="username"
            errors={fieldMessages(signUp.error, "username")}
          />
          <Field
            label={t.signup.email}
            name="email"
            type="email"
            optional
            autoComplete="email"
            errors={fieldMessages(signUp.error, "email")}
          />
          <Field
            label={t.login.password}
            name="password"
            type="password"
            autoComplete="new-password"
            errors={fieldMessages(signUp.error, "password")}
          />
          {message && (
            <p role="alert" className="text-sm text-negative">
              {message}
            </p>
          )}
          <button type="submit" className="button-primary" disabled={signUp.isPending}>
            {t.signup.submit}
          </button>
        </form>
      ) : (
        <p className="text-muted">{t.signup.closed}</p>
      )}
      <p className="text-sm text-muted">
        {t.signup.haveAccount}{" "}
        <Link to="/login" className="link">
          {t.login.submit}
        </Link>
      </p>
    </AuthPage>
  );
}
