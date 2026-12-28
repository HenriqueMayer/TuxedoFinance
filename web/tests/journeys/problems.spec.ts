import { expect } from "@playwright/test";
import { apiPost, freshUser, prepareWallet, test } from "./support";

test("an address that does not exist says so, and leads home", async ({ page }) => {
  await freshUser(page);
  await page.goto("/nothing-here");
  await expect(page.getByRole("heading", { name: "This page does not exist" })).toBeVisible();
  await page.getByRole("link", { name: "Go to Home" }).click();
  await expect(page.getByRole("heading", { name: "Home" })).toBeVisible();

  await page.goto("/?w=nothing");
  const unknown = page.getByRole("dialog", { name: "Nothing to open" });
  await expect(unknown).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(unknown).toBeHidden();

  // A record that was deleted: to try again does not help.
  await page.goto("/transactions?w=transaction:999999");
  await expect(page.getByText("This record does not exist.")).toBeVisible();
  await expect(page.getByRole("button", { name: "Try again" })).toBeHidden();
});

test("a server that is off is named, and the page goes on when it returns", async ({ page }) => {
  await freshUser(page);
  await page.route("**/api/**", (route) => route.abort());
  await page.getByRole("link", { name: "Wallet" }).last().click();
  await expect(page.getByText("The server does not answer.")).toBeVisible({ timeout: 10_000 });

  await page.goto("/wallet");
  await expect(page.getByRole("heading", { name: "The server does not answer" })).toBeVisible({
    timeout: 10_000,
  });
  await page.unroute("**/api/**");
  await page.getByRole("button", { name: "Try again" }).click();
  await expect(page.getByRole("heading", { name: "Wallet" })).toBeVisible();
});

test("long names and the largest amounts fit a phone", async ({ page }) => {
  await freshUser(page);
  await prepareWallet(page);
  const words = "Supermercado e padaria do bairro com entrega em casa e estacionamento coberto";
  const oneWord = "Transportadoraintermunicipaldecargasemudancasrapidaslimitada";
  const amount = "999999999999.99";
  const category = await apiPost<{ id: number }>(page, "/api/ledger/categories", {
    name: words,
    transaction_type: "EXPENSE",
    parent_id: null,
  });
  const account = await apiPost<{ id: string }>(page, "/api/banking/accounts", {
    bank_name: oneWord,
    name: words,
    opening_balance: amount,
  });
  for (const title of [words, oneWord]) {
    await apiPost(page, "/api/ledger/transactions", {
      title,
      amount,
      category_id: category.id,
      instrument: account.id,
      is_fixed: true,
    });
  }
  await apiPost(page, "/api/plan/goals", { name: oneWord, target_amount: amount });

  await page.setViewportSize({ width: 320, height: 700 });
  for (const path of ["/", "/transactions", "/wallet", "/plan", "/?w=month", "/?w=due"]) {
    await page.goto(path);
    const root = path.includes("w=") ? page.locator("dialog") : page.locator("main");
    await expect(root.getByText(/Supermercado|Transportadora/).first()).toBeVisible();
    const outside = await page.evaluate(() =>
      [...document.querySelectorAll("main *, dialog *")]
        .filter((element) => {
          const box = element.getBoundingClientRect();
          const scrolls = element.closest(".overflow-x-auto, svg, .sr-only");
          return box.width > 0 && box.right > innerWidth + 1 && !scrolls;
        })
        .map((element) => `${element.tagName} ${element.className}`),
    );
    expect(outside, path).toEqual([]);
  }
});
