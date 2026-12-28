import {
  type QueryClient,
  queryOptions,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import * as auth from "./api/auth";
import { ApiError, api, unwrap } from "./api/client";
import type { components } from "./api/schema";
import { createValue } from "./lib/store";
import { hasUnsaved, releaseAll } from "./lib/unsaved";

export type Session = components["schemas"]["SessionOut"];

/** Tells the other tabs that the session changed. */
const tabs = new BroadcastChannel("tuxedo-session");

/** True while the session is over and a window holds text that was not saved. */
export const sessionEnded = createValue(false);

function startAgain() {
  releaseAll(); // The browser must not ask, and offer to keep the records of a user who left.
  window.location.reload();
}

/**
 * Follow the session of the other tabs. A tab starts again, so it does not
 * keep the records of a user who left. The same user who signed in again
 * keeps the tab, with what is typed in it.
 */
export function followSession(queryClient: QueryClient) {
  tabs.onmessage = async () => {
    const known = queryClient.getQueryData(sessionQuery.queryKey)?.user?.username;
    const now = await unwrap(api.GET("/api/session")).catch(() => null);
    if (!known || now?.user?.username !== known) return startAgain();
    queryClient.setQueryData(sessionQuery.queryKey, now);
    sessionEnded.set(false);
  };
}

/**
 * The server says that the session ended. The page starts again and asks for
 * a sign-in; with text in a window, it asks above that window.
 */
export function onRequestError(error: Error) {
  if (!(error instanceof ApiError && error.status === 401)) return;
  if (hasUnsaved()) sessionEnded.set(true);
  else startAgain();
}

/** The session of the browser. Reading it also sets the CSRF cookie. */
export const sessionQuery = queryOptions({
  queryKey: ["session"],
  queryFn: () => unwrap(api.GET("/api/session")),
  staleTime: Number.POSITIVE_INFINITY, // Changes only through the mutations below.
});

/** Read the session after a sign-in, and tell the other tabs. */
async function entered(queryClient: QueryClient) {
  const session = await unwrap(api.GET("/api/session"));
  queryClient.setQueryData(sessionQuery.queryKey, session);
  sessionEnded.set(false);
  tabs.postMessage("changed");
}

/** Sign in with the password. The result says if a code of the second factor is still missing. */
export function useSignIn() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (body: { username: string; password: string }) => {
      const step = await auth.signIn(body);
      if (step === "in") await entered(queryClient);
      return step;
    },
  });
}

/** The second step of a sign-in: a code of the application, or a recovery code. */
export function useSendCode() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (code: string) => {
      await auth.sendCode(code);
      await entered(queryClient);
    },
  });
}

/** The end of a required setup: read the session again, which now opens every page. */
export function useSetupDone() {
  const queryClient = useQueryClient();
  return useMutation({ mutationFn: () => entered(queryClient) });
}

/** After a sign-in above a window with text: read again what the page shows. */
export function useReadAgain() {
  const queryClient = useQueryClient();
  return () =>
    queryClient.invalidateQueries({
      predicate: (query) => query.queryKey[0] !== sessionQuery.queryKey[0],
    });
}

export function useSignUp() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (body: { username: string; email: string; password: string }) => {
      await auth.signUp(body);
      await entered(queryClient);
    },
  });
}

/** The second factor, the open sessions and the latest events of the access. */
export const securityQuery = queryOptions({
  queryKey: ["session", "security"],
  queryFn: () => unwrap(api.GET("/api/session/security")),
});

/** A change of the access. The window reads the state again after it. */
export function useSecurityChange<Input, Result>(change: (input: Input) => Promise<Result>) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: change,
    onSuccess: () => queryClient.invalidateQueries({ queryKey: securityQuery.queryKey }),
  });
}

/** The backups of the installation. Only its first user reads them. */
export const backupsQuery = queryOptions({
  queryKey: ["backups"],
  queryFn: () => unwrap(api.GET("/api/backups")),
});

/** Create the code that opens the backups. The answer is the only time that it is shown. */
export async function createBackupCode(password: string): Promise<string> {
  await auth.confirmPassword(password);
  return (await unwrap(api.POST("/api/backups/code"))).code;
}

export function useRunBackup() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: () => unwrap(api.POST("/api/backups/run")),
    onSuccess: (state) => queryClient.setQueryData(backupsQuery.queryKey, state),
  });
}

/** Delete the user with every record, after the password. */
export async function deleteUser(password: string): Promise<void> {
  await auth.confirmPassword(password);
  await unwrap(api.POST("/api/session/delete-user"));
}

/** After the deletion: the other tabs and this one start again, with nothing in memory. */
export function leave() {
  tabs.postMessage("changed");
  releaseAll();
  window.location.assign(import.meta.env.BASE_URL);
}

/** End one other session, or every other one. */
export function useEndSessions() {
  return useSecurityChange((id: number | null) =>
    unwrap(api.POST("/api/session/security/end-sessions", { body: { session_id: id } })),
  );
}

export function useSignOut() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: () => unwrap(api.POST("/api/session/logout")),
    // Another user must never see cached data of this one.
    onSuccess: () => {
      queryClient.clear();
      tabs.postMessage("changed");
    },
  });
}

/** The owner's date order. "DMY" until the session is known. */
export function useDateOrder(): "DMY" | "MDY" {
  return useQuery(sessionQuery).data?.preferences?.date_format ?? "DMY";
}

/**
 * Save preferences. The choice shows at once and is restored if the server
 * refuses it, so a control answers the press that changed it.
 */
export function useSavePreferences() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (body: components["schemas"]["PreferencesIn"]) =>
      unwrap(api.PATCH("/api/session/preferences", { body })),
    onMutate: (body) => {
      const before = queryClient.getQueryData(sessionQuery.queryKey);
      const changes = Object.fromEntries(Object.entries(body).filter(([, value]) => value != null));
      queryClient.setQueryData(sessionQuery.queryKey, (session) =>
        session?.preferences
          ? { ...session, preferences: { ...session.preferences, ...changes } }
          : session,
      );
      return { before };
    },
    onError: (_error, _body, context) =>
      queryClient.setQueryData(sessionQuery.queryKey, context?.before),
    onSuccess: (preferences) =>
      queryClient.setQueryData(sessionQuery.queryKey, (session) =>
        session ? { ...session, preferences } : session,
      ),
  });
}
