const state = {
  viewMode: 'editor', // 'editor' | 'gallery' | 'listing'
  activeTool: 'generate',
  currentImage: null,
  allImages: [], // Full list from SQLite DB
  productIds: [],
  currentLineage: [], // Versions for currentImage.root_id
  stats: { total: 0, groups: 0, flagged: 0, approved: 0, rating_3: 0, total_cost_usd: 0 },
  componentsByImage: {},
  hoveredComponentId: null,
  selectedComponent: null,
  selectEditMode: 'smart_select', // 'smart_select' | 'hard_mask'
  componentRefDataUrl: null,
  componentRefName: null,
  brushMode: 'add',
  brushSize: 38,
  isDrawing: false,
  maskHasStrokes: false,
  references: [],
  lastRawGenPrompt: null,
  lastRawCompPrompt: null,
  busy: false,

  // Gallery filters, multiselect, rename modal, and Lightbox state
  galleryFilters: {
    flaggedOnly: false,
    reviewStatus: 'all', // 'all' | 'approved' | 'pending'
    minRating: 0,
    latestOnly: false,
    productId: '',
    search: '',
    rootId: null,
  },
  galleryItems: [],
  selectedIds: new Set(),
  lastSelectedIndex: -1,
  renameTargetId: null,
  lightboxIndex: -1,
};

const GEN_TEMPLATES = {
  scale:
    'Generate one photorealistic square product photograph. Use Image 1 as the sole reference for the exact product subject. Use Image 2 for the wooden windowsill, soft side window light from the left, warm neutral wall and composition. Keep both bases on the same surface at the same distance from the camera with matching contact shadows and sharp focus on the product. Render as a single natural photograph with no text or graphics.',
  studio:
    'Create a crisp, bright, high-end Etsy studio product photograph of the exact object shown in Image 1. Preserve every detail, texture, silhouette, and finish faithfully. Place it on a clean warm alabaster stone surface with soft diffused natural daylight from the left, gentle grounded contact shadows, and a softly blurred warm off-white backdrop. No text or graphics.',
  lifestyle:
    'Create a warm, inviting artisan lifestyle product photograph featuring the exact product from Image 1 placed naturally on a rustic oak table near a bright sunlit window. Soft natural morning side light, subtle botanical accent softly out of focus in the background, authentic film-like color grading, sharp focus on the product, no text or watermarks.',
};

const ROLE_OPTIONS = [
  { value: '', label: 'Role: automatic' },
  { value: 'exact product subject', label: 'Exact product / subject' },
  { value: 'background, lighting and composition', label: 'Setting / lighting' },
  { value: 'style and color palette', label: 'Style / color palette' },
  { value: 'secondary prop or scale object', label: 'Scale prop / secondary object' },
];

const el = {
  tokenStatus: document.getElementById('tokenStatus'),
  costBadge: document.getElementById('costBadge'),
  modeBtnCreate: document.getElementById('modeBtnCreate'),
  modeBtnEdit: document.getElementById('modeBtnEdit'),
  modeBtnGallery: document.getElementById('modeBtnGallery'),
  galleryCountPill: document.getElementById('galleryCountPill'),
  editorWorkspace: document.getElementById('editorWorkspace'),
  galleryWorkspace: document.getElementById('galleryWorkspace'),
  btnUndo: document.getElementById('btnUndo'),
  btnCompare: document.getElementById('btnCompare'),
  btnDownload: document.getElementById('btnDownload'),
  mainFileInput: document.getElementById('mainFileInput'),
  stageFileInput: document.getElementById('stageFileInput'),
  btnFocusCreate: document.getElementById('btnFocusCreate'),
  btnOpenSavedGallery: document.getElementById('btnOpenSavedGallery'),
  savedCountText: document.getElementById('savedCountText'),
  stageDropzone: document.getElementById('stageDropzone'),
  emptyStage: document.getElementById('emptyStage'),
  canvasWrapper: document.getElementById('canvasWrapper'),
  stageImage: document.getElementById('stageImage'),
  compareImage: document.getElementById('compareImage'),
  compareTag: document.getElementById('compareTag'),
  previewCanvas: document.getElementById('previewCanvas'),
  maskCanvas: document.getElementById('maskCanvas'),
  pinsLayer: document.getElementById('pinsLayer'),
  stageLoading: document.getElementById('stageLoading'),
  loadingText: document.getElementById('loadingText'),
  stageMeta: document.getElementById('stageMeta'),
  metaResolution: document.getElementById('metaResolution'),
  metaModeHint: document.getElementById('metaModeHint'),
  toast: document.getElementById('toast'),

  // Stage Review Bar
  stageReviewBar: document.getElementById('stageReviewBar'),
  stageVersionChip: document.getElementById('stageVersionChip'),
  stageFilenameBtn: document.getElementById('stageFilenameBtn'),
  stageFlagBtn: document.getElementById('stageFlagBtn'),
  stageOkBtn: document.getElementById('stageOkBtn'),
  stageStars: document.getElementById('stageStars'),
  stageReviewNote: document.getElementById('stageReviewNote'),

  // Generate panel
  genProductId: document.getElementById('genProductId'),
  productFilenamePreview: document.getElementById('productFilenamePreview'),
  productIdDatalist: document.getElementById('productIdDatalist'),
  btnClearRefs: document.getElementById('btnClearRefs'),
  btnAddCurrentAsRef: document.getElementById('btnAddCurrentAsRef'),
  refDropzone: document.getElementById('refDropzone'),
  refFilesInput: document.getElementById('refFilesInput'),
  refList: document.getElementById('refList'),
  genPrompt: document.getElementById('genPrompt'),
  magicStyle: document.getElementById('magicStyle'),
  btnMagicPrompt: document.getElementById('btnMagicPrompt'),
  btnUndoMagicGen: document.getElementById('btnUndoMagicGen'),
  genAspect: document.getElementById('genAspect'),
  genSize: document.getElementById('genSize'),
  genThinking: document.getElementById('genThinking'),
  chkAutoSelect: document.getElementById('chkAutoSelect'),
  btnGenerate: document.getElementById('btnGenerate'),

  // Select panel
  btnReanalyze: document.getElementById('btnReanalyze'),
  selectListView: document.getElementById('selectListView'),
  selectEmptyHint: document.getElementById('selectEmptyHint'),
  componentList: document.getElementById('componentList'),
  selectDetailView: document.getElementById('selectDetailView'),
  btnBackToList: document.getElementById('btnBackToList'),
  selectedThumb: document.getElementById('selectedThumb'),
  selectedTitle: document.getElementById('selectedTitle'),
  selectedDesc: document.getElementById('selectedDesc'),
  selectedColors: document.getElementById('selectedColors'),
  selectModeSmart: document.getElementById('selectModeSmart'),
  selectModeHard: document.getElementById('selectModeHard'),
  selectModeHint: document.getElementById('selectModeHint'),
  selectThinkingGroup: document.getElementById('selectThinkingGroup'),
  selectThinking: document.getElementById('selectThinking'),
  selectDilateGroup: document.getElementById('selectDilateGroup'),
  componentPrompt: document.getElementById('componentPrompt'),
  btnRefineCompPrompt: document.getElementById('btnRefineCompPrompt'),
  btnUndoMagicComp: document.getElementById('btnUndoMagicComp'),
  compRefInput: document.getElementById('compRefInput'),
  compRefLabel: document.getElementById('compRefLabel'),
  btnClearCompRef: document.getElementById('btnClearCompRef'),
  selectImageSize: document.getElementById('selectImageSize'),
  selectDilate: document.getElementById('selectDilate'),
  selectDilateVal: document.getElementById('selectDilateVal'),
  btnApplyComponentEdit: document.getElementById('btnApplyComponentEdit'),
  btnRefineWithBrush: document.getElementById('btnRefineWithBrush'),
  btnExtractCutout: document.getElementById('btnExtractCutout'),

  // Brush panel
  btnClearMask: document.getElementById('btnClearMask'),
  brushModeAdd: document.getElementById('brushModeAdd'),
  brushModeErase: document.getElementById('brushModeErase'),
  brushSize: document.getElementById('brushSize'),
  brushSizeVal: document.getElementById('brushSizeVal'),
  brushPrompt: document.getElementById('brushPrompt'),
  brushImageSize: document.getElementById('brushImageSize'),
  brushThinking: document.getElementById('brushThinking'),
  btnApplyBrushEdit: document.getElementById('btnApplyBrushEdit'),

  // Global panel
  globalPrompt: document.getElementById('globalPrompt'),
  globalSize: document.getElementById('globalSize'),
  globalAspect: document.getElementById('globalAspect'),
  btnApplyGlobal: document.getElementById('btnApplyGlobal'),

  // Versions panel
  btnOpenGalleryFromVersions: document.getElementById('btnOpenGalleryFromVersions'),
  lineageSection: document.getElementById('lineageSection'),
  lineageList: document.getElementById('lineageList'),
  historyList: document.getElementById('historyList'),

  // Gallery & Team View
  galleryStatsText: document.getElementById('galleryStatsText'),
  filterProductId: document.getElementById('filterProductId'),
  filterFlaggedBtn: document.getElementById('filterFlaggedBtn'),
  flaggedCountBadge: document.getElementById('flaggedCountBadge'),
  filterStatusGroup: document.getElementById('filterStatusGroup'),
  filterRatingGroup: document.getElementById('filterRatingGroup'),
  filterLatestOnly: document.getElementById('filterLatestOnly'),
  gallerySearch: document.getElementById('gallerySearch'),
  btnClearGroupFilter: document.getElementById('btnClearGroupFilter'),
  btnSelectAllGallery: document.getElementById('btnSelectAllGallery'),
  btnClearSelection: document.getElementById('btnClearSelection'),
  selectionCountText: document.getElementById('selectionCountText'),
  bulkActionsGroup: document.getElementById('bulkActionsGroup'),
  btnBulkDownloadZip: document.getElementById('btnBulkDownloadZip'),
  bulkZipCount: document.getElementById('bulkZipCount'),
  btnBulkDelete: document.getElementById('btnBulkDelete'),
  bulkDeleteCount: document.getElementById('bulkDeleteCount'),
  galleryGrid: document.getElementById('galleryGrid'),
  galleryEmpty: document.getElementById('galleryEmpty'),

  // Lightbox
  lightboxModal: document.getElementById('lightboxModal'),
  lightboxBackdrop: document.getElementById('lightboxBackdrop'),
  lbPrev: document.getElementById('lbPrev'),
  lbNext: document.getElementById('lbNext'),
  lbClose: document.getElementById('lbClose'),
  lbVersionBadge: document.getElementById('lbVersionBadge'),
  lbTitle: document.getElementById('lbTitle'),
  lbCounter: document.getElementById('lbCounter'),
  lbImage: document.getElementById('lbImage'),
  lbRename: document.getElementById('lbRename'),
  lbOpenEditor: document.getElementById('lbOpenEditor'),
  lbDownload: document.getElementById('lbDownload'),
  lbFlagBtn: document.getElementById('lbFlagBtn'),
  lbOkBtn: document.getElementById('lbOkBtn'),
  lbStars: document.getElementById('lbStars'),
  lbNoteInput: document.getElementById('lbNoteInput'),
  lbPromptPreview: document.getElementById('lbPromptPreview'),

  // Rename modal
  renameModal: document.getElementById('renameModal'),
  renameBackdrop: document.getElementById('renameBackdrop'),
  renameForm: document.getElementById('renameForm'),
  renameInput: document.getElementById('renameInput'),
  btnCancelRename: document.getElementById('btnCancelRename'),
};

