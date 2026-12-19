
const { chromium } = require('playwright');
const { expect } = require('playwright/test');
const { mkdirSync, readFileSync, writeFileSync } = require('node:fs');
const { resolve } = require('node:path');
const assert = require('node:assert/strict');

const url = process.env.CATALOG_URL || 'http://127.0.0.1:8911';
const qa = resolve('qa/01-catalog');
const out = resolve(qa, 'artifacts');
const { families, stock, gallery, origins } = JSON.parse(
  readFileSync(resolve(qa, '_runtime/candidate/fixture-map.json'), 'utf8'));
const rows = page => page.locator('#lsProducts a');
const step = (page, stage) => page.locator('#lsSteps [data-step="' + stage + '"]').click();
const path = id => '/api/listings/' + id;
const cases = [], errors = [];
let browserDownloadFailure = null;
let currentCase;

async function check(label, fn) {
  currentCase = label;
  const start = Date.now();
  await fn();
  const result = { label, elapsed_ms:Date.now() - start, outcome:'passed' };
  cases.push(result);
  console.log(JSON.stringify(result));
}
async function json(response) {
  assert.ok(response.ok(), response.status() + ' ' + await response.text());
  return response.json();
}
async function open(page, id, name, stage = 'photos') {
  const mode = stage === 'photos' ? 'products' : 'listing';
  await page.goto(url + '/?bookmark=' + id + '&stage=' + stage + '#' + mode + '/' + stage + '/' + id);
  await expect(page.locator('#lsProductTitle')).toHaveText(name);
  await expect(page.locator('#lsGrid')).toHaveAttribute('data-stage', stage);
}
const acceptNext = page => page.once('dialog', dialog => dialog.accept());
async function save(page) {
  const reply = page.waitForResponse(response => response.request().method() === 'PUT' && response.url().includes('/api/listings/'));
  await page.locator('#lsSave').click();
  const saved = await json(await reply);
  await expect(page.locator('#lsStatus')).toHaveText('Saved · v' + saved.revision);
  return saved;
}
async function snapshot(page, name) {
  await page.screenshot({ path:resolve(out, name + '.png'), animations:'disabled' });
}
async function intake(page) {
  if (!await page.locator('#lsIntake').evaluate(node => node.open)) await page.locator('#lsIntake > summary').click();
}

