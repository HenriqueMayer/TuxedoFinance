import { expect } from "@playwright/test";
import { today } from "./day";
import { apiPost, choose, chooseValue, freshUser, pickDate, prepareWallet, test } from "./support";

/** The first days of the current month, so every row is on or before today. */
function day(number: number) {
  const now = today();
  const month = String(now.getMonth() + 1).padStart(2, "0");
  return {
    iso: `${now.getFullYear()}-${month}-0${number}`,
    text: `0${number}/${month}/${now.getFullYear()}`,
  };
}

test("a CSV statement is read, reviewed, confirmed and undone", async ({ page }) => {
  await freshUser(page);
  const wallet = await prepareWallet(page);
  const categories: { id: number; name: string }[] = await page.evaluate(async () =>
    (await fetch("/api/ledger/categories")).json(),
  );
  // One row of the statement is already recorded, and one description is known.
  await apiPost(page, "/api/ledger/transactions", {
    title: "Feira",
    amount: "80.00",
    date: day(1).iso,
    category_id: categories.find((item) => item.name === "Groceries")?.id,
    instrument: wallet.account,
  });
  const csv = [
    "Data;Histórico;Valor;Identificador",
    `${day(1).text};FEIRA LIVRE;-80,00;a1`,
    `${day(1).text};Feira;-45,50;a2`,
    `${day(1).text};Salário;5.000,00;a3`,
    `${day(1).text};Tarifa;-12,00;a4`,
  ].join("\n");

  await page.goto("/transactions?month=all");
  // The import is a rare action: it is in the menu of the page.
  await page.getByRole("button", { name: "More actions" }).click();
  await page.getByRole("menuitem", { name: "Import statement" }).click();
  const start = page.getByRole("dialog", { name: "Statement import" });
  await start.getByRole("button", { name: "Read the file" }).click();
  await expect(start.getByText("Choose a file.")).toBeVisible();
  // The file is given to the field in the page, as a chosen file would be.
  await start.getByLabel("File").evaluate((input: HTMLInputElement, text) => {
    const transfer = new DataTransfer();
    transfer.items.add(new File([text], "extrato.csv", { type: "text/csv" }));
    input.files = transfer.files;
  }, csv);
  await start.getByRole("button", { name: "Read the file" }).click();

  // The account has an opening balance without a date: the import says so and leads to it.
  const window = page.getByRole("dialog", { name: "Statement import" });
  await expect(window.getByText(/opening balance without a date/)).toBeVisible();
  const batch = new URL(page.url()).searchParams.get("w");
  await window.getByRole("link", { name: "Open the account" }).click();
  const account = page.getByRole("dialog", { name: "Account" });
  await account.getByText("Edit account").click();
  await pickDate(account.getByLabel(/Opening date/), `${today().getFullYear() - 1}-01-01`);
  await account.getByRole("button", { name: "Save" }).click();
  await page.goto(`/transactions?month=all&w=${batch}`);

  // The columns are proposed from the names in the file.
  await expect(window.getByText(/opening balance without a date/)).toBeHidden();
  await expect(window.getByLabel("Date", { exact: true })).toHaveAttribute("data-value", "Data");
  await expect(window.getByLabel("Description")).toHaveAttribute("data-value", "Histórico");
  await expect(window.getByLabel("Amount")).toHaveAttribute("data-value", "Valor");
  await expect(window.getByLabel("Dates are written as")).toHaveAttribute("data-value", "%d/%m/%Y");
  await expect(window.getByLabel("Decimals use")).toHaveAttribute("data-value", ",");
  await window.getByRole("button", { name: "Read the rows" }).click();

  // The recorded row is matched and the known description has its category.
  await expect(window.getByLabel("Decision for FEIRA LIVRE")).toHaveAttribute(
    "data-value",
    "MATCH",
  );
  await expect(window.getByLabel("Decision for Feira", { exact: true })).toHaveAttribute(
    "data-value",
    "CREATE",
  );
  await expect(window.getByLabel("Category: Feira", { exact: true })).not.toHaveAttribute(
    "data-value",
    "",
  );
  await expect(window.getByText("2 rows wait for a decision.")).toBeVisible();
  await expect(window.getByRole("button", { name: "Confirm the import" })).toBeDisabled();

  await chooseValue(window.getByLabel("Decision for Salário"), "CREATE");
  await choose(window.getByLabel("Category: Salário"), "Services");
  await expect(window.getByText("1 row waits for a decision.")).toBeVisible();
  await window.getByRole("button", { name: "Skip the rows without a decision" }).click();
  await expect(window.getByText("Every row has a decision.")).toBeVisible();
  await expect(window.getByLabel("Decision for Tarifa")).toHaveAttribute("data-value", "SKIP");

  await window.getByRole("button", { name: "Confirm the import" }).click();
  await expect(window.getByText("3 rows were imported.")).toBeVisible();
  await expect(window.getByText("1 row was skipped.")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(window).toBeHidden();

  // Two entries are new; the matched one was not repeated.
  const list = page.getByRole("main");
  await expect(list.getByText("Salário")).toBeVisible();
  await expect(list.getByText("Feira", { exact: true })).toHaveCount(2);
  await expect(list.getByText("FEIRA LIVRE")).toHaveCount(0);
  await page.goto("/wallet");
  await expect(page.getByRole("link", { name: /Conta/ }).first()).toContainText("R$ 5.874,50");

  // The import is found again and undone.
  await page.goto("/transactions?month=all&w=import");
  await start.getByRole("link", { name: /extrato.csv/ }).click();
  await window.getByRole("button", { name: "Undo this import" }).click();
  await expect(window.getByText(/This import was undone/)).toBeVisible();
  await page.goto("/wallet");
  await expect(page.getByRole("link", { name: /Conta/ }).first()).toContainText("R$ 920,00");
});

test("the bill of a card is read, reviewed and recorded as purchases", async ({ page }) => {
  await freshUser(page);
  const wallet = await prepareWallet(page);
  const categories: { id: number; name: string }[] = await page.evaluate(async () =>
    (await fetch("/api/ledger/categories")).json(),
  );
  await apiPost(page, "/api/ledger/transactions", {
    title: "Compras",
    amount: "80.00",
    date: day(1).iso,
    category_id: categories.find((item) => item.name === "Groceries")?.id,
    instrument: wallet.card,
  });
  const csv = [
    "date,title,amount",
    `${day(1).iso},Mercado Azul,80.00`,
    `${day(2).iso},Cinema,45.50`,
    `${day(2).iso},Livraria,30.00`,
    `${day(2).iso},Estorno Livraria,-30.00`,
    `${day(2).iso},Pagamento recebido,-300.00`,
  ].join("\n");

  await page.goto("/transactions?month=all&w=import");
  const window = page.getByRole("dialog", { name: "Statement import" });
  await chooseValue(window.getByLabel("Account or card"), wallet.card);
  await expect(window.getByText("Compare with the balance")).toBeHidden();
  await window.getByLabel("File").evaluate((input: HTMLInputElement, text) => {
    const transfer = new DataTransfer();
    transfer.items.add(new File([text], "fatura.csv", { type: "text/csv" }));
    input.files = transfer.files;
  }, csv);
  await window.getByRole("button", { name: "Read the file" }).click();
  await expect(window.getByLabel("A purchase has a positive amount in this file")).toBeChecked();
  await window.getByRole("button", { name: "Read the rows" }).click();

  // The recorded purchase is found, the payment is skipped and a refund waits.
  await expect(window.getByLabel("Decision for Mercado Azul")).toHaveAttribute(
    "data-value",
    "MATCH",
  );
  await expect(window.getByLabel("Decision for Pagamento recebido")).toHaveAttribute(
    "data-value",
    "SKIP",
  );
  await expect(window.getByText(/A refund lowers the invoice/).first()).toBeVisible();
  await chooseValue(window.getByLabel("Decision for Estorno Livraria"), "CREATE");
  await choose(window.getByLabel("Category: Estorno Livraria"), "Services");
  await chooseValue(window.getByLabel("Decision for Livraria", { exact: true }), "CREATE");
  await choose(window.getByLabel("Category: Livraria", { exact: true }), "Services");
  await chooseValue(window.getByLabel("Decision for Cinema"), "CREATE");
  await choose(window.getByLabel("Category: Cinema"), "Services");
  await window.getByRole("button", { name: "Confirm the import" }).click();
  await expect(window.getByText("4 rows were imported.")).toBeVisible();
  await page.keyboard.press("Escape");
  const list = page.getByRole("main");
  await expect(list.getByText("Cinema")).toBeVisible();
  await expect(list.getByText("Mercado Azul")).toHaveCount(0);
});

test("installments meet in one purchase, and a row replaces an expected month", async ({
  page,
}) => {
  await freshUser(page);
  const wallet = await prepareWallet(page);
  await apiPost(page, "/api/ledger/transactions", {
    title: "Assinatura",
    amount: "50.00",
    date: day(1).iso,
    category_id: wallet.category,
    instrument: wallet.card,
    is_fixed: true,
  });
  const csv = [
    "date,title,amount",
    `${day(2).iso},Assinatura Stream,52.00`,
    `${day(2).iso},Loja Azul 2/4,100.00`,
  ].join("\n");
  await page.goto("/transactions?month=all&w=import");
  const window = page.getByRole("dialog", { name: "Statement import" });
  await chooseValue(window.getByLabel("Account or card"), wallet.card);
  await window.getByLabel("File").evaluate((input: HTMLInputElement, text) => {
    const transfer = new DataTransfer();
    transfer.items.add(new File([text], "fatura.csv", { type: "text/csv" }));
    input.files = transfer.files;
  }, csv);
  await window.getByRole("button", { name: "Read the file" }).click();
  await window.getByRole("button", { name: "Read the rows" }).click();

  await expect(window.getByLabel("Decision for Assinatura Stream")).toHaveAttribute(
    "data-value",
    "EXPECTED",
  );
  await expect(window.getByLabel("Expected month: Assinatura Stream")).toContainText("R$ 50,00");
  await expect(window.getByText(/Installment 2 of 4/)).toBeVisible();
  await chooseValue(window.getByLabel("Decision for Loja Azul 2/4"), "PLAN");
  await expect(window.getByText("Records this installment and the 2 that are left.")).toBeVisible();
  await choose(window.getByLabel("Category: Loja Azul 2/4"), "Services");
  await window.getByRole("button", { name: "Confirm the import" }).click();
  await expect(window.getByText("2 rows were imported.")).toBeVisible();

  const entries: { title: string; amount: string; installments: number }[] = await page.evaluate(
    async () => (await (await fetch("/api/ledger/transactions")).json()).items,
  );
  expect(entries.map((item) => [item.title, item.amount, item.installments]).sort()).toEqual([
    ["Assinatura", "50.00", 1],
    ["Loja Azul", "300.00", 3],
  ]);
});
