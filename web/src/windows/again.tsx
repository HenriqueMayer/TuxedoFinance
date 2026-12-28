import { useQuery } from "@tanstack/react-query";
import type { FormEvent } from "react";
import { useMessages } from "../i18n";
import { CodeForm, signInMessage } from "../routes/auth";
import { sessionEnded, sessionQuery, useReadAgain, useSignIn } from "../session";
import { Field } from "../ui/Field";
import { autofocus, Window } from "../ui/Window";

/**
 * The session ended while a form had text. The owner signs in above the
 * form, which stays as it is, and saves again. Another user cannot sign in
 * here: the page behind shows the records of this one.
 */
export function SignInAgain() {
  const t = useMessages();
  const ended = sessionEnded.use();
  const username = useQuery(sessionQuery).data?.user?.username;
  const signIn = useSignIn();
  const readAgain = useReadAgain();
  if (!ended || !username) return null;

  function finish() {
    signIn.reset(); // The next time starts with the password.
    readAgain();
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const password = String(new FormData(event.currentTarget).get("password") ?? "");
    signIn.mutate(
      { username: username ?? "", password },
      { onSuccess: (step) => (step === "in" ? finish() : undefined) },
    );
  }

  if (signIn.data === "code") {
    return (
      <Window title={t.ended.title} origin={null} onClose={() => sessionEnded.set(false)}>
        <CodeForm onDone={finish} />
      </Window>
    );
  }

  const message = signInMessage(signIn.error, t);
  return (
    <Window title={t.ended.title} origin={null} onClose={() => sessionEnded.set(false)}>
      <form onSubmit={submit} className="grid gap-5" noValidate>
        <p className="text-sm text-muted">{t.ended.help}</p>
        <input type="hidden" name="username" autoComplete="username" value={username} />
        <Field label={t.ended.password(username)}>
          {(control) => (
            <input
              {...control}
              {...autofocus}
              name="password"
              type="password"
              autoComplete="current-password"
              className="field"
            />
          )}
        </Field>
        {message && (
          <p role="alert" className="text-sm text-negative">
            {message}
          </p>
        )}
        <button
          type="submit"
          className="button-primary justify-self-end"
          disabled={signIn.isPending}
        >
          {t.login.submit}
        </button>
      </form>
    </Window>
  );
}
