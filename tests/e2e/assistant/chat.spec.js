// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Assistant chat (docs/v2/assistant.md, "Interface").
//
// scripts/run_e2e.py starts tests/e2e/support/fake_compatible_provider.py on
// loopback and allows only its base URL as a compatible endpoint. Each test
// configures the assistant through the real settings page. The fake provider
// chooses its reply by a keyword of the question: "accounts" (one tool call),
// "markdown", "slow", "long" and "error".
const {test, expect} = require('@playwright/test');

const password = 'Tuxedo-E2E-2026!';

async function signup(page, info, name) {
    const username = `${name}-${info.workerIndex}-${Date.now()}`;
    const form = await page.request.get('/accounts/signup/');
    const token = (await form.text()).match(/name="csrfmiddlewaretoken" value="([^"]+)"/)[1];
    const saved = await page.request.post('/accounts/signup/', {
        form: {csrfmiddlewaretoken: token, username, email: `${username}@example.test`,
            password1: password, password2: password},
        headers: {Referer: form.url()}, maxRedirects: 0,
    });
    expect(saved.status()).toBe(302);
    return username;
}

async function configure(page) {
    // The real settings page: compatible provider, the allowed endpoint, the
    // fake model and the acknowledged privacy notice.
    await page.goto('/assistant/settings/');
    await page.locator('#id_enabled').check();
    await page.locator('#id_provider').selectOption('compatible');
    const endpoint = page.locator('#id_base_url');
    await expect(endpoint).toBeVisible();
    await endpoint.selectOption({index: 1});
    await page.locator('#id_model').fill('fake-model');
    await page.locator('#id_acknowledge_privacy').check();
    await page.getByRole('button', {name: 'Save settings'}).click();
    await expect(page.locator('main')).toContainText('Ready: you can ask Tuxedo.');
}

async function ask(page, question) {
    const field = page.locator('[data-assistant-question]');
    await field.focus();
    await page.keyboard.type(question);
    await page.keyboard.press('Control+Enter');
}

async function waitForReply(page) {
    await expect(page.locator('[data-assistant-draft]')).toHaveCount(0, {timeout: 20000});
    await expect(page.locator('[data-assistant-send]')).toBeEnabled();
}

async function theme(page, value) {
    await page.addInitScript(choice => localStorage.setItem('theme', choice), value);
}

async function shot(page, info, name) {
    await page.screenshot({path: info.outputPath(`${name}.png`), fullPage: true});
}

