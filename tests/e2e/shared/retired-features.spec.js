// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Assistant gate (docs/v2/assistant.md). Version 2 offers the assistant at
// /assistant/ through a top-bar action and a link on the Settings page. The
// routes and controls of version 1 stay removed: no dock or panel, no
// connections, context, models, preferences or messages endpoints, and no
// assistant request while a user moves through the six workspaces.
const {test, expect} = require('@playwright/test');

const retiredRoutes = [
    '/assistant/connections/', '/assistant/context/',
    '/assistant/models/', '/assistant/preferences/', '/assistant/messages/',
    '/assistant/conversations/new/',
];
// The only assistant links that a workspace page can show.
const allowedLinks = ['/assistant/', '/assistant/settings/'];
const destinations = [
    ['home', '/dashboard/'], ['transactions', '/transactions/'],
    ['accounts', '/banking/'], ['investments', '/investments/'],
    ['plan', '/planning/'], ['analytics', '/analytics/'],
];

async function signup(page, info) {
    const username = `retired-ui-${info.workerIndex}-${Date.now()}`;
    const form = await page.request.get('/accounts/signup/');
    const token = (await form.text()).match(/name="csrfmiddlewaretoken" value="([^"]+)"/)[1];
    const saved = await page.request.post('/accounts/signup/', {
        form: {csrfmiddlewaretoken: token, username, email: `${username}@example.test`,
            password1: 'Tuxedo-E2E-2026!', password2: 'Tuxedo-E2E-2026!'},
        headers: {Referer: form.url()}, maxRedirects: 0,
    });
    expect(saved.status()).toBe(302);
}

async function expectNoRetiredProduct(page) {
    await expect(page.locator('[data-assistant-root], [data-assistant-dock], #assistant-dock, #assistant-panel')).toHaveCount(0);
    const links = await page.locator('a[href*="/assistant/"]').evaluateAll(nodes => nodes.map(node => node.getAttribute('href')));
    expect(links.filter(href => !allowedLinks.includes(href))).toEqual([]);
    await expect(page.locator('form[action*="/assistant/"], script[src*="assistant"]')).toHaveCount(0);
    await expect(page.getByRole('button', {name: /assistant|assistente|chatgpt/i})).toHaveCount(0);
    await expect(page.getByRole('link', {name: /chatgpt/i})).toHaveCount(0);
    await expect(page.locator('body')).not.toContainText(/ChatGPT|OpenAI|personal Tuxedo assistant/i);
}

async function expectAssistantEntry(page, variant, enhanced) {
    // A13: a toolbar action, not a seventh primary destination.
    const entry = page.locator(variant === 'desktop' ? '#app-toolbar-assistant' : '#app-toolbar-assistant-mobile');
    await expect(entry).toBeVisible();
    await expect(entry).toHaveAttribute('href', '/assistant/');
    await expect(entry).toHaveAccessibleName('Ask Tuxedo');
    await expect(page.locator(`[data-app-navigation="${variant}"] a[href^="/assistant/"]`)).toHaveCount(0);
    if (enhanced) {
        await entry.focus();
        await expect(entry).toHaveCSS('outline-style', 'solid');
    }
}

async function expectRetiredRoutes(page) {
    for (const path of retiredRoutes) {
        const response = await page.request.get(path, {maxRedirects: 0});
        expect(response.status(), path).toBe(404);
    }
}

async function checkWorkspace(page, info, width, enhanced) {
    await page.goto('/');
    await expectNoRetiredProduct(page);
    await expectRetiredRoutes(page);
    await signup(page, info);
    await page.goto('/accounts/settings/');
    await expectNoRetiredProduct(page);
    await expect(page.locator('main a[href="/assistant/settings/"]')).toHaveText('Open Assistant settings');
    await expectRetiredRoutes(page);
    const owner = await page.locator('main').getAttribute('data-workspace-user');
    const variant = width >= 1024 ? 'desktop' : 'mobile';
    await expectAssistantEntry(page, variant, enhanced);
    const retiredRequests = [];
    page.on('request', request => {
        if (new URL(request.url()).pathname.startsWith('/assistant/')) retiredRequests.push(request.url());
    });
    await expect(page.locator(`[data-app-navigation="${variant}"] a`)).toHaveCount(6);
    for (const [key, pathname] of destinations) {
        const link = page.locator(`#app-${variant}-${key}-link`);
        await link.focus();
        await expect(link).toBeFocused();
        await page.keyboard.press('Tab');
        await expect(link).not.toBeFocused();
        await page.keyboard.press('Shift+Tab');
        await expect(link).toBeFocused();
        await expect(link).toHaveCSS('outline-style', 'solid');
        await page.keyboard.press('Enter');
        await expect(page).toHaveURL(url => url.pathname === pathname);
        await expect(page.locator('main')).toHaveAttribute('data-workspace-user', owner);
        await expect(page.locator(`#app-${variant}-${key}-link`)).toHaveAttribute('aria-current', 'page');
        await expectNoRetiredProduct(page);
    }
    await page.goBack();
    await expect(page).toHaveURL(url => url.pathname === '/planning/');
    await expect(page.locator('main')).toHaveAttribute('data-workspace-user', owner);
    await expectNoRetiredProduct(page);
    if (enhanced) {
        expect(await page.evaluate(() => sessionStorage.getItem('htmx-history-cache'))).toBeNull();
    }
    expect(retiredRequests).toEqual([]);
}

for (const theme of ['light', 'dark']) for (const width of [1440, 390]) {
    test(`assistant gate: v1 controls and endpoints stay absent during keyboard navigation (${theme}, ${width})`, async ({page}, info) => {
        await page.setViewportSize({width, height: 844});
        await page.addInitScript(value => localStorage.setItem('theme', value), theme);
        await checkWorkspace(page, info, width, true);
        await expect(page.locator('html')).toHaveClass(theme === 'dark' ? /\bdark\b/ : /^(?!.*\bdark\b)/);
        await page.screenshot({path: info.outputPath(`retired-product-${theme}-${width}.png`)});
    });
}

for (const width of [1440, 390]) {
    test(`assistant gate: v1 product stays absent with native navigation (${width})`, async ({browser}, info) => {
        const context = await browser.newContext({baseURL: info.project.use.baseURL,
            javaScriptEnabled: false, viewport: {width, height: 844}});
        try {
            await checkWorkspace(await context.newPage(), info, width, false);
        } finally { await context.close(); }
    });
}
