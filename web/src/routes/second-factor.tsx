import { useNavigate } from "@tanstack/react-router";
import { useMessages } from "../i18n";
import { formMessage } from "../lib/errors";
import { useSetupDone, useSignOut } from "../session";
import { SecondFactor } from "../windows/security";
import { Alert } from "../windows/wallet";
import { AuthPage } from "./auth";

/** Where the installation requires a second factor, a user without one comes here first. */
export function SecondFactorPage(props: { redirect?: string }) {
  const t = useMessages();
  const navigate = useNavigate();
  const done = useSetupDone();
  const signOut = useSignOut();
  return (
    <AuthPage title={t.security.requiredTitle}>
      <p className="text-sm">{t.security.required}</p>
      <SecondFactor
        onKept={() =>
          done.mutate(undefined, {
            onSuccess: () => navigate({ to: props.redirect ?? "/", replace: true }),
          })
        }
      />
      <Alert message={formMessage(done.error ?? signOut.error, t)} />
      <button
        type="button"
        className="action w-fit"
        disabled={signOut.isPending}
        onClick={() =>
          signOut.mutate(undefined, { onSuccess: () => navigate({ to: "/login", replace: true }) })
        }
      >
        {t.nav.signOut}
      </button>
    </AuthPage>
  );
}
