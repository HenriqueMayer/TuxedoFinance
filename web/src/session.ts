import {
  type QueryClient,
  queryOptions,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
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

export function useSignIn() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (body: components["schemas"]["LoginIn"]) =>
      unwrap(api.POST("/api/session/login", { body })),
    onSuccess: (session) => {
      queryClient.setQueryData(sessionQuery.queryKey, session);
      tabs.postMessage("changed");
    },
  });
}

/** Sign the same user in again, above a window with text. The window stays as it is. */
export function useSignInAgain() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (body: components["schemas"]["LoginIn"]) =>
      unwrap(api.POST("/api/session/login", { body })),
    onSuccess: (session) => {
      queryClient.setQueryData(sessionQuery.queryKey, session);
      sessionEnded.set(false);
      tabs.postMessage("changed");
      return queryClient.invalidateQueries({
        predicate: (query) => query.queryKey[0] !== sessionQuery.queryKey[0],
      });
    },
  });
}

export function useSignUp() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (body: components["schemas"]["SignupIn"]) =>
      unwrap(api.POST("/api/session/signup", { body })),
    onSuccess: (session) => {
      queryClient.setQueryData(sessionQuery.queryKey, session);
      tabs.postMessage("changed");
    },
  });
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
