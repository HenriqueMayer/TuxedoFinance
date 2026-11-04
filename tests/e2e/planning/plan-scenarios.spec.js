// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Saved scenarios of Next months, journey J7 of docs/v2/plan-area.md: replace
// the recorded salary from the third plan month with an explicit selection,
// save, reopen, compare with current data, refuse a stale save from another
// tab (HTTP 409, inputs kept) and delete with a confirmation. The calculators
// fill Next months only through a GET link. Exact amounts of J7 are in the
// Django tests; the server here uses the real UTC date.
const { execFileSync } = require('node:child_process');
const path = require('node:path');
const { test, expect } = require('@playwright/test');
const {projectRoot} = require('../helpers/paths');

// Only the repository runner supplies an owned disposable database (see shared/demo-data.spec.js).
const isolated = path.basename(process.env.TUXEDO_DATA_DIR || '').startsWith('tuxedo-e2e-');

const PASSWORD = 'Tuxedo-E2E-2026!';
const LONG_NAME = 'Raise from the third month with a deliberately long scenario name for review';

async function post(page, path, fields) {
    const response = await page.request.get(path);
    const csrf = (await response.text()).match(/name="csrfmiddlewaretoken" value="([^"]+)"/)[1];
    const saved = await page.request.post(path, {form: {csrfmiddlewaretoken: csrf, ...fields},
        headers: {Referer: response.url()}, maxRedirects: 0});
    expect(saved.status(), await saved.text()).toBe(302);
    return saved;
}

function utc(offsetDays = 0) {
    const value = new Date();
    value.setUTCDate(value.getUTCDate() + offsetDays);
    return value;
}
const iso = value => value.toISOString().slice(0, 10);
function monthStart(offset) {
    const base = utc(1);
    return new Date(Date.UTC(base.getUTCFullYear(), base.getUTCMonth() + offset, 1));
}
const amount = text => new RegExp(`^\\s*${text.replace('+', '\\+').replace(/[.,]/g, '[.,]')}\\s*$`);

async function seed(page, info) {
    const name = `scenarios-${info.workerIndex}-${Date.now()}`;
    await post(page, '/accounts/signup/', {username: name, email: `${name}@example.test`, password1: PASSWORD, password2: PASSWORD});
    await post(page, '/banking/create/', {name: 'Scenario bank'});
    const response = await page.request.get('/banking/accounts/create/');
    const bank = (await response.text()).match(/<option value="(\d+)"[^>]*>Scenario bank/)[1];
    await post(page, '/banking/accounts/create/', {bank, name: 'Checking', currency: 'BRL', opening_date: '2025-01-01',
        opening_balance: '1000', pix_enabled: 'on', planning_enabled: 'on'});
    await post(page, '/categories/create/', {name: 'Salary J7', transaction_type: 'INCOME'});
    await page.goto('/transactions/create/');
    const account = await page.locator('#id_bank_account option').last().getAttribute('value');
    const category = await page.locator('#id_category option').filter({hasText: /^Salary J7$/}).getAttribute('value');
    // A recorded fixed salary on day 5 of each month, from the month before the plan.
    const first = monthStart(-1);
    await post(page, '/transactions/create/', {title: 'Salary', category, amount: '6000.00', transaction_type: 'INCOME',
        payment_channel: 'ACCOUNT', bank_account: account, date: `${iso(first).slice(0, 8)}05`, installments: '1',
        is_fixed: 'on'});
}

async function typeInto(locator, text) {
    await locator.focus();
    await locator.press('ControlOrMeta+a');
    await locator.press('Backspace');
    await locator.pressSequentially(text);
}

