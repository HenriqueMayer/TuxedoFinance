import { expect } from "@playwright/test";
import { apiPost, freshUser, prepareWallet, test } from "./support";

type Rows = { items: { id: number; title: string }[] };

const entries = (page: import("@playwright/test").Page): Promise<Rows> =>
  page.evaluate(async () => (await fetch("/api/ledger/transactions")).json());

async function fillEntry(page: import("@playwright/test").Page, title: string) {
  await page.getByRole("link", { name: "Add entry" }).first().click();
  const window = page.getByRole("dialog", { name: "Add entry" });
  await window.getByLabel("Amount (R$)").fill("12,50");
  await window.getByLabel("Description").fill(title);
  await window.getByLabel("Category").click();
  await page.getByRole("option").first().click();
  return window;
}

test("an answer that is lost does not repeat the entry", async ({ page }) => {
  await freshUser(page);
  await prepareWallet(page);
  await page.goto("/transactions");
  const window = await fillEntry(page, "Padaria");

  // The server saves the entry, and its answer never arrives.
  await page.route("**/api/ledger/transactions", async (route) => {
    if (route.request().method() !== "POST") return route.continue();
    await route.fetch();
    await route.abort();
  });
  await window.getByRole("button", { name: "Save" }).click();
  await expect(window.getByText("The server did not answer.")).toBeVisible();
  expect((await entries(page)).items).toHaveLength(1);
  await page.unroute("**/api/ledger/transactions");

  // Other values are not a second entry either: the form says what happened.
  await window.getByLabel("Description").fill("Padaria e café");
  await window.getByRole("button", { name: "Save" }).click();
  await expect(window.getByText(/This form was already saved/)).toBeVisible();

  // The same save again works, and there is still one entry.
  await window.getByLabel("Description").fill("Padaria");
  await window.getByRole("button", { name: "Save" }).click();
  await expect(window).toBeHidden();
  expect((await entries(page)).items).toHaveLength(1);

  // A new form is a new action, also with equal values.
  const again = await fillEntry(page, "Padaria");
  await again.getByRole("button", { name: "Save" }).click();
  await expect(again).toBeHidden();
  expect((await entries(page)).items).toHaveLength(2);
});

test("equal requests at the same moment make one record", async ({ page }) => {
  await freshUser(page);
  const statuses = await page.evaluate(async () => {
    const token = document.cookie.match(/csrftoken=([^;]+)/)?.[1] ?? "";
    const send = () =>
      fetch("/api/plan/goals", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-CSRFToken": token,
          "Idempotency-Key": "0123456789abcdef0123456789abcdef",
        },
        body: JSON.stringify({ name: "Viagem", target_amount: "100.00" }),
      });
    const answers = await Promise.all([send(), send(), send(), send(), send()]);
    return answers.map((answer) => answer.status);
  });
  expect(statuses).toEqual([200, 200, 200, 200, 200]);
  const goals = await page.evaluate(async () => (await fetch("/api/plan/goals")).json());
  expect(goals.goals).toHaveLength(1);
});

test("a change made in another tab is not overwritten", async ({ page, context }) => {
  await freshUser(page);
  const wallet = await prepareWallet(page);
  const categories: { id: number }[] = await page.evaluate(async () =>
    (await fetch("/api/ledger/categories")).json(),
  );
  const { id } = await apiPost<{ id: number }>(page, "/api/ledger/transactions", {
    title: "Feira",
    amount: "10.00",
    category_id: categories[0]?.id,
    instrument: wallet.account,
  });
  const other = await context.newPage();
  const open = async (tab: typeof page) => {
    await tab.goto(`/transactions?w=transaction:${id}`);
    const window = tab.getByRole("dialog", { name: "Edit entry" });
    await expect(window.getByLabel("Description")).toHaveValue(/Feira/);
    return window;
  };
  const first = await open(page);
  const second = await open(other);
  await first.getByLabel("Description").fill("Feira de sábado");
  await first.getByRole("button", { name: "Save" }).click();
  await expect(first).toBeHidden();

  // The other tab still shows the old copy.
  await second.getByLabel("Amount (R$)").fill("99");
  await second.getByRole("button", { name: "Save" }).click();
  await expect(second.getByText(/This record changed in another window/)).toBeVisible();
  expect((await entries(page)).items[0]?.title).toBe("Feira de sábado");

  // Opened again, the form has the new values and saves.
  await second.getByRole("button", { name: "Close" }).click();
  await second.getByRole("button", { name: "Discard" }).click();
  await other.getByRole("link", { name: /Feira de sábado/ }).click();
  await expect(second.getByLabel("Description")).toHaveValue("Feira de sábado");
  await second.getByLabel("Amount (R$)").fill("99");
  await second.getByRole("button", { name: "Save" }).click();
  await expect(second).toBeHidden();
});
