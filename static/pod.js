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
    const link = element('a', 'Open Studio and select SKU ' + transfer.production.sku_plan);
    link.href = '/';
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

Promise.all([refreshBoard(), refreshConcepts()]).catch(error => notice(error.message, true));
