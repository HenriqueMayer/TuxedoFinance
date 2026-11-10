// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// This month (J1, J2): Left to spend, its limiting value, still-due items,
// month links by keyboard, question-mark help and a GET that writes nothing.
// Exact J1/J2 amounts on the fixed date are in planning/tests/test_this_month_view.py.
const {test, expect} = require('@playwright/test');
const {buildPlanSet, editPlanForm, expectNoHorizontalScroll, planSkipReason, post, recordExpense, shot} = require('../helpers/plan');

test.beforeEach(() => {
    test.skip(Boolean(planSkipReason()), planSkipReason());
});

for (const theme of ['light', 'dark']) {
    test(`J1 and J2: Left to spend follows cash, PIX and card purchases (${theme})`, async ({page}, info) => {
        await page.setViewportSize({width: 1440, height: 900});
        await page.addInitScript(value => localStorage.setItem('theme', value), theme);
        const set = await buildPlanSet(page, info, {prefix: `plan-month-${theme}`});
        await page.goto('/planning/');
        const left = page.locator('[data-plan-left-to-spend]');
        await expect(left.locator('[data-plan-left-value]')).toHaveText(/BRL\s+200,00/);
        await expect(left.locator('[data-plan-limited-by="cash"]')).toContainText('Limited by cash. The plan allows BRL 300,00.');
        await expect(left).toContainText('Projection');
        await expect(page.locator('[data-plan-available-now]')).toHaveText('BRL 3.700,00');
        await expect(page.locator('[data-plan-due-total]')).toHaveText('BRL 3.000,00');
        const due = page.locator('[data-plan-due-list]');
        await expect(due).toContainText('Card A invoice');
        await expect(due).toContainText('Rent');
        await expect(page.locator('[data-plan-due-contributions]')).toContainText('Emergency fund');
        await expect(page.locator('[data-plan-block="attention"]')).toHaveCount(0);
        await expect(page.locator('[data-planning-navigation] [aria-current="page"]')).toHaveText('This month');
        await expectNoHorizontalScroll(page);
        await shot(page, `this-month-1440-${theme}`);

        // J2: a PIX expense lowers Left to spend; a card purchase moves only the next invoice.
        await recordExpense(page, set, '100.00');
        await page.goto('/planning/');
        await expect(left.locator('[data-plan-left-value]')).toHaveText(/BRL\s+100,00/);
        await recordExpense(page, set, '100.00', {card: true});
        await page.goto('/planning/');
        await expect(left.locator('[data-plan-left-value]')).toHaveText(/BRL\s+100,00/);
    });
}

test('month links keep keyboard focus and the native GET query', async ({page}, info) => {
    await page.setViewportSize({width: 1440, height: 900});
    const set = await buildPlanSet(page, info, {prefix: 'plan-month-keys'});
    await page.goto('/planning/');
    await expect(page.locator('#plan-month-current')).toHaveCount(0);
    const next = page.locator('#plan-month-next');
    await next.focus();
    await page.keyboard.press('Enter');
    await expect(page).toHaveURL(new RegExp(`/planning/\\?month=${set.nextMonth}$`));
    await expect(page.locator('#plan-month-next')).toBeFocused();
    await expect(page.locator('[data-plan-left-to-spend]')).toContainText('Left to spend in');
    const back = page.locator('#plan-month-current');
    await expect(back).toBeVisible();
    // The previous arrow keeps its slot when Back to this month appears.
    const arrow = await page.locator('#plan-month-previous').boundingBox();
    await page.locator('#plan-month-previous').focus();
    await page.keyboard.press('Enter');
    await expect(page).toHaveURL(new RegExp(`/planning/\\?month=${set.month}$`));
    await expect(page.locator('#plan-month-previous')).toBeFocused();
    expect((await page.locator('#plan-month-previous').boundingBox()).x).toBeCloseTo(arrow.x, 0);
    await page.locator('#plan-month-previous').press('Enter');
    await expect(page).toHaveURL(new RegExp(`/planning/\\?month=${set.previousMonth}$`));
    await expect(page.locator('[data-plan-left-to-spend]')).toContainText('Spending in');
    await page.locator('#plan-month-current').press('Enter');
    await expect(page).toHaveURL(/\/planning\/$/);
    await expect(page.locator('#plan-month-current')).toHaveCount(0);
    await expect(page.locator('[data-plan-left-to-spend]')).toContainText('Left to spend in');
});

