// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Balance checks and confirmed adjustments (2.0.0 plan, R8), with real keyboard events.
const { test, expect } = require('@playwright/test');

const OPENING = '15/01/2026';

async function post(page, path, fields) {
    const response = await page.request.get(path);
    const csrf = (await response.text()).match(/name="csrfmiddlewaretoken" value="([^"]+)"/)[1];
    const saved = await page.request.post(path, {
        form: { csrfmiddlewaretoken: csrf, ...fields },
        headers: { Referer: response.url() }, maxRedirects: 0,
    });
    expect(saved.status(), (await saved.text()).match(/role="alert"[^>]*>[^<]+/g)?.join(' ')).toBe(302);
    return saved.headers().location;
}

// Page amounts follow the installation number format, so "1,123.45" also
// matches "1.123,45". The pattern escapes the other characters of the text.
function money(text, { whole = true } = {}) {
    const escaped = text.replace(/[.*+?^${}()|[\]\\]/g, '\\$&').replace(/\\\.|,/g, '[.,]').replace(/ /g, '\\s*');
    return new RegExp(whole ? `^${escaped}$` : escaped);
}

// The disposable server and the specs use the UTC date.
function day(offset) {
    const value = new Date();
    value.setUTCDate(value.getUTCDate() - offset);
    const iso = value.toISOString().slice(0, 10);
    const [year, month, date] = iso.split('-');
    return { iso, dmy: `${date}/${month}/${year}` };
}

async function seed(page, info, prefix = 'balance-checks') {
    const username = `${prefix}-${info.workerIndex}-${Date.now()}`;
    await post(page, '/accounts/signup/', { username, email: `${username}@example.test`,
        password1: 'Checks-E2E-2026!', password2: 'Checks-E2E-2026!' });
    await post(page, '/banking/create/', { name: 'Check bank' });
    await page.goto('/banking/accounts/create/');
    const bank = await page.locator('#id_bank option').last().getAttribute('value');
    await post(page, '/banking/accounts/create/', { bank, name: 'Check account', currency: 'BRL',
        opening_balance: '1000', opening_date: '2026-01-15', reserved_amount: '0', planning_enabled: 'on' });
    await page.goto(`/banking/${bank}/`);
    const row = page.locator('article[id^="account-row-"]').first();
    const account = (await row.getAttribute('id')).replace('account-row-', '');
    return { bank, account };
}

async function typeInto(page, locator, text) {
    await locator.focus();
    await page.keyboard.press('ControlOrMeta+A');
    await page.keyboard.press('Backspace');
    if (text) await page.keyboard.type(text);
}

async function tabTo(page, locator, limit = 4) {
    for (let step = 0; step < limit; step++) {
        await page.keyboard.press('Tab');
        if (await locator.evaluate(element => element === document.activeElement)) return;
    }
    await expect(locator).toBeFocused();
}

async function openRowAction(page, checkpointRow, name) {
    const summary = checkpointRow.locator('details[name="checkpoint-actions"] > summary');
    await summary.focus();
    await page.keyboard.press('Enter');
    const link = checkpointRow.locator('.secondary-actions-panel').getByRole('link', { name, exact: true });
    await tabTo(page, link);
    await page.keyboard.press('Enter');
}

function rowFor(page, date) {
    return page.locator('[data-checkpoint-row]').filter({ has: page.getByRole('heading', { name: date, exact: true }) });
}

async function adjustmentCount(page, bank) {
    const audit = await page.context().newPage();
    try {
        await audit.goto(`/banking/${bank}/`);
        return await audit.locator('#bank-activity li').filter({ hasText: 'Balance check adjustment' }).count();
    } finally {
        await audit.close();
    }
}

async function createByKeyboard(page, { date, balance, note, paste }) {
    await typeInto(page, page.locator('#id_date'), date);
    await tabTo(page, page.locator('#id_statement_balance'));
    await page.keyboard.press('ControlOrMeta+A');
    await page.keyboard.press('Backspace');
    if (paste) await page.keyboard.insertText(balance);
    else if (balance) await page.keyboard.type(balance);
    await tabTo(page, page.locator('#id_note'));
    await page.keyboard.press('ControlOrMeta+A');
    await page.keyboard.type(note);
    await tabTo(page, page.getByRole('button', { name: 'Save', exact: true }));
    await page.keyboard.press('Enter');
}