(async () => {
  mkdirSync(out, { recursive:true });
  const start = Date.now();
  const browser = await chromium.launch({ headless:false });
  const outside = new Set();
  try {
    const ctx = await browser.newContext({ baseURL:url, viewport:{ width:1440, height:1000 }, acceptDownloads:true });
    await ctx.route('**/*', route => {
      const requestUrl = new URL(route.request().url());
      if (requestUrl.protocol === 'blob:') return route.continue();
      if (requestUrl.origin !== new URL(url).origin) {
        outside.add(requestUrl.origin);
        return route.abort();
      }
      if (/^\/api\/(listings\/(generate|research|connect|connections)|etsy\/(?!status)|generate|edit-|enhance|refine-|extract-|analyze)/.test(requestUrl.pathname)) {
        errors.push('Provider request attempted: ' + requestUrl.pathname);
        return route.abort();
      }
      return route.continue();
    });
    ctx.on('page', page => page.on('pageerror', error => errors.push(error.message)));
    const page = await ctx.newPage();
    const get = async (key, version) => json(await page.request.get(path(key) + (version ? '?revision=' + version : '')));
    const stockName = 'ช้างทอง Stock elephant';
    const elephant = 'SIMULATION - Teak elephant - Railway test';
    const ganesha = 'SIMULATION B - Standing Ganesha statue';
    const bell = 'SIMULATION - Temple bell with stand';
    const gong = 'SIMULATION B - Gong with stand';
    const frame = 'SIMULATION B - Framed Ganesha display';

    await check('Thai, SKU and status search, 107 stock products and persisted receipts', async () => {
      await open(page, stock[1], stockName);
      await expect(rows(page)).toHaveCount(25);
      await expect(page.locator('#lsCatalogCount')).toHaveText('1–25 of 107');
      await page.locator('#lsCatalogNext').click();
      await expect(page.locator('#lsCatalogCount')).toHaveText('26–50 of 107');
      await page.locator('#lsFind').fill('ช้างทอง');
      await expect(rows(page)).toHaveCount(1);
      await page.locator('#lsProducts [data-field="contents"]').press('Enter');
      await expect(page.locator('#lsContents')).toBeFocused();
      await step(page,'photos');
      await page.locator('#lsFind').fill('COLLISION-01');
      await expect(rows(page)).toHaveCount(2);
      await page.locator('#lsFind').fill('Incomplete facts');
      await expect(rows(page)).toHaveCount(25);
      await page.locator('#lsFind').clear();
      await page.locator('#lsCatalogFilter').selectOption('private');
      await expect(rows(page)).toHaveCount(1);
      await expect(rows(page).first()).toContainText('Private draft');
      await page.locator('#lsCatalogFilter').selectOption('reconcile');
      await expect(rows(page)).toHaveCount(1);
      await page.locator('#lsProducts [data-field="receipt"]').click();
      await expect(page.locator('#lsReceipt')).toBeFocused();
      await expect(page.locator('#lsDestination')).toContainText('Etsy disconnected');
      const {drafts} = await json(await page.request.get('/api/listings'));
      assert.equal(drafts.find(row => row.id === stock[5]).receipt.remote_id, '900000000000000001');
      assert.equal(drafts.find(row => row.id === stock[4]).receipt, null);
    });

    await check('Elephant reference, rehearsal links, saved checks, cover order and ZIP', async () => {
      await open(page, families.elephant, elephant);
      await expect(page.locator('#lsCatalogScope')).toHaveValue('demo');
      await expect(rows(page)).toHaveCount(5);
      for (const family of Object.values(families)) {
        await expect(page.locator('#lsProducts a[data-product="' + family + '"]')).toHaveAttribute('href', '#products/photos/' + family);
      }
      const original = await get(families.elephant);
      assert.equal(original.revision, 3);
      assert.equal(original.photo_ids.length, 3);
      assert.equal(original.fields.tags.length, 13);
      assert.equal(original.evidence.tag_checks.filter(row => row.source === 'eRank alternative').length, 17);
      const checks = [...original.evidence.keywords, ...(original.evidence.history || []), ...(original.evidence.adaptive?.rows || []), ...original.evidence.tag_checks];
      assert.equal(original.fields.tags.filter(tag => checks.some(row => row.phrase === tag && row.checked_on)).length, 13);
      assert.notEqual(original.buyer_photos[0].image_id, original.photo_ids[0]);
      await page.locator('#lsHero img').evaluate(img => img.decode());
      await snapshot(page, 'after-1440');
      await step(page,'copy');
      await expect(page.locator('#lsCoverage')).toContainText('13/13 saved checks');
      await expect(page.locator('#lsCoverage')).toContainText('tags checked today');
      await expect(page.locator('#lsMeasure')).toBeDisabled();
      await step(page,'photos');
      await page.locator('#lsOrder [data-pos="1"] [data-action="cover"]').press('Enter');
      await expect(page.locator('#lsOrder [data-pos="0"] [data-action="select"]')).toBeFocused();
      const copy = await save(page);
      assert.notEqual(copy.id, families.elephant);
      const saved = await get(copy.id);
      assert.equal(saved.simulation, true);
      assert.equal(saved.offer.reviewed, false);
      assert.deepEqual(saved.photo_ids, original.photo_ids);
      assert.equal(saved.buyer_photos[0].image_id, original.buyer_photos[1].image_id);
      assert.deepEqual((await get(families.elephant)).buyer_photos, original.buyer_photos);
      await open(page, copy.id, saved.name, 'review');
      const event = page.waitForEvent('download');
      await page.locator('#lsPack').click();
      const download = await event;
      assert.match(download.suggestedFilename(), /^TEST-ELEPHANT-.*-SIMULATION-v1\.zip$/);
      const pack = await page.request.get(path(copy.id) + '/pack?revision=1');
      assert.ok(pack.ok());
      assert.ok(pack.headers()['content-disposition'].includes(copy.id));
      const bytes = await pack.body();
      assert.equal(bytes.subarray(0,4).toString('hex'), '504b0304');
      writeFileSync(resolve(out,'elephant-offline.zip'), bytes);
      browserDownloadFailure = await download.failure();
      if (browserDownloadFailure) console.log('Browser download manager reported: ' + browserDownloadFailure);
      else await download.saveAs(resolve(out,'elephant-browser.zip'));
    });


    await check('Thai Ganesha, UUID and photo references survive rename and restore', async () => {
      const prior = await get(families.ganesha);
      const source = prior.photo_ids[0];
      const renamed = 'standing-ganesha-renamed.png';
      await json(await page.request.patch('/api/images/' + source + '/rename', {data:{new_name:renamed}}));
      await open(page, families.ganesha, ganesha, 'facts');
      await expect(page.locator('#lsFacts')).toHaveValue(prior.facts);
      await expect(page.locator('#lsFacts')).toHaveValue(/สามเศียรหกกร.*มงกุฎ.*หนู/);
      await page.locator('#lsOpenSheet').click();
      await expect(page.locator('#lsSheet [data-field="Material"] select')).toBeDisabled();
      await expect(page.locator('#lsSheet [data-field="Material"] textarea')).toHaveValue('');
      await page.locator('#lsCloseSheet').click();
      await intake(page);
      await page.locator('#lsSku').fill('Ganesha-local-rename');
      assert.equal((await save(page)).id, families.ganesha);
      await page.locator('#lsVersion').selectOption('1');
      await expect(page.locator('#lsStatus')).toContainText('Restoring v1');
      await save(page);
      const restored = await get(families.ganesha);
      assert.equal(restored.sku, prior.sku);
      assert.equal(restored.facts, prior.facts);
      assert.deepEqual(restored.fields, prior.fields);
      assert.equal(restored.photo_ids[0], renamed);
      assert.ok(restored.buyer_photos.some(p => p.image_id === renamed));
      assert.ok(restored.fact_sheet.some(f => f.image_id === renamed));
      assert.ok(!restored.fact_sheet.some(f => f.image_id === source));
      assert.equal(restored.offer.reviewed, false);
    });

    await check('Bell stand and striker are separate facts and prayer claims stay absent', async () => {
      await open(page, families.bell, bell, 'facts');
      await page.locator('#lsOpenSheet').click();
      await expect(page.locator('#lsSmartRows [data-field="Included base"]')).toBeVisible();
      await expect(page.locator('#lsSmartRows [data-field="Included striker"] textarea')).toHaveValue('');
      await page.locator('#lsSmartRows [data-field="Included base"] textarea').fill('Stand is included (fixture confirmation).');
      await page.locator('#lsSmartRows [data-field="Included base"] select').selectOption('confirmed');
      await page.locator('#lsCloseSheet').click();
      await save(page);
      const draft = await get(families.bell);
      assert.doesNotMatch(draft.fields.description, /prayer|bless/i);
      assert.ok(draft.fact_sheet.some(f => f.field === 'Included base' && f.status === 'confirmed'));
      assert.ok(!draft.fact_sheet.some(f => f.field === 'Included striker'));
      assert.equal(draft.offer.reviewed, false);
      assert.ok(draft.review_reset.length > 0);
    });

    await check('Unknown gong contents block rehearsal until the seller confirms what ships', async () => {
      await open(page, families.gong, gong, 'review');
      const response = page.waitForResponse(res => res.url().includes('/rehearse'));
      await page.locator('#lsRehearse').click();
      assert.equal((await response).status(), 422);
      await expect(page.locator('#lsContents')).toBeFocused();
      await page.locator('#lsContents').selectOption('item');
      await page.locator('#lsOpenSheet').click();
      await expect(page.locator('#lsSmartRows [data-field="Included striker"] textarea')).toHaveValue('');
      await page.locator('#lsCloseSheet').click();
      await save(page);
      await step(page,'review');
      await page.locator('#lsReviewed').check();
      await save(page);
      await page.locator('#lsRehearse').click();
      await expect(page.locator('#lsReceipt')).toContainText('Local rehearsal complete');
      const saved = await get(families.gong);
      assert.ok(saved.simulation);
      assert.ok(!saved.fact_sheet.some(f => f.field === 'Included striker' && f.status === 'confirmed'));
    });

    await check('Empty frame clears approval and preserves original assembled copy in history', async () => {
      const assembled = await get(families.frame);
      assert.equal(assembled.contents, 'assembled');
      assert.match(assembled.fields.description, /Nine gold-colored Ganesha figures/i);
      await open(page, families.frame, frame, 'review');
      await expect(page.locator('#lsReviewed')).toBeChecked();
      await step(page,'facts');
      await intake(page);
      await page.locator('#lsContents').selectOption('empty');
      await step(page,'review');
      await expect(page.locator('#lsReviewed')).not.toBeChecked();
      await expect(page.locator('#lsReviewChanges')).toContainText('what ships');
      const blocked = page.waitForResponse(res => res.url().includes('/rehearse'));
      await page.locator('#lsRehearse').click();
      assert.equal((await blocked).status(), 422);
      await expect(page.locator('#lsReviewed')).toBeFocused();
      await step(page,'facts');
      await intake(page);
      await page.locator('#lsFacts').fill('Empty deep-box frame. No figures included. Offline scenario correction.');
      await step(page,'copy');
      await page.locator('#lsTitle').fill('Empty deep-box frame');
      await page.locator('#lsDescription').fill('An empty frame. Figures are not included.');
      if (!await page.locator('#lsTags').isVisible()) await page.locator('#lsEditTags').click();
      await page.locator('#lsTags').fill('empty display frame');
      await save(page);
      assert.equal((await get(families.frame)).contents, 'empty');
      assert.deepEqual((await get(families.frame, 1)).fields, assembled.fields);
    });

    await check('Gallery collision, missing and mixed SKUs require a choice and preserve the active draft', async () => {
      await open(page, stock[1], stockName);
      await step(page,'facts');
      await intake(page);
      await page.locator('#lsName').fill(stockName + ' unsaved');
      acceptNext(page);
      await page.locator('#modeBtnGallery').click();
      const pick = image => page.locator('.g-card').filter({
        has:page.locator('img[src="/api/outputs/' + image + '"]')
      }).locator('.g-select-box');
      await pick(gallery.elephant[0]).click();
      await page.locator('#prepareListing').click();
      await expect(page.locator('#lsGalleryLink')).toBeVisible();
      await expect(page.locator('#lsLinkHint')).toContainText('Several products match');
      await expect(page.locator('#lsLinkTarget option').filter({hasText:'Matching SKU'})).toHaveCount(2);
      await expect(page.locator('#lsLinkApply')).toBeDisabled();
      await page.locator('#lsLinkCancel').click();
      await expect(page.locator('#lsName')).toHaveValue(stockName + ' unsaved');
      acceptNext(page);
      await page.locator('#modeBtnGallery').click();
      await pick(gallery.elephant[1]).click();
      await pick(gallery.bell[0]).click();
      await page.locator('#prepareListing').click();
      await expect(page.locator('#lsLinkHint')).toContainText('mixed or missing SKUs');
      await page.locator('#lsLinkTarget').selectOption(stock[1]);
      await page.locator('#lsLinkApply').click();
      const saved = await save(page);
      assert.equal(saved.id, stock[1]);
      const draft = await get(saved.id);
      assert.equal(draft.name, stockName + ' unsaved');
      assert.deepEqual(draft.photo_ids, [...gallery.elephant.slice(0,2), gallery.bell[0]]);
      assert.deepEqual(draft.buyer_photos, []);
      await page.locator('#modeBtnGallery').click();
      await page.locator('#btnClearSelection').click();
      await pick(gallery.elephant[1]).click();
      await page.locator('#prepareListing').click();
      await expect(page.locator('#lsGalleryLink')).toBeVisible();
      await page.locator('#lsLinkTarget').selectOption('new');
      await page.locator('#lsLinkApply').click();
      await expect(page.locator('#lsName')).toBeFocused();
      await expect(page.locator('#lsSku')).toHaveValue('');
      await page.locator('#lsName').fill('New from unassigned gallery image');
      const created = await get((await save(page)).id);
      assert.equal(created.sku, '');
      assert.deepEqual(created.photo_ids, [gallery.elephant[1]]);
      assert.deepEqual((await get(saved.id)).photo_ids, draft.photo_ids);
    });


    await check('Two tabs compare stale changes, safely copy, then reload the winner', async () => {
      const second = await ctx.newPage();
      try {
        const name = 'Catalog item 007', seven = '00000000-0000-0000-0000-00000000006b';
        await open(page, seven, name, 'copy');
        await open(second, seven, name, 'copy');
        await page.locator('#lsTitle').fill('Winner from tab one');
        await save(page);
        await second.locator('#lsTitle').fill('Kept from tab two');
        await second.locator('#lsSave').click();
        await expect(second.locator('#lsConflict')).toBeVisible();
        await second.locator('#lsConflictCompare summary').filter({hasText:'Copy'}).click();
        await expect(second.locator('#lsConflictCompare')).toContainText('Winner from tab one');
        await expect(second.locator('#lsConflictCompare')).toContainText('Kept from tab two');
        await snapshot(second, 'revision-conflict');
        await second.locator('#lsConflictKeep').click();
        await expect(second.locator('#lsTitle')).toHaveValue('Kept from tab two');
        await second.locator('#lsSave').click();
        await expect(second.locator('#lsConflict')).toBeVisible();
        await second.locator('#lsConflictCopy').click();
        await expect(second.locator('#lsStatus')).toHaveText('Saved · v1');
        assert.equal((await get(seven)).fields.title, 'Winner from tab one');
        const copiedId = new URL(second.url()).hash.split('/').at(-1);
        assert.notEqual(copiedId, seven);
        assert.equal((await get(copiedId)).fields.title, 'Kept from tab two');
        assert.equal((await get(copiedId)).sku, '');
        await open(second, seven, name, 'copy');
        await page.locator('#lsTitle').fill('Winner updated');
        await save(page);
        await second.locator('#lsTitle').fill('Old tab edits for reload');
        await second.locator('#lsSave').click();
        await expect(second.locator('#lsConflict')).toBeVisible();
        await second.locator('#lsConflictReload').click();
        await expect(second.locator('#lsTitle')).toHaveValue('Winner updated');
      } finally { await second.close(); }
    });

    await check('Zero quantity, duplicate tags, save connection loss, archive and restore', async () => {
      await open(page, stock[3], 'Zero stock', 'offer');
      await expect(page.locator('#lsOffer [name="quantity"]')).toHaveValue('0');
      await page.locator('#lsOffer [name="price"]').fill('19.95');
      await save(page);
      assert.equal((await get(stock[3])).offer.quantity, '0');
      await step(page,'copy');
      if (!await page.locator('#lsTags').isVisible()) await page.locator('#lsEditTags').click();
      await page.locator('#lsTags').fill('same, Same');
      await page.locator('#lsSave').click();
      await expect(page.locator('#lsError')).toContainText('Repeated tag');
      await expect(page.locator('#lsTags')).toBeFocused();
      await page.locator('#lsTags').fill('zero stock');
      const saveUrl = url + path(stock[3]);
      const failSave = route => route.request().method() === 'PUT' ? route.abort('internetdisconnected') : route.fallback();
      await page.route(saveUrl, failSave);
      await page.locator('#lsSave').click();
      await expect(page.locator('#lsError')).toContainText('Studio could not be reached');
      await expect(page.locator('#lsTags')).toHaveValue('zero stock');
      await expect(page.locator('#lsStatus')).toHaveText('Unsaved changes');
      await page.unroute(saveUrl, failSave);
      await save(page);
      await step(page,'photos');
      acceptNext(page);
      await page.locator('#lsArchive').click();
      await expect(page.locator('#lsArchive')).toHaveText('Restore');
      await page.reload();
      await expect(page.locator('#lsArchive')).toHaveText('Restore');
      await expect(page.locator('#lsCatalogScope')).toHaveValue('archive');
      acceptNext(page);
      await page.locator('#lsArchive').click();
      await expect(page.locator('#lsArchive')).toHaveText('Archive');
      await page.reload();
      await expect(page.locator('#lsCatalogScope')).toHaveValue('stock');
      assert.equal((await get(stock[3])).archived, false);
    });

    await check('Rejected and deleted buyer photos can be located and removed', async () => {
      const draft = await get(families.bell);
      const [first, second] = draft.buyer_photos;
      await json(await page.request.patch('/api/images/' + first.image_id + '/review', {data:{review_status:'rejected'}}));
      assert.ok((await page.request.delete('/api/images/' + second.image_id)).ok());
      await open(page, families.bell, bell);
      await expect(page.locator('#lsImageIssue')).toContainText('Rejected by the team');
      await page.locator('#lsOrder [data-pos="1"] [data-action="select"]').press('Enter');
      await expect(page.locator('#lsImageIssue')).toContainText('Missing buyer photo 2');
      await page.locator('#lsOrder [data-pos="1"] [data-action="remove"]').press('Enter');
      await save(page);
      assert.equal((await get(families.bell)).buyer_photos.length, 2);
    });

    await check('390px layout keeps Save in reach when scrolling and supports keyboard save', async () => {
      await page.setViewportSize({width:390,height:844});
      await open(page, families.elephant, elephant);
      await page.locator('#lsHero img').evaluate(img => img.decode());
      await snapshot(page,'after-390');
      await open(page, families.gong, gong, 'offer');
      const latest = (await get(families.gong)).revision;
      await page.locator('#lsOffer [name="price"]').fill('39.99');
      await page.locator('#listingWorkspace').evaluate(node => { node.scrollTop = node.scrollHeight; });
      const saveButton = page.locator('#lsSave');
      await expect(saveButton).toBeInViewport();
      assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
      await saveButton.press('Enter');
      await expect(page.locator('#lsStatus')).toHaveText('Saved · v' + (latest + 1));
      await snapshot(page,'mobile-save');
      assert.equal((await get(families.gong)).offer.price, '39.99');
    });

    assert.deepEqual(errors, []);
    const result = { elapsed_ms:Date.now()-start, cases, page_errors:errors, browser_download_failure:browserDownloadFailure,
      blocked_external_origins:[...outside], origins };
    writeFileSync(resolve(out,'browser-results.json'), JSON.stringify(result,null,2));
    console.log('Catalog browser replay passed.');
  } catch (error) {
    console.error(currentCase, errors, error);
    for (const ctx of browser.contexts()) {
      for (const page of ctx.pages()) if (!page.isClosed()) await snapshot(page, 'failed').catch(() => {});
    }
    throw error;
  } finally { await Promise.race([browser.close(), new Promise(resolve => setTimeout(resolve, 3000))]); }
})().then(() => process.exit(0), error => { console.error(error); process.exit(1); });
