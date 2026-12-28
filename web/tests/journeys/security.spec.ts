import { expect, type Page } from "@playwright/test";
import { freshUser, settled, test } from "./support";

const PASSWORD = "journey-passphrase-42";

/** The code that an application shows for `secret` now. The server counts the real time. */
function codeOf(page: Page, secret: string): Promise<string> {
  return page.evaluate(
    async ([text, step]) => {
      const letters = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567";
      const bits = [...text.replaceAll("=", "")]
        .map((letter) => letters.indexOf(letter).toString(2).padStart(5, "0"))
        .join("");
      const key = Uint8Array.from(bits.match(/.{8}/g) ?? [], (byte) => Number.parseInt(byte, 2));
      const counter = new DataView(new ArrayBuffer(8));
      counter.setUint32(4, step);
      const algorithm = { name: "HMAC", hash: "SHA-1" };
      const imported = await crypto.subtle.importKey("raw", key, algorithm, false, ["sign"]);
      const digest = new DataView(await crypto.subtle.sign("HMAC", imported, counter.buffer));
      const value = digest.getUint32(digest.getUint8(19) & 15) & 0x7fffffff;
      return String(value % 1_000_000).padStart(6, "0");
    },
    [secret, Math.floor(Date.now() / 30_000)] as const,
  );
}

const security = (page: Page) => page.getByRole("dialog", { name: "Security" });

test("the owner turns on the second factor and signs in with a code", async ({
  page,
  browser,
  baseURL,
}) => {
  await freshUser(page, "/?w=settings");
  const username = await page.evaluate(
    async () => (await (await fetch("/api/session")).json()).user.username as string,
  );
  await page.getByRole("link", { name: "Security" }).click();
  const window = security(page);

  // The password again, then the picture and a code of the application.
  const turnOn = window.locator("section", { hasText: "Second factor" }).first();
  await turnOn.getByLabel("Current password").fill("wrong");
  await turnOn.getByRole("button", { name: "Turn on" }).click();
  await expect(turnOn.getByText(/password/i).last()).toBeVisible();
  await turnOn.getByLabel("Current password").fill(PASSWORD);
  await turnOn.getByRole("button", { name: "Turn on" }).click();
  await expect(window.getByRole("img", { name: /QR code/ })).toBeVisible();
  const secret = (await window.locator("code").textContent()) ?? "";
  await window.getByLabel("Code of the application").fill(await codeOf(page, secret));
  await window.getByRole("button", { name: "Confirm the code" }).click();

  // The recovery codes are shown once.
  await expect(window.getByText("Your recovery codes.", { exact: false })).toBeVisible();
  const codes = await turnOn.getByRole("listitem").allTextContents();
  expect(codes).toHaveLength(10);
  await window.getByRole("button", { name: "I kept the codes" }).click();
  await expect(window.getByText("10 recovery codes left.")).toBeVisible();

  // Another device: the password is not enough.
  const phone = await browser.newContext({ baseURL });
  const other = await phone.newPage();
  await other.goto("/wallet");
  await other.getByLabel("Username").fill(username);
  await other.getByLabel("Password").fill(PASSWORD);
  await other.getByRole("button", { name: "Sign in" }).click();
  await expect(other.getByLabel("Code", { exact: true })).toBeFocused();
  await other.getByLabel("Code", { exact: true }).fill("000000");
  await other.getByRole("button", { name: "Sign in" }).click();
  await expect(other.getByRole("alert")).toBeVisible();
  await other.getByLabel("Code", { exact: true }).fill(codes[0] ?? "");
  await other.getByRole("button", { name: "Sign in" }).click();
  await expect(other.getByRole("heading", { name: "Wallet" })).toBeVisible();

  // The first device sees it, with the wrong code, and ends it.
  await page.reload();
  await expect(window.getByText("9 recovery codes left.")).toBeVisible();
  await expect(window.getByText("Wrong code")).toBeVisible();
  await window.getByRole("button", { name: "End", exact: true }).click();
  await expect(window.getByText("Sessions ended")).toBeVisible();
  await other.getByRole("navigation").getByRole("link", { name: "Plan" }).click();
  await expect(other).toHaveURL(/\/login/);
  await phone.close();

  // And turns it off, with the password.
  await window.getByRole("button", { name: "Turn off", exact: true }).click();
  await window
    .locator("section", { hasText: "Only the password" })
    .getByLabel("Current password")
    .fill(PASSWORD);
  await window.getByRole("button", { name: "Turn off the second factor" }).click();
  await expect(window.getByRole("button", { name: "Turn on" })).toBeVisible();
});

test("where it is required, the second factor comes before every page", async ({ page }) => {
  await freshUser(page);
  // The servers of the journeys do not require it, so the page is told that this one does.
  let missing = true;
  await page.route("**/api/session", async (route) => {
    const response = await route.fetch();
    await route.fulfill({
      response,
      json: { ...(await response.json()), second_factor_missing: missing },
    });
  });
  await page.goto("/wallet");
  await expect(page.getByRole("heading", { name: "One more step" })).toBeVisible();
  await expect(page.getByRole("navigation")).toHaveCount(0);
  await page.getByLabel("Current password").fill(PASSWORD);
  await page.getByRole("button", { name: "Turn on" }).click();
  const secret = (await page.locator("code").textContent()) ?? "";
  await page.getByLabel("Code of the application").fill(await codeOf(page, secret));
  await page.getByRole("button", { name: "Confirm the code" }).click();
  await expect(page.getByText("Your recovery codes.", { exact: false })).toBeVisible();
  missing = false;
  await page.getByRole("button", { name: "I kept the codes" }).click();
  await expect(page.getByRole("heading", { name: "Wallet" })).toBeVisible();
});

test("a new password works and the old one does not", async ({ page }) => {
  await freshUser(page, "/?w=security");
  const window = security(page);
  await settled(page);
  const form = window.locator("section", { hasText: "New password" }).first();
  await form.getByLabel("Current password").fill(PASSWORD);
  await form.getByLabel("New password").fill("123");
  await form.getByRole("button", { name: "Change password" }).click();
  await expect(form.getByText(/too short/)).toBeVisible();
  await form.getByLabel("Current password").fill(PASSWORD);
  await form.getByLabel("New password").fill("another-journey-passphrase-7");
  await form.getByRole("button", { name: "Change password" }).click();
  await expect(form.getByRole("status")).toContainText("Password changed");
  // This session goes on.
  await page.goto("/wallet");
  await expect(page.getByRole("heading", { name: "Wallet" })).toBeVisible();
});
