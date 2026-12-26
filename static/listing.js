// Model choice belongs to this tab. Opening an old draft must never raise the price.
const studioModel = (() => {
  const el = id => document.getElementById(id);
  const select = el('lsWriter'), login = el('planLogin'), plans = el('planModels');
  const defaultWriter = select.value;
  const planDefault = 'chatgpt/gpt-6.2-sol';
  let connected = false;

  function describe() {
    el('modelSource').textContent = select.value.startsWith('chatgpt/') ? 'ChatGPT plan usage' :
      select.value && select.value !== 'google-direct' ? 'OpenRouter · paid' : 'Google API · paid';
  }
  select.addEventListener('change', describe);

  async function account(action) {
    const res = await fetch('/api/listings/chatgpt/' + action, {method:'POST'});
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || 'ChatGPT connection failed.');
    return data;
  }

  function update(data) {
    connected = data.connected;
    plans.replaceChildren(...Object.entries(data.models).map(([id, name]) => new Option(name, 'chatgpt/' + id)));
    plans.hidden = !connected;
    // Stay on the plan if Sol is unavailable. Never substitute paid OpenRouter GPT.
    const available = [...plans.children];
    select.value = connected
      ? (available.find(option => option.value === planDefault) || available[0]).value
      : select.options[0].value;
    login.textContent = connected ? 'Disconnect ChatGPT' : 'Continue with ChatGPT';
    login.hidden = false;
    describe();
  }

  login.onclick = async () => {
    login.disabled = true;
    const popup = connected ? null : window.open('about:blank', '_blank');
    try {
      if (connected) {
        update(await account('disconnect'));
        showToast('ChatGPT disconnected. Check your selected model before continuing.');
      } else {
        if (!popup) throw new Error('Allow pop-ups to sign in with ChatGPT.');
        popup.opener = null;
        popup.location.replace((await account('start')).url);
        for (let i=0; i<300; i++) {
          await new Promise(resolve => setTimeout(resolve, 2000));
          const data = await account('session');
          if (data.connected) {
            update(data);
            showToast('ChatGPT connected. Using ' + select.selectedOptions[0].text + ' on your plan.');
            return;
          }
          if (popup.closed) break;
        }
        throw new Error('ChatGPT sign-in was not completed.');
      }
    } catch (error) {
      showToast(error.message, true);
    } finally {
      login.disabled = false;
    }
  };

  async function init() {
    const res = await fetch('/api/listings/model-options');
    if (!res.ok) throw new Error('Check Studio model configuration.');
    const options = await res.json();

    if (options.provider === 'google' || options.direct_available) {
      const google=new Option('Google API · direct', 'google-direct');
      if(options.provider==='google'){
        if(options.router_available) select.prepend(google);
        else el('routerModels').replaceWith(google);
        select.value='google-direct';
      } else select.append(google);
    }
    if (options.local) update(await account('session'));
    else describe();
    el('modelBar').hidden = false;
    return options;
  }
  const ready = init();
  ready.catch(error => { el('modelBar').hidden = false; el('modelSource').textContent = error.message; });
  return {
    options:ready,
    async headers() {
      const {local} = await ready;
      if (login.disabled) throw new Error('Finish connecting or disconnecting ChatGPT before generating.');
      // Another tab can change the session. Preserve manual choices within the same session.
      if (local) {
        const session = await account('session');
        if (session.connected !== connected) {
          update(session);
          if (!connected) throw new Error('ChatGPT disconnected. Check the model before retrying.');
        }
      }
      return select.value ? {'X-Studio-Model':select.value} : {};
    },
    savedWriter: () => select.value && select.value!=='google-direct' && !select.value.startsWith('chatgpt/') ? select.value : defaultWriter,
  };
})();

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
  let lockedTags = [];
  let acceptedReview, pendingReview, descriptionSections = [];
  let factSheet = [], sellerPrompts = [], reviewReset = [];
  let conflict = null, storedVersion = 0, initialSaveId = '';
  const visualLabels = {Color:'สี', 'Accent color':'สีส่วนประกอบ', Pose:'ท่าทาง', Position:'ตำแหน่ง',
    Shape:'รูปทรง', Contour:'แนวโค้ง', Pattern:'ลวดลาย',
    Texture:'พื้นผิว', Details:'รายละเอียด', Markings:'เครื่องหมาย', Design:'ดีไซน์'};
  const manualLabels = {Use:'การใช้งาน', Product:'สินค้า', Material:'วัสดุ', Dimensions:'ขนาด', Weight:'น้ำหนัก',
    Origin:'แหล่งที่มา', Production:'วิธีผลิต', Finish:'การเคลือบผิว', Condition:'สภาพสินค้า',
    Contents:'สิ่งที่ได้รับ', Care:'การดูแล', Shipping:'การจัดส่ง'};
  const componentPrompts = {
    'Visual notes': 'Which details distinguish this variant in the photos? Describe the shape, pose or how parts fit together.',
    Production: 'Which steps can you verify? Name the part and process. Leave unknown methods blank.',
    Meaning: 'What does this motif mean to your shop? Optional. Avoid promises or claims about spiritual effects.',
    Use: 'How would a buyer display or use this piece? Distinguish suggested props from included parts.',
    'Included base': 'Is a base or stand included? Describe it or confirm that it is absent.',
    'Included striker': 'Is a striker or mallet included? Confirm each item separately.',
    Material: 'What is the material of each component you can verify?',
    Condition: 'What is the condition? Include any visible wear or damage you have checked.',
    Dimensions: 'What measurements have you verified? Identify the part measured.',
    'Measurement unit': 'Which units apply to the measurements above?',
  };
  let dirty = false, busy = false, editingTags = true, initialized = false, missing = 0, stale = false;

  async function api(path, body, method = 'POST') {
    const localAction = ['measure','assemble'].includes(body?.target) || (body?.target==='preset');
    const modelHeaders = path === '/generate' && !localAction ? await studioModel.headers() : {};
    if (path === '/generate') body = {...body, pipeline: $('Pipeline').value};
    let res;
    try {
      res = await fetch('/api/listings' + path, body === undefined ? {} : {
        method, headers: {'Content-Type': 'application/json', ...modelHeaders}, body: JSON.stringify(body),
      });
    } catch {
      if (path==='/generate' && body?.paid) {
        $('Usage').hidden=true;
        throw new Error('Connection lost. Billing is unknown. Check usage before making another request.');
      }
      throw new Error('Studio could not be reached. Keep this tab open and retry when the connection returns.');
    }
    const value = await res.json().catch(() => ({}));
    const usage = res.headers.get('X-Studio-Usage');
    if (usage) {
      const r = JSON.parse(usage);
      const cost = r.cost_usd != null ? 'Provider cost $'+r.cost_usd :
        r.estimate_usd != null ? 'Estimated $'+r.estimate_usd+' · actual cost unavailable' :
        r.provider==='chatgpt' ? 'Plan usage' : 'Cost unavailable';
      $('Usage').textContent = [r.operation, r.model, r.status, cost,
        r.input_tokens != null ? r.input_tokens+' input tokens' : '',
        r.output_tokens != null ? r.output_tokens+' output tokens' : '',
        'Ref '+r.id, r.provider_id, r.persistence==='pending' ? 'Receipt pending' : ''
      ].filter(Boolean).join(' · ');
      $('Usage').hidden=false;
    } else if (path==='/generate' && !res.ok) {
      $('Usage').hidden=true;
    }
    if (!res.ok) throw requestError(value.detail);
    return value;
  }

  function requestError(detail) {
    const issues = Array.isArray(detail)
      ? detail.map(({loc, msg}) => ({field: loc.slice(1).join('.'), message: msg.replace(/^Value error, /, '')}))
        .map(problem => problem.field ? problem : {...problem, field:'facts'})
      : detail?.issues || (detail?.field ? [detail] : []);
    const message = typeof detail === 'string' ? detail : detail?.message;
    return Object.assign(new Error(message || (issues.length ? 'Check the highlighted fields.' : 'Could not complete this request.')),
      {issues, code:detail?.code});
  }

  function error(message = '', issues = []) {
    $('Error').hidden = !message;
    $('Error').textContent = message;
    if (issues.length) {
      const list = document.createElement('ul');
      for (const problem of issues) {
        const link = document.createElement('button');
        link.className = 'text-btn';
        link.textContent = problem.message;
        link.onclick = () => focusField(problem.field);
        list.appendChild(document.createElement('li')).appendChild(link);
      }
      $('Error').append(list);
    }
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
    let firstField;
    try { firstField = await fn(); }
    catch (err) {
      error(err.message, err.issues);
      firstField = err.issues?.[0]?.field;
      if (!err.issues?.length) showToast(err.message, true);
    } finally {
      $('Grid').inert = false;
      workspace.querySelector('.ls-toolbar').inert = false;
      busy = false;
      $('Message').textContent = '';
      status();
      if (typeof firstField === 'string') focusField(firstField);
    }
  }

  function status() {
    $('Status').textContent = storedVersion < revision
      ? 'Restoring v' + storedVersion + ' · latest v' + revision
      : dirty ? 'Unsaved changes' : revision ? 'Saved · v' + revision : 'New draft';
    $('Save').disabled = !dirty && revision > 0 && !fixture;
    $('Save').textContent = fixture ? 'Save a rehearsal copy' : storedVersion < revision ? 'Save restored revision' : 'Save draft';
    const note = $('ReviewChanges');
    if (note) {
      note.hidden = !reviewReset.length;
      note.textContent = reviewReset.length ? 'Review again after changes to ' + reviewReset.join(', ') + '.' : '';
    }
  }

  function change(section = 'listing copy') {
    if ($('Reviewed').checked || reviewReset.length) {
      if (!reviewReset.includes(section)) reviewReset.push(section);
    }
    $('Reviewed').checked = false;
    showSavedReceipt();
    $('EtsyCandidateReview').hidden = true;
    dirty = true;
    status();
  }

  function canReplace() {
    return !dirty || confirm('Discard the unsaved changes to this draft?');
  }

  function canLeave() {
    return !busy && (!dirty || confirm('Leave Products or Listing? Your unsaved edits will stay in this tab.'));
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
      throw requestError({field:'name', message:'Enter a working name under Product details.'});
    }
    return {name, locked_tags:lockedTags, sku: $('Sku').value.trim(), contents: $('Contents').value,
      facts: $('Facts').value.trim(), fact_sheet: factSheet, seller_prompts: sellerPrompts, photo_ids: photos, evidence};
  }

  function sheetCount() {
    const confirmed = factSheet.filter(r => r.status === 'confirmed').length;
    const pending = factSheet.filter(r => r.status === 'pending').length;
    $('SheetCount').textContent = factSheet.length ?
      confirmed + ' confirmed · ' + pending + ' to review / รอตรวจสอบ' : 'Review photos or enter details · ตรวจสอบข้อมูล';
  }

  let turn = 0;
  function interviewQuestions() {
    return sellerPrompts.filter(q => q.english);
  }

  function answerHelp(question) {
    const box = $('Examples');
    box.replaceChildren();
    if (!question) return;
    const text = question.english;
    let hint = 'A few words are enough.';
    let choices = [];
    if (/how many heads/i.test(text)) hint = 'Count the heads and enter the number.';
    else if (question.field === 'Dimensions') hint = 'Measure the item. Include units, for example height in cm.';
    else if (question.field === 'Weight') hint = 'Include the unit, for example g or kg.';
    else if (/what kind of wood/i.test(text)) hint = 'Enter the wood species only if known.';
    else if (question.field === 'Material') {
      hint = 'Choose only a material you know. Color alone is not enough.';
      choices = ['Wood', 'Brass', 'Resin', 'Ceramic'];
    } else if (question.field === 'Use' && /where/i.test(text)) choices = ['On a shelf', 'On a desk', 'In a display cabinet'];
    else if (/functional or for display only/i.test(text)) choices = ['Functional bell', 'For display only'];
    else if (question.field === 'Finish') choices = ['Matte', 'Glossy', 'Textured'];
    else if (question.field === 'Condition') hint = 'Describe any wear you see and where it is.';
    else if (/^is .*stand included/i.test(text)) choices = ['Stand included', 'Stand not included'];
    else if (/^are .*tusks fixed/i.test(text)) choices = ['Fixed tusks', 'Removable tusks'];
    else if (/^is .*base fixed/i.test(text)) choices = ['Base fixed to the backdrop', 'Base separate from the backdrop'];
    const note = document.createElement('p');
    note.textContent = hint + (choices.length ? ' Pick an example to edit or type your own.' : '');
    box.append(note);
    for (const value of choices) {
      const button = document.createElement('button');
      button.className = 'ghost-btn';
      button.type = 'button';
      button.textContent = value;
      button.onclick = () => {
        const input = $('Answer').querySelector('textarea');
        input.value = value;
        input.oninput();
        input.focus();
      };
      box.append(button);
    }
  }

  function canSaveAnswers() {
    return id && !fixture && storedVersion === revision && !missing;
  }

  function answerProgress() {
    const questions = interviewQuestions();
    const count = questions.filter(q => factSheet.some(r => r.field === q.field && r.status === 'confirmed')).length;
    $('Progress').max = questions.length || 1;
    $('Progress').value = count;
    $('Turn').textContent = (questions[turn] ? 'Question ' + (turn+1) + ' of ' + questions.length + ' · ' : '') +
      count + ' of ' + questions.length + ' answers confirmed';
    $('SaveHint').textContent = canSaveAnswers() ?
      'Confirm & next saves the draft automatically. Only confirmed answers inform the listing.' :
      'Only confirmed answers inform the listing. Choose Done and save the draft manually.';
    if (!questions[turn]) $('Prompt').textContent = count === questions.length ?
      'All answers confirmed. Choose Done.' : 'You can go back to skipped questions or choose Done.';
  }

  function renderSheet() {
    const row = (field, label) => {
      const entry = factSheet.find(r => r.field === field);
      const obs = entry?.observation;
      const index = photos.indexOf(entry?.image_id);
      const state = entry?.status || 'pending';
      const title = label ? field + ' · ' + label : field;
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
    const questions = interviewQuestions();
    const active = questions[turn];
    $('PhotoScope').textContent = photos.length ?
      'Uses confirmed facts and up to three original analysis photos. Answers can be in English or Thai.' :
      'Uses your product name and confirmed facts. No photos attached. Answer in English or Thai.';
    $('Inspect').textContent = questions.length ? 'Ask follow-up questions' : 'Start guided questions';
    $('Inspect').hidden = Boolean(active);
    $('InterviewResearch').hidden = Boolean(active) || !catalog.erank;
    $('TopicBasis').textContent = active?.basis || '';
    $('TopicBasis').hidden = !active?.basis;
    if (!active && !stale && !evidence.needs_review && (evidence.keywords.length || evidence.offers?.length)) {
      $('PhotoScope').textContent += ' Uses saved research to prioritize topics.';
    }
    $('Interview').hidden = !questions.length;
    answerProgress();
    if (active) $('Prompt').textContent = active.english;
    answerHelp(active);
    $('Answer').innerHTML = active ? row(active.field) : '';
    $('Previous').disabled = !turn;
    $('Skip').hidden = $('ConfirmNext').hidden = !active;
    $('Skip').textContent = active && factSheet.some(r => r.field === active.field && r.status === 'confirmed') ? 'Next' : 'Skip';
    $('Observations').innerHTML = factSheet.filter(r => visualLabels[r.field] && r.field !== active?.field)
      .map(r => row(r.field,visualLabels[r.field])).join('');
    const prompts = new Map(sellerPrompts.filter(q => q.thai).map(q => [q.field, q.thai]));
    const smartFields = new Set([...prompts.keys(), ...Object.keys(componentPrompts)]);
    if (active) smartFields.delete(active.field);
    $('Smart').hidden = false;
    $('SmartRows').innerHTML = [...smartFields].map(field =>
      (componentPrompts[field] ? '<p>' + escapeHtml(componentPrompts[field]) + '</p>' : '') +
      (prompts.has(field) ? '<p lang="th">' + escapeHtml(prompts.get(field)) + '</p>' : '') +
      row(field, manualLabels[field])).join('');
    $('ManualRows').innerHTML = Object.entries(manualLabels).filter(([field]) => field !== active?.field && !smartFields.has(field))
      .map(([field,label]) => row(field,label)).join('');
    for (const el of $('Sheet').querySelectorAll('[data-field]')) {
      const entry = factSheet.find(r => r.field === el.dataset.field);
      const input = el.querySelector('textarea'), select = el.querySelector('select');
      input.value = entry?.value || '';
      if (el.parentElement === $('Answer')) {
        input.setAttribute('aria-describedby', 'lsPrompt');
        $('ConfirmNext').disabled = !input.value.trim() || el.dataset.state === 'excluded';
      }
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
        if (el.parentElement === $('Answer')) {
          $('ConfirmNext').disabled = !input.value.trim() || select.value === 'excluded';
          $('Skip').textContent = select.value === 'confirmed' ? 'Next' : 'Skip';
        }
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
          change(el.dataset.field);
          $('Facts').dispatchEvent(new Event('input'));
          $('SheetStatus').textContent = 'Rebuild the description after changes · สร้างคำอธิบายใหม่หลังแก้ไข';
        }
        sheetCount();
        answerProgress();
        $('AnswerSave').textContent = el.parentElement === $('Answer') && select.value === 'pending' ?
          'Not confirmed. Choose Confirm & next to use this answer.' : 'Unsaved changes';
        change(el.dataset.field);
      };
    }
  }

  function moveTurn(index) {
    turn = index;
    renderSheet();
    $('Interview').scrollIntoView({block:'center'});
    ($('Answer').querySelector('textarea') || $('CloseSheet')).focus({preventScroll:true});
  }
  function saveAnswers(advance) {
    if (!dirty || !canSaveAnswers()) return advance();
    return run('Saving answers…', async () => {
      $('AnswerSave').textContent = 'Saving…';
      $('Sheet').inert = true;
      try {
        if (!await save()) {
          $('Sheet').close();
          return;
        }
        $('AnswerSave').textContent = 'Draft saved · v' + revision;
      } catch (err) {
        $('AnswerSave').textContent = 'Not saved. ' + err.message;
        $('AnswerSave').scrollIntoView({block:'center'});
        return;
      } finally {
        $('Sheet').inert = false;
      }
      advance();
    });
  }
  $('Previous').onclick = () => moveTurn(turn-1);
  $('Skip').onclick = () => saveAnswers(() => moveTurn(turn+1));
  $('ConfirmNext').onclick = () => {
    const select = $('Answer').querySelector('select');
    if (!select || select.disabled || select.value === 'excluded') return;
    if (select.value !== 'confirmed') {
      select.value = 'confirmed';
      select.onchange();
    }
    saveAnswers(() => moveTurn(turn+1));
  };
  $('OpenSheet').onclick = () => {
    $('InterviewResearch').open = false;
    $('InterviewSeed').value = $('Seed').value.trim() || ($('Name').value.length <= 40 ? $('Name').value : '');
    const questions = interviewQuestions();
    turn = questions.findIndex(q => !factSheet.some(r => r.field === q.field && r.status !== 'pending'));
    if (turn < 0) turn = questions.length;
    $('SheetStatus').textContent = '';
    $('AnswerSave').textContent = '';
    renderSheet();
    $('ExtraFacts').open = !questions.length;
    $('Sheet').showModal();
    $('Sheet').scrollTop = 0;
  };
  $('CloseSheet').onclick = () => {
    if (dirty && $('Answer').querySelector('textarea')?.value.trim() &&
        $('Answer').querySelector('select').value === 'pending' &&
        !confirm('This answer is unconfirmed. Leave it for review without using it in the listing?')) return;
    saveAnswers(() => $('Sheet').close());
  };
  $('Sheet').oncancel = e => { if (busy) e.preventDefault(); };
  $('Inspect').onclick = () => askSeller(false);
  $('ResearchAsk').onclick = () => askSeller(true);
  function askSeller(refresh) {
    return run('Preparing questions…', async () => {
      $('Sheet').inert = true;
      $('SheetStatus').textContent = 'Preparing questions for this product…';
      try {
        const {name, facts, contents, fact_sheet, photo_ids, seller_prompts} = readProduct();
        let clues = stale ? emptyEvidence() : evidence;
        if (refresh) {
          const seed = $('InterviewSeed').value.trim();
          if (!seed) throw new Error('Enter a short product search first.');
          $('SheetStatus').textContent = 'Checking eRank and comparable shops…';
          clues = await api('/research', {seed});
          $('SheetStatus').textContent = 'Choosing questions…';
        }
        const result = await api('/generate', {name, facts, contents, fact_sheet, photo_ids, seller_prompts, evidence:clues,
          current:{title:'',tags:[],description:''}, use_photos:!!photos.length, target:'interview'});
        if (!result.prompts.length && !result.observations.length) {
          $('SheetStatus').textContent = 'No new questions. Review your confirmed details and save your draft.';
          return;
        }
        if (result.prompts.length) {
          sellerPrompts = result.prompts;
          $('ExtraFacts').open = false;
          turn = 0;
        }
        const keep = factSheet;
        const added = result.observations.filter(o => !keep.some(r => r.field === o.field)).map(o => ({
          field:o.field, value:o.english, status:'pending', observation:o, image_id:photos[o.photo-1],
        }));
        factSheet = [...added, ...keep];
        $('InterviewResearch').open = false;
        const market = result.market;
        const summary = market?.topics?.length ?
          market.checked + ' measured terms · ' + market.shops + ' comparable shops' : 'Product details only';
        $('SheetStatus').textContent = result.prompts.length + ' questions · ' + added.length + ' photo observations · ' + summary;
        renderSheet();
        sheetCount();
        change();
      } catch (err) { $('SheetStatus').textContent = err.message; }
      finally {
        $('Sheet').inert = false;
        if (!$('Interview').hidden) $('Interview').scrollIntoView({block:'center'});
      }
    });
  }

  // Edit a local selection until the seller explicitly applies it.
  let kmTags, kmLocks, kmSlot, kmVersions, kmBefore, kmPool;
  function kmReadPage(page) {
    kmVersions.push(...page.revisions);
    kmBefore = page.before;
    $('KmMore').hidden = !kmBefore;
    const choices = kmVersions.map(v => ['v' + v.revision + ' · ' + v.saved_at.slice(0,10), String(v.revision)]);
    for (const field of ['KmFrom','KmTo']) {
      const prior = $(field).value;
      options($(field), [['Working tags','now'], ...choices]);
      $(field).value = prior || 'now';
    }
    kmPool = new Map();
    function note(phrase, row, selected) {
      const k = key(phrase);
      const entry = kmPool.get(k) || {phrase};
      if (selected && !entry.last) entry.last = selected;
      if (row && (!entry.row || (row.checked_on || '') > (entry.row.checked_on || ''))) entry.row = row;
      kmPool.set(k, entry);
    }
    for (const row of keywordMap().values()) note(row.phrase, row);
    for (const term of evidence.alternatives || []) note(term);
    for (const version of kmVersions) {
      for (const term of version.tags) note(term, null, version.revision);
      for (const row of version.rows) note(row.phrase, row);
    }
    for (const tag of kmTags) note(tag);
  }

  function kmDraw() {
    const esc = escapeHtml;
    const current = new Set(kmTags.map(key));
    const version = value => value === 'now' ? {tags:kmTags, locked:[...kmLocks]} :
      kmVersions.find(v => String(v.revision) === value);
    const left = version($('KmFrom').value), right = version($('KmTo').value);
    const diff = (a,b) => a.filter(t => !b.some(x => key(x) === key(t)));
    const removed = diff(left.tags,right.tags), added = diff(right.tags,left.tags);
    $('KmDelta').replaceChildren();
    for (const [label,items] of [['Added',added],['Removed',removed],['Locked',diff(right.locked,left.locked)],['Unlocked',diff(left.locked,right.locked)]]) {
      if (!items.length) continue;
      const line = document.createElement('div');
      line.textContent = label + ' · ' + items.join(', ');
      $('KmDelta').append(line);
    }
    if (!$('KmDelta').children.length) $('KmDelta').textContent = 'Same tags and locks.';
    $('KmCount').textContent = kmTags.length + ' / 13 tags · ' + kmLocks.size + ' locked';
    $('KmSelected').innerHTML = kmTags.map((t,i) => {
      const locked = kmLocks.has(key(t));
      return '<div><button data-slot="' + i + '" aria-pressed="' + (kmSlot === i) + '" ' +
        (locked ? 'disabled' : '') + '>' + esc(t) + '</button><button data-lock="' + i +
        '" aria-pressed="' + locked + '" aria-label="' + (locked ? 'Unlock ' : 'Lock ') + esc(t) +
        '">' + (locked ? 'Locked' : 'Lock') + '</button></div>';
    }).join('');
    const q = $('KmSearch').value.trim(), scope = $('KmScope').value;
    let candidates = [...kmPool.values()].filter(({phrase,last}) => {
      const k = key(phrase);
      return k.includes(key(q)) && (scope === 'all' || (scope === 'past' && last) ||
        (scope === 'available' && !current.has(k)) || (scope === 'added' && added.map(key).includes(k)) ||
        (scope === 'removed' && removed.map(key).includes(k)));
    });
    const demand = entry => {
      const value = entry.row?.searches?.replaceAll(',', '');
      return value && /^\d+$/.test(value) ? Number(value) : value?.startsWith('<') ? 0 : -1;
    };
    const strong = tags => tags.filter(t => demand(kmPool.get(key(t)) || {}) >= 20);
    const lost = strong(removed);
    const summary = document.createElement('div');
    summary.textContent = 'Tags with 20+ monthly searches · ' + strong(left.tags).length + ' → ' + strong(right.tags).length +
      (lost.length ? ' · Check before dropping: ' + lost.join(', ') : '');
    $('KmDelta').append(summary);
    candidates.sort((a,b) => demand(b)-demand(a));
    if (scope === 'all' && q && !kmPool.has(key(q))) candidates.unshift({phrase:q});
    const action = kmSlot !== null ? 'Swap' : kmTags.length < 13 ? 'Add' : '';
    $('KmHint').textContent = (kmSlot !== null ? 'Replace “' + kmTags[kmSlot] + '”' :
      action ? 'Add a keyword' : 'Select an unlocked tag above to swap') + ' · ' + candidates.length + ' results';
    $('KmRows').innerHTML = candidates.map(({phrase,last,row}) => {
      const selected = current.has(key(phrase));
      const invalid = count(phrase)>20 || /[,\r\n]/.test(phrase);
      const control = selected ? 'Selected' : invalid ? 'Invalid tag' : !action ? '—' :
        '<button class="text-btn" data-add="' + esc(phrase) + '">' + action + '</button>';
      return '<tr><td>' + esc(phrase) + '<small>' + esc(row?.checked_on || 'Unchecked') + '</small></td>' +
        ['searches','clicks','ctr','competition'].map(n=>'<td>'+esc(row?.checked_on ? row[n] || '—' : '—')+'</td>').join('') +
        '<td>' + (last ? 'v'+last : '—') + '</td><td>' + control + '</td></tr>';
    }).join('');
  }

  $('KmOpen').onclick = () => run('Opening keywords…', async () => {
    if (!validate()) throw new Error('Fix the highlighted fields before opening Keyword Manager.');
    const page = id ? await api('/'+id+'/keywords') : {revisions:[],before:null};
    kmTags = readCopy().tags;
    kmLocks = new Set(lockedTags.map(key));
    kmSlot = null;
    kmVersions = [];
    $('KmSearch').value = '';
    $('KmScope').value = 'all';
    $('KmProduct').textContent = $('Name').value || 'New product';
    kmReadPage(page);
    $('KmFrom').value = String(kmVersions[!dirty && kmVersions.length>1 ? 1 : 0]?.revision || 'now');
    $('KmTo').value = 'now';
    kmDraw();
    $('Manager').showModal();
    $('Manager').querySelector('.km-body').scrollTop = 0;
  });
  $('KmMore').onclick = async () => {
    const product = id, versions = kmVersions;
    $('KmMore').disabled = true;
    try {
      const page = await api('/'+product+'/keywords?before='+kmBefore);
      if (versions === kmVersions && product === id) { kmReadPage(page); kmDraw(); }
    } catch (err) { $('KmHint').textContent = err.message; }
    finally { $('KmMore').disabled = false; }
  };
  for (const control of ['KmFrom','KmTo','KmScope']) $(control).onchange = kmDraw;
  $('KmSearch').oninput = kmDraw;
  $('KmSelected').onclick = e => {
    const button = e.target.closest('button');
    if (!button) return;
    const i = Number(button.dataset.lock ?? button.dataset.slot);
    if (button.hasAttribute('data-lock')) {
      const tag = key(kmTags[i]);
      if (kmLocks.has(tag)) kmLocks.delete(tag);
      else kmLocks.add(tag);
      if (kmSlot === i) kmSlot = null;
    } else kmSlot = kmSlot === i ? null : i;
    kmDraw();
    $('KmSelected').querySelector(button.hasAttribute('data-lock') ? '[data-lock="'+i+'"]' : '[data-slot="'+i+'"]').focus();
  };
  $('KmRows').onclick = e => {
    const tag = e.target.closest('[data-add]')?.dataset.add;
    if (!tag || kmTags.some(t=>key(t)===key(tag))) return;
    if (kmSlot !== null && !kmLocks.has(key(kmTags[kmSlot]))) kmTags[kmSlot] = tag;
    else if (kmTags.length < 13) kmTags.push(tag);
    if (!kmPool.has(key(tag))) kmPool.set(key(tag), {phrase:tag});
    kmSlot = null;
    kmDraw();
    $('KmHint').textContent = 'Selected “' + tag + '”. Apply changes to update your draft.';
  };
  $('KmCancel').onclick = () => $('Manager').close();
  $('KmApply').onclick = () => {
    const changed = JSON.stringify(kmTags) !== JSON.stringify(readCopy().tags);
    if (changed && settings().locked.includes('tags')) return showToast('Unlock tags before replacing them.',true);
    if (changed) rememberEdit();
    const previous = lockedTags;
    lockedTags = kmTags.filter(t=>kmLocks.has(key(t)));
    $('Manager').close();
    if (changed) {
      $('Tags').value = kmTags.join(', ');
      $('Tags').dispatchEvent(new Event('input'));
      showToast('Tags changed. Use Verify tags only to update eRank checks.');
      editingTags = false;
      toggle(false);
    } else if (JSON.stringify(previous) !== JSON.stringify(lockedTags)) {
      dirty = true;
      status();
      render();
    }
  };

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
      (run.click_count == null ? '' : run.click_count + '/13 reached 20 clicks. ') +
      escapeHtml(run.note || '') + ' ' +
      (run.competitors || []).map(o => escapeHtml(o.shop) + ' (' + o.tags.length + ' tags)').join(', ') +
      ' Related search · ' + escapeHtml([run.seed, run.secondary].filter(Boolean).join(' + ')) +
      Object.entries(run.clusters || {}).map(([group,term]) =>
        ' · ' + escapeHtml(group) + ' — ' + escapeHtml(term)).join('') +
      ' · ' + escapeHtml(run.date) + '</p><ul>' + run.rows.map(r => '<li>' + escapeHtml(r.phrase) +
        ' · ' + escapeHtml(r.checked_on ? r.searches : 'Unavailable') +
        (r.intent ? ' · ' + escapeHtml(r.intent) : '') +
        (used.has(key(r.phrase)) ? ' · Used' : '') + '</li>').join('') + '</ul></details>';
  }

  function opportunityTable(choices, tags, version) {
    if (!choices?.some(c => c.opportunity != null)) return '';
    const selected = new Set(tags.map(key));
    const rows = keywordMap();
    const list = [...choices].sort((a,b) => (b.opportunity ?? -1) - (a.opportunity ?? -1));
    const scored = list.filter(c => c.opportunity != null && selected.has(key(c.phrase))).length;
    return '<details class="ls-alternatives"><summary>Commercial opportunity · ' + scored + '/' + tags.length +
      ' selected tags scored</summary><p>' + (['V8','V9','V10','V11','V12','V13','V13.1'].includes(version) ?
        escapeHtml(version) + (version === 'V13.1' ? ' · Generic terms with 20+ clicks, 50%+ CTR and known competition under 1M get 85% demand weight. Other generic terms get 35%. Up to three per listing. Lower-click terms with 20+ searches and known competition below 150k get 10 extra portfolio points.' : version === 'V13' ? ' · Demand weights by fit — seller 100%, photo 85%, use 70%, broad 60%, generic 35% (up to three).' : '') + ' · Up to 40 points for fit, 10 for searches, 22 for clicks, 18 for CTR and 10 for lower competition. Low or unknown clicks reduce the CTR weight. Generic queries and repeated concepts lose portfolio points. ' :
        'Earlier scoring · Up to 40 points for relevance, 20 for searches, 15 for clicks, 10 for CTR and 15 for lower competition. ') +
      'Missing signals earn no points. &lt; 20 is a low evidence tier. ' +
      'No score means both searches and clicks are missing. Scores do not predict sales.</p>' +
      '<ul>' + list.map(c => {
        const row = rows.get(key(c.phrase));
        const excluded = c.decision === 'Skip' || ['Reject','Uncertain','Legacy'].includes(c.fit);
        const label = excluded ? 'Excluded' : c.opportunity == null ? 'No score' : c.opportunity + '/100';
        return '<li><strong>' + escapeHtml(c.phrase) + '</strong> · ' + escapeHtml(String(label)) +
          (selected.has(key(c.phrase)) ? ' · Used' : '') + '<p>' + escapeHtml(({Use:'Buyer context', Seller:'Confirmed product fact', Photo:'Visible feature'})[c.fit] || c.fit) +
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
      groups.map((group,i) => '<p><strong>' + (i ? 'History B' : 'History A') + '</strong> · ' +
        group.filter(t => selected.has(key(t))).length + '/13 retained<br>' +
        escapeHtml(group.join(', ')) + '</p>').join('') +
      '<p>Revised sets replace unavailable, duplicate or ineligible terms and restore missing intents. Identical sets are compared once.</p></details>';
  }

  function portfolioTable(portfolio, historical = false) {
    if (!portfolio) return '';
    const {sets, scores, votes, winners} = portfolio;
    const rows = keywordMap();
    const original = sets.Original;
    const option = portfolio.optimized || [];
    const orderEntries = Object.entries(portfolio.order_sets || {});
    const checks = Object.entries(portfolio.second_checks || {});
    const fitAudit = ['V12','V13','V13.1'].includes(portfolio.scoring_version) ?
      '<p>Reused ' + Number(portfolio.reused_fit || 0) + ' product assessments. Independent checks on ' +
      checks.length + ' previously selected high-click phrases.</p>' +
      (checks.length ? '<ul>' + checks.map(([t, result]) => '<li>' + escapeHtml(t) + ' · ' +
        escapeHtml(result) + ((portfolio.selected === 'Optimizer' ? option : sets[portfolio.selected] || []).includes(t) ? ' · Selected' : ' · Not selected') + '</li>').join('') + '</ul>' : '') : '';
    const stability = ['V11','V12','V13','V13.1'].includes(portfolio.scoring_version) ?
      '<details><summary>Three-order consensus · ' +
      option.filter(t => new Set(portfolio.order_labels?.[t] || []).size === 1).length +
      ' of ' + option.length + ' unanimous</summary><p>Stability contributes ' +
      Number(portfolio.stability_points || 0).toFixed(0) +
      ' points. Two per unanimous tag, plus one for each valid order portfolio containing it. ' +
      orderEntries.length + '/3 portfolios preserved all required intents and locks.</p>' +
      orderEntries.map(([name, tags]) => '<p>' + escapeHtml(name) + ' · ' +
        Number(portfolio.order_values[name]).toFixed(1) + ' pts<br>' + escapeHtml(tags.join(', ')) + '</p>').join('') +
      '<ul>' + option.map(t => '<li>' + escapeHtml(t) + ' · ' +
        escapeHtml((portfolio.order_labels?.[t] || []).join(' / ')) + '</li>').join('') + '</ul></details>' : '';
    const comparison = option.length ? fitAudit + '<p>' + (portfolio.recovered ? 'Recovered using verified history. ' : '') +
      (winners.Overall ? 'Decision 2 · ' + escapeHtml(winners.Overall) + ' (' +
      portfolio.values[winners.Overall].toFixed(1) + ' pts). ' : 'Only one distinct proposal. ') +
      'Highest score on the same sets · ' + Math.max(...Object.values(portfolio.values)).toFixed(1) +
      ' pts. Optimizer · ' + portfolio.optimized_value.toFixed(1) + ' pts (' +
      (portfolio.search_complete ? 'optimal for this score' : 'search limit reached') + ').</p>' +
      '<p><strong>Optimizer' + (portfolio.selected === 'Optimizer' ? ' · Selected' : '') +
      '</strong><br>' + escapeHtml(option.join(', ')) + '</p>' + stability : '';
    if (!winners.Overall) return '<details><summary>Tag portfolio</summary>' + comparison + '</details>';
    const items = Object.entries(sets).map(([name, tags]) => {
      const added = tags.filter(t => !original.includes(t));
      const removed = original.filter(t => !tags.includes(t));
      const measured = tags.filter(t => /^(?:[\d,]+|<\s*20)$/.test(rows.get(key(t))?.searches || '')).length;
      return '<li><strong>' + escapeHtml(name) + (name === (portfolio.selected || winners.Overall) ? ' · Selected' : '') +
        '</strong>' + (name === portfolio.baseline ? ' · Best eligible history' : '') +
        (portfolio.values?.[name] != null ? ' · ' + portfolio.values[name].toFixed(1) + ' pts' : '') +
        ' · ' + (100 * scores.Overall[name]).toFixed(1) + '% preference · ' + measured +
        '/13 with search data<p>' + (added.length ? 'Added · ' + escapeHtml(added.join(', ')) +
        '<br>Removed · ' + escapeHtml(removed.join(', ')) : escapeHtml(tags.join(', '))) + '</p></li>';
    }).join('');
    return '<details><summary>Tag portfolio · Decision 2' + (historical ? ' · Before editing' : '') + '</summary>' +
      comparison + (portfolio.selected ? '<p>Selected · ' + escapeHtml(portfolio.selected) +
        '. Points reflect fit, demand, opportunity, shop support and distinct intents, discounted for overlap. ' +
        (portfolio.baseline ? 'The strongest eligible historical set is the minimum score.' :
          'No unchanged historical set qualified.') + '</p>' : '') +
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
    const lost = lockedTags.filter(tag => !duplicates.has(key(tag)));
    if (lost.length) issues.push('Restore locked tags or undo your edit and unlock in Keyword Manager: ' + lost.join(', '));
    $('KmOpen').textContent = 'Keyword Manager' + (lockedTags.length ? ' · ' + lockedTags.length + ' locked' : '');
    $('TagError').textContent = issues.join(' ');
    $('TagCount').textContent = copy.tags.length + ' / 13';
    $('Verification').hidden = !copy.tags.length;
    const report = coverage(copy.tags);
    const checks = keywordMap();
    const savedCount = copy.tags.filter(tag => checks.get(key(tag))?.checked_on).length;
    const dates = [...new Set(copy.tags.map(tag => checks.get(key(tag))?.checked_on).filter(Boolean))].sort();
    $('Coverage').textContent = [
      savedCount + '/' + copy.tags.length + ' saved checks' + (dates.length ? ' · ' + dates.join(', ') : ''),
      report.label + (report.missing.length ? ' · ' + report.missing.length + ' need checking' : ''),
    ].join(' | ');
    $('Measure').disabled = !catalog.erank || !!issues.length || !copy.tags.length;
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
    $('QuickObservations').replaceChildren();
    $('Rendered').replaceChildren();
    presetView();
    const selected = photos.map((p, i) =>
      '<button data-photo="' + i + '" aria-label="Show reference ' + (i+1) + ' first"><img src="/api/outputs/' +
      encodeURIComponent(p) + '" alt="Product reference ' + (i+1) + '"></button>');
    $('Pictures').innerHTML = !photos.length ? '' :
      '<img class="ls-main-photo" src="/api/outputs/' + encodeURIComponent(photos[0]) + '" alt="Product reference">' +
      '<div class="ls-row"><span>Reference 1 of ' + photos.length + '</span><button class="text-btn" data-remove>Remove photo</button></div>' +
      (selected.length > 1 ? '<div class="ls-strip">' + selected.join('') + '</div>' : '');
    $('PhotoOption').hidden = !photos.length;
    $('AddSelection').hidden = ![...state.selectedIds].some(p => !photos.includes(p));
    if (missing) {
      const note = document.createElement('p');
      note.textContent = missing + ' analysis reference(s) are unavailable. Saving keeps the remaining references.';
      $('Pictures').prepend(note);
    }
  }

  function addPhotos(ids) {
    const all = [...new Set([...photos, ...ids])];
    if (all.length > 20) throw new Error('Choose up to 20 photos.');
    if (all.length === photos.length) return;
    sellerPrompts = [];
    photos = all;
    if (evidence.ideas?.length) stale = evidence.needs_review = true;
    acceptedReview = null;
    $('Audit').hidden = true;
    $('UsePhotos').checked = false;
    pictures();
    change('analysis references');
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
    void refreshEtsy();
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
      'eRank is not connected. Import a dossier or draft from seller facts with AI.';
    $('ReverseOption').hidden = !catalog.scrapier;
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
      'Only include photos you want to send to the selected model.';
    $('Write').textContent = evidence.keywords.length ? 'Draft with saved research' : 'Draft from facts';
    $('Meta').textContent = 'Etsy US · English  /  ' + evidence.source +
      (evidence.date ? ' · ' + evidence.date : '') + (stale ? ' · Check research against edited facts' : '');
  }

  let etsy = {}, savedEtsy = null, etsyOptions = null, candidateReview = null;
  const profileNames = {category:'Category', shipping:'Shipping', processing:'Processing', returns:'Returns'};

  async function sellerRequest(path, data) {
    const res = await fetch('/api/etsy/' + path, data === undefined ? {cache:'no-store'} : {
      method:'POST', cache:'no-store',
      headers:{'Content-Type':'application/json', 'X-Etsy-CSRF':etsy.csrf || ''},
      body:JSON.stringify(data),
    });
    const result = await res.json();
    if (!res.ok) throw new Error(typeof result.detail === 'string' ? result.detail : 'Check Etsy access.');
    return result;
  }

  async function refreshEtsy() {
    try { etsy = await sellerRequest('status'); } catch { etsy = {}; }
    $('EtsyState').textContent = etsy.connected ?
      [etsy.name, 'Shop ' + etsy.shop, etsy.language, etsy.currency,
        etsy.writable ? 'Simulated private drafts' : 'Read only', 'Checked ' + etsy.checked_at].join(' · ') :
      etsy.configured ? 'Owner sign-in required for the Etsy rehearsal.' : 'Etsy shop access is disabled.';
    $('EtsyConnect').hidden = !etsy.configured || (etsy.connected && etsy.writable);
    $('EtsyDisconnect').hidden = $('Profiles').hidden = !etsy.connected;
    if (!etsy.connected) {
      clearProfilePicker();
      $('EtsyCandidateReview').hidden = true;
    }
    if (initialized) preview();
  }

  function clearProfilePicker() {
    etsyOptions = null;
    $('EtsyProfiles').hidden = true;
    for (const label of $('Offer').querySelectorAll('[data-etsy-manual]')) label.hidden = false;
    $('EtsyAttributes').replaceChildren();
  }

  function currentProfile() {
    if (!etsyOptions) return savedEtsy;
    const result = Object.fromEntries(['shop','language','currency'].map(k => [k, etsyOptions[k]]));
    for (const [key, label] of Object.entries(profileNames)) {
      const selected = $('Etsy' + label).value;
      if (!selected) return null;
      result[key] = {id:selected, label:etsyOptions[key][selected]};
    }
    result.attributes = [...$('EtsyAttributes').querySelectorAll('select')].flatMap(select => {
      const values = [...select.selectedOptions].filter(o => o.value);
      if (!values.length) return [];
      const scales = new Set(values.map(o => o.dataset.scale || ''));
      if (scales.size > 1) throw new Error('Choose attribute values on one scale.');
      return [{id:select.dataset.property, label:select.dataset.label,
        scale_id:values[0].dataset.scale || null, values:values.map(o => ({id:o.value,label:o.text}))}];
    });
    result.partners = savedEtsy?.partners || [];
    return result;
  }

  function showProfiles(data, previous) {
    etsyOptions = data;
    $('EtsyProfiles').hidden = false;
    for (const label of $('Offer').querySelectorAll('[data-etsy-manual]')) label.hidden = true;
    $('ProfilesInfo').textContent = [etsy.name, data.language, data.currency, 'Checked ' + data.checked_at].join(' · ');
    for (const [key, label] of Object.entries(profileNames)) {
      const select = $('Etsy' + label);
      const wanted = previous?.shop === data.shop ? previous?.[key]?.id || '' : '';
      options(select, [['Choose ' + label.toLowerCase(),''], ...Object.entries(data[key]).map(([id,text]) => [text,id])]);
      select.value = data[key][wanted] ? wanted : '';
    }
    const partners = Object.values(data.partners);
    $('EtsyPartners').textContent = partners.length ?
      'Production partner choices require manual Etsy review. ' + partners.join(', ') : '';
    const controls = [];
    for (const [property, schema] of Object.entries(data.properties)) {
      const label = document.createElement('label');
      const select = document.createElement('select');
      select.dataset.property = property;
      select.dataset.label = schema.label;
      select.multiple = schema.multiple;
      select.required = schema.required;
      select.disabled = !schema.attribute || !Object.keys(schema.values).length;
      label.textContent = schema.label + (schema.required ? ' (required)' : '') +
        (select.disabled ? ' · Requires manual review' : '');
      const saved = previous?.category?.id === $('EtsyCategory').value ?
        previous.attributes?.find(row => row.id === property)?.values || [] : [];
      if (!select.multiple) select.add(new Option('Choose…',''));
      for (const [id, value] of Object.entries(schema.values)) {
        const option = new Option(value.label, id);
        option.dataset.scale = value.scale_id || '';
        option.selected = saved.some(row => row.id === id);
        select.add(option);
      }
      label.append(select);
      controls.push(label);
    }
    $('EtsyAttributes').replaceChildren(...controls);
  }

  $('EtsyDisconnect').onclick = async () => {
    try { await sellerRequest('disconnect',{}); await refreshEtsy(); }
    catch (err) { $('EtsyState').textContent = err.message; }
  };
  $('Profiles').onclick = () => run('Loading Etsy profiles…', async () => {
    const previous = currentProfile();
    const category = previous?.shop === etsy.shop ? previous.category.id : null;
    let data = await sellerRequest('profiles', {});
    if (category && data.category[category]) data = await sellerRequest('profiles',{category});
    showProfiles(data, previous);
    const suggested = {maker:['i_did','collective'], made:['2020_2026','made_to_order']};
    for (const [field, values] of Object.entries(suggested)) {
      const input = offerInputs.find(el => el.name === field);
      const list = input.list || document.createElement('datalist');
      list.id = 'etsy-' + field;
      list.hidden = true;
      list.replaceChildren(...values.map(value => new Option(value,value)));
      input.after(list);
      input.setAttribute('list',list.id);
    }
  });
  $('EtsyCategory').onchange = () => run('Checking Etsy attributes…', async () => {
    const category = $('EtsyCategory').value || null;
    const data = await sellerRequest('profiles', {category});
    const current = {shop:etsy.shop, category:{id:category}};
    for (const [key, label] of Object.entries(profileNames)) current[key] = {id:$('Etsy' + label).value};
    showProfiles(data, current);
    preview();
  });

  function showReceipt(receipt) {
    candidateReview = receipt.candidates?.length ? {id, revision:receipt.revision} : null;
    $('EtsyCandidateReview').hidden = !candidateReview;
    if (candidateReview) options($('EtsyCandidate'), [['Choose a reviewed ID',''],
      ...receipt.candidates.map(candidate => [candidate,candidate])]);
    const pieces = receipt.status ? [receipt.status.replaceAll('_',' '), 'v' + receipt.revision] : [];
    if (receipt.remote_id) pieces.push('Etsy ID ' + receipt.remote_id);
    if (receipt.checked_at) pieces.push('Last verified v' + receipt.verified_revision + ' at ' + receipt.checked_at);
    if (receipt.observed_at) pieces.push('Checked ' + receipt.observed_at);
    if (receipt.differences?.length) pieces.push('Changes: ' + receipt.differences.join(', '));
    if (receipt.candidates?.length) pieces.push('Possible matches: ' + receipt.candidates.join(', '));
    if (receipt.next_eligible_at) pieces.push('Check again after ' + receipt.next_eligible_at);
    if (receipt.reason) pieces.push(receipt.reason);
    if (receipt.next_action === 'manual_review') pieces.push('Manual review required.');
    if (receipt.resume_possible) pieces.push('Ready for a resume review.');
    $('Receipt').dataset.verified = String(receipt.status === 'verified' &&
      !receipt.differences?.length && (!receipt.next_action || ['verified','reconcile'].includes(receipt.next_action)));
    $('Receipt').textContent = pieces.join(' · ') || 'No Etsy attempt for this product.';
  }

  $('InspectDraft').onclick = () => run('Reading Etsy draft status…', async () => {
    const previous = await sellerRequest(id + '/receipt',{});
    showReceipt(previous);
    if (previous.operation && previous.status !== 'running') showReceipt(await sellerRequest(id + '/reconcile',{}));
  });

  $('BindDraft').onclick = () => run('Verifying Etsy draft identity…', async () => {
    if (candidateReview?.id !== id || !$('EtsyCandidate').value) throw new Error('Check the current draft and select an ID.');
    const remoteId = $('EtsyCandidate').value;
    if (!confirm('Confirm independently that Etsy draft ' + remoteId + ' belongs to this product in ' +
        etsy.name + '. Bind it to the existing Studio attempt?')) return;
    const result = await sellerRequest(id + '/bind',{
      revision:candidateReview.revision, remote_id:remoteId, confirm_shop:etsy.shop, confirm_binding:true,
    });
    showReceipt(result);
  });

  $('SendDraft').onclick = () => run('Checking private draft…', async () => {
    if (simulation || archived || !etsy.writable || !$('Reviewed').checked) throw new Error('Review a genuine product first.');
    if ((dirty || !id) && !(await save())) return;
    const path = id + '/';
    const previous = await sellerRequest(path+'receipt',{});
    let resume = false;
    if (previous.status && previous.status !== 'verified') {
      showReceipt(previous);
      if (!previous.operation || previous.status === 'running') return;
      const check = await sellerRequest(path+'reconcile',{});
      showReceipt(check);
      if (!check.resume_possible) return;
      resume = true;
    }
    let review = await sellerRequest(path+'preflight',{revision, resume});
    if (review.differences.length) {
      if (!confirm('Replace the reviewed Etsy fields in draft ' + review.remote_id + '? Changes: ' +
                   review.differences.join(', '))) return;
      review = await sellerRequest(path+'preflight',{revision, resume, resolve_drift:true});
    }
    const action = {create:'Create', update:'Update', resume:'Resume'}[review.action];
    if (!review.fingerprint || !confirm(action + ' the private Etsy draft rehearsal for ' + etsy.name +
        ' (' + review.shop + '), v' + review.revision + ', ' + review.photo_count + ' photos, ' +
        review.currency + ' ' + review.price + ' × ' + review.quantity +
        (review.differences.length ? '. Replace these Etsy changes: ' + review.differences.join(', ') : '') + '?')) return;
    try {
      const result = await sellerRequest(path+'draft',{
        revision, confirm_shop:etsy.shop, confirm_draft:true,
        fingerprint:review.fingerprint, request_id:crypto.randomUUID(),
      });
      await refresh().catch(() => {});
      showReceipt(result);
    } catch (err) {
      const last = await sellerRequest(path+'receipt',{}).catch(() => null);
      await refresh().catch(() => {});
      if (last) showReceipt(last);
      throw err;
    }
  });

  // Keep buyer ordering separate from the assistant's analysis references.
  let buyer = [], selected = 0, undo = null, archived = false, simulation = false, fixture = false;
  let gallery = [], stage = 'facts', drag = null;
  const offerInputs = [...$('Offer').querySelectorAll('[name]')];
  const offerValues = () => Object.fromEntries(offerInputs.map(el => {
    const label = profileNames[el.name];
    if (!label) return [el.name, el.value.trim()];
    const chosen = etsyOptions ? etsyOptions[el.name][$('Etsy' + label).value] : savedEtsy?.[el.name]?.label;
    return [el.name, chosen || el.value.trim()];
  }));
  function setOffer(data = {}) {
    clearProfilePicker();
    savedEtsy = data.etsy || null;
    for (const el of offerInputs) el.value = savedEtsy?.[el.name]?.label || data[el.name] ||
      (el.name === 'currency' ? 'USD' : '');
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
    showSavedReceipt();
    showStage(stage);
  }
  function showSavedReceipt() {
    const receipt = catalog?.drafts.find(row => row.id === id)?.receipt;
    $('Receipt').textContent = receipt
      ? (receipt.status === 'verified' && receipt.revision === revision ? 'Private draft verified' : 'Check Etsy before another write') +
        ' · v' + receipt.revision + ' · ' + (receipt.remote_id || 'Remote ID unknown')
      : '';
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
  const statusLabels = {
    facts:'Incomplete facts', images:'Images to review', copy:'Incomplete copy', offer:'Incomplete offer',
    review:'Ready for review', local:'Local review complete', private:'Private draft', reconcile:'Needs reconciliation',
  };
  const pageSize = 25;
  let catalogPage = 0;
  const isDemo = row => !!(row.simulation || row.sku === 'TEST-ELEPHANT');
  const catalogScope = () => $('CatalogScope')?.value || ($('Archived')?.checked ? 'archive' : 'stock');
  const rowScope = row => row.archived ? 'archive' : isDemo(row) ? 'demo' : 'stock';
  const draftUrl = draftId => '#products/photos/' + encodeURIComponent(draftId);

  function setScope(scope) {
    if ($('CatalogScope')) {
      $('CatalogScope').value = scope;
      $('CatalogFilter').value = '';
    } else if ($('Archived')) $('Archived').checked = scope === 'archive';
    catalogPage = 0;
  }

  function drawCatalog() {
    if (!catalog) return;
    const q = key($('Find').value);
    const scope = catalogScope(), filter = $('CatalogFilter')?.value;
    const rows = catalog.drafts.filter(d => {
      const statuses = d.statuses || [];
      const search = [d.name, d.sku, scope === 'demo' ? 'simulation rehearsal' : scope === 'archive' ? 'archived' : 'product',
        ...statuses.map(status => statusLabels[status])].filter(Boolean).join(' ');
      return rowScope(d) === scope && (!filter || statuses.includes(filter)) && key(search).includes(q);
    });
    const pages = Math.ceil(rows.length / pageSize);
    catalogPage = Math.min(catalogPage, Math.max(0, pages - 1));
    const start = catalogPage * pageSize;
    if ($('CatalogCount')) {
      $('CatalogCount').textContent = rows.length
        ? (start + 1) + '–' + Math.min(start + pageSize, rows.length) + ' of ' + rows.length : '0 matches';
      $('CatalogPages').hidden = pages < 2;
      $('CatalogPrev').disabled = catalogPage === 0;
      $('CatalogNext').disabled = catalogPage + 1 >= pages;
    }
    $('Products').innerHTML = rows.slice(start, start + pageSize).map(d => {
      const {price, currency, quantity} = d.offer || {};
      const date = new Date(d.saved_at);
      const stamp = Number.isFinite(date.valueOf()) ? date.toLocaleString() : '';
      const labels = [...(isDemo(d) ? [d.reference ? 'Rehearsal reference' : 'Simulation'] : []),
        ...(d.statuses || []).map(status => statusLabels[status])].filter(Boolean).join(' · ');
      return `<article class="ls-product-row"><a href="${draftUrl(d.id)}" data-product="${escapeHtml(d.id)}"
        ${id === d.id ? 'aria-current="true"' : ''}>${d.cover ? thumb(d.cover) : '<span class="ls-no-cover">No cover</span>'}
        <div><strong dir="auto">${escapeHtml(d.name)}</strong><small>${escapeHtml(d.sku || 'No SKU')} · v${d.revision}</small>
        ${stamp ? `<small><time datetime="${escapeHtml(d.saved_at)}">${escapeHtml(stamp)}</time></small>` : ''}
        <small>${escapeHtml(labels || 'Studio draft')}</small>
        <small>${price ? escapeHtml([currency, price].filter(Boolean).join(' ')) : 'Price pending'} · Qty ${escapeHtml(quantity || '—')}</small>
        ${d.selected_count == null ? '' : `<small>${d.selected_count} selected · ${d.approved_count} approved</small>`}</div></a>
        ${d.first_blocker ? `<button class="text-btn" data-product="${escapeHtml(d.id)}" data-field="${escapeHtml(d.first_blocker.field)}">
          ${escapeHtml(d.first_blocker.message)}</button>` : ''}</article>`;
    }).join('') || '<p>No matching products.</p>';
  }

  function filterCatalog() { catalogPage = 0; drawCatalog(); }
  $('Find').oninput = filterCatalog;
  if ($('Archived')) $('Archived').onchange = filterCatalog;
  if ($('CatalogScope')) {
    $('CatalogScope').onchange = () => setScopeAndDraw($('CatalogScope').value);
    $('CatalogFilter').onchange = filterCatalog;
    $('CatalogPrev').onclick = () => { catalogPage--; drawCatalog(); };
    $('CatalogNext').onclick = () => { catalogPage++; drawCatalog(); };
  }
  function setScopeAndDraw(scope) { setScope(scope); drawCatalog(); }
  $('Products').onclick = e => {
    const row = e.target.closest('[data-product]');
    if (!row || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) return;
    e.preventDefault();
    const {product, field} = row.dataset;
    if (product === id && dirty) {
      if (field) focusField(field);
      return;
    }
    if (!canReplace()) return;
    run('Opening…', async () => {
      fill(await api('/' + product), product);
      return field || 'photos.heading';
    });
  };
  $('Create').onclick = () => {
    if (busy || !canReplace()) return;
    fill();
    focusField('name');
  };
  $('Archive').onclick = () => {
    if (!confirm((archived ? 'Restore' : 'Archive') + ' this product' + (dirty ? ' and save the pending edits' : '') + '?')) return;
    run('Saving…', async () => {
      const next = !archived;
      if (await save({archived:next})) setScopeAndDraw(next ? 'archive' : simulation ? 'demo' : 'stock');
    });
  };

  function focusField(field) {
    const [root, part] = field.split('.');
    const facts = {name:'Name', sku:'Sku', facts:'Facts', contents:'Contents', photo_ids:'Pictures', fact_sheet:'OpenSheet'};
    const copy = {title:'Title', tags:'Tags', description:'Description'};
    let target;
    if (root === 'buyer_photos' || root === 'photos') {
      showStage('photos');
      if (part && buyer[Number(part)]) {
        selected = Number(part);
        drawBuyer();
        target = $('Order').querySelector('[data-pos="' + Number(part) + '"] button');
      }
      target ||= root === 'photos' ? $('ProductTitle') : $('Pick');
    } else if (root === 'receipt' || (root === 'offer' && part === 'reviewed')) {
      showStage('review');
      target = root === 'receipt' ? $('Receipt') : $('Reviewed');
    } else if (root === 'offer') {
      showStage('offer');
      target = offerInputs.find(input => input.name === part) || $('Offer');
    } else if (root === 'fields' || root === 'description_sections') {
      showStage('copy');
      if (part === 'tags') { editingTags = true; render(); }
      target = $(copy[part] || 'Description');
    } else {
      showStage('facts');
      $('Intake').open = true;
      target = $(facts[root] || 'Name');
    }
    if (!target.matches('button,input,textarea,select,[tabindex]')) target.tabIndex = -1;
    target.focus({preventScroll:true});
    target.scrollIntoView({block:'center'});
  }

  function drawBuyer() {
    $('ProductTitle').textContent = $('Name').value || 'New product';
    $('OfferProduct').textContent = [$('Name').value, $('Sku').value, simulation ? 'Simulation' : 'Studio draft'].filter(Boolean).join(' · ');
    $('ProductInfo').textContent = [$('Sku').value, simulation ? 'Simulation · Saves separately from the reference' : 'Studio draft'].filter(Boolean).join(' · ');
    $('Archive').hidden = !id || fixture;
    $('Archive').textContent = archived ? 'Restore' : 'Archive';
    const slot = buyer[selected];
    $('Slots').textContent = buyer.length + ' / 20';
    $('Hero').innerHTML = slot ? thumb(slot.available === false ? null : slot.image_id, slot.alt) : '<p>Choose the photos buyers will see.</p>';
    $('Alt').value = slot?.alt || '';
    $('Alt').disabled = !slot;
    $('AltCount').textContent = count($('Alt').value) + ' / 500';
    $('Attest').hidden = slot?.operation !== 'upload';
    $('Original').checked = !!slot?.original;
    $('Undo').disabled = !undo;
    if ($('ImageIssue')) {
      $('ImageIssue').textContent = slot && (!slot.image_id || slot.available === false)
        ? 'Missing buyer photo ' + (selected + 1) + '. Remove it and choose a replacement.'
        : slot?.review_status === 'rejected' ? 'Rejected by the team: ' + slot.image_id + '. Remove it or review it in Gallery & Team.' : '';
    }
    $('Order').innerHTML = buyer.map((p,i) => `<div draggable="true" data-pos="${i}" class="${i === selected ? 'current' : ''}">
      <button data-action="select">${thumb(p.available === false ? null : p.image_id)}<div>${i+1} · ${i ? 'Photo' : 'Cover'}<small>${escapeHtml(p.available === false ? 'Missing' : p.review_status || 'Missing')}</small></div></button>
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
    change('buyer photos');
    drawBuyer();
  }
  $('Undo').onclick = () => {
    ({buyer, selected} = undo);
    undo = null;
    change('buyer photos');
    drawBuyer();
  };
  $('Order').onclick = e => {
    const button = e.target.closest('[data-action]');
    if (!button) return;
    const i = Number(button.closest('[data-pos]').dataset.pos);
    const action = button.dataset.action;
    if (action === 'select') { selected = i; drawBuyer(); }
    else movePhoto(i, {cover:0, up:i-1, down:i+1, remove:-1}[action]);
    const row = $('Order').querySelector('[data-pos="' + selected + '"]');
    const next = row?.querySelector('[data-action="' + action + '"]:not([disabled],[hidden])');
    (next || row?.querySelector('[data-action="select"]') || $('Pick')).focus();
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
    change('photo alt text');
  };
  $('Original').onchange = () => { buyer[selected].original = $('Original').checked; change('unedited photo identification'); };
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
      change('buyer photos');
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
      change('buyer photos');
    }
    drawChoices();
    $('Choices').querySelector('[data-index="' + button.dataset.index + '"]')?.focus();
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
    $('InspectDraft').hidden = !etsy.connected || !id || simulation;
    $('Destination').textContent = simulation ? 'Simulation only · Pending approvals are allowed for rehearsal. Nothing will be sent.' :
      etsy.connected ? etsy.name+' · '+etsy.shop+(etsy.writable ? ' · Private draft rehearsal' : ' · Read only') :
      'Etsy shop access is disabled.';
    $('Terms').innerHTML = Object.entries({SKU:$('Sku').value,...offer}).map(([k,v]) =>
      '<dt>'+escapeHtml(k)+'</dt><dd>'+escapeHtml(v || 'Missing')+'</dd>').join('');
    const problems = reviewIssues();
    const links = problems.map(problem => {
      const button = document.createElement('button');
      button.className = 'text-btn';
      button.textContent = problem.message;
      button.onclick = () => focusField(problem.field);
      return button;
    });
    $('MissingOffer').replaceChildren(...links);
    $('MissingOffer').hidden = !links.length;
    $('CheckPhotos').textContent = buyer.length + ' photos · ' + buyer.filter(p => p.review_status === 'approved').length + ' approved · ' +
      (buyer.some(p => p.original) ? 'Original identified' : 'Identify an original under Photos');
  }
  function reviewIssues() {
    const problems = [];
    const add = (field, message) => problems.push({field, message});
    if (!$('Sku').value.trim()) add('sku', 'Enter a SKU');
    if ($('Contents').value === 'unsure') add('contents', 'Confirm what ships');
    if (!$('Facts').value.trim() && !factSheet.some(row => row.status === 'confirmed')) add('facts', 'Add confirmed product facts');
    buyer.forEach((photo, i) => {
      if (!photo.image_id || photo.available === false) add('buyer_photos.' + i, 'Replace missing photo ' + (i + 1));
      else if (photo.review_status !== 'approved' && !(simulation && photo.review_status === 'pending')) {
        add('buyer_photos.' + i, 'Approve or replace photo ' + (i + 1));
      }
    });
    if (!buyer.some(p => p.original && p.image_id && p.available !== false)) add('buyer_photos', 'Identify an unedited seller photo');
    const selectedOffer = offerValues();
    const bound = catalog?.drafts.find(row => row.id === id)?.receipt?.remote_id;
    for (const input of offerInputs) {
      const value = selectedOffer[input.name];
      if (!value || ((input.name === 'price' || (input.name === 'quantity' && !bound)) && Number(value) <= 0)) {
        const label = input.closest('label')?.firstChild.textContent.trim() || input.name;
        add('offer.' + input.name, 'Check ' + label.toLowerCase());
      }
    }
    const copy = readCopy();
    if (!copy.title) add('fields.title', 'Add a title');
    if (!copy.description) add('fields.description', 'Add a description');
    return problems;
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
  $('Offer').oninput = e => {
    if (e.target.name in profileNames) {
      savedEtsy = null;
      clearProfilePicker();
    }
    change(e.target.closest('label')?.firstChild.textContent.trim().toLowerCase() || 'offer');
    preview();
  };
  $('Demo').onclick = () => {
    if (!confirm('Replace the offer with sample values and save as a separate simulation?')) return;
    if (!fixture) { id = ''; initialSaveId = ''; storedVersion = revision = 0; $('Draft').value = ''; $('Version').hidden = true; }
    simulation = true;
    setOffer({price:'48.00',currency:'USD',quantity:'1',category:'Figurines',shipping:'Thailand · sample',
      processing:'1–3 business days',returns:'Sample · 30 days',maker:'Shop member (sample)',made:'2026 (sample)',renewal:'Manual'});
    change();
    drawBuyer();
    preview();
  };
  $('Reviewed').onchange = () => {
    if ($('Reviewed').checked) {
      const problems = reviewIssues();
      if (problems.length) {
        $('Reviewed').checked = false;
        error('Resolve these fields before confirming review.', problems);
        focusField(problems[0].field);
        return;
      }
      reviewReset = [];
    }
    error();
    dirty = true;
    showSavedReceipt();
    status();
  };
  $('Pack').onclick = () => run('Preparing ZIP…', async () => {
    if ((dirty || !id) && !(await save())) return;
    const res = await fetch('/api/listings/'+id+'/pack?revision='+revision);
    if (!res.ok) throw requestError((await res.json().catch(() => ({}))).detail);
    const link = document.createElement('a');
    link.href = URL.createObjectURL(await res.blob());
    const packName = res.headers.get('Content-Disposition')?.match(/filename="([^"]+)"/)?.[1];
    link.download = packName?.includes('-' + id + '-') ? packName : downloadStem() + '.zip';
    workspace.append(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(link.href), 30000);
  });
  $('Rehearse').onclick = () => run('Checking draft…', async () => {
    if ((dirty || !id) && !(await save())) return;
    const result = await api('/'+id+'/rehearse?revision='+revision,{});
    $('Receipt').textContent = result.status + ' · v' + revision + ' · ' + result.photos + ' photos · ' + result.tags + ' tags. No Etsy draft was created.';
  });


  function fill(draft = {}, draftId = '', head = 0) {
    id = draftId;
    storedVersion = draft.revision || 0;
    revision = head || storedVersion;
    initialSaveId = '';
    conflict = null;
    reviewReset = [...(draft.review_reset || [])];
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
    $('Contents').value = draft.contents || 'unsure';
    $('Sku').value = draft.sku || '';
    $('Seed').value = draft.evidence?.source === 'eRank' ? active : '';
    $('Links').value = '';
    $('Prefix').value = evidence.autocomplete_seed || '';
    $('PrefixOption').hidden = true;
    $('UsePhotos').checked = $('Autocomplete').checked = false;
    $('Title').value = draft.fields?.title || '';
    $('Description').value = draft.fields?.description || '';
    lockedTags = draft.locked_tags || [];
    $('Tags').value = (draft.fields?.tags || []).join(', ');
    initEditor(draft.editor || {});
    editingTags = !$('Tags').value;
    $('Intake').open = !draft.fields?.title;
    $('Audit').open = $('Review').open = $('Offers').open = false;
    $('SearchOptions').open = catalog.connect && !catalog.erank;
    error();
    pictures();
    review();
    toggle(false);
    loadBuilder(draft);
    if (storedVersion < revision) {
      $('Reviewed').checked = false;
      reviewReset.push('restored version');
    }
    status();
    workspace.scrollTop = 0;
  }

  let gallerySelection = null;
  function chooseGalleryProduct(ids, items) {
    const skuKeys = new Set(items.map(item => key(item?.product_id || '')));
    const oneSku = skuKeys.size === 1 && !skuKeys.has('');
    const sku = oneSku ? items[0].product_id : '';
    const available = catalog.drafts.filter(row => !row.archived && !row.reference &&
      !(row.sku === 'TEST-ELEPHANT' && !row.simulation));
    const matches = available.filter(row => key(row.sku || '') && skuKeys.has(key(row.sku)));
    const others = available.filter(row => !matches.includes(row));
    gallerySelection = {ids, sku};
    $('GallerySelection').textContent = ids.length + ' analysis reference(s) · ' +
      [...new Set(items.map(item => item?.product_id || 'No SKU'))].join(' · ');
    options($('LinkTarget'), [['Choose a product or create a draft', ''],
      ...[...matches, ...others].map(row => [row.name + ' · ' + (row.sku || 'No SKU') + ' · v' + row.revision +
        (matches.includes(row) ? ' · Matching SKU' : '') + (isDemo(row) ? ' · Simulation' : ''), row.id]),
      ['Create new product' + (sku ? ' · ' + sku : ''), 'new']]);
    const selectionNote = !oneSku
      ? 'The selection has mixed or missing SKUs. A new product starts without a SKU.'
      : 'Buyer photos keep their existing order.';
    $('LinkHint').textContent = selectionNote + (matches.length > 1
      ? ' Several products match. Check the name and revision before linking.'
      : ' Choose where to link the references.');
    $('LinkApply').disabled = true;
    $('GalleryLink').showModal();
  }
  if ($('GalleryLink')) {
    $('LinkCancel').onclick = () => $('GalleryLink').close();
    $('LinkTarget').onchange = () => { $('LinkApply').disabled = !$('LinkTarget').value; };
    $('LinkApply').onclick = () => {
      const target = $('LinkTarget').value;
      if (!target || !gallerySelection || (target !== id && !canReplace())) return;
      const selection = gallerySelection;
      $('GalleryLink').close();
      run('Linking gallery photos…', async () => {
        if (target === 'new') {
          fill({sku:selection.sku, photo_ids:selection.ids});
          change('analysis references');
          return 'name';
        }
        const draft = target === id ? null : await api('/' + target);
        if (new Set([...(draft ? draft.photo_ids || [] : photos), ...selection.ids]).size > 20) {
          throw new Error('This product would exceed 20 analysis references.');
        }
        if (draft) fill(draft, target);
        addPhotos(selection.ids);
        showStage('facts');
      });
    };
    $('GalleryLink').onclose = () => { gallerySelection = null; };
  }

  async function open(fromGallery = false, next = 'facts', draftId = '') {
    if (busy || (draftId && draftId !== id && !canReplace())) return false;
    const selection = fromGallery ? [...state.selectedIds] : [];
    const items = selection.map(photo => state.galleryItems.find(item => item.image_id === photo));
    setViewMode('listing');
    await run('Opening…', async () => {
      await refresh();
      if (draftId || !initialized) {
        const row = draftId ? catalog.drafts.find(d => d.id === draftId) : catalog.drafts.find(d => rowScope(d) === 'stock');
        if (draftId && !row) throw new Error('This saved product could not be found.');
        if (row && (!initialized || row.id !== id)) {
          setScope(rowScope(row));
          fill(await api('/' + row.id), row.id);
        } else if (!initialized) fill();
      } else pictures();
      showStage(next);
      if (fromGallery) {
        if (!selection.length || selection.length > 20) throw new Error('Select 1–20 gallery photos.');
        if (!$('GalleryLink')) throw new Error('Open a product and use the selected photos from Product facts.');
        chooseGalleryProduct(selection, items);
      }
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
    editorCoverage();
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
    $('Intents').innerHTML = opportunityTable(acceptedReview?.choices, copy.tags, acceptedReview?.portfolio?.scoring_version) +
      adaptiveTable(copy.tags) + historyTable(copy.tags) + portfolioTable(acceptedReview?.portfolio, !!acceptedReview?.title_sources?.length) +
      intentTable(acceptedReview?.choices, copy.tags, acceptedReview?.photo_count);
    $('Intents').querySelectorAll('details').forEach((d,i) => d.open = !!intentsOpen[i]);
    const alternativesOpen = $('Alternatives').querySelector('details')?.open;
    $('Alternatives').innerHTML = alternativeTable(copy.tags);
    if (alternativesOpen && $('Alternatives').firstChild) $('Alternatives').firstChild.open = true;
    $('EvidenceSource').textContent = evidence.source + ' · ' + evidence.keywords.length +
      ' keywords · ' + evidence.offers.filter(o => !o.exclusion).length + '/' + evidence.offers.length +
      ' comparable offers · ' + evidence.keywords.filter(r => r.source === 'Reverse demand').length +
      ' reverse-demand checks. ' +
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
        const extra = await api('/research', {tags: before.tags, evidence, reverse:true, scrapier:$('Reverse').checked});
        if (extra) {
          evidence.adaptive = extra;
          change();
          render();
        }
      } catch (err) {
        error('Adaptive research unavailable. Continuing with verified tags. ' + err.message);
      }
    }
    progress('Reviewing the listing…');
    const request = {...product, editor:settings(), review_id:id || (initialSaveId ||= crypto.randomUUID()), current: before, target: 'review', optimize: $('Optimize').checked, use_photos: $('UsePhotos').checked};
    const canExpand = $('Adaptive').checked && evidence.source === 'eRank' &&
      !evidence.keywords.some(r => ['V5 supplement','V6 supplement','V7 supplement','V8 supplement','V9 supplement','V10 supplement','V11 supplement','V12 supplement','V13 supplement'].includes(r.source)) && evidence.keywords.length < 60;
    let result = await api('/generate', {...request, supplement: canExpand});
    if (result.needs_supplement) {
      progress('Fewer than 13 supported tag families. Finding additional searches from confirmed facts…');
      const ideas = await api('/generate', {...request, target:'all', use_photos:false, supplement:true});
      const seen = keywordMap();
      const alternatives = [...new Set([...ideas.alternatives, ...ideas.tags].map(key))]
        .filter(t => !seen.has(t)).slice(0, Math.min(20, 60 - evidence.keywords.length));
      if (alternatives.length) {
        progress('Checking ' + alternatives.length + ' additional phrases with eRank…');
        const rows = await api('/research', {tags:[], alternatives});
        evidence.keywords.push(...rows.map(r => ({...r, source:'V13 supplement'})));
        change();
        render();
      }
      progress('Rechecking the expanded portfolio against confirmed facts…');
      result = await api('/generate', {...request, use_photos:false, supplement:false});
      result.summary = ('Checked ' + alternatives.length + ' extra phrases. ' + result.summary).slice(0,2000);
    }
    pendingReview = {before, pipeline: $('Pipeline').value, summary: result.summary, choices: result.choices,
      photo_count: result.photo_count, portfolio: result.portfolio};
    const added = result.tags.filter(t => !before.tags.some(b => key(t) === key(b)));
    const removed = before.tags.filter(t => !result.tags.some(b => key(t) === key(b)));
    $('Comparison').innerHTML = '<strong>' + escapeHtml(coverage(result.tags).label) + '</strong><p>' +
      escapeHtml(result.summary) + '</p>' +
      (added.length ? '<p>Added · ' + escapeHtml(added.join(', ')) + '</p>' : '') +
      (removed.length ? '<p>Removed · ' + escapeHtml(removed.join(', ')) + '</p>' : '') +
      (!added.length && !removed.length ? '<p>All initial tags retained.</p>' : '') +
      opportunityTable(result.choices, result.tags, result.portfolio?.scoring_version) + adaptiveTable(result.tags) + historyTable(result.tags) + portfolioTable(result.portfolio) +
      intentTable(result.choices, result.tags, result.photo_count) + alternativeTable(result.tags) +
      '<details><summary>Initial draft</summary><div>' + escapeHtml(formatCopy(before)) + '</div></details>';
    return result;
  }

  $('Editorial').onclick = () => run('Editing copy and checking claims against seller facts…', async () => {
    const measured = !!acceptedReview?.choices?.length && !stale;
    if (!measured && evidence.source === 'eRank') throw new Error('Run Check tags & review first to update the eligible tag list.');
    if (!validate()) throw new Error('Fix title or tag errors before editing.');
    const before = readCopy();
    const result = await api('/generate', {...readProduct(), editor:settings(), target:'editorial', current:before,
      accepted_review:measured ? acceptedReview : null, use_photos:false});
    if (!measured) result.summary = 'Seller facts only · Tags have no eRank verification. ' + result.summary;
    proposal = result;
    pendingReview = {...acceptedReview, before, pipeline:$('Pipeline').value,
      ...(result.revised_choices ? {choices:result.revised_choices} : {}),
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
    proposal = await api('/generate', {name, facts, fact_sheet, target: 'modules', editor:settings(), current: readCopy()});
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

  const sections = ['Opening','Highlights','Dimensions','Suggested uses','Gift ideas','Care','Packaging'];
  const locks = [...workspace.querySelectorAll('[data-lock-copy]')];
  let directives = new Map(), editUndo = [], editPreview = null;
  function settings() {
    return {writer:studioModel.savedWriter(), keywords:[...directives.values()], length:$('Length').value, tone:$('Tone').value,
      instructions:$('Directions').value, locked:locks.filter(x=>x.checked).map(x=>x.dataset.lockCopy),
      sections:[...$('Sections').querySelectorAll('input:checked')].map(x=>x.value)};
  }
  function initEditor(editor = {}) {
    directives = new Map((editor.keywords || []).map(x=>[key(x.phrase),x]));
    editUndo = [];
    $('UndoEdit').disabled = true;
    $('Length').value = editor.length || 'Standard';
    $('Tone').value = editor.tone || 'Natural';
    $('Directions').value = editor.instructions || '';
    $('FindTerm').value = '';
    $('Paragraph').replaceChildren();
    $('Placement').open = false;
    $('Sections').querySelector('div').innerHTML = sections.map(s=>'<label><input type="checkbox" value="'+s+'" '+
      ((editor.sections || sections.slice(0,5)).includes(s)?'checked':'')+'>'+s+'</label>').join('');
    locks.forEach(x=>x.checked = (editor.locked || []).includes(x.dataset.lockCopy));
    editorCoverage();
  }
  function present(copy,field,term) {
    return field==='tags' ? copy.tags.some(t=>key(t)===key(term)) : pattern(key(term)).test(key(copy[field]));
  }
  function editorCoverage() {
    const copy=readCopy(), messages=[], missing=[], conflicts=[];
    for (const k of ['title','description','tags']) {
      const terms=[...directives.values()].filter(x=>x[k] && x[k]!=='excluded');
      const absent=terms.filter(x=>!present(copy,k,x.phrase));
      if (terms.length) messages.push(k+' '+(terms.length-absent.length)+'/'+terms.length);
      for (const x of absent) missing.push(x.phrase+' ('+k+')');
      for (const x of directives.values()) if (x[k]==='excluded' && present(copy,k,x.phrase)) conflicts.push(x.phrase+' ('+k+')');
    }
    $('PlacementCount').textContent = directives.size ? ' · '+directives.size : ' · Title, description & tags';
    $('PlacementStatus').textContent = [messages.join('  ·  '),missing.length?'Missing exact matches · '+missing.join(', '):'',
      conflicts.length?'Excluded terms present · '+conflicts.join(', '):''].filter(Boolean).join('\n');
    $('Include').disabled = !missing.length && !conflicts.length;
    $('Words').textContent = (copy.description.match(/\S+/g)||[]).length+' words';
    const prev=$('Paragraph').value;
    options($('Paragraph'),[['Whole description',''],...copy.description.split('\n\n').map((x,i)=>['Paragraph '+(i+1)+' · '+x.slice(0,22),String(i)]).filter(()=>copy.description)]);
    $('Paragraph').value = Number(prev)<$('Paragraph').options.length-1 ? prev : '';
    if ($('Placement').open) termRows();
  }
  function termRows() {
    const copy=readCopy(), metrics=keywordMap(), query=key($('FindTerm').value);
    const terms=new Set([...directives.keys(),...copy.tags.map(key),...metrics.keys()]);
    const rules=[['—',''],['Required','required'],['Preferred','preferred'],['Excluded','excluded']];
    $('TermRows').innerHTML=[...terms].filter(t=>t.includes(query)).map(t=>{
      const row=metrics.get(t);
      return '<tr><td>'+escapeHtml(t)+'<small>'+escapeHtml((row?.searches||'—')+' / '+(row?.clicks||'—'))+'</small></td>'+
        ['title','description','tags'].map(k=>{
          const value=directives.get(t)?.[k]||'';
          return '<td><select data-field="'+k+'" data-term="'+escapeHtml(t)+'" data-rule="'+value+'" aria-label="'+escapeHtml(t)+' · '+k+'">'+
            rules.map(([name,v])=>'<option value="'+v+'" '+(v===value?'selected':'')+'>'+(v?'':present(copy,k,t)?'✓ ':'')+name+'</option>').join('')+'</select></td>';
        }).join('')+'</tr>';
    }).join('') || '<tr><td colspan="4">Add a custom phrase or run keyword research.</td></tr>';
  }
  $('FindTerm').oninput=termRows;
  $('FindTerm').onkeydown=e=>{if(e.key==='Enter'){e.preventDefault();$('AddTerm').click();}};
  $('Placement').ontoggle=()=>{if($('Placement').open)termRows();};
  $('AddTerm').onclick=()=>{
    const phrase=key($('FindTerm').value);
    if (!phrase || directives.has(phrase)) return;
    if (directives.size>=60) return error('Select up to 60 keywords.');
    directives.set(phrase,{phrase,description:'preferred'});
    change('keyword preferences');editorCoverage();
  };
  $('TermRows').onchange=e=>{
    const {field,term}=e.target.dataset;
    if (!directives.has(term) && directives.size>=60) {termRows();return error('Select up to 60 keywords.');}
    const item=directives.get(term)||{phrase:term};
    item[field]=e.target.value||null;
    if(fields.some(k=>item[k])) directives.set(term,item); else directives.delete(term);
    change('keyword preferences');editorCoverage();
  };
  for(const node of [$('Writer'),$('Length'),$('Tone'),$('Sections'),$('Directions'),...locks]) {
    node.addEventListener('input',()=>change('editor settings'));
  }

  function rememberEdit() {
    editUndo.unshift(readCopy());
    editUndo.length=Math.min(20,editUndo.length);
    $('UndoEdit').disabled=false;
  }
  function showEdits(result,names,labels) {
    const current=readCopy();
    editPreview={result,names};
    $('Proposal').classList.add('le-compare');
    $('ProposalTitle').textContent='Compare edits';
    $('Comparison').hidden=false;
    const text=(copy,k)=>k==='tags'?copy.tags.join(', '):copy[k];
    function diff(copy,other,tag) {
      return names.map(k=>{
        const words=new Set(key(text(other,k)).split(' '));
        const marked=text(copy,k).split(/(\s+)/).map(w=>!w.trim()||words.has(key(w))?escapeHtml(w):
          '<'+tag+'>'+escapeHtml(w)+'</'+tag+'>').join('');
        return '<small>'+k.toUpperCase()+'</small><p>'+marked+'</p>';
      }).join('');
    }
    $('Comparison').innerHTML='<div class="le-old"><strong>Current draft</strong>'+diff(current,result.options[0],'del')+'</div>'+
      [...(result.warnings||[]),...(result.questions||[])].map(w=>'<p>'+escapeHtml(w)+'</p>').join('');
    $('Suggestions').innerHTML='<div class="le-options">'+result.options.map((opt,i)=>
      '<label><input type="radio" name="leOption" value="'+i+'" '+(i===0?'checked':'')+'> <strong>'+
      escapeHtml(labels[i]||('Option '+(i+1)))+'</strong><br>'+diff(opt,current,'ins')+'</label>').join('')+'</div>'+
      names.map(k=>'<label><input type="checkbox" value="'+k+'" checked> Apply '+k+'</label>').join('');
    $('Suggestions').onchange=()=>{
      const opt=result.options[Number($('Suggestions').querySelector('input:checked').value)];
      $('Comparison').querySelector('.le-old').innerHTML='<strong>Current draft</strong>'+diff(current,opt,'del');
    };
    $('Proposal').showModal();$('Proposal').scrollTop=0;
  }
  $('Proposal').addEventListener('close',()=>{
    editPreview=null;$('Proposal').classList.remove('le-compare');$('Suggestions').onchange=null;
  });
  function editCopy(target,action='Rewrite') {
    run('Preparing your edit…',async()=>{
      const editor=settings(),current=readCopy(), product=readProduct();
      if(!validate()) throw new Error('Fix title or tag errors before editing.');
      let names=target==='copy'?['title','description']:[target];
      if(action==='Include missing') names=fields.filter(k=>editor.keywords.some(x=>x[k] &&
        present(current,k,x.phrase)===(x[k]==='excluded')));
      if(names.some(k=>editor.locked.includes(k))) throw new Error('Unlock the selected field before editing it.');
      if(!names.length) return;
      const paragraph=target==='description' && $('Paragraph').value!=='' ? Number($('Paragraph').value) : null;
      if(stale) product.evidence=emptyEvidence();
      const result=await api('/generate',{...product,editor,current,target:action==='Include missing'?'placements':target,
        action,paragraph,placement_fields:names,use_photos:$('UsePhotos').checked});
      showEdits(result,names,action==='Alternatives' ? result.labels : [action]);
    });
  }
  workspace.querySelectorAll('[data-edit]').forEach(b=>b.onclick=()=>editCopy(b.dataset.edit,b.dataset.action));
  $('Include').onclick=()=>editCopy('copy','Include missing');
  $('UndoEdit').onclick=()=>{if(editUndo.length)showEdits({options:[editUndo[0]]},fields,['Previous draft']);};
  $('EditHistory').onclick=()=>run('Opening history…',async()=>{
    const copies=editUndo.slice(), labels=copies.map((_,i)=>'Session · '+(i+1)+' edits ago');
    if(id && revision) {
      const older=await api('/'+id+'/keywords?copy=true');
      for(const row of older.revisions) if(row.copy) {
        copies.push(row.copy);labels.push('Saved version '+row.revision);
      }
    }
    if(!copies.length) throw new Error('Save a version or apply a suggestion to start history.');
    showEdits({options:copies},fields,labels);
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
        const history = reuse ? {previous:evidence, previous_tags:readCopy().tags, product_id:id || null} : {};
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
        progress('Writing listing…');
        const input = textOnly && stale ? {...product, evidence: emptyEvidence()} : product;
        proposal = await api('/generate', {...input, current, target, editor:target==='all'?settings():undefined, use_photos: $('UsePhotos').checked});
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
    if (names.includes('tags') && lockedTags.some(t=>!proposal.tags.some(x=>key(x)===key(t)))) {
      error('This suggestion would remove a locked tag. Your draft is unchanged.');
      return;
    }
    if (!editPreview && names.some(k=>[...directives.values()].some(x=>
      (x[k]==='required' && !present(proposal,k,x.phrase)) || (x[k]==='excluded' && present(proposal,k,x.phrase))))) {
      error('This suggestion conflicts with your keyword rules. Regenerate the affected field or adjust its rules.');
      return;
    }
    if (names.some(k=>settings().locked.includes(k) && JSON.stringify(proposal[k])!==JSON.stringify(readCopy()[k]))) {
      error('Unlock the field before replacing it. Draft unchanged.');
      return;
    }
    rememberEdit();
    if (names.includes('title') && acceptedReview?.title_sources?.length && !proposal.title_sources) acceptedReview.title_sources = [];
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
    if (proposal?.quick) showStage('copy');
    if (!silent) showToast('Draft updated. Review the details before publishing.');
  }

  function plainText() {
    return formatCopy(readCopy());
  }

  async function copyToClipboard(text) {
    try { await navigator.clipboard.writeText(text); showToast('Copied to clipboard.'); }
    catch { showToast('Clipboard unavailable. Select the text or download it instead.', true); }
  }

  function downloadStem() {
    const sku = sanitizeProductIdClient($('Sku').value) || 'NO-SKU';
    const version = archived ? 'ARCHIVED' : 'LISTING';
    return [sku, id || (initialSaveId ||= crypto.randomUUID()), simulation ? 'SIMULATION' : version,
      'v' + storedVersion, dirty ? 'UNSAVED' : ''].filter(Boolean).join('-');
  }

  $('Save').onclick = () => run('Saving…', async () => { await save(); });
  async function save(overrides = {}, copy = false) {
    if (!validate()) {
      const first = $('Title').getAttribute('aria-invalid') === 'true' ? 'title' : 'tags';
      throw requestError({field:'fields.' + first,
        message:first === 'title' ? 'Check the title length and use one line.' : $('TagError').textContent});
    }
    const product = readProduct();
    const fork = fixture || copy;
    if (fixture) product.name = ('Rehearsal · ' + product.name.replace(/^SIMULATION - /i, '')).slice(0,140);
    else if (copy) {
      product.name = ('Copy · ' + product.name).slice(0,140);
      if (!simulation) product.sku = '';
    }
    const unavailable = buyer.findIndex(p => !p.image_id || p.available === false);
    if (unavailable >= 0) {
      throw requestError({field:'buyer_photos.' + unavailable, message:'Remove or replace the missing buyer photo.'});
    }
    const target = !fork && id ? id : (initialSaveId ||= crypto.randomUUID());
    const payload = {
      ...product, revision:fork ? 0 : revision, buyer_photos:buyer, simulation, archived,
      offer:{...offerValues(),etsy:currentProfile(),reviewed:!fork && $('Reviewed').checked},
      review_reset:copy ? [...new Set([...reviewReset, 'separate copy'])] : reviewReset,
      fields: readCopy(), editor:settings(), questions, reasons, accepted_review: acceptedReview,
      description_sections: descriptionSections, ...overrides,
    };
    let saved;
    try {
      saved = await api('/' + target, payload, 'PUT');
    } catch (err) {
      if ($('Conflict') && (err.code === 'revision_conflict' || err.message.startsWith('A newer revision exists.'))) {
        await showConflict(target, payload);
        return false;
      }
      throw err;
    }
    fixture = false;
    initialSaveId = '';
    id = saved.id;
    storedVersion = revision = saved.revision;
    archived = payload.archived;
    dirty = false;
    const [index, current] = await Promise.allSettled([refresh(), api('/' + id + '?revision=' + revision)]);
    if (current.status === 'fulfilled') fill(current.value, id);
    else {
      reviewReset = payload.review_reset;
      $('NameHeading').textContent = $('Name').value = product.name;
      $('Sku').value = product.sku;
      $('Reviewed').checked = payload.offer.reviewed;
      missing = 0;
      locationForDraft();
      drawBuyer();
      drawCatalog();
      preview();
    }
    if (index.status === 'rejected' || current.status === 'rejected') {
      showToast('Saved · v' + revision + '. Reopen Products to refresh saved details.', true);
    } else showToast('Draft saved · v' + revision);
    return true;
  }

  async function showConflict(target, local) {
    const newer = await api('/' + target);
    conflict = {target, newer};
    $('ConflictIntro').textContent = 'Your edits are still open. Compare your v' + local.revision +
      ' starting point with saved v' + newer.revision + '. A separate copy keeps your work and requires a new review.';
    const sections = [
      ['Product', ({name, sku, contents, facts, fact_sheet}) => ({name, sku, contents, facts, fact_sheet})],
      ['Locked tags', d => d.locked_tags || []], ['Copy', d => d.fields], ['Offer', d => ({...d.offer, archived:d.archived})],
      ['Analysis references', d => d.photo_ids],
      ['Buyer order and alt text', d => d.buyer_photos.map(({image_id,alt,original}) => ({image_id,alt,original:!!original}))],
      ['Research and review', d => d.evidence],
    ];
    const rows = sections.flatMap(([label, select]) => {
      const mine = JSON.stringify(select(local), null, 2), theirs = JSON.stringify(select(newer), null, 2);
      if (mine === theirs) return [];
      const details = document.createElement('details');
      const summary = document.createElement('summary');
      summary.textContent = label;
      const columns = document.createElement('div');
      columns.className = 'ls-conflict-columns';
      for (const [heading, value] of [['Your edits', mine], ['Newer version', theirs]]) {
        const section = document.createElement('section');
        const title = document.createElement('strong');
        title.textContent = heading;
        const body = document.createElement('pre');
        body.textContent = value;
        section.append(title, body);
        columns.append(section);
      }
      details.append(summary, columns);
      return [details];
    });
    $('ConflictCompare').replaceChildren(...rows);
    if (!rows.length) $('ConflictCompare').textContent = 'The compared fields match. Check the saved version before continuing.';
    $('Conflict').showModal();
  }
  if ($('Conflict')) {
    $('ConflictKeep').onclick = () => $('Conflict').close();
    $('ConflictReload').onclick = () => {
      $('Conflict').close();
      run('Loading latest version…', async () => {
        const {target} = conflict;
        const current = await api('/' + target);
        try { await refresh(); } catch { /* The current revision was already loaded. */ }
        fill(current, target);
      });
    };
    $('ConflictCopy').onclick = () => {
      $('Conflict').close();
      if (initialSaveId === conflict.target) initialSaveId = '';
      run('Saving a separate copy…', async () => { await save({archived:false}, true); });
    };
  }

  $('Draft').onchange = () => {
    const chosen = $('Draft').value;
    if (!canReplace()) { $('Draft').value = id; return; }
    run('Opening…', async () => fill(chosen ? await api('/' + chosen) : {}, chosen));
  };
  $('Version').onchange = () => {
    if (!canReplace()) { $('Version').value = storedVersion; return; }
    run('Opening…', async () => {
      const draft = await api('/' + id + '?revision=' + $('Version').value);
      const lost = lockedTags.filter(t=>!(draft.locked_tags || []).some(x=>key(x)===key(t)));
      if (lost.length && !confirm('Opening this version restores its own locks. Release ' + lost.join(', ') + '?')) {
        $('Version').value = storedVersion;
        return;
      }
      fill(draft, id, revision);
    });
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

  $('AddSelection').onclick = () => open(true, 'facts');
  $('Upload').onclick = () => $('PhotoFile').click();
  $('PhotoFile').onchange = () => {
    const file = $('PhotoFile').files[0];
    $('PhotoFile').value = '';
    if (!file) return;
    run('Adding photo…', async () => {
      if (photos.length >= 20) throw new Error('Remove a photo before adding another.');
      const fd = new FormData();
      fd.append('preserve_alpha','true');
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
    change('analysis references');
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
    if (target) editCopy(target);
  };
  // Use the existing proposal dialog, locks, revision history and gallery.
  const briefLabels = {includes:'Product and included pieces',excludes:'Exclusions',material:'Material',
    color:'Color',size:'Dimensions',visual:'Visual notes',use:'Use',finish:'Finish',condition:'Condition',
    production:'Production',care:'Care',components:'Components'};
  function briefValues() {
    const values = {}, notes = [];
    const names = {contents:'includes',product:'includes',dimensions:'size','visual notes':'visual',
      details:'visual',exclusions:'excludes','product and included pieces':'includes'};
    function add(label,value) {
      const id = names[label] || label;
      if (Object.hasOwn(briefLabels,id)) {
        if (value && values[id]!==value) values[id]=[values[id],value].filter(Boolean).join('. ');
      } else if (value) notes.push(value);
    }
    for (const row of factSheet) if (row.status==='confirmed') add(row.field.toLowerCase(),row.value);
    for (const line of $('Facts').value.split(/\n/).map(s=>s.trim()).filter(Boolean)) {
      const m = line.match(/^([^:]+):\s*(.*)$/);
      if (m) add(m[1].trim().toLowerCase(),m[2]);
      else if (!values.includes) values.includes=line;
      else notes.push(line);
    }
    if (notes.length) add('visual',notes.join('. '));
    return values;
  }
  function route() {
    const value=$('Writer').value;
    if(!value) throw new Error('Choose an available model first.');
    return {model:value==='google-direct'?'gemini-4-hydrogen':value,
      paid:!value.startsWith('chatgpt/')};
  }
  const routeLabel = r => r.model+' · '+(r.paid?'paid API':'ChatGPT plan allowance')+' · one request';
  let briefRoute;
  $('QuickStart').onclick = () => run('Checking facts…',async()=>{
    const product=readProduct();
    if(product.contents==='unsure') throw new Error('Confirm what ships first.');
    await studioModel.headers();
    briefRoute=route();
    const facts=briefValues();
    $('BriefFields').innerHTML=Object.entries(briefLabels).map(([key,label])=>
      '<label>'+label+'<input class="text-input" maxlength="500" data-fact="'+key+'"></label>').join('');
    for (const el of $('BriefFields').querySelectorAll('input')) el.value=facts[el.dataset.fact]||'';
    $('BriefRoute').textContent=routeLabel(briefRoute)+'. Changes here apply to this request only.';
    $('Brief').showModal();
    $('Brief').scrollTop=0;
  });
  $('BackQuick').onclick=()=>$('Brief').close();
  $('WriteQuick').onclick=()=>{
    const facts=Object.fromEntries([...$('BriefFields').querySelectorAll('input')].map(el=>[el.dataset.fact,el.value.trim()]).filter(pair=>pair[1]));
    if(!facts.includes){$('BriefFields').querySelector('input').focus();return;}
    $('Brief').close();
    run('Writing one draft…',async()=>{
      const result=await api('/generate',{target:'quick',field:$('QuickScope').value,confirmed:true,facts,...briefRoute});
      pendingReview=null;editPreview=null;
      proposal={...result.changes,quick:result,brief:facts,questions:result.questions,explanations:[]};
      $('ProposalTitle').textContent='Quick draft · '+result.model;
      $('Comparison').hidden=true;
      const lines=['<p>Review the suggestions. Unchecked fields stay unchanged.</p>'];
      const option=(key,label,text,issues=[])=>{
        const blocked=issues.length || settings().locked.includes(key);
        lines.push('<label><input type="checkbox" value="'+key+'" '+(blocked?'disabled':'checked')+'> '+escapeHtml(label)+'</label><p>'+escapeHtml(text)+'</p>');
        if(blocked) lines.push('<p class="r1-warning">'+escapeHtml(issues.join(' ')||'Field locked')+'</p>');
      };
      for(const [name,text] of Object.entries(result.changes)){
        if(name==='description' && result.parts.length){
          for(const part of result.parts) option('part-'+part.id,part.id.replace('facts.',''),part.text,
            settings().locked.includes(name)?['Description locked']:part.warnings);
        } else option(name,'Replace '+name,Array.isArray(text)?text.join(', '):text,result.warnings[name]);
      }
      for(const [label,list] of [['Added',result.added_tags],['Omitted',result.omitted_tags],['Seller questions',result.questions]]) {
        if(list?.length) lines.push('<p>'+label+' · '+escapeHtml(list.join(' / '))+'</p>');
      }
      if(result.tag_shortfall) lines.push('<p class="r1-warning">Missing '+result.tag_shortfall+' of 13 tags. Confirm more details or add relevant phrases manually.</p>');
      $('Suggestions').innerHTML=lines.join('');
      $('Proposal').showModal();$('Proposal').scrollTop=0;
    });
  };
  async function observe(target) {
    const ids=photos.slice(0,3);
    if(!ids.length) throw new Error('Add an original reference first.');
    const remote=target==='observe';
    if(remote) await studioModel.headers();
    const choice=remote?route():{};
    if(remote&&!confirm('Send '+ids.length+' original photo(s) to '+routeLabel(choice)+'?')) return;
    const result=await api('/generate',{target,photo_ids:ids,...choice});
    const container=$('QuickObservations');
    container.replaceChildren();
    result.palettes?.forEach((colors,i)=>{
      const line=document.createElement('p');
      line.textContent='Photo '+(i+1)+' · sampled colors '+colors.join(', ');
      container.append(line);
    });
    for(const row of result.observations){
      const line=document.createElement('p');
      line.textContent='Photo '+row.photo+' · '+row.detail+' ';
      if(!row.blocked){
        const button=document.createElement('button');
        button.textContent='Confirm detail';button.className='text-btn';
        button.onclick=()=>{
          const field=$('Facts'), value=[field.value.trim(),'Visual notes: '+row.detail].filter(Boolean).join('\n');
          if(value.length>4000) return showToast('Shorten the confirmed facts first.',true);
          field.value=value;field.dispatchEvent(new Event('input',{bubbles:true}));button.disabled=true;
        };
        line.append(button);
      } else line.append('Check independently before using.');
      container.append(line);
    }
    container.append(result.questions.join(' ')||(!result.observations.length?'No distinct feature detected.':''));
  }
  $('LocalVision').onclick=()=>run('Checking the silhouette…',()=>observe('measure'));
  $('Observe').onclick=()=>run('Reading original photos…',()=>observe('observe'));
  let presetCatalog;
  const rect=()=>Object.fromEntries(['x','y','width','height'].map((key,i)=>[key,Number($('XYWH'[i]).value)/100]));
  function outline(){
    const a=rect();
    for(const [prop,k] of Object.entries({left:'x',top:'y',width:'width',height:'height'})) $('Outline').style[prop]=a[k]*100+'%';
  }
  for(const k of 'XYWH') $(k).oninput=outline;
  function presetView(){
    if(!presetCatalog?.presets || !photos) return;
    const spec=presetCatalog.presets.find(p=>p.id===$('Preset').value);
    const paid=spec.operation==='background';
    $('PresetInfo').textContent=spec.instruction+' Reference order · '+spec.roles.join(', ');
    $('ContextWrap').hidden=!spec.requires_context;
    $('Area').hidden=!photos.length;
    $('FrameOptions').hidden=spec.operation==='crop';
    $('AreaHint').textContent=paid?'Outline the product with a small margin.':'Choose the area to keep · minimum 600 × 600 px.';
    if(photos.length) $('QuickSource').src='/api/outputs/'+encodeURIComponent(photos[0]);
    $('Render').textContent=paid?'Generate · estimated $'+presetCatalog.image_estimate:'Create locally · free';
    $('Render').disabled=photos.length<spec.roles.length;
    outline();
  }
  $('Preset').onchange=()=>{
    const pad=presetCatalog.presets.find(p=>p.id===$('Preset').value).operation==='background'?2:0;
    $('X').value=$('Y').value=pad;$('W').value=$('H').value=100-2*pad;presetView();
  };
  studioModel.options.then(data=>{
    if(!data.presets) return;
    presetCatalog=data;
    $('Preset').replaceChildren(...data.presets.map(p=>new Option(p.name,p.id)));
    $('Preset').value='detail';$('Preset').onchange();
  }).catch(()=>{$('Render').disabled=true;});
  $('Render').onclick=()=>run('Preparing the selected photo…',async()=>{
    const spec=presetCatalog.presets.find(p=>p.id===$('Preset').value);
    const paid=spec.operation==='background';
    const ids=photos.slice(0,spec.roles.length);
    const facts=spec.id==='included'?briefValues():{};
    const message=spec.name+' · '+spec.roles.map((role,i)=>role+' = '+ids[i]).join(', ')+
      (spec.id==='included'?'\nConfirm every supplied piece matches '+(facts.includes||'the confirmed contents'):'')+
      (paid?'\nSend to '+presetCatalog.image_model+' · paid Google API, estimated $'+presetCatalog.image_estimate+'?':'\nCreate a new local version?');
    if(!confirm(message)) return;
    const record=await api('/generate',{target:'preset',preset:spec.id,confirmed:true,facts,sku:$('Sku').value,
      photo_ids:ids,rect:rect(),context:$('Context').value,look:$('Look').value,framing:$('Framing').value,
      paid,model:paid?presetCatalog.image_model:'local'});
    const img=document.createElement('img');img.alt=spec.name;img.src='/api/outputs/'+encodeURIComponent(record.image_id);
    const add=document.createElement('button');add.className='ghost-btn';add.textContent='Add to buyer photos';
    add.onclick=()=>{
      if(buyer.length>=20)return showToast('Choose up to 20 photos.',true);
      undo={buyer:buyer.slice(),selected};selected=buyer.length;
      buyer.push({image_id:record.image_id,operation:record.operation,review_status:record.review_status,alt:'',original:false});
      add.disabled=true;change('buyer photos');drawBuyer();showStage('photos');
    };
    $('Rendered').replaceChildren(img,add,'Review this version in Gallery & Team before export.');
    await refreshDatabaseLists();
  });

  $('Cancel').onclick = () => $('Proposal').close();
  $('Accept').onclick = () => {
    const selected = [...$('Suggestions').querySelectorAll('input[type=checkbox]:checked')].map(input => input.value);
    if (proposal?.quick) {
      if (!selected.length) return;
      const currentProposal=proposal;
      const names=selected.filter(k=>fields.includes(k));
      const ids=selected.filter(k=>k.startsWith('part-')).map(k=>k.slice(5));
      $('Proposal').close();
      run('Checking selected sections…',async()=>{
        if(ids.length){
          const data=await api('/generate',{target:'assemble',confirmed:true,facts:currentProposal.brief,
            parts:currentProposal.quick.parts,selected:ids,current_text:readCopy().description});
          currentProposal.description=data.description;
          names.push('description');
        }
        if(currentProposal!==proposal) throw new Error('Draft changed. Reopen the suggestion.');
        apply(names);
      });
      return;
    }
    if (editPreview) {
      const option=editPreview.result.options[Number($('Suggestions').querySelector('input[name=leOption]:checked').value)];
      const blocked=selected.some(k=>settings().locked.includes(k) && JSON.stringify(option[k])!==JSON.stringify(readCopy()[k]));
      if (blocked || (selected.includes('tags') && lockedTags.some(t=>!option.tags.some(x=>key(x)===key(t))))) {
        $('Comparison').textContent='This would change locked content. Uncheck that field or unlock it first.';
        $('Suggestions').onchange=null;
        return;
      }
      proposal={...option,questions:editPreview.result.questions||questions,explanations:[]};
      pendingReview=null;
      apply(selected.filter(k=>JSON.stringify(option[k])!==JSON.stringify(readCopy()[k])));
      $('Proposal').close();
      return;
    }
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
    link.download = downloadStem() + '.txt';
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 1000);
  };
  for (const name of ['Title', 'Tags', 'Description', 'Name', 'Facts', 'Contents', 'Sku']) {
    $(name).addEventListener('input', () => {
      if (acceptedReview?.title_sources?.length) {
        acceptedReview.title_sources = [];
        review();
      }
      if (name === 'Contents') {
        for (const row of factSheet) {
          if (['Contents', 'Included base', 'Included striker'].includes(row.field) && row.status === 'confirmed') row.status = 'pending';
        }
        sheetCount();
      }
      if (['Description','Facts','Contents'].includes(name)) {
        descriptionSections = [];
        $('SectionSources').hidden = true;
      }
      if (!['Title', 'Description'].includes(name)) {
        acceptedReview = null;
        $('Audit').hidden = true;
      }
      change(({Name:'working name', Facts:'confirmed facts', Contents:'what ships', Sku:'SKU',
        Title:'title', Tags:'tags', Description:'description'})[name]);
      error();
      if (['Name', 'Sku', 'Facts', 'Contents'].includes(name)) {
        $('NameHeading').textContent = $('Name').value || 'Your product';
        if (evidence.keywords.length) stale = evidence.needs_review = true;
        review();
      }
      validate();
      editorCoverage();
    });
  }

  document.getElementById('modeBtnProducts').onclick = () => open(false,'photos');
  document.getElementById('modeBtnListing').onclick = () => open();
  document.getElementById('prepareListing').onclick = () => open(true);
  window.addEventListener('focus', () => {
    if (!initialized) return;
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
    for (const slot of [...buyer, ...(undo?.buyer || [])]) if (slot.image_id === oldId) slot.image_id = newId;
    for (const row of factSheet) if (row.image_id === oldId) row.image_id = newId;
    if (photos?.includes(oldId)) photos[photos.indexOf(oldId)] = newId;
  }
  return { open, renamePhoto, canLeave };
})();