async function saveRaise(page) {
    await page.goto('/planning/months/');
    await page.locator('#cash-sources > summary').press('Enter');
    await typeInto(page.locator('#id_months'), '4');
    await expect(page.locator('[data-cash-month-row]')).toHaveCount(4);
    const keys = await page.locator('[data-cash-month-row]').evaluateAll(rows => rows.map(row => row.dataset.cashMonthRow));
    await page.locator('#cash-incomes > summary').press('Enter');
    await typeInto(page.locator('#id_incomes-0-label'), 'New salary');
    await typeInto(page.locator('#id_incomes-0-amount'), '6500');
    const third = monthStart(2);
    await typeInto(page.locator('#id_incomes-0-date'), `05/${iso(third).slice(5, 7)}/${iso(third).slice(0, 4)}`);
    await page.locator('#id_incomes-0-recurrence').focus();
    await page.locator('#id_incomes-0-recurrence').selectOption('monthly');
    // Explicit selection of each recorded salary to replace.
    // The shared multiple choice: type to filter, Tab to the checkbox, Space to select.
    const search = page.getByRole('searchbox', {name: 'Recorded income to replace'});
    for (const key of keys.slice(2)) {
        const label = `Salary · ${key}-05 · BRL 6000.00`;
        await typeInto(search, `${key}-05`);
        await search.press('Tab');
        await expect(page.getByRole('checkbox', {name: label})).toBeFocused();
        await page.keyboard.press('Space');
        await expect(page.getByRole('checkbox', {name: label})).toBeChecked();
    }
    for (const [index, key] of keys.entries()) {
        await expect(page.locator(`[data-cash-month-row="${key}"] [data-col="change"]`))
            .toHaveText(amount(index < 2 ? '0,00' : '+500,00'));
    }
    await expect(page.locator('[data-whatif-count]')).toHaveText('What if: 1 change');
    await typeInto(page.locator('#id_name'), LONG_NAME);
    await page.getByRole('button', {name: 'Save scenario', exact: true}).press('Enter');
    await expect(page).toHaveURL(/\/planning\/months\/scenarios\/\d+\/$/);
    return keys;
}

test('a saved what-if scenario reopens, compares with current data and refuses a stale save', async ({page, context}, info) => {
    await seed(page, info);
    const keys = await saveRaise(page);
    const detail = page.url();
    await expect(page.locator('h1')).toHaveText(LONG_NAME);
    await expect(page.locator('[data-cash-captured-at]')).toBeVisible();
    await expect(page.locator(`[data-cash-month-row="${keys[3]}"] [data-col="change"]`)).toHaveText(amount('+500,00'));

    // The baseline did not change.
    await page.goto('/planning/months/');
    await expect(page.locator('[data-whatif-count]')).toHaveText('What if: none');

    // The list opens the scenario and its comparison; the comparison writes nothing.
    await page.goto('/planning/months/scenarios/');
    await expect(page.locator('[data-scenario-row]')).toHaveCount(1);
    await page.getByRole('link', {name: `Compare with current data · ${LONG_NAME}`}).press('Enter');
    await expect(page).toHaveURL(/\/compare\/$/);
    await expect(page.locator('[data-compare-no-changes]')).toBeVisible();
    await expect(page.locator(`[data-compare-month="${keys[0]}"]`)).toBeVisible();
    await page.getByRole('button', {name: 'Use current data'}).press('Enter');
    await expect(page.locator('[data-plan-notice]')).toContainText('Current data applied.');
    await page.getByRole('link', {name: 'Cancel'}).press('Enter');
    await expect(page).toHaveURL(detail);

    // Another tab still has revision 1: its save is refused and keeps the inputs.
    const other = await context.newPage();
    await other.goto(detail);
    await typeInto(page.locator('#id_name'), 'Renamed in the first tab');
    await page.getByRole('button', {name: 'Save scenario', exact: true}).press('Enter');
    await expect(page.locator('h1')).toHaveText('Renamed in the first tab');
    await typeInto(other.locator('#id_incomes-0-amount'), '7000');
    await expect(other.locator(`[data-cash-month-row="${keys[3]}"] [data-col="change"]`)).toHaveText(amount('+1.000,00'));
    const refused = other.waitForResponse(response => response.request().method() === 'POST'
        && response.request().headers()['x-cash-preview'] !== '1');
    await other.getByRole('button', {name: 'Save scenario', exact: true}).press('Enter');
    expect((await refused).status()).toBe(409);
    await expect(other.locator('[data-save-errors]')).toContainText('This scenario was changed in another tab.');
    await expect(other.locator('#id_incomes-0-amount')).toHaveValue('7000');
    await other.close();

    // Delete asks for a confirmation.
    await page.goto('/planning/months/scenarios/');
    await page.getByRole('link', {name: 'Delete Renamed in the first tab'}).press('Enter');
    await expect(page.locator('h1')).toHaveText('Delete scenario');
    await page.getByRole('button', {name: 'Delete scenario'}).press('Enter');
    await expect(page).toHaveURL(/\/planning\/months\/scenarios\/$/);
    await expect(page.locator('[data-scenarios-empty]')).toBeVisible();
});

