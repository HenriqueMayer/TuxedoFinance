import { keepPreviousData, queryOptions, useMutation, useQueryClient } from "@tanstack/react-query";
import { api, unwrap } from "../api/client";
import type { components } from "../api/schema";
import { refresh, useSave } from "./save";

type Schemas = components["schemas"];
export type MonthPlan = Schemas["MonthPlanOut"];
export type Budget = Schemas["Budget"];
export type Goal = Schemas["GoalOut"];
export type GoalSource = Schemas["GoalSource"];

// The keys start with "home": an entry or a Wallet change refreshes the plan too.
export const planQuery = queryOptions({
  queryKey: ["home", "plan", "month"],
  queryFn: () => unwrap(api.GET("/api/plan/month")),
});

export const goalsQuery = queryOptions({
  queryKey: ["home", "plan", "goals"],
  queryFn: () => unwrap(api.GET("/api/plan/goals")),
});

/** A plan change alters the Plan page and the Home blocks that read it. */
function usePlanChanged() {
  const queryClient = useQueryClient();
  return () => refresh(queryClient, ["home"]);
}

/** Set the limit of the month, or the budget of a category, from the current month on. */
export function useSetLimit() {
  const changed = usePlanChanged();
  return useSave({
    send: (headers, body: { amount: string | null; category_id?: number }) =>
      unwrap(api.PUT("/api/plan/limit", { headers, body })),
    onSuccess: changed,
  });
}

export function useCreateGoal() {
  const changed = usePlanChanged();
  return useSave({
    send: (headers, body: Schemas["GoalIn"]) =>
      unwrap(api.POST("/api/plan/goals", { headers, body })),
    onSuccess: changed,
  });
}

export function useChangeGoal(id: number, version: string) {
  const changed = usePlanChanged();
  return useSave({
    send: (headers, body: Schemas["GoalEdit"]) =>
      unwrap(
        api.PUT("/api/plan/goals/{goal_id}", { headers, params: { path: { goal_id: id } }, body }),
      ),
    version,
    onSuccess: changed,
  });
}

export function useDeleteGoal(id: number) {
  const changed = usePlanChanged();
  return useSave({
    send: (headers) =>
      unwrap(
        api.DELETE("/api/plan/goals/{goal_id}", { headers, params: { path: { goal_id: id } } }),
      ),
    onSuccess: changed,
  });
}

/** Reserve a part of a balance for the goal. Zero removes the reservation. */
export function useReserve(id: number) {
  const changed = usePlanChanged();
  return useSave({
    send: (headers, body: Schemas["ReservationIn"]) =>
      unwrap(
        api.PUT("/api/plan/goals/{goal_id}/reservations", {
          headers,
          params: { path: { goal_id: id } },
          body,
        }),
      ),
    onSuccess: changed,
  });
}

// The months ahead, the sheet and the calculators

export type Forecast = Schemas["ForecastOut"];
export type ForecastLine = Schemas["ForecastLine"];
export type Saving = Schemas["SavingOut"];
export type Sheet = Schemas["SheetOut"];
export type SheetChanges = Required<Schemas["SheetChanges"]>;
export type SheetMonths = 6 | 12;
export type Salary = Schemas["SalaryOut"];
export type Growth = Schemas["GrowthOut"];

export const forecastQuery = queryOptions({
  queryKey: ["home", "plan", "forecast"],
  queryFn: () => unwrap(api.GET("/api/plan/forecast")),
});

/** What one value of the months ahead is made of. */
export function forecastPartsQuery(row: string, month: string) {
  return queryOptions({
    queryKey: ["home", "plan", "forecast", "parts", row, month],
    queryFn: () =>
      unwrap(api.GET("/api/plan/forecast/parts", { params: { query: { row, month } } })),
  });
}

/** What the current month saves, and its rule. */
export const savingQuery = queryOptions({
  queryKey: ["home", "plan", "saving"],
  queryFn: () => unwrap(api.GET("/api/plan/saving")),
});

/** Save a part of the income, or an amount, from the current month on. Without both, the rule ends. */
export function useSetSaving() {
  const changed = usePlanChanged();
  return useSave({
    send: (headers, body: { percent: string | null; amount: string | null }) =>
      unwrap(api.PUT("/api/plan/saving", { headers, body })),
    onSuccess: changed,
  });
}

/** The sheet for a set of changes. The server calculates it; nothing is saved. */
export function sheetQuery(months: SheetMonths, changes: SheetChanges) {
  return queryOptions({
    queryKey: ["home", "plan", "sheet", months, changes],
    queryFn: () => unwrap(api.POST("/api/plan/sheet", { body: { months, changes } })),
    // A change keeps the table on screen until the new values arrive.
    placeholderData: keepPreviousData,
  });
}

export const savedSheetsQuery = queryOptions({
  queryKey: ["plan-sheets"],
  queryFn: () => unwrap(api.GET("/api/plan/sheets")),
});

export function savedSheetQuery(id: number) {
  return queryOptions({
    queryKey: ["plan-sheets", id],
    queryFn: () =>
      unwrap(api.GET("/api/plan/sheets/{sheet_id}", { params: { path: { sheet_id: id } } })),
  });
}

/** Save the changes of a sheet under a name: a new saved sheet, or the one with `id`. */
export function useSaveSheet(id?: number, version?: string) {
  const queryClient = useQueryClient();
  return useSave({
    send: (headers, body: Schemas["SavedSheetIn"]) =>
      unwrap(
        id === undefined
          ? api.POST("/api/plan/sheets", { headers, body })
          : api.PUT("/api/plan/sheets/{sheet_id}", {
              headers,
              params: { path: { sheet_id: id } },
              body,
            }),
      ),
    version,
    onSuccess: () => refresh(queryClient, ["plan-sheets"]),
  });
}

export function useDeleteSheet(id: number) {
  const queryClient = useQueryClient();
  return useSave({
    send: (headers) =>
      unwrap(
        api.DELETE("/api/plan/sheets/{sheet_id}", { headers, params: { path: { sheet_id: id } } }),
      ),
    onSuccess: () => refresh(queryClient, ["plan-sheets"]),
  });
}

export function useSalary() {
  return useMutation({
    mutationFn: (body: Schemas["SalaryIn"]) => unwrap(api.POST("/api/plan/tools/salary", { body })),
  });
}

export function useGrowth() {
  return useMutation({
    mutationFn: (body: Schemas["GrowthIn"]) => unwrap(api.POST("/api/plan/tools/growth", { body })),
  });
}