let toastTimer = null;
function showToast(msg, isError = false) {
  el.toast.textContent = msg;
  el.toast.classList.toggle('error', isError);
  el.toast.classList.remove('hidden');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.toast.classList.add('hidden'), isError ? 5500 : 3200);
}

function setLoading(isLoading, text = 'Processing with Nano Banana 3...') {
  state.busy = isLoading;
  el.loadingText.textContent = text;
  el.stageLoading.classList.toggle('hidden', !isLoading);
}

function escapeHtml(str) {
  return String(str || '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

function formatTime(isoStr) {
  if (!isoStr) return '';
  try {
    const d = new Date(isoStr);
    return d.toLocaleString('en-US', { month: 'short', day: '2-digit', hour: '2-digit', minute: '2-digit' });
  } catch {
    return '';
  }
}

// --- API Health & Database Sync ---
async function checkHealth() {
  try {
    const res = await fetch('/api/health');
    const data = await res.json();
    document.getElementById('podLabLink').hidden = !data.pod_enabled;
    if (data.token_configured) {
      el.tokenStatus.textContent = 'API Ready';
      el.tokenStatus.classList.add('ok');
    } else {
      el.tokenStatus.textContent = 'Missing API Key';
      el.tokenStatus.classList.add('err');
    }
  } catch {
    el.tokenStatus.textContent = 'Backend Offline';
    el.tokenStatus.classList.add('err');
  }
}

async function refreshDatabaseLists() {
  try {
    const res = await fetch('/api/images');
    const data = await res.json();
    state.allImages = data.images || [];
    state.productIds = data.product_ids || [];
    state.stats = data.stats || state.stats;

    updateGlobalStatsUI();
    updateProductIdOptions();
    updateProductFilenamePreview();
    renderVersionsPanel();

    if (state.currentImage) {
      const updated = state.allImages.find((i) => i.image_id === state.currentImage.image_id);
      if (updated) {
        state.currentImage = updated;
        renderStageReviewBar();
      }
      await loadLineageForCurrent();
    }

    if (state.viewMode === 'gallery') {
      await loadFilteredGallery();
    }
  } catch (err) {
    console.error('Database sync error:', err);
  }
}

function sanitizeProductIdClient(raw) {
  return String(raw || '')
    .trim()
    .replace(/\s+/g, '-')
    .replace(/[^A-Za-z0-9_-]/g, '')
    .replace(/[-_]{2,}/g, '-')
    .replace(/^[-_]+|[-_]+$/g, '')
    .slice(0, 64);
}

function updateProductFilenamePreview() {
  const pid = sanitizeProductIdClient(el.genProductId.value);
  if (!pid) {
    el.productFilenamePreview.textContent = 'Auto filename';
    return;
  }
  const re = new RegExp(`^${pid.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}_(\\d+)\\.png$`, 'i');
  let maxN = 0;
  state.allImages.forEach((img) => {
    const m = re.exec(img.image_id || '');
    if (m) maxN = Math.max(maxN, parseInt(m[1], 10));
  });
  const nextNum = String(maxN + 1).padStart(2, '0');
  el.productFilenamePreview.textContent = `Next: ${pid}_${nextNum}.png`;
}

function updateProductIdOptions() {
  const currentFilter = state.galleryFilters.productId;
  el.productIdDatalist.innerHTML = state.productIds
    .map((pid) => `<option value="${escapeHtml(pid)}"></option>`)
    .join('');

  el.filterProductId.innerHTML =
    `<option value="">All Products (${state.productIds.length})</option>` +
    state.productIds
      .map(
        (pid) =>
          `<option value="${escapeHtml(pid)}" ${pid === currentFilter ? 'selected' : ''}>SKU: ${escapeHtml(pid)}</option>`
      )
      .join('');
}

function updateGlobalStatsUI() {
  const s = state.stats;
  el.galleryCountPill.textContent = s.total;
  el.flaggedCountBadge.textContent = s.flagged;
  el.costBadge.textContent = `~$${(s.total_cost_usd || 0).toFixed(3)}`;
  el.galleryStatsText.textContent = `${s.total} versions (${s.groups} groups) · ${s.flagged} flagged · ${s.approved} OK · ${s.rating_3} rated ★★★`;

  if (s.total > 0) {
    el.savedCountText.textContent = s.total;
    el.btnOpenSavedGallery.classList.remove('hidden');
  } else {
    el.btnOpenSavedGallery.classList.add('hidden');
  }
}

async function loadLineageForCurrent() {
  if (!state.currentImage) {
    state.currentLineage = [];
    el.lineageSection.classList.add('hidden');
    return;
  }
  try {
    const res = await fetch(`/api/images/${encodeURIComponent(state.currentImage.image_id)}/versions`);
    const data = await res.json();
    state.currentLineage = data.versions || [];
    renderVersionsPanel();
    updateStageComparisonControls();
  } catch {
    state.currentLineage = [];
  }
}

function updateStageComparisonControls() {
  if (!state.currentImage || state.currentLineage.length < 2) {
    el.btnCompare.disabled = true;
    el.btnUndo.disabled = true;
    return;
  }
  const idx = state.currentLineage.findIndex((v) => v.image_id === state.currentImage.image_id);
  el.btnUndo.disabled = idx <= 0;
  el.btnCompare.disabled = idx <= 0;
  el.compareImage.src = state.currentLineage[0].url;
}

// --- Review Persistence (Flag / OK / 1-3 Stars / Note) ---
async function patchImageReview(imageId, payload) {
  const res = await fetch(`/api/images/${encodeURIComponent(imageId)}/review`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  const updated = await res.json();
  if (!res.ok) throw new Error(updated.detail || 'Failed to save review');

  const idx = state.allImages.findIndex((i) => i.image_id === imageId);
  if (idx >= 0) state.allImages[idx] = updated;
  const lIdx = state.currentLineage.findIndex((i) => i.image_id === imageId);
  if (lIdx >= 0) state.currentLineage[lIdx] = updated;
  const gIdx = state.galleryItems.findIndex((i) => i.image_id === imageId);
  if (gIdx >= 0) state.galleryItems[gIdx] = updated;
  if (state.currentImage?.image_id === imageId) {
    state.currentImage = updated;
    renderStageReviewBar();
  }

  await refreshDatabaseLists();
  if (state.lightboxIndex >= 0) renderLightboxCurrent();
  return updated;
}

async function deleteImageById(imageId) {
  if (!confirm('Permanently delete this image version from the database and disk?')) return;
  try {
    const res = await fetch(`/api/images/${encodeURIComponent(imageId)}`, { method: 'DELETE' });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || 'Delete failed');
    if (state.currentImage?.image_id === imageId) {
      state.currentImage = null;
      el.canvasWrapper.classList.add('hidden');
      el.stageReviewBar.classList.add('hidden');
      el.stageMeta.classList.add('hidden');
      el.emptyStage.classList.remove('hidden');
      el.btnDownload.disabled = true;
    }
    showToast('Version deleted.');
    await refreshDatabaseLists();
  } catch (err) {
    showToast(err.message, true);
  }
}

// --- Stage Review Bar ---
function renderStageReviewBar() {
  const img = state.currentImage;
  if (!img) {
    el.stageReviewBar.classList.add('hidden');
    return;
  }
  el.stageReviewBar.classList.remove('hidden');
  el.stageVersionChip.textContent = `v${img.version_number || 1}` + (img.version_count > 1 ? ` / ${img.version_count}` : '');
  el.stageFilenameBtn.textContent = img.image_id;
  el.stageFlagBtn.classList.toggle('active-flag', !!img.flagged);
  el.stageOkBtn.classList.toggle('active-ok', img.review_status === 'approved');
  el.stageStars.querySelectorAll('.star-btn').forEach((btn) => {
    const s = parseInt(btn.dataset.star, 10);
    btn.classList.toggle('filled', s <= (img.rating || 0));
  });
  if (document.activeElement !== el.stageReviewNote) {
    el.stageReviewNote.value = img.review_note || '';
  }
}

// --- File Rename Modal ---
function openRenameModal(imageId) {
  state.renameTargetId = imageId;
  const stem = imageId.replace(/\.(png|jpg|jpeg|webp)$/i, '');
  el.renameInput.value = stem;
  el.renameModal.classList.remove('hidden');
  setTimeout(() => {
    el.renameInput.focus();
    el.renameInput.select();
  }, 20);
}

function closeRenameModal() {
  state.renameTargetId = null;
  el.renameModal.classList.add('hidden');
}

async function submitRename(evt) {
  evt.preventDefault();
  const oldId = state.renameTargetId;
  const newName = el.renameInput.value.trim();
  if (!oldId || !newName) return;

  try {
    const res = await fetch(`/api/images/${encodeURIComponent(oldId)}/rename`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ new_name: newName }),
    });
    const updated = await res.json();
    if (!res.ok) throw new Error(updated.detail || 'Rename failed');

    // Migrate cached components and active selection references
    listing.renamePhoto(oldId, updated.image_id);
    if (state.componentsByImage[oldId]) {
      state.componentsByImage[updated.image_id] = state.componentsByImage[oldId];
      delete state.componentsByImage[oldId];
    }
    if (state.selectedIds.has(oldId)) {
      state.selectedIds.delete(oldId);
      state.selectedIds.add(updated.image_id);
    }
    if (state.galleryFilters.rootId === oldId) {
      state.galleryFilters.rootId = updated.root_id;
    }
    if (state.currentImage?.image_id === oldId) {
      state.currentImage = updated;
      el.stageImage.src = updated.url;
      renderStageReviewBar();
      updateStageHints();
    }

    closeRenameModal();
    await refreshDatabaseLists();
    if (state.lightboxIndex >= 0) renderLightboxCurrent();
    showToast(`Renamed to ${updated.image_id}`);
  } catch (err) {
    showToast(err.message, true);
  }
}

