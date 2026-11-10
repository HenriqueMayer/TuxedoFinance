// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// The Sheet tab (planning:sheet): spreadsheet keys, pasting, the live totals, the
// CLT row and the native fallback. The exact balances are in the Django tests.
const { test, expect } = require('@playwright/test');

const PASSWORD = 'Tuxedo-E2E-2026!';
const SHOTS = '.local/test-results/sheet';

async function post(request, path, fields) {
    const response = await request.get(path);
    const csrf = (await response.text()).match(/name="csrfmiddlewaretoken" value="([^"]+)"/)[1];
    const saved = await request.post(path, {form: {csrfmiddlewaretoken: csrf, ...fields},
        headers: {Referer: response.url()}, maxRedirects: 0});
    expect(saved.status(), await saved.text()).toBe(302);
}

async function seed(page, info) {
    const request = page.request;
    await page.context().addCookies([{name: 'django_language', value: 'en', url: info.project.use.baseURL}]);
    const name = `sheet-${info.workerIndex}-${Date.now()}`;
    await post(request, '/accounts/signup/', {username: name, email: `${name}@example.test`, password1: PASSWORD, password2: PASSWORD});
    await post(request, '/banking/create/', {name: 'Sheet bank'});
    const response = await request.get('/banking/accounts/create/');
    const bank = (await response.text()).match(/<option value="(\d+)"[^>]*>Sheet bank/)[1];
    await post(request, '/banking/accounts/create/', {bank, name: 'Checking', currency: 'BRL', opening_date: '2025-01-01',
        opening_balance: '1000', pix_enabled: 'on', planning_enabled: 'on'});
}

async function addExpense(page, label = 'Rent') {
    await page.getByRole('button', {name: 'Add row'}).last().click();
    await page.waitForLoadState();
    const row = page.locator('[data-sheet-section="expense"] [data-sheet-row]').last();
    await row.locator('.sheet-label-input').fill(label);
    return row;
}

const closing = page => page.locator('[data-total="closing"]');

test('typing moves every later balance, and the keys work like a spreadsheet', async ({page}, info) => {
    await seed(page, info);
    await page.goto('/planning/sheet/');
    const row = await addExpense(page);
    const cells = row.locator('[data-sheet-cell]');
    await expect(closing(page).nth(5)).toHaveText('1.000,00');
    await cells.nth(1).click();
    await page.keyboard.type('200');
    await expect(closing(page).nth(5)).toHaveText('800,00');
    await expect(closing(page).first()).toHaveText('1.000,00');
    await expect(cells.nth(1)).toBeFocused();
    await expect(cells.nth(1).locator('xpath=..')).toHaveClass(/is-changed/);
    await page.keyboard.press('ArrowRight');
    await expect(cells.nth(2)).toBeFocused();
    await page.keyboard.press('ArrowLeft');
    await expect(cells.nth(1)).toBeFocused();
    await page.keyboard.press('Escape');
    await expect(cells.nth(1)).toHaveValue('');
    await expect(closing(page).nth(5)).toHaveText('1.000,00');
    await cells.nth(0).click();
    await page.keyboard.type('10');
    await page.getByRole('button', {name: 'Repeat in following months'}).click();
    await expect(cells.nth(5)).toHaveValue('10');
    await expect(closing(page).nth(5)).toHaveText('940,00');
});

test('a block pasted from a spreadsheet fills the cells', async ({page}, info) => {
    await seed(page, info);
    await page.goto('/planning/sheet/');
    const row = await addExpense(page);
    await row.locator('[data-sheet-cell]').first().evaluate(input => {
        const clipboardData = new DataTransfer();
        clipboardData.setData('text', '100,50\t1.000,00\t50\n');
        input.dispatchEvent(new ClipboardEvent('paste', {clipboardData, bubbles: true, cancelable: true}));
    });
    await expect(row.locator('[data-sheet-cell]').nth(2)).toHaveValue('50');
    await expect(closing(page).nth(2)).toHaveText('-150,50');
    await expect(closing(page).nth(2)).toHaveClass(/is-negative/);
});

test('the CLT row shows the net and feeds the months', async ({page}, info) => {
    await seed(page, info);
    await page.goto('/planning/sheet/');
    await page.getByRole('button', {name: 'Add CLT salary'}).click();
    await page.waitForLoadState();
    await page.getByLabel('Gross salary').fill('8000');
    await expect(page.locator('[data-sheet-clt-result]')).toContainText('Net 6.');
    const cells = page.locator('[data-sheet-section="income"] [data-sheet-row] [data-sheet-cell]');
    await expect(cells.nth(3)).not.toHaveValue('');
    await expect(closing(page).first()).not.toHaveText('1.000,00');
});

test('an invalid value is reported and Save stays on the page', async ({page}, info) => {
    await seed(page, info);
    await page.goto('/planning/sheet/');
    const row = await addExpense(page);
    await row.locator('[data-sheet-cell]').first().fill('abc');
    await expect(page.locator('[data-sheet-errors]')).toContainText('enter a valid amount');
    await page.getByLabel('Simulation name').fill('Broken');
    await page.getByRole('button', {name: 'Save simulation'}).click();
    await expect(page.locator('[data-sheet-errors]')).toBeVisible();
    await expect(page.locator('[data-sheet-saved]')).toHaveCount(0);
});

test.describe('without JavaScript', () => {
    test.use({javaScriptEnabled: false});

    test('Recalculate updates the balance and Save keeps the simulation', async ({page}, info) => {
        await seed(page, info);
        await page.goto('/planning/sheet/');
        await page.getByRole('button', {name: 'Add row'}).last().click();
        const row = page.locator('[data-sheet-section="expense"] [data-sheet-row]').last();
        await row.locator('.sheet-label-input').fill('Trip');
        await row.locator('[data-sheet-cell]').nth(1).fill('300');
        await page.getByRole('button', {name: 'Recalculate'}).click();
        await expect(closing(page).nth(5)).toHaveText('700,00');
        await page.getByLabel('Simulation name').fill('Trip plan');
        await page.getByRole('button', {name: 'Save simulation'}).click();
        await expect(page.locator('[data-sheet-saved]')).toContainText('Trip plan');
        await expect(closing(page).nth(5)).toHaveText('700,00');
    });
});

for (const [label, width, height] of [['desktop', 1440, 900], ['phone', 390, 844]]) {
    for (const scheme of ['light', 'dark']) {
        test(`layout fits (${label}, ${scheme})`, async ({page}, info) => {
            await page.setViewportSize({width, height});
            await page.emulateMedia({colorScheme: scheme});
            await page.addInitScript(value => localStorage.setItem('theme', value), scheme);
            await seed(page, info);
            await page.goto('/planning/sheet/');
            await page.getByRole('button', {name: 'Add CLT salary'}).click();
            await page.waitForLoadState();
            await page.getByLabel('Gross salary').fill('8000');
            await expect(page.locator('[data-sheet-clt-result]')).toContainText('Net');
            const row = await addExpense(page, 'A deliberately long expense name that must wrap in the first column');
            await row.locator('[data-sheet-cell]').first().fill('1500');
            await expect(page.locator('[data-total="expense"]').first()).toHaveText('1.500,00');
            const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
            expect(overflow).toBeLessThanOrEqual(0);
            await page.screenshot({path: `${SHOTS}-${label}-${scheme}.png`, fullPage: true});
        });
    }
}
