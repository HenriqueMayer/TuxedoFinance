// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
const { test, expect } = require('@playwright/test');
const { selectChoice } = require('../helpers/forms');

async function post(page, path, values) {
    const response = await page.request.get(path);
    const token = (await response.text()).match(/name="csrfmiddlewaretoken" value="([^"]+)"/)[1];
    const saved = await page.request.post(path, { form: { csrfmiddlewaretoken: token, ...values }, maxRedirects: 0 });
    expect(saved.status()).toBe(302);
}

async function prepare(page, info) {
    const username = `effect-${info.workerIndex}-${Date.now()}`;
    await post(page, '/accounts/signup/', { username, email: `${username}@example.test`, password1: 'Tuxedo-E2E-2026!', password2: 'Tuxedo-E2E-2026!' });
    await post(page, '/banking/create/', { name: 'Effect bank' });
    await page.goto('/banking/accounts/create/');
    const bank = await page.locator('#id_bank option').last().getAttribute('value');
    await post(page, '/banking/accounts/create/', { bank, name: 'Investment funding', currency: 'BRL', opening_balance: '1000', opening_date: '2020-01-01' });
    await post(page, '/investments/products/create/', { bank, name: 'Review product', purpose: 'INVESTMENT' });
    await post(page, '/investments/assets/create/', { name: 'Review fund', code: 'REVIEW', valuation_mode: 'MONETARY', asset_class: 'LIQUIDITY', currency: 'BRL', opening_balance: '0', opening_quantity: '0', opening_unit_price: '0' });
    await page.goto('/investments/create/');
    await selectChoice(page.locator('#id_product'), { label: 'Effect bank - Review product' });
    await selectChoice(page.locator('#id_asset'), { label: 'Review fund (REVIEW)' });
    await page.locator('#id_kind').selectOption('DEPOSIT');
    await page.locator('#id_amount').fill('75.50');
    await page.locator('#id_date').fill('15/10/2026');
    await page.locator('#id_funding_source').selectOption('ACCOUNT');
    await selectChoice(page.locator('#id_source_account'), { label: 'Effect bank - Investment funding (BRL)' });
    await page.getByRole('button', { name: 'Review financial effect', exact: true }).press('Enter');
    await expect(page.locator('[data-unsaved-preview]')).toHaveCount(1);
    await expect(page.locator('[data-financial-effect]')).toContainText(/75[,.]50/);
    await expect(page.locator('[data-financial-effect]')).toContainText('This preview has not saved an operation.');
}

for (const [theme, width] of [['light', 1280], ['light', 390], ['dark', 1280], ['dark', 390]]) {
    test(`investment effect review preserves deliberate saving ${theme} ${width}`, async ({ page }, info) => {
        await page.addInitScript(value => localStorage.setItem('theme', value), theme);
        await page.setViewportSize({ width, height: 844 });
        await prepare(page, info);
        await page.getByRole('link', { name: 'Cancel', exact: true }).press('Enter');
        await expect(page.locator('#departure-confirm')).toBeVisible();
        await page.locator('[data-departure-stay]').press('Enter');
        await page.locator('[data-financial-effect]').scrollIntoViewIfNeeded();
        await page.screenshot({ path: info.outputPath('investment-effect.png') });
        await page.getByRole('button', { name: 'Save', exact: true }).press('Enter');
        await page.getByRole('link', { name: 'Review financial effect', exact: true }).press('Enter');
        await expect(page.locator('[data-financial-effect]')).toContainText('This explanation uses the current saved operation.');
        await expect(page.locator('[data-unsaved-preview]')).toHaveCount(0);
        expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    });
}

test('investment native preview remains available without JavaScript', async ({ browser }, info) => {
    const context = await browser.newContext({ javaScriptEnabled: false, viewport: { width: 390, height: 844 } });
    const page = await context.newPage();
    try {
        await prepare(page, info);
        await page.getByRole('button', { name: 'Save', exact: true }).press('Enter');
        await page.getByRole('link', { name: 'Review financial effect', exact: true }).press('Enter');
        await expect(page.locator('[data-financial-effect]')).toContainText('This explanation uses the current saved operation.');
    } finally { await context.close(); }
});
