import { expect } from "@playwright/test";
import { freshUser, test } from "./support";

test("the owner takes the records out and deletes the user", async ({ page }) => {
  await freshUser(page, "/?w=settings");
  const username = await page.evaluate(
    async () => (await (await fetch("/api/session")).json()).user.username as string,
  );
  await page.getByRole("link", { name: "Your records" }).click();
  const window = page.getByRole("dialog", { name: "Your records" });
  const [download] = await Promise.all([
    page.waitForEvent("download"),
    window.getByRole("link", { name: "Download everything" }).click(),
  ]);
  expect(download.suggestedFilename()).toMatch(/^tuxedo-records-.*\.zip$/);
  expect(await download.failure()).toBeNull();

  await window.getByRole("button", { name: "Delete my user" }).click();
  await window.getByLabel("Current password").fill("wrong");
  await window.getByRole("button", { name: "Delete my user and every record" }).click();
  await expect(window.getByText(/password/i).last()).toBeVisible();
  await expect(window).toBeVisible();
  await window.getByLabel("Current password").fill("journey-passphrase-42");
  await window.getByRole("button", { name: "Delete my user and every record" }).click();

  await expect(page.getByRole("heading", { name: "Sign in" })).toBeVisible();
  await page.getByLabel("Username").fill(username);
  await page.getByLabel("Password").fill("journey-passphrase-42");
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("alert")).toBeVisible();
});