// --- View Mode & Tool Navigation ---
function setViewMode(mode, targetTool = null) {
  const isListing = mode === 'listing';
  const isPod = mode === 'pod';
  if (!isListing && state.viewMode === 'listing' && !listing.canLeave()) return;
  document.getElementById('modeBtnProducts').classList.remove('active');
  state.viewMode = mode;
  document.getElementById('podWorkspace').classList.toggle('hidden', !isPod);
  document.getElementById('podLabLink').classList.toggle('active', isPod);
  if (isPod) podLab.open();
  const isGallery = mode === 'gallery';
  document.body.classList.toggle('listing-mode', isListing || isPod);
  document.getElementById('listingWorkspace').classList.toggle('hidden', !isListing);
  document.getElementById('modeBtnListing').classList.toggle('active', isListing);
  if (isListing || isPod || /^#(products|listing|pod)(?:\/|$)/.test(location.hash)) {
    history.replaceState(null, '', '/' + location.search + (isListing ? '#listing' : isPod ? '#pod' : ''));
  }
  el.editorWorkspace.classList.toggle('hidden', isGallery || isListing || isPod);
  el.galleryWorkspace.classList.toggle('hidden', !isGallery);

  if (isListing || isGallery || isPod) {
    el.modeBtnCreate.classList.remove('active');
    el.modeBtnEdit.classList.remove('active');
    el.modeBtnGallery.classList.toggle('active', isGallery);
    if (isGallery) loadFilteredGallery();
  } else {
    el.modeBtnGallery.classList.remove('active');
    switchTool(targetTool || state.activeTool);
  }
}

function switchTool(toolName) {
  if (['listing', 'pod'].includes(state.viewMode)) return setViewMode('editor', toolName);
  state.viewMode = 'editor';
  state.activeTool = toolName;
  el.editorWorkspace.classList.remove('hidden');
  el.galleryWorkspace.classList.add('hidden');

  document.querySelectorAll('.rail-btn').forEach((btn) => {
    btn.classList.toggle('active', btn.dataset.tool === toolName);
  });
  document.querySelectorAll('.tool-panel').forEach((panel) => {
    panel.classList.toggle('active', panel.id === `panel-${toolName}`);
  });

  const isCreate = toolName === 'generate';
  el.modeBtnCreate.classList.toggle('active', isCreate);
  el.modeBtnEdit.classList.toggle('active', !isCreate);
  el.modeBtnGallery.classList.remove('active');

  el.maskCanvas.classList.toggle('interactive', toolName === 'brush');
  el.pinsLayer.classList.toggle('hidden', toolName !== 'select' || !state.currentImage);

  updateStageHints();
  renderPreviewOverlay();

  if (toolName === 'select' && state.currentImage && !state.componentsByImage[state.currentImage.image_id] && !state.busy) {
    analyzeCurrentImage(false);
  }
}

function updateStageHints() {
  if (!state.currentImage) return;
  el.metaResolution.textContent = `${state.currentImage.width} × ${state.currentImage.height} px · ${state.currentImage.label}`;
  const hints = {
    generate: 'Generate new variations or add this photo as a reference (+ Use current photo)',
    select: state.selectedComponent
      ? `Selected component: ${state.selectedComponent.title} (${state.selectEditMode === 'smart_select' ? 'Smart Context' : 'Strict Mask Lock'})`
      : 'Click a glowing hotspot or a card on the left to edit a specific component',
    brush: 'Paint the exact region on the image you want to regenerate',
    global: 'Global edit across the entire image',
    history: `${state.stats.total} images saved in database`,
  };
  el.metaModeHint.textContent = hints[state.activeTool] || '';
}

// --- Reference Images Manager ---
function addUploadedReferences(files) {
  const incoming = Array.from(files || []).filter((f) => f.type.startsWith('image/'));
  if (!incoming.length) return;
  for (const file of incoming) {
    if (state.references.length >= 6) {
      showToast('Maximum 6 reference images allowed.', true);
      break;
    }
    const defaultRole =
      state.references.length === 0
        ? 'exact product subject'
        : state.references.length === 1
        ? 'background, lighting and composition'
        : '';
    state.references.push({
      id: `ref_${Date.now()}_${Math.random().toString(36).slice(2, 7)}`,
      source: 'upload',
      file,
      previewUrl: URL.createObjectURL(file),
      name: file.name,
      role: defaultRole,
    });
  }
  renderReferencesList();
}

function addExistingImageAsReference(imgObj, defaultRole = '') {
  if (!imgObj) return;
  if (state.references.length >= 6) {
    showToast('Maximum 6 reference images allowed.', true);
    return;
  }
  state.references.push({
    id: `ref_${Date.now()}_${Math.random().toString(36).slice(2, 7)}`,
    source: 'existing',
    image_id: imgObj.image_id,
    previewUrl: imgObj.url,
    name: imgObj.label || imgObj.image_id,
    role: defaultRole || (state.references.length === 0 ? 'exact product subject' : ''),
  });
  renderReferencesList();
  showToast(`Added as Image ${state.references.length} in references.`);
}

function renderReferencesList() {
  el.refList.innerHTML = '';
  el.btnClearRefs.classList.toggle('hidden', state.references.length === 0);

  state.references.forEach((ref, idx) => {
    const num = idx + 1;
    const card = document.createElement('div');
    card.className = 'ref-card';
    const optionsHtml = ROLE_OPTIONS.map(
      (opt) => `<option value="${opt.value}" ${opt.value === ref.role ? 'selected' : ''}>${opt.label}</option>`
    ).join('');

    card.innerHTML = `
      <div class="ref-thumb-wrap">
        <img src="${ref.previewUrl}" alt="Image ${num}" />
        <span class="ref-badge">Image ${num}</span>
      </div>
      <div class="ref-meta">
        <div class="ref-name" title="${escapeHtml(ref.name)}">${escapeHtml(ref.name)}</div>
        <select class="ref-role-select">${optionsHtml}</select>
      </div>
      <div class="ref-actions">
        <button class="ref-act-btn up-btn" title="Move up" ${idx === 0 ? 'disabled' : ''}>↑</button>
        <button class="ref-act-btn down-btn" title="Move down" ${idx === state.references.length - 1 ? 'disabled' : ''}>↓</button>
        <button class="ref-act-btn danger del-btn" title="Remove">×</button>
      </div>
    `;

    card.querySelector('.ref-role-select').addEventListener('change', (e) => { ref.role = e.target.value; });
    card.querySelector('.up-btn').addEventListener('click', () => {
      if (idx > 0) {
        [state.references[idx - 1], state.references[idx]] = [state.references[idx], state.references[idx - 1]];
        renderReferencesList();
      }
    });
    card.querySelector('.down-btn').addEventListener('click', () => {
      if (idx < state.references.length - 1) {
        [state.references[idx + 1], state.references[idx]] = [state.references[idx], state.references[idx + 1]];
        renderReferencesList();
      }
    });
    card.querySelector('.del-btn').addEventListener('click', () => {
      state.references.splice(idx, 1);
      renderReferencesList();
    });
    el.refList.appendChild(card);
  });
}

// --- Load Image into Stage ---
async function openImageInEditor(record, autoOpenSelect = false) {
  state.currentImage = record;
  state.selectedComponent = null;
  state.hoveredComponentId = null;

  el.emptyStage.classList.add('hidden');
  el.canvasWrapper.classList.remove('hidden');
  el.stageMeta.classList.remove('hidden');
  el.btnDownload.disabled = false;
  el.btnAddCurrentAsRef.classList.remove('hidden');

  renderStageReviewBar();

  el.stageImage.onload = () => {
    syncCanvasSizes();
    clearMaskCanvas();
    renderComponentsUI();
    updateStageHints();
    if (autoOpenSelect) {
      switchTool('select');
    } else if (state.activeTool === 'select' && !state.componentsByImage[record.image_id] && !state.busy) {
      analyzeCurrentImage(false);
    }
  };
  el.stageImage.src = record.url;

  await loadLineageForCurrent();
}

function syncCanvasSizes() {
  if (!state.currentImage) return;
  el.previewCanvas.width = state.currentImage.width;
  el.previewCanvas.height = state.currentImage.height;
  el.maskCanvas.width = state.currentImage.width;
  el.maskCanvas.height = state.currentImage.height;
}

function clearMaskCanvas() {
  const ctx = el.maskCanvas.getContext('2d');
  ctx.clearRect(0, 0, el.maskCanvas.width, el.maskCanvas.height);
  state.maskHasStrokes = false;
}

// --- Versions Side Panel ---
function buildVersionRow(item) {
  const div = document.createElement('div');
  div.className = `history-item ${state.currentImage?.image_id === item.image_id ? 'active' : ''}`;
  const badges = [
    `<span class="mini-tag">v${item.version_number || 1}</span>`,
    item.flagged ? `<span class="mini-tag flag">⚑</span>` : '',
    item.review_status === 'approved' ? `<span class="mini-tag ok">✓ OK</span>` : '',
    item.rating > 0 ? `<span class="mini-tag stars">${'★'.repeat(item.rating)}</span>` : '',
  ].filter(Boolean).join('');

  div.innerHTML = `
    <img src="${item.url}" alt="" />
    <div class="history-info">
      <div class="history-label-row">
        <div class="history-label">${escapeHtml(item.label)}</div>
      </div>
      <div class="history-sub">${badges} <span>${formatTime(item.created_at)}</span></div>
    </div>
    <button class="mini-link-btn use-ref-btn" title="Use as reference in Create New">+ Ref</button>
  `;
  div.querySelector('.use-ref-btn').addEventListener('click', (e) => {
    e.stopPropagation();
    addExistingImageAsReference(item);
    switchTool('generate');
  });
  div.addEventListener('click', () => {
    openImageInEditor(item, false);
  });
  return div;
}

