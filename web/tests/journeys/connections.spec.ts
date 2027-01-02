import { expect, type Locator, type Page } from "@playwright/test";
import { apiPost, choose, freshUser, prepareWallet, test } from "./support";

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
  await banks.getByRole("link", { name: /^Review all \d+ rows$/ }).click();
  await expect(page.getByRole("dialog", { name: "Bank review" })).toBeVisible();
});

test("the help of a service says where each value to paste comes from", async ({ page }) => {
  await freshUser(page);
  await page.goto("/?w=connections");
  const window = page.getByRole("dialog", { name: "Bank connections" });
  await choose(window.getByLabel("Service"), "Pluggy Passport");
  const secret = window.getByText("The Client Secret of API access.", { exact: false });
  await expect(secret).toBeHidden();

  await window.getByText("Help: what to copy and paste").click();
  await expect(secret).toBeVisible();
  // The word itemId is only the name of the code: the help and the field say it.
  await expect(window.getByText(/word itemId is only the name/)).toBeVisible();
  await expect(window.getByLabel("itemId of the bank")).toHaveAccessibleDescription(
    /without the word itemId/,
  );
  for (const name of [/API access in the menu/, /Client ID, Generate new secret and itemId/]) {
    const picture = window.getByRole("img", { name });
    await picture.scrollIntoViewIfNeeded();
    await expect
      .poll(() => picture.evaluate((image: HTMLImageElement) => image.naturalWidth))
      .toBeGreaterThan(400);
  }
  await expect(window.getByRole("link", { name: "Open Pluggy Passport" })).toHaveAttribute(
    "href",
    "https://passport.pluggy.ai/",
  );
});

/** Connect an invented bank in the open window. The first one has the key. */
async function connectBank(window: Locator, name: string, first: boolean) {
  if (first) await window.getByLabel("Key", { exact: true }).fill("right");
  else await window.getByRole("button", { name: "Connect another bank" }).click();
  await window.getByLabel("Name of the bank").fill(name);
  await window.getByLabel("Current password").fill("journey-passphrase-42");
  await window.getByRole("button", { name: "Connect", exact: true }).click();
  await expect(window.getByText(`${name} is connected`)).toBeVisible();
}

test("a new owner connects banks and creates what they need after a preview", async ({ page }) => {
  await freshUser(page);
  // One small button, not a card across the page.
  const invite = page.getByRole("link", { name: "New here? Start here", exact: true });
  expect((await invite.boundingBox())?.width).toBeLessThan(260);
  await invite.click();
  const start = page.getByRole("dialog", { name: "Start here" });
  await connectBank(start, "Banco Azul", true);
  await connectBank(start, "Banco Verde", false);
  await start.getByRole("link", { name: "See what will be created" }).click();

  const setup = page.getByRole("dialog", { name: "Create accounts and cards" });
  const account = setup.getByRole("region", { name: "Banco Azul · Conta corrente" });
  const card = setup.getByRole("region", { name: "Banco Azul · Cartão Platinum" });
  // 3150.10 today, without the salary, the rent and the market of the last days.
  await expect(account.getByLabel("Opening balance")).toHaveValue("286,50");
  await expect(card.getByLabel("Due day")).toHaveValue("5");
  await expect(card.getByLabel("Closing day")).toHaveValue("");

  // Another name is only a name; another balance is a critical change.
  await account.getByLabel("Account name").fill("Dia a dia");
  await expect(account.getByText("Conta corrente → Dia a dia")).toBeVisible();
  await expect(account.getByText("Critical change")).toHaveCount(0);
  await account.getByLabel("Opening balance").fill("300");
  await expect(account.getByText("Critical change")).toBeVisible();
  await account
    .getByRole("status")
    .filter({ hasText: "Critical change" })
    .getByRole("button", { name: "Use the value of the bank" })
    .click();
  await expect(account.getByText("Critical change")).toHaveCount(0);

  // The other bank stays out, and a missing day is asked for.
  for (const name of ["Conta corrente", "Cartão Platinum"]) {
    await setup
      .getByRole("region", { name: `Banco Verde · ${name}` })
      .getByRole("button", { name: "Do not create" })
      .click();
  }
  await setup.getByRole("button", { name: "Create 2 and connect" }).click();
  await expect(card.getByLabel("Closing day")).toHaveAttribute("aria-invalid", "true");
  await card.getByLabel("Closing day").fill("28");
  await setup.getByRole("button", { name: "Create 2 and connect" }).click();

  const window = page.getByRole("dialog", { name: "Bank connections" });
  await expect(window.getByText("Goes to Banco Azul · Dia a dia")).toBeVisible();
  await expect(window.getByText("Goes to Banco Azul · Cartão Platinum")).toBeVisible();
  await window.getByRole("button", { name: "Refresh bank data" }).click();
  await expect(window.getByRole("link", { name: "Review 3 rows" })).toHaveCount(2);

  // The bank suggests a category that the owner has. The choice of the owner replaces it.
  await window.getByRole("link", { name: "Review 3 rows" }).first().click();
  const review = page.getByRole("dialog", { name: "Statement import" });
  const category = review.getByLabel("Category: Mercado Azul");
  await expect(category).toContainText("Groceries");
  await expect(review.getByText("Category suggested by the bank")).toHaveCount(1);
  await expect(review.getByText("2 rows wait for a decision.")).toBeVisible();
  await choose(category, "Services");
  await expect(review.getByText("Category suggested by the bank")).toHaveCount(0);

  await page.goto("/");
  await expect(page.getByRole("button", { name: "Refresh bank data" })).toBeVisible();
  await expect(page.getByRole("link", { name: /New here\?/ })).toHaveCount(0);
});

