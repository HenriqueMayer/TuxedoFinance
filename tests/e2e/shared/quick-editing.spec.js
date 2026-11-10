// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Quick add, the edit of one row, the investment value field and the account
// check. Exact amounts and the refusal rules are in the Django tests.
const { test, expect } = require('@playwright/test');

const PASSWORD = 'Tuxedo-E2E-2026!';
const SHOTS = '.local/test-results/quick';

async function post(request, path, fields) {
    const response = await request.get(path);
    const csrf = (await response.text()).match(/name="csrfmiddlewaretoken" value="([^"]+)"/)[1];
    const saved = await request.post(path, {form: {csrfmiddlewaretoken: csrf, ...fields},
        headers: {Referer: response.url()}, maxRedirects: 0});
    expect(saved.status(), await saved.text()).toBe(302);
}

async function seed(page, info, theme = 'light') {
    const request = page.request;
    await page.addInitScript(value => localStorage.setItem('theme', value), theme);
    await page.context().addCookies([{name: 'django_language', value: 'en', url: info.project.use.baseURL}]);
    const name = `quick-${info.workerIndex}-${Date.now()}`;
    await post(request, '/accounts/signup/', {username: name, email: `${name}@example.test`, password1: PASSWORD, password2: PASSWORD});
    await post(request, '/banking/create/', {name: 'Quick bank'});
    const response = await request.get('/banking/accounts/create/');
    const bank = (await response.text()).match(/<option value="(\d+)"[^>]*>Quick bank/)[1];
    await post(request, '/banking/accounts/create/', {bank, name: 'Checking', currency: 'BRL', opening_date: '2025-01-01',
        opening_balance: '1000', pix_enabled: 'on', planning_enabled: 'on'});
}

async function expectNoScroll(page) {
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
}

async function chooseCategory(page, name) {
    const search = page.locator('#transaction-quick-add [data-search-select-input], #transaction-quick-add input[role="combobox"]').first();
    await search.fill(name);
    await search.press('ArrowDown');
    await search.press('Enter');
}

async function quickAdd(page, title, amount) {
    await page.locator('#quick_title').fill(title);
    await page.locator('#quick_amount').fill(amount);
    await chooseCategory(page, 'Groceries');
    await page.locator('#quick_instrument').selectOption({label: 'Checking · Quick bank (BRL)'});
    await page.locator('#transaction-quick-add').getByRole('button', {name: 'Save', exact: true}).click();
    await expect(page.locator('[data-quick-saved]')).toContainText(title);
}

for (const [width, theme] of [[1440, 'light'], [390, 'dark']]) {
    test(`quick add stays on the list and a row edits in place (${width}, ${theme})`, async ({page}, info) => {
        await page.setViewportSize({width, height: 800});
        await seed(page, info, theme);
        await page.goto('/transactions/');
        const panel = page.locator('#transaction-quick-add');
        if (width < 640) {
            await expect(panel).not.toHaveAttribute('open', '');
            await panel.locator('summary').click();
        }
        await quickAdd(page, 'Market', '40.00');
        await expect(page.locator('#quick_title')).toBeFocused();
        await expect(page.locator('#quick_title')).toHaveValue('');
        await expect(page).toHaveURL(/\/transactions\/$/);
        const row = page.locator('#transaction-results li').filter({hasText: 'Market'});
        await expect(row).toBeVisible();
        await expectNoScroll(page);
        await page.screenshot({path: `${SHOTS}-transactions-${width}-${theme}.png`, fullPage: true});

        await row.getByRole('link', {name: 'Edit', exact: true}).click();
        const title = page.locator('form[data-row-edit] input[name="title"]');
        await expect(title).toBeFocused();
        await page.screenshot({path: `${SHOTS}-row-${width}-${theme}.png`, fullPage: true});
        await title.fill('');
        await page.locator('form[data-row-edit]').getByRole('button', {name: 'Save', exact: true}).click();
        await expect(page.locator('form[data-row-edit] [aria-invalid="true"]').first()).toBeVisible();
        await page.locator('form[data-row-edit] input[name="title"]').fill('Farmers market');
        await page.locator('form[data-row-edit] input[name="title"]').press('Enter');
        const saved = page.locator('#transaction-results li').filter({hasText: 'Farmers market'});
        await expect(saved.getByRole('link', {name: 'Edit', exact: true})).toBeFocused();
        await expect(page).toHaveURL(/\/transactions\/$/);

        await saved.getByRole('link', {name: 'Edit', exact: true}).press('Enter');
        await expect(page.locator('form[data-row-edit] input[name="title"]')).toBeFocused();
        await page.keyboard.press('Escape');
        await expect(page.locator('form[data-row-edit]')).toHaveCount(0);
        await expect(saved.getByRole('link', {name: 'Edit', exact: true})).toBeFocused();
    });
}