function renderVersionsPanel() {
  el.lineageList.innerHTML = '';
  if (state.currentImage && state.currentLineage.length > 0) {
    el.lineageSection.classList.remove('hidden');
    state.currentLineage.forEach((v) => el.lineageList.appendChild(buildVersionRow(v)));
  } else {
    el.lineageSection.classList.add('hidden');
  }

  el.historyList.innerHTML = '';
  if (state.allImages.length === 0) {
    el.historyList.innerHTML = '<div class="empty-card">No images saved in the database yet.</div>';
    return;
  }
  state.allImages.forEach((item) => el.historyList.appendChild(buildVersionRow(item)));
}

// --- Upload / Generate / Analyze / Edit / Cutout ---
async function handleUploadFile(file) {
  if (!file) return;
  const fd = new FormData();
  fd.append('file', file);
  const pid = sanitizeProductIdClient(el.genProductId.value);
  if (pid) fd.append('product_id', pid);
  if (!state.currentImage) {
    el.emptyStage.classList.add('hidden');
    el.canvasWrapper.classList.remove('hidden');
  }
  setLoading(true, 'Uploading and saving to database...');
  try {
    const res = await fetch('/api/upload', { method: 'POST', body: fd });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || 'Upload failed');
    setLoading(false);
    await refreshDatabaseLists();
    await openImageInEditor(data, true);
    showToast(`Photo saved as ${data.image_id}. Detecting components...`);
  } catch (err) {
    setLoading(false);
    if (!state.currentImage) {
      el.emptyStage.classList.remove('hidden');
      el.canvasWrapper.classList.add('hidden');
    }
    showToast(err.message, true);
  }
}

async function handleMagicPrompt() {
  const raw = el.genPrompt.value.trim();
  if (!raw) {
    showToast('Write a quick idea first, then click Magic Prompt.', true);
    el.genPrompt.focus();
    return;
  }

  const btnSpan = el.btnMagicPrompt.querySelector('span');
  el.btnMagicPrompt.disabled = true;
  if (btnSpan) btnSpan.textContent = 'Enhancing...';

  const fd = new FormData();
  fd.append('prompt', raw);
  fd.append('style', el.magicStyle.value);
  fd.append('aspect_ratio', el.genAspect.value);

  const meta = state.references.map((r) => ({
    source: r.source,
    image_id: r.image_id || null,
    role: r.role || '',
  }));
  fd.append('reference_meta', JSON.stringify(meta));
  state.references.forEach((r) => {
    if (r.source === 'upload' && r.file) fd.append('references', r.file);
  });

  try {
    const res = await fetch('/api/enhance-prompt', { method: 'POST', headers: await studioModel.headers(), body: fd });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || 'Magic Prompt failed');

    state.lastRawGenPrompt = raw;
    el.genPrompt.value = data.enhanced_prompt;
    el.btnUndoMagicGen.classList.remove('hidden');
    const refMsg = data.references_inspected > 0 ? ` using ${data.references_inspected} ref(s)` : '';
    showToast(`Prompt enhanced${refMsg}${data.estimated_cost_usd == null ? "" : " (~$" + data.estimated_cost_usd + ")"}. Review or tweak before generating.`);
  } catch (err) {
    showToast(err.message, true);
  } finally {
    el.btnMagicPrompt.disabled = false;
    if (btnSpan) btnSpan.textContent = 'Magic Prompt';
  }
}

async function handleRefineComponentPrompt() {
  if (!state.currentImage || !state.selectedComponent) return;
  const raw = el.componentPrompt.value.trim();
  if (!raw) {
    showToast('Write a quick edit idea first, then click Refine.', true);
    el.componentPrompt.focus();
    return;
  }

  const btnSpan = el.btnRefineCompPrompt.querySelector('span');
  el.btnRefineCompPrompt.disabled = true;
  if (btnSpan) btnSpan.textContent = 'Refining...';

  try {
    const res = await fetch('/api/refine-edit-prompt', {
      method: 'POST',
      headers: { ...await studioModel.headers(), 'Content-Type': 'application/json' },
      body: JSON.stringify({
        image_id: state.currentImage.image_id,
        prompt: raw,
        component_title: state.selectedComponent.title || '',
        component_description: state.selectedComponent.description || '',
        mode: state.selectEditMode,
      }),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || 'Prompt refine failed');

    state.lastRawCompPrompt = raw;
    el.componentPrompt.value = data.enhanced_prompt;
    el.btnUndoMagicComp.classList.remove('hidden');
    showToast(`Edit instruction refined${data.estimated_cost_usd == null ? "" : " (~$" + data.estimated_cost_usd + ")"}. Review before applying.`);
  } catch (err) {
    showToast(err.message, true);
  } finally {
    el.btnRefineCompPrompt.disabled = false;
    if (btnSpan) btnSpan.textContent = 'Refine';
  }
}

async function handleGenerate() {
  const prompt = el.genPrompt.value.trim();
  if (!prompt) {
    showToast('Please enter a prompt to generate a photo.', true);
    el.genPrompt.focus();
    return;
  }

  const fd = new FormData();
  fd.append('prompt', prompt);
  fd.append('aspect_ratio', el.genAspect.value);
  fd.append('image_size', el.genSize.value);
  fd.append('thinking_level', el.genThinking.value);
  const pid = sanitizeProductIdClient(el.genProductId.value);
  if (pid) fd.append('product_id', pid);

  const meta = state.references.map((r) => ({
    source: r.source,
    image_id: r.image_id || null,
    role: r.role || '',
  }));
  fd.append('reference_meta', JSON.stringify(meta));
  state.references.forEach((r) => {
    if (r.source === 'upload' && r.file) fd.append('references', r.file);
  });

  if (!state.currentImage) {
    el.emptyStage.classList.add('hidden');
    el.canvasWrapper.classList.remove('hidden');
  }
  const refNote = state.references.length ? ` with ${state.references.length} ref(s)` : '';
  setLoading(true, `Generating ${el.genSize.value}${refNote} with Nano Banana 3...`);
  try {
    const res = await fetch('/api/generate', { method: 'POST', body: fd });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || 'Generation failed');
    setLoading(false);
    await refreshDatabaseLists();
    await openImageInEditor(data, el.chkAutoSelect.checked);
    showToast(`Photo generated and saved as ${data.image_id}.`);
  } catch (err) {
    setLoading(false);
    if (!state.currentImage) {
      el.emptyStage.classList.remove('hidden');
      el.canvasWrapper.classList.add('hidden');
    }
    showToast(err.message, true);
  }
}