test('the salary calculator fills a Next months what-if through a GET link', async ({page}, info) => {
    await seed(page, info);
    await page.goto('/planning/calculators/salary/');
    await typeInto(page.locator('#id_gross_salary'), '8000');
    await page.locator('#salary-add-deduction').press('Enter');
    await typeInto(page.locator('input[name="variable_label"]').first(), 'Union fee');
    await typeInto(page.locator('input[name="variable_value"]').first(), '50');
    await page.locator('#salary-calculate').press('Enter');
    await expect(page.locator('[data-salary-result]')).toBeVisible();
    const link = page.locator('[data-use-amount]');
    const href = await link.getAttribute('href');
    expect(href).toMatch(/income_amount=\d+\.\d{2}&income_date=\d{4}-\d{2}-01#whatif$/);
    // The link carries the result into Next months, so it is not a departure
    // from unsaved work and opens no dialog (data-carries-result).
    await link.press('Enter');
    await expect(page.locator('#departure-confirm')).toBeHidden();
    await expect(page).toHaveURL(/\/planning\/months\/\?income_amount=/);
    await expect(page.locator('#id_incomes-0-amount')).toHaveValue(new URL(href, page.url()).searchParams.get('income_amount'));
    await expect(page.locator('[data-whatif-count]')).toHaveText('What if: 1 change');
    await page.goto('/planning/months/scenarios/');
    await expect(page.locator('[data-scenarios-empty]')).toBeVisible();
});

for (const theme of ['light', 'dark']) {
test(`Enter in the gross salary calculates, and the result asks before leaving (${theme})`, async ({page}, info) => {
    await page.addInitScript(value => localStorage.setItem('theme', value), theme);
    await seed(page, info);
    await page.goto('/planning/calculators/salary/');
    // Implicit submission uses the first submit button: Calculate, not Add deduction.
    await typeInto(page.locator('#id_gross_salary'), '8000');
    await page.locator('#id_gross_salary').press('Enter');
    await expect(page.locator('[data-salary-result]')).toBeVisible();
    await expect(page.locator('[data-variable-row]')).toHaveCount(1);
    // The result is an unsaved simulation result (AGENTS.md departure contract).
    const months = page.getByRole('navigation', {name: 'Planning sections'}).getByRole('link', {name: 'This month'});
    await months.focus();
    await page.keyboard.press('Enter');
    const dialog = page.locator('#departure-confirm');
    await expect(dialog).toBeVisible();
    await expect(dialog.getByRole('button', {name: 'Keep editing'})).toBeFocused();
    await page.keyboard.press('Escape');
    await expect(dialog).toBeHidden();
    await expect(page).toHaveURL(/\/planning\/calculators\/salary\/$/);
    await expect(page.locator('#id_gross_salary')).toHaveValue('8000');
    await expect(months).toBeFocused();
    await page.screenshot({path: info.outputPath(`salary-departure-${theme}.png`)});
    await page.keyboard.press('Enter');
    await expect(dialog).toBeVisible();
    await dialog.getByRole('button', {name: 'Leave page'}).press('Enter');
    await expect(page).not.toHaveURL(/calculators/);
});
}

test('saved scenarios and calculators work without JavaScript', async ({browser}, info) => {
    const context = await browser.newContext({javaScriptEnabled: false, viewport: {width: 390, height: 844}});
    try {
        const page = await context.newPage();
        await seed(page, info);
        await page.goto('/planning/months/');
        await page.locator('#cash-expenses > summary').press('Enter');
        await page.locator('#id_expenses-0-label').fill('Native expense');
        await page.locator('#id_expenses-0-amount').fill('100');
        await page.locator('#id_expenses-0-date').fill(iso(utc(1)).split('-').reverse().join('/'));
        await page.locator('#id_name').fill('Native scenario');
        await page.getByRole('button', {name: 'Save scenario', exact: true}).press('Enter');
        await expect(page).toHaveURL(/\/planning\/months\/scenarios\/\d+\/$/);
        await page.locator('#id_expenses-0-amount').fill('150');
        await page.getByRole('button', {name: 'Recalculate', exact: true}).press('Enter');
        await expect(page.locator('#id_expenses-0-amount')).toHaveValue('150');
        await page.getByRole('button', {name: 'Save scenario', exact: true}).press('Enter');
        await expect(page.locator('#id_expenses-0-amount')).toHaveValue('150');
        await page.getByRole('link', {name: 'Compare with current data'}).press('Enter');
        await expect(page.locator('[data-scenario-compare]')).toBeVisible();
        await page.goto('/planning/calculators/yield/');
        await page.locator('#id_initial_balance').fill('1000');
        await page.locator('#id_rate').fill('1');
        await page.getByRole('button', {name: 'Calculate', exact: true}).press('Enter');
        await expect(page.locator('#simulation-result')).toContainText('Ending balance');
        expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    } finally { await context.close(); }
});

test('a read-only archive leaves without a departure warning', async ({page, baseURL}, info) => {
    // The calculators save nothing since package 4.5 (D4-12), so the yield
    // draft comes from the English demo profile, as in shared/demo-data.spec.js.
    test.skip(!isolated, 'Run with npm run test:e2e to own a disposable local database.');
    test.setTimeout(90000);
    const username = `archive_${info.workerIndex}_${Date.now()}`;
    const output = execFileSync('uv', ['run', 'python', 'manage.py', 'insert_demo', 'en', '--username', username],
        {cwd: projectRoot, encoding: 'utf8', env: process.env});
    await page.goto('/accounts/login/');
    await page.locator('#id_username').fill(username);
    await page.locator('#id_password').fill(output.match(/^Password: (.+)$/m)[1]);
    await page.locator('#id_password').press('Enter');
    await expect(page).not.toHaveURL(/login/);
    await page.goto('/planning/months/scenarios/');
    const href = await page.locator('[data-scenario-row]')
        .filter({hasText: 'Two-year savings goal with a planned withdrawal'}).locator('a').first().getAttribute('href');
    const id = href.match(/(\d+)\/?$/)[1];
    await page.goto(`/planning/months/scenarios/${id}/`);
    await expect(page.locator('[data-scenario-archive="yield"] [data-archive-result]')).toContainText('Ending balance');
    await expect(page.locator('#simulation-result, #scenario-result-title')).toHaveCount(0);
    // The archive has nothing to save: Enter on a link leaves at once (D4-12).
    await page.locator('[data-scenario-archive] .workspace-header').getByRole('link', {name: 'Saved scenarios'}).press('Enter');
    await expect(page).toHaveURL(/\/planning\/months\/scenarios\/$/);
    await expect(page.locator('#departure-confirm[open]')).toHaveCount(0);
    // Browser Back returns to the archive, and the header actions stay on one row beside the title.
    await page.goBack();
    await expect(page.locator('[data-scenario-archive="yield"]')).toBeVisible();
    await page.setViewportSize({width: 1440, height: 900});
    const tops = await page.locator('[data-scenario-archive] .workspace-header .form-actions > a')
        .evaluateAll(links => links.map(link => Math.round(link.getBoundingClientRect().top)));
    expect(new Set(tops).size).toBe(1);
});
