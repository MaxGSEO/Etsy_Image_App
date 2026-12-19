// Listing mode shares the Studio gallery, upload endpoint, and review database.
const listing = (() => {
  const $ = id => document.getElementById('ls' + id);
  const workspace = document.getElementById('listingWorkspace');
  const fields = ['title', 'tags', 'description'];
  const emptyEvidence = () => ({ source: 'Seller facts', date: '', keywords: [], offers: [], warnings: [] });
  const count = text => Array.from(text).length;
  const key = text => text.trim().toLowerCase().replace(/\s+/g, ' ');
  const options = (select, rows) => select.replaceChildren(...rows.map(([label, value]) => new Option(label, value)));
  let id, revision, photos, evidence, reasons, questions, catalog, active, proposal;
  let acceptedReview, pendingReview, descriptionSections = [];
  let factSheet = [], sellerPrompts = [];
  const visualLabels = {Color:'สี', 'Accent color':'สีส่วนประกอบ', Pose:'ท่าทาง', Position:'ตำแหน่ง',
    Shape:'รูปทรง', Contour:'แนวโค้ง', Pattern:'ลวดลาย',
    Texture:'พื้นผิว', Details:'รายละเอียด', Markings:'เครื่องหมาย', Design:'ดีไซน์'};
  const manualLabels = {Use:'การใช้งาน', Product:'สินค้า', Material:'วัสดุ', Dimensions:'ขนาด', Weight:'น้ำหนัก',
    Origin:'แหล่งที่มา', Production:'วิธีผลิต', Finish:'การเคลือบผิว', Condition:'สภาพสินค้า',
    Contents:'สิ่งที่ได้รับ', Care:'การดูแล', Shipping:'การจัดส่ง'};
  let dirty = false, busy = false, editingTags = true, initialized = false, missing = 0, stale = false;

  async function api(path, body, method = 'POST') {
    if (path === '/generate') body = {...body, pipeline: $('Pipeline').value};
    const res = await fetch('/api/listings' + path, body === undefined ? {} : {
      method, headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body),
    });
    const value = await res.json();
    if (!res.ok) throw new Error(typeof value.detail === 'string' ? value.detail :
      value.detail?.[0]?.msg || 'Could not complete this request.');
    return value;
  }

  function error(message = '') {
    $('Error').hidden = !message;
    $('Error').textContent = message;
    if (message) $('Error').scrollIntoView({block:'nearest'});
  }

  async function run(label, fn) {
    if (busy) return;
    busy = true;
    error();
    $('Message').textContent = label;
    $('Status').textContent = label;
    $('Grid').inert = true;
    workspace.querySelector('.ls-toolbar').inert = true;
    try { await fn(); }
    catch (err) { error(err.message); showToast(err.message, true); }
    finally {
      $('Grid').inert = false;
      workspace.querySelector('.ls-toolbar').inert = false;
      busy = false;
      $('Message').textContent = '';
      status();
    }
  }

  function status() {
    $('Status').textContent = dirty ? 'Unsaved changes' : revision ? 'Saved · v' + revision : 'New draft';
    $('Save').disabled = !dirty && revision > 0;
    $('Save').textContent = fixture ? 'Save a copy' : 'Save draft';
  }

  function change() {
    $('Reviewed').checked = false;
    $('Receipt').textContent = '';
    dirty = true;
    status();
  }

  function canReplace() {
    return !dirty || confirm('Discard the unsaved changes to this draft?');
  }

  function readCopy() {
    return {
      title: $('Title').value.trim(), description: $('Description').value.trim(),
      tags: $('Tags').value.split(/[,\n]/).map(t => t.trim()).filter(Boolean),
    };
  }

  function readProduct() {
    const name = $('Name').value.trim();
    if (!name) {
      showStage('facts');
      $('Intake').open = true;
      throw new Error('Enter a working name under Product details.');
    }
    return {name, sku: $('Sku').value.trim(), contents: $('Contents').value,
      facts: $('Facts').value.trim(), fact_sheet: factSheet, seller_prompts: sellerPrompts, photo_ids: photos, evidence};
  }

  function sheetCount() {
    const confirmed = factSheet.filter(r => r.status === 'confirmed').length;
    const pending = factSheet.filter(r => r.status === 'pending').length;
    $('SheetCount').textContent = factSheet.length ?
      confirmed + ' confirmed · ' + pending + ' to review / รอตรวจสอบ' : 'Review photos or enter details · ตรวจสอบข้อมูล';
  }

  function renderSheet() {
    const row = (field, label) => {
      const entry = factSheet.find(r => r.field === field);
      const obs = entry?.observation;
      const index = photos.indexOf(entry?.image_id);
      const state = entry?.status || 'pending';
      const title = field + ' · ' + label;
      const source = obs ? '<header>' + (index < 0 ? '<span>Original removed · ไม่มีรูปต้นฉบับ</span>' :
        '<img alt="Photo ' + (index+1) + '" src="/api/outputs/' + encodeURIComponent(entry.image_id) +
        '"><span>Photo ' + (index+1) + ' · รูปที่ ' + (index+1) + '</span>') +
        '<p>' + escapeHtml(obs.english) + '<br><span lang="th">' + escapeHtml(obs.thai) + '</span></p>' +
        '<button type="button" class="text-btn" lang="th">ใช้ข้อความภาษาไทย</button></header>' : '';
      return '<div class="ls-fact" data-field="' + field + '" data-state="' + state + '">' + source +
        '<label>' + title + '<textarea rows="2" maxlength="300" placeholder="English / ภาษาไทย"></textarea></label>' +
        '<label>Status · สถานะ<select aria-label="' + title + ' status"><option value="pending">Review · รอตรวจสอบ</option>' +
        '<option value="confirmed">Confirm · ยืนยัน</option><option value="excluded">Exclude · ไม่ใช้</option></select></label></div>';
    };
    $('SheetFacts').textContent = $('Facts').value.trim() || 'No prior facts · ยังไม่มีข้อมูล';
    $('PhotoScope').textContent = photos.length ?
      'Sends up to 3 original photos and confirmed facts to Gemini · ส่งรูปต้นฉบับไม่เกิน 3 รูปและข้อมูลที่ยืนยันแล้ว' :
      'Add original photos first · กรุณาเพิ่มรูปต้นฉบับก่อน';
    $('Inspect').disabled = !photos.length;
    $('Observations').innerHTML = factSheet.filter(r => visualLabels[r.field])
      .map(r => row(r.field,visualLabels[r.field])).join('');
    const prompts = new Map(sellerPrompts.map(q => [q.field, q.thai]));
    $('Smart').hidden = !prompts.size;
    $('SmartRows').innerHTML = [...prompts].map(([field, thai]) =>
      '<p lang="th">' + escapeHtml(thai) + '</p>' + row(field, manualLabels[field])).join('');
    $('ManualRows').innerHTML = Object.entries(manualLabels).filter(([field]) => !prompts.has(field)).map(([field,label]) => row(field,label)).join('');
    for (const el of $('Sheet').querySelectorAll('[data-field]')) {
      const entry = factSheet.find(r => r.field === el.dataset.field);
      const input = el.querySelector('textarea'), select = el.querySelector('select');
      input.value = entry?.value || '';
      select.value = el.dataset.state;
      select.disabled = !input.value.trim();
      input.oninput = () => {
        input.value = input.value.replace(/[\r\n]+/g, ' ');
        select.disabled = !input.value.trim();
        select.value = 'pending';
        select.onchange();
      };
      if (entry?.observation) el.querySelector('button').onclick = () => {
        input.value = entry.observation.thai;
        input.oninput();
        input.focus();
      };
      select.onchange = () => {
        const previous = factSheet.find(r => r.field === el.dataset.field);
        const value = input.value.trim();
        el.dataset.state = select.value;
        const wasConfirmed = previous?.status === 'confirmed';
        if (!value && !entry?.observation) factSheet = factSheet.filter(r => r !== previous);
        else {
          const next = {field: el.dataset.field, value: value || entry.observation.english, status: select.value};
          if (previous) Object.assign(previous, next);
          else factSheet.push(next);
        }
        if (wasConfirmed || select.value === 'confirmed') {
          $('Facts').dispatchEvent(new Event('input'));
          $('SheetStatus').textContent = 'Rebuild the description after changes · สร้างคำอธิบายใหม่หลังแก้ไข';
        }
        sheetCount();
        change();
      };
    }
  }

  $('OpenSheet').onclick = () => {
    $('SheetStatus').textContent = '';
    renderSheet();
    $('Sheet').showModal();
    $('Sheet').scrollTop = 0;
  };
  $('CloseSheet').onclick = () => $('Sheet').close();
  $('Sheet').oncancel = e => { if (busy) e.preventDefault(); };
  $('Inspect').onclick = () => run('Analyzing photos…', async () => {
    $('Sheet').inert = true;
    $('SheetStatus').textContent = 'Analyzing photos… กำลังวิเคราะห์รูปภาพ';
    try {
      const {name, facts, fact_sheet, photo_ids} = readProduct();
      const result = await api('/generate', {name, facts, fact_sheet, photo_ids, evidence,
        current:{title:'',tags:[],description:''}, use_photos:true, target:'factsheet'});
      sellerPrompts = result.prompts || [];
      const keep = factSheet.filter(r => !r.observation || r.status !== 'pending' || r.value !== r.observation.english);
      const added = result.observations.filter(o => !keep.some(r => r.field === o.field)).map(o => ({
        field:o.field, value:o.english, status:'pending', observation:o, image_id:photos[o.photo-1],
      }));
      factSheet = [...added, ...keep];
      $('SheetStatus').textContent = added.length + ' suggestions to review · ข้อเสนอแนะรอตรวจสอบ';
      renderSheet();
      sheetCount();
      change();
    } catch (err) { $('SheetStatus').textContent = err.message; }
    finally { $('Sheet').inert = false; }
  });

  function keywordMap(fresh = false) {
    return new Map([...(fresh ? [] : evidence.history || []), ...evidence.keywords, ...(evidence.adaptive?.rows || []),
      ...(evidence.tag_checks || [])].map(row => [key(row.phrase), row]));
  }

  function adaptiveTable(tags) {
    const run = evidence.adaptive;
    if (!run) return '';
    const used = new Set(tags.map(key));
    const chosen = run.rows.filter(r => used.has(key(r.phrase)));
    return '<details><summary>Adaptive research · ' + chosen.length + ' of ' + run.rows.length +
      ' new phrases used</summary><p>Before expansion, ' + run.measured +
      '/13 tags had search estimates (including &lt; 20). ' +
      (run.demand_count == null ? '' : run.demand_count + '/13 reached 20 searches. ') +
      'Related search · ' + escapeHtml([run.seed, run.secondary].filter(Boolean).join(' + ')) +
      Object.entries(run.clusters || {}).map(([group,term]) =>
        ' · ' + escapeHtml(group) + ' — ' + escapeHtml(term)).join('') +
      ' · ' + escapeHtml(run.date) + '</p><ul>' + run.rows.map(r => '<li>' + escapeHtml(r.phrase) +
        ' · ' + escapeHtml(r.checked_on ? r.searches : 'Unavailable') +
        (r.intent ? ' · ' + escapeHtml(r.intent) : '') +
        (used.has(key(r.phrase)) ? ' · Used' : '') + '</li>').join('') + '</ul></details>';
  }

  function opportunityTable(choices, tags) {
    if (!choices?.some(c => c.opportunity != null)) return '';
    const selected = new Set(tags.map(key));
    const rows = keywordMap();
    const list = [...choices].sort((a,b) => (b.opportunity ?? -1) - (a.opportunity ?? -1));
    const scored = list.filter(c => c.opportunity != null && selected.has(key(c.phrase))).length;
    return '<details class="ls-alternatives"><summary>Commercial opportunity · ' + scored + '/' + tags.length +
      ' selected tags scored</summary><p>Up to 40 points for relevance, 20 for searches, 15 for clicks, ' +
      '10 for CTR and 15 for lower competition. Missing signals earn no points. &lt; 20 is a low evidence tier. ' +
      'No score means both searches and clicks are missing. Scores do not predict sales.</p>' +
      '<ul>' + list.map(c => {
        const row = rows.get(key(c.phrase));
        const excluded = c.decision === 'Skip' || ['Reject','Uncertain','Legacy'].includes(c.fit);
        const label = excluded ? 'Excluded' : c.opportunity == null ? 'No score' : c.opportunity + '/100';
        return '<li><strong>' + escapeHtml(c.phrase) + '</strong> · ' + escapeHtml(String(label)) +
          (selected.has(key(c.phrase)) ? ' · Used' : '') + '<p>' + escapeHtml(c.fit) +
          ' · Searches ' + escapeHtml(row?.searches || 'Unknown') + ' · Clicks ' + escapeHtml(row?.clicks || 'Unknown') +
          ' · CTR ' + escapeHtml(row?.ctr || 'Unknown') + ' · Competition ' + escapeHtml(row?.competition || 'Unknown') +
          '</p></li>';
      }).join('') + '</ul></details>';
  }

  function historyTable(tags) {
    const groups = evidence.previous_sets || [];
    const fresh = keywordMap(true);
    const extra = (evidence.history || []).filter(r => !fresh.has(key(r.phrase)));
    if (!groups.length && !extra.length) return '';
    const selected = new Set(tags.map(key));
    const kept = extra.filter(r => selected.has(key(r.phrase))).map(r => r.phrase);
    return '<details><summary>Research history · ' + kept.length + ' of ' + extra.length +
      ' additional phrases used</summary><p>Used only from history · ' +
      escapeHtml(kept.join(', ') || 'None') + '</p>' +
      groups.map((group,i) => '<p><strong>' + (i ? 'Earlier' : 'Previous') + '</strong> · ' +
        group.filter(t => selected.has(key(t))).length + '/13 retained<br>' +
        escapeHtml(group.join(', ')) + '</p>').join('') +
      '<p>Revised sets replace unavailable, duplicate or ineligible terms and restore missing intents. Identical sets are compared once.</p></details>';
  }

  function portfolioTable(portfolio, historical = false) {
    if (!portfolio) return '';
    const {sets, scores, votes, winners} = portfolio;
    const rows = keywordMap();
    const original = sets.Original;
    const items = Object.entries(sets).map(([name, tags]) => {
      const added = tags.filter(t => !original.includes(t));
      const removed = original.filter(t => !tags.includes(t));
      const measured = tags.filter(t => /^(?:[\d,]+|<\s*20)$/.test(rows.get(key(t))?.searches || '')).length;
      return '<li><strong>' + escapeHtml(name) + (name === winners.Overall ? ' · Selected' : '') +
        '</strong> · ' + (100 * scores.Overall[name]).toFixed(1) + '% preference · ' + measured +
        '/13 with search data<p>' + (added.length ? 'Added · ' + escapeHtml(added.join(', ')) +
        '<br>Removed · ' + escapeHtml(removed.join(', ')) : escapeHtml(tags.join(', '))) + '</p></li>';
    }).join('');
    return '<details><summary>Tag portfolio · Decision 2' + (historical ? ' · Before editing' : '') + '</summary>' +
      '<p>Best fit · ' + escapeHtml(winners.Fit) + ' · Demand · ' + escapeHtml(winners.Demand) +
      ' · Coverage · ' + escapeHtml(winners.Coverage) +
      (winners.Commercial ? ' · Commercial opportunity · ' + escapeHtml(winners.Commercial) : '') +
      '</p><p>Mean model preference across ' +
      votes.length + ' option orders. Original is the initial 13-tag selection. Changes are relative to it. ' +
      'Search data includes &lt; 20. These scores do not predict sales.</p><ul>' + items + '</ul></details>';
  }

  function intentTable(choices, tags, photoCount = 0) {
    if (!choices?.length) return '';
    const selected = new Set(tags.map(key));
    const picked = choices.filter(c => selected.has(key(c.phrase)));
    const intents = new Set(picked.map(c => c.intent));
    const excluded = choices.filter(c => c.decision === 'Skip' || ['Reject','Uncertain'].includes(c.fit));
    const showFit = choices.some(c => c.fit && c.fit !== 'Legacy');
    const rows = choices.map(c => {
      const match = picked.find(p => key(c.family) === key(p.family));
      const shorter = !c.phrase.includes(' ') && tags.find(t => key(t).split(' ').includes(key(c.phrase)));
      const status = excluded.includes(c) ? 'Excluded' : selected.has(key(c.phrase)) ? 'Used' : match || shorter ?
        'Covered by ' + (match?.phrase || shorter) : 'Reserve';
      return '<li><strong>' + escapeHtml(c.phrase) + '</strong> · ' + escapeHtml(c.intent) +
        ' · ' + escapeHtml(status) + (c.decision ? ' · Decision 2: ' + escapeHtml(c.decision) : '') +
        '<p>' + escapeHtml(showFit ? c.fit : c.family) + ' — ' + escapeHtml(c.reason) + '</p></li>';
    }).join('');
    const fit = showFit ? '<details><summary>Product fit · ' + excluded.length + ' excluded</summary><p>' +
      (photoCount ? 'Seller facts and ' + photoCount + ' uploaded reference(s)' : 'Seller facts only') +
      ' · Model assessment</p><ul>' + excluded.map(c => '<li><strong>' + escapeHtml(c.phrase) +
        '</strong> · ' + escapeHtml(c.fit) + (c.decision === 'Skip' ? ' · Decision 2: Skip' : '') +
        '<p>' + escapeHtml(c.reason) + '</p></li>').join('') + '</ul></details>' : '';
    return fit + '<details><summary>Search intent · ' + intents.size + ' groups · ' + tags.length +
      ' tags</summary><ul>' + rows + '</ul></details>';
  }

  function alternativeTable(tags) {
    const rows = (evidence.tag_checks || []).filter(r => r.source === 'eRank alternative');
    if (!rows.length) return '';
    const used = new Set(tags.map(key));
    const matches = rows.filter(r => used.has(key(r.phrase))).length;
    const checked = rows.filter(r => r.checked_on).length;
    return '<details class="ls-alternatives"><summary>Alternatives · ' + checked + '/' + rows.length +
      ' checked · ' + matches + ' used</summary><table><thead><tr><th>Phrase</th><th>Monthly searches</th>' +
      '<th>Competition</th><th>In tags</th></tr></thead><tbody>' + rows.map(r => {
        const chosen = used.has(key(r.phrase));
        return '<tr' + (chosen ? ' class="selected"' : '') + '><td>' + escapeHtml(r.phrase) +
          '</td><td>' + escapeHtml(r.checked_on ? r.searches : 'Unavailable') + '</td><td>' +
          escapeHtml(r.competition) + '</td><td>' + (chosen ? 'Yes' : '—') + '</td></tr>';
      }).join('') + '</tbody></table></details>';
  }

  function coverage(tags, fresh = false) {
    const rows = keywordMap(fresh);
    const today = new Date().toISOString().slice(0,10);
    const missing = tags.filter(tag => rows.get(key(tag))?.checked_on !== today);
    const unknown = tags.filter(tag => rows.get(key(tag))?.checked_on === today &&
      rows.get(key(tag)).searches === 'Unknown').length;
    const demand = tags.filter(tag => {
      const row = rows.get(key(tag));
      const value = row?.searches?.replaceAll(',', '').trim();
      return row?.checked_on === today && /^[0-9]{1,12}$/.test(value) && Number(value) >= 20;
    }).length;
    return {missing, label: (tags.length - missing.length) + '/' + tags.length +
      ' tags checked today · eRank · ' + demand + ' with 20+ searches' + (unknown ? ' · ' + unknown + ' without volume estimates' : '')};
  }

  function formatCopy(copy) {
    return [copy.title, copy.tags.join(', '), copy.description].join('\n\n');
  }

  function validate() {
    const copy = readCopy();
    const duplicates = new Set();
    const issues = [];
    copy.tags.forEach(tag => {
      if (count(tag) > 20) issues.push(tag + ' is ' + count(tag) + ' characters. Maximum 20.');
      if (duplicates.has(key(tag))) issues.push('Repeated tag: ' + tag);
      duplicates.add(key(tag));
    });
    if (copy.tags.length > 13) issues.push('Remove ' + (copy.tags.length - 13) + ' tag(s).');
    $('TagError').textContent = issues.join(' ');
    $('TagCount').textContent = copy.tags.length + ' / 13';
    $('Verification').hidden = !catalog.erank || !copy.tags.length;
    const report = coverage(copy.tags);
    const checks = keywordMap();
    const savedCount = copy.tags.filter(tag => checks.get(key(tag))?.checked_on).length;
    $('Coverage').textContent = savedCount && report.missing.length === copy.tags.length ?
      savedCount + '/' + copy.tags.length + ' saved eRank checks · Refresh for today' : report.label;
    $('Measure').disabled = !!issues.length || !copy.tags.length;
    $('Final').disabled = !!issues.length || !copy.title || !copy.description;
    $('TitleCount').textContent = count(copy.title) + ' / 140';
    const long = count(copy.title) > 140 || /[\r\n]/.test(copy.title);
    if (/[\r\n]/.test(copy.title)) $('TitleCount').textContent = 'Use a single line';
    const warnings = [];
    const text = [copy.title, ...copy.tags, copy.description].join(' ');
    if (/\b(shelf|desk|tabletop|bookshelf)\b/i.test(text) &&
        !/\d\s*(cm|mm|inch|in\b|เซนติเมตร|ซม|นิ้ว|")/i.test($('Facts').value + ' ' +
          factSheet.filter(r => r.status === 'confirmed').map(r => r.value).join(' '))) {
      warnings.push('Check dimensions before promising shelf or desk use.');
    }
    if (/\b(handmade|hand[ -]?carved|vintage|blessed)\b/i.test(text)) {
      warnings.push('Verify craft, age or blessing claims with the seller.');
    }
    if (/\bsolid\b/i.test(text)) warnings.push('Confirm solid construction with the seller.');
    if (!photos.length && /\b(?:photos?|photographs?|pictured|as shown)\b/i.test(text)) {
      warnings.push('Check photo references. This draft has no linked photos.');
    }
    if ($('Contents').value === 'unsure') warnings.push('Confirm what ships.');
    $('Warning').hidden = !warnings.length;
    $('Warning').textContent = warnings.join(' ');
    $('TitleCount').classList.toggle('ls-invalid', long);
    $('Title').setAttribute('aria-invalid', String(long));
    $('Tags').setAttribute('aria-invalid', String(issues.length > 0));
    const invalid = {title: long, tags: issues.length > 0};
    workspace.querySelectorAll('[data-copy]').forEach(b => {
      b.disabled = invalid[b.dataset.copy] || !copy[b.dataset.copy].length;
    });
    $('All').disabled = long || issues.length > 0 || fields.some(name => !copy[name].length);
    preview();
    return !long && !issues.length;
  }

  function pictures() {
    const selected = photos.map((p, i) =>
      '<button data-photo="' + i + '" aria-label="Show reference ' + (i+1) + ' first"><img src="/api/outputs/' +
      encodeURIComponent(p) + '" alt="Product reference ' + (i+1) + '"></button>');
    $('Pictures').innerHTML = !photos.length ? '' :
      '<img class="ls-main-photo" src="/api/outputs/' + encodeURIComponent(photos[0]) + '" alt="Product reference">' +
      '<div class="ls-row"><span>Reference 1 of ' + photos.length + '</span><button class="text-btn" data-remove>Remove photo</button></div>' +
      (selected.length > 1 ? '<div class="ls-strip">' + selected.join('') + '</div>' : '');
    $('PhotoOption').hidden = !photos.length;
    $('AddSelection').hidden = ![...state.selectedIds].some(p => !photos.includes(p));
    if (missing) $('Pictures').prepend('A previously linked photo was deleted.');
  }

  function addPhotos(ids) {
    const all = [...new Set([...photos, ...ids])];
    if (all.length > 20) throw new Error('Choose up to 20 photos.');
    sellerPrompts = [];
    photos = all;
    if (evidence.ideas?.length) stale = evidence.needs_review = true;
    acceptedReview = null;
    $('Audit').hidden = true;
    $('UsePhotos').checked = false;
    pictures();
    change();
  }

  async function checkProviders() {
    if ($('CheckProviders').disabled) return;
    $('CheckProviders').disabled = true;
    $('CheckStatus').textContent = 'Checking accounts…';
    $('ErankState').textContent = $('ScrapierState').textContent = 'Checking…';
    try {
      await refresh();
      const {mode, erank, scrapier} = await api('/connections', {});
      const q = erank.quota;
      const details = [mode, erank.status];
      if (q?.plan) details.push(q.plan + ' plan');
      if (q?.unlimited) details.push('Unlimited');
      else if (q?.remaining != null) details.push(q.remaining + (q.limit != null ? ' of ' + q.limit : '') + ' daily searches left');
      if (q?.resets_at) details.push('Resets ' + new Date(q.resets_at).toLocaleString());
      $('ErankState').textContent = details.join(' · ');
      $('ScrapierState').textContent = scrapier.status + (scrapier.credits == null ? '' : ' · ' + scrapier.credits + ' credits');
      const low = scrapier.credits != null && scrapier.credits < 10;
      $('Autocomplete').disabled = low;
      if (low) {
        $('Autocomplete').checked = false;
        $('PrefixOption').hidden = true;
      }
      $('AutocompleteNote').textContent = low ? 'Insufficient credits' : '10 credits';
      $('CheckStatus').textContent = 'Checked ' + new Date().toLocaleTimeString();
    } catch (err) {
      $('ErankState').textContent = $('ScrapierState').textContent = 'Status unknown';
      $('CheckStatus').textContent = err.message;
    } finally { $('CheckProviders').disabled = false; }
  }
  $('Connections').onclick = $('Manage').onclick = () => {
    $('Providers').showModal();
    checkProviders();
  };
  $('ProvidersDone').onclick = () => $('Providers').close();
  $('CheckProviders').onclick = checkProviders;

  async function refresh() {
    catalog = await api('');
    await refreshEtsy();
    options($('Draft'), [['New listing', ''], ...catalog.drafts.map(d =>
      [[d.name, d.source, d.alternative_count ? d.alternative_count + ' alternatives' : '',
        'v' + d.revision].filter(Boolean).join(' · '), d.id])]);
    $('Draft').value = id || '';
    $('Connect').hidden = !catalog.connect;
    $('SignIn').textContent = catalog.erank ? 'Reconnect eRank' : 'Connect eRank';
    $('Connection').textContent = catalog.chatgpt ?
      (catalog.erank ? 'eRank via ChatGPT on this computer. Research uses your eRank quota.' :
        'Codex is missing. Open Studio on the computer with the signed-in ChatGPT eRank connector.') : catalog.erank ?
      'eRank configured. One search uses related terms, one batch, ranked results and up to five listing details.' :
      'eRank is not connected. Import a dossier or draft from seller facts with Gemini.';
    $('AutocompleteOption').hidden = !catalog.scrapier;
    $('Editorial').textContent = catalog.erank ? 'Final editorial review · ตรวจทาน' : 'Create or review from confirmed facts · สร้างหรือตรวจทานจากข้อมูลที่ยืนยันแล้ว';
    $('Research').hidden = !catalog.erank;
    $('Cost').hidden = !catalog.erank;
    $('Write').className = catalog.erank ? 'ghost-btn' : 'primary-btn full';
  }

  function review() {
    $('SectionSources').hidden = !descriptionSections.length;
    $('SectionSources').querySelector('div').innerHTML = descriptionSections.map(part =>
      '<p><strong>' + escapeHtml(part.section) + '</strong> · ' +
      escapeHtml(part.sources.join(' · ')) + '</p>').join('');
    $('Audit').hidden = !acceptedReview;
    if (acceptedReview) {
      const sources = acceptedReview.title_sources || [];
      $('Audit').querySelector('summary').textContent = sources.length ? 'Editorial review · previous listing' : 'Final review · initial draft';
      $('Audit').querySelector('p').textContent = acceptedReview.summary +
        (sources.length ? ' Title sources · ' + sources.join(' · ') : '');
      $('Audit').querySelector('div').textContent = formatCopy(acceptedReview.before);
    }
    $('Review').hidden = !questions.length;
    $('Review').querySelector('ul').innerHTML = questions.map(q => '<li>' + escapeHtml(q) + '</li>').join('');
    $('Review').querySelector('summary').textContent = 'Before publishing · ' + questions.length;
    $('Source').textContent = (evidence.keywords.length ? 'Uses saved evidence. ' : '') +
      'Writing uses the Gemini API. Only include photos you want to send.';
    $('Write').textContent = evidence.keywords.length ? 'Draft with saved research' : 'Draft from facts';
    $('Meta').textContent = 'Etsy US · English  /  ' + evidence.source +
      (evidence.date ? ' · ' + evidence.date : '') + (stale ? ' · Check research against edited facts' : '');
  }

  let etsy = {};
  async function sellerRequest(path, data) {
    const res = await fetch('/api/etsy/' + path, data ? {
      method:'POST', headers:{'Content-Type':'application/json'},body:JSON.stringify(data)
    } : {cache:'no-store'});
    const result = await res.json();
    if (!res.ok) throw new Error(typeof result.detail === 'string' ? result.detail : 'Check Etsy access.');
    return result;
  }
  async function refreshEtsy() {
    try { etsy = await sellerRequest('status'); } catch { etsy = {}; }
    $('EtsyState').textContent = etsy.connected ?
      etsy.name+' · '+etsy.shop+(etsy.writable ? ' · Private drafts only' : ' · Read only') :
      etsy.configured ? 'Owner sign-in required' : 'Disconnected · Studio drafts, rehearsal and manual export only.';
    $('EtsyConnect').hidden = !etsy.configured || etsy.connected;
    $('EtsyDisconnect').hidden = $('Profiles').hidden = !etsy.connected;
    if (initialized) preview();
  }
  $('EtsyDisconnect').onclick = async () => {
    try { await sellerRequest('disconnect',{}); await refreshEtsy(); }
    catch (err) { $('EtsyState').textContent = err.message; }
  };
  $('Profiles').onclick = () => run('Loading shop settings…', async () => {
    const data = await sellerRequest('profiles',{});
    for (const field of ['category','shipping','processing','returns','maker','made']) {
      const input = offerInputs.find(e => e.name === field);
      const list = input.list || document.createElement('datalist');
      list.id = 'etsy-' + field;
      const values = field === 'maker' ? ['i_did','collective'] : field === 'made' ?
        ['2020_2026','made_to_order'] : Object.entries(data[field]).map(([k,v]) => k+' · '+v);
      list.replaceChildren(...values.map(v => new Option(v,v)));
      input.after(list);
      input.setAttribute('list',list.id);
    }
    $('ProfilesInfo').hidden = false;
    $('ProfilesInfo').textContent = 'Select exact suggestions for '+etsy.name+' · '+data.currency+' · '+data.languages.join(', ')+'. SKU stays in Studio. Complete additional attributes in Etsy.';
  });
  $('SendDraft').onclick = () => run('Checking private draft…', async () => {
    if (simulation || archived || !etsy.writable || !$('Reviewed').checked) throw new Error('Review a genuine product first.');
    if (dirty || !id) await save();
    const path = id + '/';
    const existing = await sellerRequest(path+'receipt',{});
    if (existing.status) {
      $('Receipt').textContent = 'Previous attempt · '+existing.status+' · v'+existing.revision+' · '+(existing.remote_id || 'Check the shop');
      return;
    }
    if (!confirm('Create one private draft in '+etsy.name+' ('+etsy.shop+') from v'+revision+'? SKU stays in Studio. Nothing will be published.')) return;
    try {
      const result = await sellerRequest(path+'draft',{revision, confirm_shop:etsy.shop, confirm_draft:true});
      $('Receipt').textContent = 'Private draft verified · Etsy ID '+result.remote_id+' · v'+result.revision;
    } catch (err) {
      const state = await sellerRequest(path+'receipt',{}).catch(() => null);
      $('Receipt').textContent = state?.status ? 'Check Etsy · '+state.status+' · '+(state.remote_id || 'Unknown ID') : '';
      throw err;
    }
  });

  // Keep buyer ordering separate from the assistant's analysis references.
  let buyer = [], selected = 0, undo = null, archived = false, simulation = false, fixture = false;
  let gallery = [], stage = 'facts', drag = null;
  const offerInputs = [...$('Offer').querySelectorAll('[name]')];
  const offerValues = () => Object.fromEntries(offerInputs.map(el => [el.name, el.value.trim()]));
  function setOffer(data = {}) {
    for (const el of offerInputs) el.value = data[el.name] || (el.name === 'currency' ? 'USD' : '');
    $('Reviewed').checked = !!data.reviewed;
  }
  function loadBuilder(draft) {
    buyer = draft.buyer_photos || [];
    fixture = draft.sku === 'TEST-ELEPHANT' && !draft.simulation;
    simulation = !!draft.simulation || fixture;
    archived = !!draft.archived;
    selected = 0;
    undo = null;
    setOffer(draft.offer);
    $('Receipt').textContent = '';
    showStage(stage);
  }
  function locationForDraft() {
    const base = stage === 'photos' ? '#products' : '#listing';
    history.replaceState(null, '', base + '/' + stage + (id ? '/' + id : ''));
  }
  function showStage(next) {
    stage = next;
    $('Grid').dataset.stage = stage;
    workspace.scrollTop = 0;
    if (!$('Evidence').hidden) toggle(false);
    for (const el of $('Steps').children) el.setAttribute('aria-current', el.dataset.step === stage ? 'step' : 'false');
    if (state.viewMode === 'listing') {
      document.getElementById('modeBtnProducts').classList.toggle('active', stage === 'photos');
      document.getElementById('modeBtnListing').classList.toggle('active', stage !== 'photos');
      locationForDraft();
    }
    $('Heading').textContent = stage === 'copy' ? 'Listing Builder' : 'Listing copy';
    if (stage === 'photos') drawCatalog();
    $('Demo').hidden = archived;
    if (stage === 'facts' && !$('Name').value) $('Intake').open = true;
    drawBuyer();
    preview();
  }
  workspace.querySelectorAll('[data-step]').forEach(el => el.onclick = () => {
    if (!busy) showStage(el.dataset.step);
  });
  function thumb(file, alt = '') {
    return file ? '<img loading="lazy" alt="' + escapeHtml(alt) + '" src="/api/outputs/' + encodeURIComponent(file) + '">' :
      '<span>Photo unavailable</span>';
  }
  function drawCatalog() {
    const q = key($('Find').value);
    const rows = catalog.drafts.filter(d => !!d.archived === $('Archived').checked && key(d.name + ' ' + d.sku).includes(q));
    $('Products').innerHTML = rows.map(d => `<button data-product="${d.id}" aria-pressed="${id === d.id}">
      ${d.cover ? thumb(d.cover) : '<span>—</span>'}<div>${escapeHtml(d.name)}<small>${escapeHtml(d.sku || 'No SKU')} · v${d.revision}</small>
      <small>${d.archived ? 'Archived' : d.simulation || d.sku === 'TEST-ELEPHANT' ? 'Simulation' : 'Studio draft'}</small></div></button>`).join('') || '<p>No matching products.</p>';
  }
  $('Find').oninput = $('Archived').onchange = drawCatalog;
  $('Products').onclick = e => {
    const row = e.target.closest('[data-product]');
    if (row && canReplace()) run('Opening…', async () => fill(await api('/' + row.dataset.product), row.dataset.product));
  };
  $('Create').onclick = () => { if (canReplace()) { fill(); showStage('facts'); $('Name').focus(); } };
  $('Archive').onclick = () => run('Saving…', async () => {
    archived = !archived;
    try { await save(); } catch (err) { archived = !archived; throw err; }
    $('Archived').checked = archived;
    drawCatalog();
  });
  function drawBuyer() {
    $('ProductTitle').textContent = $('Name').value || 'New product';
    $('OfferProduct').textContent = [$('Name').value, $('Sku').value, simulation ? 'Simulation' : 'Studio draft'].filter(Boolean).join(' · ');
    $('ProductInfo').textContent = [$('Sku').value, simulation ? 'Simulation · Saves separately from the reference' : 'Studio draft'].filter(Boolean).join(' · ');
    $('Archive').hidden = !id || fixture;
    $('Archive').textContent = archived ? 'Restore' : 'Archive';
    const slot = buyer[selected];
    $('Slots').textContent = buyer.length + ' / 20';
    $('Hero').innerHTML = slot ? thumb(slot.image_id, slot.alt) : '<p>Choose the photos buyers will see.</p>';
    $('Alt').value = slot?.alt || '';
    $('Alt').disabled = !slot;
    $('AltCount').textContent = count($('Alt').value) + ' / 500';
    $('Attest').hidden = slot?.operation !== 'upload';
    $('Original').checked = !!slot?.original;
    $('Undo').disabled = !undo;
    $('Order').innerHTML = buyer.map((p,i) => `<div draggable="true" data-pos="${i}" class="${i === selected ? 'current' : ''}">
      <button data-action="select">${thumb(p.image_id)}<div>${i+1} · ${i ? 'Photo' : 'Cover'}<small>${escapeHtml(p.review_status || 'Missing')}</small></div></button>
      <button data-action="cover" ${i ? '' : 'hidden'}>Make cover</button>
      <button aria-label="Move up" data-action="up" ${i ? '' : 'disabled'}>↑</button>
      <button aria-label="Move down" data-action="down" ${i+1 < buyer.length ? '' : 'disabled'}>↓</button>
      <button aria-label="Remove" data-action="remove">×</button></div>`).join('');
  }
  function movePhoto(i, to) {
    if (!buyer[i]) return;
    undo = {buyer: buyer.slice(), selected};
    const [slot] = buyer.splice(i,1);
    if (to >= 0) buyer.splice(to,0,slot);
    selected = Math.max(0,to);
    change();
    drawBuyer();
  }
  $('Undo').onclick = () => {
    ({buyer, selected} = undo);
    undo = null;
    change();
    drawBuyer();
  };
  $('Order').onclick = e => {
    const button = e.target.closest('[data-action]');
    if (!button) return;
    const i = Number(button.closest('[data-pos]').dataset.pos);
    const action = button.dataset.action;
    if (action === 'select') { selected = i; drawBuyer(); }
    else movePhoto(i, {cover:0, up:i-1, down:i+1, remove:-1}[action]);
  };
  $('Order').ondragstart = e => { drag = Number(e.target.closest('[data-pos]').dataset.pos); };
  $('Order').ondragover = e => e.preventDefault();
  $('Order').ondragend = () => { drag = null; };
  $('Order').ondrop = e => {
    e.preventDefault();
    const row = e.target.closest('[data-pos]');
    if (row && drag !== null) movePhoto(drag, Number(row.dataset.pos));
    drag = null;
  };
  $('Alt').oninput = () => {
    buyer[selected].alt = $('Alt').value;
    $('AltCount').textContent = count($('Alt').value) + ' / 500';
    change();
  };
  $('Original').onchange = () => { buyer[selected].original = $('Original').checked; change(); };
  function drawChoices() {
    const q = key($('Filter').value);
    $('Choices').innerHTML = gallery.map((p,i) => {
      if (($('Approved').checked && !p.approved) || !key(p.image_id+' '+p.product_id).includes(q)) return '';
      const rank = buyer.findIndex(b => b.image_id === p.image_id);
      return `<button data-index="${i}" aria-pressed="${rank >= 0}">${thumb(p.image_id)}
        <b>${rank >= 0 ? '✓ '+(rank+1)+' · ' : ''}${escapeHtml(p.image_id)}</b>
        <small>${escapeHtml(p.operation)} · v${p.version_number} · ${p.rating}/3 · ${escapeHtml(p.review_status)}</small></button>`;
    }).join('') || '<p>No matches. Clear the filter or add photos under Product facts.</p>';
  }
  $('Filter').oninput = $('Approved').onchange = drawChoices;
  $('BuyerUpload').onclick = () => $('BuyerFile').click();
  $('BuyerFile').onchange = () => run('Uploading…', async () => {
    const files = [...$('BuyerFile').files];
    $('BuyerFile').value = '';
    if (buyer.length + files.length > 20) throw new Error('Choose up to 20 photos.');
    for (const file of files) {
      const fd = new FormData();
      fd.append('file', file);
      fd.append('product_id', $('Sku').value);
      const res = await fetch('/api/upload', {method:'POST', body:fd});
      if (!res.ok) throw new Error('Could not upload ' + file.name);
      const p = await res.json();
      undo = {buyer:buyer.slice(),selected};
      selected = buyer.length;
      buyer.push({image_id:p.image_id, operation:p.operation, review_status:p.review_status, alt:''});
      change();
      drawBuyer();
    }
    await refreshDatabaseLists();
  });
  $('Pick').onclick = () => run('Opening gallery…', async () => {
    const res = await fetch('/api/images');
    if (!res.ok) throw new Error('Could not open the gallery.');
    gallery = (await res.json()).images;
    $('Filter').value = $('Sku').value;
    $('Approved').checked = gallery.some(p => p.approved && p.product_id === $('Sku').value);
    drawChoices();
    $('Chooser').showModal();
  });
  $('Choices').onclick = e => {
    const button = e.target.closest('button');
    if (!button) return;
    const p = gallery[button.dataset.index];
    const idx = buyer.findIndex(b => b.image_id === p.image_id);
    if (idx >= 0) movePhoto(idx,-1);
    else {
      if (buyer.length >= 20) return alert('Choose up to 20 photos.');
      if (p.review_status === 'rejected') return alert('This photo was rejected by the team.');
      undo = {buyer: buyer.slice(), selected};
      buyer.push({image_id:p.image_id, alt:'', operation:p.operation, review_status:p.review_status});
      change();
    }
    drawChoices();
  };
  $('Done').onclick = () => $('Chooser').close();
  $('Chooser').onclose = drawBuyer;

  function preview() {
    if (!['copy','offer','review'].includes(stage)) return;
    const copy = readCopy(), offer = offerValues(), metrics = keywordMap();
    $('BuyerTitle').textContent = copy.title || 'Add a title';
    $('BuyerDesc').textContent = copy.description;
    $('BuyerPrice').textContent = offer.price ? offer.currency + ' ' + offer.price : 'Price pending';
    $('PreviewImage').innerHTML = buyer.length ? thumb(buyer[0].image_id,buyer[0].alt) : '<p>Select a cover in Products & photos.</p>';
    $('Thumbs').innerHTML = buyer.map((p,i) => `<button data-slot="${i}" aria-label="Preview photo ${i+1}">${thumb(p.image_id)}</button>`).join('');
    const checked = copy.tags.filter(t => metrics.get(key(t))?.checked_on).length;
    $('Measured').textContent = checked + '/' + copy.tags.length + ' tags with saved checks' + (stale ? ' · Refresh research' : '');
    $('SendDraft').hidden = !etsy.writable || simulation || archived;
    $('Destination').textContent = simulation ? 'Simulation only · Pending approvals are allowed for rehearsal. Nothing will be sent.' :
      etsy.connected ? etsy.name+' · '+etsy.shop+(etsy.writable ? ' · Private drafts only. SKU stays in Studio.' : ' · Read only') :
      'Etsy disconnected. Nothing will be sent or published.';
    $('Terms').innerHTML = Object.entries({SKU:$('Sku').value,...offer}).map(([k,v]) =>
      '<dt>'+escapeHtml(k)+'</dt><dd>'+escapeHtml(v || 'Missing')+'</dd>').join('');
    const missingFields = Object.keys(offer).filter(k => !offer[k]);
    if (!copy.title || !copy.description) missingFields.push('listing copy');
    if (!$('Sku').value.trim()) missingFields.push('SKU');
    if (!buyer.length) missingFields.push('photos');
    $('MissingOffer').textContent = missingFields.length ? 'Missing · ' + missingFields.join(', ') : '';
    $('CheckPhotos').textContent = buyer.length + ' photos · ' + buyer.filter(p => p.review_status === 'approved').length + ' approved · ' +
      (buyer.some(p => p.original) ? 'Original identified' : 'Identify an original under Photos');
  }
  $('Thumbs').onclick = e => {
    const btn = e.target.closest('button');
    if (btn) {
      const p = buyer[btn.dataset.slot];
      $('PreviewImage').innerHTML = thumb(p.image_id,p.alt);
    }
  };
  $('Mobile').onclick = () => {
    $('Mobile').textContent = $('Frame').classList.toggle('mobile') ? 'Desktop' : 'Mobile';
  };
  $('Offer').oninput = () => { change(); preview(); };
  $('Demo').onclick = () => {
    if (!confirm('Replace the offer with sample values and save as a separate simulation?')) return;
    if (!fixture) { id = ''; revision = 0; $('Draft').value = ''; $('Version').hidden = true; }
    simulation = true;
    setOffer({price:'48.00',currency:'USD',quantity:'1',category:'Figurines',shipping:'Thailand · sample',
      processing:'1–3 business days',returns:'Sample · 30 days',maker:'Shop member (sample)',made:'2026 (sample)',renewal:'Manual'});
    change();
    drawBuyer();
    preview();
  };
  $('Reviewed').onchange = () => { dirty = true; $('Receipt').textContent = ''; status(); };
  $('Pack').onclick = () => run('Preparing ZIP…', async () => {
    if (dirty || !id) await save();
    const res = await fetch('/api/listings/'+id+'/pack?revision='+revision);
    if (!res.ok) throw new Error((await res.json()).detail);
    const link = document.createElement('a');
    link.href = URL.createObjectURL(await res.blob());
    link.download = res.headers.get('Content-Disposition').split('"')[1];
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 30000);
  });
  $('Rehearse').onclick = () => run('Checking draft…', async () => {
    if (dirty || !id) await save();
    const result = await api('/'+id+'/rehearse?revision='+revision,{});
    $('Receipt').textContent = result.status + ' · v' + revision + ' · ' + result.photos + ' photos · ' + result.tags + ' tags. No Etsy draft was created.';
  });


  function fill(draft = {}, draftId = '', head = 0) {
    id = draftId;
    revision = head || draft.revision || 0;
    dirty = (!id && !!draft.name) || (!!head && head !== draft.revision);
    initialized = true;
    photos = draft.photo_ids || [];
    missing = draft.missing || 0;
    evidence = draft.evidence || emptyEvidence();
    acceptedReview = draft.accepted_review || null;
    descriptionSections = draft.description_sections || [];
    $('Pipeline').value = acceptedReview?.pipeline || 'hydrogen';
    stale = !!evidence.needs_review;
    active = evidence.keywords[0]?.phrase || '';
    questions = draft.questions || [];
    reasons = draft.reasons || {};
    $('Draft').value = id;
    $('Version').hidden = revision < 2;
    options($('Version'), Array.from({length: revision}, (_, i) => ['Version ' + (revision-i), revision-i]));
    $('Version').value = draft.revision || revision;
    $('Name').value = draft.name || '';
    $('NameHeading').textContent = draft.name || 'Your product';
    $('Facts').value = draft.facts || '';
    sellerPrompts = draft.seller_prompts || [];
    factSheet = draft.fact_sheet || [];
    sheetCount();
    $('Contents').value = draft.contents || 'item';
    $('Sku').value = draft.sku || '';
    $('Seed').value = draft.evidence?.source === 'eRank' ? active : '';
    $('Links').value = '';
    $('Prefix').value = evidence.autocomplete_seed || '';
    $('PrefixOption').hidden = true;
    $('UsePhotos').checked = $('Autocomplete').checked = false;
    $('Title').value = draft.fields?.title || '';
    $('Description').value = draft.fields?.description || '';
    $('Tags').value = (draft.fields?.tags || []).join(', ');
    editingTags = !$('Tags').value;
    $('Intake').open = !draft.fields?.title;
    $('Audit').open = $('Review').open = $('Offers').open = false;
    $('SearchOptions').open = catalog.connect && !catalog.erank;
    error();
    pictures();
    review();
    toggle(false);
    loadBuilder(draft);
    status();
    workspace.scrollTop = 0;
  }

  async function open(fromGallery = false, next = 'facts', draftId = '') {
    if (busy || (fromGallery && !canReplace())) return;
    setViewMode('listing');
    await run('Opening…', async () => {
      await refresh();
      if (fromGallery) {
        const ids = [...state.selectedIds];
        if (ids.length > 20) throw new Error('Choose up to 20 gallery photos.');
        const skus = new Set(state.galleryItems.filter(i => ids.includes(i.image_id)).map(i => i.product_id).filter(Boolean));
        if (skus.size > 1 && !confirm('These photos have different SKUs. Use them together?')) return;
        fill({sku: skus.size === 1 ? [...skus][0] : '', photo_ids: ids});
        change();
      } else if (!initialized) {
        const latest = catalog.drafts.find(d => d.id === draftId) || catalog.drafts.find(d => !d.archived);
        if (latest) fill(await api('/' + latest.id), latest.id);
        else fill();
      } else pictures();
      showStage(next);
    });
  }

  function pattern(phrase) {
    const safe = phrase.replace(/[.*+?^$()|[\]\\]/g, '\\$&');
    return new RegExp('(?<![\\p{L}\\p{N}])' + safe + '(?![\\p{L}\\p{N}])', 'giu');
  }

  function marked(text, phrase) {
    if (!phrase) return escapeHtml(text);
    let start = 0, html = '';
    for (const match of text.matchAll(pattern(phrase))) {
      html += escapeHtml(text.slice(start, match.index)) + '<mark>' + escapeHtml(match[0]) + '</mark>';
      start = match.index + match[0].length;
    }
    return html + escapeHtml(text.slice(start));
  }

  function placements(term, copy) {
    const hits = [];
    if (pattern(term).test(copy.title)) hits.push('Title');
    if (pattern(term).test(copy.description)) hits.push('Description');
    copy.tags.forEach((tag, i) => { if (key(tag) === key(term)) hits.push('Tag ' + (i+1)); });
    return hits.join(', ');
  }

  function render() {
    const copy = readCopy();
    validate();
    const inspecting = !$('Evidence').hidden;
    const edit = !inspecting && (editingTags || !copy.tags.length);
    if (!active || (!keywordMap().has(key(active)) &&
        !copy.tags.some(t => key(t) === key(active)))) active = evidence.keywords[0]?.phrase || copy.tags[0] || '';
    $('Tags').hidden = !edit;
    $('Chips').hidden = edit;
    $('EditTags').textContent = edit ? 'Done' : 'Edit tags';
    $('Chips').innerHTML = copy.tags.map((tag, i) =>
      '<button data-tag="' + i + '" class="' + (inspecting && key(tag) === key(active) ? 'selected' : '') +
      '" title="View evidence · ' + count(tag) + '/20">' + escapeHtml(tag) + '</button>').join('');
    for (const name of ['Title','Description']) {
      const box = $(name + 'Highlight');
      box.hidden = !inspecting;
      $(name).hidden = inspecting;
      if (inspecting) box.innerHTML = marked($(name).value, active) || 'No text yet';
    }
    if (!inspecting) return;
    const metrics = keywordMap();
    const terms = [...metrics.values()];
    $('Selected').hidden = !copy.tags.length;
    $('SelectedRows').innerHTML = '<table><thead><tr><th>Tag</th><th>Checked</th><th>Searches</th><th>Clicks</th></tr></thead><tbody>' +
      copy.tags.map(tag => {
        const r = metrics.get(key(tag));
        const cells = r?.checked_on ? [tag, r.checked_on, r.searches, r.clicks] :
          [tag, r?.reason || 'Unchecked', '—', '—'];
        return '<tr>' + cells.map(value => '<td>' + escapeHtml(value || 'Unknown') + '</td>').join('') + '</tr>';
      }).join('') + '</tbody></table>';
    for (const tag of copy.tags) {
      if (!terms.some(row => key(row.phrase) === key(tag))) terms.push({phrase: tag, source: 'Draft tag'});
    }
    const selected = terms.find(k => key(k.phrase) === key(active)) || terms[0];
    const discovery = $('Discovery');
    const opened = discovery.querySelector('details')?.open;
    discovery.innerHTML = evidence.ideas?.length ? '<details><summary>Search ideas · ' +
      evidence.ideas.length + ' from photos and facts</summary><ul>' + evidence.ideas.map(idea =>
      '<li><strong>' + escapeHtml(idea.phrase) + '</strong> · ' +
      (idea.photo ? 'Photo ' + Number(idea.photo) : 'Seller facts') + '<p>' +
      escapeHtml(idea.detail) + '</p></li>').join('') + '</ul></details>' : '';
    if (opened && discovery.firstChild) discovery.firstChild.open = true;
    const intentsOpen = [...$('Intents').querySelectorAll('details')].map(d => d.open);
    $('Intents').innerHTML = opportunityTable(acceptedReview?.choices, copy.tags) +
      adaptiveTable(copy.tags) + historyTable(copy.tags) + portfolioTable(acceptedReview?.portfolio, !!acceptedReview?.title_sources?.length) +
      intentTable(acceptedReview?.choices, copy.tags, acceptedReview?.photo_count);
    $('Intents').querySelectorAll('details').forEach((d,i) => d.open = !!intentsOpen[i]);
    const alternativesOpen = $('Alternatives').querySelector('details')?.open;
    $('Alternatives').innerHTML = alternativeTable(copy.tags);
    if (alternativesOpen && $('Alternatives').firstChild) $('Alternatives').firstChild.open = true;
    $('EvidenceSource').textContent = evidence.source + ' · ' + evidence.keywords.length +
      ' keywords · ' + evidence.offers.length + ' offers. ' +
      (evidence.tag_checks?.length ? 'Follow-up lookups · ' + evidence.tag_checks.length + '. ' : '') +
      (evidence.autocomplete_seed && !evidence.warnings.some(w => w.includes('Only eRank data was used')) ?
        'Scrapier · “' + evidence.autocomplete_seed + '” · ' + evidence.suggestions.length + ' suggestions. ' : '') +
      evidence.warnings.join(' ');
    $('Rows').innerHTML = terms.length ? '<table><thead><tr><th>Keyword</th><th>Monthly searches</th><th>Used in</th></tr></thead><tbody>' +
      terms.map((row,i) => '<tr class="' + (row === selected ? 'selected' : '') + '"><td><button data-term="' + i + '">' +
        escapeHtml(row.phrase) + '</button></td><td>' + escapeHtml(row.searches || 'Unchecked') +
        '</td><td>' + escapeHtml(placements(row.phrase, copy) || '—') + '</td></tr>').join('') +
      '</tbody></table>' : 'No keyword measurements yet. Import a dossier or run research in Product details.';
    $('Why').hidden = !selected;
    if (selected) {
      const esc = escapeHtml;
      const note = Object.entries(reasons).find(([phrase]) => key(phrase) === key(selected.phrase))?.[1];
      $('Why').innerHTML = '<strong>' + esc(selected.phrase) + '</strong><p>' + esc(selected.source) +
        (selected.checked_on ? ' · ' + esc(selected.checked_on) : '') + '</p>' +
        '<p>Competition ' + esc(selected.competition || 'Unknown') + ' · Clicks ' + esc(selected.clicks || 'Unknown') +
        ' · CTR ' + esc(selected.ctr || 'Unknown') + '</p><p>' +
        esc([selected.reason, selected.intent, note].filter(Boolean).join(' ') || 'No rationale recorded.') + '</p>';
    }
    $('Offers').hidden = !evidence.offers.length;
    const clusters = (evidence.ideas || []).filter(i => i.cluster);
    const clusterInfo = clusters.length ? '<p><strong>Search clusters</strong></p>' +
      [...new Set(clusters.map(i => i.cluster))].map(group =>
        '<p>' + escapeHtml(group) + ' · ' + escapeHtml(clusters.filter(i => i.cluster === group)
          .map(i => i.phrase).join(', ')) + '</p>').join('') : '';
    const recurring = Object.entries(evidence.shop_counts || {}).filter(([,n]) => n >= 2)
      .sort((a,b) => b[1]-a[1]).map(([term,n]) => escapeHtml(term) + ' (' + n + ')');
    $('Offers').querySelector('div').innerHTML = clusterInfo +
      (recurring.length ? '<p><strong>Tags shared by matching shops</strong> · ' + recurring.join(', ') + '</p>' : '') +
      evidence.offers.map(item =>
      '<article><a target="_blank" rel="noopener noreferrer" href="https://www.etsy.com/listing/' + Number(item.listing_id) +
      '">' + escapeHtml(item.shop) + '</a> · ' + escapeHtml(item.price) + '<p>' + escapeHtml(item.query) + '</p><p>' +
      escapeHtml(item.title) + '</p>' + (item.exclusion ? '<p>Excluded · ' + escapeHtml(item.exclusion) + '</p>' : '') + '<p>' + escapeHtml(item.tags.join(', ')) + '</p></article>').join('');
  }

  function toggle(show) {
    $('Evidence').hidden = !show;
    $('Toggle').textContent = show ? 'Edit copy' : 'View research';
    $('Toggle').setAttribute('aria-expanded', String(show));
    $('Grid').classList.toggle('inspecting', show);
    if (show) editingTags = false;
    render();
    if (show && matchMedia('(max-width:760px)').matches) $('Evidence').scrollIntoView({block:'start'});
  }

  function progress(label) {
    $('Message').textContent = $('Status').textContent = label;
  }

  async function checkTagBatch(wanted, missing, alternatives) {
    const added = await api('/research', {tags: missing, alternatives});
    const checks = new Map((evidence.tag_checks || []).map(row => [key(row.phrase), row]));
    const updated = new Set();
    const current = keywordMap();
    for (const row of added) {
      const term = key(row.phrase);
      const existing = current.get(term);
      // Refresh an existing measurement without losing its discovery source or intent.
      if (wanted.has(term) && existing && evidence.source === 'eRank') {
        const {searches, clicks, ctr, competition, checked_on, reason} = row;
        Object.assign(existing, {searches, clicks, ctr, competition, checked_on, reason});
      } else {
        checks.set(term, row);
      }
      updated.add(term);
    }
    // Retain all current tags before new alternatives and any remaining cached rows.
    const priority = row => wanted.has(key(row.phrase)) ? 0 : updated.has(key(row.phrase)) ? 1 : 2;
    evidence.tag_checks = [...checks.values()].sort((a,b) => priority(a) - priority(b)).slice(0,20);
    change();
    render();
  }

  $('Measure').onclick = () => run('Checking exact tags with eRank…', async () => {
    const tags = readCopy().tags;
    if (!tags.length || tags.length > 13) return;
    await checkTagBatch(new Set(tags.map(key)), tags, []);
    toggle(true);
    $('Selected').open = true;
    $('Selected').scrollIntoView({block:'nearest'});
    const {missing} = coverage(tags);
    if (missing.length) error('Unchecked tags: ' + missing.join(', '));
    else showToast('Tags checked. Save a revision to keep the new metrics.');
  });

  async function finalReview(product, before, fresh = false) {
    const {missing} = coverage(before.tags, fresh);
    const wanted = new Set(before.tags.map(key));
    const alternatives = coverage(evidence.alternatives || [], fresh).missing
      .filter(term => !wanted.has(key(term))).slice(0, 20 - missing.length);
    if (missing.length || (fresh && alternatives.length)) {
      progress('Checking ' + missing.length + ' tags and ' + alternatives.length + ' alternatives with eRank…');
      await checkTagBatch(wanted, missing, alternatives);
    }
    const unchecked = coverage(before.tags).missing;
    if (unchecked.length) {
      const why = keywordMap().get(key(unchecked[0]))?.reason;
      throw new Error('Final review paused. Unchecked tags: ' + unchecked.join(', ') + '. ' +
        (why || '') + ' Retry with Check tags & review.');
    }
    if ($('Adaptive').checked && evidence.source === 'eRank' && before.tags.length === 13 &&
        evidence.adaptive?.date !== new Date().toISOString().slice(0,10)) {
      progress('Checking search coverage and looking for additional eRank phrases…');
      try {
        const extra = await api('/research', {tags: before.tags, evidence});
        if (extra) {
          evidence.adaptive = extra;
          change();
          render();
        }
      } catch (err) {
        error('Adaptive research unavailable. Continuing with verified tags. ' + err.message);
      }
    }
    progress('Reviewing the listing with Gemini…');
    const result = await api('/generate', {...product, current: before, target: 'review', use_photos: $('UsePhotos').checked});
    pendingReview = {before, pipeline: $('Pipeline').value, summary: result.summary, choices: result.choices,
      photo_count: result.photo_count, portfolio: result.portfolio};
    const added = result.tags.filter(t => !before.tags.some(b => key(t) === key(b)));
    const removed = before.tags.filter(t => !result.tags.some(b => key(t) === key(b)));
    $('Comparison').innerHTML = '<strong>' + escapeHtml(coverage(result.tags).label) + '</strong><p>' +
      escapeHtml(result.summary) + '</p>' +
      (added.length ? '<p>Added · ' + escapeHtml(added.join(', ')) + '</p>' : '') +
      (removed.length ? '<p>Removed · ' + escapeHtml(removed.join(', ')) + '</p>' : '') +
      (!added.length && !removed.length ? '<p>All initial tags retained.</p>' : '') +
      opportunityTable(result.choices, result.tags) + adaptiveTable(result.tags) + historyTable(result.tags) + portfolioTable(result.portfolio) +
      intentTable(result.choices, result.tags, result.photo_count) + alternativeTable(result.tags) +
      '<details><summary>Initial draft</summary><div>' + escapeHtml(formatCopy(before)) + '</div></details>';
    return result;
  }

  $('Editorial').onclick = () => run('Editing copy and checking claims against seller facts…', async () => {
    const measured = !!acceptedReview?.choices?.length && !stale;
    if (!measured && evidence.source === 'eRank') throw new Error('Run Check tags & review first to update the eligible tag list.');
    if (!validate()) throw new Error('Fix title or tag errors before editing.');
    const before = readCopy();
    const result = await api('/generate', {...readProduct(), target:'editorial', current:before,
      accepted_review:measured ? acceptedReview : null, use_photos:false});
    if (!measured) result.summary = 'Seller facts only · Tags have no eRank verification. ' + result.summary;
    proposal = result;
    pendingReview = {...acceptedReview, before, pipeline:$('Pipeline').value,
      title_sources:result.title_sources, summary:result.summary};
    const added = result.tags.filter(t => !before.tags.some(b => key(t) === key(b)));
    const removed = before.tags.filter(t => !result.tags.some(b => key(t) === key(b)));
    $('Comparison').hidden = false;
    $('Comparison').innerHTML = '<p>' + escapeHtml(result.summary) + '</p><p>Added · ' +
      escapeHtml(added.join(', ') || 'None') + '<br>Removed · ' + escapeHtml(removed.join(', ') || 'None') +
      '</p><details><summary>Previous listing</summary><div>' + escapeHtml(formatCopy(before)) +
      '</div></details><details><summary>Seller evidence · no photos</summary>' +
      [result.title_sources, ...result.sections.map(s => s.sources)].map((lines,i) => '<p>' +
        escapeHtml(i ? result.sections[i-1].section : 'Title') + ' · ' + escapeHtml(lines.join(' · ')) +
        '</p>').join('') + '</details>';
    $('ProposalTitle').textContent = 'Final editorial review';
    $('Suggestions').innerHTML = '<label><input type="checkbox" value="editorial" checked> Replace title, tags and description together</label><p>' +
      escapeHtml(formatCopy(result)) + '</p>';
    $('Proposal').showModal();
    $('Proposal').scrollTop = 0;
  });

  $('BuildSections').onclick = () => run('Building sections from confirmed facts…', async () => {
    if (!$('Facts').value.trim() && !factSheet.some(r => r.status === 'confirmed')) {
      $('Intake').open = $('SectionHelp').open = true;
      $('Facts').focus();
      throw new Error('Add the confirmed product and material first. Use one fact per line.');
    }
    const {name, facts, fact_sheet} = readProduct();
    pendingReview = null;
    proposal = await api('/generate', {name, facts, fact_sheet, target: 'modules', current: readCopy()});
    $('ProposalTitle').textContent = 'Review description sections';
    $('Comparison').hidden = false;
    $('Comparison').textContent = 'Check each section against the seller’s facts. Only selected sections will form the new description. Title and tags stay unchanged.';
    $('Suggestions').innerHTML = proposal.sections.map((part, i) =>
      '<label><input type="checkbox" value="' + i + '" /> ' + escapeHtml(part.section) +
      '</label><p>' + escapeHtml(part.text) + '</p><small>Source · ' +
      escapeHtml(part.sources.join(' · ')) + '</small>').join('') +
      (proposal.questions.length ? '<details><summary>Private questions · ' + proposal.questions.length +
        '</summary><ul>' + proposal.questions.map(q => '<li>' + escapeHtml(q) + '</li>').join('') + '</ul></details>' : '');
    $('Proposal').showModal();
    $('Proposal').scrollTop = 0;
  });

  function suggest(target, withSearch = false) {
    run(withSearch ? 'Researching Etsy US…' : 'Preparing listing…', async () => {
      pendingReview = null;
      const product = readProduct();
      const textOnly = ['copy', 'title', 'description'].includes(target);
      if (stale && !withSearch && !textOnly) {
        if (!confirm('Your product details changed. Reuse this research for this product? Cancel to keep your draft.')) return;
        product.evidence.needs_review = stale = false;
        change();
        review();
      }
      if (!validate()) throw new Error('Fix the title or tags before requesting suggestions.');
      if (withSearch) {
        const seed = $('Seed').value.trim() || product.name;
        if (count(seed) > 40 || /[\u0E00-\u0E7F]/.test(seed)) {
          $('SearchOptions').open = true;
          throw new Error('Enter an English search phrase of up to 40 characters in Research settings.');
        }
        const links = $('Links').value.trim().split(/[\s,]+/).filter(Boolean);
        const listing_ids = links.map(s => Number(s.match(/^(?:https?:\/\/(?:www\.)?etsy\.com\/(?:[a-z]{2}\/)?listing\/)?(\d+)(?:[/?#]|$)/i)?.[1]));
        if (listing_ids.some(i => !i) || links.length > 5) throw new Error('Supply up to five Etsy listing URLs or numeric IDs.');
        let ideas = [];
        if ($('UsePhotos').checked && product.photo_ids.length) {
          progress('Finding search phrases from photos and seller facts…');
          const {name, facts, fact_sheet, contents, photo_ids} = product;
          const discovery = await api('/generate', {name, facts, fact_sheet, contents, photo_ids, seed,
            use_photos: true, target: 'discovery'});
          ideas = discovery.ideas;
          progress('Researching ' + ideas.length + ' product phrases and related keywords…');
        }
        const reuse = $('Cumulative').checked && !stale && evidence.source === 'eRank';
        const history = reuse ? {previous:evidence, previous_tags:readCopy().tags} : {};
        const newData = await api('/research', {...history, seed, ideas, listing_ids, autocomplete: $('Autocomplete').checked,
          autocomplete_seed: $('Prefix').value.trim()});
        product.evidence = evidence = newData;
        acceptedReview = null;
        stale = false;
        active = evidence.keywords[0]?.phrase || '';
        reasons = {};
        change();
        review();
        render();
      }
      const current = readCopy();
      const names = target === 'copy' ? ['title','description'] :
        target === 'all' || target === 'review' ? fields : [target];
      if (target === 'review') {
        proposal = await finalReview(product, current);
      } else {
        progress('Writing with Gemini…');
        const input = textOnly && stale ? {...product, evidence: emptyEvidence()} : product;
        proposal = await api('/generate', {...input, current, target, use_photos: $('UsePhotos').checked});
        if (withSearch) evidence.alternatives = proposal.alternatives || [];
        if (!fields.some(name => current[name].length)) {
          apply(names, withSearch);
          if (!withSearch) return;
        }
        if (withSearch) {
          const {title, tags, description} = proposal;
          proposal = await finalReview(product, {title, tags, description}, true);
        }
      }
      const result = proposal;
      $('ProposalTitle').textContent = pendingReview ? 'Final listing review' : 'Review suggested changes';
      $('Comparison').hidden = !pendingReview;
      $('Suggestions').innerHTML = names.map(name =>
        '<label><input type="checkbox" value="' + name + '" checked> Replace ' + name + '</label><p>' +
        escapeHtml(name === 'tags' ? result.tags.join(', ') : result[name]) + '</p>').join('');
      $('Proposal').showModal();
      $('Proposal').scrollTop = 0;
    });
  }

  function apply(names, silent = false) {
    if (!names.length) return;
    if (acceptedReview?.title_sources?.length && !proposal.title_sources) acceptedReview.title_sources = [];
    if (names.includes('tags')) acceptedReview = names.length === fields.length ? pendingReview : null;
    if (names.includes('title')) $('Title').value = proposal.title;
    if (names.includes('tags')) $('Tags').value = proposal.tags.join(', ');
    if (names.includes('description')) {
      descriptionSections = proposal.sections || [];
      $('Description').value = proposal.description;
    }
    questions = proposal.questions;
    for (const item of proposal.explanations) reasons[item.phrase] = item.reason;
    const used = readCopy();
    reasons = Object.fromEntries(Object.entries(reasons).filter(([term]) => term && placements(term, used)).slice(-40));
    editingTags = false;
    $('Intake').open = false;
    review();
    toggle(false);
    change();
    if (!silent) showToast('Draft updated. Review the details before publishing.');
  }

  function plainText() {
    return formatCopy(readCopy());
  }

  async function copyToClipboard(text) {
    try { await navigator.clipboard.writeText(text); showToast('Copied to clipboard.'); }
    catch { showToast('Clipboard unavailable. Select the text or download it instead.', true); }
  }

  $('Save').onclick = () => run('Saving…', save);
  async function save() {
    if (!validate()) throw new Error('Fix the title or tags before saving.');
    const product = readProduct();
    if (fixture) product.name = ('Rehearsal · ' + product.name.replace(/^SIMULATION - /i, '')).slice(0,140);
    if (buyer.some(p => !p.image_id)) throw new Error('Remove missing listing photos first.');
    const saved = await api('/' + (fixture ? crypto.randomUUID() : id || crypto.randomUUID()), {
      ...product, revision: fixture ? 0 : revision, buyer_photos:buyer, simulation, archived,
      offer:{...offerValues(),reviewed:$('Reviewed').checked}, fields: readCopy(), questions, reasons, accepted_review: acceptedReview,
      description_sections: descriptionSections,
    }, 'PUT');
    if (fixture) $('NameHeading').textContent = $('Name').value = product.name;
    fixture = false;
    id = saved.id;
    locationForDraft();
    revision = saved.revision;
    dirty = false;
    await refresh();
    $('Version').hidden = revision < 2;
    options($('Version'), Array.from({length: revision}, (_, i) => ['Version ' + (revision-i), revision-i]));
    const current = await api('/' + id + '?revision=' + revision);
    buyer = current.buyer_photos;
    simulation = current.simulation;
    drawBuyer();
    drawCatalog();
    preview();
    showToast('Draft saved · v' + revision);
  }

  $('Draft').onchange = () => {
    const chosen = $('Draft').value;
    if (!canReplace()) { $('Draft').value = id; return; }
    run('Opening…', async () => fill(chosen ? await api('/' + chosen) : {}, chosen));
  };
  $('Version').onchange = () => {
    if (!canReplace()) { $('Version').value = revision; return; }
    run('Opening…', async () => fill(await api('/' + id + '?revision=' + $('Version').value), id, revision));
  };
  $('New').onclick = () => $('Create').click();
  $('Import').onclick = () => $('File').click();
  $('File').onchange = () => {
    const file = $('File').files[0];
    $('File').value = '';
    if (!file || !canReplace()) return;
    run('Reading dossier…', async () => {
      if (file.size > 2e6) throw new Error('Choose a dossier JSON file smaller than 2 MB.');
      const draft = await api('/import', JSON.parse(await file.text()));
      fill(draft);
      showToast('Opened as a new draft. Check the product and add your own photos.');
    });
  };

  $('AddSelection').onclick = () => run('Adding photos…', async () => addPhotos([...state.selectedIds]));
  $('Upload').onclick = () => $('PhotoFile').click();
  $('PhotoFile').onchange = () => {
    const file = $('PhotoFile').files[0];
    $('PhotoFile').value = '';
    if (!file) return;
    run('Adding photo…', async () => {
      if (photos.length >= 20) throw new Error('Remove a photo before adding another.');
      const fd = new FormData();
      fd.append('file', file);
      fd.append('product_id', $('Sku').value);
      const res = await fetch('/api/upload', {method: 'POST', body: fd});
      if (!res.ok) throw new Error('Could not upload this photo.');
      addPhotos([(await res.json()).image_id]);
      await refreshDatabaseLists();
    });
  };
  $('Pictures').onclick = e => {
    const button = e.target.closest('button');
    if (!button) return;
    acceptedReview = null;
    $('Audit').hidden = true;
    $('UsePhotos').checked = false;
    sellerPrompts = [];
    if (button.hasAttribute('data-remove')) photos.shift();
    else photos.unshift(...photos.splice(Number(button.dataset.photo), 1));
    if (evidence.ideas?.length) stale = evidence.needs_review = true;
    review();
    pictures();
    change();
  };

  $('Toggle').onclick = () => toggle($('Evidence').hidden);
  $('Close').onclick = () => { toggle(false); $('Toggle').focus(); };
  $('Rows').onclick = e => {
    if (e.target.matches('[data-term]')) {
      active = e.target.textContent;
      render();
      $('Rows').querySelector('.selected button')?.focus({preventScroll:true});
    }
  };
  $('Chips').onclick = e => {
    if (e.target.matches('[data-tag]')) {
      active = e.target.textContent;
      toggle(true);
      $('Evidence').scrollIntoView({block:'nearest'});
    }
  };
  $('EditTags').onclick = () => {
    editingTags = !editingTags || !readCopy().tags.length;
    toggle(false);
    if (editingTags) $('Tags').focus();
  };
  $('Research').onclick = () => suggest('all', true);
  $('Final').onclick = () => suggest('review');
  $('Write').onclick = () => suggest('all');
  $('Rewrite').onchange = () => {
    const target = $('Rewrite').value;
    $('Rewrite').value = '';
    if (target) suggest(target);
  };
  $('Cancel').onclick = () => $('Proposal').close();
  $('Accept').onclick = () => {
    const selected = [...$('Suggestions').querySelectorAll('input:checked')].map(input => input.value);
    if (proposal.title_sources) {
      if (selected.includes('editorial')) apply(fields);
    } else if (proposal.sections) {
      if (!selected.includes('0')) {
        $('Suggestions').querySelector('input').focus();
        $('Comparison').textContent = 'Check the opening against its source and select it before applying.';
        return;
      }
      proposal.sections = selected.map(i => proposal.sections[i]);
      proposal.description = proposal.sections.map(part =>
        ['Opening','Closing'].includes(part.section) ? part.text : part.section + '\n' + part.text).join('\n\n');
      proposal.explanations = [];
      apply(['description']);
    } else {
      apply(selected);
    }
    $('Proposal').close();
  };
  $('Autocomplete').onchange = () => { $('PrefixOption').hidden = !$('Autocomplete').checked; };
  $('All').onclick = () => copyToClipboard(plainText());
  workspace.querySelectorAll('[data-copy]').forEach(b => {
    const name = b.dataset.copy;
    b.setAttribute('aria-label', 'Copy ' + name);
    b.onclick = () => {
      const value = readCopy()[name];
      copyToClipboard(name === 'tags' ? value.join(', ') : value);
    };
  });
  $('Download').onclick = () => {
    const link = document.createElement('a');
    link.href = URL.createObjectURL(new Blob([plainText()], {type: 'text/plain;charset=utf-8'}));
    link.download = (sanitizeProductIdClient($('Sku').value || $('Name').value) || 'listing') + '.txt';
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 1000);
  };
  for (const name of ['Title', 'Tags', 'Description', 'Name', 'Facts', 'Contents', 'Sku']) {
    $(name).addEventListener('input', () => {
      if (acceptedReview?.title_sources?.length) {
        acceptedReview.title_sources = [];
        review();
      }
      if (['Description','Facts'].includes(name)) {
        descriptionSections = [];
        $('SectionSources').hidden = true;
      }
      if (!['Title', 'Description'].includes(name)) {
        acceptedReview = null;
        $('Audit').hidden = true;
      }
      change();
      error();
      if (['Name', 'Sku', 'Facts', 'Contents'].includes(name)) {
        $('NameHeading').textContent = $('Name').value || 'Your product';
        if (evidence.keywords.length) stale = evidence.needs_review = true;
        review();
      }
      validate();
    });
  }

  document.getElementById('modeBtnProducts').onclick = () => open(false,'photos');
  document.getElementById('modeBtnListing').onclick = () => open();
  document.getElementById('prepareListing').onclick = () => open(true);
  window.addEventListener('focus', () => {
    if ($('Providers').open && !busy) return checkProviders();
    if (state.viewMode === 'listing' && initialized && !busy && etsy.configured) refreshEtsy();
    if (state.viewMode === 'listing' && catalog?.connect && !catalog.erank && !busy) {
      refresh().catch(() => error('Could not refresh the connection.'));
    }
  });
  window.addEventListener('beforeunload', event => {
    if (dirty) { event.preventDefault(); event.returnValue = ''; }
  });
  function renamePhoto(oldId, newId) {
    for (const slot of buyer) if (slot.image_id === oldId) slot.image_id = newId;
    for (const row of factSheet) if (row.image_id === oldId) row.image_id = newId;
    if (photos?.includes(oldId)) photos[photos.indexOf(oldId)] = newId;
  }
  return { open, renamePhoto };
})();
