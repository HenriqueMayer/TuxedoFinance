// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// The salary and yield calculators of the Plan area (package 4.3b). Package 4.5
// removed the old Simulations pages of /sandbox/, their month arrows, expense
// forecast and draft saving (decisions D4-11 and D4-12); these cases keep their
// keyboard, live-calculation and no-JavaScript coverage on the calculators.
const { test, expect } = require('@playwright/test');

const SALARY = '/planning/calculators/salary/';
const YIELD = '/planning/calculators/yield/';

async function post(page, path, fields) {
    const response = await page.request.get(path);
    const csrf = (await response.text()).match(/name="csrfmiddlewaretoken" value="([^"]+)"/)[1];
    const saved = await page.request.post(path, { form: { csrfmiddlewaretoken: csrf, ...fields },
        headers: { Referer: response.url() }, maxRedirects: 0 });
    expect(saved.status(), await saved.text()).toBe(302);
}
async function signup(page, testInfo) {
    const name = `planning-${testInfo.workerIndex}-${Date.now()}`;
    await post(page, '/accounts/signup/', { username: name, email: `${name}@example.test`,
        password1: 'Tuxedo-E2E-2026!', password2: 'Tuxedo-E2E-2026!' });
}
async function noOverflow(page) {
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
}

for (const theme of ['light', 'dark']) {
    test(`yield month adjustments follow duration and retain edits (${theme})`, async ({ page }, info) => {
        await page.addInitScript(value => localStorage.setItem('theme', value), theme);
        await signup(page, info);
        await page.goto(YIELD);
        // The calculator is stateless: it has no draft name and no Save (D4-12).
        await expect(page.locator('#id_draft_name')).toHaveCount(0);
        await page.locator('#id_initial_balance').fill('100');
        await page.locator('#id_rate').fill('1');
        await page.locator('#id_months').fill('2');
        await page.locator('#yield-month-overrides > summary').press('Enter');
        await expect(page.getByRole('button', { name: 'Update month rows' })).toBeHidden();
        await expect(page.locator('[data-yield-rows] > tr:visible')).toHaveCount(2);
        await page.locator('[name="contribution_1"]').fill('200');
        await expect(page.locator('#simulation-result')).toContainText('302,01');
        await page.locator('#id_months').fill('1');
        await expect(page.locator('[name="contribution_1"]')).toBeHidden();
        await expect(page.locator('[name="contribution_1"]')).toBeDisabled();
        await expect(page.locator('#simulation-result')).toContainText('101,00');
        await page.locator('#id_months').fill('2');
        await expect(page.locator('[name="contribution_1"]')).toHaveValue('200');
        await expect(page.locator('#simulation-result')).toContainText('302,01');
        await expect(page.locator('#yield-monthly-results table')).toBeHidden();
        await page.locator('#yield-monthly-results > summary').press('Space');
        await page.locator('#id_rate').fill('0');
        await expect(page.locator('#simulation-result')).toContainText('300,00');
        await expect(page.locator('#yield-monthly-results table')).toBeVisible();
        await page.locator('[name="contribution_1"]').fill('invalid');
        await expect(page.locator('#simulation-result [role="alert"]')).toContainText('Month 2');
        await expect(page.locator('[name="contribution_1"]')).toBeFocused();
        await page.locator('[name="contribution_1"]').fill('200');
        await expect(page.locator('#simulation-result')).toContainText('300,00');
        await page.setViewportSize({ width: 390, height: 740 });
        await noOverflow(page);
        await page.evaluate(() => window.scrollTo(0, 0));
        await page.screenshot({ path: info.outputPath(`simulation-mobile-${theme}.png`), fullPage: true });
    });

    test(`yield calculator recalculates without moving keyboard focus in ${theme}`, async ({ page }, testInfo) => {
        await signup(page, testInfo);
        await page.goto(YIELD);
        await page.evaluate(theme => {
            localStorage.setItem('theme', theme);
            document.documentElement.classList.toggle('dark', theme === 'dark');
        }, theme);
        await page.locator('#id_months').fill('2');
        await page.locator('#id_initial_balance').fill('100');
        await page.locator('#id_rate').fill('1');
        const contribution = page.locator('#id_contribution');
        await contribution.focus();
        await page.keyboard.press('ControlOrMeta+A');
        await page.keyboard.type('100');
        const scroll = await page.evaluate(() => window.scrollY);
        await expect(page.locator('#simulation-result')).toContainText('303,01');
        await expect(contribution).toBeFocused();
        expect(await page.evaluate(() => window.scrollY)).toBeCloseTo(scroll, 0);
        await page.keyboard.press('Tab');
        await expect(page.locator('#id_withdrawal')).toBeFocused();
        await page.keyboard.type('10000');
        await expect(page.locator('#simulation-result')).toContainText('withdrawal exceeds');
        await expect(page.locator('#id_withdrawal')).toBeFocused();
        await page.locator('#id_withdrawal').fill('0');
        await expect(page.locator('#simulation-result')).toContainText('303,01');
        await expect(page.getByRole('button', { name: 'Save draft', exact: true })).toHaveCount(0);
        await page.screenshot({ path: testInfo.outputPath(`planning-yield-${theme}.png`), fullPage: true });
    });

    test(`salary deductions, percent units and help use the keyboard (${theme})`, async ({ page }, info) => {
        await page.addInitScript(value => localStorage.setItem('theme', value), theme);
        await signup(page, info);
        await page.goto(SALARY);
        // A new calculation starts with one empty deduction row and no month field (D4-11).
        await expect(page.locator('[data-variable-row]')).toHaveCount(1);
        await expect(page.locator('#id_planning_month')).toHaveCount(0);
        await page.locator('#salary-add-deduction').press('Enter');
        await expect(page.locator('[data-variable-row]')).toHaveCount(2);
        await expect(page.getByLabel('Deduction description', { exact: true }).last()).toBeFocused();
        await page.getByRole('button', { name: 'Remove deduction', exact: true }).last().press('Enter');
        await expect(page.locator('[data-variable-row]')).toHaveCount(1);
        await page.locator('#id_gross_salary').fill('5000');
        await page.getByLabel('Deduction description', { exact: true }).first().fill('Reserve');
        const unit = page.getByLabel('Deduction unit', { exact: true }).first();
        await unit.focus();
        await page.keyboard.press('End');
        await page.keyboard.press('Tab');
        await expect(page.getByLabel('Deduction monthly amount', { exact: true }).first()).toBeFocused();
        await page.keyboard.press('ControlOrMeta+A');
        await page.keyboard.type('10');
        await page.locator('#salary-calculate').press('Enter');
        await expect(page.locator('[data-salary-net]')).toHaveText('R$ 3.998,49');
        await expect(page.getByText('R$ 4.498,49', { exact: true })).toBeVisible();
        await expect(page.getByText('− R$ 501,51', { exact: true })).toBeVisible();
        await expect(page.getByLabel('Deduction unit', { exact: true }).first()).toHaveValue('percent');
        const salaryHelp = page.getByRole('button', { name: 'Explain Gross monthly salary', exact: true });
        await salaryHelp.hover();
        await expect(page.locator('#id_gross_salary-help')).toBeVisible();
        await page.mouse.move(2, 2);
        await expect(page.locator('#id_gross_salary-help')).toBeHidden();
        await salaryHelp.focus();
        await expect(page.locator('#id_gross_salary-help')).toContainText('INSS and IRRF');
        await page.keyboard.press('Escape');
        await expect(page.locator('#id_gross_salary-help')).toBeHidden();
        await page.getByLabel('Deduction monthly amount', { exact: true }).first().fill('101');
        await page.locator('#salary-calculate').press('Enter');
        await expect(page.locator('[role="alert"]').first()).toContainText('0–100');
        await expect(page.getByLabel('Deduction unit', { exact: true }).first()).toHaveValue('percent');
        await expect(page.getByLabel('Deduction monthly amount', { exact: true }).first()).toHaveValue('101');
        await expect(page.locator('[data-salary-result]')).toHaveCount(0);
        await page.getByLabel('Deduction monthly amount', { exact: true }).first().fill('10');
        await page.locator('#salary-calculate').press('Enter');
        await expect(page.locator('[data-salary-net]')).toHaveText('R$ 3.998,49');
        await page.setViewportSize({ width: 390, height: 740 });
        await noOverflow(page);
        await page.evaluate(() => window.scrollTo(0, 0));
        await page.screenshot({ path: info.outputPath(`salary-controls-${theme}.png`), fullPage: true });
    });

    test(`yield rate period, duration shortcuts and currency labels (${theme})`, async ({ page }, info) => {
        await page.addInitScript(value => localStorage.setItem('theme', value), theme);
        await signup(page, info);
        await page.goto(YIELD);
        await page.locator('#id_initial_balance').fill('100');
        await page.locator('#id_rate').fill('12');
        await page.locator('#id_rate_period').focus();
        await page.keyboard.press('End');
        await page.keyboard.press('Tab');
        await expect(page.getByRole('button', { name: 'Explain Effective annual rate (%)', exact: true })).toBeFocused();
        await expect(page.locator('#id_rate-help')).toBeVisible();
        await page.keyboard.press('Escape');
        await expect(page.locator('#id_rate-help')).toBeHidden();
        await page.getByRole('button', { name: '2 years', exact: true }).press('Enter');
        await expect(page.locator('#id_months')).toHaveValue('24');
        await expect(page.locator('#simulation-result')).toContainText('125,42');
        await expect(page.getByRole('button', { name: '2 years', exact: true })).toBeFocused();
        await page.locator('#id_currency').focus();
        await page.keyboard.press('ArrowDown');
        await page.keyboard.press('Tab');
        await expect(page.locator('[data-currency-field] label').first()).toContainText('USD');
        await expect(page.locator('#id_start_month')).toHaveAttribute('type', 'month');
        await page.screenshot({ path: info.outputPath(`simulation-controls-${theme}.png`), fullPage: true });
    });

    test(`tax brackets and optional CLT parameters use current inputs (${theme})`, async ({ page }, info) => {
        await page.addInitScript(value => localStorage.setItem('theme', value), theme);
        await signup(page, info);
        await page.goto(SALARY);
        await expect(page.locator('#id_clt_dependents')).toBeHidden();
        await page.locator('#id_gross_salary').fill('6000');
        await page.locator('#salary-calculate').press('Enter');
        await page.locator('#clt-tax-brackets > summary').press('Enter');
        await expect(page.locator('#irrf-brackets [aria-current="true"]')).toContainText('27,50%');
        await expect(page.locator('#irrf-reduction [aria-current="true"]')).toContainText('Partial');
        await page.locator('#clt-settings > summary').press('Space');
        await page.locator('#id_clt_dependents').focus();
        await page.keyboard.press('ControlOrMeta+A');
        await page.keyboard.type('2');
        await page.keyboard.press('Tab');
        await expect(page.locator('#id_clt_pension')).toBeFocused();
        await page.locator('#id_clt_pension').fill('500');
        await page.locator('#id_clt_transport').fill('100');
        await page.locator('#id_clt_food').fill('50');
        await page.locator('#id_clt_health').fill('100');
        await page.locator('#id_clt_other').fill('25');
        await page.locator('#salary-calculate').press('Enter');
        // Both disclosures keep their state through the native POST.
        await expect(page.locator('#clt-settings')).toHaveAttribute('open', '');
        await expect(page.locator('#clt-tax-brackets')).toHaveAttribute('open', '');
        await expect(page.locator('#irrf-brackets [aria-current="true"]')).toContainText('22,50%');
        await expect(page.locator('#clt-tax-brackets')).toContainText('4.479,31');
        await expect(page.getByText('R$ 4.430,89', { exact: true }).first()).toBeVisible();
        await page.locator('#id_clt_dependents').fill('2.5');
        await page.locator('#salary-calculate').press('Enter');
        await expect(page.locator('#clt-settings [role="alert"]')).toBeVisible();
        await expect(page.locator('#id_clt_dependents')).toHaveValue('2.5');
        await page.locator('#id_clt_dependents').fill('2');
        await page.locator('#salary-calculate').press('Enter');
        await page.setViewportSize({ width: 390, height: 740 });
        await noOverflow(page);
        await page.screenshot({ path: info.outputPath(`clt-brackets-${theme}.png`), fullPage: true });
        await page.locator('#clt-settings > summary').press('Enter');
        await expect(page.locator('#id_clt_dependents')).toBeHidden();
        await page.locator('#id_gross_salary').fill('5000');
        await page.locator('#salary-calculate').press('Enter');
        await expect(page.locator('#id_clt_dependents')).toBeHidden();
        await expect(page.locator('#irrf-reduction [aria-current="true"]')).toContainText('reduced to zero');
    });
}

