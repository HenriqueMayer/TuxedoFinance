import { expect, type Page } from "@playwright/test";
import { freshUser, prepareWallet, test } from "./support";

async function typed(page: Page) {
  await page.getByRole("link", { name: "Add entry" }).first().click();
  const window = page.getByRole("dialog", { name: "Add entry" });
  await window.getByLabel("Amount (R$)").fill("12,50");
  await window.getByLabel("Description").fill("Padaria");
  return window;
}

test("a window with typed text asks before it closes, in every way", async ({ page }) => {
  await freshUser(page);
  await prepareWallet(page);
  await page.goto("/transactions");
  const window = await typed(page);
  const question = window.getByText("What you typed is not saved.");
  const keep = window.getByRole("button", { name: "Keep editing" });

  const ways = [
    () => page.keyboard.press("Escape"),
    () => window.getByRole("button", { name: "Close" }).click(),
    () => page.mouse.click(5, 5), // The backdrop.
    () => page.evaluate(() => history.back()),
  ];
  for (const leave of ways) {
    await leave();
    await expect(question).toBeVisible();
    await expect(keep).toBeFocused();
    await keep.click();
    await expect(question).toBeHidden();
    await expect(window.getByLabel("Description")).toHaveValue("Padaria");
  }
  // A second Escape keeps the text: it does not discard it.
  await page.keyboard.press("Escape");
  await page.keyboard.press("Escape");
  await expect(question).toBeHidden();
  await expect(window).toBeVisible();

  // A reload asks with the question of the browser.
  const asked = page.waitForEvent("dialog");
  page.evaluate(() => location.reload()).catch(() => undefined);
  const dialog = await asked;
  expect(dialog.type()).toBe("beforeunload");
  await dialog.dismiss();
  await expect(window.getByLabel("Description")).toHaveValue("Padaria");

  // Back, then Discard: the window closes and the page stays.
  await page.evaluate(() => history.back());
  await window.getByRole("button", { name: "Discard" }).click();
  await expect(window).toBeHidden();
  await expect(page).toHaveURL(/transactions/);

  // Text that was typed and deleted asks nothing.
  const again = await typed(page);
  await again.getByLabel("Amount (R$)").fill("");
  await again.getByLabel("Description").fill("");
  await page.keyboard.press("Escape");
  await expect(again).toBeHidden();
});

test("a change of the sheet asks too, and a saved one does not", async ({ page }) => {
  await freshUser(page);
  await prepareWallet(page);
  await page.goto("/plan?w=sheet");
  const window = page.getByRole("dialog");
  await window.getByLabel("Name", { exact: true }).fill("Extra");
  await window.locator('input[name="amount"]').fill("100");
  await window.getByRole("button", { name: "Add a row" }).click();
  await expect(window.getByRole("textbox", { name: /^Extra, / }).first()).toHaveValue("100,00");
  await page.keyboard.press("Escape");
  await expect(window.getByText("What you typed is not saved.")).toBeVisible();
  await window.getByRole("button", { name: "Keep editing" }).click();
  await window.getByLabel("Name of the simulation").fill("Teste");
  await window.getByRole("button", { name: "Save simulation" }).click();
  await expect(page).toHaveURL(/sheet(:|%3A)\d+/);
  await page.keyboard.press("Escape");
  await expect(window).toBeHidden();
});

test("a save works without internet when the server is on the same computer", async ({ page }) => {
  await freshUser(page);
  await prepareWallet(page);
  await page.goto("/transactions");
  const window = await typed(page);
  await window.getByLabel("Category").click();
  await page.getByRole("option").first().click();
  // The browser says that there is no internet, and the server still answers.
  await page.evaluate(() => {
    Object.defineProperty(navigator, "onLine", { get: () => false });
    globalThis.dispatchEvent(new Event("offline"));
  });
  await window.getByRole("button", { name: "Save" }).click();
  await expect(window).toBeHidden();
  await expect(page.getByRole("link", { name: /Padaria/ })).toBeVisible();
});

test("a form survives a session that ended", async ({ page, context }) => {
  await freshUser(page);
  await prepareWallet(page);
  await page.goto("/transactions");
  const window = await typed(page);
  await window.getByLabel("Category").click();
  await page.getByRole("option").first().click();
  await context.clearCookies({ name: "sessionid" });
  await window.getByRole("button", { name: "Save" }).click();

  const again = page.getByRole("dialog", { name: "Your session ended" });
  await again.getByLabel(/^Password of owner-/).fill("wrong");
  await again.getByRole("button", { name: "Sign in" }).click();
  await expect(again.getByRole("alert")).toBeVisible();
  await again.getByLabel(/^Password of owner-/).fill("journey-passphrase-42");
  await again.getByRole("button", { name: "Sign in" }).click();
  await expect(again).toBeHidden();

  await expect(window.getByLabel("Description")).toHaveValue("Padaria");
  await window.getByRole("button", { name: "Save" }).click();
  await expect(window).toBeHidden();
  await expect(page.getByRole("link", { name: /Padaria/ })).toBeVisible();
});

test("without typed text, an ended session asks for a sign-in", async ({ page, context }) => {
  await freshUser(page);
  await page.goto("/transactions");
  await expect(page.getByRole("heading", { name: "Transactions" })).toBeVisible();
  await context.clearCookies({ name: "sessionid" });
  await page.getByRole("link", { name: "Wallet" }).first().click();
  await expect(page.getByRole("heading", { name: "Sign in" })).toBeVisible();
});
