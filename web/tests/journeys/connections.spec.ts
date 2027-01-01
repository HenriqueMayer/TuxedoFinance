import { expect } from "@playwright/test";
import { choose, freshUser, prepareWallet, test } from "./support";

test("a bank is connected, linked, read and reviewed, and then removed", async ({ page }) => {
  await freshUser(page);
  const wallet = await prepareWallet(page);
  await page.goto("/?w=settings");
  await page.getByRole("link", { name: "Bank connections" }).click();
  const window = page.getByRole("dialog", { name: "Bank connections" });
  const password = window.getByLabel("Current password");

  // A key that the service refuses stores nothing.
  await window.getByLabel("Key", { exact: true }).fill("wrong");
  await window.getByLabel("Name of the bank").fill("Banco Azul");
  await password.fill("journey-passphrase-42");
  await window.getByRole("button", { name: "Connect", exact: true }).click();
  await expect(window.getByText("The service refused the keys.")).toBeVisible();
  await window.getByLabel("Key", { exact: true }).fill("right");
  await window.getByRole("button", { name: "Connect", exact: true }).click();

  const bank = window.getByRole("region", { name: "Banco Azul" });
  await expect(bank.getByText("No complete read yet")).toBeVisible();
  await expect(bank.getByRole("button", { name: "Read now" })).toBeDisabled();

  await bank.getByRole("button", { name: "Choose the account of Cartão Platinum" }).click();
  await choose(bank.getByLabel("Account or card here"), "Nubank · Platinum");
  await bank.getByRole("button", { name: "Save" }).click();
  await expect(bank.getByText("Goes to Nubank · Platinum")).toBeVisible();

  await bank.getByRole("button", { name: "Read now" }).click();
  await expect(bank.getByText(/Last complete read/)).toBeVisible();
  await expect(bank.getByText("1 row waits for the bank to post it")).toBeVisible();
  await bank.getByRole("link", { name: "Review 3 rows" }).click();
  const review = page.getByRole("dialog", { name: "Statement import" });
  await expect(review.getByText("Padaria São João")).toBeVisible();
  await expect(review.getByText("Café")).toHaveCount(0);

  // A connected card always waits for the payment of its invoice.
  await page.goto(`/wallet?w=card:${wallet.card.split(":")[1]}`);
  const card = page.getByRole("dialog", { name: "Card" });
  await card.getByText("Card settings").click();
  await expect(card.getByText(/A bank connection reads this card/)).toBeVisible();
  await expect(card.getByRole("button", { name: "I confirm each invoice payment" })).toHaveCount(0);

  // The keys leave after the password; the review stays.
  await page.goto("/?w=connections");
  await bank.getByRole("button", { name: "Remove" }).click();
  await bank.getByLabel("Current password").fill("journey-passphrase-42");
  await bank.getByRole("button", { name: "Remove the connection" }).click();
  await expect(bank).toHaveCount(0);
  await page.goto("/?w=import");
  await expect(page.getByText("Banco Azul · Cartão Platinum")).toBeVisible();
});

test("Home reads every connected bank with one button", async ({ page }) => {
  await freshUser(page);
  await prepareWallet(page);
  await page.goto("/");
  // Without an account to read, Home leads to the place where one is chosen.
  await page.getByRole("link", { name: "Connect a bank" }).click();
  const window = page.getByRole("dialog", { name: "Bank connections" });
  const targets = { "Banco Azul": "Conta corrente", "Banco Verde": "Cartão Platinum" };
  for (const [name, account] of Object.entries(targets)) {
    if (name === "Banco Azul") await window.getByLabel("Key", { exact: true }).fill("right");
    else await window.getByRole("button", { name: "Connect a bank" }).click();
    await window.getByLabel("Name of the bank").fill(name);
    await window.getByLabel("Current password").fill("journey-passphrase-42");
    await window.getByRole("button", { name: "Connect", exact: true }).click();
    const bank = window.getByRole("region", { name });
    await bank.getByRole("button", { name: `Choose the account of ${account}` }).click();
    await choose(
      bank.getByLabel("Account or card here"),
      account === "Conta corrente" ? "Nubank · Conta" : "Nubank · Platinum",
    );
    await bank.getByRole("button", { name: "Save" }).click();
    await expect(bank.getByText(/^Goes to/)).toBeVisible();
  }
  await page.keyboard.press("Escape");
  await expect(window).toHaveCount(0);

  const banks = page.getByRole("region", { name: "Bank connections" });
  await expect(banks.getByText("No complete read yet")).toHaveCount(2);
  await banks.getByRole("button", { name: "Refresh bank data" }).click();
  await expect(banks.getByText(/Last complete read/)).toHaveCount(2);
  await banks.getByRole("link", { name: "Review 2 rows" }).click();
  await expect(page.getByRole("dialog", { name: "Statement import" })).toBeVisible();
});
