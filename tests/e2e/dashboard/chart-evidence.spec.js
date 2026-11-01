// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
const { test, expect } = require('@playwright/test');

async function post(page, path, values) {
    const response = await page.request.get(path);
    const token = (await response.text()).match(/name="csrfmiddlewaretoken" value="([^"]+)"/)[1];
    const saved = await page.request.post(path, { form: { csrfmiddlewaretoken: token, ...values }, maxRedirects: 0 });
    expect(saved.status()).toBe(302);
}

async function prepare(page, info) {
    const username = `chart-data-${info.workerIndex}-${Date.now()}`;
    await post(page, '/accounts/signup/', { username, email: `${username}@example.test`, password1: 'Tuxedo-E2E-2026!', password2: 'Tuxedo-E2E-2026!' });
    await post(page, '/banking/create/', { name: 'Chart evidence bank' });
    await page.goto('/banking/accounts/create/');
    const bank = await page.locator('#id_bank option').last().getAttribute('value');
    await post(page, '/banking/accounts/create/', { bank, name: 'Chart evidence account', currency: 'BRL', opening_balance: '1000', opening_date: '2020-01-01' });
    for (let index = 1; index <= 8; index++) await post(page, '/categories/create/', { name: `Evidence category ${index}`, transaction_type: 'EXPENSE' });
    await page.goto('/transactions/create/');
    const account = await page.locator('#id_bank_account option').last().getAttribute('value');
    const month = new Date().toISOString().slice(0, 7);
    for (let index = 1; index <= 8; index++) {
        const category = await page.locator('#id_category option').filter({ hasText: `Evidence category ${index}` }).getAttribute('value');
        await post(page, '/transactions/create/', { title: `Evidence source ${index}`, amount: String(index * 10), transaction_type: 'EXPENSE', category, payment_channel: 'ACCOUNT', bank_account: account, date: `${month}-01`, installments: '1' });
    }
    await page.goto('/analytics/');
}

async function openTable(page, identifier) {
    const details = page.locator(`#${identifier}`);
    await details.locator('summary').focus();
    await page.keyboard.press('Enter');
    await expect(details).toHaveAttribute('open', '');
    await page.keyboard.press('Tab');
    await expect(details.locator('[role="region"]')).toBeFocused();
    const region = details.locator('[role="region"]');
    if (await region.evaluate(element => element.scrollWidth > element.clientWidth + 1)) {
        await region.press('ArrowRight');
        await expect.poll(() => region.evaluate(element => element.scrollLeft)).toBeGreaterThan(0);
        await region.press('ArrowLeft');
        await expect.poll(() => region.evaluate(element => element.scrollLeft)).toBe(0);
    }
    return details;
}

for (const theme of ['light', 'dark']) for (const width of [1280, 390]) {
    test(`chart evidence is readable and keyboard accessible ${theme} ${width}`, async ({ page }, info) => {
        await page.addInitScript(value => localStorage.setItem('theme', value), theme);
        await page.setViewportSize({ width, height: 844 });
        await prepare(page, info);
        await expect(page.locator('#report-summary')).toContainText('Monthly result (inflows − outflows)');
        await expect(page.locator('.chart-composition-hint').first()).toBeVisible();
        const categories = await openTable(page, 'category-data-table');
        await expect(categories.locator('tbody tr')).toHaveCount(7);
        await expect(categories.locator('tbody tr').last()).toContainText('Other categories');
        await expect(categories.locator('tfoot')).toContainText(/360[,.]00/);
        await categories.scrollIntoViewIfNeeded();
        await page.screenshot({ path: info.outputPath('categories-table.png') });
        const balance = await openTable(page, 'balance-data-table');
        await expect(balance.locator('tbody tr')).toHaveCount(12);
        await expect(balance).toContainText('Recorded + remaining plan');
        await expect(balance).toContainText('Projected');
        const flow = await openTable(page, 'cashflow-data-table');
        await expect(flow.locator('thead')).toContainText('Monthly result');
        await expect(flow.locator('tbody tr')).toHaveCount(12);
        await page.screenshot({ path: info.outputPath('cashflow-table.png') });
        for (const identifier of ['recurrence-data-table', 'instrument-data-table']) await openTable(page, identifier);
        expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
        await page.goto('/analytics/investments/');
        await expect(page.locator('#investment-performance-table')).toBeVisible();
        const investments = await openTable(page, 'investment-flow-data-table');
        await expect(investments.locator('tbody tr')).toHaveCount(12);
        await expect(investments).toContainText('Current-month records');
        await page.screenshot({ path: info.outputPath('investment-flow-table.png') });
    });
}

test('native chart tables expose the exact amounts without JavaScript', async ({ browser }, info) => {
    const context = await browser.newContext({ javaScriptEnabled: false, viewport: { width: 390, height: 844 } });
    const page = await context.newPage();
    try {
        await prepare(page, info);
        const categories = await openTable(page, 'category-data-table');
        await expect(categories.locator('tbody tr')).toHaveCount(7);
        await expect(categories.locator('tfoot')).toContainText(/360[,.]00/);
        const flow = await openTable(page, 'cashflow-data-table');
        await expect(flow.locator('tbody')).toContainText(/-360[,.]00/);
        expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    } finally { await context.close(); }
});