async function analyzeCurrentImage(force = false) {
  if (!state.currentImage) {
    showToast('Upload or generate a photo first.', true);
    return;
  }
  const imageId = state.currentImage.image_id;
  if (!force && state.componentsByImage[imageId]) {
    renderComponentsUI();
    return;
  }

  setLoading(true, 'Detecting selectable scene components...');
  try {
    const res = await fetch('/api/analyze-components', {
      method: 'POST',
      headers: { ...await studioModel.headers(), 'Content-Type': 'application/json' },
      body: JSON.stringify({ image_id: imageId, force }),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || 'Component analysis failed');

    state.componentsByImage[imageId] = data.components || [];
    renderComponentsUI();
    showToast(
      data.cached
        ? `Loaded ${state.componentsByImage[imageId].length} cached components from DB ($0).`
        : `Detected ${state.componentsByImage[imageId].length} selectable components.`
    );
  } catch (err) {
    showToast(err.message, true);
  } finally {
    setLoading(false);
  }
}

function drawCroppedThumb(canvasEl, box2d) {
  if (!el.stageImage.complete || !el.stageImage.naturalWidth) return;
  const iw = el.stageImage.naturalWidth;
  const ih = el.stageImage.naturalHeight;
  const [ymin, xmin, ymax, xmax] = box2d;
  let sx = (xmin / 1000) * iw;
  let sy = (ymin / 1000) * ih;
  let sw = Math.max(16, ((xmax - xmin) / 1000) * iw);
  let sh = Math.max(16, ((ymax - ymin) / 1000) * ih);

  const side = Math.min(Math.max(iw, ih), Math.max(sw, sh) * 1.28);
  const cx = sx + sw / 2;
  const cy = sy + sh / 2;
  sx = Math.max(0, Math.min(iw - side, cx - side / 2));
  sy = Math.max(0, Math.min(ih - side, cy - side / 2));
  const actualSide = Math.min(side, iw - sx, ih - sy);

  const ctx = canvasEl.getContext('2d');
  ctx.clearRect(0, 0, canvasEl.width, canvasEl.height);
  ctx.drawImage(el.stageImage, sx, sy, actualSide, actualSide, 0, 0, canvasEl.width, canvasEl.height);
}

function renderComponentsUI() {
  const imageId = state.currentImage?.image_id;
  const comps = imageId ? state.componentsByImage[imageId] : null;
  el.pinsLayer.innerHTML = '';
  el.componentList.innerHTML = '';

  if (!comps || comps.length === 0) {
    el.selectEmptyHint.classList.remove('hidden');
    el.selectDetailView.classList.add('hidden');
    el.selectListView.classList.remove('hidden');
    return;
  }

  el.selectEmptyHint.classList.add('hidden');

  if (state.selectedComponent) {
    el.selectListView.classList.add('hidden');
    el.selectDetailView.classList.remove('hidden');
    el.selectedTitle.textContent = state.selectedComponent.title;
    el.selectedDesc.textContent = state.selectedComponent.description;
    el.selectedColors.innerHTML = (state.selectedComponent.colors || [])
      .map((hex) => `<span class="color-dot" style="background:${hex}"></span>`)
      .join('');
    drawCroppedThumb(el.selectedThumb, state.selectedComponent.box_2d);
  } else {
    el.selectDetailView.classList.add('hidden');
    el.selectListView.classList.remove('hidden');
  }

  comps.forEach((comp) => {
    const card = document.createElement('div');
    card.className = 'comp-card';
    card.dataset.id = comp.id;

    const thumb = document.createElement('canvas');
    thumb.className = 'comp-thumb';
    thumb.width = 128;
    thumb.height = 128;
    drawCroppedThumb(thumb, comp.box_2d);

    const body = document.createElement('div');
    body.className = 'comp-body';
    const dotsHtml = (comp.colors || []).map((hex) => `<span class="color-dot" style="background:${hex}"></span>`).join('');
    body.innerHTML = `
      <div class="comp-title">${escapeHtml(comp.title)}</div>
      <div class="comp-desc">${escapeHtml(comp.description)}</div>
      <div class="color-dots">${dotsHtml}</div>
    `;

    const chev = document.createElement('div');
    chev.className = 'comp-chevron';
    chev.innerHTML = `<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="m9 18 6-6-6-6"/></svg>`;

    card.appendChild(thumb);
    card.appendChild(body);
    card.appendChild(chev);

    card.addEventListener('mouseenter', () => {
      state.hoveredComponentId = comp.id;
      highlightPin(comp.id, true);
      renderPreviewOverlay();
    });
    card.addEventListener('mouseleave', () => {
      state.hoveredComponentId = null;
      highlightPin(comp.id, false);
      renderPreviewOverlay();
    });
    card.addEventListener('click', () => selectComponent(comp));
    el.componentList.appendChild(card);

    const pin = document.createElement('button');
    pin.className = `hotspot-pin ${state.selectedComponent?.id === comp.id ? 'active' : ''}`;
    pin.dataset.id = comp.id;
    pin.dataset.title = comp.title;
    pin.style.left = `${(comp.anchor[0] / 10).toFixed(2)}%`;
    pin.style.top = `${(comp.anchor[1] / 10).toFixed(2)}%`;

    pin.addEventListener('mouseenter', () => {
      state.hoveredComponentId = comp.id;
      highlightCard(comp.id, true);
      renderPreviewOverlay();
    });
    pin.addEventListener('mouseleave', () => {
      state.hoveredComponentId = null;
      highlightCard(comp.id, false);
      renderPreviewOverlay();
    });
    pin.addEventListener('click', (e) => {
      e.stopPropagation();
      selectComponent(comp);
    });
    el.pinsLayer.appendChild(pin);
  });

  el.pinsLayer.classList.toggle('hidden', state.activeTool !== 'select');
  renderPreviewOverlay();
}

function highlightPin(id, on) {
  const p = el.pinsLayer.querySelector(`.hotspot-pin[data-id="${CSS.escape(id)}"]`);
  if (p) p.classList.toggle('active', on || state.selectedComponent?.id === id);
}

function highlightCard(id, on) {
  const c = el.componentList.querySelector(`.comp-card[data-id="${CSS.escape(id)}"]`);
  if (c) c.classList.toggle('hovered', on);
}

function selectComponent(comp) {
  state.selectedComponent = comp;
  renderComponentsUI();
  updateStageHints();
  el.componentPrompt.focus();
}

function renderPreviewOverlay() {
  const ctx = el.previewCanvas.getContext('2d');
  ctx.clearRect(0, 0, el.previewCanvas.width, el.previewCanvas.height);

  if (state.activeTool !== 'select' || !state.currentImage) return;
  const comps = state.componentsByImage[state.currentImage.image_id] || [];
  const target = comps.find((c) => c.id === state.hoveredComponentId) || state.selectedComponent;
  if (!target) return;

  const w = el.previewCanvas.width;
  const h = el.previewCanvas.height;
  ctx.save();

  const pts = target.polygon && target.polygon.length >= 3
    ? target.polygon.map(([x, y]) => [(x / 1000) * w, (y / 1000) * h])
    : (() => {
        const [ymin, xmin, ymax, xmax] = target.box_2d;
        return [
          [(xmin / 1000) * w, (ymin / 1000) * h],
          [(xmax / 1000) * w, (ymin / 1000) * h],
          [(xmax / 1000) * w, (ymax / 1000) * h],
          [(xmin / 1000) * w, (ymax / 1000) * h],
        ];
      })();

  ctx.beginPath();
  pts.forEach(([x, y], i) => (i === 0 ? ctx.moveTo(x, y) : ctx.lineTo(x, y)));
  ctx.closePath();

  ctx.fillStyle = state.selectedComponent?.id === target.id ? 'rgba(246, 185, 99, 0.30)' : 'rgba(255, 255, 255, 0.22)';
  ctx.fill();
  ctx.lineWidth = Math.max(2, w / 340);
  ctx.strokeStyle = state.selectedComponent?.id === target.id ? 'rgba(255, 224, 170, 0.95)' : 'rgba(255, 255, 255, 0.85)';
  ctx.shadowColor = 'rgba(255, 255, 255, 0.65)';
  ctx.shadowBlur = 14;
  ctx.stroke();
  ctx.restore();
}

function stampComponentToBrushMask(comp) {
  clearMaskCanvas();
  const ctx = el.maskCanvas.getContext('2d');
  const w = el.maskCanvas.width;
  const h = el.maskCanvas.height;
  const pts = comp.polygon && comp.polygon.length >= 3
    ? comp.polygon.map(([x, y]) => [(x / 1000) * w, (y / 1000) * h])
    : (() => {
        const [ymin, xmin, ymax, xmax] = comp.box_2d;
        return [
          [(xmin / 1000) * w, (ymin / 1000) * h],
          [(xmax / 1000) * w, (ymin / 1000) * h],
          [(xmax / 1000) * w, (ymax / 1000) * h],
          [(xmin / 1000) * w, (ymax / 1000) * h],
        ];
      })();

  ctx.save();
  ctx.beginPath();
  pts.forEach(([x, y], i) => (i === 0 ? ctx.moveTo(x, y) : ctx.lineTo(x, y)));
  ctx.closePath();
  ctx.fillStyle = 'rgba(246, 185, 99, 0.58)';
  ctx.fill();
  ctx.restore();
  state.maskHasStrokes = true;
}

// --- Brush ---
function getCanvasCoords(evt) {
  const rect = el.maskCanvas.getBoundingClientRect();
  const scaleX = el.maskCanvas.width / rect.width;
  const scaleY = el.maskCanvas.height / rect.height;
  return {
    x: (evt.clientX - rect.left) * scaleX,
    y: (evt.clientY - rect.top) * scaleY,
    radius: (state.brushSize / 2) * scaleX,
  };
}

function paintAt(evt) {
  const { x, y, radius } = getCanvasCoords(evt);
  const ctx = el.maskCanvas.getContext('2d');
  ctx.save();
  if (state.brushMode === 'erase') {
    ctx.globalCompositeOperation = 'destination-out';
    ctx.fillStyle = 'rgba(0,0,0,1)';
  } else {
    ctx.globalCompositeOperation = 'source-over';
    ctx.fillStyle = 'rgba(246, 185, 99, 0.58)';
    state.maskHasStrokes = true;
  }
  ctx.beginPath();
  ctx.arc(x, y, radius, 0, Math.PI * 2);
  ctx.fill();
  ctx.restore();
}

function exportBinaryMaskDataUrl() {
  const w = el.maskCanvas.width;
  const h = el.maskCanvas.height;
  const srcData = el.maskCanvas.getContext('2d').getImageData(0, 0, w, h).data;
  const off = document.createElement('canvas');
  off.width = w;
  off.height = h;
  const outCtx = off.getContext('2d');
  const outImg = outCtx.createImageData(w, h);
  let hasWhite = false;
  for (let i = 0; i < srcData.length; i += 4) {
    const v = srcData[i + 3] > 20 ? 255 : 0;
    if (v === 255) hasWhite = true;
    outImg.data[i] = v;
    outImg.data[i + 1] = v;
    outImg.data[i + 2] = v;
    outImg.data[i + 3] = 255;
  }
  if (!hasWhite) return null;
  outCtx.putImageData(outImg, 0, 0);
  return off.toDataURL('image/png');
}

function clearComponentReference() {
  state.componentRefDataUrl = null;
  state.componentRefName = null;
  el.compRefLabel.textContent = '+ Attach reference image to replace or match';
  el.btnClearCompRef.classList.add('hidden');
  el.compRefInput.value = '';
}

function setSelectEditMode(mode) {
  state.selectEditMode = mode;
  const isSmart = mode === 'smart_select';
  el.selectModeSmart.classList.toggle('active', isSmart);
  el.selectModeHard.classList.toggle('active', !isSmart);
  el.selectThinkingGroup.classList.toggle('hidden', !isSmart);
  el.selectDilateGroup.classList.toggle('hidden', isSmart);
  el.selectModeHint.textContent = isSmart
    ? 'Full-scene aware: can rotate, lay flat, move, or resize this object relative to the scene.'
    : 'Pixel-locked inside silhouette only: best for changing color/material in-place without moving edges.';
  el.btnApplyComponentEdit.textContent = isSmart
    ? 'Apply Smart Edit (Full Context)'
    : 'Apply Hard Mask Edit (Pixel-Locked)';
  updateStageHints();
}

async function applyComponentEdit() {
  if (!state.currentImage || !state.selectedComponent) return;
  const prompt = el.componentPrompt.value.trim();
  if (!prompt) {
    showToast('Describe what you want to change in this component.', true);
    return;
  }

  const size = el.selectImageSize.value;
  const title = state.selectedComponent.title;
  const mode = state.selectEditMode;
  const modeLabel = mode === 'smart_select' ? 'Smart Context' : 'Hard Mask';
  setLoading(true, `Applying ${modeLabel} edit on "${title}" (${size})...`);
  try {
    const res = await fetch('/api/edit-mask', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        image_id: state.currentImage.image_id,
        prompt,
        mode,
        polygon: state.selectedComponent.polygon,
        box_2d: state.selectedComponent.box_2d,
        dilate_px: parseInt(el.selectDilate.value, 10) || 12,
        component_title: title,
        component_description: state.selectedComponent.description || '',
        reference_data_url: state.componentRefDataUrl || null,
        image_size: size,
        thinking_level: mode === 'smart_select' ? el.selectThinking.value : 'medium',
      }),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || 'Edit failed');

    setLoading(false);
    el.componentPrompt.value = '';
    clearComponentReference();
    await refreshDatabaseLists();
    await openImageInEditor(data, false);
    showToast(`Saved new version v${data.version_number} (Edit: ${title}).`);
  } catch (err) {
    setLoading(false);
    showToast(err.message, true);
  }
}

async function applyBrushEdit() {
  if (!state.currentImage) return;
  const prompt = el.brushPrompt.value.trim();
  if (!prompt) {
    showToast('Enter an edit prompt for the painted mask area.', true);
    return;
  }
  const maskUrl = exportBinaryMaskDataUrl();
  if (!maskUrl) {
    showToast('Paint an area on the image with the brush first.', true);
    return;
  }
  const size = el.brushImageSize.value;
  setLoading(true, `Running Hard Mask Edit (${size}) with Nano Banana 3...`);
  try {
    const res = await fetch('/api/edit-mask', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        image_id: state.currentImage.image_id,
        prompt,
        mode: 'hard_mask',
        mask_data_url: maskUrl,
        dilate_px: 4,
        component_title: state.selectedComponent?.title || null,
        image_size: size,
        thinking_level: el.brushThinking.value,
      }),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || 'Masked edit failed');
    setLoading(false);
    el.brushPrompt.value = '';
    await refreshDatabaseLists();
    await openImageInEditor(data, false);
    showToast(`Saved new version v${data.version_number}.`);
  } catch (err) {
    setLoading(false);
    showToast(err.message, true);
  }
}

