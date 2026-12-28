import { test as base, expect, type Locator, type Page } from "@playwright/test";
import { NOON, serverAddress } from "./day";

/**
 * A journey whose browser is on the day of `day.ts` and uses the server of its
 * worker. Timers keep running.
 */
export const test = base.extend({
  // biome-ignore lint/correctness/noEmptyPattern: Playwright reads the fixtures from this pattern.
  baseURL: async ({}, use, info) => {
    await use(serverAddress(info.parallelIndex));
  },
  page: async ({ page }, use) => {
    await page.clock.setFixedTime(NOON);
    await use(page);
  },
});

/** The user that tests/journeys/serve.sh creates. */
export const USER = { username: "journey", password: "journey-passphrase-42" };

/** Sign in through the page, as the owner does. */
export async function signIn(page: Page, path = "/") {
  await page.goto(path);
  await page.getByLabel("Username").fill(USER.username);
  await page.getByLabel("Password").fill(USER.password);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("navigation", { name: "Main" })).toBeVisible();
}

/**
 * Wait until every running animation has ended, so sizes and positions are final.
 * One that is cancelled while this waits has ended too, and is not an error.
 */
export async function settled(page: Page) {
  await page.evaluate(() => Promise.allSettled(document.getAnimations().map((a) => a.finished)));
}

let counter = 0;

/**
 * Create a new user and sign in as it, so a journey starts with no records
 * and does not depend on another journey.
 */
/** Create an owner and sign in. The journeys type 1.234,56, and an owner in English starts with 1,234.56. */
export async function freshUser(page: Page, path = "/", numbers = "COMMA") {
  counter += 1;
  const username = `owner-${Date.now()}-${counter}`;
  await page.goto("/login");
  const status = await page.evaluate(
    async ([name, numbers]) => {
      await fetch("/api/session");
      const token = document.cookie.match(/csrftoken=([^;]+)/)?.[1] ?? "";
      const response = await fetch("/api/auth/signup", {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-CSRFToken": token },
        body: JSON.stringify({
          username: name,
          email: `${name}@example.test`,
          password: "journey-passphrase-42",
        }),
      });
      // Without a format, the owner keeps the one of the language.
      if (!numbers) return response.status;
      await fetch("/api/session/preferences", {
        method: "PATCH",
        headers: {
          "Content-Type": "application/json",
          "X-CSRFToken": document.cookie.match(/csrftoken=([^;]+)/)?.[1] ?? "",
        },
        body: JSON.stringify({ number_format: numbers }),
      });
      return response.status;
    },
    [username, numbers] as const,
  );
  expect(status).toBe(200);
  await page.goto(path);
  await expect(page.getByRole("navigation", { name: "Main" })).toBeVisible();
}

/** Call the API as the signed-in user of the page. Used to prepare records quickly. */
export async function apiPost<T>(page: Page, path: string, body: unknown): Promise<T> {
  const result = await page.evaluate(
    async ([url, payload]) => {
      const token = document.cookie.match(/csrftoken=([^;]+)/)?.[1] ?? "";
      const response = await fetch(url as string, {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-CSRFToken": token },
        body: JSON.stringify(payload),
      });
      return { status: response.status, body: await response.json() };
    },
    [path, body] as const,
  );
  expect(result.status, JSON.stringify(result.body)).toBe(200);
  return result.body as T;
}

/** An account, a card and the first category of a fresh user. */
export async function prepareWallet(page: Page, options: { confirmPayments?: boolean } = {}) {
  const account = await apiPost<{ id: string }>(page, "/api/banking/accounts", {
    bank_name: "Nubank",
    name: "Conta",
    opening_balance: "1000.00",
  });
  const card = await apiPost<{ id: string }>(page, "/api/banking/credit-cards", {
    account: account.id,
    name: "Platinum",
    closing_day: 24,
    due_day: 1,
    confirm_payments: options.confirmPayments ?? false,
  });
  const categories = await page.evaluate(async () =>
    (await fetch("/api/ledger/categories")).json(),
  );
  return { account: account.id, card: card.id, category: categories[0].id as number };
}

/** Choose an option of a select by its text: open the list, then press the option. */
export async function choose(control: Locator, option: string | RegExp) {
  await control.click();
  await control.page().getByRole("option", { name: option, exact: true }).click();
}

/** Choose an option of a select by its value. */
export async function chooseValue(control: Locator, value: string) {
  await control.click();
  await control.page().locator(`[role="option"][data-value="${value}"]`).click();
}

/** Choose a date in the calendar of a date field: its month, then its day. */
export async function pickDate(control: Locator, iso: string) {
  const [year = 1970, month = 1, day = 1] = iso.split("-").map(Number);
  const date = new Date(year, month - 1, day, 12);
  await control.click();
  const calendar = control.page().getByRole("dialog", { name: "Choose a date" });
  await calendar.getByRole("button", { name: /^Choose a month: / }).click();
  for (let step = 0; step < 30; step += 1) {
    const shown = Number(await calendar.locator("p.amount").first().textContent());
    if (shown === year) break;
    await calendar
      .getByRole("button", { name: shown > year ? "Previous year" : "Next year" })
      .click();
  }
  const named = (options: Intl.DateTimeFormatOptions) =>
    new Intl.DateTimeFormat("en", options).format(date);
  await calendar
    .getByRole("button", { name: named({ month: "long", year: "numeric" }), exact: true })
    .click();
  await calendar.getByRole("button", { name: named({ dateStyle: "full" }), exact: true }).click();
}

/** Choose a month ("YYYY-MM") in the months of a month field. */
export async function pickMonth(control: Locator, month: string) {
  const [year = 1970, number = 1] = month.split("-").map(Number);
  await control.click();
  const months = control.page().getByRole("dialog", { name: "Choose a month" });
  for (let step = 0; step < 30; step += 1) {
    const shown = Number(await months.locator("p.amount").first().textContent());
    if (shown === year) break;
    await months
      .getByRole("button", { name: shown > year ? "Previous year" : "Next year" })
      .click();
  }
  const name = new Intl.DateTimeFormat("en", { month: "long", year: "numeric" }).format(
    new Date(year, number - 1, 1),
  );
  await months.getByRole("button", { name, exact: true }).click();
}
