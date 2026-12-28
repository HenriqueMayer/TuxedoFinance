import { keepPreviousData, queryOptions, useMutation, useQueryClient } from "@tanstack/react-query";
import { api, unwrap } from "../api/client";
import type { components } from "../api/schema";
import { refresh, useSave } from "./save";

export type Transaction = components["schemas"]["TransactionOut"];
export type TransactionInput = components["schemas"]["TransactionIn"];
export type Category = components["schemas"]["CategoryOut"];
export type CategoryInput = components["schemas"]["CategoryIn"];
export type Instrument = components["schemas"]["InstrumentOut"];
export type Schedule = components["schemas"]["ScheduleOut"];
export type ScheduleMonth = components["schemas"]["ScheduleMonth"];

export type TransactionFilters = {
  month?: string;
  q?: string;
  type?: string;
  page?: number;
};

export const categoriesQuery = queryOptions({
  queryKey: ["categories"],
  queryFn: () => unwrap(api.GET("/api/ledger/categories")),
  staleTime: 5 * 60_000,
});

export const instrumentsQuery = queryOptions({
  queryKey: ["instruments"],
  queryFn: () => unwrap(api.GET("/api/banking/instruments")),
  staleTime: 5 * 60_000,
});

export function transactionsQuery(filters: TransactionFilters) {
  return queryOptions({
    queryKey: ["transactions", "list", filters],
    queryFn: () => unwrap(api.GET("/api/ledger/transactions", { params: { query: filters } })),
    // A changed filter keeps the previous rows on screen until the new ones
    // arrive, so the page does not collapse and the scroll position holds.
    placeholderData: keepPreviousData,
  });
}

export function transactionQuery(id: number) {
  return queryOptions({
    queryKey: ["transactions", "one", id],
    queryFn: () =>
      unwrap(
        api.GET("/api/ledger/transactions/{transaction_id}", {
          params: { path: { transaction_id: id } },
        }),
      ),
  });
}

/** The category and instrument of the latest entry with this title. */
export function suggestion(title: string) {
  return unwrap(api.GET("/api/ledger/transactions/suggestion", { params: { query: { title } } }));
}

/**
 * Everything that a changed transaction can change. Balances, invoices and
 * Home blocks derive from transactions, so their queries are refreshed too.
 */
function useLedgerChanged() {
  const queryClient = useQueryClient();
  return () => refresh(queryClient, ["transactions", "wallet", "home"]);
}

export function useSaveTransaction(id?: number, version?: string) {
  const changed = useLedgerChanged();
  return useSave({
    send: (headers, body: TransactionInput) =>
      unwrap(
        id === undefined
          ? api.POST("/api/ledger/transactions", { headers, body })
          : api.PUT("/api/ledger/transactions/{transaction_id}", {
              headers,
              params: { path: { transaction_id: id } },
              body,
            }),
      ),
    version,
    onSuccess: changed,
  });
}

export function useDeleteTransaction(id: number) {
  const changed = useLedgerChanged();
  return useSave({
    send: (headers) =>
      unwrap(
        api.DELETE("/api/ledger/transactions/{transaction_id}", {
          headers,
          params: { path: { transaction_id: id } },
        }),
      ),
    onSuccess: changed,
  });
}

export function useCreateAccount() {
  const queryClient = useQueryClient();
  return useSave({
    send: (headers, body: components["schemas"]["AccountIn"]) =>
      unwrap(api.POST("/api/banking/accounts", { headers, body })),
    onSuccess: () =>
      Promise.all([
        queryClient.invalidateQueries({ queryKey: ["instruments"] }),
        queryClient.invalidateQueries({ queryKey: ["wallet"] }),
      ]),
  });
}

export function useSaveCategory(id?: number, version?: string) {
  const queryClient = useQueryClient();
  return useSave({
    send: (headers, body: CategoryInput) =>
      unwrap(
        id === undefined
          ? api.POST("/api/ledger/categories", { headers, body })
          : api.PUT("/api/ledger/categories/{category_id}", {
              headers,
              params: { path: { category_id: id } },
              body,
            }),
      ),
    version,
    onSuccess: () =>
      Promise.all([
        queryClient.invalidateQueries({ queryKey: ["categories"] }),
        // A renamed category changes the rows that show it.
        queryClient.invalidateQueries({ queryKey: ["transactions"] }),
      ]),
  });
}

export function useDeleteCategory() {
  const queryClient = useQueryClient();
  return useSave({
    send: (headers, id: number) =>
      unwrap(
        api.DELETE("/api/ledger/categories/{category_id}", {
          headers,
          params: { path: { category_id: id } },
        }),
      ),
    eachInput: true,
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["categories"] }),
  });
}

export function scheduleQuery(id: number) {
  return queryOptions({
    queryKey: ["transactions", "schedule", id],
    queryFn: () =>
      unwrap(
        api.GET("/api/ledger/transactions/{transaction_id}/schedule", {
          params: { path: { transaction_id: id } },
        }),
      ),
  });
}

/** Confirm, skip or restore one month of a repeating entry. */
export function useMonthAction(id: number) {
  const changed = useLedgerChanged();
  return useSave({
    send: (headers, input: { month: string; action: "confirm" | "skip" | "restore" }) =>
      unwrap(
        api.POST("/api/ledger/transactions/{transaction_id}/schedule/{month}/{action}", {
          headers,
          params: { path: { transaction_id: id, month: input.month, action: input.action } },
        }),
      ),
    eachInput: true,
    onSuccess: changed,
  });
}

export function useChangeAmountFrom(id: number) {
  const changed = useLedgerChanged();
  return useSave({
    send: (headers, body: components["schemas"]["AmountChangeIn"]) =>
      unwrap(
        api.POST("/api/ledger/transactions/{transaction_id}/schedule-amounts", {
          headers,
          params: { path: { transaction_id: id } },
          body,
        }),
      ),
    onSuccess: changed,
  });
}

export function useRemoveAmountChange(id: number) {
  const changed = useLedgerChanged();
  return useSave({
    send: (headers, month: string) =>
      unwrap(
        api.DELETE("/api/ledger/transactions/{transaction_id}/schedule-amounts/{month}", {
          headers,
          params: { path: { transaction_id: id, month } },
        }),
      ),
    eachInput: true,
    onSuccess: changed,
  });
}

/** Read the CSV file of the categories and give it to the browser as a download. */
export function useExportCategories() {
  return useMutation({
    mutationFn: async () => {
      const text = (await unwrap(
        api.GET("/api/ledger/categories/export", { parseAs: "text" }),
      )) as unknown as string;
      const url = URL.createObjectURL(new Blob([text], { type: "text/csv;charset=utf-8" }));
      const link = document.createElement("a");
      link.href = url;
      link.download = "tuxedo-categories.csv";
      link.click();
      URL.revokeObjectURL(url);
    },
  });
}

/** Create the categories of a CSV file. A name that already exists is kept as it is. */
export function useImportCategories() {
  const queryClient = useQueryClient();
  return useSave({
    send: async (headers, file: File) =>
      unwrap(
        api.POST("/api/ledger/categories/import", {
          headers,
          body: { content: await file.text() },
        }),
      ),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["categories"] }),
  });
}
