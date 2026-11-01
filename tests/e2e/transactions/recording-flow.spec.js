// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
const { test, expect } = require('@playwright/test');
const { selectChoice } = require('../helpers/forms');

async function postForm(page, path, fields) {
    const response = await page.request.get(path);
    const html = await response.text();
    const csrf = html.match(/name="csrfmiddlewaretoken" value="([^"]+)"/)[1];
    const saved = await page.request.post(path, {
        form: { csrfmiddlewaretoken: csrf, ...fields }, maxRedirects: 0,
    });
    expect(saved.status(), (await saved.text()).match(/<ul class="errorlist[^>]*>[\s\S]*?<\/ul>/g)?.join(' ') || path).toBe(302);
}

async function prepare(page, testInfo) {
    const username = `entry-${testInfo.workerIndex}-${Date.now()}`;
    await postForm(page, '/accounts/signup/', {
        username, email: `${username}@example.test`,
        password1: 'Tuxedo-E2E-2026!', password2: 'Tuxedo-E2E-2026!',
    });
    await postForm(page, '/banking/create/', { name: 'Entry bank' });
    await page.goto('/banking/accounts/create/');
    const bank = await page.locator('#id_bank option').last().getAttribute('value');
    await postForm(page, '/banking/accounts/create/', {
        bank, name: 'Daily spending with a deliberately long account name', currency: 'BRL',
        opening_date: '2025-01-01', opening_balance: '1000', pix_enabled: 'on',
    });
    await postForm(page, '/categories/create/', { name: 'Daily needs', transaction_type: 'EXPENSE' });
    await page.goto('/transactions/create/');
    return {
        account: await page.locator('#id_bank_account option').last().getAttribute('value'),
        category: await page.locator('#id_category option').filter({ hasText: /^Daily needs$/ }).getAttribute('value'),
    };
}

async function fillEntry(page, records, { category = true } = {}) {
    await selectChoice(page.locator('#id_transaction_type'), 'EXPENSE');
    await page.locator('#id_title').fill('Groceries reviewed before saving');
    await page.locator('#id_amount').fill('35.50');
    await page.locator('#id_date').fill('15/10/2026');
    if (category) await selectChoice(page.locator('#id_category'), records.category);
    await selectChoice(page.locator('#id_payment_channel'), 'ACCOUNT');
    await selectChoice(page.locator('#id_bank_account'), records.account);
}

for (const theme of ['light', 'dark']) {
    for (const mobile of [false, true]) {
        test(`fast recording and anchored recovery ${theme} ${mobile ? 'phone' : 'desktop'}`, async ({ page }, testInfo) => {
            const errors = [];
            page.on('pageerror', error => errors.push(error.message));
            await page.addInitScript(value => localStorage.setItem('theme', value), theme);
            if (mobile) await page.setViewportSize({ width: 390, height: 844 });
            const records = await prepare(page, testInfo);
            await fillEntry(page, records, { category: false });
            await page.getByRole('button', { name: 'Review financial effect', exact: true }).press('Enter');
            const summary = page.locator('[data-form-error-summary]');
            await expect(summary).toBeVisible();
            await expect(page.locator('#id_title')).toHaveValue('Groceries reviewed before saving');
            await page.screenshot({ path: testInfo.outputPath('recording-invalid.png'), fullPage: true });
            await summary.locator('[data-error-field="category"]').focus();
            await page.keyboard.press('Enter');
            await expect(page.getByRole('combobox', { name: 'Category *', exact: true })).toBeFocused();
            const focusedBox = await page.getByRole('combobox', { name: 'Category *', exact: true }).boundingBox();
            expect(focusedBox.y).toBeGreaterThanOrEqual(0);
            const mobileNav = page.locator('[data-app-navigation="mobile"]');
            if (await mobileNav.isVisible()) expect(focusedBox.y + focusedBox.height).toBeLessThanOrEqual((await mobileNav.boundingBox()).y);
            await page.screenshot({ path: testInfo.outputPath('recording-error-focus.png') });
            await selectChoice(page.locator('#id_category'), records.category);
            await page.getByRole('button', { name: 'Review financial effect', exact: true }).press('Enter');
            await expect(page.locator('[data-unsaved-preview]')).toHaveCount(1);
            await expect(page.locator('[data-form-error-summary]')).toHaveCount(0);
            await expect(page.locator('[data-financial-effect]')).toContainText(/35[,.]50/);
            await expect(page.locator('[data-financial-effect]')).toContainText('This preview does not save');
            await page.getByRole('link', { name: 'Cancel', exact: true }).press('Enter');
            await expect(page.locator('#departure-confirm')).toBeVisible();
            await page.locator('#departure-confirm').getByRole('button', { name: 'Keep editing', exact: true }).press('Enter');
            await expect(page.locator('#departure-confirm')).toBeHidden();
            expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
            await page.screenshot({ path: testInfo.outputPath('recording-preview.png'), fullPage: true });
            await page.getByRole('button', { name: 'Save and record another' }).press('Enter');
            await expect(page).toHaveURL(/\/transactions\/create\/\?/);
            await expect(page.locator('#id_title')).toHaveValue('');
            await expect(page.locator('#id_amount')).toHaveValue('');
            await expect(page.locator('#id_date')).toHaveValue('');
            await expect(page.locator('#id_category')).toHaveValue(records.category);
            await expect(page.locator('#id_bank_account')).toHaveValue(records.account);
            await page.getByRole('link', { name: 'Review financial effect', exact: true }).press('Enter');
            await expect(page.locator('[data-financial-effect]')).toContainText(/35[,.]50/);
            await expect(page.getByText('This explanation uses the current saved source.', { exact: false })).toBeVisible();
            await page.goto('/transactions/');
            const row = page.locator('#transaction-results li').filter({ hasText: 'Groceries reviewed before saving' }).filter({ has: page.locator('details.compact-menu') }).last();
            const actions = row.locator('details.compact-menu > summary');
            await actions.focus();
            await page.keyboard.press('Enter');
            await row.getByRole('link', { name: 'Duplicate', exact: true }).press('Enter');
            await expect(page.getByRole('heading', { level: 1 })).toHaveText('Duplicate transaction');
            await expect(page.locator('#id_title')).toHaveValue('Groceries reviewed before saving');
            await expect(page.locator('#id_date')).toHaveValue('');
            await expect(page.locator('#id_bank_account')).toHaveValue('');
            await expect(page.locator('#id_payment_channel input:checked')).toHaveCount(0);
            await page.getByRole('button', { name: 'Save', exact: true }).press('Enter');
            await expect(page.locator('[data-form-error-summary] [data-error-field="date"]')).toBeVisible();
            await expect(page.locator('#id_title')).toHaveValue('Groceries reviewed before saving');
            expect(errors).toEqual([]);
        });
    }
}

test('native form keeps preview, explicit duplicate date and repeated entry available', async ({ browser }, testInfo) => {
    const context = await browser.newContext({ javaScriptEnabled: false, viewport: { width: 390, height: 844 } });
    const page = await context.newPage();
    try {
        const records = await prepare(page, testInfo);
        await fillEntry(page, records);
        await page.getByRole('button', { name: 'Review financial effect', exact: true }).press('Enter');
        await expect(page.locator('[data-unsaved-preview]')).toHaveCount(1);
        await expect(page.locator('[data-financial-effect]')).toContainText(/35[,.]50/);
        await page.getByRole('button', { name: 'Save and record another' }).press('Enter');
        await expect(page.locator('#id_title')).toHaveValue('');
        await expect(page.locator('#id_date')).toHaveValue('');
        await page.goto('/transactions/');
        await page.locator('details.compact-menu > summary').last().press('Enter');
        await page.getByRole('link', { name: 'Duplicate', exact: true }).press('Enter');
        await expect(page.locator('#id_date')).toHaveValue('');
        await page.getByRole('button', { name: 'Save', exact: true }).press('Enter');
        await page.locator('[data-form-error-summary] [data-error-field="date"]').press('Enter');
        await expect(page).toHaveURL(/#id_date$/);
        await page.locator('#id_date').fill('16/10/2026');
        await selectChoice(page.locator('#id_payment_channel'), 'ACCOUNT');
        await selectChoice(page.locator('#id_bank_account'), records.account);
        await page.getByRole('button', { name: 'Save', exact: true }).press('Enter');
        // Native redirects may retain the previous field-error fragment.
        await expect(page).toHaveURL(url => url.pathname === '/transactions/');
        await expect(page.locator('#transaction-results-status')).toHaveText('2 transactions');
    } finally { await context.close(); }
});

for (const theme of ['light', 'dark']) {
    test(`credit purchase effect appears automatically without saving (${theme})`, async ({ page }, testInfo) => {
        await page.addInitScript(value => localStorage.setItem('theme', value), theme);
        const records = await prepare(page, testInfo);
        await postForm(page, '/banking/credit-cards/create/', {
            account: records.account, name: 'Automatic preview card', card_type: 'PHYSICAL', closing_day: '20', due_day: '25',
        });
        await page.goto('/transactions/create/');
        const card = await page.locator('#id_credit_card option').filter({ hasText: 'Automatic preview card' }).getAttribute('value');
        let saves = 0;
        page.on('request', request => {
            if (request.method() === 'POST' && !request.headers()['x-effect-preview']) saves += 1;
        });
        await fillEntry(page, records);
        const effect = page.locator('#financial-effect-region');
        // An ordinary account expense keeps the static explanation.
        await expect(effect).not.toContainText('First tracked invoice due date');
        await selectChoice(page.locator('#id_payment_channel'), 'CREDIT_CARD');
        await selectChoice(page.locator('#id_credit_card'), card);
        await expect(effect).toContainText('First tracked invoice due date');
        await expect(effect).toContainText('This preview does not save a transaction');
        await page.locator('#id_amount').fill('42.00');
        await expect(effect).toContainText('42,00');
        await expect(page.locator('#id_amount')).toBeFocused();
        await selectChoice(page.locator('#id_payment_channel'), 'ACCOUNT');
        await expect(effect).not.toContainText('First tracked invoice due date');
        expect(saves).toBe(0);
        expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
        await page.screenshot({ path: testInfo.outputPath(`effect-auto-${theme}.png`), fullPage: true });
    });
}
