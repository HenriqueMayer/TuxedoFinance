// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Assistant security regressions of package 5.5 (docs/v2/assistant.md, "Threat model").
//
// scripts/run_e2e.py starts the loopback fake provider and allows only its
// base URL. These tests cover the private-history contract for a change of
// user in one browser tab, and the response headers of the chat pages.
const {test, expect} = require('@playwright/test');

const password = 'Tuxedo-E2E-2026!';

async function token(page, path) {
    const form = await page.request.get(path);
    return {value: (await form.text()).match(/name="csrfmiddlewaretoken" value="([^"]+)"/)[1], url: form.url()};
}

async function signup(page, info, name) {
    const username = `${name}-${info.workerIndex}-${Date.now()}`;
    const form = await token(page, '/accounts/signup/');
    const saved = await page.request.post('/accounts/signup/', {
        form: {csrfmiddlewaretoken: form.value, username, email: `${username}@example.test`,
            password1: password, password2: password},
        headers: {Referer: form.url}, maxRedirects: 0,
    });
    expect(saved.status()).toBe(302);
    return username;
}

async function configure(page) {
    await page.goto('/assistant/settings/');
    await page.locator('#id_enabled').check();
    await page.locator('#id_provider').selectOption('compatible');
    await page.locator('#id_base_url').selectOption({index: 1});
    await page.locator('#id_model').fill('fake-model');
    await page.locator('#id_acknowledge_privacy').check();
    await page.getByRole('button', {name: 'Save settings'}).click();
    await expect(page.locator('main')).toContainText('Ready: you can ask Tuxedo.');
}

test('after a change of user, Back never shows the earlier user\'s conversation', async ({page}, info) => {
    await signup(page, info, 'first');
    await configure(page);
    await page.goto('/assistant/');
    const field = page.locator('[data-assistant-question]');
    await field.focus();
    await page.keyboard.type('First user secret question');
    await page.keyboard.press('Control+Enter');
    await expect(page.locator('.assistant-message-reply')).toContainText('Hello from the fake provider.',
        {timeout: 20000});
    const conversation = page.url().split('#')[0];

    // Log out and sign up as another user in the same tab, then go Back.
    const logout = await token(page, '/assistant/');
    expect((await page.request.post('/accounts/logout/', {
        form: {csrfmiddlewaretoken: logout.value}, headers: {Referer: logout.url}, maxRedirects: 0,
    })).status()).toBe(302);
    await signup(page, info, 'second');
    await page.goto('/dashboard/');
    await page.goBack();
    await page.goBack().catch(() => {});
    await expect(page.locator('body')).not.toContainText('First user secret question');
    expect(await page.evaluate(() => sessionStorage.getItem('htmx-history-cache'))).toBeNull();
    const direct = await page.request.get(conversation);
    expect(direct.status()).toBe(404);
    expect(await direct.text()).not.toContain('First user secret question');
});

test('chat pages are private and their policy allows no other host', async ({page}, info) => {
    await signup(page, info, 'headers');
    for (const path of ['/assistant/', '/assistant/settings/']) {
        const response = await page.request.get(path);
        expect(response.status(), path).toBe(200);
        const headers = response.headers();
        expect(headers['cache-control'], path).toContain('no-store');
        const policy = headers['content-security-policy'] || '';
        expect(policy, path).toContain("connect-src 'self'");
        expect(policy, path).toContain("img-src 'self' data:");
        expect(policy, path).toContain("form-action 'self'");
        expect(policy, path).toContain("frame-ancestors 'none'");
    }
});