for (const [theme, width] of [['light', 1440], ['dark', 390]]) {
    test(`balance checks record, refuse stale values and remove adjustments (${theme}, ${width})`, async ({ page, context }, info) => {
        await page.setViewportSize({ width, height: 900 });
        await page.addInitScript(value => localStorage.setItem('theme', value), theme);
        const { bank, account } = await seed(page, info);
        const reconciliation = `/banking/accounts/${account}/reconciliation/`;
        const [checked, zero, stale] = [day(3), day(5), day(10)];

        // 1. Account menu: Enter opens it, Tab reaches the new item.
        await page.goto(`/banking/${bank}/`);
        const card = page.locator(`#account-row-${account}`);
        await card.getByRole('link', { name: 'New transaction', exact: true }).focus();
        await page.keyboard.press('Tab');
        const menu = card.locator('details[name="account-updates"]');
        await expect(menu.locator('summary')).toBeFocused();
        await page.keyboard.press('Enter');
        await expect(menu).toHaveAttribute('open', '');
        await tabTo(page, menu.getByRole('link', { name: 'Check bank balance', exact: true }));
        await page.keyboard.press('Enter');
        await expect(page).toHaveURL(new RegExp(`${reconciliation}$`));
        await expect(page.getByText('No balance check yet.', { exact: true })).toBeVisible();

        // 2. New check: cents entry accepts a negative balance.
        await page.getByRole('link', { name: 'New balance check', exact: true }).focus();
        await page.keyboard.press('Enter');
        await expect(page.locator('[data-checkpoint-account]')).toContainText('Check bank · Check account · BRL');
        await typeInto(page, page.locator('#id_date'), checked.dmy);
        await tabTo(page, page.locator('#id_statement_balance'));
        await page.keyboard.type('-12345');
        await expect(page.locator('#id_statement_balance')).toHaveValue('-123.45');
        await tabTo(page, page.locator('#id_note'));
        await page.keyboard.type('Bank app');
        await tabTo(page, page.getByRole('button', { name: 'Save', exact: true }));
        await page.keyboard.press('Enter');
        await expect(page).toHaveURL(new RegExp(`${reconciliation}#checkpoint-\\d+$`));
        const first = rowFor(page, checked.dmy);
        await expect(first.locator('[data-checkpoint-difference]')).toHaveText(money('BRL -1,123.45'));
        await expect(first).toContainText('No adjustment');

        // 3. Invalid input keeps the values and recovers.
        await page.goto(`/banking/accounts/${account}/checkpoints/create/`);
        const cases = [
            [{ date: day(-1).dmy, balance: '100' }, 'date', 'The check date cannot be after today.'],
            [{ date: OPENING.replace('15/', '14/'), balance: '100' }, 'date',
                'The check cannot precede the account opening balance date.'],
            [{ date: checked.dmy, balance: '100' }, 'date', 'This account already has a balance check on this date.'],
            [{ date: zero.dmy, balance: '12.345', paste: true }, 'statement_balance', 'Ensure that there are no more than 2 decimal places.'],
            [{ date: zero.dmy, balance: 'abc' }, 'statement_balance', 'Enter a number.'],
            [{ date: zero.dmy, balance: '' }, 'statement_balance', 'This field is required.'],
        ];
        for (const [values, field, message] of cases) {
            await createByKeyboard(page, { ...values, note: 'Recovery note' });
            await expect(page.locator(`#id_${field}-error-1`)).toHaveText(message);
            const link = page.locator(`[data-form-error-summary] a[href="#id_${field}"]`);
            await expect(link).toContainText(message);
            await expect(page.locator('#id_date')).toHaveValue(values.date);
            await expect(page.locator('#id_note')).toHaveValue('Recovery note');
            if (values.paste || values.balance === 'abc') await expect(page.locator('#id_statement_balance')).toHaveValue(values.balance);
        }
        await createByKeyboard(page, { date: zero.dmy, balance: '100000', note: 'Zero difference' });
        await expect(rowFor(page, zero.dmy).locator('[data-checkpoint-difference]')).toHaveText(money('BRL 0.00'));
        await expect(rowFor(page, zero.dmy).getByRole('link', { name: 'Record adjustment' })).toHaveCount(0);

        // 4. Record the adjustment from the row menu.
        await openRowAction(page, rowFor(page, checked.dmy), 'Record adjustment');
        await expect(page.getByText(money('Record an adjustment of BRL -1,123.45?', { whole: false }))).toBeVisible();
        await expect(page.locator('[data-adjustment-direction]')).toHaveText('Debit');
        await expect(page.locator('[data-adjustment-amount]')).toHaveText(money('BRL 1,123.45'));
        await page.getByRole('button', { name: 'Record adjustment', exact: true }).focus();
        await page.keyboard.press('Enter');
        await expect(page.getByText('Adjustment recorded. The account balance changed; income and expenses are unchanged.')).toBeVisible();
        await expect(rowFor(page, checked.dmy).locator('[data-checkpoint-difference]')).toHaveText(money('BRL 0.00'));
        await expect(rowFor(page, checked.dmy).locator('[data-checkpoint-adjustment]')).toHaveText(money('Adjustment recorded: BRL -1,123.45'));
        await page.goto(`/banking/${bank}/`);
        await expect(card.locator('[data-account-balance]')).toHaveText(money('BRL -123.45'));
        await expect(card.locator('[data-checkpoint-summary]')).toHaveText(money(`Last check ${checked.dmy}: difference BRL 0.00`));
        await page.locator('#bank-activity > summary').focus();
        await page.keyboard.press('Enter');
        const activity = page.locator('#bank-activity li').filter({ hasText: 'Balance check adjustment' });
        await expect(activity).toHaveCount(1);
        await activity.locator('details > summary').focus();
        await page.keyboard.press('Enter');
        await tabTo(page, activity.getByRole('link', { name: 'Open balance check', exact: true }));
        await page.keyboard.press('Enter');
        await expect(page).toHaveURL(new RegExp(`${reconciliation}#checkpoint-\\d+$`));

        // 5. A stale confirmation re-renders and writes nothing.
        await post(page, `/banking/accounts/${account}/checkpoints/create/`, { date: stale.iso, statement_balance: '900.00', note: '' });
        await page.goto(reconciliation);
        await openRowAction(page, rowFor(page, stale.dmy), 'Record adjustment');
        await expect(page.locator('input[name="expected_difference"]')).toHaveValue('-100.00');
        const confirmation = page.url();
        const other = await context.newPage();
        await other.goto(reconciliation);
        await rowFor(other, stale.dmy).locator('details[name="checkpoint-actions"] > summary').press('Enter');
        await rowFor(other, stale.dmy).getByRole('link', { name: 'Edit', exact: true }).press('Enter');
        await typeInto(other, other.locator('#id_statement_balance'), '95000');
        await other.getByRole('button', { name: 'Save', exact: true }).press('Enter');
        await expect(other).toHaveURL(/#checkpoint-\d+$/);
        await other.close();
        await page.getByRole('button', { name: 'Record adjustment', exact: true }).focus();
        await page.keyboard.press('Enter');
        await expect(page.locator('[data-stale-difference]')).toHaveText(money('The difference changed to BRL -50.00. Review it and confirm again.'));
        await expect(page.locator('input[name="expected_difference"]')).toHaveValue('-50.00');
        expect(await adjustmentCount(page, bank)).toBe(1);
        await page.screenshot({ path: info.outputPath(`stale-${theme}-${width}.png`), fullPage: true });

        // 6. A double Enter records one movement.
        await page.getByRole('button', { name: 'Record adjustment', exact: true }).focus();
        await page.keyboard.press('Enter');
        await page.keyboard.press('Enter');
        await expect(page).toHaveURL(new RegExp(`${reconciliation}#checkpoint-\\d+$`));
        await expect(rowFor(page, stale.dmy).locator('[data-checkpoint-difference]')).toHaveText(money('BRL 0.00'));
        expect(await adjustmentCount(page, bank)).toBe(2);
        expect(page.url()).not.toBe(confirmation);
        // The earlier debit of 50.00 also moves the later checks.
        await expect(rowFor(page, zero.dmy).locator('[data-checkpoint-difference]')).toHaveText(money('BRL +50.00'));
        await expect(rowFor(page, checked.dmy).locator('[data-checkpoint-difference]')).toHaveText(money('BRL +50.00'));
        await expect(rowFor(page, checked.dmy).locator('[data-checkpoint-change]')).toHaveText(
            money(`Changed after the check: 0.00 on ${day(0).dmy}, now +50.00. Last change: ${day(0).dmy}`));
        await rowFor(page, checked.dmy).screenshot({ path: info.outputPath(`changed-${theme}-${width}.png`) });

        // 7. Cancel changes nothing; confirming restores the difference.
        await openRowAction(page, rowFor(page, checked.dmy), 'Remove adjustment');
        await expect(page.locator('[data-restored-difference]')).toHaveText(money('BRL -1,073.45'));
        await page.getByRole('link', { name: 'Cancel', exact: true }).focus();
        await page.keyboard.press('Enter');
        await expect(rowFor(page, checked.dmy).locator('[data-checkpoint-difference]')).toHaveText(money('BRL +50.00'));
        await openRowAction(page, rowFor(page, checked.dmy), 'Remove adjustment');
        await page.getByRole('button', { name: 'Remove adjustment', exact: true }).focus();
        await page.keyboard.press('Enter');
        await expect(page.getByText(money('Adjustment removed. The difference is BRL -1,073.45 again.', { whole: false }))).toBeVisible();
        await expect(rowFor(page, checked.dmy).locator('[data-checkpoint-difference]')).toHaveText(money('BRL -1,073.45'));
        await expect(rowFor(page, checked.dmy).locator('[data-checkpoint-adjustment]')).toHaveText('No adjustment');
        expect(await adjustmentCount(page, bank)).toBe(1);

        // 8. Deleting a check also deletes its adjustment.
        await openRowAction(page, rowFor(page, stale.dmy), 'Delete');
        await expect(page.getByText('Deleting this balance check also removes its adjustment movement.')).toBeVisible();
        await page.getByRole('button', { name: 'Delete', exact: true }).focus();
        await page.keyboard.press('Enter');
        await expect(page.getByText('Balance check deleted.')).toBeVisible();
        await expect(rowFor(page, stale.dmy)).toHaveCount(0);
        expect(await adjustmentCount(page, bank)).toBe(0);
        await expect(rowFor(page, checked.dmy).locator('[data-checkpoint-difference]')).toHaveText(money('BRL -1,123.45'));
        await expect(rowFor(page, zero.dmy).locator('[data-checkpoint-difference]')).toHaveText(money('BRL 0.00'));

        // 9. The difference help opens on focus and closes on Escape.
        const help = page.getByRole('button', { name: 'Explain Difference', exact: true });
        await help.focus();
        await expect(page.locator('#checkpoint-difference-help')).toBeVisible();
        await expect(page.locator('#checkpoint-difference-help')).toContainText('Statement balance minus the tracked balance');
        await page.keyboard.press('Escape');
        await expect(page.locator('#checkpoint-difference-help')).toBeHidden();
        const tabindex = await page.locator('[tabindex]').evaluateAll(items => items.map(item => Number(item.getAttribute('tabindex'))).filter(value => value > 0));
        expect(tabindex).toEqual([]);
    });
}

test('cents entry follows the Brazilian Portuguese decimal mark', async ({ page, context }, info) => {
    const { account } = await seed(page, info, 'balance-checks-pt');
    await context.addCookies([{ name: 'django_language', value: 'pt-br', url: info.project.use.baseURL }]);
    await page.goto(`/banking/accounts/${account}/checkpoints/create/`);
    await expect(page.locator('html')).toHaveAttribute('lang', 'pt-br');
    await typeInto(page, page.locator('#id_date'), day(2).dmy);
    await tabTo(page, page.locator('#id_statement_balance'));
    await page.keyboard.type('-12345');
    await expect(page.locator('#id_statement_balance')).toHaveValue('-123,45');
    await page.getByRole('button', { name: 'Salvar', exact: true }).press('Enter');
    await expect(rowFor(page, day(2).dmy).locator('[data-checkpoint-difference]')).toHaveText(money('BRL -1,123.45'));
    await expect(page.getByRole('heading', { name: 'Conferências de saldo', exact: true })).toBeVisible();
});

test('balance checks work without JavaScript', async ({ browser }, info) => {
    const context = await browser.newContext({ javaScriptEnabled: false, viewport: { width: 390, height: 844 } });
    try {
        const page = await context.newPage();
        const { bank, account } = await seed(page, info, 'balance-checks-native');
        const reconciliation = `/banking/accounts/${account}/reconciliation/`;
        const checked = day(4);
        await page.goto(`/banking/accounts/${account}/checkpoints/create/`);
        await expect(page.locator('#id_statement_balance')).toHaveAttribute('type', 'number');
        await page.locator('#id_date').fill(checked.dmy);
        await page.locator('#id_statement_balance').fill('-123.45');
        await page.getByRole('button', { name: 'Save', exact: true }).press('Enter');
        await expect(page).toHaveURL(new RegExp(`${reconciliation}#checkpoint-\\d+$`));
        const row = rowFor(page, checked.dmy);
        await expect(row.locator('[data-checkpoint-difference]')).toHaveText(money('BRL -1,123.45'));
        await row.getByRole('link', { name: 'Record adjustment', exact: true }).first().press('Enter');
        await page.getByRole('button', { name: 'Record adjustment', exact: true }).press('Enter');
        await expect(row.locator('[data-checkpoint-difference]')).toHaveText(money('BRL 0.00'));
        expect(await adjustmentCount(page, bank)).toBe(1);
        await row.locator('details[name="checkpoint-actions"] > summary').press('Enter');
        await row.getByRole('link', { name: 'Remove adjustment', exact: true }).press('Enter');
        await page.getByRole('button', { name: 'Remove adjustment', exact: true }).press('Enter');
        await expect(row.locator('[data-checkpoint-difference]')).toHaveText(money('BRL -1,123.45'));
        expect(await adjustmentCount(page, bank)).toBe(0);
    } finally {
        await context.close();
    }
});
