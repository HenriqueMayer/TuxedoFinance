import { ApiError } from "../api/client";
import type { Messages } from "../i18n/en";

/** The message to show for a failed request that has no field to attach to. */
export function formMessage(error: unknown, messages: Messages): string | undefined {
  if (!error) return undefined;
  if (!(error instanceof ApiError)) return messages.errors.unexpected;
  if (error.status === 0) return messages.errors.network;
  if (error.status === 401) return messages.errors.ended;
  if (error.status === 429) return messages.errors.tooMany;
  return error.messages()[0] ?? (error.body.errors ? undefined : messages.errors.unexpected);
}

/** Whether the record that was asked for does not exist, or belongs to another owner. */
export function isGone(error: unknown): boolean {
  return error instanceof ApiError && error.status === 404;
}

/** Why a read failed, and what to do. */
export function readMessage(error: unknown, messages: Messages): string {
  if (isGone(error)) return messages.problem.gone;
  if (error instanceof ApiError && error.status === 0) return messages.problem.off;
  return messages.common.loadFailed;
}

/** The messages of one field of a failed request. */
export function fieldMessages(error: unknown, field: string): string[] {
  return error instanceof ApiError ? error.messages(field) : [];
}
