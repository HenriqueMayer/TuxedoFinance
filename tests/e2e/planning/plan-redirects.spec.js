// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Old Plan and Simulations routes (package 4.5, decisions D4-12 and D4-13): each
// old bookmark opens its new page with the query, also without JavaScript, and
// an old POST gets a 302 that writes nothing. The Django tests
// planning/tests/test_redirects.py and sandbox/tests/test_redirects.py cover every
// route name and method.
const {test, expect} = require('@playwright/test');

const PASSWORD = 'Tuxedo-E2E-2026!';
const ROUTES = [
    ['/planning/budgets/', '/planning/'],
    ['/planning/budgets/create/', '/planning/edit/'],
    ['/planning/signals/', '/planning/'],
    ['/planning/signals/settings/', '/planning/attention/settings/'],
    ['/planning/tools/', '/planning/sheet/'],
    ['/planning/months/', '/planning/sheet/'],
    ['/planning/calculators/salary/', '/planning/sheet/'],
    ['/sandbox/', '/planning/sheet/'],
    ['/sandbox/simulation/', '/planning/calculators/yield/'],
    ['/sandbox/drafts/', '/planning/sheet/'],
    ['/sandbox/drafts/compare/', '/planning/sheet/'],
];

async function signup(page, info) {
    const response = await page.request.get('/accounts/signup/');
    const csrf = (await response.text()).match(/name="csrfmiddlewaretoken" value="([^"]+)"/)[1];
    const username = `plan-redirects-${info.workerIndex}-${Date.now()}`;
    const saved = await page.request.post('/accounts/signup/', {form: {csrfmiddlewaretoken: csrf, username,
        email: `${username}@example.test`, password1: PASSWORD, password2: PASSWORD},
        headers: {Referer: response.url()}, maxRedirects: 0});
    expect(saved.status()).toBe(302);
}

for (const javaScriptEnabled of [true, false]) {
    test(`old bookmarks open their new pages with the query (JavaScript ${javaScriptEnabled ? 'on' : 'off'})`, async ({browser}, info) => {
        const context = await browser.newContext({javaScriptEnabled});
        try {
            const page = await context.newPage();
            await signup(page, info);
            for (const [old, target] of ROUTES) {
                await test.step(old, async () => {
                    const response = await page.goto(`${old}?month=2030-03&q=A%20%26%20B`);
                    expect(response.status()).toBe(200);
                    await expect(page).toHaveURL(url => url.pathname === target
                        && url.searchParams.get('month') === '2030-03' && url.searchParams.get('q') === 'A & B');
                    await expect(page.locator('main')).toBeVisible();
                    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
                });
            }
        } finally { await context.close(); }
    });
}

test('an old POST gets a redirect and writes nothing', async ({page}, info) => {
    await signup(page, info);
    const opened = await page.request.get('/planning/calculators/yield/');
    const csrf = (await opened.text()).match(/name="csrfmiddlewaretoken" value="([^"]+)"/)[1];
    for (const [old, target] of [['/sandbox/', '/planning/sheet/'],
                                 ['/sandbox/simulation/', '/planning/calculators/yield/'],
                                 ['/sandbox/drafts/1/duplicate/', '/planning/months/scenarios/1/']]) {
        const response = await page.request.post(`${old}?x=1`, {form: {csrfmiddlewaretoken: csrf, action: 'save',
            draft_name: 'Old save'}, headers: {Referer: opened.url()}, maxRedirects: 0});
        expect(response.status(), old).toBe(302);
        expect(new URL(response.headers().location, opened.url()).pathname + new URL(response.headers().location, opened.url()).search)
            .toBe(`${target}?x=1`);
    }
    await page.goto('/planning/sheet/');
    await expect(page.locator('[data-sheet-saved]')).toHaveCount(0);
});
