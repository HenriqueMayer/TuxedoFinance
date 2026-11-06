// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Plan summary of Home (2.0.0 plan, package 4.4, decision D4-18), with real keyboard events.
// The disposable server and these specs use the UTC date. All values are synthetic.
// Exact Left to spend values are asserted in Django tests with a fixed clock
// (dashboard/tests/test_home_plan_summary.py); this spec checks the presentation.
const { test, expect } = require('@playwright/test');

// Django's similarity validator compares the password with the generated username and email;
// these words share no stem with them, so signup cannot fail by chance on the timestamp digits.
const PASSWORD = 'Quartz-Violin-Harbor-58!';
const LONG = 'Household account with a deliberately long name for the plan summary';

async function post(page, path, fields) {
    const response = await page.request.get(path);
    const csrf = (await response.text()).match(/name="csrfmiddlewaretoken" value="([^"]+)"/)[1];
    const saved = await page.request.post(path, {
        form: { csrfmiddlewaretoken: csrf, ...fields },
        headers: { Referer: response.url() }, maxRedirects: 0,
    });
    expect(saved.status(), (await saved.text()).match(/role="alert"[^>]*>[^<]+/g)?.join(' ') || path).toBe(302);
}

function today() {
    return new Date().toISOString().slice(0, 10);
}

async function signup(page, info, prefix) {
    const username = `${prefix}-${info.workerIndex}-${Date.now()}`;
    await post(page, '/accounts/signup/', { username, email: `${username}@example.test`,
        password1: PASSWORD, password2: PASSWORD });
    await post(page, '/accounts/settings/', { base_currency: 'BRL', date_format: 'DMY' });
}

// ``shortages`` accounts end today below zero, so each one gives a
// "Projected bank cash shortage" attention item; one more account stays positive.
async function seed(page, info, { prefix = 'home-plan', shortages = 4 } = {}) {
    await signup(page, info, prefix);
    await post(page, '/banking/create/', { name: 'Plan summary bank' });
    await page.goto('/banking/accounts/create/');
    const bank = await page.locator('#id_bank option').last().getAttribute('value');
    const names = [`A ${LONG}`];
    for (let index = 0; index < shortages; index += 1) names.push(`Short ${index + 1} ${LONG}`);
    for (const name of names) {
        await post(page, '/banking/accounts/create/', { bank, name, currency: 'BRL', opening_date: '2020-01-01',
            opening_balance: name.startsWith('A ') ? '5000' : '100', planning_enabled: 'on' });
    }
    await post(page, '/categories/create/', { name: 'Plan summary costs', transaction_type: 'EXPENSE' });
    await page.goto('/transactions/create/');
    const category = await page.locator('#id_category option').filter({ hasText: /^Plan summary costs$/ })
        .getAttribute('value');
    for (const name of names.slice(1)) {
        const account = await page.locator('#id_bank_account option').filter({ hasText: name }).getAttribute('value');
        await post(page, '/transactions/create/', { title: `Payment from ${name}`, amount: '300.00',
            transaction_type: 'EXPENSE', category, payment_channel: 'ACCOUNT', bank_account: account,
            installments: '1', date: today() });
    }
    return { names };
}

async function capture(page, info, name) {
    await expect(page.locator('main h1')).toBeVisible();
    const size = await page.evaluate(() => ({ width: innerWidth, document: document.documentElement.scrollWidth }));
    expect(size.document).toBeLessThanOrEqual(size.width);
    await page.screenshot({ path: info.outputPath(`${name}.png`), fullPage: true });
}

function card(page) {
    return page.locator('[data-plan-summary]');
}

