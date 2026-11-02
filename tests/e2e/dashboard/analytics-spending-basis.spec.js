// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Spending basis in Analytics Finances and the payment-basis caption on Home
// (docs/apps/analytics.md#spending-basis). The data is relative to the real
// date: a card that closes on the 25th and is due on the 5th receives a
// purchase on the 10th of the previous month, and a bank-account payment
// follows on the 12th. For the previous month, the payment basis shows only the
// account payment; the statement basis also shows the card purchase.
const {test, expect} = require('@playwright/test');

async function post(page, path, fields) {
    const form = await page.request.get(path);
    const csrf = (await form.text()).match(/name="csrfmiddlewaretoken" value="([^"]+)"/)[1];
    const response = await page.request.post(path, {form: {csrfmiddlewaretoken: csrf, ...fields},
        headers: {Referer: form.url()}, maxRedirects: 0});
    expect(response.status(), await response.text()).toBe(302);
}

function month(offset = 0) {
    const date = new Date();
    date.setUTCDate(1);
    date.setUTCMonth(date.getUTCMonth() + offset);
    return date.toISOString().slice(0, 7);
}

function monthLabel(value) {
    return new Intl.DateTimeFormat('en', {month: 'long', year: 'numeric', timeZone: 'UTC'})
        .format(new Date(`${value}-01T12:00:00Z`));
}

const PAYMENT = ['Basis transport'];
const STATEMENT = ['Basis food', 'Basis transport'];

async function seed(page, info) {
    const username = `spending-basis-${info.workerIndex}-${Date.now()}`;
    await post(page, '/accounts/signup/', {username, email: `${username}@example.test`,
        password1: 'Tuxedo-E2E-2026!', password2: 'Tuxedo-E2E-2026!'});
    await post(page, '/accounts/settings/', {base_currency: 'BRL', date_format: 'DMY'});
    await post(page, '/banking/create/', {name: 'Basis bank', color: '#315D50'});
    await page.goto('/banking/accounts/create/');
    const bank = await page.locator('#id_bank option').last().getAttribute('value');
    await post(page, '/banking/accounts/create/', {bank, name: 'Basis account', currency: 'BRL',
        opening_balance: '5000', opening_date: '2020-01-01'});
    await page.goto('/banking/credit-cards/create/');
    const cardAccount = await page.locator('#id_account option').last().getAttribute('value');
    await post(page, '/banking/credit-cards/create/', {account: cardAccount, name: 'Basis card',
        card_type: 'PHYSICAL', closing_day: '25', due_day: '5', color: '#5B3E7C'});
    for (const name of ['Basis food', 'Basis transport']) {
        await post(page, '/categories/create/', {name, transaction_type: 'EXPENSE'});
    }
    await page.goto('/transactions/create/');
    const account = await page.locator('#id_bank_account option').last().getAttribute('value');
    const card = await page.locator('#id_credit_card option').last().getAttribute('value');
    const food = await page.locator('#id_category option').filter({hasText: /^Basis food$/}).getAttribute('value');
    const transport = await page.locator('#id_category option').filter({hasText: /^Basis transport$/}).getAttribute('value');
    await post(page, '/transactions/create/', {title: 'Basis card purchase', amount: '100.00', category: food,
        transaction_type: 'EXPENSE', payment_channel: 'CREDIT_CARD', credit_card: card, date: `${month(-1)}-10`});
    await post(page, '/transactions/create/', {title: 'Basis account payment', amount: '30.00', category: transport,
        transaction_type: 'EXPENSE', payment_channel: 'ACCOUNT', bank_account: account, date: `${month(-1)}-12`});
    // Consume the creation notices, so they do not shift the screenshots.
    await page.request.get('/categories/');
}

function categories(page) {
    return page.locator('#finance-monthly-analysis [aria-labelledby="category-heading"] .home-category-label');
}

