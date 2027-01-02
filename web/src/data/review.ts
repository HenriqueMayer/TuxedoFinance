import { queryOptions, useMutation, useQueryClient } from "@tanstack/react-query";
import { api, unwrap } from "../api/client";
import type { components } from "../api/schema";

type Schemas = components["schemas"];
export type Sheet = Schemas["BankSheetOut"];
export type Line = Schemas["LineOut"];
export type LineRow = Schemas["RowState"];
export type Refused = Schemas["RefusedIn"];

const KEY = "bank-review";

/** Every open review of the banks, as if it was approved now. The server records nothing. */
export const reviewQuery = (refused: Refused[]) =>
  queryOptions({
    queryKey: [KEY, refused],
    queryFn: () => unwrap(api.POST("/api/connections/review/preview", { body: { refused } })),
    // Each opening asks again: another window can have changed a row.
    gcTime: 0,
    refetchOnWindowFocus: false,
    // A refused difference keeps the sheet in view until the new result arrives.
    placeholderData: (previous: Sheet | undefined) => previous,
  });

/** The result is calculated again with the choices of now. */
export function useReviewAgain() {
  const queryClient = useQueryClient();
  return () => queryClient.invalidateQueries({ queryKey: [KEY] });
}

/** Save a choice for some rows. The sheet shows it at once, and keeps its lines in place. */
export function useChoose() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (body: Schemas["ChooseIn"]) =>
      unwrap(api.POST("/api/connections/review/choose", { body })),
    onSuccess: async (rows, body) => {
      if (body.refused) {
        await queryClient.invalidateQueries({ queryKey: [KEY] });
        return;
      }
      const now = new Map(rows.map((row) => [row.id, row]));
      queryClient.setQueriesData<Sheet>({ queryKey: [KEY] }, (sheet) =>
        sheet
          ? {
              ...sheet,
              lines: sheet.lines.map((line) => ({
                ...line,
                rows: line.rows.map((row) => now.get(row.id) ?? row),
              })),
            }
          : sheet,
      );
      queryClient.invalidateQueries({ queryKey: ["imports"] });
    },
  });
}

/** An approval or its undo changes every total. */
function useRecordsChanged() {
  const queryClient = useQueryClient();
  return () => queryClient.invalidateQueries({ predicate: (query) => query.queryKey[0] !== KEY });
}

export function useApprove() {
  const changed = useRecordsChanged();
  return useMutation({
    mutationFn: (body: Schemas["ApproveIn"]) =>
      unwrap(api.POST("/api/connections/review/approve", { body })),
    onSuccess: () => {
      changed();
    },
  });
}

export function useUndoApproval() {
  const changed = useRecordsChanged();
  return useMutation({
    mutationFn: (approval: string) =>
      unwrap(api.POST("/api/connections/review/undo", { body: { approval } })),
    onSuccess: () => {
      changed();
    },
  });
}

/** What the rows have in common: a category, one to create, out of the records, or nothing. */
export function choiceOf(rows: LineRow[]): string {
  // A later installment follows the first one.
  const deciding = rows.filter((row) => row.action !== "JOIN");
  const values = new Set((deciding.length > 0 ? deciding : rows).map(choiceOfRow));
  return values.size === 1 ? ([...values][0] ?? "") : "mixed";
}

function choiceOfRow(row: LineRow): string {
  if (row.new_category) return `new:${row.new_category}`;
  if (row.action === "CREATE" || row.action === "PLAN") return String(row.category_id);
  if (row.action === "SKIP") return "skip";
  return row.action ? "recorded" : "";
}

/** Whether a row still waits for a choice. */
export const isOpen = (row: LineRow) => !row.action && !row.new_category;
