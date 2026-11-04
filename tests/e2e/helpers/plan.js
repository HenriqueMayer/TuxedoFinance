// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Browser fixture of the Plan area: data set S of docs/v2/plan-area.md,
// relative to today. The disposable server uses the real UTC date and has
// no clock override, so exact J1-J7 numbers are asserted in Django tests
// (fixed clock 2026-11-10). This fixture keeps the S relations on today D:
//
// - "Checking" opens with 900.00 on the first day of the previous month.
//   A salary of 4,800.00 (fixed) arrives on day 1 of this month and the
//   spending without a card (640 + 820 + 240 = 1,700.00) is on day 1, so
//   the account has 4,000.00 today. "Emergency fund" reserves 300.00 of it
//   and plans 500.00 per month: available now is 3,700.00.
// - "Card A" closes on day 1 and is due on day D + 1. Its invoice of this
//   month (a 1,800.00 purchase on day 15 of the previous month) is still
//   due; purchases from today on go to the invoice of the next month
//   (650.00 so far, as in S).
// - Rent of 1,200.00 (fixed, by PIX) is due on day D + 1.
// - The spending target is 5,000.00 from this month on.
//
// Then Left to spend is 200.00 (3,700 - 1,800 - 1,200 - 500), limited by
// cash, and the plan remainder is 300.00. The fixture needs a day before
// today and two days after it in this month; `planSkipReason` names the
// days when that is not possible.
const {expect} = require('@playwright/test');

const PASSWORD = 'Tuxedo-E2E-2026!';

function utcToday() {
    const now = new Date();
    return {year: now.getUTCFullYear(), month: now.getUTCMonth() + 1, day: now.getUTCDate()};
}

function pad(value) {
    return String(value).padStart(2, '0');
}

function monthParam(year, month) {
    return `${year}-${pad(month)}`;
}

function shiftMonth(year, month, months) {
    const index = year * 12 + month - 1 + months;
    return {year: Math.floor(index / 12), month: (index % 12) + 1};
}

function lastDay(year, month) {
    return new Date(Date.UTC(year, month, 0)).getUTCDate();
}

/** Return why data set S cannot be placed in this month today, or '' when it can. */
function planSkipReason() {
    const today = utcToday();
    if (today.day === 1) return 'Data set S needs a day before today in this month; today is the first day.';
    if (today.day >= lastDay(today.year, today.month) - 1) {
        return 'Data set S needs two days after today in this month; today is one of the last two days.';
    }
    return '';
}

async function post(page, path, values, expected = 302) {
    const response = await page.request.get(path);
    const token = (await response.text()).match(/name="csrfmiddlewaretoken" value="([^"]+)"/);
    expect(token, `CSRF token on ${path}`).not.toBeNull();
    const result = await page.request.post(path, {form: {csrfmiddlewaretoken: token[1], ...values},
        headers: {Referer: response.url()}, maxRedirects: 0});
    expect(result.status(), `${path}: ${(await result.text()).slice(0, 400)}`).toBe(expected);
    return result.headers().location;
}

async function signup(page, info, prefix = 'plan') {
    const username = `${prefix}-${info.workerIndex}-${Date.now()}`;
    await post(page, '/accounts/signup/', {username, email: `${username}@example.test`, password1: PASSWORD,
        password2: PASSWORD});
    return username;
}

async function optionValue(page, path, select, text) {
    await page.goto(path);
    const option = page.locator(`${select} option`).filter({hasText: text}).first();
    await expect(option, `${text} in ${select}`).toHaveCount(1);
    return option.getAttribute('value');
}

/**
 * Return the native POST of Edit plan for `month` (YYYY-MM): a target, new
 * limit rows `{category id: amount}` (the month must have no saved limit)
 * and goal contributions `{goal id: amount}`.
 */
function editPlanForm(month, {target = '', scope = 'forward', goals = {}, limits = {}} = {}) {
    const rows = Object.entries(limits);
    const values = {month, target_amount: target, target_currency: 'BRL', target_scope: scope,
        limit_scope: 'forward', 'limits-TOTAL_FORMS': String(rows.length), 'limits-INITIAL_FORMS': '0',
        'limits-MIN_NUM_FORMS': '0', 'limits-MAX_NUM_FORMS': '60', save: '1'};
    rows.forEach(([category, amount], index) => {
        Object.assign(values, {[`limits-${index}-category`]: category, [`limits-${index}-currency`]: 'BRL',
            [`limits-${index}-amount`]: amount});
    });
    const entries = Object.entries(goals);
    values['contributions-TOTAL_FORMS'] = String(entries.length);
    values['contributions-INITIAL_FORMS'] = String(entries.length);
    entries.forEach(([goal, amount], index) => {
        values[`contributions-${index}-goal`] = goal;
        values[`contributions-${index}-amount`] = amount;
    });
    return values;
}

/**
 * Create data set S for a new user and return its dates and record ids.
 * Call `test.skip(Boolean(planSkipReason()), planSkipReason())` first.
 */