async function applyGlobalEdit() {
  if (!state.currentImage) {
    showToast('Upload or generate a photo first.', true);
    return;
  }
  const prompt = el.globalPrompt.value.trim();
  if (!prompt) {
    showToast('Enter instructions for the global edit.', true);
    return;
  }
  const size = el.globalSize.value;
  setLoading(true, `Running global edit (${size}) with Nano Banana 3...`);
  try {
    const res = await fetch('/api/edit-mask', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        image_id: state.currentImage.image_id,
        prompt,
        mode: 'global_edit',
        image_size: size,
        aspect_ratio: el.globalAspect.value,
        thinking_level: 'medium',
      }),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || 'Global edit failed');
    setLoading(false);
    el.globalPrompt.value = '';
    await refreshDatabaseLists();
    await openImageInEditor(data, false);
    showToast(`Saved new version v${data.version_number}.`);
  } catch (err) {
    setLoading(false);
    showToast(err.message, true);
  }
}

async function extractSelectedCutout() {
  if (!state.currentImage || !state.selectedComponent) return;
  const size = el.selectImageSize.value;
  const comp = state.selectedComponent;
  setLoading(true, `Extracting transparent PNG cutout of "${comp.title}"...`);
  try {
    const res = await fetch('/api/extract-cutout', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        image_id: state.currentImage.image_id,
        component_title: comp.title,
        component_description: comp.description,
        image_size: size,
      }),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || 'Cutout extraction failed');
    setLoading(false);
    await refreshDatabaseLists();
    await openImageInEditor(data, false);
    showToast(`Cutout saved as v${data.version_number}.`);
  } catch (err) {
    setLoading(false);
    showToast(err.message, true);
  }
}

// ==================== GALLERY & TEAM APPROVAL ====================
async function loadFilteredGallery() {
  const f = state.galleryFilters;
  const params = new URLSearchParams();
  if (f.flaggedOnly) params.set('flagged', 'true');
  if (f.reviewStatus !== 'all') params.set('review_status', f.reviewStatus);
  if (f.minRating > 0) params.set('min_rating', String(f.minRating));
  if (f.latestOnly && !f.rootId) params.set('latest_per_group', 'true');
  if (f.productId) params.set('product_id', f.productId);
  if (f.search.trim()) params.set('search', f.search.trim());
  if (f.rootId) params.set('root_id', f.rootId);

  el.btnClearGroupFilter.classList.toggle('hidden', !f.rootId);

  try {
    const res = await fetch(`/api/images?${params.toString()}`);
    const data = await res.json();
    state.galleryItems = data.images || [];
    if (data.product_ids) {
      state.productIds = data.product_ids;
      updateProductIdOptions();
    }
    if (data.stats) {
      state.stats = data.stats;
      updateGlobalStatsUI();
    }
    // Keep only selected IDs that are still visible in the current filtered set
    const visibleIds = new Set(state.galleryItems.map((i) => i.image_id));
    state.selectedIds = new Set([...state.selectedIds].filter((id) => visibleIds.has(id)));
    updateBulkBarUI();
    renderGalleryGrid();
  } catch {
    showToast('Failed to load gallery.', true);
  }
}

function updateBulkBarUI() {
  const count = state.selectedIds.size;
  el.bulkZipCount.textContent = count;
  el.bulkDeleteCount.textContent = count;
  el.bulkActionsGroup.classList.toggle('hidden', count === 0);
  el.btnClearSelection.classList.toggle('hidden', count === 0);
  el.selectionCountText.classList.toggle('active', count > 0);
  el.selectionCountText.textContent =
    count > 0
      ? `${count} image${count === 1 ? '' : 's'} selected`
      : 'Click checkboxes on cards to multi-select (Shift+Click for range)';
}

function toggleCardSelection(index, shiftKey) {
  const item = state.galleryItems[index];
  if (!item) return;

  if (shiftKey && state.lastSelectedIndex >= 0 && state.lastSelectedIndex < state.galleryItems.length) {
    const start = Math.min(state.lastSelectedIndex, index);
    const end = Math.max(state.lastSelectedIndex, index);
    const shouldSelect = !state.selectedIds.has(item.image_id);
    for (let i = start; i <= end; i++) {
      const id = state.galleryItems[i].image_id;
      if (shouldSelect) state.selectedIds.add(id);
      else state.selectedIds.delete(id);
    }
  } else {
    if (state.selectedIds.has(item.image_id)) state.selectedIds.delete(item.image_id);
    else state.selectedIds.add(item.image_id);
  }
  state.lastSelectedIndex = index;
  updateBulkBarUI();
  renderGalleryGrid();
}

async function handleBulkDownloadZip() {
  const ids = [...state.selectedIds];
  if (ids.length === 0) return;

  // Smart ZIP filename: use product ID if all selected images share the same SKU
  const selectedObjs = state.galleryItems.filter((i) => state.selectedIds.has(i.image_id));
  const uniquePids = [...new Set(selectedObjs.map((i) => i.product_id).filter(Boolean))];
  const zipName = uniquePids.length === 1 ? `${uniquePids[0]}_images` : 'etsy_studio_selection';

  try {
    const res = await fetch('/api/images/batch-download', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ image_ids: ids, zip_name: zipName }),
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(err.detail || 'ZIP download failed');
    }
    const blob = await res.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `${zipName}.zip`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
    showToast(`Downloaded ${ids.length} image(s) in ${zipName}.zip`);
  } catch (err) {
    showToast(err.message, true);
  }
}

async function handleBulkDelete() {
  const ids = [...state.selectedIds];
  if (ids.length === 0) return;
  if (!confirm(`Permanently delete ${ids.length} selected image${ids.length === 1 ? '' : 's'} from database and disk?`)) return;

  try {
    const res = await fetch('/api/images/batch-delete', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ image_ids: ids }),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || 'Batch delete failed');

    if (state.currentImage && data.deleted_ids.includes(state.currentImage.image_id)) {
      state.currentImage = null;
      el.canvasWrapper.classList.add('hidden');
      el.stageReviewBar.classList.add('hidden');
      el.stageMeta.classList.add('hidden');
      el.emptyStage.classList.remove('hidden');
      el.btnDownload.disabled = true;
    }
    state.selectedIds.clear();
    state.lastSelectedIndex = -1;
    updateBulkBarUI();
    await refreshDatabaseLists();
    const kept = data.protected_ids?.length;
    showToast(`Deleted ${data.deleted_count} image(s).` + (kept ? ` Kept ${kept} in use by listings.` : ''));
  } catch (err) {
    showToast(err.message, true);
  }
}

function renderGalleryGrid() {
  el.galleryGrid.innerHTML = '';
  if (state.galleryItems.length === 0) {
    el.galleryEmpty.classList.remove('hidden');
    return;
  }
  el.galleryEmpty.classList.add('hidden');

  state.galleryItems.forEach((item, index) => {
    const isSelected = state.selectedIds.has(item.image_id);
    const card = document.createElement('article');
    card.className = `g-card ${item.review_status === 'approved' ? 'is-approved' : ''} ${item.flagged ? 'is-flagged' : ''} ${isSelected ? 'is-selected' : ''}`;

    const starsHtml = [1, 2, 3]
      .map((s) => `<button class="star-btn ${s <= (item.rating || 0) ? 'filled' : ''}" data-star="${s}" title="${s} star${s === 1 ? '' : 's'}">★</button>`)
      .join('');

    const groupBadge =
      item.version_count > 1 && !state.galleryFilters.rootId
        ? `<button class="g-badge ver-group" title="Show all ${item.version_count} versions of this photo">v${item.version_number} · ${item.version_count} ver.</button>`
        : `<span class="g-badge">v${item.version_number || 1}</span>`;

    const skuPill = item.product_id ? `<span class="g-sku-pill">${escapeHtml(item.product_id)}</span>` : '';

    card.innerHTML = `
      <div class="g-thumb-wrap">
        <img src="${item.url}" alt="${escapeHtml(item.label)}" loading="lazy" />
        <div class="g-badges-tl">
          ${groupBadge}
        </div>
        <div class="g-badges-tr">
          <button class="g-icon-pill flag-toggle ${item.flagged ? 'active-flag' : ''}" title="Flag for team review">⚑</button>
          <button class="g-icon-pill ok-toggle ${item.review_status === 'approved' ? 'active-ok' : ''}" title="Approve (OK)">✓ OK</button>
        </div>
        <button class="g-select-box" title="Select for a listing, ZIP download or deletion (Shift+Click for range)">✓</button>
      </div>
      <div class="g-body">
        <div class="g-title-row">
          <div class="g-title" title="${escapeHtml(item.label)}">${escapeHtml(item.label)}</div>
          <div class="star-group card-stars">${starsHtml}</div>
        </div>
        <div class="g-title-row">
          <div class="g-filename" title="${escapeHtml(item.image_id)}">${escapeHtml(item.image_id)}</div>
          ${skuPill}
        </div>
        ${item.review_note ? `<div class="g-note" title="${escapeHtml(item.review_note)}">💬 ${escapeHtml(item.review_note)}</div>` : ''}
        ${item.prompt ? `<div class="g-prompt" title="${escapeHtml(item.prompt)}">${escapeHtml(item.prompt)}</div>` : `<div class="g-prompt">${item.width}×${item.height} px · ${formatTime(item.created_at)}</div>`}
        <div class="g-actions">
          <div class="g-act-group">
            <button class="g-small-btn open-ed-btn">Edit</button>
            <button class="g-small-btn rename-btn" title="Rename file">Rename</button>
            <button class="g-small-btn add-ref-btn">+ Ref</button>
          </div>
          <div class="g-act-group">
            <a class="g-small-btn" href="${item.url}" download="${item.image_id}" style="text-decoration:none">PNG</a>
            <button class="g-small-btn danger del-btn" title="Delete version">✕</button>
          </div>
        </div>
      </div>
    `;

    card.querySelector('.g-thumb-wrap img').addEventListener('click', (e) => {
      if (e.ctrlKey || e.metaKey || e.shiftKey) {
        toggleCardSelection(index, e.shiftKey);
      } else {
        openLightbox(index);
      }
    });

    card.querySelector('.g-select-box').addEventListener('click', (e) => {
      e.stopPropagation();
      toggleCardSelection(index, e.shiftKey);
    });

    const vg = card.querySelector('.ver-group');
    if (vg) {
      vg.addEventListener('click', (e) => {
        e.stopPropagation();
        state.galleryFilters.rootId = item.root_id;
        loadFilteredGallery();
      });
    }

    card.querySelector('.flag-toggle').addEventListener('click', async (e) => {
      e.stopPropagation();
      try {
        await patchImageReview(item.image_id, { flagged: !item.flagged });
      } catch (err) { showToast(err.message, true); }
    });

    card.querySelector('.ok-toggle').addEventListener('click', async (e) => {
      e.stopPropagation();
      const nextStatus = item.review_status === 'approved' ? 'pending' : 'approved';
      try {
        await patchImageReview(item.image_id, { review_status: nextStatus });
      } catch (err) { showToast(err.message, true); }
    });

    card.querySelectorAll('.card-stars .star-btn').forEach((btn) => {
      btn.addEventListener('click', async (e) => {
        e.stopPropagation();
        const s = parseInt(btn.dataset.star, 10);
        const nextRating = item.rating === s ? 0 : s;
        try {
          await patchImageReview(item.image_id, { rating: nextRating });
        } catch (err) { showToast(err.message, true); }
      });
    });

    card.querySelector('.open-ed-btn').addEventListener('click', async () => {
      setViewMode('editor', 'select');
      await openImageInEditor(item, false);
    });
    card.querySelector('.rename-btn').addEventListener('click', (e) => {
      e.stopPropagation();
      openRenameModal(item.image_id);
    });
    card.querySelector('.add-ref-btn').addEventListener('click', () => {
      addExistingImageAsReference(item);
      setViewMode('editor', 'generate');
    });
    card.querySelector('.del-btn').addEventListener('click', () => deleteImageById(item.image_id));

    el.galleryGrid.appendChild(card);
  });
}

