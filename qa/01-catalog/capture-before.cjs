const { chromium } = require('playwright');
const { mkdirSync } = require('node:fs');
const { resolve } = require('node:path');

(async () => {
  const url = process.env.CATALOG_URL || 'http://127.0.0.1:8911';
  const out = resolve('qa/01-catalog/artifacts');
  mkdirSync(out, { recursive:true });
  const browser = await chromium.launch({ headless:false });
  try {
    for (const width of [1440, 390]) {
      const page = await browser.newPage({ viewport:{ width, height:width === 390 ? 844 : 1000 } });
      await page.route('**/*', route => {
        return new URL(route.request().url()).origin === new URL(url).origin ? route.continue() : route.abort();
      });
      await page.goto(url + '/#products/photos/00000000-0000-0000-0000-000000000001');
      await page.locator('#lsProductTitle').filter({ hasText:'Teak elephant' }).waitFor();
      await page.locator('#lsHero img').evaluate(img => img.decode());
      await page.screenshot({path:resolve(out, 'before-' + width + '.png')});
      await page.close();
    }
  } finally {
    await Promise.race([browser.close(), new Promise(resolve => setTimeout(resolve, 3000))]);
  }
})().then(() => process.exit(0), error => { console.error(error); process.exit(1); });