async function buildPlanSet(page, info, {prefix = 'plan', language = null} = {}) {
    const today = utcToday();
    const month = monthParam(today.year, today.month);
    const previous = shiftMonth(today.year, today.month, -1);
    const following = shiftMonth(today.year, today.month, 1);
    const previousMonth = monthParam(previous.year, previous.month);
    const day = value => `${month}-${pad(value)}`;
    const username = await signup(page, info, prefix);
    if (language) {
        await page.context().addCookies([{name: 'django_language', value: language, url: info.project.use.baseURL}]);
    }
    await post(page, '/banking/create/', {name: 'Bank S'});
    const bank = await optionValue(page, '/banking/accounts/create/', '#id_bank', 'Bank S');
    await post(page, '/banking/accounts/create/', {bank, name: 'Checking', currency: 'BRL', opening_balance: '900',
        opening_date: `${previousMonth}-01`, planning_enabled: 'on', pix_enabled: 'on'});
    const account = await optionValue(page, '/banking/credit-cards/create/', '#id_account', 'Checking');
    await post(page, '/banking/credit-cards/create/', {account, name: 'Card A', card_type: 'PHYSICAL',
        closing_day: '1', due_day: String(today.day + 1), color: '#5B3E7C'});
    const categories = {};
    for (const [key, name, kind] of [['restaurants', 'Restaurants S', 'EXPENSE'], ['groceries', 'Groceries S', 'EXPENSE'],
        ['other', 'Other S', 'EXPENSE'], ['shopping', 'Shopping S', 'EXPENSE'], ['housing', 'Housing S', 'EXPENSE'],
        ['salary', 'Salary S', 'INCOME']]) {
        await post(page, '/categories/create/', {name, transaction_type: kind});
        categories[key] = name;
    }
    await page.goto('/transactions/create/');
    const ids = {};
    for (const [key, name] of Object.entries(categories)) {
        ids[key] = await page.locator('#id_category option').filter({hasText: new RegExp(`^\\s*${name}\\s*$`)})
            .first().getAttribute('value');
    }
    const card = await page.locator('#id_credit_card option').filter({hasText: 'Card A'}).first().getAttribute('value');
    const pix = {payment_channel: 'PIX', bank_account: account, installments: '1'};
    const expense = (title, amount, date, category, values = pix) => post(page, '/transactions/create/', {
        title, amount, date, category, transaction_type: 'EXPENSE', ...values});
    await post(page, '/transactions/create/', {title: 'Salary', amount: '4800.00', date: day(1), category: ids.salary,
        transaction_type: 'INCOME', is_fixed: 'on', ...pix});
    await expense('Restaurant dinner', '640.00', day(1), ids.restaurants);
    await expense('Market', '820.00', day(1), ids.groceries);
    await expense('Pharmacy', '240.00', day(1), ids.other);
    await expense('Card purchase', '1800.00', `${previousMonth}-15`, ids.shopping,
        {payment_channel: 'CREDIT_CARD', credit_card: card, installments: '1'});
    // Purchases from today on count in the next month (S: 650.00 so far).
    await expense('Card purchase', '650.00', day(today.day), ids.shopping,
        {payment_channel: 'CREDIT_CARD', credit_card: card, installments: '1'});
    await post(page, '/transactions/create/', {title: 'Rent', amount: '1200.00', date: day(today.day + 1),
        category: ids.housing, transaction_type: 'EXPENSE', is_fixed: 'on', ...pix});
    const targetDate = shiftMonth(today.year, today.month, 11);
    const goalUrl = await post(page, '/planning/goals/create/', {name: 'Emergency fund', target_amount: '6000',
        currency: 'BRL', target_date: `${monthParam(targetDate.year, targetDate.month)}-${lastDay(targetDate.year, targetDate.month)}`,
        monthly_contribution: '500', reserve_now: 'on', source: `account:${account}`, reserved_amount: '300'});
    const goal = goalUrl.match(/\/planning\/goals\/(\d+)\//)[1];
    await post(page, `/planning/edit/?month=${month}`, editPlanForm(month, {target: '5000', goals: {[goal]: '500'}}));
    return {username, month, previousMonth, nextMonth: monthParam(following.year, following.month), today,
        bank, account, card, goal, categories: ids, categoryNames: categories};
}

/** Record one expense of `amount` today, by PIX on Checking or on Card A. */
async function recordExpense(page, set, amount, {card = false, title = 'Plan check expense'} = {}) {
    const values = card ? {payment_channel: 'CREDIT_CARD', credit_card: set.card}
        : {payment_channel: 'PIX', bank_account: set.account};
    return post(page, '/transactions/create/', {title, amount, category: set.categories.other,
        transaction_type: 'EXPENSE', date: `${set.month}-${pad(set.today.day)}`, installments: '1', ...values});
}

/**
 * Save a screenshot as `<PLAN_SHOTS_DIR>/<name>.png` when the environment
 * variable is set (interface evidence of package reviews); otherwise do
 * nothing.
 */
async function shot(page, name) {
    const folder = process.env.PLAN_SHOTS_DIR;
    if (folder) await page.screenshot({path: require('node:path').join(folder, `${name}.png`), fullPage: true});
}

/** Fail when the page scrolls horizontally. */
async function expectNoHorizontalScroll(page) {
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth))
        .toBe(true);
}

module.exports = {buildPlanSet, editPlanForm, expectNoHorizontalScroll, monthParam, planSkipReason, post,
    recordExpense, shiftMonth, shot, signup, utcToday};