async function settled(page) {
    // Live results and HTMX islands insert HTML before shared initialization
    // and view restoration. Begin the next interaction after both have run.
    await expect(page.locator('#finance-analytics-results')).not.toHaveAttribute('aria-busy', 'true');
    await expect(page.locator('#finance-monthly-analysis')).not.toHaveClass(/htmx-settling/);
    await expect(page.locator('#reports-charts')).not.toHaveClass(/htmx-settling/);
    await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
}

async function tabTo(page, locator, limit = 60) {
    for (let step = 0; step < limit; step++) {
        if (await locator.evaluate(element => element === document.activeElement)) return;
        await page.keyboard.press('Tab');
    }
    await expect(locator).toBeFocused();
}

async function shot(page, info, name) {
    await page.evaluate(() => document.fonts.ready);
    await page.screenshot({path: info.outputPath(`${name}.png`)});
}

async function noHorizontalOverflow(page) {
    const widths = await page.evaluate(() => ({inner: innerWidth, document: document.documentElement.scrollWidth}));
    expect(widths.document).toBeLessThanOrEqual(widths.inner);
}

async function state(page, values) {
    await expect(page).toHaveURL(url => Object.entries(values).every(([key, value]) =>
        value === null ? !url.searchParams.has(key) : url.searchParams.get(key) === value));
    await settled(page);
}

for (const theme of ['light', 'dark']) for (const width of [1440, 390]) {
    test(`Basis radios apply live by keyboard and keep focus and scroll (${theme}, ${width})`, async ({page}, info) => {
        const errors = [];
        page.on('pageerror', error => errors.push(error.message));
        await page.setViewportSize({width, height: width < 640 ? 740 : 900});
        await page.addInitScript(value => localStorage.setItem('theme', value), theme);
        await seed(page, info);
        await page.goto(`/analytics/?month=${month(-1)}`);
        await settled(page);
        const payment = page.locator('#analytics-basis-payment');
        const statement = page.locator('#analytics-basis-statement');
        await expect(payment).toBeChecked();
        await expect(categories(page)).toHaveText(PAYMENT);
        await page.locator('nav.section-nav a').last().focus();
        await page.keyboard.press('Tab');
        await expect(payment).toBeFocused();
        await noHorizontalOverflow(page);
        await shot(page, info, `analytics-en-${theme}-${width}-header-payment`);
        // Keep the focused radio inside the viewport, so that the browser has
        // no reason to scroll when the arrow key moves focus.
        const top = await payment.evaluate(element => element.getBoundingClientRect().top + scrollY);
        const offset = Math.min(200, Math.floor(top - 80));
        expect(offset).toBeGreaterThan(0);
        await page.evaluate(value => window.scrollTo(0, value), offset);
        const before = await page.evaluate(() => scrollY);
        const group = page.locator('#analytics-basis-options .entry-segment-options');
        const slot = await group.boundingBox();
        await page.keyboard.press('ArrowRight');
        await expect(statement).toBeChecked();
        await state(page, {basis: 'statement', month: month(-1)});
        await expect(categories(page)).toHaveText(STATEMENT);
        await expect(statement).toBeFocused();
        expect(await page.evaluate(() => scrollY)).toBe(before);
        // The bold checked label must not move or resize the control.
        const moved = await group.boundingBox();
        for (const key of ['x', 'y', 'width', 'height']) expect(Math.abs(moved[key] - slot[key])).toBeLessThan(1);
        await expect(page.locator('#selected-period-heading')).toHaveText(monthLabel(month(-1)));
        await expect(page.locator('main h1')).toHaveCount(1);
        await page.evaluate(() => window.scrollTo(0, 0));
        await shot(page, info, `analytics-en-${theme}-${width}-header-statement`);
        const caption = page.locator('[aria-labelledby="category-heading"] p.subtle-copy').first();
        await expect(caption).toHaveText(/Recorded in this month · BRL · By statement month/);
        await payment.focus();
        await page.keyboard.press('Space');
        await expect(payment).toBeChecked();
        await state(page, {basis: null, month: month(-1)});
        await expect(categories(page)).toHaveText(PAYMENT);
        await expect(caption).toHaveText(/Recorded in this month · BRL · By payment month/);
        await expect(payment).toBeFocused();
        // The help opens on keyboard focus and stays inside the viewport.
        await page.evaluate(() => window.scrollTo(0, 0));
        await payment.focus();
        await page.keyboard.press('Tab');
        const trigger = page.locator('[aria-controls="analytics-basis-help"]');
        await expect(trigger).toBeFocused();
        const help = page.locator('#analytics-basis-help');
        await expect(help).toBeVisible();
        await expect(help).toContainText('Home uses this basis.');
        const box = await help.boundingBox();
        expect(box.x).toBeGreaterThanOrEqual(12);
        expect(box.x + box.width).toBeLessThanOrEqual(width - 12);
        await noHorizontalOverflow(page);
        await shot(page, info, `analytics-en-${theme}-${width}-basis-help`);
        await page.keyboard.press('Escape');
        await expect(help).toBeHidden();
        expect(errors).toEqual([]);
    });
}

