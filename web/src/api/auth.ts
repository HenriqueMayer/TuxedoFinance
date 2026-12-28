/**
 * The operations of django-allauth under `/api/auth/`: they have their own
 * format, so they are not in the typed client. An error becomes the same
 * `ApiError` that the other operations give.
 */
import { ApiError, prepared, send } from "./client";

type Answer = {
  data?: { flows?: { id: string; is_pending?: boolean }[]; unused_codes?: string[] };
  meta?: { is_authenticated?: boolean; secret?: string; totp_svg?: string };
  errors?: { message: string; param?: string }[];
  detail?: string;
};

async function call(method: string, name: string, body?: unknown) {
  let response: Response;
  let answer: Answer;
  try {
    response = await send(
      prepared(
        new Request(new URL(`/api/auth/${name}`, window.location.origin), {
          method,
          credentials: "same-origin",
          ...(body ? { body: JSON.stringify(body) } : {}),
          headers: { "Content-Type": "application/json" },
        }),
      ),
    );
    answer = (await response.json().catch(() => ({}))) as Answer;
  } catch {
    throw new ApiError(0, {});
  }
  return { status: response.status, answer };
}

function failure(status: number, answer: Answer): ApiError {
  // The demonstration refuses a change in the format of the other operations.
  if (!Array.isArray(answer.errors)) return new ApiError(status, answer as object);
  const errors: Record<string, string[]> = {};
  for (const { message, param = "__all__" } of answer.errors) {
    errors[param] = [...(errors[param] ?? []), message];
  }
  return new ApiError(status, { errors });
}

async function change(method: string, name: string, body?: unknown): Promise<Answer> {
  const { status, answer } = await call(method, name, body);
  if (status !== 200) throw failure(status, answer);
  return answer;
}

/** Sign in. The result says if the owner is in, or must type a code of the second factor. */
export async function signIn(body: { username: string; password: string }): Promise<"in" | "code"> {
  const { status, answer } = await call("POST", "login", body);
  if (status === 200) return "in";
  if (answer.data?.flows?.some((flow) => flow.id === "mfa_authenticate" && flow.is_pending)) {
    return "code";
  }
  throw failure(status, answer);
}

export const sendCode = (code: string) => change("POST", "code", { code });

export const signUp = (body: { username: string; email: string; password: string }) =>
  change("POST", "signup", body);

export const changePassword = (body: { current_password: string; new_password: string }) =>
  change("POST", "password", body);

export const confirmPassword = (password: string) =>
  change("POST", "confirm-password", { password });

/** Start the second factor: the password, then what the application of codes reads. */
export async function startSecondFactor(password: string) {
  await confirmPassword(password);
  // 404 says that the user has no second factor yet, with a new secret.
  const { status, answer } = await call("GET", "second-factor");
  if (status !== 404 || !answer.meta?.secret) throw failure(status, answer);
  return { secret: answer.meta.secret, svg: answer.meta.totp_svg ?? "" };
}

/** Finish it with a code of the application. Return the recovery codes, which are shown once. */
export async function finishSecondFactor(code: string): Promise<string[]> {
  await change("POST", "second-factor", { code });
  return (await change("GET", "recovery-codes")).data?.unused_codes ?? [];
}

export async function newRecoveryCodes(password: string): Promise<string[]> {
  await confirmPassword(password);
  return (await change("POST", "recovery-codes")).data?.unused_codes ?? [];
}

export async function removeSecondFactor(password: string): Promise<string[]> {
  await confirmPassword(password);
  await change("DELETE", "second-factor");
  return [];
}
