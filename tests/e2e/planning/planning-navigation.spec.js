// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
const {test, expect} = require('@playwright/test');

async function post(page, path, values) {
    const response = await page.request.get(path);
    const token = (await response.text()).match(/name="csrfmiddlewaretoken" value="([^"]+)"/);
    expect(token, `CSRF token on ${path}`).not.toBeNull();
    const result = await page.request.post(path, {form: {csrfmiddlewaretoken: token[1], ...values},
        headers: {Referer: response.url()}, maxRedirects: 0});
    expect(result.status(), await result.text()).toBe(302);
    return result.headers().location;
}

async function signup(page, info) {
    const username = `plan-navigation-${info.workerIndex}-${Date.now()}`;
    await post(page, '/accounts/signup/', {username, email: `${username}@example.test`,
        password1: 'Tuxedo-E2E-2026!', password2: 'Tuxedo-E2E-2026!'});
}

async function ownedNavigation(page, primary) {
    const main = page.locator('[data-planning-navigation]');
    await expect(main).toHaveCount(1);
    // This month, Next months and Goals (decision D4-22).
    const hrefs = await main.locator('a').evaluateAll(links => links.map(link => link.getAttribute('href')));
    expect(hrefs).toEqual(['/planning/', '/planning/months/', '/planning/goals/']);
    await expect(main.locator('[aria-current="page"]')).toHaveAttribute('href', primary);
    // Package 4.5 removed the secondary navigation of the old Simulations pages.
    await expect(page.locator('[data-simulation-navigation]')).toHaveCount(0);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
}

for (const language of ['en', 'pt-br']) {
for (const theme of ['light', 'dark']) {
for (const width of [1440, 320]) {
    test(`explicit planning sections retain keyboard and page ownership (${language}, ${theme}, ${width})`, async ({page}, info) => {
        await page.setViewportSize({width, height: 820});
        await page.addInitScript(value => localStorage.setItem('theme', value), theme);
        await signup(page, info);
        await page.context().addCookies([{name: 'django_language', value: language, url: info.project.use.baseURL}]);
        await page.goto('/planning/');
        await ownedNavigation(page, '/planning/');
        for (const anchor of await page.locator('[data-planning-navigation] a').all()) {
            await anchor.focus();
            const size = await anchor.boundingBox();
            expect(size.width).toBeGreaterThanOrEqual(44);
            expect(size.height).toBeGreaterThanOrEqual(44);
            expect(size.x).toBeGreaterThanOrEqual(0);
            expect(size.x + size.width).toBeLessThanOrEqual(width + 1);
        }
        const goals = page.locator('[data-planning-navigation] a[href="/planning/goals/"]');
        await goals.focus(); await goals.press('Enter');
        await expect(page).toHaveURL(/\/planning\/goals\/$/);
        await ownedNavigation(page, '/planning/goals/');
        // The calculators and the saved scenarios belong to Next months.
        await page.goto('/planning/calculators/salary/');
        await ownedNavigation(page, '/planning/months/');
        await page.locator('.workspace-header a[href="/planning/calculators/yield/"]').press('Enter');
        await expect(page).toHaveURL(/\/planning\/calculators\/yield\/$/);
        await ownedNavigation(page, '/planning/months/');
        await page.goto('/planning/months/scenarios/');
        await ownedNavigation(page, '/planning/months/');
        await page.locator('[data-planning-navigation] a[href="/planning/"]').press('Enter');
        await expect(page).toHaveURL(/\/planning\/$/);
        await ownedNavigation(page, '/planning/');
        await page.goBack();
        await expect(page).toHaveURL(/\/planning\/months\/scenarios\/$/);
        await ownedNavigation(page, '/planning/months/');
        await page.goForward();
        await expect(page).toHaveURL(/\/planning\/$/);
        await ownedNavigation(page, '/planning/');
    });
}
}
}

test('old Simulations bookmarks open the calculators and the saved scenarios', async ({page}, info) => {
    await signup(page, info);
    for (const [old, target] of [['/sandbox/', '/planning/calculators/salary/'],
                                 ['/sandbox/simulation/', '/planning/calculators/yield/'],
                                 ['/sandbox/drafts/', '/planning/months/scenarios/']]) {
        await page.goto(`${old}?month=2030-03`);
        await expect(page).toHaveURL(url => url.pathname === target && url.search === '?month=2030-03');
        await ownedNavigation(page, '/planning/months/');
    }
});

test.describe('native planning navigation', () => {
    test.use({javaScriptEnabled: false});
    test('legacy tools and explicit planning destinations remain usable without JavaScript', async ({page}, info) => {
        await signup(page, info);
        await page.goto('/planning/tools/?month=2030-03');
        // The old tools route opens the salary calculator.
        await expect(page).toHaveURL(/\/planning\/calculators\/salary\/\?month=2030-03$/);
        await ownedNavigation(page, '/planning/months/');
        await page.locator('.workspace-header a[href="/planning/calculators/yield/"]').press('Enter');
        await expect(page).toHaveURL(/\/planning\/calculators\/yield\/$/);
        await ownedNavigation(page, '/planning/months/');
        await page.locator('[data-planning-navigation] a[href="/planning/"]').press('Enter');
        await expect(page).toHaveURL(/\/planning\/$/);
        await ownedNavigation(page, '/planning/');
    });
});
