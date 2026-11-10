// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Goals (J4) and Reserve now (J5) with real keyboard events. Exact values
// are in planning/tests/test_goals_view.py and test_reserve_now_view.py.
const {test, expect} = require('@playwright/test');
const {buildPlanSet, expectNoHorizontalScroll, planSkipReason, shot} = require('../helpers/plan');

test.beforeEach(() => {
    test.skip(Boolean(planSkipReason()), planSkipReason());
});

for (const theme of ['light', 'dark']) {
    test(`J4: a lower contribution makes the goal three months late (${theme})`, async ({page}, info) => {
        await page.setViewportSize({width: 1440, height: 900});
        await page.addInitScript(value => localStorage.setItem('theme', value), theme);
        const set = await buildPlanSet(page, info, {prefix: `plan-goals-${theme}`});
        await page.goto('/planning/goals/');
        const row = page.locator(`[data-goal-row="${set.goal}"]`);
        await expect(row.locator('[data-goal-backed]')).toContainText('BRL 300,00 / 6.000,00');
        await expect(row.locator('[data-goal-per-month]')).toHaveText('500,00');
        await expect(row).toContainText('Needs 475,00');
        await expect(row.locator('[data-goal-status]')).toHaveText('On time');
        await expect(page.locator('[data-planning-navigation] [aria-current="page"]')).toHaveText('Goals');
        await shot(page, `goals-1440-${theme}`);
        await page.goto(`/planning/goals/${set.goal}/`);
        await expect(page.locator('[data-goal-required]')).toHaveText('BRL 475,00');
        await shot(page, `goal-detail-1440-${theme}`);
        await page.getByRole('link', {name: 'Edit goal'}).press('Enter');
        const contribution = page.locator('#id_monthly_contribution');
        await contribution.fill('400');
        await contribution.press('Enter');
        await expect(page).toHaveURL(new RegExp(`/planning/goals/${set.goal}/$`));
        await expect(page.locator('[data-goal-status]')).toHaveText('3 months late');
        await page.goto('/planning/goals/');
        await expect(row.locator('[data-goal-status]')).toHaveText('3 months late');
        await expectNoHorizontalScroll(page);
    });
}

test('J5: Reserve now opens Checking with 800, keeps Left to spend and refuses more than the balance', async ({page}, info) => {
    await page.setViewportSize({width: 1440, height: 900});
    const set = await buildPlanSet(page, info, {prefix: 'plan-reserve'});
    const goal = `/planning/goals/${set.goal}/`;
    await page.goto('/planning/');
    await expect(page.locator('[data-plan-left-value]')).toHaveText(/BRL\s+200,00/);
    await page.goto(goal);
    await page.locator('[data-plan-reserve-now]').press('Enter');
    await expect(page).toHaveURL(/\/planning\/goals\/\d+\/reserves\/\d+\/edit\/\?reserve_month=/);
    await expect(page.locator('[data-reserve-now-note]')).toContainText('BRL 500,00 planned, 0,00 reserved so far');
    await expect(page.locator('#id_source')).toHaveValue(`account:${set.account}`);
    await expect(page.locator('#id_amount')).toHaveValue('800.00');
    await shot(page, 'reserve-now-1440-light');

    // Cancel changes nothing and returns to the goal.
    await page.getByRole('link', {name: 'Cancel'}).press('Enter');
    await expect(page).toHaveURL(new RegExp(`${goal}$`));
    await page.goto('/planning/');
    await expect(page.locator('[data-plan-available-now]')).toHaveText('BRL 3.700,00');
    await page.goto(goal);

    // An amount above the balance is refused and stays in the form.
    await page.locator('[data-plan-reserve-now]').press('Enter');
    const amount = page.locator('#id_amount');
    await amount.fill('4000.01');
    await amount.press('Enter');
    await expect(page.locator('[role="alert"]').filter({hasText: 'exceeds the positive balance'}).first()).toBeVisible();
    await expect(amount).toHaveValue('4000.01');
    await shot(page, 'reserve-now-invalid-1440-light');

    await amount.fill('800.00');
    await amount.press('Enter');
    await expect(page).toHaveURL(new RegExp(`${goal}$`));
    await expect(page.locator('[data-plan-reserve-now]')).toHaveCount(0);
    await page.goto('/planning/');
    await expect(page.locator('[data-plan-available-now]')).toHaveText('BRL 3.200,00');
    await expect(page.locator('[data-plan-left-value]')).toHaveText(/BRL\s+200,00/);
});
