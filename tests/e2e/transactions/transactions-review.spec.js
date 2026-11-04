// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Transactions review list (2.0.0 plan, package 4.4, decision D4-14), with real keyboard events.
// The disposable server and these specs use the UTC date. All values are synthetic.
const { test, expect } = require('@playwright/test');

const PASSWORD = 'Review-E2E-2026!';
const LONG = 'Neighbourhood bakery with a deliberately long description for the review list';

async function post(page, path, fields) {
    const response = await page.request.get(path);
    const csrf = (await response.text()).match(/name="csrfmiddlewaretoken" value="([^"]+)"/)[1];
    const saved = await page.request.post(path, {
        form: { csrfmiddlewaretoken: csrf, ...fields },
        headers: { Referer: response.url() }, maxRedirects: 0,
    });
    expect(saved.status(), (await saved.text()).match(/role="alert"[^>]*>[^<]+/g)?.join(' ') || path).toBe(302);
    return saved.headers().location;
}

function isoDay(offset = 0) {
    const value = new Date();
    value.setUTCDate(value.getUTCDate() + offset);
    return value.toISOString().slice(0, 10);
}

function monthKey(offset) {
    const now = new Date();
    return new Date(Date.UTC(now.getUTCFullYear(), now.getUTCMonth() + offset, 1)).toISOString().slice(0, 7);
}

