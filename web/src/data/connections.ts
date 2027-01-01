import { queryOptions, useMutation, useQueryClient } from "@tanstack/react-query";
import { confirmPassword } from "../api/auth";
import { api, unwrap } from "../api/client";
import type { components } from "../api/schema";
import { securityQuery } from "../session";

type Schemas = components["schemas"];
export type Connections = Schemas["ConnectionsOut"];
export type Connection = Schemas["ConnectionOut"];
export type LinkedAccount = Schemas["LinkedAccountOut"];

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

export function useConnect() {
  const queryClient = useQueryClient();
  return useChange(async (input: { password: string; body: Schemas["ConnectIn"] }) => {
    await confirmPassword(input.password);
    const state = await unwrap(api.POST("/api/connections", { body: input.body }));
    queryClient.invalidateQueries({ queryKey: securityQuery.queryKey });
    return state;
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
 * Read the given banks, one after the other: each answer shows at once, and a
 * bank that fails says so in its own state and does not stop the next one.
 */
export function useReadBanks() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (ids: number[]) => {
      for (const id of ids) {
        const state = await unwrap(
          api.POST("/api/connections/{connection_id}/read", {
            params: { path: { connection_id: id } },
          }),
        );
        queryClient.setQueryData(connectionsQuery.queryKey, state);
      }
    },
    // The reads before a request that failed have already filled the review.
    onSettled: () =>
      Promise.all([
        queryClient.invalidateQueries({ queryKey: ["imports"] }),
        // An invoice shows the total of the bank.
        queryClient.invalidateQueries({ queryKey: ["wallet"] }),
      ]),
    // Another tab can have removed the bank.
    onError: () => queryClient.invalidateQueries({ queryKey: connectionsQuery.queryKey }),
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
