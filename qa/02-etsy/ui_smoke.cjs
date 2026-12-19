const assert = require('node:assert/strict');
const path = require('node:path');
const { chromium } = require(process.env.ETSY_QA_PLAYWRIGHT || 'playwright');
const origin = 'https://localhost:8912';
let step = 'launch';
const product = 'dd207044-2d0b-467a-a903-321131bd0200';

async function run() {
  const browser = await chromium.launch({
    executablePath: process.env.ETSY_QA_BROWSER,
    headless: true,
    timeout: 12000,
    args: ['--disable-background-networking', '--disable-sync', '--no-first-run'],
  });
  try {
    const context = await browser.newContext({
      ignoreHTTPSErrors: true, viewport: { width: 1360, height: 970 }, serviceWorkers: 'block',
    });
    await context.route('**/*', route => {
      const url = new URL(route.request().url());
      return url.origin === origin ? route.continue() : route.abort();
    });
    step = 'new page';
    const page = await context.newPage();
    page.setDefaultTimeout(10000);
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    page.on('dialog', dialog => dialog.accept());
    step = 'sign in to Studio';
    const login = await context.request.post(origin + '/api/auth/login', {
      data: { password: 'offline-password' },
    });
    assert.equal(login.status(), 200);
    step = 'begin synthetic consent';
    const connect = await context.request.post(origin + '/api/etsy/connect', {
      headers: { Origin: origin }, maxRedirects: 0,
    });
    assert.equal(connect.status(), 303);
    const simulatedConsent = new URL(connect.headers().location);
    assert.equal(simulatedConsent.hostname, 'etsy.invalid');
    const callback = new URL('/api/etsy/callback', origin);
    callback.searchParams.set('state', simulatedConsent.searchParams.get('state'));
    callback.searchParams.set('code', 'offline-code-sentinel');
    step = 'finish synthetic consent';
    const session = await context.request.get(callback.href, { maxRedirects: 0, timeout: 10000 });
    assert.equal(session.status(), 303);

    step = 'load offer screen';
    await page.goto(origin + '/#listing/offer/' + product);
    step = 'choose structured profiles';
    await page.locator('#lsProfiles').click();
    await page.locator('#lsEtsyCategory').selectOption('11');
    await page.locator('#lsEtsyAttributes select').waitFor();
    await page.locator('#lsEtsyShipping').selectOption('12');
    await page.locator('#lsEtsyProcessing').selectOption('13');
    await page.locator('#lsEtsyReturns').selectOption('14');
    await page.locator('#lsEtsyAttributes select').selectOption('32');
    assert.match(await page.locator('#lsProfilesInfo').textContent(), /Mock Seller.*USD.*Checked/);
    await page.locator('#lsEtsyProfiles').screenshot({ path: path.join(__dirname, 'profiles.png') });

    step = 'submit review';
    await page.locator('#lsOffer button[data-step="review"]').click();
    await page.locator('#lsReviewed').check();
    await page.getByRole('button', { name: 'Review Etsy draft action' }).click();
    await page.waitForFunction(() => document.querySelector('#lsReceipt').textContent.includes('partial'));
    const first = await page.locator('#lsReceipt').textContent();
    assert.match(first, /Etsy ID 910000000000000100/);
    await page.getByRole('button', { name: 'Check Etsy draft' }).click();
    await page.waitForFunction(() => document.querySelector('#lsReceipt').textContent.includes('Ready for a resume review'));
    await page.locator('#toast').waitFor({ state: 'hidden' });
    await page.locator('#lsSummary').screenshot({ path: path.join(__dirname, 'reconciliation.png') });
    await page.getByRole('button', { name: 'Review Etsy draft action' }).click();
    await page.waitForFunction(() => document.querySelector('#lsReceipt').textContent.includes('verified'));
    await page.getByRole('button', { name: 'Check Etsy draft' }).click();
    await page.waitForFunction(() => document.querySelector('#lsReceipt').textContent.includes('· Checked '));
    const checked = await page.locator('#lsReceipt').textContent();
    assert.match(checked, /Last verified v2.*Checked/);
    assert.match(checked, /Etsy ID 910000000000000100/);
    assert.deepEqual(errors, []);
    await context.close();
    console.log('Browser smoke passed: profiles, partial receipt, explicit resume and verification of the same draft ID.');
  } finally {
    await browser.close();
  }
}

// Exit only after all assertions and browser.close() have resolved.
run().then(() => process.exit(0)).catch(error => {
  console.error('Browser smoke failed at ' + step + ' (' + error.name + ').');
  process.exit(1);
});