test('Basis survives island links and Back/Forward across live and HTMX entries', async ({page}, info) => {
    await seed(page, info);
    await page.goto(`/analytics/?month=${month(-1)}`);
    await settled(page);
    const payment = page.locator('#analytics-basis-payment');
    const statement = page.locator('#analytics-basis-statement');
    // An open chart-data disclosure keeps its state through the replacement.
    await page.locator('#category-data-table > summary').press('Enter');
    await expect(page.locator('#category-data-table')).toHaveAttribute('open', '');
    await payment.focus();
    await page.keyboard.press('ArrowRight');
    await state(page, {basis: 'statement', month: month(-1)});
    await expect(categories(page)).toHaveText(STATEMENT);
    await expect(page.locator('#category-data-table')).toHaveAttribute('open', '');
    await expect(page.locator('#category-data-table')).toContainText('Basis food');
    // Entry pushed by HTMX: the island link rebases on the live location.
    await page.locator('#analytics-month-previous').press('Enter');
    await state(page, {basis: 'statement', month: month(-2)});
    await expect(page.locator('#selected-period-heading')).toHaveText(monthLabel(month(-2)));
    await expect(statement).toBeChecked();
    await expect(page.locator('#analytics-month-next')).toHaveAttribute('href', /basis=statement/);
    await page.locator('#report-balance-previous').press('Enter');
    await state(page, {basis: 'statement', month: month(-2), charts_offset: '-1'});
    await page.goBack();
    await state(page, {basis: 'statement', month: month(-2), charts_offset: null});
    await page.goBack();
    await state(page, {basis: 'statement', month: month(-1)});
    await expect(statement).toBeChecked();
    await expect(categories(page)).toHaveText(STATEMENT);
    await page.goBack();
    await state(page, {basis: null, month: month(-1)});
    await expect(payment).toBeChecked();
    await expect(categories(page)).toHaveText(PAYMENT);
    await page.goForward();
    await state(page, {basis: 'statement', month: month(-1)});
    await expect(statement).toBeChecked();
    await expect(categories(page)).toHaveText(STATEMENT);
    await page.goForward();
    await state(page, {basis: 'statement', month: month(-2)});
    await expect(statement).toBeChecked();
    await expect(page.locator('#selected-period-heading')).toHaveText(monthLabel(month(-2)));
    // A live request after an HTMX restoration still carries every cursor.
    await page.locator('#analytics-basis-statement').focus();
    await page.keyboard.press('ArrowLeft');
    await state(page, {basis: null, month: month(-2)});
    await expect(page.locator('main h1')).toHaveCount(1);
    await expect(page.locator('#analytics-basis')).toHaveCount(1);
});

