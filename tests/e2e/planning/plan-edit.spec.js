// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Edit plan (J3): a category limit with the shared searchable choice and
// real keyboard events, scope radios, invalid recovery, the attention item
// with its sources, December without a copy, and the native POST without
// JavaScript. Exact J3 values are in planning/tests/test_edit_plan_view.py.
const {test, expect} = require('@playwright/test');
const {selectChoice} = require('../helpers/forms');
const {buildPlanSet, editPlanForm, expectNoHorizontalScroll, planSkipReason, post, shot} = require('../helpers/plan');

test.beforeEach(() => {
    test.skip(Boolean(planSkipReason()), planSkipReason());
});

for (const theme of ['light', 'dark']) {
    test(`J3: a limit from this month on shows over, an attention item and the next month (${theme})`, async ({page}, info) => {
        await page.setViewportSize({width: 1440, height: 900});
        await page.addInitScript(value => localStorage.setItem('theme', value), theme);
        const set = await buildPlanSet(page, info, {prefix: `plan-edit-${theme}`});
        await page.goto('/planning/');
        await page.locator('#plan-edit').focus();
        await page.keyboard.press('Enter');
        await expect(page).toHaveURL(new RegExp(`/planning/edit/\\?month=${set.month}&next=`));
        await expect(page.locator('[data-plan-edit-month]')).toContainText('Plan for');
        // The scope radios are native: the checked radio is the default, and arrows move the choice.
        const forward = page.locator('input[name="limit_scope"][value="forward"]');
        await expect(forward).toBeChecked();
        await forward.focus();
        await page.keyboard.press('ArrowRight');
        await expect(page.locator('input[name="limit_scope"][value="month"]')).toBeChecked();
        await page.keyboard.press('ArrowLeft');
        await expect(forward).toBeChecked();
        await shot(page, `edit-plan-1440-${theme}`);

        // Invalid values stay in the form with their errors.
        await selectChoice(page.locator('#id_limits-0-category'), {label: set.categoryNames.restaurants});
        const amount = page.locator('#id_limits-0-amount');
        await amount.fill('-1');
        await amount.press('Enter');
        await expect(page.locator('[data-form-error-summary]')).toBeVisible();
        await expect(page.locator('#id_limits-0-amount')).toHaveValue('-1');
        await expect(page.locator('#id_limits-0-amount')).toHaveAttribute('aria-invalid', 'true');
        await expectNoHorizontalScroll(page);
        await shot(page, `edit-plan-invalid-1440-${theme}`);

        // Enter in a field saves (the first submit button is Save, not "Add another limit").
        await page.locator('#id_limits-0-amount').fill('600');
        await page.locator('#id_limits-0-amount').press('Enter');
        // Save returns to the validated origin: This month, where Edit plan opened.
        await expect(page).toHaveURL(/\/planning\/$/);
        const limit = page.locator(`[data-plan-limit="${set.categories.restaurants}"]`);
        await expect(limit).toContainText('BRL 640,00 / 600,00');
        await expect(limit.locator('[data-plan-limit-over]')).toHaveText('40,00 over');
        const item = page.locator('[data-plan-attention-item="budgetoverspend"]');
        await expect(item).toContainText(set.categoryNames.restaurants);
        await expect(item.locator(`a[href="/transactions/?category=${set.categories.restaurants}"]`)).toBeVisible();
        await expect(page.locator('[data-plan-notice]')).toBeVisible();
        await shot(page, `this-month-attention-1440-${theme}`);

        // Acknowledge is a POST; the item moves to the reviewed disclosure.
        await item.getByRole('button', {name: 'Acknowledge'}).focus();
        await page.keyboard.press('Enter');
        await expect(page.locator('[data-plan-attention-item="budgetoverspend"]')).toHaveCount(0);
        await expect(page.locator('[data-plan-reviewed]')).toBeVisible();
        await page.locator('[data-plan-notice]').getByRole('button', {name: 'Dismiss notice'}).press('Enter');
        await expect(page.locator('[data-plan-notice]')).toHaveCount(0);

        // The next month uses the same limit without a copy step.
        await page.locator('#plan-month-next').press('Enter');
        await expect(page).toHaveURL(new RegExp(`month=${set.nextMonth}$`));
        await expect(page.locator(`[data-plan-limit="${set.categories.restaurants}"]`)).toContainText('600,00');

        // A change from the next month on leaves this month unchanged.
        await page.goto(`/planning/edit/?month=${set.nextMonth}`);
        const saved = page.locator('[data-plan-limit-saved]');
        await expect(saved).toHaveCount(1);
        await expect(saved.locator('select[name$="-category"]')).toBeDisabled();
        await expect(saved.locator('select[name$="-currency"]')).toBeDisabled();
        await saved.locator('input[name$="-amount"]').fill('700');
        await page.getByRole('button', {name: 'Save plan'}).last().press('Enter');
        await expect(page).toHaveURL(new RegExp(`month=${set.nextMonth}$`));
        await expect(page.locator(`[data-plan-limit="${set.categories.restaurants}"]`)).toContainText('/ 700,00');
        await page.goto('/planning/');
        await expect(page.locator(`[data-plan-limit="${set.categories.restaurants}"]`)).toContainText('/ 600,00');
    });
}