// ==================== LIGHTBOX REVIEW MODAL ====================
function openLightbox(idx) {
  if (idx < 0 || idx >= state.galleryItems.length) return;
  state.lightboxIndex = idx;
  el.lightboxModal.classList.remove('hidden');
  renderLightboxCurrent();
}

function closeLightbox() {
  state.lightboxIndex = -1;
  el.lightboxModal.classList.add('hidden');
}

function renderLightboxCurrent() {
  const item = state.galleryItems[state.lightboxIndex];
  if (!item) {
    closeLightbox();
    return;
  }
  el.lbVersionBadge.textContent = `v${item.version_number || 1}` + (item.version_count > 1 ? ` / ${item.version_count}` : '');
  el.lbTitle.textContent = `${item.image_id} — ${item.label}`;
  el.lbCounter.textContent = `${state.lightboxIndex + 1} of ${state.galleryItems.length}`;
  el.lbImage.src = item.url;
  el.lbFlagBtn.classList.toggle('active-flag', !!item.flagged);
  el.lbOkBtn.classList.toggle('active-ok', item.review_status === 'approved');
  el.lbStars.querySelectorAll('.star-btn').forEach((btn) => {
    const s = parseInt(btn.dataset.star, 10);
    btn.classList.toggle('filled', s <= (item.rating || 0));
  });
  if (document.activeElement !== el.lbNoteInput) {
    el.lbNoteInput.value = item.review_note || '';
  }
  el.lbPromptPreview.textContent = item.prompt ? `Prompt: ${item.prompt}` : `${item.width}×${item.height} px · ${formatTime(item.created_at)}`;
}

// ==================== EVENT LISTENERS ====================
document.querySelectorAll('.rail-btn').forEach((btn) => {
  btn.addEventListener('click', () => switchTool(btn.dataset.tool));
});

document.getElementById('podLabLink').onclick = () => setViewMode('pod');
el.modeBtnCreate.addEventListener('click', () => setViewMode('editor', 'generate'));
el.modeBtnEdit.addEventListener('click', () => setViewMode('editor', 'select'));
el.modeBtnGallery.addEventListener('click', () => setViewMode('gallery'));
el.btnOpenSavedGallery.addEventListener('click', () => setViewMode('gallery'));
el.btnOpenGalleryFromVersions.addEventListener('click', () => setViewMode('gallery'));

el.btnFocusCreate.addEventListener('click', () => {
  switchTool('generate');
  el.genPrompt.focus();
});

el.mainFileInput.addEventListener('change', (e) => {
  handleUploadFile(e.target.files[0]);
  e.target.value = '';
});
el.stageFileInput.addEventListener('change', (e) => {
  handleUploadFile(e.target.files[0]);
  e.target.value = '';
});

// Stage Review Bar events
el.stageVersionChip.addEventListener('click', () => {
  if (!state.currentImage) return;
  state.galleryFilters.rootId = state.currentImage.root_id;
  setViewMode('gallery');
});
el.stageFilenameBtn.addEventListener('click', () => {
  if (!state.currentImage) return;
  openRenameModal(state.currentImage.image_id);
});
el.genProductId.addEventListener('input', () => {
  localStorage.setItem('etsy_studio_product_id', el.genProductId.value);
  updateProductFilenamePreview();
});

// Rename modal events
el.renameForm.addEventListener('submit', submitRename);
el.btnCancelRename.addEventListener('click', closeRenameModal);
el.renameBackdrop.addEventListener('click', closeRenameModal);
el.stageFlagBtn.addEventListener('click', async () => {
  if (!state.currentImage) return;
  try {
    await patchImageReview(state.currentImage.image_id, { flagged: !state.currentImage.flagged });
  } catch (err) { showToast(err.message, true); }
});
el.stageOkBtn.addEventListener('click', async () => {
  if (!state.currentImage) return;
  const nextStatus = state.currentImage.review_status === 'approved' ? 'pending' : 'approved';
  try {
    await patchImageReview(state.currentImage.image_id, { review_status: nextStatus });
  } catch (err) { showToast(err.message, true); }
});
el.stageStars.querySelectorAll('.star-btn').forEach((btn) => {
  btn.addEventListener('click', async () => {
    if (!state.currentImage) return;
    const s = parseInt(btn.dataset.star, 10);
    const nextRating = state.currentImage.rating === s ? 0 : s;
    try {
      await patchImageReview(state.currentImage.image_id, { rating: nextRating });
    } catch (err) { showToast(err.message, true); }
  });
});
const saveStageNote = async () => {
  if (!state.currentImage) return;
  const val = el.stageReviewNote.value.trim();
  if (val === (state.currentImage.review_note || '')) return;
  try {
    await patchImageReview(state.currentImage.image_id, { review_note: val });
    showToast('Team note saved to DB.');
  } catch (err) { showToast(err.message, true); }
};
el.stageReviewNote.addEventListener('blur', saveStageNote);
el.stageReviewNote.addEventListener('keydown', (e) => {
  if (e.key === 'Enter') { e.preventDefault(); el.stageReviewNote.blur(); }
});

// Gallery filters & bulk actions
el.filterProductId.addEventListener('change', () => {
  state.galleryFilters.productId = el.filterProductId.value;
  loadFilteredGallery();
});
el.filterFlaggedBtn.addEventListener('click', () => {
  state.galleryFilters.flaggedOnly = !state.galleryFilters.flaggedOnly;
  el.filterFlaggedBtn.classList.toggle('active', state.galleryFilters.flaggedOnly);
  loadFilteredGallery();
});
el.btnSelectAllGallery.addEventListener('click', () => {
  state.galleryItems.forEach((i) => state.selectedIds.add(i.image_id));
  updateBulkBarUI();
  renderGalleryGrid();
});
el.btnClearSelection.addEventListener('click', () => {
  state.selectedIds.clear();
  state.lastSelectedIndex = -1;
  updateBulkBarUI();
  renderGalleryGrid();
});
el.btnBulkDownloadZip.addEventListener('click', handleBulkDownloadZip);
el.btnBulkDelete.addEventListener('click', handleBulkDelete);
el.filterStatusGroup.querySelectorAll('.fseg-btn').forEach((btn) => {
  btn.addEventListener('click', () => {
    el.filterStatusGroup.querySelectorAll('.fseg-btn').forEach((b) => b.classList.remove('active'));
    btn.classList.add('active');
    state.galleryFilters.reviewStatus = btn.dataset.status;
    loadFilteredGallery();
  });
});
el.filterRatingGroup.querySelectorAll('.fseg-btn').forEach((btn) => {
  btn.addEventListener('click', () => {
    el.filterRatingGroup.querySelectorAll('.fseg-btn').forEach((b) => b.classList.remove('active'));
    btn.classList.add('active');
    state.galleryFilters.minRating = parseInt(btn.dataset.rating, 10);
    loadFilteredGallery();
  });
});
el.filterLatestOnly.addEventListener('change', () => {
  state.galleryFilters.latestOnly = el.filterLatestOnly.checked;
  loadFilteredGallery();
});
let searchDebounce = null;
el.gallerySearch.addEventListener('input', () => {
  clearTimeout(searchDebounce);
  searchDebounce = setTimeout(() => {
    state.galleryFilters.search = el.gallerySearch.value;
    loadFilteredGallery();
  }, 220);
});
el.btnClearGroupFilter.addEventListener('click', () => {
  state.galleryFilters.rootId = null;
  loadFilteredGallery();
});