test('Left to spend help opens on hover and focus and closes on leave and Escape', async ({page}, info) => {
    await page.setViewportSize({width: 1440, height: 900});
    await buildPlanSet(page, info, {prefix: 'plan-month-help'});
    await page.goto('/planning/');
    const trigger = page.locator('[data-help-trigger][aria-controls="plan-left-help"]');
    const content = page.locator('#plan-left-help');
    await trigger.hover();
    await expect(content).toBeVisible();
    const box = await content.boundingBox();
    expect(box.width).toBeGreaterThanOrEqual(300);
    expect(box.x + box.width).toBeLessThanOrEqual(1440);
    await page.mouse.move(5, 5);
    await expect(content).toBeHidden();
    await trigger.focus();
    await expect(content).toBeVisible();
    await page.keyboard.press('Escape');
    await expect(content).toBeHidden();
    await expect(trigger).toBeFocused();
});

test('from 1024px the blocks form two columns and Tab follows the reading order', async ({page}, info) => {
    await page.setViewportSize({width: 1440, height: 900});
    await buildPlanSet(page, info, {prefix: 'plan-month-order'});
    await page.goto('/planning/');
    const blocks = ['left-to-spend', 'still-due', 'limits'];
    const boxes = {};
    for (const name of blocks) boxes[name] = await page.locator(`[data-plan-block="${name}"]`).boundingBox();
    // Left to spend and Still due form the left column; the limits stay on the right.
    expect(boxes['left-to-spend'].x).toBeLessThan(boxes.limits.x);
    expect(Math.abs(boxes['left-to-spend'].x - boxes['still-due'].x)).toBeLessThan(2);
    expect(boxes['left-to-spend'].y).toBeLessThan(boxes['still-due'].y);
    // Real Tab presses visit the blocks in the reading order.
    const order = [];
    await page.locator('#plan-month-next').focus();
    for (let index = 0; index < 60; index++) {
        await page.keyboard.press('Tab');
        const block = await page.evaluate(() => document.activeElement?.closest('[data-plan-block]')?.dataset.planBlock || '');
        if (block && order[order.length - 1] !== block) order.push(block);
        if (block === 'limits') break;
    }
    expect(order.length).toBeGreaterThanOrEqual(2);
    expect(order).toEqual(blocks.filter(name => order.includes(name)));
    await shot(page, 'this-month-grid-order-1440-light');
});

test('a category limit changes on its row with the keyboard and in place', async ({page}, info) => {
    await page.setViewportSize({width: 1440, height: 900});
    const set = await buildPlanSet(page, info, {prefix: 'plan-limit-inline'});
    await post(page, `/planning/edit/?month=${set.month}`, editPlanForm(set.month, {target: '5000',
        limits: {[set.categories.other]: '500'}, goals: {[set.goal]: '500'}}));
    await page.goto('/planning/');
    const row = page.locator('[data-plan-limit]').first();
    const field = row.locator('input[name="amount"]');
    const id = await field.getAttribute('id');
    await field.fill('abc');
    await field.press('Enter');
    await expect(page.locator(`#${id}`)).toHaveAttribute('aria-invalid', 'true');
    await expect(page.locator(`#${id}`)).toHaveValue('abc');
    await page.locator(`#${id}`).fill('987,65');
    await page.locator(`#${id}`).press('Enter');
    await expect(page.locator(`#${id}`)).not.toHaveAttribute('aria-invalid', 'true');
    await expect(page.locator(`#${id}`)).toHaveValue('987,65');
    await expect(page.locator(`#${id}`)).toBeFocused();
    await expect(page.locator('[data-plan-limit]').first()).toContainText('987,65');
});
