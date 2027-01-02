import { expect, type Page } from "@playwright/test";
import { choose, freshUser, test } from "./support";

/** A new owner with one bank, its accounts and its rows, on Home. */
async function readBank(page: Page) {
  await freshUser(page);
  await page.goto("/?w=start");
  const start = page.getByRole("dialog", { name: "Start here" });
  await start.getByLabel("Key", { exact: true }).fill("right");
  await start.getByLabel("Name of the bank").fill("Banco Azul");
  await start.getByLabel("Current password").fill("journey-passphrase-42");
  await start.getByRole("button", { name: "Connect", exact: true }).click();
  await start.getByRole("link", { name: "See what will be created" }).click();
  const setup = page.getByRole("dialog", { name: "Create accounts and cards" });
  await setup.getByLabel("Closing day").fill("28");
  await setup.getByRole("button", { name: "Create 2 and connect" }).click();
  await expect(page.getByText("Goes to Banco Azul · Conta corrente")).toBeVisible();
  await page.goto("/");
  await page.getByRole("button", { name: "Refresh bank data" }).click();
  await page.getByRole("link", { name: "Review all 6 rows" }).click();
  return page.getByRole("dialog", { name: "Bank review" });
}

test("a new owner reviews every bank in one sheet and approves once", async ({ page }) => {
  const review = await readBank(page);
  await expect(review.getByRole("heading", { name: "Between your accounts" })).toBeVisible();
  await review.getByRole("button", { name: "Next: places" }).click();

  // What needs the owner comes first. The bank answered for the others.
  const needs = review.getByRole("region", { name: "Needs you" });
  await expect(needs.getByRole("listitem")).toHaveCount(1);
  const ready = review.getByRole("region", { name: "Already suggested" });
  await expect(ready.getByLabel("Category: Aluguel")).toContainText("Housing › Rent");
  await expect(ready.getByLabel("Category: Aluguel")).toContainText("new");

  // Without every choice there is no approval, and the way back is in view.
  await review.getByRole("button", { name: "Next: approve" }).click();
  await expect(review.getByRole("button", { name: "Approve everything" })).toBeDisabled();
  await review.getByRole("button", { name: "Go to what needs you" }).click();
  await choose(needs.getByLabel("Category: Loja Azul"), "Services");
  await expect(needs.getByLabel("OK: Loja Azul")).toBeChecked();
  await expect(review.getByText("Every place has a choice.")).toBeVisible();

  // A tick, one different choice, and the rest at once.
  await ready.getByLabel("OK: Aluguel").check();
  await ready.getByRole("button", { name: "Padaria São João" }).click();
  await expect(ready.getByText("Banco Azul · Cartão Platinum")).toBeVisible();
  await choose(ready.getByLabel("Category: Assinatura Stream"), "Subscriptions");
  await ready.getByRole("button", { name: "OK for all" }).click();
  await expect(ready.getByLabel("OK: Mercado Azul")).toBeChecked();

  // Closing loses nothing.
  await page.keyboard.press("Escape");
  await expect(review).toHaveCount(0);
  await page.getByRole("link", { name: "Review all 6 rows" }).click();
  await review.getByRole("button", { name: "Next: places" }).click();
  await expect(review.getByLabel("Category: Assinatura Stream")).toContainText("Subscriptions");
  await expect(review.getByLabel("OK: Aluguel")).toBeChecked();

  await review.getByRole("button", { name: "Next: approve" }).click();
  await expect(review.getByText("Housing › Rent")).toBeVisible();
  await expect(review.getByText("The same as at the bank")).toBeVisible();
  await review.getByRole("button", { name: "Approve everything" }).click();
  await expect(review.getByText(/records created/)).toBeVisible();
  await review.getByRole("button", { name: "Done" }).click();
  await expect(review).toHaveCount(0);
  await expect(page.getByRole("link", { name: /Review all/ })).toHaveCount(0);
  await expect(page.getByRole("link", { name: /Where the money went/ })).toContainText("Housing");
});

test("an approval is undone whole, and a category is made in the sheet", async ({ page }) => {
  const review = await readBank(page);
  await review.getByRole("button", { name: "Next: places" }).click();
  await review.getByLabel("Category: Loja Azul").click();
  await page.keyboard.type("Casa nova");
  await page.getByRole("option", { name: "Create “Casa nova”" }).click();
  await review.getByRole("button", { name: "Create", exact: true }).click();
  await expect(review.getByLabel("Category: Loja Azul")).toContainText("Casa nova");
  // A place can stay out.
  await choose(review.getByLabel("Category: Assinatura Stream"), "Do not record");
  await review.getByRole("button", { name: "Next: approve" }).click();
  await expect(review.getByText("1 row stays out.")).toBeVisible();
  await review.getByRole("button", { name: "Approve everything" }).click();
  await review.getByRole("button", { name: "Undo everything" }).click();
  await review.getByRole("button", { name: "Yes, remove the records" }).click();
  await expect(review.getByText(/Every record of this approval was removed/)).toBeVisible();
  await page.goto("/transactions?month=all");
  await expect(page.getByText("Padaria São João")).toHaveCount(0);
});