test('Add another limit and Cancel keep the plan unchanged', async ({page}, info) => {
    await page.setViewportSize({width: 1440, height: 900});
    const set = await buildPlanSet(page, info, {prefix: 'plan-edit-rows'});
    await page.goto(`/planning/edit/?month=${set.month}&next=${encodeURIComponent('/planning/')}`);
    await page.locator('#id_target_amount').fill('4000');
    await page.getByRole('button', {name: 'Add another limit'}).press('Enter');
    await expect(page.locator('[data-plan-limit-row]')).toHaveCount(2);
    await expect(page.locator('#id_target_amount')).toHaveValue('4000');
    // The rendered POST still holds unsaved values, so Cancel asks first (AGENTS.md departure contract).
    await page.getByRole('link', {name: 'Cancel'}).click();
    const dialog = page.locator('#departure-confirm');
    await expect(dialog).toBeVisible();
    await dialog.getByRole('button', {name: 'Leave page'}).click();
    await expect(page).toHaveURL(/\/planning\/$/);
    await expect(page.locator('[data-plan-target]')).toContainText('5.000,00');
});

test('after Add another limit, leaving asks first and Keep editing keeps the values', async ({page}, info) => {
    await page.setViewportSize({width: 1440, height: 900});
    const set = await buildPlanSet(page, info, {prefix: 'plan-edit-leave'});
    await page.goto(`/planning/edit/?month=${set.month}`);
    const target = page.locator('#id_target_amount');
    await target.fill('4321');
    await page.getByRole('button', {name: 'Add another limit'}).focus();
    await page.keyboard.press('Enter');
    await expect(page.locator('[data-plan-limit-row]')).toHaveCount(2);
    await expect(target).toHaveValue('4321');
    const goals = page.getByRole('navigation', {name: 'Planning sections'}).getByRole('link', {name: 'Goals'});
    await goals.focus();
    await page.keyboard.press('Enter');
    const dialog = page.locator('#departure-confirm');
    await expect(dialog).toBeVisible();
    await page.keyboard.press('Escape');
    await expect(dialog).toBeHidden();
    // The rendered POST keeps its form address.
    await expect(page).toHaveURL(/\/planning\/edit\/$/);
    await expect(target).toHaveValue('4321');
    // Save is a submission, not a departure: it saves without the dialog.
    await target.press('Enter');
    await expect(page).toHaveURL(new RegExp(`/planning/\\?month=${set.month}$`));
    await expect(page.locator('[data-plan-target]')).toContainText('4.321,00');
});

for (const theme of ['light', 'dark']) {
    test(`a form opened before another device changed the limits saves nothing (${theme})`, async ({page}, info) => {
        await page.setViewportSize({width: 1440, height: 900});
        await page.addInitScript(value => localStorage.setItem('theme', value), theme);
        const set = await buildPlanSet(page, info, {prefix: `plan-edit-stale-${theme}`});
        await post(page, `/planning/edit/?month=${set.month}`, editPlanForm(set.month, {target: '5000',
            goals: {[set.goal]: '500'}, limits: {[set.categories.restaurants]: '600'}}));
        await page.goto(`/planning/edit/?month=${set.month}`);
        await expect(page.locator('[data-plan-limit-saved]')).toHaveCount(1);
        // Another device saves its current form: Restaurants S unchanged plus a new limit that sorts before it.
        const html = await (await page.request.get(`/planning/edit/?month=${set.month}`)).text();
        const key = html.match(/name="limits-0-key" value="([^"]+)"/)[1];
        const other = editPlanForm(set.month, {target: '5000', goals: {[set.goal]: '500'}});
        Object.assign(other, {'limits-TOTAL_FORMS': '2', 'limits-INITIAL_FORMS': '1', 'limits-0-key': key,
            'limits-0-amount': '600', 'limits-1-category': set.categories.groceries, 'limits-1-currency': 'BRL',
            'limits-1-amount': '1000'});
        await post(page, `/planning/edit/?month=${set.month}`, other);
        const amount = page.locator('#id_limits-0-amount');
        await amount.fill('700');
        await amount.press('Enter');
        await expect(page.locator('[data-plan-limits-stale]')).toBeVisible();
        await expect(page.locator('[data-plan-limit-saved]')).toHaveCount(2);
        await expect(page.locator('#id_limits-0-amount')).toHaveValue('1000.00');
        await expect(page.locator('#id_limits-1-amount')).toHaveValue('600.00');
        await expectNoHorizontalScroll(page);
        await shot(page, `edit-plan-stale-1440-${theme}`);
        await page.goto('/planning/');
        await expect(page.locator(`[data-plan-limit="${set.categories.restaurants}"]`)).toContainText('/ 600,00');
        await expect(page.locator(`[data-plan-limit="${set.categories.groceries}"]`)).toContainText('/ 1.000,00');
    });
}

test.describe('Edit plan without JavaScript', () => {
    test.use({javaScriptEnabled: false});
    test('the native form saves the target and a limit', async ({page}, info) => {
        await page.setViewportSize({width: 390, height: 844});
        const set = await buildPlanSet(page, info, {prefix: 'plan-edit-native'});
        await page.goto(`/planning/edit/?month=${set.month}`);
        await page.locator('#id_target_amount').fill('4500');
        await page.locator('#id_limits-0-category').selectOption({label: set.categoryNames.groceries});
        await page.locator('#id_limits-0-amount').fill('1000');
        await page.locator('input[name="target_scope"][value="month"]').check();
        await shot(page, 'edit-plan-nojs-390');
        await page.getByRole('button', {name: 'Save plan'}).last().click();
        await expect(page).toHaveURL(new RegExp(`/planning/\\?month=${set.month}$`));
        await expect(page.locator('[data-plan-target]')).toContainText('4.500,00');
        await expect(page.locator(`[data-plan-limit="${set.categories.groceries}"]`)).toContainText('820,00 / 1.000,00');
        // "Only this month": the next month keeps 5,000.00.
        await page.locator('#plan-month-next').click();
        await expect(page.locator('[data-plan-target]')).toContainText('5.000,00');
    });
});
