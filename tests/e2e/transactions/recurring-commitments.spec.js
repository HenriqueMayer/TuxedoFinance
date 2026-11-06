// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Monthly schedule of recurring sources (2.0.0 plan, R4, package 3.2), with real keyboard events.
// The disposable server and these specs use the UTC date. All values are synthetic.
const { test, expect } = require('@playwright/test');

const RENT = 'Apartment rent with a deliberately long descriptive title for the monthly schedule';
// Django's similarity validator compares the password with the generated username and email;
// these words share no stem with them, so signup cannot fail by chance on the timestamp digits.
const PASSWORD = 'Quartz-Violin-Harbor-58!';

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

// Page amounts follow the installation number format: "1,123.45" also matches "1.123,45".
function money(text) {
    return new RegExp(text.replace(/[.*+?^${}()|[\]\\]/g, '\\$&').replace(/\\\.|,/g, '[.,]'));
}

// A month relative to the current UTC month: { key: 'YYYY-MM', mm, yyyy, day(d) -> 'DD/MM/YYYY', iso(d) }.
function month(offset) {
    const now = new Date();
    const value = new Date(Date.UTC(now.getUTCFullYear(), now.getUTCMonth() + offset, 1));
    const yyyy = String(value.getUTCFullYear());
    const mm = String(value.getUTCMonth() + 1).padStart(2, '0');
    return {
        key: `${yyyy}-${mm}`, mm, yyyy,
        name: value.toLocaleString('en-US', { month: 'long', year: 'numeric', timeZone: 'UTC' }),
        day: d => `${String(d).padStart(2, '0')}/${mm}/${yyyy}`,
        iso: d => `${yyyy}-${mm}-${String(d).padStart(2, '0')}`,
    };
}

function utcToday(offset = 0) {
    const value = new Date();
    value.setUTCDate(value.getUTCDate() + offset);
    const [yyyy, mm, dd] = value.toISOString().slice(0, 10).split('-');
    return `${dd}/${mm}/${yyyy}`;
}