test("a bank without an account here leads to its creation", async ({ page }) => {
  await freshUser(page);
  await page.goto("/?w=start");
  await connectBank(page.getByRole("dialog", { name: "Start here" }), "Banco Azul", true);
  await page.goto("/?w=connections");
  const window = page.getByRole("dialog", { name: "Bank connections" });
  await expect(window.getByRole("button", { name: "Refresh bank data" })).toBeDisabled();
  await window.getByRole("button", { name: "Choose the account of Cartão Platinum" }).click();
  await expect(window.getByText("There is no card here yet.")).toBeVisible();
  await window.getByRole("link", { name: "Create this card" }).click();
  // The account that pays the card comes with it.
  await expect(page.getByRole("button", { name: "Create 2 and connect" })).toBeVisible();
});

/** Two linked banks, and the answers of the server that a journey changes. */
async function twoLinkedBanks(page: Page) {
  await freshUser(page);
  await page.goto("/?w=start");
  const start = page.getByRole("dialog", { name: "Start here" });
  await connectBank(start, "Banco Azul", true);
  await connectBank(start, "Banco Verde", false);
  const ids = await page.evaluate(async () => {
    const state = await (await fetch("/api/connections")).json();
    return state.connections.map(
      (bank: { accounts: { id: number; kind: string }[] }) =>
        bank.accounts.find((item) => item.kind === "ACCOUNT")?.id,
    ) as number[];
  });
  await apiPost(page, "/api/connections/setup", {
    since: "2026-10-20",
    accounts: ids.map((id, index) => ({
      linked_id: id,
      bank_name: `Banco ${index}`,
      name: "Conta",
      opening_balance: "0",
    })),
  });
  await page.goto("/");
  return page.getByRole("region", { name: "Bank connections" });
}

test("a bank that cannot be read does not stop the next one", async ({ page }) => {
  const banks = await twoLinkedBanks(page);
  let reads = 0;
  await page.route("**/api/connections/*/read", (route) => {
    reads += 1;
    return reads === 1 ? route.abort() : route.continue();
  });
  await banks.getByRole("button", { name: "Refresh bank data" }).click();
  await expect(banks.getByText("Could not read Banco Azul. Try again.")).toBeVisible();
  await expect(banks.getByText(/Last complete read/)).toHaveCount(1);
  await expect(banks.getByRole("link", { name: "Review all 3 rows" })).toHaveCount(1);
});

test("an amount that the bank changed is said, and not that nothing is new", async ({ page }) => {
  const banks = await twoLinkedBanks(page);
  const row = { id: 1, import_id: 1, account_name: "Conta", date: "2026-11-01" };
  await page.route(/\/api\/connections(\/\d+\/read)?$/, async (route) => {
    const state = await (await route.fetch()).json();
    for (const bank of state.connections) for (const item of bank.accounts) item.reviews = [];
    state.changed = [{ ...row, description: "Mercado", amount: "-10.00", bank_amount: "-12.00" }];
    await route.fulfill({ json: state });
  });
  await banks.getByRole("button", { name: "Refresh bank data" }).click();
  await expect(banks.getByText(/Last complete read/)).toHaveCount(2);
  await expect(banks.getByText(/Nothing new to review/)).toHaveCount(0);
  await banks.getByRole("link", { name: "1 amount changed by the bank" }).click();
  await expect(page.getByRole("heading", { name: "Changed by the bank" })).toBeVisible();
});