test.describe('calculators without JavaScript', () => {
    test.use({ javaScriptEnabled: false });
    test('yield rows and invalid values work through native forms', async ({ page }, info) => {
        await signup(page, info);
        await page.goto(YIELD);
        await expect(page.getByRole('button', { name: '2 years', exact: true })).toBeHidden();
        await page.locator('#id_initial_balance').fill('100');
        await page.locator('#id_rate').fill('0');
        await page.locator('#id_months').fill('2');
        await page.locator('#yield-month-overrides > summary').press('Enter');
        await page.getByRole('button', { name: 'Update month rows' }).press('Enter');
        await expect(page.locator('[data-yield-rows] > tr:visible')).toHaveCount(2);
        await page.locator('[name="contribution_1"]').fill('invalid');
        await page.getByRole('button', { name: 'Calculate', exact: true }).press('Enter');
        await expect(page.locator('[name="contribution_1"]')).toBeVisible();
        await expect(page.locator('[name="contribution_1"]')).toHaveValue('invalid');
        await page.locator('[name="contribution_1"]').fill('50');
        await page.getByRole('button', { name: 'Calculate', exact: true }).press('Enter');
        await expect(page.locator('#simulation-result')).toContainText('150,00');
        await expect(page.getByRole('button', { name: 'Save draft', exact: true })).toHaveCount(0);
    });

    test('salary rows, percent deductions and CLT parameters use native posts', async ({ page }, info) => {
        await signup(page, info);
        await page.goto(SALARY);
        await page.locator('#id_gross_salary').fill('1000');
        await page.locator('#salary-add-deduction').press('Enter');
        await expect(page.locator('[data-variable-row]')).toHaveCount(2);
        await page.getByRole('button', { name: 'Remove deduction', exact: true }).last().press('Enter');
        await expect(page.locator('[data-variable-row]')).toHaveCount(1);
        await page.getByLabel('Deduction description', { exact: true }).first().fill('Reserve');
        await page.getByLabel('Deduction unit', { exact: true }).first().selectOption('percent');
        await page.getByLabel('Deduction monthly amount', { exact: true }).first().fill('10');
        await page.locator('#salary-calculate').press('Enter');
        await expect(page.locator('[data-salary-net]')).toHaveText('R$ 825,00');
        await expect(page.getByLabel('Deduction unit', { exact: true }).first()).toHaveValue('percent');
        await page.locator('#id_gross_salary').fill('6000');
        await page.locator('#clt-settings > summary').press('Enter');
        await page.locator('#id_clt_dependents').fill('2');
        await page.locator('#id_clt_pension').fill('500');
        await page.locator('#salary-calculate').press('Enter');
        await page.locator('#clt-tax-brackets > summary').press('Enter');
        await expect(page.locator('#irrf-brackets [aria-current="true"]')).toContainText('22,50%');
        await expect(page.locator('#id_clt_dependents')).toHaveValue('2');
        await expect(page.locator('#id_clt_pension')).toHaveValue('500');
    });
});
