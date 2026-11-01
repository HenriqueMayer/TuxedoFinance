// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
const { test, expect } = require('@playwright/test');
async function post(page, path, fields) {
    const response = await page.request.get(path);
    const csrf = (await response.text()).match(/name="csrfmiddlewaretoken" value="([^"]+)"/)[1];
    const saved = await page.request.post(path, {form:{csrfmiddlewaretoken:csrf,...fields},headers:{Referer:response.url()},maxRedirects:0});
    expect(saved.status(), await saved.text()).toBe(302);
}
async function seed(page, info) {
    const name = `cash-${info.workerIndex}-${Date.now()}`;
    await post(page,'/accounts/signup/',{username:name,email:`${name}@example.test`,password1:'Tuxedo-E2E-2026!',password2:'Tuxedo-E2E-2026!'});
    await post(page,'/banking/create/',{name:'Planning bank with a deliberately long institution name for review'});
    const response = await page.request.get('/banking/accounts/create/');
    const bank = (await response.text()).match(/<option value="(\d+)"[^>]*>Planning bank/)[1];
    await post(page,'/banking/accounts/create/',{bank,name:'Checking with a deliberately long account name for mobile review',currency:'BRL',opening_date:'2025-01-01',opening_balance:'1000',pix_enabled:'on'});
    await page.goto('/planning/?new=1');
}
async function prepare(page) {
    await page.locator('#cash-sources > summary').press('Enter');
    await page.locator('#id_cutoff').fill('30/09/2026');
    await page.locator('#id_months').fill('3');
    await page.getByRole('button',{name:'Update sources',exact:true}).click();
    await expect(page.getByRole('heading',{name:'Review source changes'})).toBeVisible();
    await page.getByRole('button',{name:'Apply reviewed sources'}).click();
    await expect(page.locator('#cash-results')).toContainText('Your next months');
}
for (const theme of ['light','dark']) {
    test(`cash plan reconciles and preserves input focus, review and capture (${theme})`,async ({page},info)=>{
        await page.addInitScript(value=>localStorage.setItem('theme',value),theme);
        await seed(page,info); await prepare(page);
        await page.locator('#cash-incomes > summary').press('Enter');
        await page.locator('#id_incomes-0-label').fill('Net salary');
        await page.locator('#id_incomes-0-amount').fill('2000');
        await page.locator('#id_incomes-0-date').fill('05/10/2026');
        await expect(page.locator('#id_incomes-0-advance_date')).toBeHidden();
        await page.locator('#id_incomes-0-advance_amount').fill('500');
        await page.locator('#id_incomes-0-advance_amount').press('Tab');
        await expect(page.locator('#id_incomes-0-advance_date')).toBeFocused();
        await page.locator('#id_incomes-0-advance_date').fill('01/10/2026');
        await page.locator('#id_target_2026_10').fill('1500');
        await page.locator('#cash-expenses > summary').press('Enter');
        await page.locator('#id_expenses-0-label').fill('Extra software');
        await page.locator('#id_expenses-0-amount').fill('100');
        await page.locator('#id_expenses-0-date').fill('10/10/2026');
        await page.locator('#cash-reserves > summary').press('Enter');
        await page.locator('#id_reserves-0-label').fill('Emergency reserve');
        await page.locator('#id_reserves-0-amount').fill('200');
        await page.locator('#id_reserves-0-date').fill('12/10/2026');
        const table = page.locator('[data-cash-month-row="2026-10"]');
        await expect(table).toContainText('1.400,00');
        await expect(table).toContainText('1.200,00');
        await expect(page.locator('#id_reserves-0-date')).toBeFocused();
        await expect(page.locator('#cash-reserves')).toHaveAttribute('open','');
        await expect(page.locator('[data-cash-month-row="2026-11"] td').first()).toHaveText('1.400,00');
        await page.locator('#cash-dates > summary').press('Enter');
        await expect(page.locator('#cash-dates')).toContainText('Incomplete dates');
        await page.locator('#id_target_2026_10').fill('');
        await expect(page.locator('[data-cash-month-row="2026-10"]')).toContainText('2.900,00');
        await page.locator('#id_target_2026_10').fill('0');
        await expect(page.locator('#id_target_2026_10')).toHaveValue('0');
        await page.locator('#id_target_2026_10').fill('1500');
        await expect(table).toContainText('1.200,00');
        await page.locator('#id_name').fill('Quarter review');
        await page.getByRole('button',{name:'Save cash plan'}).click();
        await expect(page).toHaveURL(/\/planning\/cash\/\d+\//);
        await expect(page.locator('#id_name')).toHaveValue('Quarter review');
        await expect(page.locator('[data-cash-month-row="2026-10"]')).toContainText('1.200,00');
        await page.screenshot({path:info.outputPath(`cash-desktop-${theme}.png`),fullPage:true});
        // The summary answers the page question; the month table is primary.
        await expect(page.locator('[data-cash-summary]')).toContainText('December 2026');
        await expect(page.locator('[data-cash-month-row="2026-10"] th')).toContainText('October 2026');
        await expect(page.locator('#id_target_2026_10')).toBeVisible();
        await expect(page.locator('[name="target_2026_09"]')).toHaveCount(0);
        await page.setViewportSize({width:390,height:844});
        expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
        // Phone rows become labelled cards without horizontal table scrolling.
        const card=page.locator('[data-cash-month-row="2026-11"] td').first();
        expect(await card.evaluate(cell=>getComputedStyle(cell,'::before').content)).toContain('Opening');
        const monthTable=page.locator('.cash-month-table');
        expect(await monthTable.evaluate(element=>element.scrollWidth<=element.clientWidth+1)).toBe(true);
        await page.screenshot({path:info.outputPath(`cash-phone-${theme}.png`),fullPage:true});
    });
}
test('cash planning works with native forms and no JavaScript', async ({browser},info)=>{
    const context=await browser.newContext({javaScriptEnabled:false});
    const page=await context.newPage();
    await seed(page,info); await prepare(page);
    await page.locator('#id_target_2026_10').fill('0');
    await page.getByRole('button',{name:'Recalculate',exact:true}).click();
    await expect(page.locator('#cash-results')).toContainText('Your next months');
    await page.locator('#id_name').fill('Native plan');
    await page.getByRole('button',{name:'Save cash plan'}).click();
    await expect(page).toHaveURL(/\/planning\/cash\/\d+\//);
    await expect(page.locator('#id_target_2026_10')).toHaveValue('0');
    await context.close();
});


for (const theme of ['light','dark']) {
test(`cash preview rejects stale responses and exposes invalid input without moving focus (${theme})`, async ({page},info)=>{
    await page.addInitScript(value=>localStorage.setItem('theme',value),theme);
    await seed(page,info); await prepare(page);
    const target=page.locator('#id_target_2026_10');
    let pendingRelease, firstReady;
    const ready=new Promise(resolve=>{firstReady=resolve;});
    const release=new Promise(resolve=>{pendingRelease=resolve;});
    let calls=0;
    await page.route('**/planning/',async route=>{
        if (route.request().headers()['x-cash-preview']!=='1') return route.continue();
        calls+=1;
        const response=await route.fetch();
        if (calls===1) { firstReady(); await release; }
        await route.fulfill({response}).catch(()=>{});
    });
    await target.fill('100'); await ready;
    await target.fill('200');
    await expect(page.locator('[data-cash-month-row="2026-10"]')).toContainText('800,00');
    pendingRelease();
    await expect(target).toBeFocused();
    await expect(target).toHaveValue('200');
    await page.locator('#cash-incomes > summary').press('Enter');
    await page.locator('#id_incomes-0-label').fill('Unfinished income');
    await page.locator('#id_incomes-0-date').fill('12/');
    await expect(page.locator('#cash-results')).toContainText('Results are out of date');
    await expect(page.locator('#cash-results table')).toHaveCount(0);
    await expect(page.locator('#id_incomes-0-date')).toBeFocused();
    await expect(page.locator('#cash-results a[href="#id_incomes-0-date"]')).toBeVisible();
    await expect(page.locator('#cash-incomes')).toHaveAttribute('open','');
    await page.locator('#cash-incomes > summary').press('Enter');
    await page.locator('#cash-results a[href="#id_incomes-0-date"]').press('Enter');
    await expect(page.locator('#cash-incomes')).toHaveAttribute('open','');
    await expect(page.locator('#id_incomes-0-date')).toBeFocused();
    await page.screenshot({path:info.outputPath(`cash-invalid-desktop-${theme}.png`),fullPage:true});
    await page.setViewportSize({width:390,height:844});
    expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
    await page.screenshot({path:info.outputPath(`cash-invalid-phone-${theme}.png`),fullPage:true});
    await page.unroute('**/planning/');
});
}

test('cash preview reauthorizes a logged-out session with GET',async({page},info)=>{
    await seed(page,info);
    const csrf=await page.locator('[name="csrfmiddlewaretoken"]').first().inputValue();
    await page.request.post('/accounts/logout/',{form:{csrfmiddlewaretoken:csrf},headers:{Referer:page.url()}});
    await page.locator('[name^="target_"]').first().fill('500');
    await expect(page).toHaveURL(/accounts\/login/);
    await expect(page.locator('#cash-plan')).toHaveCount(0);
});

for (const theme of ['light','dark']) {
    test(`cash plan is localized and keyboard usable on a phone (${theme}, pt-BR)`,async({page},info)=>{
        await page.addInitScript(value=>localStorage.setItem('theme',value),theme);
        await seed(page,info);
        await page.context().addCookies([{name:'django_language',value:'pt-br',url:info.project.use.baseURL}]);
        await page.reload();
        await page.setViewportSize({width:390,height:844});
        await expect(page.getByRole('heading',{name:'Quanto sobra e quando?'})).toBeVisible();
        await page.locator('#cash-sources > summary').press('Enter');
        await expect(page.locator('#cash-sources')).toContainText('Contas bancárias');
        expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
        await page.locator('[data-cash-target] input').first().fill('0');
        await expect(page.locator('#cash-preview-status')).toHaveText('');
        await expect(page.locator('#cash-results')).toContainText('Seus próximos meses');
        await page.locator('#id_name').fill('Planejamento de revisão');
        await page.getByRole('button',{name:'Recalcular',exact:true}).focus();
        await page.keyboard.press('Tab');
        const save=page.getByRole('button',{name:'Salvar plano de caixa',exact:true});
        await expect(save).toBeFocused();
        const bounds=await save.boundingBox();
        const navigation=await page.locator('[data-app-navigation="mobile"]').boundingBox();
        if (navigation) expect(bounds.y+bounds.height).toBeLessThanOrEqual(navigation.y+1);
        await expect(page.locator('#cash-preview-status')).toHaveText('');
        await page.screenshot({path:info.outputPath(`cash-pt-phone-${theme}.png`),fullPage:true});
        await save.press('Enter');
        await expect(page).toHaveURL(/\/planning\/cash\/\d+\//);
        await expect(page.locator('#id_name')).toHaveValue('Planejamento de revisão');
        await page.setViewportSize({width:1440,height:1000});
        await page.screenshot({path:info.outputPath(`cash-pt-desktop-${theme}.png`),fullPage:true});
    });
}

test('saved cash-plan history restores extra rows without posting a calculation',async({page},info)=>{
    await seed(page,info); await prepare(page);
    await page.locator('#id_name').fill('History plan');
    await page.getByRole('button',{name:'Save cash plan'}).click();
    await expect(page).toHaveURL(/\/planning\/cash\/\d+\//);
    const savedPath=new URL(page.url()).pathname;
    await page.locator('#cash-incomes > summary').press('Enter');
    await page.locator('[name="action"][value="add_incomes"]').click();
    await page.locator('#cash-incomes > summary').press('Enter');
    await page.locator('#id_incomes-1-label').fill('Unsent second income');
    await page.locator('#id_incomes-1-amount').fill('200');
    await page.locator('#id_incomes-1-date').fill('10/10/2026');
    await expect(page.locator('#cash-preview-status')).toHaveText('');
    await page.locator('a[href="/banking/"]').first().click();
    await page.getByRole('button',{name:'Leave page',exact:true}).press('Enter');
    await expect(page).toHaveURL(/\/banking\//);
    let posts=0;
    page.on('request',request=>{if(request.method()==='POST') posts+=1;});
    await page.goBack();
    // Native row addition renders at the form action; history authorization
    // restores that URL rather than replaying its POST or changing the draft.
    await expect(page.locator('#cash-plan')).toBeVisible();
    await expect(page.locator('#id_incomes-1-label')).toHaveValue('Unsent second income');
    await expect(page.locator('#cash-preview-status')).toContainText('out of date');
    expect(posts).toBe(0);
    expect(savedPath).toMatch(/\/planning\/cash\/\d+\//);
});

test('starting a new cash plan confirms discarding an edited plan on the same URL',async({page},info)=>{
    await seed(page,info);
    const target=page.locator('[name^="target_"]').first();
    await target.fill('345');
    await page.getByRole('link',{name:'New cash plan',exact:true}).click();
    const dialog=page.locator('#departure-confirm');
    await expect(dialog).toBeVisible();
    await page.keyboard.press('Escape');
    await expect(target).toHaveValue('345');
    await page.getByRole('link',{name:'New cash plan',exact:true}).click();
    await page.getByRole('button',{name:'Leave page',exact:true}).press('Enter');
    await expect(dialog).toBeHidden();
    await expect(page.locator('[name^="target_"]').first()).toHaveValue('');
});

test('a new plan without hypotheses recaptures a changed period without a review step',async({page},info)=>{
    await seed(page,info);
    await page.locator('#cash-sources > summary').press('Enter');
    const months=page.locator('#id_months');
    await page.locator('#id_cutoff').fill('30/09/2026');
    await months.fill('2');
    await expect(page.locator('#cash-preview-status')).toHaveText('');
    // A month-end cutoff starts with the following month; empty month fields follow the new scope.
    await expect(page.locator('#id_target_2026_11')).toBeVisible();
    await expect(page.locator('[name="target_2026_09"]')).toHaveCount(0);
    await expect(page.locator('#cash-source-info')).toContainText('30/09/2026');
    await expect(page.locator('[data-cash-month-row="2026-10"]')).toBeVisible();
    await expect(months).toBeFocused();
    await page.locator('#id_target_2026_10').fill('100');
    await months.fill('3');
    // With a hypothesis, a scope change still requires the explicit review.
    await expect(page.locator('#cash-results')).toContainText('Review updated sources');
    await expect(page.locator('#id_target_2026_10')).toHaveValue('100');
});
