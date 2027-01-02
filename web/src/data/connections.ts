import { queryOptions, useMutation, useQueryClient } from "@tanstack/react-query";
import { confirmPassword } from "../api/auth";
import { ApiError, api, unwrap } from "../api/client";
import type { components } from "../api/schema";
import { securityQuery } from "../session";
import { useWalletChanged } from "./wallet";

type Schemas = components["schemas"];
export type Connections = Schemas["ConnectionsOut"];
export type Connection = Schemas["ConnectionOut"];
export type LinkedAccount = Schemas["LinkedAccountOut"];
export type SetupItem = Schemas["SetupItemOut"];

export const connectionsQuery = queryOptions({
  queryKey: ["connections"],
  queryFn: () => unwrap(api.GET("/api/connections")),
});

/**
 * Each operation answers with every connection as it is now. None of them sends
 * a key of the action: the server would hold its database while the bank answers.
 */
function useChange<Input>(send: (input: Input) => Promise<Connections>) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: send,
    onSuccess: (state) => {
      queryClient.setQueryData(connectionsQuery.queryKey, state);
      // A read fills the review of the imports.
      queryClient.invalidateQueries({ queryKey: ["imports"] });
    },
  });
}

/**
 * Connect the given banks, one after the other, with one password. A bank that
 * is refused does not stop the next one: the result has the error of each place.
 */
export function useConnect() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (input: { password: string; banks: Schemas["ConnectIn"][] }) => {
      await confirmPassword(input.password);
      const failed = new Map<number, unknown>();
      for (const [place, body] of input.banks.entries()) {
        try {
          const state = await unwrap(api.POST("/api/connections", { body }));
          queryClient.setQueryData(connectionsQuery.queryKey, state);
        } catch (error) {
          // Without a session no bank can be connected.
          if (error instanceof ApiError && error.status === 401) throw error;
          failed.set(place, error);
        }
      }
      return failed;
    },
    onSettled: () => {
      queryClient.removeQueries({ queryKey: ["bank-setup"] });
      queryClient.invalidateQueries({ queryKey: securityQuery.queryKey });
    },
  });
}

export async function removeConnection(id: number, password: string): Promise<Connections> {
  await confirmPassword(password);
  return unwrap(
    api.DELETE("/api/connections/{connection_id}", { params: { path: { connection_id: id } } }),
  );
}

export function useReadBank(id: number) {
  return useChange(() =>
    unwrap(
      api.POST("/api/connections/{connection_id}/read", {
        params: { path: { connection_id: id } },
      }),
    ),
  );
}

/**
 * Read the given banks, one after the other: each answer shows at once. A bank
 * that fails at its service says so in its own state. The result has the banks
 * whose request failed: neither of them stops the next one.
 */
export function useReadBanks() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (ids: number[]) => {
      const failed: number[] = [];
      for (const id of ids) {
        try {
          const state = await unwrap(
            api.POST("/api/connections/{connection_id}/read", {
              params: { path: { connection_id: id } },
            }),
          );
          queryClient.setQueryData(connectionsQuery.queryKey, state);
        } catch (error) {
          // Without a session no bank can be read.
          if (error instanceof ApiError && error.status === 401) throw error;
          failed.push(id);
        }
      }
      // Another tab can have removed a bank.
      if (failed.length > 0) {
        queryClient.invalidateQueries({ queryKey: connectionsQuery.queryKey });
      }
      return failed;
    },
    // The reads before a request that failed have already filled the review.
    onSettled: () =>
      Promise.all([
        queryClient.invalidateQueries({ queryKey: ["imports"] }),
        // An invoice shows the total of the bank.
        queryClient.invalidateQueries({ queryKey: ["wallet"] }),
      ]),
  });
}

/** What the banks say about the accounts that are nothing here yet. It records nothing. */
export const setupQuery = (since: string) =>
  queryOptions({
    queryKey: ["bank-setup", since],
    queryFn: () => unwrap(api.POST("/api/connections/setup/preview", { body: { since } })),
    // It asks every bank: an answer serves while the owner fills the form.
    staleTime: 10 * 60_000,
    refetchOnWindowFocus: false,
  });

/** Create and link the accounts and cards that the owner checked. */
export function useSetup() {
  const queryClient = useQueryClient();
  const changed = useWalletChanged();
  return useMutation({
    mutationFn: (body: Schemas["SetupIn"]) => unwrap(api.POST("/api/connections/setup", { body })),
    onSuccess: async (state) => {
      queryClient.setQueryData(connectionsQuery.queryKey, state);
      // The open window keeps what it shows until the next one takes its place.
      queryClient.invalidateQueries({ queryKey: ["bank-setup"], refetchType: "none" });
      await changed();
    },
  });
}

export function useLink(id: number) {
  return useChange((body: Schemas["LinkIn"]) =>
    unwrap(
      api.PUT("/api/connections/accounts/{linked_id}", {
        params: { path: { linked_id: id } },
        body,
      }),
    ),
  );
}

export function useSeen() {
  return useChange((id: number) =>
    unwrap(
      api.POST("/api/connections/changes/{row_id}/seen", { params: { path: { row_id: id } } }),
    ),
  );
}