for (const theme of ['light', 'dark']) for (const width of [1440, 390]) {
    test(`Home plan summary with attention items (${theme}, ${width})`, async ({ page }, info) => {
        await page.addInitScript(value => localStorage.setItem('theme', value), theme);
        await page.setViewportSize({ width, height: width < 640 ? 844 : 900 });
        await seed(page, info);
        await page.goto('/dashboard/');
        await page.reload();
        const summary = card(page);
        await expect(summary.getByRole('heading', { name: 'Left to spend', exact: true })).toBeVisible();
        await expect(summary.locator('.plan-summary-amount')).toHaveText(/^BRL -?[\d.,]+$/);
        await expect(summary.locator('.status-badge')).toHaveText('Projection');
        await expect(summary.getByRole('heading', { name: '4 items need attention', exact: true })).toBeVisible();
        await expect(summary.locator('.plan-summary-item')).toHaveCount(3);
        await expect(summary.locator('.plan-summary-item').first()).toContainText('Projected bank cash shortage');
        await expect(summary.getByRole('link', { name: 'See all in the Plan', exact: true })).toBeVisible();
        // The card is above the availability panel (decision D4-18).
        const cardBox = await summary.boundingBox();
        const availability = await page.locator('#planning-availability').boundingBox();
        expect(cardBox.y + cardBox.height).toBeLessThanOrEqual(availability.y);
        // Long record names wrap inside the item links.
        for (const item of await summary.locator('.plan-summary-item').all()) {
            expect(await item.evaluate(element => element.scrollWidth <= element.clientWidth + 1)).toBe(true);
        }
        await capture(page, info, `home-plan-${theme}-${width}-01-items`);

        // Help opens on keyboard focus and closes on Escape; focus stays on the trigger.
        const help = summary.getByRole('button', { name: 'Explain Left to spend', exact: true });
        await help.focus();
        const tooltip = page.locator('#plan-summary-help');
        await expect(tooltip).toBeVisible();
        await expect(tooltip).toContainText('The lower of two values');
        await capture(page, info, `home-plan-${theme}-${width}-02-help`);
        await page.keyboard.press('Escape');
        await expect(tooltip).toBeHidden();
        await expect(help).toBeFocused();

        // An item opens its source record with Enter; Back returns to Home.
        await summary.locator('.plan-summary-item').first().press('Enter');
        await expect(page).toHaveURL(url => url.pathname.startsWith('/banking/'));
        await page.goBack();
        await expect(page).toHaveURL(url => url.pathname === '/dashboard/');
        await expect(card(page)).toBeVisible();

        // Open Plan is a plain link to the Plan area.
        await card(page).getByRole('link', { name: 'Open Plan for this month', exact: true }).press('Enter');
        await expect(page).toHaveURL(url => url.pathname === '/planning/');
    });
}

test('Home plan summary without attention items and without bank accounts', async ({ page }, info) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await seed(page, info, { prefix: 'home-plan-calm', shortages: 0 });
    await page.goto('/dashboard/');
    // One statement without open items.
    await expect(card(page).getByRole('heading', { name: 'No item needs attention', exact: true })).toBeVisible();
    await expect(card(page)).not.toContainText('0 items need attention');
    await expect(card(page)).not.toContainText('No open item.');
    await expect(card(page).locator('.plan-summary-detail').first()).toHaveText(/Limited by cash/);
    await capture(page, info, 'home-plan-light-390-03-no-items');
    await page.context().clearCookies();
    await signup(page, info, 'home-plan-empty');
    await page.goto('/dashboard/');
    await expect(card(page)).toContainText('Add a bank account to see the money left to spend this month.');
    await expect(card(page).locator('.plan-summary-amount')).toHaveCount(0);
    await capture(page, info, 'home-plan-light-390-04-no-account');
});

test('Home plan summary in Brazilian Portuguese on a phone', async ({ page }, info) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await seed(page, info, { prefix: 'home-plan-ptbr' });
    await page.context().addCookies([{ name: 'django_language', value: 'pt-br', url: info.project.use.baseURL }]);
    await page.goto('/dashboard/');
    await expect(card(page).locator('.plan-summary-item')).toHaveCount(3);
    await capture(page, info, 'home-plan-ptbr-390-01-items');
});

test('Home plan summary works without JavaScript', async ({ browser }, info) => {
    const context = await browser.newContext({ javaScriptEnabled: false, viewport: { width: 390, height: 844 } });
    try {
        const page = await context.newPage();
        await seed(page, info, { prefix: 'home-plan-native', shortages: 1 });
        await page.goto('/dashboard/');
        await expect(card(page).locator('.plan-summary-item')).toHaveCount(1);
        // The native help fallback is a disclosure.
        const fallback = card(page).locator('details.help-fallback');
        await fallback.locator('summary').press('Enter');
        await expect(fallback).toHaveAttribute('open', '');
        await capture(page, info, 'home-plan-native-390-01-help');
        await card(page).getByRole('link', { name: 'Open Plan for this month', exact: true }).press('Enter');
        await expect(page).toHaveURL(url => url.pathname === '/planning/');
    } finally {
        await context.close();
    }
});