test("several banks are connected with one password, and a refused one stays", async ({ page }) => {
  await freshUser(page);
  await page.goto("/?w=start");
  const start = page.getByRole("dialog", { name: "Start here" });
  await start.getByLabel("Key", { exact: true }).fill("right");
  await start.getByRole("button", { name: "Add another bank" }).click();
  await start.getByRole("button", { name: "Add another bank" }).click();
  // A line that is not needed leaves, and the others keep their text.
  const bank = (number: number) => start.getByRole("group", { name: `Bank ${number}` });
  await bank(1).getByLabel("Name of the bank").fill("Banco Azul");
  await bank(3).getByLabel("Name of the bank").fill("Banco Azul");
  await bank(2).getByRole("button", { name: "Remove bank 2" }).click();
  await expect(bank(3)).toHaveCount(0);
  await expect(bank(2).getByLabel("Name of the bank")).toHaveValue("Banco Azul");
  await start.getByLabel("Current password").fill("journey-passphrase-42");
  await start.getByRole("button", { name: "Connect", exact: true }).click();

  // The same bank twice: the first is connected, and the second says why it is not.
  await expect(start.getByText("Banco Azul is connected")).toBeVisible();
  await expect(start.getByText("This bank is already connected.")).toBeVisible();
  const name = start.getByLabel("Name of the bank");
  await expect(name).toHaveCount(1);
  await expect(name).toHaveValue("Banco Azul");
  await name.fill("Banco Verde");
  await start.getByRole("button", { name: "Connect", exact: true }).click();
  await expect(start.getByText("Banco Verde is connected")).toBeVisible();
  await expect(name).toHaveCount(0);
});

test("the creation can always be finished", async ({ page }) => {
  await freshUser(page);
  await page.goto("/?w=start");
  const start = page.getByRole("dialog", { name: "Start here" });
  await connectBank(start, "Banco Azul", true);
  await start.getByRole("link", { name: "See what will be created" }).click();
  const setup = page.getByRole("dialog", { name: "Create accounts and cards" });
  // Every line starts included, and no button of a line says that it creates.
  await expect(setup.getByText("It will be created.")).toHaveCount(2);
  await expect(setup.getByRole("button", { name: "Create", exact: true })).toHaveCount(0);
  for (const _line of [1, 2]) {
    await setup.getByRole("button", { name: "Do not create" }).first().click();
  }
  await setup.getByRole("button", { name: "Create and connect" }).click();
  await expect(setup.getByText("Include at least one account or card.")).toBeVisible();
  for (const _line of [1, 2]) {
    await setup.getByRole("button", { name: "Include", exact: true }).first().click();
  }
  await expect(setup.getByText("Include at least one account or card.")).toHaveCount(0);
  await setup.getByLabel("Closing day").fill("28");
  await setup.getByRole("button", { name: "Create 2 and connect" }).click();
  await expect(page.getByText("Goes to Banco Azul · Conta corrente")).toBeVisible();
});

test("a typed password can be seen and hidden again", async ({ page }) => {
  await page.goto("/login");
  const password = page.getByLabel("Password", { exact: true });
  await password.fill("journey-passphrase-42");
  await expect(password).toHaveAttribute("type", "password");
  await page.getByRole("button", { name: "Show the typed text" }).click();
  await expect(password).toHaveAttribute("type", "text");
  await expect(password).toHaveValue("journey-passphrase-42");
  await page.getByRole("button", { name: "Hide the typed text" }).click();
  await expect(password).toHaveAttribute("type", "password");
});

test("a review opens above the banks, makes a category and returns", async ({ page }) => {
  const banks = await twoLinkedBanks(page);
  await banks.getByRole("button", { name: "Refresh bank data" }).click();
  await expect(banks.getByText(/Last complete read/)).toHaveCount(2);

  await page.goto("/?w=connections");
  const window = page.getByRole("dialog", { name: "Bank connections" });
  await window.getByRole("link", { name: "Review 3 rows" }).last().click();
  const review = page.getByRole("dialog", { name: "Statement import" });
  await expect(page).toHaveURL(/w=connections&w2=import/);
  // It floats: the page is still around it.
  const width = page.viewportSize()?.width ?? 0;
  expect((await review.boundingBox())?.width).toBeLessThan(width - 100);

  // A name that the list does not have becomes a category, and the choice of the row.
  await choose(review.getByLabel("Decision for Aluguel"), "Create an entry");
  const category = review.getByLabel("Category: Aluguel");
  await category.click();
  await page.keyboard.type("Moradia");
  await page.getByRole("option", { name: "Create “Moradia”" }).click();
  await expect(review.getByLabel("New category")).toHaveValue("Moradia");
  await review.getByRole("button", { name: "Create", exact: true }).click();
  await expect(category).toContainText("Moradia");

  // The next one goes inside it.
  await category.click();
  await page.getByRole("option", { name: "New category" }).click();
  await review.getByLabel("New category").fill("Aluguel da casa");
  await choose(review.getByLabel("Inside"), "Moradia");
  await review.getByRole("button", { name: "Create", exact: true }).click();
  await expect(category).toContainText("Moradia › Aluguel da casa");

  await review.getByRole("button", { name: "Skip the rows without a decision" }).click();
  await review.getByRole("button", { name: "Confirm the import" }).click();
  await review.getByRole("button", { name: "Done" }).click();
  await expect(review).toHaveCount(0);
  await expect(window).toBeVisible();
  // The window behind already knows that one review ended.
  await expect(window.getByRole("link", { name: "Review 3 rows" })).toHaveCount(1);
});