async function seed(page, info, prefix = 'review') {
    const username = `${prefix}-${info.workerIndex}-${Date.now()}`;
    await post(page, '/accounts/signup/', { username, email: `${username}@example.test`,
        password1: PASSWORD, password2: PASSWORD });
    await post(page, '/accounts/settings/', { base_currency: 'BRL', date_format: 'DMY' });
    await post(page, '/banking/create/', { name: 'Review bank' });
    await page.goto('/banking/accounts/create/');
    const bank = await page.locator('#id_bank option').last().getAttribute('value');
    await post(page, '/banking/accounts/create/', { bank, name: 'Review checking', currency: 'BRL',
        opening_balance: '5000', opening_date: `${monthKey(-8)}-01` });
    await post(page, '/categories/create/', { name: 'Review costs', transaction_type: 'EXPENSE' });
    await page.goto('/transactions/create/');
    const account = await page.locator('#id_bank_account option').last().getAttribute('value');
    const category = await page.locator('#id_category option').filter({ hasText: /^Review costs$/ })
        .getAttribute('value');
    const base = { transaction_type: 'EXPENSE', category, installments: '1', payment_channel: 'ACCOUNT',
        bank_account: account };
    // A possible duplicate: same description, instrument, currency and amount on two days.
    await post(page, '/transactions/create/', { ...base, title: LONG, amount: '12.00', date: isoDay(-1) });
    await post(page, '/transactions/create/', { ...base, title: LONG, amount: '12.00', date: isoDay(0) });
    // A possible subscription increase: 30 days apart, 20% higher.
    await post(page, '/transactions/create/', { ...base, title: 'Streaming', amount: '30.00', date: isoDay(-30) });
    await post(page, '/transactions/create/', { ...base, title: 'Streaming', amount: '36.00', date: isoDay(0) });
    // A price increase of a recurring expense: 100.00 -> 130.00 from this month.
    await post(page, '/transactions/create/', { ...base, title: 'Gym', amount: '100.00', is_fixed: 'on',
        date: `${monthKey(-4)}-05` });
    await page.goto('/transactions/?q=Gym');
    const href = await page.locator('#transaction-results a[href*="/edit/"]').filter({ hasText: 'Edit' })
        .first().getAttribute('href');
    const gym = href.match(/\/transactions\/(\d+)\/edit\//)[1];
    await post(page, `/transactions/${gym}/schedule/amount/`, { month: monthKey(0), amount: '130.00' });
    return { gym };
}

async function capture(page, info, name) {
    await expect(page.locator('main h1')).toBeVisible();
    const size = await page.evaluate(() => ({ width: innerWidth, document: document.documentElement.scrollWidth }));
    expect(size.document).toBeLessThanOrEqual(size.width);
    await page.screenshot({ path: info.outputPath(`${name}.png`), fullPage: true });
}

function items(page) {
    return page.locator('#review-results article');
}

for (const theme of ['light', 'dark']) for (const width of [1440, 390]) {
    test(`review list filters and decisions with the keyboard (${theme}, ${width})`, async ({ page }, info) => {
        await page.addInitScript(value => localStorage.setItem('theme', value), theme);
        await page.setViewportSize({ width, height: width < 640 ? 844 : 900 });
        await seed(page, info);
        await page.goto('/transactions/');
        const sections = page.getByRole('navigation', { name: 'Transaction sections', exact: true });
        await expect(sections.getByRole('link')).toHaveText(['Transactions', 'Review', 'Categories']);
        await sections.getByRole('link', { name: 'Review', exact: true }).press('Enter');
        await expect(page).toHaveURL(url => url.pathname === '/transactions/review/');
        await expect(sections.getByRole('link', { name: 'Review', exact: true })).toHaveAttribute('aria-current', 'page');
        await expect(page.getByRole('heading', { level: 1 })).toHaveText('Review transactions');
        await expect(items(page)).toHaveCount(3);
        await expect(page.locator('#review-results-status')).toHaveText('3 open items');
        // Live filters hide the native submit button; Clear is not in the Tab order yet.
        await expect(page.locator('#review-apply-filters')).toBeHidden();
        await expect(page.locator('#review-clear-filters')).toHaveCount(0);
        await capture(page, info, `review-${theme}-${width}-01-open`);

        // Native radio arrows move the checked choice; each choice applies at once.
        const all = page.locator('#review-kind-all');
        await all.focus();
        await page.keyboard.press('ArrowRight');
        await expect(page).toHaveURL(url => url.searchParams.get('kind') === 'duplicates');
        await expect(page.locator('#review-kind-duplicates')).toBeFocused();
        await expect(items(page)).toHaveCount(1);
        await expect(items(page).first()).toContainText(LONG);
        await page.keyboard.press('ArrowRight');
        await page.keyboard.press('ArrowRight');
        await expect(page).toHaveURL(url => url.searchParams.get('kind') === 'priceincrease');
        await expect(page.locator('#review-kind-priceincrease')).toBeFocused();
        await expect(items(page)).toHaveCount(1);
        // The text uses the number format and the month name of the active language.
        await expect(items(page).first()).toContainText(/100[.,]00 → 130[.,]00/);
        await expect(items(page).first()).not.toContainText(`From ${monthKey(0)},`);
        await expect(page.locator('#review-clear-filters')).toBeVisible();
        await capture(page, info, `review-${theme}-${width}-02-price-filter`);

        // A decision is a deliberate POST; the filtered origin comes back.
        await items(page).first().getByRole('button', { name: 'Acknowledge', exact: true }).press('Enter');
        await expect(page).toHaveURL(url => url.pathname === '/transactions/review/'
            && url.searchParams.get('kind') === 'priceincrease');
        await expect(items(page)).toHaveCount(0);
        await expect(page.locator('#review-results')).toContainText('No matching items');
        await expect(page.locator('#review-results-status')).toHaveText('2 open items');
        await capture(page, info, `review-${theme}-${width}-03-empty-filter`);

        // Space toggles "Include reviewed items"; the reviewed item shows its status and Reopen.
        await page.locator('#review-reviewed').focus();
        await page.keyboard.press('Space');
        await expect(page).toHaveURL(url => url.searchParams.get('reviewed') === '1');
        await expect(page.locator('#review-reviewed')).toBeFocused();
        await expect(items(page)).toHaveCount(1);
        await expect(items(page).first().locator('.status-badge')).toHaveText('Acknowledged');
        await capture(page, info, `review-${theme}-${width}-04-reviewed`);
        await items(page).first().getByRole('button', { name: 'Reopen', exact: true }).press('Enter');
        await expect(page.locator('#review-results-status')).toHaveText('3 open items');

        // Clear resets both criteria with one GET.
        await page.locator('#review-clear-filters').press('Enter');
        await expect(page).toHaveURL(url => url.pathname === '/transactions/review/' && url.search === '');
        await expect(all).toBeChecked();
        await expect(page.locator('#review-reviewed')).not.toBeChecked();
        await expect(items(page)).toHaveCount(3);
        await page.goBack();
        await expect(page).toHaveURL(url => url.searchParams.get('reviewed') === '1');
        await expect(page.locator('#review-reviewed')).toBeChecked();
        await page.goForward();
        await expect(items(page)).toHaveCount(3);

        // Settings: an invalid POST keeps the input; Cancel returns to the list.
        await page.getByRole('link', { name: 'Review settings', exact: true }).press('Enter');
        await expect(page).toHaveURL(url => url.pathname === '/transactions/review/settings/');
        await expect(page.locator('#review-settings-form input[name="next"]')).toHaveValue('/transactions/review/');
        await capture(page, info, `review-${theme}-${width}-05-settings`);
        const days = page.locator('#id_duplicate_days');
        await days.fill('40');
        await days.press('Enter');
        await expect(page.locator('#id_duplicate_days')).toHaveAttribute('aria-invalid', 'true');
        await expect(page.locator('#id_duplicate_days')).toHaveValue('40');
        await capture(page, info, `review-${theme}-${width}-06-settings-invalid`);
        // The final action stays above the fixed bottom navigation of phones.
        const save = page.getByRole('button', { name: 'Save', exact: true });
        await save.focus();
        await expect.poll(() => save.evaluate(element => {
            const box = element.getBoundingClientRect();
            const top = document.elementFromPoint(box.x + box.width / 2, box.y + box.height / 2);
            return element === top || element.contains(top);
        })).toBe(true);
        await page.getByRole('link', { name: 'Cancel', exact: true }).press('Enter');
        await expect(page).toHaveURL(url => url.pathname === '/transactions/review/');
        await expect(items(page)).toHaveCount(3);
    });
}

for (const [theme, width] of [['light', 1440], ['dark', 390]]) {
    test(`transactions list links to the review with the open count (${theme}, ${width})`, async ({ page }, info) => {
        await page.addInitScript(value => localStorage.setItem('theme', value), theme);
        await page.setViewportSize({ width, height: width < 640 ? 844 : 900 });
        await seed(page, info, 'review-link');
        await page.goto('/transactions/');
        const link = page.locator('a[data-review-link]');
        // The count loads after the list response.
        await expect(link.locator('[data-review-open-count]')).toHaveText('3 open items');
        await expect(link).toHaveAccessibleName(/^Review transactions\s+3 open items$/);
        const box = await link.boundingBox();
        expect(box.height).toBeGreaterThanOrEqual(44);
        await capture(page, info, `review-link-${theme}-${width}-01-list`);
        await link.focus();
        await page.keyboard.press('Enter');
        await expect(page).toHaveURL(url => url.pathname === '/transactions/review/');
        await expect(items(page)).toHaveCount(3);
        // After a dismissal, Back shows the list with the new count (the list GET runs again).
        await items(page).first().getByRole('button', { name: 'Dismiss', exact: true }).press('Enter');
        await expect(items(page)).toHaveCount(2);
        await page.goto('/transactions/');
        await expect(link.locator('[data-review-open-count]')).toHaveText('2 open items');
    });
}

test('review settings save with the keyboard and change the list', async ({ page }, info) => {
    await seed(page, info, 'review-settings');
    await page.goto('/transactions/review/settings/?next=/transactions/review/');
    const enabled = page.locator('#id_subscriptionincrease_enabled');
    await enabled.focus();
    await page.keyboard.press('Space');
    await expect(enabled).not.toBeChecked();
    await page.locator('#id_duplicate_days').press('Enter');
    await expect(page).toHaveURL(url => url.pathname === '/transactions/review/');
    // Without the increase checks only the duplicate stays.
    await expect(items(page)).toHaveCount(1);
    await expect(page.locator('[data-review-kind]')).toHaveAttribute('data-review-kind', 'duplicates');
});

test('review list in Brazilian Portuguese on a phone', async ({ page }, info) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await seed(page, info, 'review-ptbr');
    await page.context().addCookies([{ name: 'django_language', value: 'pt-br', url: info.project.use.baseURL }]);
    await page.goto('/transactions/review/');
    await expect(items(page)).toHaveCount(3);
    await capture(page, info, 'review-ptbr-390-01-open');
});