test('more options opens the full form with the typed values', async ({page}, info) => {
    await seed(page, info);
    await page.goto('/transactions/');
    await page.locator('#quick_title').fill('Carry me');
    await page.locator('#quick_amount').fill('12.00');
    await page.locator('#transaction-quick-add').getByRole('button', {name: 'More options'}).click();
    await expect(page.locator('#id_title')).toHaveValue('Carry me');
    await expect(page.locator('#id_amount')).toHaveValue('12.00');
});

test('quick add and the row work without JavaScript', async ({browser}, info) => {
    const context = await browser.newContext({baseURL: info.project.use.baseURL, javaScriptEnabled: false});
    const page = await context.newPage();
    await seed(page, info);
    await page.goto('/transactions/');
    await page.locator('#quick_title').fill('Native');
    await page.locator('#quick_amount').fill('5.00');
    await page.locator('#quick_category').selectOption({label: 'Groceries'});
    await page.locator('#quick_instrument').selectOption({label: 'Checking · Quick bank (BRL)'});
    await page.locator('#transaction-quick-add').getByRole('button', {name: 'Save', exact: true}).click();
    const row = page.locator('#transaction-results li').filter({hasText: 'Native'});
    await expect(row).toBeVisible();
    await row.getByRole('link', {name: 'Edit', exact: true}).click();
    await expect(page.locator('#id_title')).toHaveValue('Native');
    await context.close();
});

async function seedPosition(page) {
    await post(page.request, '/investments/add/', {new_institution: 'on', institution_name: 'Broker', name: 'Reserve',
        valuation_mode: 'MONETARY', currency: 'BRL', opening_date: '2025-01-01', opening_balance: '500.00', purpose: 'INVESTMENT'});
}

for (const [width, theme] of [[1440, 'light'], [390, 'dark']]) {
    test(`investment value and account check in the list (${width}, ${theme})`, async ({page}, info) => {
        await page.setViewportSize({width, height: 800});
        await seed(page, info, theme);
        await seedPosition(page);
        await page.goto('/investments/');
        const row = page.locator('.investment-position-row:visible').filter({hasText: 'Reserve'});
        const field = row.locator('input[name="value"]');
        await expect(field).toHaveValue('500.00');
        await field.fill('450');
        await field.press('Enter');
        await expect(row.locator('[data-position-value-error]')).toContainText('withdrawal');
        await expect(row.locator('input[name="value"]')).toBeFocused();
        await row.locator('input[name="value"]').fill('550');
        await row.locator('input[name="value"]').press('Enter');
        await expect(page.locator('#investment-total')).toContainText('550,00');
        await expect(page.locator('.investment-position-row:visible').filter({hasText: 'Reserve'}).locator('input[name="value"]')).toBeFocused();
        await row.locator('summary').click();
        await expect(row.getByRole('link', {name: 'Contribute'})).toBeVisible();
        await expectNoScroll(page);
        await page.screenshot({path: `${SHOTS}-investments-${width}-${theme}.png`, fullPage: true});

        await page.goto('/banking/');
        const account = page.locator('[data-bank-account]').filter({hasText: 'Checking'});
        await expect(account).toContainText('1.000,00');
        await expectNoScroll(page);
        await page.screenshot({path: `${SHOTS}-accounts-${width}-${theme}.png`, fullPage: true});
        await account.locator('input[name="statement_balance"]').fill('1100');
        await account.getByRole('button', {name: 'Check', exact: true}).click();
        await expect(page).toHaveURL(/reconciliation/);
        await expect(page.getByRole('link', {name: /adjust/i}).first()).toBeVisible();
    });
}
