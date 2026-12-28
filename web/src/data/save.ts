import { type QueryClient, useMutation, useQueryClient } from "@tanstack/react-query";
import { useRef } from "react";
import { ApiError } from "../api/client";

/** What a request that writes tells the server: see "One action, one record" in the API page. */
export type SaveHeaders = { "Idempotency-Key": string; "If-Match"?: string };

/** A random key. `crypto.randomUUID` does not exist on a plain HTTP address of a home network. */
function newKey(): string {
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  return Array.from(bytes, (byte) => byte.toString(16).padStart(2, "0")).join("");
}

/**
 * A mutation that makes one record for one action.
 *
 * The key belongs to the form: it stays the same until a save works, so a
 * second press, or a save after an answer that was lost, does not repeat the
 * record. `version` is the version of the record that the form shows. The
 * form keeps the values that it opened with, so it keeps that version too,
 * also when the record is read again while the form is open.
 *
 * `eachInput` is for a button in the rows of a list: each input is an action
 * of its own, with its own key.
 */
export function useSave<Input = void, Result = unknown>(options: {
  send: (headers: SaveHeaders, input: Input) => Promise<Result>;
  onSuccess: () => unknown;
  version?: string;
  eachInput?: boolean;
}) {
  const queryClient = useQueryClient();
  const keys = useRef(new Map<string, string>());
  const opened = useRef(options.version);
  return useMutation({
    mutationFn: (input: Input) => {
      const action = options.eachInput ? JSON.stringify(input) : "";
      const key = keys.current.get(action) ?? newKey();
      keys.current.set(action, key);
      opened.current ??= options.version;
      return options.send(
        {
          "Idempotency-Key": key,
          ...(opened.current ? { "If-Match": opened.current } : {}),
        },
        input,
      );
    },
    onSuccess: async (_result, input) => {
      keys.current.delete(options.eachInput ? JSON.stringify(input) : "");
      await options.onSuccess();
      // A form that stays open shows what it saved: the next save starts from the new version.
      opened.current = undefined;
    },
    // An old copy, or a form that was already saved: the next form reads the record again.
    onError: (error) => {
      if (error instanceof ApiError && error.status === 409) {
        refresh(queryClient, ["transactions", "wallet", "home", "plan-sheets", "categories"]);
      }
    },
  });
}

/** Reads that fill a form. */
const RECORDS = [
  ["transactions", "one"],
  ["wallet", "account"],
  ["wallet", "card"],
  ["wallet", "position"],
  ["home", "plan", "incomes"],
  ["home", "plan", "goals"],
  ["plan-sheets"],
];

/**
 * Read again what a save changed. A record that no screen shows is
 * forgotten: a form that opens later must start from the new values, not
 * from the old ones while the new ones arrive.
 */
export function refresh(queryClient: QueryClient, keys: string[]) {
  for (const queryKey of RECORDS) {
    if (keys.includes(queryKey[0] ?? "")) queryClient.removeQueries({ queryKey, type: "inactive" });
  }
  return Promise.all(keys.map((key) => queryClient.invalidateQueries({ queryKey: [key] })));
}