test('review list works without JavaScript', async ({ browser }, info) => {
    const context = await browser.newContext({ javaScriptEnabled: false, viewport: { width: 390, height: 844 } });
    try {
        const page = await context.newPage();
        await seed(page, info, 'review-native');
        // Without JavaScript the list keeps the link and shows no count.
        await page.goto('/transactions/');
        const link = page.locator('a[data-review-link]');
        await expect(link).toHaveText('Review transactions');
        await expect(link.locator('[data-review-open-count]')).toHaveCount(0);
        await link.press('Enter');
        await expect(page).toHaveURL(url => url.pathname === '/transactions/review/');
        const submit = page.locator('#review-apply-filters');
        await expect(submit).toBeVisible();
        await page.locator('#review-kind-subscriptionincrease').focus();
        await page.keyboard.press('Space');
        await submit.press('Enter');
        await expect(page).toHaveURL(url => url.searchParams.get('kind') === 'subscriptionincrease');
        await expect(items(page)).toHaveCount(1);
        await items(page).first().getByRole('button', { name: 'Dismiss', exact: true }).press('Enter');
        await expect(page).toHaveURL(url => url.searchParams.get('kind') === 'subscriptionincrease');
        await expect(items(page)).toHaveCount(0);
        await capture(page, info, 'review-native-390-01-dismissed');
    } finally {
        await context.close();
    }
});
