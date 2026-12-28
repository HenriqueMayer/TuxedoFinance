import { expect } from "@playwright/test";
import { settled, signIn, test } from "./support";

test("the first user creates the code, makes a backup and downloads it", async ({ page }) => {
  await signIn(page, "/?w=settings");
  await page.getByRole("link", { name: "Backup" }).click();
  const window = page.getByRole("dialog", { name: "Backup" });
  await window.getByLabel("Current password").fill("journey-passphrase-42");
  await window.getByRole("button", { name: "Create the code" }).click();
  await expect(window.getByText(/^([A-Z2-7]{4}-){7}[A-Z2-7]{4}$/)).toBeVisible();
  await window.getByRole("button", { name: "I kept the code" }).click();

  await window.getByRole("button", { name: "Make a backup now" }).click();
  const link = window.getByRole("link", { name: /Download the backup/ });
  await expect(link).toBeVisible();
  const [download] = await Promise.all([page.waitForEvent("download"), link.click()]);
  expect(download.suggestedFilename()).toMatch(/^tuxedo-\d{8}-\d{6}-daily\.backup$/);
  expect(await download.failure()).toBeNull();
  const content = await page.evaluate(
    async (path) => (await fetch(path)).text(),
    (await link.getAttribute("href")) ?? "",
  );
  expect(content.startsWith("TUXEDO-BACKUP-1")).toBe(true);
  expect(content).not.toContain("SQLite format");

  // The code is not shown again.
  await page.reload();
  await settled(page);
  await expect(window.getByRole("button", { name: "New code" })).toBeVisible();
  await expect(window.getByText(/([A-Z2-7]{4}-){7}/)).toHaveCount(0);
});