async function seed(page, info, prefix = 'commitments') {
    const username = `${prefix}-${info.workerIndex}-${Date.now()}`;
    await post(page, '/accounts/signup/', { username, email: `${username}@example.test`,
        password1: PASSWORD, password2: PASSWORD });
    await post(page, '/banking/create/', { name: 'Commitments bank' });
    await page.goto('/banking/accounts/create/');
    const bank = await page.locator('#id_bank option').last().getAttribute('value');
    await post(page, '/banking/accounts/create/', { bank, name: 'Household checking', currency: 'BRL',
        opening_balance: '5000', opening_date: month(-13).iso(1) });
    await post(page, '/categories/create/', { name: 'Household commitments', transaction_type: 'EXPENSE' });
    await page.goto('/transactions/create/');
    const account = await page.locator('#id_bank_account option').last().getAttribute('value');
    const category = await page.locator('#id_category option').filter({ hasText: /^Household commitments$/ })
        .getAttribute('value');
    await post(page, '/banking/credit-cards/create/', { account, name: 'Household card', card_type: 'PHYSICAL',
        closing_day: '10', due_day: '17' });
    await page.goto('/transactions/create/');
    const card = await page.locator('#id_credit_card option').last().getAttribute('value');
    const base = { transaction_type: 'EXPENSE', category, installments: '1', is_fixed: 'on' };
    await post(page, '/transactions/create/', { ...base, title: RENT, amount: '100.00',
        payment_channel: 'ACCOUNT', bank_account: account, date: month(-5).iso(10) });
    await post(page, '/transactions/create/', { ...base, title: 'Internet', amount: '80.00',
        payment_channel: 'ACCOUNT', bank_account: account, date: month(-3).iso(2) });
    await post(page, '/transactions/create/', { ...base, title: 'Streaming', amount: '39.90',
        payment_channel: 'CREDIT_CARD', credit_card: card, date: month(-4).iso(20) });
    const ids = {};
    for (const [key, title] of [['rent', RENT], ['internet', 'Internet'], ['streaming', 'Streaming']]) {
        await page.goto(`/transactions/?q=${encodeURIComponent(title)}`);
        const href = await page.locator('#transaction-results a[href*="/edit/"]').filter({ hasText: 'Edit' })
            .first().getAttribute('href');
        ids[key] = href.match(/\/transactions\/(\d+)\/edit\//)[1];
    }
    return { bank, account, ...ids };
}

async function typeInto(page, locator, text) {
    await locator.focus();
    await page.keyboard.press('ControlOrMeta+A');
    await page.keyboard.press('Backspace');
    if (text) await page.keyboard.type(text);
}

// A fresh native month input receives focus on its month segment.
async function typeMonth(page, locator, value) {
    await locator.focus();
    await page.keyboard.type(value.mm);
    await page.keyboard.press('ArrowRight');
    await page.keyboard.type(value.yyyy);
    await expect(locator).toHaveValue(value.key);
}

async function tabTo(page, locator, limit = 6) {
    for (let step = 0; step < limit; step++) {
        await page.keyboard.press('Tab');
        if (await locator.evaluate(element => element === document.activeElement)) return;
    }
    await expect(locator).toBeFocused();
}

function monthRow(page, value) {
    return page.locator(`#month-${value.key}`);
}

// Open the row menu of a month by keyboard and activate one of its items with Enter.
async function monthAction(page, value, name) {
    const summary = monthRow(page, value).locator('details[name="schedule-month-actions"] > summary');
    await summary.focus();
    const scrolled = await page.evaluate(() => window.scrollY);
    await page.keyboard.press('Enter');
    await expect(monthRow(page, value).locator('details[name="schedule-month-actions"]')).toHaveAttribute('open', '');
    // Opening the menu keeps the focus on its trigger and the page position.
    await expect(summary).toBeFocused();
    expect(await page.evaluate(() => window.scrollY)).toBe(scrolled);
    const item = monthRow(page, value).locator('.secondary-actions-panel').getByRole(
        name === 'Undo month change' ? 'button' : 'link', { name, exact: true });
    await tabTo(page, item);
    await page.keyboard.press('Enter');
}

async function startScrolled(page) {
    await page.evaluate(() => window.scrollTo(0, Math.min(240, document.documentElement.scrollHeight)));
    return page.evaluate(() => window.scrollY);
}

// On a phone, the last form action stays above the fixed bottom navigation at the end of the page.
async function finalActionAboveNavigation(page, action) {
    const dock = page.locator('.app-bottom-navigation');
    if (!(await dock.isVisible())) return;
    await page.evaluate(() => window.scrollTo(0, document.documentElement.scrollHeight));
    const bounds = await action.boundingBox();
    const bar = await dock.boundingBox();
    expect(bounds.y + bounds.height, 'Final action stays above the bottom navigation').toBeLessThanOrEqual(bar.y);
}

async function balance(page, bank, account) {
    const audit = await page.context().newPage();
    try {
        await audit.goto(`/banking/${bank}/`);
        const text = await audit.locator(`#account-row-${account} [data-account-balance]`).textContent();
        return text.replace(/BRL/, '').trim();
    } finally {
        await audit.close();
    }
}

function scheduleUrl(id) {
    return new RegExp(`/transactions/${id}/schedule/(\\?[^#]*)?(#month-\\d{4}-\\d{2})?$`);
}

for (const [theme, width] of [['light', 1440], ['dark', 390]]) {
    test(`change amount from a month, skip and undo by keyboard (${theme}, ${width})`, async ({ page }, info) => {
        await page.setViewportSize({ width, height: 860 });
        await page.addInitScript(value => localStorage.setItem('theme', value), theme);
        page.on('dialog', dialog => dialog.accept());
        const data = await seed(page, info);

        // 1. List row menu: Enter opens it, Tab reaches Monthly schedule.
        await page.goto(`/transactions/?q=${encodeURIComponent('Apartment')}`);
        const row = page.locator('#transaction-results li').filter({ hasText: RENT });
        const summary = row.locator('details.compact-menu > summary');
        await summary.focus();
        await page.keyboard.press('Enter');
        await tabTo(page, row.getByRole('link', { name: 'Monthly schedule', exact: true }));
        await page.keyboard.press('Enter');
        await expect(page).toHaveURL(scheduleUrl(data.rent));
        await expect(page.locator('h1')).toHaveText(RENT);
        await expect(monthRow(page, month(0))).toHaveAttribute('aria-current', 'date');
        await expect(page.locator('[data-schedule-month]')).toHaveCount(15);

        // 2. Change amount from month: invalid first month, then 0.00, then a valid change submitted with Enter.
        await startScrolled(page);
        await page.getByRole('link', { name: 'Change amount from month…', exact: true }).press('Enter');
        await expect(page).toHaveURL(/\/schedule\/amount\/\?next=/);
        const monthInput = page.locator('#id_month');
        // The default is the month of the next occurrence (day 10).
        await expect(monthInput).toHaveValue(month(new Date().getUTCDate() > 10 ? 1 : 0).key);
        await typeMonth(page, monthInput, month(-5));
        await tabTo(page, page.locator('#id_amount'));
        await typeInto(page, page.locator('#id_amount'), '125.00');
        await page.keyboard.press('Enter');
        await expect(page.locator('[data-form-error-summary]')).toBeVisible();
        await expect(page.locator('#id_month-error-1')).toHaveText(
            'Choose a month after the first month of this schedule. To change every month, edit the transaction.');
        await expect(monthInput).toHaveValue(month(-5).key);
        await expect(page.locator('#id_amount')).toHaveValue('125.00');
        const summaryLink = page.locator('[data-form-error-summary] a[data-error-field="month"]');
        await summaryLink.focus();
        await page.keyboard.press('Enter');
        await expect(monthInput).toBeFocused();
        // Leaving an invalid bound form warns; Escape keeps editing.
        await page.locator('nav a[href="/transactions/"]:visible').first().focus();
        await page.keyboard.press('Enter');
        await expect(page.locator('#departure-confirm')).toHaveAttribute('open', '');
        await page.keyboard.press('Escape');
        await expect(page.locator('#departure-confirm')).not.toHaveAttribute('open', '');
        await expect(page).toHaveURL(/\/schedule\/amount\//);

        await page.goto(page.url());
        await typeMonth(page, page.locator('#id_month'), month(2));
        await typeInto(page, page.locator('#id_amount'), '0.00');
        await page.keyboard.press('Enter');
        await expect(page.locator('#id_amount-error-1')).toHaveText('Ensure this value is greater than or equal to 0.01.');
        await expect(page.locator('#id_amount')).toHaveValue('0.00');
        await finalActionAboveNavigation(page, page.getByRole('link', { name: 'Cancel', exact: true }));
        await typeInto(page, page.locator('#id_amount'), '125.00');
        await page.keyboard.press('Enter');
        await expect(page).toHaveURL(new RegExp(`/schedule/\\?next=[^#]+#month-${month(2).key}$`));
        await expect(monthRow(page, month(2))).toBeInViewport();
        await expect(page.getByText(`Amount changed from ${month(2).name} on.`, { exact: true })).toBeVisible();
        await expect(monthRow(page, month(1)).locator('[data-schedule-amount-value]')).toHaveText(money('BRL 100.00'));
        await expect(monthRow(page, month(2)).locator('[data-schedule-amount-value]')).toHaveText(money('BRL 125.00'));
        await expect(monthRow(page, month(-1)).locator('[data-schedule-amount-value]')).toHaveText(money('BRL 100.00'));
        await expect(page.locator(`[data-schedule-amount="${month(2).key}"]`)).toContainText(money('BRL 125.00'));

        // 3. Skip with Enter and Space; undo restores the scheduled month.
        const before = await startScrolled(page);
        await monthAction(page, month(1), 'Skip this month');
        await expect(page).toHaveURL(new RegExp(`/schedule/${month(1).key}/skip/`));
        const skip = page.getByRole('button', { name: 'Skip this month', exact: true });
        await expect(skip).not.toBeFocused();
        await finalActionAboveNavigation(page, page.getByRole('link', { name: 'Cancel', exact: true }));
        await skip.focus();
        await page.keyboard.press('Space');
        await expect(page).toHaveURL(new RegExp(`#month-${month(1).key}$`));
        await expect(monthRow(page, month(1)).locator('[data-schedule-status]')).toHaveText('Skipped');
        await expect(monthRow(page, month(1))).toBeInViewport();
        expect(before).toBeGreaterThan(0);
        await monthAction(page, month(1), 'Undo month change');
        await expect(monthRow(page, month(1)).locator('[data-schedule-status]')).toHaveText('Scheduled');
        await expect(monthRow(page, month(1))).toBeInViewport();
        // A crafted POST for a month without an occurrence is refused.
        const csrf = (await (await page.request.get(page.url())).text()).match(/name="csrfmiddlewaretoken" value="([^"]+)"/)[1];
        const refused = await page.request.post(`/transactions/${data.rent}/schedule/${month(-8).key}/skip/`, {
            form: { csrfmiddlewaretoken: csrf }, headers: { Referer: page.url() }, maxRedirects: 0 });
        expect(refused.status()).toBe(404);
    });
}

for (const [theme, width] of [['light', 1440], ['dark', 390]]) {
    test(`the edit-form effect shows the stored amount and the pending change from a month (${theme}, ${width})`, async ({ page }, info) => {
        await page.setViewportSize({ width, height: 860 });
        await page.addInitScript(value => localStorage.setItem('theme', value), theme);
        page.on('dialog', dialog => dialog.accept());
        const data = await seed(page, info, 'commitment-preview');
        await page.goto(`/transactions/${data.rent}/edit/`);
        // The default first month of the new amount is the month of the next occurrence (day 10).
        const from = month(new Date().getUTCDate() > 10 ? 1 : 0);
        const effect = page.locator('#financial-effect-region');
        await typeInto(page, page.locator('#id_amount'), '130.00');
        await expect(page.locator('#amount-scope-fields')).toBeVisible();
        const fromMonth = page.locator('#id_amount_scope_0');
        await expect(fromMonth).toBeChecked();
        await expect(page.locator('#id_amount_scope_month')).toHaveValue(from.key);
        // The automatic preview: the months before the selected month keep the stored amount.
        await expect(effect.locator('[data-effect-amount-changes]')).toContainText(money(`from ${from.name}, BRL 130.00`));
        await expect(effect.locator('.financial-effect-values')).toContainText(money('BRL 100.00'));
        // Every month: the new amount is the amount of every month, without an amount change.
        await fromMonth.focus();
        await page.keyboard.press('ArrowDown');
        await expect(page.locator('#id_amount_scope_1')).toBeChecked();
        await expect(effect.locator('[data-effect-amount-changes]')).toHaveCount(0);
        await expect(effect.locator('.financial-effect-values')).toContainText(money('BRL 130.00'));
        await page.keyboard.press('ArrowUp');
        await expect(fromMonth).toBeChecked();
        await expect(effect.locator('[data-effect-amount-changes]')).toContainText(money(`from ${from.name}, BRL 130.00`));
        // Review financial effect (a native POST) shows the same values and saves nothing.
        await page.getByRole('button', { name: 'Review financial effect', exact: true }).focus();
        await page.keyboard.press('Enter');
        await expect(page.locator('#id_amount')).toHaveValue('130.00');
        await expect(effect.locator('.financial-effect-values')).toContainText(money('BRL 100.00'));
        await expect(effect.locator('[data-effect-amount-changes]')).toContainText(money(`from ${from.name}, BRL 130.00`));
        await page.goto(`/transactions/${data.rent}/schedule/`);
        await expect(page.locator('[data-schedule-amount]')).toHaveCount(0);
    });
}

test('adjust an account month through the calendar and a card month without a date', async ({ page }, info) => {
    await page.setViewportSize({ width: 1280, height: 860 });
    const data = await seed(page, info, 'commitment-adjust');
    await page.goto(`/transactions/${data.rent}/schedule/`);
    await monthAction(page, month(-1), 'Adjust this month');
    await expect(page.locator('h1')).toHaveText('Adjust this month');
    const amount = page.locator('#id_amount');
    const day = page.locator('#id_date');
    await expect(day).toHaveValue(month(-1).day(10));
    await typeInto(page, amount, '110.00');
    // A date outside the month is refused and keeps the values.
    await tabTo(page, day);
    await page.keyboard.press('ControlOrMeta+A');
    await page.keyboard.type(month(0).day(3));
    await tabTo(page, page.getByRole('button', { name: 'Save', exact: true }));
    await page.keyboard.press('Enter');
    await expect(page.locator('#id_date-error-1')).toHaveText(`The date must be in ${month(-1).name}.`);
    await expect(amount).toHaveValue('110.00');
    // The calendar: Enter opens it, ArrowLeft moves one day, Enter commits.
    await typeInto(page, day, month(-1).day(10));
    await page.keyboard.press('Enter');
    await expect(page.locator('dialog#date-picker')).toHaveAttribute('open', '');
    await page.keyboard.press('ArrowLeft');
    await page.keyboard.press('Enter');
    await expect(day).toHaveValue(month(-1).day(9));
    await expect(day).toBeFocused();
    await tabTo(page, page.getByRole('button', { name: 'Save', exact: true }));
    await page.keyboard.press('Enter');
    await expect(page).toHaveURL(new RegExp(`#month-${month(-1).key}$`));
    const adjusted = monthRow(page, month(-1));
    await expect(adjusted).toBeInViewport();
    await expect(adjusted.locator('[data-schedule-status]')).toHaveText('Adjusted');
    await expect(adjusted.locator('[data-schedule-amount-value]')).toHaveText(money('BRL 110.00'));
    await expect(adjusted.locator('[data-schedule-was]')).toHaveText(money('was 100.00'));
    await expect(adjusted.locator('[data-schedule-date]')).toHaveText(month(-1).day(9));

    // A card month: its statement does not move, so the form has no date.
    await page.goto(`/transactions/${data.streaming}/schedule/`);
    await expect(monthRow(page, month(-1)).locator('h3')).toContainText(/^Statement /);
    await monthAction(page, month(-1), 'Adjust this month');
    await expect(page.locator('#id_date')).toHaveCount(0);
    await expect(page.locator('[data-statement-warning]')).toContainText('Its recorded settlement changes too.');
    await typeInto(page, page.locator('#id_amount'), '35.00');
    await page.keyboard.press('Enter');
    await expect(monthRow(page, month(-1)).locator('[data-schedule-status]')).toHaveText('Adjusted');
});

test('confirmation from the edit form, waiting months and a confirmed payment', async ({ page }, info) => {
    await page.setViewportSize({ width: 390, height: 844 });
    page.on('dialog', dialog => dialog.accept());
    const data = await seed(page, info, 'commitment-confirm');
    const recorded = await balance(page, data.bank, data.account);
    await page.goto(`/transactions/${data.internet}/edit/?next=${encodeURIComponent('/transactions/?q=Internet')}`);
    const checkbox = page.locator('#id_requires_confirmation');
    await expect(checkbox).not.toBeChecked();
    await expect(page.locator('#confirmation-start-fields')).toBeHidden();
    await finalActionAboveNavigation(page, page.getByRole('button', { name: 'Review financial effect', exact: true }));
    await checkbox.focus();
    await page.keyboard.press('Space');
    await expect(checkbox).toBeChecked();
    await expect(checkbox).toBeFocused();
    const start = page.locator('#id_confirmation_start');
    await expect(start).toBeVisible();
    await expect(start).toHaveValue(month(0).key);
    await tabTo(page, start);
    await page.keyboard.type(month(-1).mm);
    await page.keyboard.press('ArrowRight');
    await page.keyboard.type(month(-1).yyyy);
    await expect(start).toHaveValue(month(-1).key);
    await page.getByRole('button', { name: 'Save', exact: true }).focus();
    await page.keyboard.press('Enter');
    await expect(page).toHaveURL(/\/transactions\/\?q=Internet$/);

    // The expected month leaves the recorded bank cash: its posted movement is withdrawn.
    const withheld = await balance(page, data.bank, data.account);
    expect(withheld).not.toBe(recorded);
    await page.goto('/transactions/');
    await expect(page.locator('[data-confirmation-notice]')).toContainText(/wait|waits for confirmation/);
    await page.locator('[data-confirmation-notice] a', { hasText: 'Internet' }).focus();
    await page.keyboard.press('Enter');
    await expect(page).toHaveURL(new RegExp(`/transactions/${data.internet}/schedule/.*#month-${month(-1).key}$`));
    const waiting = monthRow(page, month(-1));
    await expect(waiting.locator('[data-schedule-status]')).toHaveText('Waiting for confirmation');
    await expect(page.locator('[data-schedule-confirmation]')).toHaveText(`On from ${month(-1).name}`);

    // A future date is refused; Enter in the amount field confirms the month.
    await waiting.locator('[data-schedule-confirm]').focus();
    await page.keyboard.press('Enter');
    await expect(page.locator('h1')).toHaveText('Confirm');
    await typeInto(page, page.locator('#id_date'), utcToday(1));
    await page.locator('#id_amount').focus();
    await page.keyboard.press('Enter');
    await expect(page.locator('#id_date-error-1')).toHaveText('A confirmation date cannot be in the future.');
    await finalActionAboveNavigation(page, page.getByRole('link', { name: 'Cancel', exact: true }));
    await typeInto(page, page.locator('#id_date'), month(-1).day(4));
    await typeInto(page, page.locator('#id_amount'), '82.50');
    await page.keyboard.press('Enter');
    await expect(monthRow(page, month(-1)).locator('[data-schedule-status]')).toHaveText('Confirmed');
    const confirmed = await balance(page, data.bank, data.account);
    const value = text => Number(text.replace(/[.,](\d{2})$/, '#$1').replace(/[.,\s]/g, '').replace('#', '.'));
    expect(value(confirmed)).toBeCloseTo(value(withheld) - 82.5, 2);
});

test('filters survive the schedule, Save and Cancel; row menus keep their target', async ({ page }, info) => {
    await page.setViewportSize({ width: 1280, height: 860 });
    page.on('dialog', dialog => dialog.accept());
    const data = await seed(page, info, 'commitment-origin');
    const origin = `/transactions/?q=Apartment&month=${month(0).key}`;
    await page.goto(origin);
    const row = page.locator('#transaction-results li').filter({ hasText: RENT });
    await row.locator('details.compact-menu > summary').click();
    await row.getByRole('link', { name: 'Monthly schedule', exact: true }).click();
    const schedule = page.url();
    expect(new URL(schedule).searchParams.get('next')).toBe(origin);

    // Cancel returns to the schedule with its origin, without the month anchor.
    await monthAction(page, month(1), 'Adjust this month');
    await page.getByRole('link', { name: 'Cancel', exact: true }).focus();
    await page.keyboard.press('Enter');
    await expect(page).toHaveURL(schedule);
    // Save returns with the anchor; the origin of the schedule is unchanged.
    await monthAction(page, month(1), 'Adjust this month');
    await typeInto(page, page.locator('#id_amount'), '99.00');
    await page.keyboard.press('Enter');
    await expect(page).toHaveURL(`${schedule}#month-${month(1).key}`);
    expect(new URL(page.url()).searchParams.get('next')).toBe(origin);

    // Pointer travel across the neighbouring row keeps the chosen menu and its target.
    const first = monthRow(page, month(2)).locator('details[name="schedule-month-actions"]');
    const second = monthRow(page, month(3)).locator('details[name="schedule-month-actions"]');
    await first.locator('summary').click();
    await expect(first).toHaveAttribute('open', '');
    const across = await second.locator('summary').boundingBox();
    await page.mouse.move(across.x + across.width / 2, across.y + across.height / 2, { steps: 6 });
    const target = await first.getByRole('link', { name: 'Skip this month', exact: true }).boundingBox();
    await page.mouse.move(target.x + target.width / 2, target.y + target.height / 2, { steps: 6 });
    await expect(first).toHaveAttribute('open', '');
    await expect(second).not.toHaveAttribute('open', '');
    await first.getByRole('link', { name: 'Skip this month', exact: true }).click();
    await expect(page).toHaveURL(new RegExp(`/schedule/${month(2).key}/skip/`));
    await page.goBack();
    // Escape closes a keyboard-opened menu and returns focus to its trigger.
    const trigger = second.locator('summary');
    await trigger.focus();
    await page.keyboard.press('Enter');
    await expect(second).toHaveAttribute('open', '');
    await page.keyboard.press('Tab');
    await page.keyboard.press('Escape');
    await expect(second).not.toHaveAttribute('open', '');
    await expect(trigger).toBeFocused();
    // The window navigation is a read-only GET without a departure warning.
    await page.locator('#schedule-next').focus();
    await page.keyboard.press('Enter');
    await expect(page).toHaveURL(new RegExp(`from=${month(12).key}`));
    await expect(page.locator('#departure-confirm')).not.toHaveAttribute('open', '');
});

test('help popovers open on hover and focus, close on leave and Escape, and toggle by touch', async ({ browser, page }, info) => {
    await page.setViewportSize({ width: 1280, height: 860 });
    page.on('dialog', dialog => dialog.accept());
    const data = await seed(page, info, 'commitment-help');
    const pages = [
        [`/transactions/${data.rent}/schedule/`, 'schedule-status-help', async () => {}],
        [`/transactions/${data.rent}/edit/`, 'confirmation-help', async () => {}],
        [`/transactions/${data.rent}/edit/`, 'amount-scope-help', async target => {
            await typeInto(target, target.locator('#id_amount'), '12000');
        }],
    ];
    for (const [path, id, prepare] of pages) {
        await page.goto(path);
        await prepare(page);
        const trigger = page.locator(`[data-help-trigger][aria-controls="${id}"]`);
        const tooltip = page.locator(`#${id}`);
        await expect(trigger).toBeVisible();
        await trigger.hover();
        await expect(tooltip).toBeVisible();
        const box = await tooltip.boundingBox();
        expect(box.width).toBeGreaterThan(280);
        expect(box.x).toBeGreaterThanOrEqual(0);
        expect(box.x + box.width).toBeLessThanOrEqual(1280);
        await page.mouse.move(5, 5);
        await expect(tooltip).toBeHidden();
        await trigger.focus();
        await page.keyboard.press('Shift+Tab');
        await page.keyboard.press('Tab');
        await expect(trigger).toBeFocused();
        await expect(tooltip).toBeVisible();
        await page.keyboard.press('Escape');
        await expect(tooltip).toBeHidden();
        await expect(trigger).toBeFocused();
    }
    const touch = await browser.newContext({ hasTouch: true, isMobile: true, viewport: { width: 390, height: 844 },
        storageState: await page.context().storageState() });
    const phone = await touch.newPage();
    await phone.goto(`/transactions/${data.rent}/schedule/`);
    const trigger = phone.locator('[data-help-trigger][aria-controls="schedule-status-help"]');
    await trigger.tap();
    await expect(phone.locator('#schedule-status-help')).toBeVisible();
    await phone.locator('h1').tap();
    await expect(phone.locator('#schedule-status-help')).toBeHidden();
    await touch.close();
});

test('without JavaScript every action completes by native POST and the scope choice is visible', async ({ browser, page }, info) => {
    const data = await seed(page, info, 'commitment-nojs');
    const context = await browser.newContext({ javaScriptEnabled: false, viewport: { width: 390, height: 844 },
        storageState: await page.context().storageState() });
    const native = await context.newPage();
    try {
        const schedule = `/transactions/${data.rent}/schedule/`;
        // Change amount from month.
        await native.goto(`/transactions/${data.rent}/schedule/amount/?month=${month(2).key}&next=${encodeURIComponent(schedule)}`);
        await native.locator('#id_amount').fill('130.00');
        await native.getByRole('button', { name: 'Save', exact: true }).click();
        await expect(native).toHaveURL(new RegExp(`#month-${month(2).key}$`));
        await expect(monthRow(native, month(2)).locator('[data-schedule-amount-value]')).toHaveText(money('BRL 130.00'));
        // The help fallback is a native disclosure.
        await expect(native.locator('noscript').first()).toBeAttached();
        await native.locator('.help-fallback > summary').first().click();
        await expect(native.locator('.help-fallback-content').first()).toBeVisible();
        // Skip, then undo inside the native details menu.
        await native.goto(`/transactions/${data.rent}/schedule/${month(1).key}/skip/?next=${encodeURIComponent(schedule)}`);
        await native.getByRole('button', { name: 'Skip this month', exact: true }).click();
        await expect(monthRow(native, month(1)).locator('[data-schedule-status]')).toHaveText('Skipped');
        await monthRow(native, month(1)).locator('details > summary').click();
        await monthRow(native, month(1)).getByRole('button', { name: 'Undo month change', exact: true }).click();
        await expect(monthRow(native, month(1)).locator('[data-schedule-status]')).toHaveText('Scheduled');
        // Adjust with a typed date.
        await native.goto(`/transactions/${data.rent}/schedule/${month(-1).key}/adjust/`);
        await native.locator('#id_date').fill(month(-1).day(8));
        await native.getByRole('button', { name: 'Save', exact: true }).click();
        await expect(monthRow(native, month(-1)).locator('[data-schedule-date]')).toHaveText(month(-1).day(8));
        // Remove the amount change.
        await native.getByRole('button', { name: /^Remove/ }).click();
        await expect(native.locator('[data-schedule-amount]')).toHaveCount(0);
        // The edit form renders the scope choice and the confirmation setting.
        await native.goto(`/transactions/${data.rent}/edit/`);
        await expect(native.locator('#amount-scope-fields')).toBeVisible();
        await expect(native.locator('#id_amount_scope_0')).toBeChecked();
        await native.locator('#id_amount').fill('140.00');
        await native.locator('#id_amount_scope_month').fill(month(3).key);
        await native.locator('#id_requires_confirmation').check();
        await native.locator('#id_confirmation_start').fill(month(-1).key);
        await native.getByRole('button', { name: 'Save', exact: true }).click();
        await expect(native).toHaveURL(/\/transactions\/$/);
        await native.goto(schedule);
        await expect(native.locator(`[data-schedule-amount="${month(3).key}"]`)).toContainText(money('BRL 140.00'));
        await expect(monthRow(native, month(-1)).locator('[data-schedule-status]')).toHaveText('Waiting for confirmation');
        // Confirm with the default values.
        await native.goto(`/transactions/${data.rent}/schedule/${month(-1).key}/confirm/`);
        await native.getByRole('button', { name: 'Save', exact: true }).click();
        await expect(monthRow(native, month(-1)).locator('[data-schedule-status]')).toHaveText('Confirmed');
    } finally {
        await context.close();
    }
});
