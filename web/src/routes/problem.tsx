import { type ErrorComponentProps, Link, useRouter } from "@tanstack/react-router";
import { ApiError } from "../api/client";
import { useMessages } from "../i18n";
import { AuthPage } from "./auth";

/** An address that is not a page of the application. */
export function UnknownPage() {
  const t = useMessages();
  return (
    <AuthPage title={t.problem.unknownTitle}>
      <p className="text-muted">{t.problem.unknown}</p>
      <Link to="/" className="button-primary justify-self-start">
        {t.problem.home}
      </Link>
    </AuthPage>
  );
}

/** The application could not start: most often, the server is off or out of reach. */
export function StartFailed(props: ErrorComponentProps) {
  const t = useMessages();
  const router = useRouter();
  const silent = props.error instanceof ApiError && props.error.status === 0;
  return (
    <AuthPage title={silent ? t.problem.offTitle : t.problem.failedTitle}>
      <p role="alert" className="text-muted">
        {silent ? t.problem.offHelp : t.problem.failed}
      </p>
      <button
        type="button"
        className="button-primary justify-self-start"
        onClick={() => router.invalidate()}
      >
        {t.common.retry}
      </button>
    </AuthPage>
  );
}