for (const first of ['island', 'basis']) {
    test(`One URL keeps a basis change and a pending ${first} request`, async ({page}, info) => {
        await seed(page, info);
        await page.goto(`/analytics/?month=${month(-2)}&charts_offset=0`);
        await settled(page);
        let release;
        const held = new Promise(resolve => { release = resolve; });
        let intercepted;
        const started = new Promise(resolve => { intercepted = resolve; });
        const islands = [], live = [];
        await page.route('**/analytics/?*', async route => {
            const island = route.request().headers()['hx-request'] === 'true';
            (island ? islands : live).push(new URL(route.request().url()));
            const hold = first === 'island' ? island && islands.length === 1 : !island && live.length === 1;
            if (hold) {
                intercepted();
                await held;
            }
            // An aborted request can no longer continue.
            try { await route.continue(); } catch { /* aborted by the page */ }
        });
        try {
            if (first === 'island') {
                await page.locator('#analytics-month-next').press('Enter');
                await started;
                await page.locator('#analytics-basis-payment').focus();
                await page.keyboard.press('ArrowRight');
            } else {
                await page.locator('#analytics-basis-payment').focus();
                await page.keyboard.press('ArrowRight');
                await started;
                await page.locator('#analytics-month-next').press('Enter');
                // The island request waits for the live request.
                await page.waitForTimeout(150);
                expect(islands).toHaveLength(0);
                release();
            }
            await state(page, {basis: 'statement', month: month(-1), charts_offset: '0'});
            release();
            await expect(page.locator('#selected-period-heading')).toHaveText(monthLabel(month(-1)));
            await expect(categories(page)).toHaveText(STATEMENT);
            await expect(page.locator('#analytics-basis-statement')).toBeChecked();
            const last = islands.at(-1);
            expect(last.searchParams.get('basis')).toBe('statement');
            expect(last.searchParams.get('month')).toBe(month(-1));
            expect(islands).toHaveLength(first === 'island' ? 2 : 1);
            expect(live).toHaveLength(1);
            expect(live[0].searchParams.get('month')).toBe(month(-2));
            await page.waitForLoadState('networkidle');
            await expect(page).toHaveURL(url => url.searchParams.get('month') === month(-1)
                && url.searchParams.get('basis') === 'statement');
        } finally {
            release();
            await page.unroute('**/analytics/?*');
        }
    });
}

test('Composition sources follow the basis and a basis change closes an open panel', async ({page}, info) => {
    await page.setViewportSize({width: 1440, height: 900});
    await seed(page, info);
    await page.goto(`/analytics/?month=${month(-1)}`);
    await settled(page);
    const mark = () => page.locator('[aria-labelledby="category-heading"] [data-point]').first();
    await mark().focus();
    await page.keyboard.press('Control');
    let panel = page.locator(`#${await mark().getAttribute('aria-controls')}`);
    await expect(panel).toBeVisible();
    await expect(panel.getByRole('link', {name: /Basis account payment/})).toBeVisible();
    await expect(panel).not.toContainText('Basis card purchase');
    await page.keyboard.press('Escape');
    await expect(panel).toBeHidden();
    await page.locator('#analytics-basis-payment').focus();
    await page.keyboard.press('ArrowRight');
    await state(page, {basis: 'statement'});
    await expect(categories(page)).toHaveText(STATEMENT);
    await mark().focus();
    await page.keyboard.press('Control');
    panel = page.locator(`#${await mark().getAttribute('aria-controls')}`);
    await expect(panel).toBeVisible();
    await expect(panel.getByRole('link', {name: /Basis card purchase/})).toBeVisible();
    await page.keyboard.press('Escape');
    // Open a panel by pointer while the radio keeps keyboard focus, then
    // change the basis: the replaced chart closes and removes its panel.
    await page.locator('#analytics-basis-statement').focus();
    await mark().hover();
    await page.keyboard.press('Control');
    const id = await mark().getAttribute('aria-controls');
    await expect(page.locator(`#${id}`)).toBeVisible();
    await expect(page.locator('#analytics-basis-statement')).toBeFocused();
    await page.keyboard.press('ArrowLeft');
    await state(page, {basis: null});
    await expect(page.locator(`#${id}`)).toHaveCount(0);
    await expect(page.locator('.chart-composition:visible')).toHaveCount(0);
});

