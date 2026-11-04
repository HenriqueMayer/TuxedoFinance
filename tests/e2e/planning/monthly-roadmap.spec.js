// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
const { test, expect } = require('@playwright/test');
const { editPlanForm } = require('../helpers/plan');

async function post(page, path, values) {
    const response = await page.request.get(path);
    const token = (await response.text()).match(/name="csrfmiddlewaretoken" value="([^"]+)"/)[1];
    const result = await page.request.post(path, { form: { csrfmiddlewaretoken: token, ...values }, headers: { Referer: response.url() }, maxRedirects: 0 });
    expect(result.status(), await result.text()).toBe(302);
    return result.headers().location;
}
async function seed(page, info) {
    const username = `simple-month-${info.workerIndex}-${Date.now()}`;
    await post(page, '/accounts/signup/', { username, email: `${username}@example.test`, password1: 'Tuxedo-E2E-2026!', password2: 'Tuxedo-E2E-2026!' });
    await post(page, '/banking/create/', { name: 'Monthly bank' });
    await page.goto('/banking/accounts/create/');
    const bank = await page.locator('#id_bank option').last().getAttribute('value');
    await post(page, '/banking/accounts/create/', { bank, name: 'Monthly cash', currency: 'BRL', opening_balance: '1000', opening_date: '2020-01-01', reserved_amount: '200', planning_enabled: 'on' });
    await post(page, '/categories/create/', { name: 'Monthly groceries', transaction_type: 'EXPENSE' });
    // Edit plan (package 4.3a) replaced the old budget editor.
    await page.goto('/planning/edit/');
    const category = await page.locator('#id_limits-0-category option').filter({ hasText: 'Monthly groceries' }).getAttribute('value');
    const month = await page.locator('input[name="month"]').inputValue();
    await post(page, `/planning/edit/?month=${month}`, editPlanForm(month, { limits: { [category]: '250' } }));
    await post(page, '/planning/goals/create/', { name: 'Emergency reserve', target_amount: '2000', currency: 'BRL' });
    await post(page, '/planning/goals/create/', { name: 'Travel fund', target_amount: '500', currency: 'BRL' });
    return { month };
}
for (const theme of ['light', 'dark']) for (const language of ['en', 'pt-br']) for (const width of [1366, 390]) {
    test(`simple monthly workspace, live goals and paused areas (${theme}, ${language}, ${width})`, async ({ page }, info) => {
        const { month } = await seed(page, info);
        const errors = [], dialogs = [];
        page.on('pageerror', error => errors.push(error.message));
        page.on('dialog', async dialog => { dialogs.push(dialog.message()); await dialog.dismiss(); });
        await page.addInitScript(value => localStorage.setItem('theme', value), theme);
        await page.context().addCookies([{ name: 'django_language', value: language, url: info.project.use.baseURL }]);
        await page.setViewportSize({ width, height: 844 });
        await page.goto('/planning/');
        await expect(page.locator('html')).toHaveAttribute('lang', language);
        // Plan tabs: This month, (Next months,) Goals (decision D4-22).
        const sections = page.locator('[data-planning-navigation] a');
        await expect(sections.first()).toHaveAttribute('href', '/planning/');
        await expect(sections.last()).toHaveAttribute('href', '/planning/goals/');
        await expect(page.locator('[data-planning-navigation] a[href^="/sandbox/"]')).toHaveCount(0);
        await expect(page.locator('[data-plan-available-now]')).toContainText('800,00');
        await expect(page.locator('[data-plan-limits]')).toContainText('250,00');
        await page.screenshot({ path: info.outputPath(`month-${theme}-${language}-${width}.png`), fullPage: true });
        await page.locator('#plan-month-previous').press('Enter');
        await expect(page).toHaveURL(url => url.searchParams.get('month') !== null && url.searchParams.get('month') < month);
        await expect(page.locator('[data-plan-limits]')).toHaveCount(0);
        await page.goBack();
        await expect(page.locator('[data-plan-limits]')).toContainText('Monthly groceries');
        await page.goto('/planning/goals/');
        const search = page.locator('#goal-query');
        await search.focus();
        await search.pressSequentially('Emergency', { delay: 20 });
        await expect(page.locator('#goal-results')).toContainText('Emergency reserve');
        await expect(page.locator('#goal-results')).not.toContainText('Travel fund');
        await expect(search).toBeFocused();
        await search.press('ControlOrMeta+A'); await search.press('Backspace');
        await expect(page.locator('#goal-results')).toContainText('Travel fund');
        await page.locator('#goal-extra-filters > summary').press('Enter');
        await expect(page.locator('#goal-extra-filters')).toHaveAttribute('open', '');
        await page.keyboard.press('Tab');
        await expect(page.locator('input[name="archived"]')).toBeFocused();
        await page.locator('input[name="archived"]').press('Space');
        await expect(page).toHaveURL(/archived=1/);
        await page.locator('#goal-filter-clear a').press('Enter');
        await expect(page.locator('input[name="archived"]')).not.toBeChecked();
        await page.goto('/planning/tools/');
        await expect(page).toHaveURL(/\/planning\/calculators\/salary\/$/);
        await page.goto('/imports/');
        await expect(page).toHaveURL(/\/transactions\/$/);
        await page.goto('/dashboard/wealth/');
        await expect(page).toHaveURL(/\/dashboard\/$/);
        expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
        expect(dialogs).toEqual([]); expect(errors).toEqual([]);
    });
}

test.describe('native monthly consultation', () => {
    test.use({ javaScriptEnabled: false });
    test('month links and goal filters still work without JavaScript', async ({ page }, info) => {
        const { month } = await seed(page, info);
        await page.goto('/planning/');
        await page.locator('#plan-month-previous').click();
        await expect(page.locator('[data-plan-limits]')).toHaveCount(0);
        await page.goto(`/planning/?month=${month}`);
        await expect(page.locator('[data-plan-limits]')).toContainText('Monthly groceries');
        await page.goto('/planning/goals/');
        await page.locator('#goal-query').fill('Travel');
        await page.getByRole('button', { name: 'Apply filters', exact: true }).press('Enter');
        await expect(page.locator('#goal-results')).toContainText('Travel fund');
        await expect(page.locator('#goal-results')).not.toContainText('Emergency reserve');
        await page.goto('/imports/'); await expect(page).toHaveURL(/\/transactions\/$/);
    });
});
