// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// J8: This month on phones. Left to spend is in the first viewport, the
// blocks follow the phone reading order, 320px has no horizontal scroll, the
// last action stays above the bottom navigation, and without JavaScript the
// month GET and the Edit plan POST work.
const {test, expect} = require('@playwright/test');
const {buildPlanSet, editPlanForm, expectNoHorizontalScroll, planSkipReason, post, shot} = require('../helpers/plan');

const ORDER = ['month', 'left-to-spend', 'attention', 'still-due', 'monthly-spending', 'limits', 'goals', 'explanation'];

test.beforeEach(() => {
    test.skip(Boolean(planSkipReason()), planSkipReason());
});

async function expectReadingOrder(page) {
    const blocks = await page.locator('[data-plan-block]').evaluateAll(nodes => nodes.map(node => ({
        name: node.dataset.planBlock, top: node.getBoundingClientRect().top})));
    expect(blocks.map(block => block.name)).toEqual(ORDER);
    for (let index = 1; index < blocks.length; index++) {
        expect(blocks[index].top, `${blocks[index].name} below ${blocks[index - 1].name}`)
            .toBeGreaterThan(blocks[index - 1].top);
    }
}

for (const language of ['en', 'pt-br']) for (const theme of ['light', 'dark']) {
    test(`J8: phone reading order, first viewport and last action (${language}, ${theme})`, async ({page}, info) => {
        await page.setViewportSize({width: 390, height: 844});
        await page.addInitScript(value => localStorage.setItem('theme', value), theme);
        await buildPlanSet(page, info, {prefix: `plan-mobile-${theme}`, language});
        await page.goto('/planning/');
        await expect(page.locator('html')).toHaveAttribute('lang', language);
        const left = await page.locator('[data-plan-left-to-spend]').boundingBox();
        expect(left.y).toBeGreaterThanOrEqual(0);
        // The value and the limiting value of Left to spend are in the first viewport.
        const limited = await page.locator('[data-plan-limited-by]').boundingBox();
        expect(limited.y + limited.height).toBeLessThanOrEqual(844);
        await expectReadingOrder(page);
        await expectNoHorizontalScroll(page);
        await shot(page, `this-month-390-${language}-${theme}`);
        // The last action is above the bottom navigation after scrolling to the end.
        await page.locator('#plan-calculation summary').focus();
        await page.keyboard.press('Enter');
        const last = page.locator('#plan-calculation a').last();
        await last.scrollIntoViewIfNeeded();
        await page.evaluate(() => window.scrollTo(0, document.documentElement.scrollHeight));
        const action = await last.boundingBox();
        const dock = await page.locator('.app-bottom-navigation').boundingBox();
        expect(action.y + action.height).toBeLessThanOrEqual(dock.y);
        await page.setViewportSize({width: 320, height: 700});
        await page.goto('/planning/');
        await expectNoHorizontalScroll(page);
        await page.goto('/planning/edit/');
        await expectNoHorizontalScroll(page);
        await page.goto('/planning/goals/');
        await expectNoHorizontalScroll(page);
        if (theme === 'light') await shot(page, `goals-320-${language}`);
    });
}

test('J8: long names wrap without horizontal scroll on phones', async ({page}, info) => {
    await page.setViewportSize({width: 320, height: 700});
    const set = await buildPlanSet(page, info, {prefix: 'plan-mobile-long'});
    const name = 'Emergency fund for the complete renovation of the apartment kitchen and bathroom';
    await post(page, `/planning/goals/${set.goal}/edit/`, {name, target_amount: '6000', currency: 'BRL',
        target_date: '', monthly_contribution: '500'});
    const longCategory = 'Restaurantsanddeliverywithoutanyspacesinthename';
    await post(page, '/categories/create/', {name: longCategory, transaction_type: 'EXPENSE'});
    await page.goto('/transactions/create/');
    const category = await page.locator('#id_category option').filter({hasText: longCategory}).getAttribute('value');
    await post(page, `/planning/edit/?month=${set.month}`, editPlanForm(set.month, {target: '5000',
        limits: {[category]: '123456789.99'}, goals: {[set.goal]: '500'}}));
    await page.goto('/planning/');
    await expect(page.locator(`[data-plan-limit="${category}"]`)).toContainText(longCategory);
    await expect(page.locator('[data-plan-goals]')).toContainText(name);
    await expectNoHorizontalScroll(page);
    await shot(page, 'this-month-320-long-names');
    await page.goto('/planning/goals/');
    await expectNoHorizontalScroll(page);
    await page.goto(`/planning/edit/?month=${set.month}`);
    await expectNoHorizontalScroll(page);
    await shot(page, 'edit-plan-320-long-names');
});

test.describe('This month without JavaScript', () => {
    test.use({javaScriptEnabled: false});
    test('J8: the month GET and the Edit plan POST work natively', async ({page}, info) => {
        await page.setViewportSize({width: 390, height: 844});
        const set = await buildPlanSet(page, info, {prefix: 'plan-mobile-native'});
        await page.goto('/planning/');
        await expectReadingOrder(page);
        await page.locator('#plan-month-next').click();
        await expect(page).toHaveURL(new RegExp(`/planning/\\?month=${set.nextMonth}$`));
        await expect(page.locator('[data-plan-left-to-spend]')).toBeVisible();
        await page.locator('#plan-month-current').click();
        await expect(page).toHaveURL(/\/planning\/$/);
        // The help keeps its native disclosure.
        await page.locator('[data-plan-left-to-spend] .help-fallback summary').click();
        await expect(page.locator('[data-plan-left-to-spend] .help-fallback-content')).toBeVisible();
        await shot(page, 'this-month-nojs-390');
        await page.locator('[data-plan-left-to-spend] .help-fallback summary').click();
        await expect(page.locator('[data-plan-left-to-spend] .help-fallback-content')).toBeHidden();
        await page.locator('#plan-edit').click();
        await page.locator('#id_target_amount').fill('4800');
        await page.getByRole('button', {name: 'Save plan'}).last().click();
        await expect(page).toHaveURL(/\/planning\/$/);
        await expect(page.locator('[data-plan-target]')).toContainText('4.800,00');
        // A tampered month is refused without a change.
        await post(page, `/planning/edit/?month=${set.month}`, editPlanForm('9999-99', {target: '1'}), 400);
        await page.goto('/planning/');
        await expect(page.locator('[data-plan-target]')).toContainText('4.800,00');
    });
});
