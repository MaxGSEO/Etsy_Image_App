const podLab = (() => {
'use strict';

const get = id => document.getElementById(id);
const api = '/api/listings/pod';
const values = form => Object.fromEntries(new FormData(form));
const split = (value, separator = ',') => value.split(separator).map(part => part.trim()).filter(Boolean);
let opened = null;
let available = [];
let boardRequest = 0;
let conceptRequest = 0;

function element(tag, text, className) {
  const node = document.createElement(tag);
  node.textContent = text;
  if (className) node.className = className;
  return node;
}

function options(node, entries, current) {
  node.replaceChildren(...entries.map(([value, label]) => new Option(label, value, false, value === current)));
}

function notice(text, failed = false) {
  get('notice').textContent = text;
  get('notice').dataset.error = failed;
  if (failed) get('notice').scrollIntoView({block: 'nearest'});
}

async function request(path, method = 'GET', body = undefined, download = false) {
  const form = body instanceof FormData;
  const response = await fetch(api + path, {
    method,
    headers: body !== undefined && !form ? {'Content-Type': 'application/json'} : undefined,
    body: body === undefined || form ? body : JSON.stringify(body),
  });
  if (!response.ok) {
    const data = await response.json().catch(() => ({}));
    const detail = Array.isArray(data.detail)
      ? data.detail.map(item => item.msg || item).join(' \u00b7 ')
      : data.detail;
    throw new Error(detail || 'The request could not be completed.');
  }
  if (!download) return response.json();
  const url = URL.createObjectURL(await response.blob());
  const link = document.createElement('a');
  link.href = url;
  link.download = 'pod-' + path.split('/')[2] + '-v' + path.split('/')[3] + '.zip';
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function bind(formId, handler) {
  const form = get(formId);
  form.addEventListener('submit', async event => {
    event.preventDefault();
    const buttons = [...form.querySelectorAll('button:not(:disabled)')];
    buttons.forEach(button => button.disabled = true);
    try {
      const message = await handler(values(form), event.submitter);
      if (message) notice(message);
    } catch (error) {
      notice(error.message, true);
    } finally {
      buttons.forEach(button => button.disabled = false);
      if (opened) updateAvailability();
      if (formId === 'podSearch') updateSource();
    }
  });
}

function countText(counts) {
  return counts.unique_products + ' products \u00b7 ' + counts.unique_shops + ' shops \u00b7 '
    + counts.phrase_occurrences + ' phrase occurrences \u00b7 ' + counts.observations + ' observations';
}

function scanCard(scan) {
  const card = element('article', '');
  card.append(element('h3', scan.query),
    element('p', scan.snapshot_id + ' \u00b7 ' + scan.market + ' \u00b7 ' + scan.locale + ' \u00b7 ' + scan.run_state),
    element('p', scan.included_count + ' included of ' + scan.offer_count + ' offers'),
    element('p', 'Limits ' + JSON.stringify(scan.collection_limits) + ' | Remaining '
      + JSON.stringify(scan.remaining_budget), 'meta'));
  for (const offer of scan.offers) {
    const amount = typeof offer.price === 'object' ? offer.price?.amount : offer.price;
    const price = amount == null ? 'Price unavailable' : [amount, offer.currency].filter(Boolean).join(' ');
    card.append(element('p', [offer.remote_id, offer.title, offer.shop, offer.inclusion,
      price, offer.reason].filter(Boolean).join(' \u00b7 '), 'meta'));
  }
  scan.limitations.forEach(text => card.append(element('p', text, 'meta')));
  return card;
}

function observationCard(row) {
  const card = element('article', '');
  card.append(element('h3', row.text || 'Text-free artwork'),
    element('p', [row.theme, row.source.replaceAll('_', ' '), row.strength, row.observed_at,
      row.snapshot_id, 'Etsy ' + row.remote_id, row.shop, row.origin,
      row.included ? 'Included' : 'Outside cohort'].filter(Boolean).join(' \u00b7 '), 'meta'));
  if (row.source === 'artwork_ocr') {
    card.append(element('p', 'OCR review ' + row.review + (row.corrected_text ? ' \u00b7 ' + row.corrected_text : '')));
  }
  const actions = element('div', '', 'actions');
  const labels = row.hidden ? {restore: 'Restore'} : {hide: 'Hide'};
  if (!row.saved && !row.hidden) labels.save = 'Save observation';
  if (row.source === 'artwork_ocr') {
    Object.assign(labels, {confirm: 'Confirm OCR', correct: 'Correct OCR', reject: 'Reject OCR'});
  }
  const correction = document.createElement('input');
  correction.setAttribute('aria-label', 'Corrected artwork wording');
  correction.placeholder = 'Corrected artwork wording';
  correction.maxLength = 200;
  if (row.source === 'artwork_ocr') actions.append(correction);
  for (const [action, label] of Object.entries(labels)) {
    const button = element('button', label);
    button.disabled = action === 'correct';
    if (action === 'correct') {
      correction.addEventListener('input', () => button.disabled = !correction.value.trim());
    }
    button.onclick = async () => {
      button.disabled = true;
      try {
        const path = '/scans/' + encodeURIComponent(row.snapshot_id) + '/observations/' + row.position;
        const corrected_text = action === 'correct' ? correction.value.trim() : null;
        await request(path, 'POST', {action, corrected_text});
        await refreshBoard();
        if (opened) await openVersion(get('versions').value);
        notice('Observation updated.');
      } catch (error) {
        notice(error.message, true);
      } finally {
        button.disabled = false;
      }
    };
    actions.append(button);
  }
  card.append(actions);
  return card;
}

async function refreshBoard() {
  const previous = ++boardRequest;
  const fields = values(get('filters'));
  const board = await request('/library?' + new URLSearchParams(fields));
  if (previous !== boardRequest) return;
  const filters = get('filters');
  for (const [key, possible] of Object.entries(board.filters)) {
    options(filters.elements[key], [['', 'All'], ...possible.map(value => [value, value])], fields[key]);
  }
  const theme = get('ideate').elements.theme;
  options(theme, [['', 'Choose a theme'], ...board.themes.map(item => [item.theme, item.theme])], theme.value);
  get('counts').textContent = countText(board.counts);
  get('scans').replaceChildren(...board.scans.map(scanCard));
  get('themes').replaceChildren(...board.themes.map(item => {
    const card = element('article', '');
    card.append(element('h3', item.theme), element('p', countText(item), 'meta'),
      element('p', item.seasons.join(', '), 'meta'));
    const choose = element('button', 'Develop concepts');
    choose.onclick = () => {
      showPanel('concepts');
      get('ideate').elements.source_opportunity.value = '';
      theme.value = item.theme;
      get('ideate').elements.buyer_group.focus();
    };
    card.append(choose);
    return card;
  }));
  get('phrases').replaceChildren(...board.phrases.map(group =>
    element('p', group.phrase + ' \u00b7 ' + countText(group) + ' \u00b7 ' + group.sources.join(', '))));
  get('observations').replaceChildren(...board.observations.map(observationCard));
}

function conceptPath() {
  if (!opened) throw new Error('Open a concept first.');
  return '/concepts/' + opened.concept_id + '/' + opened.version;
}

function updateAvailability() {
  const latest = available.find(item => item.concept_id === opened.concept_id)?.version === opened.version;
  const checks = get('decide');
  get('revise').querySelector('button').disabled = !latest;
  checks.querySelectorAll('button').forEach(button => {
    button.disabled = !latest || (button.value === 'approved'
      && (opened.decision !== 'saved' || opened.wording_flags.length > 0));
  });
  get('validate-print').querySelector('button').disabled = !latest;
  get('prepare').querySelectorAll('button').forEach(button => {
    button.disabled = !latest || !opened.production_reviewed || opened.validation.status !== 'passed';
  });
}

async function openVersion(value) {
  const previous = ++conceptRequest;
  if (!value) return;
  const concept = await request('/concepts/' + value);
  if (previous !== conceptRequest) return;
  if (opened && (opened.concept_id !== concept.concept_id || opened.version !== concept.version)) {
    for (const id of ['decide', 'validate-print', 'prepare']) get(id).reset();
  }
  opened = concept;
  get('concept-actions').hidden = false;
  get('production-fields').hidden = false;
  const summary = get('concept');
  summary.replaceChildren(element('h3', concept.name),
    element('p', 'Version ' + concept.version + ' \u00b7 ' + concept.decision + ' \u00b7 ' + concept.buyer_group, 'meta'),
    element('p', concept.wording || 'Text-free direction'),
    element('p', concept.art_direction),
    element('p', concept.composition),
    element('p', 'Palette ' + concept.palette.join(' / ')),
    element('p', concept.placement + ' \u00b7 ' + concept.target_blank),
    element('p', concept.source_rationale),
    element('p', 'Sources ' + concept.snapshot_ids.join(', ') + (concept.source_opportunity
      ? ' \u00b7 Opportunity ' + concept.source_opportunity : ''), 'meta'));
  for (const check of concept.checks) summary.append(element('p', check, 'meta'));
  for (const flag of concept.wording_flags) {
    summary.append(element('p', 'Wording match (' + flag.level + ') \u00b7 ' + flag.matched_text
      + ' \u00b7 ' + flag.snapshot_id + ' \u00b7 ' + flag.source.replaceAll('_', ' ')));
  }
  if (concept.history.length) {
    const history = document.createElement('details');
    history.append(element('summary', 'Seller decision history'));
    for (const event of concept.history) {
      history.append(element('p', 'Version ' + event.version + ' \u00b7 ' + event.decision + ' \u00b7 '
        + event.recorded_at + ' \u00b7 ' + event.note));
    }
    summary.append(history);
  }
  const edit = get('revise').elements;
  for (const key of ['wording', 'art_direction', 'placement']) edit[key].value = concept[key];
  get('production-selection').textContent = concept.name + ' \u00b7 Version ' + concept.version;
  const report = concept.validation;
  get('validation').replaceChildren(element('p', concept.artwork_version
    ? 'Print master ' + concept.artwork_version + ' \u00b7 Validation ' + report.status
    : 'Provider template and print master needed for production.'),
    ...(report.issues || []).map(issue => element('p', issue)));
  const transfers = get('handoffs');
  transfers.replaceChildren();
  for (const transfer of concept.handoffs) {
    const link = element('a', 'Open Studio draft for ' + transfer.production.sku_plan);
    link.href = '#listing/facts/' + transfer.id;
    const row = element('p', '');
    row.append(link, document.createTextNode(' \u00b7 Draft ID ' + transfer.id));
    transfers.append(row);
  }
  updateAvailability();
}

async function refreshConcepts(selected = get('versions').value) {
  available = await request('/concepts');
  const versions = available.flatMap(item => Array.from({length: item.version}, (_, index) => {
    const number = item.version - index;
    return [item.concept_id + '/' + number, item.name + ' \u00b7 ' + item.buyer_group + ' \u00b7 Version ' + number];
  }));
  options(get('versions'), [['', 'Choose a concept'], ...versions], selected);
  if (get('versions').value) await openVersion(get('versions').value);
}

get('versions').addEventListener('change', () => {
  const selected = get('versions').value;
  if (!selected) {
    ++conceptRequest;
    opened = null;
    get('concept').replaceChildren();
    get('concept-actions').hidden = true;
    get('production-fields').hidden = true;
    get('production-selection').textContent = 'Open a concept to validate artwork.';
  } else {
    openVersion(selected).catch(error => notice(error.message, true));
  }
});

bind('import', async ({scan}) => {
  if (scan.size > 2 * 1024 * 1024) throw new Error('Use a snapshot replay of at most 2 MiB.');
  const saved = await request('/scans', 'POST', JSON.parse(await scan.text()));
  await refreshBoard();
  return saved.created ? 'Scan imported.' : 'This scan is already in the library.';
});
bind('filters', refreshBoard);
bind('ideate', async data => {
  if (!data.source_opportunity.trim()) data.source_opportunity = null;
  const created = await request('/concepts', 'POST', data);
  await refreshConcepts(created[0].concept_id + '/1');
  return 'Three concepts are ready to review.';
});
bind('revise', async data => {
  const updated = await request(conceptPath(), 'PUT', data);
  await refreshConcepts(updated.concept_id + '/' + updated.version);
  return 'New concept version saved for review.';
});
bind('decide', async (data, button) => {
  data.decision = button.value;
  await request(conceptPath() + '/decision', 'POST', data);
  await openVersion(get('versions').value);
  get('decide').reset();
  return 'Seller decision recorded.';
});
get('concept-pack').onclick = async () => {
  try {
    await request(conceptPath() + '/pack', 'POST', undefined, true);
    notice('Concept ZIP prepared.');
  } catch (error) {
    notice(error.message, true);
  }
};
bind('validate-print', async data => {
  const template = {
    provider: data.provider, reference: data.reference, revision: data.revision,
    target_blank: opened.target_blank, placement: opened.placement,
    width: Number(data.width), height: Number(data.height),
    safe_area: ['left', 'top', 'right', 'bottom'].map(name => Number(data[name])),
    file_type: data.file_type, background: data.background, background_color: data.background_color || null,
    variant_colors: split(data.variant_colors), confirmed_from_provider_template: !!data.confirmed_from_provider_template,
  };
  const form = new FormData();
  form.set('template', JSON.stringify(template));
  form.set('print_master', data.print_master);
  form.set('seller_owned_print', data.seller_owned_print ? 'yes' : 'no');
  const result = await request(conceptPath() + '/print', 'POST', form);
  await openVersion(get('versions').value);
  return 'Print master validation ' + result.validation.status + '.';
});
bind('prepare', async (data, button) => {
  const route = conceptPath();
  const mockups = split(data.mockups, '\n').map(line => {
    const [image_id, ...alt] = split(line, '|');
    return {image_id, alt: alt.join(' | '), seller_owned_and_approved: !!data.seller_approved};
  });
  const payload = {
    artwork_version: opened.artwork_version, sku_plan: data.sku_plan, unit_cost: data.unit_cost,
    currency: data.currency, partner: data.partner, print_method: data.print_method, shipping_profile: data.shipping_profile,
    size_options: split(data.size_options), color_options: split(data.color_options),
    unresolved: split(data.unresolved, '\n'), mockups,
  };
  if (button.value === 'pack') {
    await request(route + '/pack', 'POST', payload, true);
    return 'Production ZIP prepared.';
  }
  const saved = await request(route + '/handoff', 'POST', payload);
  await openVersion(get('versions').value);
  return 'Studio simulation draft saved. Draft ID ' + saved.id + '.';
});

let results;
let erankEnabled = false;
let providers = {};
let loaded = false;
const searchForm = get('podSearch');
const saveForm = get('podSave');
const chosen = new Set();

function showPanel(name) {
  for (const tab of document.querySelectorAll('#podWorkspace [data-panel]')) {
    const active = tab.dataset.panel === name;
    get(tab.dataset.panel).hidden = !active;
    tab.setAttribute('aria-pressed', String(active));
  }
  get('podWorkspace').scrollTop = 0;
}

for (const tab of document.querySelectorAll('#podWorkspace [data-panel]')) {
  tab.onclick = () => {
    notice('');
    showPanel(tab.dataset.panel);
  };
}

function action(label, run) {
  const button = element('button', label);
  button.type = 'button';
  button.onclick = async () => {
    button.disabled = true;
    try {
      await run();
    } catch (error) {
      notice(error.message, true);
    } finally {
      button.disabled = false;
    }
  };
  return button;
}

function updateSource() {
  const source = searchForm.elements.source.value;
  const live = source === 'erank';
  const demo = source === 'example';
  searchForm.querySelector('button').textContent = live ? 'Search eRank' : 'Search';
  searchForm.querySelector('button').disabled = live && !erankEnabled;
  const paid = source === 'apify' || source === 'scrapier';
  get('podUrls').hidden = !paid;
  searchForm.elements.urls.required = source === 'scrapier';
  searchForm.elements.product_type.disabled = paid;
  if (paid) searchForm.elements.product_type.value = 'All';
  if (live || demo || paid) searchForm.elements.market.value = 'US';
  searchForm.elements.market.readOnly = live || demo || paid;
  if (paid) {
    const count = split(searchForm.elements.urls.value, '\n').length;
    const apify = source === 'apify';
    const button = searchForm.querySelector('button');
    button.disabled = !providers[source] || count > 5;
    button.textContent = apify ? 'Check / run up to $' + (count ? '0.02' : '0.06')
      : 'Check / run for ~' + count * 10 + ' credits';
    const detail = apify ? 'Experimental keyword search can fail and incur a start fee. Leave URLs blank for search or add full URLs for details.'
      : 'One detail request per URL. Estimated 10 credits per listing.';
    get('sourceHint').textContent = providers[source] ?
      detail + ' Repeating the same request today (UTC) checks the existing run.' :
      'This provider needs a server-side connection. Choose another source or open saved research.';
    return;
  }
  if (live) {
    get('sourceHint').textContent = erankEnabled
      ? 'Uses your connected US eRank quota for keyword metrics and up to five listing details.'
      : 'Connect eRank in Listing to run a new US search. Saved research is available offline.';
  } else {
    get('sourceHint').textContent = demo ? 'Synthetic example for testing the workflow.'
      : 'Search saved eRank listings, market snapshots and POD scans by keyword or tag.';
  }
}

function analysis() {
  const rows = results.products.filter(row => chosen.has(row.remote_id));
  const shops = new Set(rows.map(row => row.offer.shop?.toLowerCase()).filter(Boolean));
  const shopIds = new Set(rows.map(row => row.provider_fields?.shop_id).filter(Boolean));
  const panel = get('podAnalysis');
  panel.replaceChildren(element('p', rows.length + ' products across ' + Math.max(shops.size, shopIds.size) + ' identified shops'));
  saveForm.querySelector('button').disabled = !rows.length;
  if (!rows.length) {
    panel.append(element('p', 'Select relevant products to compare their wording and save a test.', 'meta'));
    return;
  }
  if (results.query.source !== 'example' && results.query.market === 'US' && rows.length <= 5) {
    for (const name of ['scrapier', 'apify']) {
      if (!providers[name]) continue;
      const urls = rows.map(row => name === 'scrapier'
        ? 'https://www.etsy.com/listing/' + row.remote_id : row.offer.url);
      if (name === 'apify' && !urls.every(url => /\/listing\/\d+\/[\w-]+\/?$/.test(url))) continue;
      panel.append(action(name === 'apify' ? 'Prepare Apify details' : 'Prepare Scrapier details', () => {
        searchForm.elements.source.value = name;
        searchForm.elements.keyword.value = results.query.keyword;
        searchForm.elements.urls.value = urls.join('\n');
        updateSource();
        searchForm.elements.urls.focus();
      }));
    }
  }
  const groups = new Map();
  for (const row of rows) {
    const artwork = row.annotations.filter(item => item.source === 'artwork_ocr').map(item => item.text);
    for (const [kind, values] of [['Artwork', artwork], ['Tag', row.tags], ...Object.entries(row.signals)]) {
      for (const value of new Set(values.map(text => text.trim().toLowerCase()))) {
        const key = kind + ' / ' + value;
        const group = groups.get(key) || {kind, value, count: 0};
        group.count++;
        groups.set(key, group);
      }
    }
  }
  const artFree = rows.filter(row => row.annotations.some(item => item.source === 'artwork_text_free'));
  if (artFree.length) panel.append(element('p', 'Text-free artwork on ' + artFree.length + ' products'));
  if (groups.size) panel.append(element('p', 'Select a signal to fill the theme or buyer group', 'meta'));
  for (const group of [...groups.values()].sort((a, b) => b.count - a.count).slice(0, 10)) {
    const button = action(group.kind + ' / ' + group.value + ' (' + group.count + ')', () => {
      const target = group.kind === 'Audience' ? 'buyer_group' : 'theme';
      saveForm.elements[target].value = group.value;
    });
    button.className = 'pod-tag';
    panel.append(button);
  }
}

function artworkTools(row) {
  const details = element('details', '');
  details.append(element('summary', 'Review artwork'));
  const file = element('input', '');
  file.type = 'file';
  file.accept = 'image/png,image/jpeg,image/webp';
  file.setAttribute('aria-label', 'Local research image');
  const transcript = element('input', '');
  transcript.placeholder = 'Visible artwork wording';
  transcript.setAttribute('aria-label', transcript.placeholder);
  transcript.maxLength = 200;
  const previous = row.annotations.find(item => item.source === 'artwork_ocr');
  transcript.value = previous?.text || '';
  const submit = async mode => {
    const current = results.search_id;
    const form = new FormData();
    form.set('search_id', current);
    form.set('remote_id', row.remote_id);
    form.set('mode', mode);
    if (mode === 'ocr') {
      let image = file.files[0];
      if (!image && row.image) {
        try {
          const response = await fetch(row.image, {credentials: 'omit', referrerPolicy: 'no-referrer', redirect: 'error'});
          if (!response.ok) throw new Error();
          image = await response.blob();
        } catch {
          throw new Error('This preview cannot be read. Choose a local research image or enter its wording.');
        }
      }
      if (!image) throw new Error('Choose a research image first.');
      if (image.size > 8 * 1024 * 1024) throw new Error('Choose an image under 8 MiB.');
      form.set('artwork', image, 'research-image');
    }
    form.set('transcript', transcript.value);
    const updated = await request('/artwork-review', 'POST', form);
    if (current !== results.search_id) throw new Error('Search changed. Review this product again.');
    renderResults(updated);
    notice('Artwork observation updated. Save the selection to keep it with an opportunity.');
  };
  details.append(file, action(row.image ? 'Read preview or file' : 'Read image locally', () => submit('ocr')), transcript,
    action('Confirm wording', () => submit('transcript')), action('Mark text-free', () => submit('text-free')));
  return details;
}

function productCard(row) {
  const card = element('article', '');
  const offer = row.offer;
  const label = element('label', '', 'check');
  const check = element('input', '');
  check.type = 'checkbox';
  check.checked = chosen.has(row.remote_id);
  check.disabled = row.excluded;
  check.onchange = () => {
    if (check.checked && chosen.size >= 30) {
      check.checked = false;
      notice('Select up to 30 products for each opportunity.', true);
      return;
    }
    if (check.checked) chosen.add(row.remote_id);
    else chosen.delete(row.remote_id);
    analysis();
  };
  const shopId = row.provider_fields?.shop_id;
  label.append(check, document.createTextNode(offer.shop || (shopId ? 'Etsy shop #' + shopId : 'Shop unavailable')));
  const amount = typeof offer.price === 'object' ? offer.price?.amount : offer.price;
  const price = amount == null ? 'Price unavailable' : [amount, offer.currency].filter(Boolean).join(' ');
  const count = row.reviews?.count ?? row.reviews?.review_count;
  card.append(label, element('h3', offer.title || 'Etsy ' + row.remote_id),
    element('p', [price, row.product_type, count == null ? 'Reviews unavailable' : count + ' reviews'].join(' / ')),
    element('p', row.date ? row.date.slice(0, 10) : 'Date unavailable', 'meta'));
  if (row.image && results.query.source !== 'example') {
    const img = element('img', '');
    img.referrerPolicy = 'no-referrer';
    img.alt = 'Research preview for ' + row.remote_id;
    img.loading = 'lazy';
    img.src = row.image;
    card.append(img);
  }
  if (results.query.source !== 'example') {
    const link = element('a', 'View Etsy listing');
    link.href = 'https://www.etsy.com/listing/' + row.remote_id;
    link.target = '_blank';
    link.rel = 'noreferrer';
    card.append(link);
  }
  for (const item of row.annotations.filter(item => item.source.startsWith('artwork_'))) {
    card.append(element('p', item.text ? 'Artwork (' + item.strength + ') / ' + item.text : 'Text-free artwork'));
  }
  const hints = Object.values(row.signals).flat();
  if (hints.length) card.append(element('p', 'Inferred / ' + [...new Set(hints)].join(', '), 'meta'));
  if (row.tags.length) card.append(element('p', row.tags.join(', '), 'meta'));
  if (row.excluded) card.append(element('p', 'Excluded / ' + (offer.reason || 'Digital file')));
  else card.append(artworkTools(row));
  const sources = element('details', '');
  sources.append(element('summary', 'Evidence'), element('p', [row.provider, ...row.sources].filter(Boolean).join(', '), 'meta'));
  const fields = row.provider_fields || {};
  for (const [name, value] of Object.entries({'Listing rating': row.reviews?.average,
    'Shop reviews': row.reviews?.shop_count, Favorites: fields.favorites, 'Original price': fields.original_price,
    'Shop age': fields.shop_age, 'Review highlights': fields.review_highlights?.join(', ') || null,
    'Shipping': fields.shipping_cost == null ? null : [fields.shipping_cost, fields.shipping_currency].join(' '),
    'Estimated delivery': fields.delivery_estimate, 'Ships from': fields.country_shipping_from, 'Delivery minimum (days)': fields.delivery_days_min,
    'Delivery maximum (days)': fields.delivery_days_max})) {
    if (value != null) sources.append(element('p', name + ' / ' + value));
  }
  if (fields.description) sources.append(element('p', fields.description, 'meta'));
  card.append(sources);
  return card;
}

function renderResults(data) {
  results = data;
  const info = get('podMetrics');
  info.replaceChildren(element('h3', data.query.keyword + ' / ' + data.products.length + ' matching products'));
  if (!data.products.length) info.append(element('p', 'Try fewer words, another product type or a different research source.'));
  for (const item of data.metrics) {
    info.append(element('p', [item.source, item.observed_date, 'Searches ' + (item.raw_searches ?? 'Unknown'),
      'Clicks ' + (item.raw_clicks ?? 'Unknown'), 'CTR ' + (item.raw_ctr ?? 'Unknown'),
      'Competition ' + (item.raw_competition ?? 'Unknown'),
      ...(data.warnings.includes(item.metric_note) ? [] : [item.metric_note])].filter(Boolean).join(' / ')));
  }
  for (const warning of data.warnings) info.append(element('p', warning, 'meta'));
  get('searchResult').hidden = false;
  get('startSearch').hidden = data.products.length > 0;
  get('podProducts').replaceChildren(...data.products.map(productCard));
  analysis();
}

function opportunityCard(item) {
  const card = element('article', '');
  card.append(element('h3', item.theme), element('p', item.buyer_group), element('p', item.test),
    element('p', [item.query.keyword, item.query.source, item.products + ' products', item.shops + ' shops'].join(' / '), 'meta'));
  const actions = element('div', '', 'actions');
  actions.append(action('Review sample', async () => {
    const data = await request('/explore/' + item.search_id);
    searchForm.elements.urls.value = '';
    for (const [key, value] of Object.entries(item.query)) searchForm.elements[key].value = value;
    updateSource();
    chosen.clear();
    item.listings.forEach(key => chosen.add(key));
    for (const key of ['theme', 'buyer_group', 'test']) saveForm.elements[key].value = item[key];
    renderResults(data);
    showPanel('explore');
  }), action('Develop concepts', async () => {
    get('filters').reset();
    await refreshBoard();
    const form = get('ideate').elements;
    const match = [...form.theme.options].find(option => option.value.toLowerCase() === item.theme.toLowerCase());
    form.theme.value = match?.value || '';
    form.buyer_group.value = item.buyer_group;
    form.source_opportunity.value = item.opportunity_id;
    form.target_blank.value = item.query.product_type === 'All' ? '' : item.query.product_type;
    showPanel('concepts');
    form.target_blank.focus();
  }));
  card.append(actions);
  return card;
}

async function refreshSaved() {
  const data = await request('/opportunities');
  providers = data;
  erankEnabled = data.erank;
  updateSource();
  get('podSaved').replaceChildren(...data.items.map(opportunityCard));
  if (!data.items.length) get('podSaved').append(element('p', 'Select comparable products in Explore to save your first opportunity.'));
}

get('ideate').elements.theme.onchange = () => {
  get('ideate').elements.source_opportunity.value = '';
};
searchForm.elements.urls.oninput = updateSource;
searchForm.elements.source.onchange = updateSource;
get('tryGarden').onclick = () => {
  searchForm.reset();
  searchForm.elements.keyword.value = 'gardening shirt';
  searchForm.elements.source.value = 'example';
  updateSource();
  searchForm.requestSubmit();
};
bind('podSearch', async data => {
  notice('Searching...');
  const urls = split(data.urls, '\n');
  delete data.urls;
  let response;
  if (data.source === 'apify' || data.source === 'scrapier') {
    const limit = data.source === 'apify' ? {max_usd: urls.length ? '0.02' : '0.06'}
      : {max_credits: urls.length * 10};
    response = await request('/provider-search', 'POST',
      {provider: data.source, keyword: data.keyword, urls, ...limit});
  } else {
    response = await request('/explore', 'POST', data);
  }
  chosen.clear();
  saveForm.reset();
  saveForm.elements.theme.value = response.query.keyword;
  renderResults(response);
  return response.products.length ? 'Search complete.' : 'No products retrieved. See search details.';
});
bind('podSave', async data => {
  await request('/opportunities', 'POST', {...data, listings: [...chosen], search_id: results.search_id});
  await Promise.all([refreshSaved(), refreshBoard()]);
  showPanel('saved');
  return 'Opportunity saved.';
});

return {
  async open() {
    if (!loaded) showPanel('explore');
    try {
      await Promise.all([refreshSaved(), refreshBoard(), refreshConcepts()]);
      loaded = true;
    } catch (error) {
      notice(error.message, true);
    }
  },
};
})();
