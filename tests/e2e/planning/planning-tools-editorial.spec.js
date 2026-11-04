// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Editorial entry of the Plan calculators. Package 4.5 removed the old
// Simulations pages and their saved drafts (decision D4-12): the calculators
// save nothing, and the saved scenarios belong to Next months.
const {test, expect} = require('@playwright/test');

async function signup(page, info) {
    const response = await page.request.get('/accounts/signup/');
    const csrf = (await response.text()).match(/name="csrfmiddlewaretoken" value="([^"]+)"/)[1];
    const username = `planning-tools-${info.workerIndex}-${Date.now()}`;
    const saved = await page.request.post('/accounts/signup/', {form: {
        csrfmiddlewaretoken: csrf, username, email: `${username}@example.test`,
        password1: 'Tuxedo-E2E-2026!', password2: 'Tuxedo-E2E-2026!',
    }, headers: {Referer: response.url()}, maxRedirects: 0});
    expect(saved.status()).toBe(302);
}

async function noOverflow(page) {
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
}

for (const theme of ['light', 'dark']) {
for (const width of [1280, 390]) {
test(`calculators keep compact entry and precise overrides (${width}, ${theme})`, async ({page}, info) => {
    await page.setViewportSize({width, height: 820});
    await page.addInitScript(value => localStorage.setItem('theme', value), theme);
    await signup(page, info);
    await page.goto('/planning/calculators/salary/');
    // The calculators belong to Next months; they have no tab of their own (D4-22).
    await expect(page.locator('[data-planning-navigation] a[aria-current="page"]')).toHaveText('Next months');
    const salary = page.locator('#id_gross_salary');
    await salary.focus();
    await page.keyboard.type('5000');
    await page.locator('#clt-settings > summary').press('Enter');
    await page.locator('#id_clt_dependents').focus();
    await page.keyboard.press('ControlOrMeta+A');
    await page.keyboard.type('1');
    await page.keyboard.press('Tab');
    await expect(page.locator('#id_clt_pension')).toBeFocused();
    await page.keyboard.press('ControlOrMeta+A');
    await page.keyboard.type('25.50');
    const description = page.getByLabel('Deduction description', {exact: true}).first();
    await description.focus();
    await page.keyboard.press('ControlOrMeta+A');
    await page.keyboard.type('Utilities');
    await page.keyboard.press('Tab');
    await expect(page.getByLabel('Deduction unit', {exact: true}).first()).toBeFocused();
    await page.keyboard.press('Tab');
    await expect(page.getByLabel('Deduction monthly amount', {exact: true}).first()).toBeFocused();
    await page.keyboard.press('ControlOrMeta+A');
    await page.keyboard.type('100');
    await page.locator('#salary-add-deduction').press('Enter');
    await expect(page.getByLabel('Deduction description', {exact: true}).last()).toBeFocused();
    await page.keyboard.type('Internet');
    await page.getByLabel('Deduction monthly amount', {exact: true}).last().fill('50');
    await page.locator('#salary-calculate').press('Enter');
    await expect(page.locator('[data-salary-result]')).toBeVisible();
    await expect(page.locator('#id_clt_pension')).toHaveValue('25.50');
    await expect(page.locator('#clt-settings')).toHaveAttribute('open', '');
    await expect(page.locator('[data-variable-row]')).toHaveCount(2);
    await expect(page.getByRole('button', {name: 'Save draft', exact: true})).toHaveCount(0);
    await noOverflow(page);
    await page.evaluate(() => window.scrollTo(0, 0));
    await page.screenshot({path: info.outputPath(`salary-tool-${width}-${theme}.png`), fullPage: true});

    await page.goto('/planning/calculators/yield/');
    await page.locator('#id_initial_balance').fill('1000');
    await page.locator('#id_start_month').fill('2026-10');
    await page.locator('#id_months').fill('2');
    await page.locator('#id_rate_period').focus();
    await page.keyboard.press('End');
    await page.keyboard.press('Tab');
    await expect(page.getByRole('button', {name: 'Explain Effective annual rate (%)', exact: true})).toBeFocused();
    await page.keyboard.press('Escape');
    await page.locator('#id_rate').fill('12.123456');
    await page.locator('#id_contribution').fill('100');
    await page.locator('#yield-month-overrides > summary').press('Enter');
    await page.locator('[name="contribution_0"]').focus();
    await page.keyboard.type('0');
    await page.keyboard.press('Tab');
    await expect(page.locator('[name="withdrawal_0"]')).toBeFocused();
    await expect(page.locator('[name="contribution_1"]')).toHaveValue('');
    await expect(page.getByRole('heading', {name: 'Projected result', exact: true})).toBeVisible();
    await expect(page.locator('[data-live-message]')).toHaveText('Simulation updated.');
    await expect(page.locator('#id_rate')).toHaveValue('12.123456');
    await noOverflow(page);
    await page.evaluate(() => window.scrollTo(0, 0));
    await page.screenshot({path: info.outputPath(`yield-tool-${width}-${theme}.png`), fullPage: true});
});
}
}
