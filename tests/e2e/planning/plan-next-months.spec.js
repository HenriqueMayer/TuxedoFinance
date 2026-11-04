// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Next months (planning:months), journey J6 of docs/v2/plan-area.md: the live
// baseline, what-if changes with the 350 ms preview, the native Recalculate
// and Save, phone cards and the per-account Check column. The server uses the
// real UTC date, so the exact J1-J7 numbers stay in the Django tests; this
// spec dates every what-if on the day after today, which is always in the
// first plan month.
const { test, expect } = require('@playwright/test');

const PASSWORD = 'Tuxedo-E2E-2026!';
const LONG_ACCOUNT = 'Checking with a deliberately long account name for mobile review';

async function post(page, path, fields) {
    const response = await page.request.get(path);
    const csrf = (await response.text()).match(/name="csrfmiddlewaretoken" value="([^"]+)"/)[1];
    const saved = await page.request.post(path, {form: {csrfmiddlewaretoken: csrf, ...fields},
        headers: {Referer: response.url()}, maxRedirects: 0});
    expect(saved.status(), await saved.text()).toBe(302);
}

async function seed(page, info, accounts = [[LONG_ACCOUNT, '1000']]) {
    const name = `months-${info.workerIndex}-${Date.now()}`;
    await post(page, '/accounts/signup/', {username: name, email: `${name}@example.test`, password1: PASSWORD, password2: PASSWORD});
    await post(page, '/banking/create/', {name: 'Planning bank with a deliberately long institution name for review'});
    const response = await page.request.get('/banking/accounts/create/');
    const bank = (await response.text()).match(/<option value="(\d+)"[^>]*>Planning bank/)[1];
    for (const [account, balance] of accounts) {
        await post(page, '/banking/accounts/create/', {bank, name: account, currency: 'BRL', opening_date: '2025-01-01',
            opening_balance: balance, pix_enabled: 'on', planning_enabled: 'on'});
    }
}

function utc(offsetDays = 0) {
    const value = new Date();
    value.setUTCDate(value.getUTCDate() + offsetDays);
    return value;
}
const iso = value => value.toISOString().slice(0, 10);
const dmy = value => iso(value).split('-').reverse().join('/');
const monthKey = value => iso(value).slice(0, 7);
const amount = text => new RegExp(text.replace(/[.,]/g, '[.,]'));

async function typeInto(locator, text) {
    // Real keyboard events: focus, clear and type each character.
    await locator.focus();
    await locator.press('ControlOrMeta+a');
    await locator.press('Backspace');
    await locator.pressSequentially(text);
}

function previews(page) {
    const seen = [];
    page.on('request', request => {
        if (request.method() === 'POST' && request.headers()['x-cash-preview'] === '1') seen.push(request);
    });
    return seen;
}

