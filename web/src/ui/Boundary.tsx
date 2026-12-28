import { QueryErrorResetBoundary } from "@tanstack/react-query";
import { Component, type ReactNode, Suspense } from "react";
import { useMessages } from "../i18n";
import { isGone, readMessage } from "../lib/errors";

/** A read that failed: what happened, and a retry when it can help. */
export function LoadFailed(props: { error: unknown; retry: () => void; className?: string }) {
  const t = useMessages();
  return (
    <div role="alert" className={`grid justify-items-start gap-3 ${props.className ?? ""}`}>
      <p>{readMessage(props.error, t)}</p>
      {!isGone(props.error) && (
        <button type="button" className="button-quiet" onClick={props.retry}>
          {t.common.retry}
        </button>
      )}
    </div>
  );
}

class Catch extends Component<
  {
    fallback: (error: unknown, retry: () => void) => ReactNode;
    onReset: () => void;
    children: ReactNode;
  },
  { failed: boolean; error: unknown }
> {
  state = { failed: false, error: null };

  static getDerivedStateFromError(error: unknown) {
    return { failed: true, error };
  }

  render() {
    if (!this.state.failed) return this.props.children;
    return this.props.fallback(this.state.error, () => {
      this.props.onReset();
      this.setState({ failed: false, error: null });
    });
  }
}

/**
 * Shows a loading line while its content waits for data, and a retry action
 * when the data fails. A failure stays inside this boundary: the rest of the
 * page keeps working.
 */
export function Boundary(props: { children: ReactNode }) {
  const t = useMessages();
  return (
    <QueryErrorResetBoundary>
      {({ reset }) => (
        <Catch
          onReset={reset}
          fallback={(error, retry) => <LoadFailed error={error} retry={retry} />}
        >
          <Suspense fallback={<p className="text-muted">{t.common.loading}</p>}>
            {props.children}
          </Suspense>
        </Catch>
      )}
    </QueryErrorResetBoundary>
  );
}