test('Basis help stays open during a background island update', async ({page}, info) => {
    await page.setViewportSize({width: 390, height: 740});
    await seed(page, info);
    await page.goto(`/analytics/?month=${month(-1)}`);
    await settled(page);
    await page.locator('#analytics-basis-payment').focus();
    await page.keyboard.press('Tab');
    const trigger = page.locator('[aria-controls="analytics-basis-help"]');
    const help = page.locator('#analytics-basis-help');
    await expect(help).toBeVisible();
    await page.locator('#analytics-month-previous').evaluate(element => {
        window.htmx.ajax('GET', element.href, {source: element, target: '#finance-monthly-analysis', swap: 'outerHTML'});
    });
    await state(page, {month: month(-2)});
    await expect(trigger).toBeFocused();
    await expect(help).toBeVisible();
    const box = await help.boundingBox();
    expect(box.x).toBeGreaterThanOrEqual(12);
    expect(box.x + box.width).toBeLessThanOrEqual(378);
    expect(box.y + box.height).toBeLessThanOrEqual(728);
    await page.keyboard.press('Escape');
    await expect(help).toBeHidden();
});

test('Without JavaScript the basis is a native GET that keeps the present cursors', async ({browser}, info) => {
    const context = await browser.newContext({javaScriptEnabled: false, viewport: {width: 390, height: 740}});
    try {
        const page = await context.newPage();
        await seed(page, info);
        await page.goto(`/analytics/?month=${month(-1)}&charts_offset=-1`);
        const payment = page.locator('#analytics-basis-payment');
        await expect(payment).toBeChecked();
        await payment.focus();
        await page.keyboard.press('ArrowRight');
        await expect(page.locator('#analytics-basis-statement')).toBeChecked();
        const apply = page.locator('#analytics-basis button[type="submit"]');
        await expect(apply).toBeVisible();
        await tabTo(page, apply, 4);
        await page.keyboard.press('Enter');
        await expect(page).toHaveURL(url => url.searchParams.get('basis') === 'statement'
            && url.searchParams.get('month') === month(-1) && url.searchParams.get('charts_offset') === '-1'
            && !url.searchParams.has('instrument_month') && !url.searchParams.has('installment_month'));
        await expect(page.locator('#analytics-basis-statement')).toBeChecked();
        await expect(categories(page)).toHaveText(STATEMENT);
        await noHorizontalOverflow(page);
        await shot(page, info, 'analytics-en-light-390-native-statement');
    } finally { await context.close(); }
});