for (const theme of ['light', 'dark']) {
    test(`next months previews what-ifs after typing, keeps focus and saves a scenario (${theme})`, async ({page}, info) => {
        await page.addInitScript(value => localStorage.setItem('theme', value), theme);
        await seed(page, info);
        const first = monthKey(utc(1));
        const tomorrow = dmy(utc(1));
        const seen = previews(page);
        await page.goto('/planning/months/');
        const firstRow = page.locator(`[data-cash-month-row="${first}"]`);
        await expect(firstRow.locator('[data-col="opening"]')).toHaveText(amount('1.000,00'));
        await expect(firstRow.locator('[data-col="available"]')).toHaveText(amount('1.000,00'));
        await expect(page.locator('[data-whatif-count]')).toHaveText('What if: none');
        await expect(page.locator('#whatif-summary')).toContainText('No what-if change yet');

        await page.locator('#cash-sources > summary').press('Enter');
        await typeInto(page.locator('#id_months'), '2');
        await expect(page.locator('[data-cash-month-row]')).toHaveCount(2);
        const second = await page.locator('[data-cash-month-row]').nth(1).getAttribute('data-cash-month-row');

        await page.locator('#cash-incomes > summary').press('Enter');
        await typeInto(page.locator('#id_incomes-0-label'), 'Net salary');
        await typeInto(page.locator('#id_incomes-0-amount'), '2000');
        await typeInto(page.locator('#id_incomes-0-date'), tomorrow);
        await typeInto(page.locator(`#id_target_${first.replace('-', '_')}`), '1500');
        await page.locator('#cash-expenses > summary').press('Enter');
        await typeInto(page.locator('#id_expenses-0-label'), 'Extra software');
        await typeInto(page.locator('#id_expenses-0-amount'), '100');
        await typeInto(page.locator('#id_expenses-0-date'), tomorrow);
        await expect(firstRow.locator('[data-col="closing"]')).toHaveText(amount('1.400,00'));
        await expect(page.locator('#id_expenses-0-date')).toBeFocused();
        await page.locator('#cash-reserves > summary').press('Enter');
        await typeInto(page.locator('#id_reserves-0-label'), 'Emergency earmark');
        await typeInto(page.locator('#id_reserves-0-date'), tomorrow);
        // An incomplete row marks the results as out of date.
        await expect(page.locator('#cash-results')).toContainText('Results are out of date');
        // Several quick keystrokes produce one preview, 350 ms after the last one.
        await page.waitForTimeout(500);
        const before = seen.length;
        await page.locator('#id_reserves-0-amount').focus();
        await page.locator('#id_reserves-0-amount').pressSequentially('200', {delay: 40});
        await expect(firstRow.locator('[data-col="available"]')).toHaveText(amount('1.200,00'));
        await page.waitForTimeout(500);
        expect(seen.length - before).toBe(1);
        await expect(page.locator(`[data-cash-month-row="${second}"] [data-col="opening"]`)).toHaveText(amount('1.400,00'));
        await expect(page.locator('#id_reserves-0-amount')).toBeFocused();
        await expect(page.locator('#cash-reserves')).toHaveAttribute('open', '');
        await expect(page.locator('#cash-incomes')).toHaveAttribute('open', '');
        await expect(page.locator('#whatif-summary')).toContainText('→');
        await expect(firstRow.locator('[data-col="check"]')).toContainText('No daily check');
        await expect(page.locator('#cash-preview-status')).toHaveText('');

        // The native Recalculate button runs the same preview without leaving the page.
        const url = page.url();
        const recalculated = page.waitForRequest(request => request.headers()['x-cash-preview'] === '1');
        await page.getByRole('button', {name: 'Recalculate', exact: true}).press('Enter');
        await recalculated;
        expect(page.url()).toBe(url);
        await page.screenshot({path: info.outputPath(`months-whatif-desktop-${theme}.png`), fullPage: true});

        // Save needs a name; the error keeps every input.
        await page.getByRole('button', {name: 'Save scenario', exact: true}).press('Enter');
        await expect(page.locator('[data-form-error-summary]').first()).toBeVisible();
        await expect(page.locator('#id_reserves-0-amount')).toHaveValue('200');
        await page.screenshot({path: info.outputPath(`months-save-error-desktop-${theme}.png`), fullPage: true});
        await typeInto(page.locator('#id_name'), 'Quarter review with a deliberately long scenario name for the phone layout');
        await page.getByRole('button', {name: 'Save scenario', exact: true}).press('Enter');
        await expect(page).toHaveURL(/\/planning\/months\/scenarios\/\d+\/$/);
        await expect(page.locator('h1')).toContainText('Quarter review');
        await expect(page.locator(`[data-cash-month-row="${first}"] [data-col="available"]`)).toHaveText(amount('1.200,00'));
        await expect(page.getByRole('link', {name: 'Compare with current data'})).toBeVisible();

        // The live baseline did not change.
        await page.goto('/planning/months/');
        await expect(firstRow.locator('[data-col="available"]')).toHaveText(amount('1.000,00'));
        await page.setViewportSize({width: 390, height: 844});
        await expect(page.locator('.plan-months-table-wrap')).toBeHidden();
        await expect(page.locator(`[data-month-card="${first}"]`)).toBeVisible();
        expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
        await page.screenshot({path: info.outputPath(`months-phone-${theme}.png`), fullPage: true});
    });

    test(`next months shows invalid input in the results without moving focus (${theme})`, async ({page}, info) => {
        await page.addInitScript(value => localStorage.setItem('theme', value), theme);
        await seed(page, info);
        await page.goto('/planning/months/');
        await page.locator('#cash-expenses > summary').press('Enter');
        await typeInto(page.locator('#id_expenses-0-label'), 'Unfinished expense');
        await typeInto(page.locator('#id_expenses-0-date'), '12/');
        await expect(page.locator('#cash-results')).toContainText('Results are out of date');
        await expect(page.locator('#id_expenses-0-date')).toBeFocused();
        await expect(page.locator('#cash-expenses')).toHaveAttribute('open', '');
        const link = page.locator('#cash-results a[href="#id_expenses-0-date"]');
        await expect(link).toBeVisible();
        await page.screenshot({path: info.outputPath(`months-invalid-desktop-${theme}.png`), fullPage: true});
        await link.press('Enter');
        await expect(page.locator('#id_expenses-0-date')).toBeFocused();
        await page.setViewportSize({width: 390, height: 844});
        expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
        await page.screenshot({path: info.outputPath(`months-invalid-phone-${theme}.png`), fullPage: true});
    });
}