test('first question streams a reply with Consulted and tokens, then a safe Markdown reply', async ({page}, info) => {
    await page.setViewportSize({width: 1440, height: 900});
    const external = [];
    page.on('request', request => {
        if (!request.url().startsWith(info.project.use.baseURL)) external.push(request.url());
    });
    await signup(page, info, 'chat');
    await configure(page);
    await page.goto('/dashboard/');
    const entry = page.locator('#app-toolbar-assistant');
    await expect(entry).toHaveAccessibleName('Ask Tuxedo');
    await entry.focus();
    await expect(entry).toHaveCSS('outline-style', 'solid');
    await page.keyboard.press('Enter');
    await expect(page).toHaveURL(url => url.pathname === '/assistant/');
    await expect(page.locator('h1')).toHaveText('Ask Tuxedo');
    await expect(page.locator('[data-app-navigation="desktop"] a')).toHaveCount(6);
    await expect(page.locator('#assistant-composer')).toHaveAttribute('autocomplete', 'off');
    await shot(page, info, 'list-empty-light-1440');

    await ask(page, 'Which accounts do I have?');
    await expect(page).toHaveURL(/\/assistant\/c\/[0-9a-f-]+\/#assistant-latest$/, {timeout: 20000});
    const reply = page.locator('.assistant-message-reply').last();
    await expect(reply).toContainText('You have one checking account.');
    await expect(reply.locator('[data-assistant-consulted]')).toHaveText('Consulted: Accounts');
    await expect(reply.locator('[data-assistant-tokens]')).toContainText(/Tokens: \d+ in, \d+ out/);
    await expect(page.locator('h1')).toHaveText('Which accounts do I have?');

    await ask(page, 'Show markdown please');
    await waitForReply(page);
    const markdown = page.locator('.assistant-message-reply').last().locator('.assistant-markdown');
    await expect(markdown.locator('strong')).toHaveText('1,250.00');
    await expect(markdown.locator('table th')).toHaveText(['Category', 'Spent']);
    await expect(markdown).toContainText('guide (https://example.test/guide)');
    await expect(markdown).toContainText('<script>window.injected = true</script>');
    await expect(markdown.locator('a, img, script')).toHaveCount(0);
    expect(await page.evaluate(() => window.injected)).toBeUndefined();
    await expect(page.locator('[data-assistant-question]')).toHaveValue('');
    await expect(page.locator('[data-assistant-question]')).toBeFocused();
    expect(external).toEqual([]);
});

test('Stop ends a streaming reply and a second send is refused while one runs', async ({browser, page}, info) => {
    await page.setViewportSize({width: 1440, height: 900});
    await signup(page, info, 'stop');
    await configure(page);
    await page.goto('/assistant/');
    await ask(page, 'Give a slow answer');
    const draft = page.locator('[data-assistant-draft] .assistant-markdown');
    await expect(draft).toContainText('Counting', {timeout: 10000});
    const first = (await draft.textContent()).length;
    await expect.poll(async () => (await draft.textContent()).length).toBeGreaterThan(first);
    await expect(page.locator('[data-assistant-send]')).toBeDisabled();

    // A second tab of the same user cannot start another reply.
    const conversation = await page.evaluate(() => document.getElementById('assistant-stop-form').action);
    const other = await page.context().newPage();
    await other.goto(new URL(conversation.replace(/stop\/$/, '')).pathname);
    await ask(other, 'Another question');
    const summary = other.locator('[data-form-error-summary]');
    await expect(summary).toContainText('Tuxedo is still answering another question');
    await expect(summary).toBeFocused();
    await expect(other.locator('[data-assistant-question]')).toHaveValue('Another question');
    await shot(other, info, 'refused-second-tab-1280');
    await other.close();

    const stop = page.locator('[data-assistant-stop-button]');
    await expect(stop).toBeVisible();
    await stop.focus();
    await page.keyboard.press('Enter');
    await expect(page).toHaveURL(/\/assistant\/c\//, {timeout: 20000});
    await expect(page.locator('[data-assistant-note="stopped"]').last()).toHaveText('You stopped this reply.',
        {timeout: 20000});
    await expect(page.locator('[data-assistant-send]')).toBeEnabled();
    await expect(page.locator('[data-assistant-stop-button]')).toBeHidden();
    void browser;
});

test('a provider error shows a translated note and the question stays stored', async ({page}, info) => {
    await page.setViewportSize({width: 1440, height: 900});
    await signup(page, info, 'error');
    await configure(page);
    await page.goto('/assistant/');
    await ask(page, 'Trigger an error');
    await expect(page.locator('[data-assistant-note="error"]')).toHaveText(
        'The provider refused the request for now. Try again later.', {timeout: 20000});
    await expect(page.locator('.assistant-message-question')).toHaveText(/Trigger an error/);
});

test('rename, export and delete use deliberate POST actions', async ({page}, info) => {
    await page.setViewportSize({width: 1440, height: 900});
    await signup(page, info, 'history');
    await configure(page);
    await page.goto('/assistant/');
    await ask(page, 'Hello there');
    await expect(page).toHaveURL(/\/assistant\/c\//, {timeout: 20000});
    await expect(page.locator('.assistant-message-reply')).toContainText('Hello from the fake provider.');

    const rename = page.locator('details.assistant-disclosure').filter({hasText: 'Rename'});
    await rename.locator('summary').focus();
    await page.keyboard.press('Enter');
    await expect(rename).toHaveAttribute('open', '');
    await page.locator('#id_title').fill('Budget questions');
    await page.locator('#id_title').press('Enter');
    await expect(page.locator('h1')).toHaveText('Budget questions');

    const download = page.waitForEvent('download');
    await page.getByRole('button', {name: 'Export Markdown'}).click();
    const file = await download;
    expect(file.suggestedFilename()).toMatch(/^tuxedo-conversation-[0-9a-f-]+\.md$/);
    const text = require('node:fs').readFileSync(await file.path(), 'utf-8');
    expect(text).toContain('# Budget questions');
    expect(text).toContain('## You\n\nHello there');
    expect(text).toContain('Hello from the fake provider.');

    const remove = page.locator('details.assistant-disclosure').filter({hasText: 'Delete'});
    await remove.locator('summary').press('Enter');
    await expect(remove.getByText('Your financial records stay.')).toBeVisible();
    await remove.getByRole('button', {name: 'Delete conversation'}).press('Enter');
    await expect(page).toHaveURL(url => url.pathname === '/assistant/');
    await expect(page.locator('main')).toContainText('The conversation was deleted.');
    await expect(page.locator('main')).toContainText('No conversations yet');
});

test("another user's conversation is a 404 for pages and actions", async ({browser, page}, info) => {
    await signup(page, info, 'owner');
    await configure(page);
    await page.goto('/assistant/');
    await ask(page, 'Private question');
    await expect(page).toHaveURL(/\/assistant\/c\//, {timeout: 20000});
    const path = new URL(page.url()).pathname;
    const context = await browser.newContext({baseURL: info.project.use.baseURL});
    try {
        const intruder = await context.newPage();
        await signup(intruder, info, 'intruder');
        expect((await intruder.request.get(path)).status()).toBe(404);
        const list = await intruder.request.get('/assistant/');
        const html = await list.text();
        expect(html).not.toContain('Private question');
        const token = html.match(/name="csrfmiddlewaretoken" value="([^"]+)"/)[1];
        for (const action of ['send', 'stop', 'rename', 'delete', 'export']) {
            const response = await intruder.request.post(`${path}${action}/`, {
                form: {csrfmiddlewaretoken: token, text: 'Hi', title: 'Taken'},
                headers: {Referer: list.url()}, maxRedirects: 0,
            });
            expect(response.status(), action).toBe(404);
        }
    } finally { await context.close(); }
    await page.reload();
    await expect(page.locator('h1')).toHaveText('Private question');
});

test('Back and Forward restore the conversation through an authorized GET', async ({page}, info) => {
    await page.setViewportSize({width: 1440, height: 900});
    await signup(page, info, 'back');
    await configure(page);
    await page.goto('/assistant/');
    await ask(page, 'Remember this reply');
    await expect(page.locator('.assistant-message-reply')).toContainText('Hello from the fake provider.',
        {timeout: 20000});
    const conversation = page.url().split('#')[0];
    await page.locator('#app-desktop-home-link').click();
    await expect(page).toHaveURL(/\/dashboard\/$/);
    const requests = [];
    page.on('request', request => {
        if (new URL(request.url()).pathname.startsWith('/assistant/')) requests.push(`${request.method()} ${request.url()}`);
    });
    await page.goBack();
    await expect(page).toHaveURL(url => url.href.split('#')[0] === conversation);
    await expect(page.locator('.assistant-message-reply')).toContainText('Hello from the fake provider.');
    expect(requests.some(entry => entry.startsWith('GET '))).toBe(true);
    expect(requests.every(entry => entry.startsWith('GET '))).toBe(true);
    expect(await page.evaluate(() => sessionStorage.getItem('htmx-history-cache'))).toBeNull();
    await page.goForward();
    await expect(page).toHaveURL(/\/dashboard\/$/);

    // After logout, Back reaches the login page, never the stored reply.
    await page.goto(conversation);
    const options = page.locator('header details').filter({has: page.locator('form[action="/accounts/logout/"]')}).first();
    await options.locator('summary').press('Enter');
    await options.getByRole('button', {name: 'Log out', exact: true}).press('Enter');
    await expect(page).toHaveURL(url => url.pathname === '/');
    await page.goBack().catch(() => {});
    await expect(page).toHaveURL(/\/accounts\/login\/\?next=/);
    await expect(page.locator('body')).not.toContainText('Remember this reply');
});

test('the conversation works without JavaScript', async ({browser}, info) => {
    const context = await browser.newContext({baseURL: info.project.use.baseURL, javaScriptEnabled: false,
        viewport: {width: 390, height: 844}});
    try {
        const page = await context.newPage();
        await signup(page, info, 'native');
        await page.goto('/assistant/settings/');
        // Without JavaScript the endpoint group stays visible in the native form.
        await page.locator('#id_enabled').check();
        await page.locator('#id_provider').selectOption('compatible');
        await page.locator('#id_base_url').selectOption({index: 1});
        await page.locator('#id_model').fill('fake-model');
        await page.locator('#id_acknowledge_privacy').check();
        await page.getByRole('button', {name: 'Save settings'}).click();
        await expect(page.locator('main')).toContainText('Ready: you can ask Tuxedo.');
        await page.goto('/assistant/');
        await page.locator('[data-assistant-question]').fill('Which accounts do I have?');
        await page.getByRole('button', {name: 'Send'}).click();
        await expect(page).toHaveURL(/\/assistant\/c\/[0-9a-f-]+\/#assistant-latest$/);
        await expect(page.locator('.assistant-message-reply')).toContainText('You have one checking account.');
        await expect(page.locator('[data-assistant-consulted]')).toHaveText('Consulted: Accounts');
        await expect(page.locator('[data-assistant-stop-button]')).toBeHidden();
        await page.locator('[data-assistant-question]').fill('');
        await page.getByRole('button', {name: 'Send'}).click();
        await expect(page.locator('[data-form-error-summary]')).toContainText('Enter a question.');
    } finally { await context.close(); }
});

test('a user without a configuration sees why the composer is absent', async ({page}, info) => {
    await page.setViewportSize({width: 390, height: 844});
    await signup(page, info, 'blocked');
    await page.goto('/assistant/');
    await expect(page.locator('[data-assistant-composer]')).toHaveCount(0);
    const blocked = page.locator('[data-assistant-blocked]');
    await expect(blocked).toContainText('The assistant is off. Turn it on in the Assistant settings.');
    await blocked.getByRole('link', {name: 'Open Assistant settings'}).press('Enter');
    await expect(page).toHaveURL(url => url.pathname === '/assistant/settings/');
});

for (const scheme of ['light', 'dark']) for (const width of [1440, 390]) {
    test(`layout keeps the composer and last action above the navigation (${scheme}, ${width})`, async ({page}, info) => {
        await page.setViewportSize({width, height: width > 1000 ? 900 : 844});
        await theme(page, scheme);
        await signup(page, info, `layout-${scheme}`);
        await page.goto('/assistant/');
        await shot(page, info, `blocked-${scheme}-${width}`);
        await configure(page);
        await page.goto('/assistant/');
        await shot(page, info, `list-ready-${scheme}-${width}`);
        await ask(page, 'Write a long answer');
        await expect(page.locator('.assistant-message-reply')).toContainText('Paragraph 12', {timeout: 20000});
        await ask(page, 'Show markdown');
        await waitForReply(page);
        await ask(page, 'Now an error');
        await expect(page.locator('[data-assistant-note="error"]')).toBeVisible({timeout: 20000});
        await expect(page.locator('html')).toHaveClass(scheme === 'dark' ? /\bdark\b/ : /^(?!.*\bdark\b)/);
        const send = page.locator('[data-assistant-send]');
        await send.scrollIntoViewIfNeeded();
        await page.mouse.wheel(0, 4000);
        const sendBox = await send.boundingBox();
        expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
        if (width < 1024) {
            await expect(page.locator('#app-toolbar-assistant-mobile')).toBeVisible();
            await expect(page.locator('[data-app-navigation="mobile"] a')).toHaveCount(6);
            const nav = await page.locator('[data-app-navigation="mobile"]').boundingBox();
            expect(sendBox.y + sendBox.height).toBeLessThanOrEqual(nav.y);
            const status = await page.locator('[data-assistant-status]').boundingBox();
            if (status) expect(status.y + status.height).toBeLessThanOrEqual(nav.y);
        }
        await shot(page, info, `conversation-${scheme}-${width}`);
        await page.locator('[data-assistant-question]').fill('A question that waits');
        await page.locator('[data-assistant-question]').focus();
        await shot(page, info, `composer-focus-${scheme}-${width}`);

        // Refused start: another tab of the same user has an active reply.
        const other = await page.context().newPage();
        await other.setViewportSize({width, height: width > 1000 ? 900 : 844});
        await other.goto(new URL(page.url()).pathname);
        await ask(other, 'A slow answer');
        await expect(other.locator('[data-assistant-draft] .assistant-markdown')).toContainText('Counting',
            {timeout: 10000});
        await page.locator('[data-assistant-question]').press('Control+Enter');
        await expect(page.locator('[data-form-error-summary]')).toContainText('Tuxedo is still answering');
        await expect(page.locator('[data-assistant-question]')).toHaveValue('A question that waits');
        await shot(page, info, `refused-${scheme}-${width}`);
        await other.locator('[data-assistant-stop-button]').click();
        await expect(other.locator('[data-assistant-note="stopped"]').last()).toBeVisible({timeout: 20000});
        await other.close();
    });
}

test('the conversation page in Brazilian Portuguese at 390 px', async ({page}, info) => {
    await page.setViewportSize({width: 390, height: 844});
    await signup(page, info, 'ptbr');
    await configure(page);
    await page.context().addCookies([{name: 'django_language', value: 'pt-br',
        url: info.project.use.baseURL}]);
    await page.goto('/assistant/');
    await expect(page.locator('html')).toHaveAttribute('lang', 'pt-br');
    await ask(page, 'Write a long answer');
    await expect(page.locator('.assistant-message-reply')).toContainText('Paragraph 12', {timeout: 20000});
    await ask(page, 'Now an error');
    await expect(page.locator('[data-assistant-note="error"]')).toBeVisible({timeout: 20000});
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
    await shot(page, info, 'conversation-ptbr-390');
});
