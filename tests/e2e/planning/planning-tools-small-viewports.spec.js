// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// The Plan calculators in short viewports. Package 4.5 removed the old
// Simulations pages with their draft toolbar, duplicate and compare (D4-12);
// plan-scenarios.spec.js covers the saved scenarios and their delete flow.
const {test, expect} = require('@playwright/test');
test.setTimeout(60000);

async function post(page, path, values) {
    const response = await page.request.get(path);
    const csrf = (await response.text()).match(/name="csrfmiddlewaretoken" value="([^"]+)"/)[1];
    const saved = await page.request.post(path, {form: {csrfmiddlewaretoken: csrf, ...values},
        headers: {Referer: response.url()}, maxRedirects: 0});
    expect(saved.status(), await saved.text()).toBe(302);
    return saved.headers().location;
}

async function signup(page, info) {
    const username = `tools-audit-${info.workerIndex}-${Date.now()}`;
    await post(page, '/accounts/signup/', {username, email: `${username}@example.test`,
        password1: 'Tuxedo-E2E-2026!', password2: 'Tuxedo-E2E-2026!'});
}

async function capture(page, info, name, owner) {
    await owner.scrollIntoViewIfNeeded();
    await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
    await page.screenshot({path: info.outputPath(`${name}.png`)});
    expect.soft(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), name).toBe(true);
}

async function aboveNavigation(page, locator, message) {
    // Focus scrolls the control into view; fixed navigation must not cover it.
    await locator.focus();
    const bounds = await locator.boundingBox();
    const dock = await page.locator('.app-bottom-navigation').boundingBox();
    if (dock && page.viewportSize().width < 640) {
        expect.soft(bounds.y + bounds.height, message).toBeLessThanOrEqual(dock.y);
    }
}

for (const theme of ['light', 'dark']) {
for (const width of [1280, 390, 360]) {
test(`calculators expose usable actions in short viewports (${width}, ${theme})`, async ({page}, info) => {
    await page.setViewportSize({width, height: width < 640 ? 560 : 800});
    await page.addInitScript(value => localStorage.setItem('theme', value), theme);
    page.on('dialog', dialog => dialog.accept());
    await signup(page, info);
    const portuguese = width < 640;
    await page.context().addCookies([{name: 'django_language', value: portuguese ? 'pt-br' : 'en', url: info.project.use.baseURL}]);
    await page.goto('/planning/calculators/salary/');
    await page.locator('#id_gross_salary').fill('7000');
    await page.locator('#clt-settings > summary').press('Enter');
    await page.locator('#id_clt_other').focus();
    await expect(page.locator('#id_clt_other')).toBeFocused();
    await page.keyboard.press('ControlOrMeta+A');
    await page.keyboard.type('12.34');
    await expect(page.locator('#id_clt_other')).toHaveValue('12.34');
    await capture(page, info, '01-clt-last-field', page.locator('#id_clt_other'));
    await aboveNavigation(page, page.locator('#id_clt_other'), 'The last CLT field stays above fixed navigation');
    await page.locator('#salary-calculate').press('Enter');
    await page.locator('#clt-tax-brackets > summary').press('Enter');
    await expect(page.locator('#irrf-brackets')).toBeVisible();
    await capture(page, info, '02-tax-brackets', page.locator('#clt-tax-brackets'));
    await page.locator('#salary-add-deduction').press('Enter');
    await page.keyboard.type('Another complete deduction');
    await expect(page.locator('[data-variable-row]')).toHaveCount(2);
    await page.getByRole('button', {name: portuguese ? 'Remover desconto' : 'Remove deduction', exact: true}).last().press('Enter');
    await expect(page.locator('[data-variable-row]')).toHaveCount(1);
    await capture(page, info, '03-deduction-row', page.locator('[data-variable-row]'));
    await aboveNavigation(page, page.locator('#salary-calculate'), 'Calculate stays reachable above fixed navigation');

    await page.goto('/planning/calculators/yield/');
    await page.locator('#id_initial_balance').fill('1000');
    await page.locator('#id_start_month').fill('2026-10');
    await page.locator('#id_months').fill('120');
    await page.locator('#id_rate').fill('0.123456');
    await page.locator('#id_contribution').fill('10');
    await page.locator('#yield-month-overrides > summary').press('Enter');
    await page.locator('[name="contribution_119"]').focus();
    await page.keyboard.type('0');
    await page.keyboard.press('Tab');
    await expect(page.locator('[name="withdrawal_119"]')).toBeFocused();
    await capture(page, info, '04-last-month-override', page.locator('[name="withdrawal_119"]'));
    await aboveNavigation(page, page.locator('[name="withdrawal_119"]'), 'Last monthly override stays above fixed navigation');
    await page.getByRole('button', {name: portuguese ? 'Calcular' : 'Calculate', exact: true}).press('Enter');
    await expect(page.locator('#simulation-result')).toContainText(portuguese ? 'Resultado projetado' : 'Projected result');
    await page.locator('#yield-monthly-results > summary').press('Enter');
    await capture(page, info, '05-monthly-breakdown', page.getByRole('region', {name: portuguese ? 'Detalhamento mensal' : 'Monthly breakdown', exact: true}));
});
}
}

test.describe('small calculators without JavaScript', () => {
    test.use({javaScriptEnabled: false, viewport: {width: 360, height: 560}});
    test('native rows, calculation and help remain usable in Portuguese', async ({page}, info) => {
        await signup(page, info);
        await page.context().addCookies([{name: 'django_language', value: 'pt-br', url: info.project.use.baseURL}]);
        await page.goto('/planning/calculators/salary/');
        await page.locator('#id_gross_salary').fill('7000');
        await page.locator('#salary-add-deduction').press('Enter');
        await expect(page.locator('[data-variable-row]')).toHaveCount(2);
        await page.getByRole('button', {name: 'Remover desconto', exact: true}).last().press('Enter');
        await expect(page.locator('[data-variable-row]')).toHaveCount(1);
        await page.locator('#salary-calculate').press('Enter');
        await expect(page.locator('[data-salary-result]')).toBeVisible();
        await expect(page.locator('#id_gross_salary')).toHaveValue('7000');
        await page.screenshot({path: info.outputPath('native-salary-mobile.png')});
        expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    });
});