test('the Check column names the account that goes below zero, in English and Portuguese', async ({page}, info) => {
    await seed(page, info, [['Savings', '1000'], ['Checking', '0']]);
    const first = monthKey(utc(1));
    await page.goto('/planning/months/');
    await page.locator('#cash-expenses > summary').press('Enter');
    await typeInto(page.locator('#id_expenses-0-label'), 'Large repair');
    await typeInto(page.locator('#id_expenses-0-amount'), '1100');
    await typeInto(page.locator('#id_expenses-0-date'), dmy(utc(1)));
    // A what-if change without an account belongs to the account with the most cash.
    await expect(page.locator(`[data-cash-month-row="${first}"] [data-col="check"]`)).toContainText('Savings: below zero on');
    await expect(page.locator('[data-shortage-account]')).toContainText('Savings goes below zero on');
    // Help opens on keyboard focus and closes with Escape.
    const help = page.getByRole('button', {name: 'Explain Month by month'});
    await help.focus();
    await expect(page.locator('#months-table-help')).toBeVisible();
    await page.screenshot({path: info.outputPath('months-help-desktop.png')});
    await page.keyboard.press('Escape');
    await expect(page.locator('#months-table-help')).toBeHidden();
    for (const theme of ['light', 'dark']) {
        await page.context().addCookies([{name: 'django_language', value: 'pt-br', url: info.project.use.baseURL}]);
        await page.addInitScript(value => localStorage.setItem('theme', value), theme);
        await page.setViewportSize({width: 390, height: 844});
        await page.goto('/planning/months/');
        await expect(page.locator('h1')).not.toHaveText('Next months');
        expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
        await page.screenshot({path: info.outputPath(`months-phone-pt-br-${theme}.png`), fullPage: true});
    }
});

test('next months works with native forms and no JavaScript', async ({browser}, info) => {
    const context = await browser.newContext({javaScriptEnabled: false, viewport: {width: 390, height: 844}});
    try {
        const page = await context.newPage();
        await seed(page, info);
        const first = monthKey(utc(1));
        await page.goto('/planning/months/');
        await page.locator('#cash-expenses > summary').press('Enter');
        await page.locator('#id_expenses-0-label').fill('Native expense');
        await page.locator('#id_expenses-0-amount').fill('300');
        await page.locator('#id_expenses-0-date').fill(dmy(utc(1)));
        await page.getByRole('button', {name: 'Recalculate', exact: true}).press('Enter');
        await expect(page.locator(`[data-month-card="${first}"]`)).toContainText(amount('700,00'));
        await expect(page.locator('#id_expenses-0-label')).toHaveValue('Native expense');
        await page.locator('#cash-expenses button[value="add_expenses"]').press('Enter');
        await expect(page.locator('#id_expenses-1-label')).toHaveCount(1);
        await page.locator('#id_name').fill('Native scenario');
        await page.getByRole('button', {name: 'Save scenario', exact: true}).press('Enter');
        await expect(page).toHaveURL(/\/planning\/months\/scenarios\/\d+\/$/);
        await expect(page.locator('#id_expenses-0-label')).toHaveValue('Native expense');
        expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
        await page.screenshot({path: info.outputPath('months-nojs-phone.png'), fullPage: true});
    } finally { await context.close(); }
});
