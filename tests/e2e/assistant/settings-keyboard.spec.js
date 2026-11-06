// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Keyboard path of the Assistant settings page (package 5.1 page, covered by
// package 5.4 because it needs the fake compatible endpoint of the runner).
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
}

// Field help triggers sit in the Tab order before their field; they are named
// after the help they control.
const focusedId = page => page.evaluate(() => {
    const node = document.activeElement;
    if (node?.matches('[data-help-trigger]')) return `help:${node.getAttribute('aria-controls')}`;
    return node?.id || node?.name || node?.textContent.trim() || '';
});

async function tabSequence(page, untilId, limit = 12) {
    const visited = [];
    for (let step = 0; step < limit; step += 1) {
        await page.keyboard.press('Tab');
        const id = await focusedId(page);
        visited.push(id);
        if (id === untilId) return visited;
    }
    throw new Error(`Tab did not reach ${untilId}: ${visited.join(', ')}`);
}

async function expectVisibleFocus(locator) {
    const style = await locator.evaluate(node => {
        const computed = getComputedStyle(node);
        return {outline: computed.outlineStyle, shadow: computed.boxShadow};
    });
    expect(style.outline !== 'none' || style.shadow !== 'none', JSON.stringify(style)).toBe(true);
}

async function tabTo(page, id, limit = 30) {
    for (let step = 0; step < limit; step += 1) {
        if (await focusedId(page) === id) return;
        await page.keyboard.press('Tab');
    }
    throw new Error(`Tab did not reach ${id}`);
}

for (const scheme of ['light', 'dark']) for (const width of [1440, 390]) {
    test(`settings form follows the keyboard contract (${scheme}, ${width})`, async ({page}, info) => {
        await page.setViewportSize({width, height: width > 1000 ? 900 : 844});
        await page.addInitScript(choice => localStorage.setItem('theme', choice), scheme);
        await signup(page, info, `settings-${scheme}`);
        await page.goto('/assistant/settings/');
        const endpointGroup = page.locator('[data-assistant-endpoint]');
        await expect(endpointGroup).toBeHidden();
        await expect(page.locator('#id_base_url')).toBeDisabled();

        await page.locator('#id_enabled').focus();
        await expectVisibleFocus(page.locator('#id_enabled'));
        await page.keyboard.press('Space');
        await expect(page.locator('#id_enabled')).toBeChecked();

        // Without the compatible provider, the endpoint is not in the Tab order.
        await page.keyboard.press('Tab');
        expect(await focusedId(page)).toBe('id_provider');
        await expectVisibleFocus(page.locator('#id_provider'));
        expect(await tabSequence(page, 'id_api_key')).toEqual(['help:id_api_key-help', 'id_api_key']);

        // Choosing the compatible provider reveals the endpoint after it.
        await page.locator('#id_provider').focus();
        await page.locator('#id_provider').selectOption('compatible');
        await expect(endpointGroup).toBeVisible();
        expect(await tabSequence(page, 'id_base_url')).toEqual(['help:id_base_url-help', 'id_base_url']);
        await expectVisibleFocus(page.locator('#id_base_url'));
        await page.locator('#id_base_url').selectOption({index: 1});
        expect(await tabSequence(page, 'id_model')).toEqual(['help:id_api_key-help', 'id_api_key',
            'help:id_model-help', 'id_model']);
        await page.keyboard.type('fake-model');

        await tabTo(page, 'id_include_notes');
        await page.keyboard.press('Space');
        await expect(page.locator('#id_include_notes')).toBeChecked();
        expect(await tabSequence(page, 'id_excluded_areas_0')).toEqual(['help:id_include_notes-help',
            'id_excluded_areas_0']);
        const firstArea = page.locator('#id_excluded_areas_0');
        await expect(firstArea).toBeFocused();
        await expectVisibleFocus(firstArea);
        await page.keyboard.press('Space');
        await expect(firstArea).toBeChecked();
        await page.keyboard.press('Space');
        await expect(firstArea).not.toBeChecked();
        await page.keyboard.press('Tab');
        await page.keyboard.press('Space');
        await expect(page.locator('#id_excluded_areas_1')).toBeChecked();

        await tabTo(page, 'id_acknowledge_privacy');
        await page.keyboard.press('Space');
        await expect(page.locator('#id_acknowledge_privacy')).toBeChecked();
        await page.keyboard.press('Tab');
        const save = page.getByRole('button', {name: 'Save settings'});
        await expect(save).toBeFocused();
        await expectVisibleFocus(save);
        await page.screenshot({path: info.outputPath(`settings-${scheme}-${width}.png`), fullPage: true});
        await page.keyboard.press('Enter');
        await expect(page.locator('main')).toContainText('Ready: you can ask Tuxedo.');
        await expect(page.locator('#id_include_notes')).toBeChecked();
        await expect(page.locator('#id_excluded_areas_1')).toBeChecked();

        // A deliberate change away from the compatible provider clears the
        // endpoint and removes it from the Tab order again.
        await page.locator('#id_provider').selectOption('openai');
        await expect(endpointGroup).toBeHidden();
        await page.locator('#id_provider').focus();
        expect(await tabSequence(page, 'id_api_key')).toEqual(['help:id_api_key-help', 'id_api_key']);
    });
}

test('settings form is complete without JavaScript', async ({browser}, info) => {
    const context = await browser.newContext({baseURL: info.project.use.baseURL, javaScriptEnabled: false});
    try {
        const page = await context.newPage();
        await signup(page, info, 'settings-native');
        await page.goto('/assistant/settings/');
        await expect(page.locator('#id_base_url')).toBeVisible();
        await expect(page.locator('#id_base_url')).toBeEnabled();
        await page.locator('#id_enabled').check();
        await page.locator('#id_provider').selectOption('compatible');
        await page.locator('#id_base_url').selectOption({index: 1});
        await page.locator('#id_model').fill('fake-model');
        await page.locator('#id_acknowledge_privacy').check();
        await page.getByRole('button', {name: 'Save settings'}).click();
        await expect(page.locator('main')).toContainText('Ready: you can ask Tuxedo.');
        await page.getByRole('button', {name: 'Load models'}).click();
        await expect(page.locator('#assistant-model-options option')).toHaveAttribute('value', 'fake-model');
        await page.getByRole('button', {name: 'Test connection'}).click();
        await expect(page.locator('main')).toContainText('The provider answered the test prompt.');
    } finally { await context.close(); }
});