for (const theme of ['light', 'dark']) {
    test(`pt-BR basis labels wrap inside their segments (${theme})`, async ({page}, info) => {
        await page.addInitScript(value => localStorage.setItem('theme', value), theme);
        await seed(page, info);
        await page.context().addCookies([{name: 'django_language', value: 'pt-br', url: info.project.use.baseURL}]);
        for (const width of [390, 320]) {
            await page.setViewportSize({width, height: 740});
            await page.goto(`/analytics/?month=${month(-1)}&basis=statement`);
            await settled(page);
            await expect(page.locator('#analytics-basis-options legend')).toHaveText('Contar despesas por');
            await expect(page.locator('label[for="analytics-basis-payment"]')).toHaveText('Mês do pagamento');
            await expect(page.locator('label[for="analytics-basis-statement"]')).toHaveText('Mês da fatura');
            await noHorizontalOverflow(page);
            const geometry = await page.evaluate(() => {
                const form = document.getElementById('analytics-basis').getBoundingClientRect();
                return [...document.querySelectorAll('#analytics-basis-options label')].map(label => {
                    const box = label.getBoundingClientRect();
                    return {left: box.left, right: box.right, height: box.height, client: label.clientWidth,
                        scroll: label.scrollWidth, formLeft: form.left, formRight: form.right};
                });
            });
            for (const label of geometry) {
                expect(label.scroll).toBeLessThanOrEqual(label.client);
                expect(label.left).toBeGreaterThanOrEqual(label.formLeft);
                expect(label.right).toBeLessThanOrEqual(label.formRight + 0.5);
                expect(label.height).toBeGreaterThanOrEqual(44);
            }
            await expect(page.locator('[aria-labelledby="category-heading"] p.subtle-copy').first())
                .toContainText('Pelo mês da fatura');
            await shot(page, info, `analytics-pt-br-${theme}-${width}-header-statement`);
            await page.locator('#analytics-basis-statement').focus();
            await page.keyboard.press('Tab');
            await expect(page.locator('#analytics-basis-help')).toBeVisible();
            await expect(page.locator('#analytics-basis-help')).toContainText('O Início usa esta base.');
            const box = await page.locator('#analytics-basis-help').boundingBox();
            expect(box.x).toBeGreaterThanOrEqual(12);
            expect(box.x + box.width).toBeLessThanOrEqual(width - 12);
            await noHorizontalOverflow(page);
            await shot(page, info, `analytics-pt-br-${theme}-${width}-basis-help`);
            await page.keyboard.press('Escape');
        }
    });
}

test('A basis change leaves Analytics without a departure warning', async ({page}, info) => {
    await page.setViewportSize({width: 1440, height: 900});
    await seed(page, info);
    await page.goto(`/analytics/?month=${month(-1)}`);
    await settled(page);
    await page.locator('#analytics-basis-payment').focus();
    await page.keyboard.press('ArrowRight');
    await state(page, {basis: 'statement'});
    await page.locator('[data-app-navigation="desktop"] a[href="/planning/"]').press('Enter');
    await expect(page).toHaveURL(url => url.pathname === '/planning/');
    await expect(page.locator('#departure-confirm')).toBeHidden();
    await expect(page.locator('#finance-analytics')).toHaveCount(0);
});

for (const theme of ['light', 'dark']) for (const width of [1440, 360]) {
    test(`Home labels payment-basis expenses and explains them (${theme}, ${width})`, async ({page}, info) => {
        await page.setViewportSize({width, height: width < 640 ? 740 : 900});
        await page.addInitScript(value => localStorage.setItem('theme', value), theme);
        await seed(page, info);
        await page.goto('/dashboard/?basis=statement');
        const card = page.locator('[aria-labelledby="performance-heading"] .metric-panel')
            .filter({hasText: 'Expenses through today'});
        await expect(card).toContainText('By payment month');
        await expect(page.locator('[aria-labelledby="performance-heading"]')).not.toContainText('By statement month');
        await expect(page.locator('#analytics-basis')).toHaveCount(0);
        await card.scrollIntoViewIfNeeded();
        await noHorizontalOverflow(page);
        await shot(page, info, `home-en-${theme}-${width}-performance-caption`);
        const trigger = page.locator('[aria-controls="dashboard-performance-help"]');
        await page.locator('main').focus().catch(() => {});
        await tabTo(page, trigger);
        const help = page.locator('#dashboard-performance-help');
        await expect(help).toBeVisible();
        await expect(help).toContainText('a card purchase counts in the month its invoice is due');
        const box = await help.boundingBox();
        expect(box.x).toBeGreaterThanOrEqual(12);
        expect(box.x + box.width).toBeLessThanOrEqual(width - 12);
        await shot(page, info, `home-en-${theme}-${width}-performance-help`);
        await page.keyboard.press('Escape');
        await expect(help).toBeHidden();
    });
}