// Lightbox events
el.lightboxBackdrop.addEventListener('click', closeLightbox);
el.lbClose.addEventListener('click', closeLightbox);
el.lbPrev.addEventListener('click', () => {
  if (state.galleryItems.length === 0) return;
  state.lightboxIndex = (state.lightboxIndex - 1 + state.galleryItems.length) % state.galleryItems.length;
  renderLightboxCurrent();
});
el.lbNext.addEventListener('click', () => {
  if (state.galleryItems.length === 0) return;
  state.lightboxIndex = (state.lightboxIndex + 1) % state.galleryItems.length;
  renderLightboxCurrent();
});
el.lbRename.addEventListener('click', () => {
  const item = state.galleryItems[state.lightboxIndex];
  if (!item) return;
  openRenameModal(item.image_id);
});
el.lbOpenEditor.addEventListener('click', async () => {
  const item = state.galleryItems[state.lightboxIndex];
  if (!item) return;
  closeLightbox();
  setViewMode('editor', 'select');
  await openImageInEditor(item, false);
});
el.lbDownload.addEventListener('click', () => {
  const item = state.galleryItems[state.lightboxIndex];
  if (!item) return;
  const a = document.createElement('a');
  a.href = item.url;
  a.download = item.image_id;
  document.body.appendChild(a);
  a.click();
  a.remove();
});
el.lbFlagBtn.addEventListener('click', async () => {
  const item = state.galleryItems[state.lightboxIndex];
  if (!item) return;
  await patchImageReview(item.image_id, { flagged: !item.flagged });
});
el.lbOkBtn.addEventListener('click', async () => {
  const item = state.galleryItems[state.lightboxIndex];
  if (!item) return;
  await patchImageReview(item.image_id, { review_status: item.review_status === 'approved' ? 'pending' : 'approved' });
});
el.lbStars.querySelectorAll('.star-btn').forEach((btn) => {
  btn.addEventListener('click', async () => {
    const item = state.galleryItems[state.lightboxIndex];
    if (!item) return;
    const s = parseInt(btn.dataset.star, 10);
    await patchImageReview(item.image_id, { rating: item.rating === s ? 0 : s });
  });
});
const saveLbNote = async () => {
  const item = state.galleryItems[state.lightboxIndex];
  if (!item) return;
  const val = el.lbNoteInput.value.trim();
  if (val === (item.review_note || '')) return;
  await patchImageReview(item.image_id, { review_note: val });
  showToast('Team note saved.');
};
el.lbNoteInput.addEventListener('blur', saveLbNote);
el.lbNoteInput.addEventListener('keydown', (e) => {
  if (e.key === 'Enter') { e.preventDefault(); el.lbNoteInput.blur(); }
});

// Keyboard shortcuts inside Lightbox
window.addEventListener('keydown', (e) => {
  if (state.lightboxIndex < 0) return;
  if (document.activeElement === el.lbNoteInput) return;
  if (e.key === 'Escape') closeLightbox();
  else if (e.key === 'ArrowLeft') el.lbPrev.click();
  else if (e.key === 'ArrowRight') el.lbNext.click();
  else if (e.key.toLowerCase() === 'f') el.lbFlagBtn.click();
  else if (e.key.toLowerCase() === 'o') el.lbOkBtn.click();
  else if (['1', '2', '3'].includes(e.key)) {
    const item = state.galleryItems[state.lightboxIndex];
    const s = parseInt(e.key, 10);
    if (item) patchImageReview(item.image_id, { rating: item.rating === s ? 0 : s });
  }
});

// Drag & Drop onto main stage
['dragenter', 'dragover'].forEach((evt) => {
  el.stageDropzone.addEventListener(evt, (e) => {
    e.preventDefault();
    el.stageDropzone.classList.add('drag-over');
  });
});
['dragleave', 'drop'].forEach((evt) => {
  el.stageDropzone.addEventListener(evt, (e) => {
    e.preventDefault();
    el.stageDropzone.classList.remove('drag-over');
  });
});
el.stageDropzone.addEventListener('drop', (e) => {
  const file = e.dataTransfer?.files?.[0];
  if (file && file.type.startsWith('image/')) handleUploadFile(file);
});

// Reference Dropzone
['dragenter', 'dragover'].forEach((evt) => {
  el.refDropzone.addEventListener(evt, (e) => {
    e.preventDefault();
    e.stopPropagation();
    el.refDropzone.classList.add('drag-over');
  });
});
['dragleave', 'drop'].forEach((evt) => {
  el.refDropzone.addEventListener(evt, (e) => {
    e.preventDefault();
    e.stopPropagation();
    el.refDropzone.classList.remove('drag-over');
  });
});
el.refDropzone.addEventListener('drop', (e) => addUploadedReferences(e.dataTransfer?.files));
el.refFilesInput.addEventListener('change', (e) => {
  addUploadedReferences(e.target.files);
  e.target.value = '';
});
el.btnClearRefs.addEventListener('click', () => {
  state.references = [];
  renderReferencesList();
});
el.btnAddCurrentAsRef.addEventListener('click', () => addExistingImageAsReference(state.currentImage));

document.querySelectorAll('.gen-chip').forEach((chip) => {
  chip.addEventListener('click', () => {
    el.genPrompt.value = GEN_TEMPLATES[chip.dataset.template] || '';
    el.genPrompt.focus();
  });
});
el.genPrompt.addEventListener('keydown', (e) => {
  if ((e.ctrlKey || e.metaKey) && e.key === 'Enter') handleGenerate();
});
el.btnMagicPrompt.addEventListener('click', handleMagicPrompt);
el.btnUndoMagicGen.addEventListener('click', () => {
  if (state.lastRawGenPrompt !== null) {
    el.genPrompt.value = state.lastRawGenPrompt;
    state.lastRawGenPrompt = null;
    el.btnUndoMagicGen.classList.add('hidden');
    showToast('Restored original prompt.');
  }
});
el.btnRefineCompPrompt.addEventListener('click', handleRefineComponentPrompt);
el.btnUndoMagicComp.addEventListener('click', () => {
  if (state.lastRawCompPrompt !== null) {
    el.componentPrompt.value = state.lastRawCompPrompt;
    state.lastRawCompPrompt = null;
    el.btnUndoMagicComp.classList.add('hidden');
    showToast('Restored original edit note.');
  }
});
el.btnGenerate.addEventListener('click', handleGenerate);

// Select tool controls
el.selectModeSmart.addEventListener('click', () => setSelectEditMode('smart_select'));
el.selectModeHard.addEventListener('click', () => setSelectEditMode('hard_mask'));
el.btnReanalyze.addEventListener('click', () => analyzeCurrentImage(true));
el.btnBackToList.addEventListener('click', () => {
  state.selectedComponent = null;
  clearComponentReference();
  renderComponentsUI();
  updateStageHints();
});
document.querySelectorAll('.comp-chip').forEach((chip) => {
  chip.addEventListener('click', () => {
    el.componentPrompt.value = chip.dataset.chip;
    el.componentPrompt.focus();
  });
});
el.compRefInput.addEventListener('change', (e) => {
  const file = e.target.files?.[0];
  if (!file) return;
  const reader = new FileReader();
  reader.onload = () => {
    state.componentRefDataUrl = reader.result;
    state.componentRefName = file.name;
    el.compRefLabel.textContent = `Reference: ${file.name}`;
    el.btnClearCompRef.classList.remove('hidden');
  };
  reader.readAsDataURL(file);
});
el.btnClearCompRef.addEventListener('click', clearComponentReference);
el.selectDilate.addEventListener('input', () => { el.selectDilateVal.textContent = el.selectDilate.value; });
el.btnApplyComponentEdit.addEventListener('click', applyComponentEdit);
el.btnExtractCutout.addEventListener('click', extractSelectedCutout);
el.btnRefineWithBrush.addEventListener('click', () => {
  if (state.selectedComponent) {
    stampComponentToBrushMask(state.selectedComponent);
    el.brushPrompt.value = el.componentPrompt.value;
    el.brushImageSize.value = el.selectImageSize.value;
  }
  switchTool('brush');
  showToast('Component mask loaded into Brush: paint or erase details and apply.');
});

// Brush controls
el.brushModeAdd.addEventListener('click', () => {
  state.brushMode = 'add';
  el.brushModeAdd.classList.add('active');
  el.brushModeErase.classList.remove('active');
});
el.brushModeErase.addEventListener('click', () => {
  state.brushMode = 'erase';
  el.brushModeErase.classList.add('active');
  el.brushModeAdd.classList.remove('active');
});
el.brushSize.addEventListener('input', () => {
  state.brushSize = parseInt(el.brushSize.value, 10);
  el.brushSizeVal.textContent = state.brushSize;
});
el.btnClearMask.addEventListener('click', clearMaskCanvas);
el.btnApplyBrushEdit.addEventListener('click', applyBrushEdit);

el.maskCanvas.addEventListener('pointerdown', (e) => {
  if (state.activeTool !== 'brush') return;
  state.isDrawing = true;
  el.maskCanvas.setPointerCapture(e.pointerId);
  paintAt(e);
});
el.maskCanvas.addEventListener('pointermove', (e) => {
  if (!state.isDrawing || state.activeTool !== 'brush') return;
  paintAt(e);
});
['pointerup', 'pointercancel'].forEach((ev) => {
  el.maskCanvas.addEventListener(ev, () => { state.isDrawing = false; });
});

el.btnApplyGlobal.addEventListener('click', applyGlobalEdit);

// Undo (previous version in lineage), Compare (with v1), Download
el.btnUndo.addEventListener('click', async () => {
  if (!state.currentImage || state.currentLineage.length < 2) return;
  const idx = state.currentLineage.findIndex((v) => v.image_id === state.currentImage.image_id);
  if (idx > 0) {
    await openImageInEditor(state.currentLineage[idx - 1], false);
  }
});

const showOriginal = () => {
  if (state.currentLineage.length < 2) return;
  el.compareImage.classList.remove('hidden');
  el.compareTag.classList.remove('hidden');
};
const hideOriginal = () => {
  el.compareImage.classList.add('hidden');
  el.compareTag.classList.add('hidden');
};
el.btnCompare.addEventListener('pointerdown', showOriginal);
window.addEventListener('pointerup', hideOriginal);

el.btnDownload.addEventListener('click', () => {
  if (!state.currentImage) return;
  const a = document.createElement('a');
  a.href = state.currentImage.url;
  a.download = state.currentImage.image_id;
  document.body.appendChild(a);
  a.click();
  a.remove();
});

// Initialize app
(async function init() {
  const savedPid = localStorage.getItem('etsy_studio_product_id');
  if (savedPid) el.genProductId.value = savedPid;
  await checkHealth();
  switchTool('generate');
  await refreshDatabaseLists();
  if (state.viewMode === 'editor') openListingLocation();
})();

function openListingLocation() {
  const [view, step, draftId] = location.hash.slice(1).split('/');
  if ((view === 'pod' || location.pathname === '/pod-lab') && !document.getElementById('podLabLink').hidden) {
    return setViewMode('pod');
  }
  if (!['listing','products'].includes(view)) return;
  const stage = view === 'products' ? 'photos' : ['copy','offer','review'].includes(step) ? step : 'facts';
  return listing.open(false, stage, draftId);
}

window.addEventListener('hashchange', async event => {
  if (await openListingLocation() === false) history.replaceState(null, '', event.oldURL);
});
