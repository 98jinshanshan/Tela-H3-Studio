/* ============================================================================
 * Tela Studio Transitional Workspace Functions (to be decomposed in Phase 4)
 * ========================================================================== */

import {
  store,
  state,
  lastDraftSent,
  refPopState,
  VIDEO_SIZES,
  IMAGE_SIZES,
  PIKA_6STEP_KNOTS,
  GAL_PAGE_SIZE,
  DEFAULT_STEP,
  TELA_REF_DRAG_MIME,
} from '../core/store-schema.js';
import {
  esc,
  numOr,
  toast,
  setFieldHint,
  registerActions,
  secToFrames,
  getVideoSize,
  getImageSize,
  align32Js,
  _parseSizePairJs,
  getActiveCanvasSize,
  _refreshCustomSizeUi,
  syncCustomSize,
  flipCustomSize,
  syncLayoutStickyOffsets,
} from '../core/binding-actions.js';
import {
  callApiJson,
  fetchWithAbort,
  showRunningTask,
  callStartTaskWatch,
} from '../core/api-stream.js';
import {
  openModal,
  closeModal,
  renderModelManager,
  renderMcpSettings,
  syncUpdateMetaFromStatus,
} from '../modals/system-modals.js';

/* ================= BOOT & STATUS SYNC ================= */
export async function loadStatus() {
  try {
    appStatus = await callApiJson('/api/status');
    document.getElementById('verTag').textContent = 'v' + (appStatus.version || '0.4.15');
    const wasBooted = !!window._booted;
    const savedUiMode = appStatus.config?.user_ui_mode;
    if (savedUiMode && !wasBooted) mode = savedUiMode === 'pro' ? 'pro' : 'beginner';
    if (!wasBooted) {
      mgrPrec = appStatus.env?.doctor?.recommended_precision || 'int4';
      window._booted = true;
    }
    renderTopHardware();
    populateModelSelectors();
    setSwapEngine(state.swap.engine || 'ref2va', { preserveMp: true, preserveCkpt: true, silent: true });
    if (!wasBooted) {
      if (appStatus.config?.expert_override_default) {
        toggleExpertOverride(true, { skipSave: true });
      }
      setMode(mode, false);
      setTask(task);
    } else {
      refreshCompatibilitySelects();
      updateStepSummaries();
      refreshOom();
    }
    if (appStatus.queue) {
      applyQueueSnapshot(appStatus.queue);
      if (appStatus.queue.completion_seq != null) lastSeenCompletionSeq = Number(appStatus.queue.completion_seq) || 0;
    }
    if (appStatus.mcp) {
      mcpStatus = appStatus.mcp;
      if (document.getElementById('settingsModal')?.classList.contains('open')) renderMcpSettings();
    }
    const hasRunningQueue = !!(appStatus.task?.running || appStatus.queue?.active || (!appStatus.queue?.paused && (appStatus.queue?.pending_count || 0) > 0));
    if (hasRunningQueue) {
      showRunningTask(appStatus.task?.running ? appStatus.task : (appStatus.queue?.active || appStatus.task));
      if (!sseSource) callStartTaskWatch(true);
    }
    if (!appStatus.config?.models_dir && !window._askedModels) {
      window._askedModels = true;
      openModal('modelsModal');
    }
    syncUpdateMetaFromStatus();
    schedulePreview(true);
  } catch (e) {
    toast('加载后端状态失败：' + e.message);
  }
}

export async function loadRecipes() {
  try {
    const data = await callApiJson('/api/recipes');
    recipes = data.recipes || [];
    renderRecipePills();
  } catch {}
}

/* ================= PROMPT REUSE (TEMP SESSION + SAVED LIBRARY) ================= */
export async function loadPromptBank() {
  try {
    const data = await callApiJson('/api/prompts');
    promptBank = { temp: data.temp || [], saved: data.saved || [] };
    renderPromptHistories();
  } catch {}
}

export function getPromptTextByKind(kind) {
  if (kind === 'video') return (state.video.prompt || '').trim();
  if (kind === 'swap') return (state.swap.customPrompt || '').trim();
  return (state.image.prompt || '').trim();
}

export function applyPromptEntry(kind, text) {
  if (kind === 'video') syncVidField('prompt', text);
  else if (kind === 'swap') syncSwapField('customPrompt', text);
  else syncImgField('prompt', text);
  toast('已一键填入提示词');
}

export async function captureDraftPrompt(kind, rawText) {
  const txt = String(rawText || '').trim();
  if (txt.length < 4 || lastDraftSent[kind] === txt) return;
  lastDraftSent[kind] = txt;
  try {
    const data = await callApiJson('/api/prompts/temp', {
      method: 'POST',
      body: JSON.stringify({ kind, text: txt })
    });
    promptBank = { temp: data.temp || [], saved: data.saved || [] };
    renderPromptHistories();
  } catch {}
}

export async function saveCurrentPrompt(kind, btn) {
  const txt = getPromptTextByKind(kind);
  if (!txt) return toast('请先输入提示词内容再保存');
  try {
    const data = await callApiJson('/api/prompts/saved', {
      method: 'POST',
      body: JSON.stringify({ kind, text: txt })
    });
    promptBank = { temp: data.temp || [], saved: data.saved || [] };
    renderPromptHistories();
    const fold = btn?.closest?.('details.ph-fold');
    if (fold) fold.open = true;
    toast('已永久保存提示词（重启后仍保留）');
  } catch (err) { toast(err.message); }
}

export async function savePromptFromTemp(id) {
  const item = (promptBank.temp || []).find(x => x.id === id);
  if (!item) return;
  try {
    const data = await callApiJson('/api/prompts/saved', {
      method: 'POST',
      body: JSON.stringify({ kind: item.kind, text: item.text })
    });
    promptBank = { temp: data.temp || [], saved: data.saved || [] };
    renderPromptHistories();
    toast('已永久保存提示词（重启后仍保留）');
  } catch (err) { toast(err.message); }
}

export async function deletePromptEntry(scope, id) {
  try {
    const url = scope === 'saved'
      ? '/api/prompts/saved/' + encodeURIComponent(id)
      : '/api/prompts/temp/' + encodeURIComponent(id);
    const data = await callApiJson(url, { method: 'DELETE' });
    promptBank = { temp: data.temp || [], saved: data.saved || [] };
    renderPromptHistories();
    toast(scope === 'saved' ? '已删除已保存提示词' : '已移除临时记录');
  } catch (err) { toast(err.message); }
}

export function fillPromptById(scope, id) {
  const list = scope === 'saved' ? (promptBank.saved || []) : (promptBank.temp || []);
  const item = list.find(x => x.id === id);
  if (item) applyPromptEntry(item.kind, item.text);
}

export function renderPromptHistories() {
  document.querySelectorAll('details.ph-fold[data-prompt-kind]').forEach(fold => {
    const kind = fold.dataset.promptKind || 'video';
    const savedList = (promptBank.saved || []).filter(x => x.kind === kind);
    const savedSet = new Set(savedList.map(x => x.text));
    const tempList = (promptBank.temp || []).filter(x => x.kind === kind);
    const total = savedList.length + tempList.length;
    const cntEl = fold.querySelector('.ph-cnt');
    if (cntEl) {
      cntEl.textContent = total ? `（已保存 ${savedList.length} · 临时 ${tempList.length}）` : '（暂无记录）';
    }
    const body = fold.querySelector('.ph-body');
    if (!body) return;
    if (!total) {
      body.innerHTML = '<div class="ph-note">暂无提示词记录：写完或生成后会自动暂存（下次启动自动清空），点「+ 保存当前」可永久保留。</div>';
      return;
    }
    const rows = [
      '<div class="ph-note">未单独保存的临时记录在下次启动时自动清空；点击内容或「填入」可一键填充。</div>'
    ];
    savedList.forEach(item => {
      rows.push(`<div class="ph-row">
        <span class="ph-tag saved">已保存</span>
        <span class="ph-txt" data-i18n-skip title="${esc(item.text)}" data-scope="saved" data-id="${esc(item.id)}" onclick="fillPromptById(this.dataset.scope, this.dataset.id)">${esc(item.title || item.text)}</span>
        <div class="ph-ops">
          <button type="button" class="btn btn-sm btn-blue" data-scope="saved" data-id="${esc(item.id)}" onclick="fillPromptById(this.dataset.scope, this.dataset.id)">填入</button>
          <button type="button" class="btn btn-sm" title="删除" data-scope="saved" data-id="${esc(item.id)}" onclick="deletePromptEntry(this.dataset.scope, this.dataset.id)">×</button>
        </div>
      </div>`);
    });
    tempList.forEach(item => {
      const alreadySaved = savedSet.has(item.text);
      rows.push(`<div class="ph-row">
        <span class="ph-tag temp">临时</span>
        <span class="ph-txt" data-i18n-skip title="${esc(item.text)}" data-scope="temp" data-id="${esc(item.id)}" onclick="fillPromptById(this.dataset.scope, this.dataset.id)">${esc(item.title || item.text)}</span>
        <div class="ph-ops">
          <button type="button" class="btn btn-sm btn-blue" data-scope="temp" data-id="${esc(item.id)}" onclick="fillPromptById(this.dataset.scope, this.dataset.id)">填入</button>
          ${alreadySaved ? '' : `<button type="button" class="btn btn-sm" data-id="${esc(item.id)}" onclick="savePromptFromTemp(this.dataset.id)">保存</button>`}
          <button type="button" class="btn btn-sm" title="移除临时记录" data-scope="temp" data-id="${esc(item.id)}" onclick="deletePromptEntry(this.dataset.scope, this.dataset.id)">×</button>
        </div>
      </div>`);
    });
    body.innerHTML = rows.join('');
  });
}

export async function loadGallery() {
  try {
    const data = await callApiJson('/api/gallery');
    galleryItems = data.items || [];
    renderGallery();
  } catch {}
}

export async function refreshGallerySafe() {
  if (_galleryReloadPromise) return _galleryReloadPromise;
  _galleryReloadPromise = loadGallery().finally(() => { _galleryReloadPromise = null; });
  return _galleryReloadPromise;
}

export async function syncGalleryForCompletedTask(snap) {
  const rawSeq = snap?.completion_seq;
  if (rawSeq === undefined || rawSeq === null) return;
  const seq = Number(rawSeq) || 0;
  if (seq <= lastSeenCompletionSeq) return;
  lastSeenCompletionSeq = seq;

  const comp = snap?.last_completed || null;
  if (comp && comp.status === 'failed' && snap?.active) {
    toast(I18n.text('❌ ' + (comp.error || '队列中有一项任务失败，请查看日志')));
  }
  await refreshGallerySafe();
  if (document.getElementById('taskDrawerModal')?.classList.contains('open')) {
    loadHistoryList();
  }
  if (comp && comp.status === 'done' && ['swap', 'video', 'image', 'upscale'].includes(comp.kind)) {
    const resObj = comp.result || {
      kind: comp.kind,
      name: comp.output_name,
      rel: comp.output_rel || comp.output_name,
      url: comp.result_url,
      orig_url: comp.orig_url || '',
    };
    const found = galleryItems.find(x => (x.rel || x.name) === (resObj.rel || resObj.name)) || resObj;
    if (comp.kind === task && found) {
      activeStageItem = found;
      renderActiveStage();
      renderGallery();
    }
  }
}

export function renderTopHardware() {
  const doc = appStatus?.env?.doctor || {};
  const env = appStatus?.env || {};
  const models = appStatus?.models || {};
  const dot = document.getElementById('topDot');
  const txt = document.getElementById('topGpuTxt');
  const bT = document.getElementById('bMatchTitle');
  const bS = document.getElementById('bMatchSub');

  const vram = doc.vram_total_gb || 0;
  const gpu = doc.gpu_name || '未检测到 GPU';
  const cc = doc.gpu_cc || 0;
  const gpus = env.gpus || [];
  const activeDev = Number(env.active_gpu_device ?? doc.gpu_device ?? 0);
  const cudaVis = env.cuda_visible_devices || '';
  const gpuPrefix = gpus.length > 1 ? `GPU #${activeDev} · ` : '';
  const cudaTag = cudaVis ? ` · CVD=${cudaVis}` : '';
  const commitAvail = env.commit_avail_gb || 0;
  const telaVer = doc.tela_version ? ` · tela ${doc.tela_version}` : '';

  if (!doc.cc_supported) {
    dot.className = 'dot err';
    txt.textContent = `${gpuPrefix}${gpu} (sm_${cc})${cudaTag} · 架构不支持`;
    bT.textContent = `${gpuPrefix}显卡架构暂不支持 (sm_${cc})`;
    bS.textContent = '官方 Tela 预编译包需 RTX 30/40/50 系 (sm_86+)，Turing sm_75 需自编译 v0.5.20+';
    return;
  }
  const isTuring = cc >= 75 && cc < 86;
  const envOk = env.cublas_ok && env.ffmpeg_ok && env.driver?.driver_ok !== false;
  const anyReady = models.ready_for_swap || models.ready_for_video || models.ready_for_image || models.ready_for_upscale;

  if (!envOk) {
    dot.className = 'dot warn';
    txt.textContent = `${gpuPrefix}${gpu} (${vram}G)${telaVer}${cudaTag} · 需补齐运行库`;
  } else if (isTuring) {
    dot.className = 'dot warn';
    txt.textContent = `${gpuPrefix}${gpu} (sm_${cc} Turing · ${vram}G)${telaVer}${cudaTag} · 需自编译内核`;
  } else if (!anyReady) {
    dot.className = 'dot warn';
    txt.textContent = `${gpuPrefix}${gpu} (${vram}G)${telaVer}${cudaTag} · 待配置模型`;
  } else {
    dot.className = 'dot';
    txt.textContent = `${gpuPrefix}${gpu} (${vram}G)${telaVer}${cudaTag} · 提交 ${commitAvail}G`;
  }

  const installed = (models.catalog || []).filter(item => item.installed).length;
  bT.textContent = `已安装 ${installed} 项模型 · ${gpuPrefix}${gpu} (${vram}G)`;
  bS.textContent = isTuring
    ? 'Turing (sm_75) 兼容 v0.5.20+，请确保使用包含 sm_75 算子的自编译 tela.exe（官方发布包仅含 sm_86/89/120）'
    : (installed
        ? `已发现 ${models.available_dit?.length || 0} 个主模型 · 当前模式能否运行见「开始」按钮上方`
        : '点击右侧「选 / 下模型」关联 ComfyUI 目录或一键下载组合');
}

export function inferLoraFamilyJs(name) {
  const low = String(name || '').trim().toLowerCase();
  if (!low || low === 'none' || low === 'auto') return low || 'none';
  if (low.includes('codecopsd')) return 'codecopsd';
  if (low.includes('dwd') || low.includes('pi_h3')) return 'dwd';
  if (low.includes('anyflow')) return 'anyflow2';
  if (low.includes('fl2v_turbo_8step') || low.includes('lightx2v')) return 'lightx2v';
  if (low.includes('pika')) return low.includes('8step') ? 'pika_8step' : 'pika';
  return 'style';
}

export function inferCkptPrecisionJs(name) {
  const low = String(name || '').toLowerCase();
  if (low.includes('nvfp4')) return 'nvfp4';
  if (low.includes('int4') || low.includes('w4a4') || low.includes('w4a8')) return 'int4';
  if (low.includes('bf16')) return 'bf16';
  return 'int8';
}

export function inferVideoTargetRoleJs() {
  const ckpt = document.getElementById('pvCkpt')?.value || 'auto';
  if (ckpt && ckpt !== 'auto') {
    const low = ckpt.toLowerCase();
    if (low.includes('ref2v') || low.includes('singularity') || low.includes('omniref') || low.includes('fasth3')) return 'ref2va';
    return 'fl2va';
  }
  const sub = state.video.submode || 'standard';
  if (sub === 'multiref') return state.video.multiItems.length > 0 || state.video.refmods.length > 0 ? 'ref2va' : 'fl2va';
  if (sub === 'inpaint') return 'ref2va';
  if (sub === 'shots') {
    const hasShotRawRefs = (state.video.shotsRefs || []).length > 0
      || (state.video.shots || []).some(s => s && ((Array.isArray(s.ref) && s.ref.length > 0) || (typeof s.ref === 'string' && s.ref.trim())));
    if (state.video.shotsMode === 'refmod' || hasShotRawRefs) return 'ref2va';
    return 'fl2va';
  }
  const hasStdRef = !!(state.video.singlePath || state.video.refmods.length);
  return (sub === 'fl2va' || !hasStdRef) ? 'fl2va' : 'ref2va';
}

export function buildGroupedLoraHtml(loras, wantRole, allowAuto, isNativeImage = false) {
  const clean = (loras || []).filter(l => l.role !== 'codecopsd' && l.role !== 'dwd_adapter' && !String(l.filename || '').toLowerCase().includes('codecopsd') && !String(l.filename || '').toLowerCase().includes('dwd'));
  let html = (allowAuto ? `<option value="auto">自动匹配推荐 LoRA</option>` : '') +
             `<option value="none">不使用 LoRA（原生去噪）</option>`;
  const good = [], bad = [];
  for (const l of clean) {
    const fam = inferLoraFamilyJs(l.filename);
    if (isNativeImage) {
      if (fam === 'style') good.push(l);
      else bad.push(l);
    } else if (!wantRole || l.role === wantRole || l.role === 'any' || fam === 'style') {
      good.push(l);
    } else {
      bad.push(l);
    }
  }
  if (good.length) {
    html += `<optgroup label="✓ 匹配当前底座">` +
      good.map(l => `<option value="${esc(l.filename)}" data-i18n-skip>${esc(l.filename)} (${l.size_gb}G)</option>`).join('') +
      `</optgroup>`;
  }
  if (bad.length) {
    const grpLbl = isNativeImage ? '⚠ 视频加速 LoRA（原生生图不适用）' : `⚠ 跨线 LoRA（非 ${String(wantRole).toUpperCase()}）`;
    html += `<optgroup label="${esc(grpLbl)}">` +
      bad.map(l => `<option value="${esc(l.filename)}"${expertOverride ? '' : ' disabled'} data-i18n-skip>${esc(l.filename)} (${l.size_gb}G)</option>`).join('') +
      `</optgroup>`;
  }
  return html;
}

export function populateModelSelectors() {
  const m = appStatus?.models || {};
  const dits = m.available_dit || [];
  const videoDits = dits.filter(d => d.role !== 'image' && d.role !== 'remake_swap' && d.role !== 'remake_edit');
  const swapDits = dits.filter(d => d.role !== 'image');
  const imgDits = dits.filter(d => d.role !== 'remake_swap' && d.role !== 'remake_edit');
  const loras = m.available_loras || [];
  const tes = m.available_text_encoders || [];
  const vaes = m.available_image_vaes || [];
  const dwds = m.available_dwd_adapters || [];

  const optDit = (list, autoLabel) =>
    `<option value="auto">${esc(autoLabel)}</option>` +
    list.map(d => `<option value="${esc(d.filename)}" data-i18n-skip>${esc(d.filename)} (${d.precision.toUpperCase()} · ${d.size_gb}G)</option>`).join('');

  const fillKeep = (id, html, fallback) => {
    const el = document.getElementById(id);
    if (!el) return;
    const prev = el.value;
    el.innerHTML = html;
    if (prev && [...el.options].some(o => o.value === prev)) el.value = prev;
    else if (fallback != null && [...el.options].some(o => o.value === fallback)) el.value = fallback;
  };

  // L1 hard rule: Video & Image exclude Viggle Remake checkpoints; Video & Swap exclude image-only checkpoints
  fillKeep('pvCkpt', optDit(videoDits, '自动选择最佳视频底座'), 'auto');
  fillKeep('psCkpt', optDit(swapDits, '自动匹配当前换人/编辑底座'), 'auto');
  fillKeep('piCkpt', optDit(imgDits, '自动（默认优先 H3-Image，未装时自动降级视频底座）'), 'auto');

  const teHtml = `<option value="">默认 Qwen3-VL 32B INT8</option>` +
    tes.map(t => `<option value="${esc(t.filename)}">${esc(t.label)} (${t.size_gb}G)</option>`).join('');
  fillKeep('pvTextEnc', teHtml, '');
  fillKeep('psTextEnc', teHtml, '');
  fillKeep('piTextEnc', teHtml, '');

  const vaeHtml = `<option value="auto">自动（优先 Ostris 2D 去网格）</option>` +
    vaes.map(v => `<option value="${esc(v.filename)}">${esc(v.label)}</option>`).join('') +
    `<option value="off">关闭（回退 3D Video VAE）</option>`;
  fillKeep('piImgVae', vaeHtml, 'auto');

  const dwdHtml = `<option value="">不使用 DWD</option>` +
    dwds.map(d => `<option value="${esc(d.filename)}" data-i18n-skip>${esc(d.filename)}</option>`).join('');
  fillKeep('pvDwd', dwdHtml, '');

  const cleanLoras = loras.filter(l => l.role !== 'codecopsd' && l.role !== 'dwd_adapter');
  fillKeep('pvLora2', `<option value="">无副 LoRA</option>` + cleanLoras.map(l => `<option value="${esc(l.filename)}" data-i18n-skip>${esc(l.filename)}</option>`).join(''), '');
  ['video', 'swap', 'image'].forEach(k => renderExtraLoras(k));

  const lus = m.available_latent_upscalers || [];
  const has3d = lus.some(u => u.variant === '3d_conv_v1' || !String(u.filename || '').toLowerCase().includes('lms'));
  const hasLms = lus.some(u => u.variant === 'lms_v01' || String(u.filename || '').toLowerCase().includes('lms'));
  const extraLus = lus.filter(u => {
    const fn = String(u.filename || '').toLowerCase();
    return fn !== 'minimax_h3_latent_upscaler_3d_conv_v1_bf16.safetensors'
      && fn !== 'minimax_h3_latent_upscaler_3d_conv_v1_fp16.safetensors'
      && fn !== 'h3_upscaler_lms_v0.1.safetensors'
      && fn !== 'h3_upscaler_lms_v0.1_fp32.safetensors';
  });
  const luHtml = `<option value="off">关闭</option><option value="auto">自动选择已装二采模型</option>`
    + `<option value="3d_conv_v1">H3 3D-Conv v1 · 自然通用${has3d ? ' · 已就绪' : ' (未下载)'}</option>`
    + `<option value="lms_v01">H3 LMS v0.1 · 锐度增强${hasLms ? ' · 已就绪' : ' (未下载)'}</option>`
    + extraLus.map(u => `<option value="${esc(u.filename)}" data-i18n-skip>${esc(u.filename)} (${u.size_gb}G)</option>`).join('');
  fillKeep('pvLatentUpscaler', luHtml, state.video.latentUpscaler || 'off');
  fillKeep('psLatentUpscaler', luHtml, state.swap.latentUpscaler || 'off');
  const bLuHtml = `<option value="off">关闭（标准单段直出）</option>`
    + `<option value="3d_conv_v1">H3 3D-Conv v1 · 2× 潜空间二采（自然通用）${has3d ? ' · 已就绪' : ' (未下载)'}</option>`
    + `<option value="lms_v01">H3 LMS v0.1 · 2× 潜空间二采（锐度增强）${hasLms ? ' · 已就绪' : ' (未下载)'}</option>`
    + extraLus.map(u => `<option value="${esc(u.filename)}" data-i18n-skip>${esc(u.filename)} (${u.size_gb}G)</option>`).join('');
  fillKeep('bVidLatentUpscaler', bLuHtml, state.video.latentUpscaler || 'off');
  fillKeep('bSwapLatentUpscaler', bLuHtml, state.swap.latentUpscaler || 'off');

  const cns = m.available_controlnets || [];
  const cnHtml = `<option value="off">关闭</option><option value="auto">自动选最佳 ControlNet v2</option>` +
    cns.map(c => `<option value="${esc(c.filename)}" data-i18n-skip>${esc(c.filename)} (${c.size_gb}G)</option>`).join('');
  fillKeep('pvControlnet', cnHtml, state.video.controlnet || 'off');
  fillKeep('psControlnet', cnHtml, state.swap.controlnet || 'off');

  ['video', 'swap', 'image'].forEach(k => renderDialList(k));
  renderControlUi('video');
  renderControlUi('swap');

  populateRefmodSelects();
  renderShotCards();
  refreshCompatibilitySelects();
  _refreshChainedUpscaleUi('video');
  _refreshChainedUpscaleUi('swap');
  updateImgEngineBadge();
  syncBeginnerRecipeSelect();
  schedulePreview();
}

export function renderExtraLoras(kind) {
  const boxId = kind === 'video' ? 'pvExtraLorasList' : (kind === 'swap' ? 'psExtraLorasList' : 'piExtraLorasList');
  const box = document.getElementById(boxId);
  if (!box) return;
  const list = state[kind]?.extraLoras || [];
  const cleanLoras = (appStatus?.models?.available_loras || []).filter(l => l.role !== 'codecopsd' && l.role !== 'dwd_adapter');
  if (!list.length) {
    box.innerHTML = '';
    return;
  }
  box.innerHTML = list.map((item, idx) => {
    const curFile = String(item?.file || '');
    const curKnown = cleanLoras.some(l => l.filename === curFile);
    const optsHtml = `<option value="">选择 LoRA...</option>`
      + (curFile && !curKnown ? `<option value="${esc(curFile)}" selected data-i18n-skip>${esc(curFile)}</option>` : '')
      + cleanLoras.map(l => `<option value="${esc(l.filename)}"${l.filename === curFile ? ' selected' : ''} data-i18n-skip>${esc(l.filename)}</option>`).join('');
    const curMode = String(item?.mode || 'auto');
    const strVal = item?.strength != null ? item.strength : 0.8;
    return `
      <div style="display:flex;gap:5px;align-items:center;">
        <select style="flex:1;" onchange="updateExtraLora('${kind}',${idx},'file',this.value)">${optsHtml}</select>
        <input type="number" class="mono" value="${esc(strVal)}" step="0.1" min="0" max="2.0" style="width:58px;" title="LoRA 强度" oninput="updateExtraLora('${kind}',${idx},'strength',this.value)" />
        <select style="width:82px;" title="LoRA 挂载模式" onchange="updateExtraLora('${kind}',${idx},'mode',this.value)">
          <option value="auto"${curMode === 'auto' ? ' selected' : ''}>auto</option>
          <option value="branch"${curMode === 'branch' ? ' selected' : ''}>branch</option>
          <option value="fold"${curMode === 'fold' ? ' selected' : ''}>fold</option>
          <option value="ref"${curMode === 'ref' ? ' selected' : ''}>ref</option>
        </select>
        <button type="button" class="btn btn-sm" onclick="removeExtraLora('${kind}',${idx})" title="移除此 LoRA">×</button>
      </div>`;
  }).join('');
}

export function addExtraLora(kind, item = null) {
  if (!state[kind]) return;
  if (!Array.isArray(state[kind].extraLoras)) state[kind].extraLoras = [];
  state[kind].extraLoras.push({
    file: String(item?.file || ''),
    strength: item?.strength != null ? Math.max(0, Math.min(2, numOr(item.strength, 0.8))) : 0.8,
    mode: String(item?.mode || 'auto'),
  });
  if (kind === 'video') markProCustom();
  renderExtraLoras(kind);
  schedulePreview();
}

export function updateExtraLora(kind, idx, field, val) {
  const row = state[kind]?.extraLoras?.[idx];
  if (!row) return;
  if (field === 'strength') row.strength = Math.max(0, Math.min(2, numOr(val, 0.8)));
  else if (field === 'mode') row.mode = String(val || 'auto');
  else row.file = String(val || '');
  if (kind === 'video') markProCustom();
  schedulePreview();
}

export function removeExtraLora(kind, idx) {
  if (!Array.isArray(state[kind]?.extraLoras)) return;
  state[kind].extraLoras.splice(idx, 1);
  if (kind === 'video') markProCustom();
  renderExtraLoras(kind);
  schedulePreview();
}

export function _serializeExtraLoras(kind) {
  return (state[kind]?.extraLoras || [])
    .filter(x => x && String(x.file || '').trim() && String(x.file).trim().toLowerCase() !== 'none')
    .map(x => ({
      file: String(x.file).trim(),
      strength: Math.max(0, Math.min(2, numOr(x.strength, 0.8))),
      mode: String(x.mode || 'auto'),
    }));
}

export function populateRefmodSelects() {
  const rms = appStatus?.models?.available_refmods || [];
  const html = rms.length
    ? `<option value="">选择已编译 RefMod (${rms.length})...</option>` +
      rms.map(r => `<option value="${esc(r.name)}" data-i18n-skip>${esc(r.name)} (${r.concept || 'latent'} · ${r.size_mb}M)</option>`).join('')
    : `<option value="">暂无已编译 RefMod（点右侧新建）</option>`;
  ['bsRefmodSel', 'psRefmodSel', 'bvRefmodSel', 'pvRefmodSel', 'biRefmodSel', 'piRefmodSel'].forEach(id => {
    const el = document.getElementById(id);
    if (el) el.innerHTML = html;
  });
  if (state.video.submode === 'shots') renderShotCards();
}

export function refreshCompatibilitySelects() {
  const m = appStatus?.models || {};
  const dits = m.available_dit || [];
  const loras = m.available_loras || [];
  const cc = appStatus?.env?.doctor?.gpu_cc || 0;

  const fillKeep = (id, html, fallback) => {
    const el = document.getElementById(id);
    if (!el) return;
    const prev = el.value;
    el.innerHTML = html;
    const prevOpt = [...el.options].find(o => o.value === prev && !o.disabled);
    if (prevOpt) el.value = prev;
    else if (fallback != null && [...el.options].some(o => o.value === fallback && !o.disabled)) el.value = fallback;
    else el.value = el.options[0]?.value || '';
  };

  // Group LoRAs by matching role in BOTH Beginner & Pro!
  const vidRole = inferVideoTargetRoleJs();
  const vidLoraHtml = buildGroupedLoraHtml(loras, vidRole, true, false);
  fillKeep('bVidLora', vidLoraHtml, state.video.lora);
  fillKeep('pvLora', vidLoraHtml, state.video.lora);
  state.video.lora = document.getElementById('pvLora')?.value || 'auto';

  const swapLoraHtml = buildGroupedLoraHtml(loras, 'ref2va', true, false);
  fillKeep('bSwapLora', swapLoraHtml, state.swap.lora);
  fillKeep('psLora', swapLoraHtml, state.swap.lora);
  state.swap.lora = document.getElementById('psLora')?.value || 'auto';

  const imgCkpt = document.getElementById('piCkpt')?.value || 'auto';
  const isImgInpaint = state.image.submode === 'inpaint';
  const isNativeImg = !isImgInpaint && (imgCkpt === 'auto' ? !!m.has_h3_image_dit : imgCkpt.toLowerCase().includes('image'));
  const imgLoraHtml = isImgInpaint
    ? buildGroupedLoraHtml(loras, 'ref2va', true, false)
    : buildGroupedLoraHtml(loras, 'image', false, isNativeImg);
  fillKeep('bImgLora', imgLoraHtml, state.image.lora);
  fillKeep('piLora', imgLoraHtml, state.image.lora);
  state.image.lora = document.getElementById('piLora')?.value || (isImgInpaint ? 'auto' : 'none');

  // Enforce L0 + L2 quant & LoRA mode legal options for pvDitQuant / psDitQuant / pvLoraMode / pvVaeDec
  const applyQuantGates = (ckptSelId, quantSelId, loraModeSelId) => {
    const ckptVal = document.getElementById(ckptSelId)?.value || 'auto';
    const qSel = document.getElementById(quantSelId);
    const lmSel = loraModeSelId ? document.getElementById(loraModeSelId) : null;
    const explicit = ckptVal && ckptVal !== 'auto';
    const prec = explicit ? inferCkptPrecisionJs(ckptVal) : '';
    if (qSel) {
      for (const opt of qSel.options) {
        const v = opt.value;
        let dis = false;
        if ((v === 'nvfp4' || v === 'nvfp4a8') && cc > 0 && cc < 120) dis = true;
        if (explicit && v !== 'auto') {
          if (prec === 'nvfp4' && v !== 'nvfp4' && v !== 'nvfp4a8') dis = true;
          if (prec === 'int4' && v !== 'w4a8') dis = true;
          if (prec === 'int8' && v !== 'int8') dis = true;
          if (prec === 'bf16' && v !== 'bf16') dis = true;
        }
        opt.disabled = dis;
      }
      if (qSel.selectedOptions[0]?.disabled) qSel.value = 'auto';
    }
    if (lmSel) {
      const isLowbit = explicit && (prec === 'nvfp4' || prec === 'int4');
      for (const opt of lmSel.options) {
        opt.disabled = isLowbit && opt.value === 'fold';
      }
      if (lmSel.selectedOptions[0]?.disabled) lmSel.value = 'auto';
    }
  };
  applyQuantGates('pvCkpt', 'pvDitQuant', 'pvLoraMode');
  applyQuantGates('psCkpt', 'psDitQuant', null);

  const doc = appStatus?.env?.doctor || {};
  const caps = doc.tela_caps || {};

  // L0 + version gating for Attention quant (attn=fp4 requires Blackwell sm_120+ & tela >= 0.4.11)
  ['pvAttnQuant', 'psAttnQuant'].forEach(id => {
    const sel = document.getElementById(id);
    if (!sel) return;
    for (const opt of sel.options) {
      if (opt.value === 'fp4') opt.disabled = (cc > 0 && cc < 120) || caps.attn_fp4 === false;
      else opt.disabled = false;
    }
    if (sel.selectedOptions[0]?.disabled) sel.value = 'auto';
  });

  // L0 + version gating for Video VAE decode (int4 sm_86 only; int8:bf16 requires tela >= 0.4.16)
  ['pvVaeDec', 'psVaeDec'].forEach(id => {
    const vdSel = document.getElementById(id);
    if (!vdSel) return;
    for (const opt of vdSel.options) {
      if (opt.value === 'int4') opt.disabled = cc >= 90;
      else if (opt.value === 'int8:bf16') opt.disabled = caps.vae_bf16 === false;
      else opt.disabled = false;
    }
    if (vdSel.selectedOptions[0]?.disabled) vdSel.value = 'int8';
  });

  // Version gating for DnA --ref-cache (requires tela >= 0.4.9)
  ['pvRefCache', 'psRefCache'].forEach(id => {
    const rcSel = document.getElementById(id);
    if (!rcSel) return;
    for (const opt of rcSel.options) {
      opt.disabled = caps.ref_cache === false && opt.value !== 'off';
    }
    if (rcSel.selectedOptions[0]?.disabled) rcSel.value = 'off';
  });

  // Version gating for v0.5.3+ / v0.5.5+ flow-matching samplers
  const pvSampSel = document.getElementById('pvSampler');
  if (pvSampSel) {
    for (const opt of pvSampSel.options) {
      const v = opt.value;
      if (v === 'res_multistep') opt.disabled = caps.res_multistep === false;
      else if (['euler_ancestral', 'dpmpp_2m', 'dpmpp_2m_sde', 'er_sde', 'dpmpp_3m_sde'].includes(v)) {
        opt.disabled = caps.multistep_samplers === false;
      }
    }
    if (pvSampSel.selectedOptions[0]?.disabled) pvSampSel.value = 'auto';
  }

  enforceManualFoolproofing();
}

export function updateImgEngineBadge() {
  const m = appStatus?.models || {};
  const isInpaint = state.image.submode === 'inpaint';
  const ckpt = document.getElementById('piCkpt')?.value || 'auto';
  const isAuto = ckpt === 'auto';
  const hitsH3Img = !isInpaint && (isAuto ? !!m.has_h3_image_dit : ckpt.toLowerCase().includes('image'));
  const hasAny = (m.available_dit || []).length > 0;
  ['bImgEngineBadge', 'pImgEngineBadge'].forEach(id => {
    const el = document.getElementById(id);
    if (!el) return;
    if (isInpaint) {
      el.className = 'badge b-blue';
      el.textContent = '局部重绘 · Ref2VA + Pika';
    } else if (hitsH3Img) {
      el.className = 'badge b-green';
      el.textContent = '默认原生 H3-Image · 6步 PDD';
    } else if (hasAny) {
      el.className = 'badge b-amber';
      el.textContent = isAuto ? '已自动降级：视频底座单帧' : '已手动指定：视频底座单帧';
    } else {
      el.className = 'badge b-red';
      el.textContent = '尚未安装生图模型';
    }
  });
  ['bImgEngineNote', 'pImgEngineNote'].forEach(id => {
    const el = document.getElementById(id);
    if (!el) return;
    if (isInpaint) {
      el.style.color = 'var(--blue)';
      el.textContent = '静帧局部重绘 / FaceFix 自动匹配 Ref2VA 底座 + Pika LoRA。';
    } else if (hitsH3Img) {
      el.style.color = 'var(--ink-3)';
      el.innerHTML = '图像模式默认优先使用 <b>原生 H3-Image</b>（6 步极速 4–16MP）；仅在未安装 H3-Image 时才自动向下降级为视频底座出单帧。';
    } else if (hasAny) {
      el.style.color = 'var(--amber)';
      el.innerHTML = isAuto
        ? '本机未检测到原生 H3-Image，已自动向下降级为视频底座单帧模式。<a href="javascript:void(0)" style="color:var(--blue);text-decoration:underline;margin-left:6px;" onclick="openModal(\'modelsModal\')">去模型管家下载 H3-Image</a>'
        : '当前已手动指定视频底座出单帧；如需 6 步 16MP 原生体验，请将主模型切回「自动（默认优先 H3-Image）」。';
    } else {
      el.style.color = 'var(--red)';
      el.innerHTML = '尚未安装生图底座，请打开「模型管家」勾选 16MP 超清生图（原生 H3-Image）。';
    }
  });
}

/* ================= MODE, TASK & STAGE MOUNTING ================= */
export function mountStage() {
  const host = document.getElementById(mode === 'beginner' ? 'begStageHost' : 'proStageHost');
  const other = document.getElementById(mode === 'beginner' ? 'proStageHost' : 'begStageHost');
  other.innerHTML = '';
  host.innerHTML = document.getElementById('tplStage').innerHTML;
  ['swap', 'video', 'image', 'upscale'].forEach(k => document.getElementById('st-' + k)?.classList.toggle('hidden', k !== task));
  renderActiveStage();
  renderGallery();
}

export function renderProRail() {
  const rails = {
    video: [
      ['01', '流派与底座', '配方 · DiT · LoRA', 'pv-1'],
      ['02', '素材与剧本', '参考 · AI写词 · 音轨', 'pv-2'],
      ['03', '画布与滑窗', '官方像素 · 长视频', 'pv-3'],
      ['04', '采样与防冲突', 'Sigmas · Spark · 实验', 'pv-4'],
      ['05', '潜空间二采', '3D-Conv · LMS · SelfLift', 'pv-5'],
      ['06', '像素超分', 'RelayVSR · SeedVR2 · 直出', 'pv-6']
    ],
    swap: [
      ['01', '换人/编辑引擎', 'Ref2VA · Viggle · 缓存', 'ps-1'],
      ['02', '素材与指令', '角色 · 锚点 · AI识别', 'ps-2'],
      ['03', '画幅与防爆', '滑窗 · 试片 · 羽化VAE', 'ps-3'],
      ['04', '潜空间二采', '3D-Conv · LMS · SelfLift', 'ps-4'],
      ['05', '像素超分', 'RelayVSR · SeedVR2 · 直出', 'ps-5']
    ],
    image: [
      ['01', '生图底座', 'H3-Image · 2D VAE', 'pi-1'],
      ['02', '画面与参考图', 'AI写词 · 1–9张合拍', 'pi-2'],
      ['03', '像素与采样', '4K/5K · 步数 · 种子', 'pi-3'],
      ['04', '高清超分', 'RelayVSR · SeedVR2 · 直出', 'pi-4']
    ],
    upscale: [
      ['01', '输入与引擎', 'RelayVSR · SeedVR2', 'pu-1'],
      ['02', '画质与分块', 'detail · tile · 编码', 'pu-2']
    ]
  }[task] || [];
  document.getElementById('proRail').innerHTML = `<div class="rail-cap">管线执行顺序</div>` + rails.map(r => `
    <button type="button" class="rail-btn" data-step="${r[3]}" title="${esc(r[1] + ' · ' + r[2])}" onclick="expandStep('${r[3]}')">
      <span class="rail-num mono">${r[0]}</span>
      <div><div class="rail-t">${r[1]}</div><div class="rail-s">${r[2]}</div></div>
    </button>`).join('');
  syncRailFromDom();
  updateStepSummaries();
  syncLayoutStickyOffsets();
}


export function stepCardsOf(taskKey) {
  const box = document.getElementById('p-' + taskKey);
  return box ? Array.from(box.children).filter(c => c.classList.contains('card')) : [];
}

export function syncRailActive(id) {
  document.querySelectorAll('#proRail .rail-btn').forEach(b => {
    b.classList.toggle('active', b.dataset.step === id);
  });
}

export function syncRailFromDom() {
  const open = stepCardsOf(task).find(c => !c.classList.contains('collapsed'));
  syncRailActive(open ? open.id : '');
}

export function expandStep(id, doScroll = true) {
  const card = document.getElementById(id);
  if (!card) return;
  const box = card.parentElement;
  Array.from(box.children).forEach(c => {
    if (c.classList.contains('card')) c.classList.toggle('collapsed', c.id !== id);
  });
  syncRailActive(id);
  updateStepSummaries();
  if (doScroll) card.scrollIntoView({ behavior: 'smooth', block: 'start' });
}

export function resetSteps(taskKey) {
  const def = DEFAULT_STEP[taskKey];
  if (!def) return;
  stepCardsOf(taskKey).forEach(c => c.classList.toggle('collapsed', c.id !== def));
  syncRailFromDom();
  updateStepSummaries();
  syncLayoutStickyOffsets();
}

export function setCardSummary(cardId, text) {
  const card = document.getElementById(cardId);
  if (!card) return;
  const hd = card.querySelector(':scope > .pipe-hd');
  if (!hd) return;
  let pill = hd.querySelector(':scope > .step-sum');
  if (!pill) {
    pill = document.createElement('span');
    pill.className = 'step-sum mono';
    hd.appendChild(pill);
  }
  pill.textContent = text || '';
}

export function updateStepSummaries() {
  // Swap cards
  const engLbl = state.swap.engine === 'viggle_edit' ? 'Viggle Edit' : (state.swap.engine === 'viggle_swap' ? 'Viggle 6步' : 'Ref2VA');
  const psCkpt = document.getElementById('psCkpt')?.value || 'auto';
  const swDialCnt = (state.swap.dials || []).length;
  setCardSummary('ps-1', `${engLbl} · ${psCkpt === 'auto' ? 'Auto' : psCkpt.slice(0, 18)}${swDialCnt ? ` · Dial×${swDialCnt}` : ''}`);
  const swapMatParts = [];
  swapMatParts.push(state.swap.rolePath ? '参考图 ✓' : '缺参考图');
  swapMatParts.push(state.swap.vidPath ? (state.swap.vidMeta?.duration ? `原片 ${state.swap.vidMeta.duration}s` : '原视频 ✓') : '缺原视频');
  if (state.swap.extraRefs?.length) swapMatParts.push(`+${state.swap.extraRefs.length}图`);
  if (state.swap.controlnet && state.swap.controlnet !== 'off') swapMatParts.push('CN');
  setCardSummary('ps-2', swapMatParts.join(' · '));
  setCardSummary('ps-3', `${state.swap.aspect === 'custom' ? getActiveCanvasSize('swap') : (state.swap.aspect || 'auto')} · ${state.swap.aspect === 'custom' ? '自定义' : (state.swap.mp || '0.5') + 'MP'} · ${state.swap.durMode === 'preview_5s' ? '5s试片' : '全长'}`);
  const swPipe = _calcPipelineSizeInfo('swap');
  setCardSummary('ps-4', swPipe.luEnabled ? `${swPipe.luLabel} ${swPipe.luScale}× → ${swPipe.stage2Size}` : `关闭 · ${swPipe.baseSize}`);
  setCardSummary('ps-5', swPipe.upEnabled ? `${swPipe.upLabel} ${swPipe.upScale}× → ${swPipe.finalSize}` : `关闭 · ${swPipe.stage2Size}`);

  // Video cards
  const activeR = recipes.find(r => r.id === activeRecipeId);
  const pvCkpt = document.getElementById('pvCkpt')?.value || 'auto';
  const vidDialCnt = (state.video.dials || []).length;
  setCardSummary('pv-1', (activeR ? I18n.protect(activeR.short_name || activeR.name) : (pvCkpt === 'auto' ? 'Auto' : I18n.protect(pvCkpt.slice(0, 22)))) + (vidDialCnt ? ` · Dial×${vidDialCnt}` : ''));
  const vidParts = [];
  if (state.video.submode === 'multiref') vidParts.push(`多参 ${(state.video.multiItems || []).length}项`);
  else if (state.video.submode === 'fl2va') vidParts.push(`首尾帧 ${(state.video.firstPath ? 1 : 0) + (state.video.lastPath ? 1 : 0)}/2`);
  else if (state.video.submode === 'shots') {
    const shCnt = (state.video.shots || []).length;
    const imgCnt = (state.video.firstPath ? 1 : 0) + (state.video.lastPath ? 1 : 0)
      + (state.video.shots || []).filter(s => s.first_frame || s.last_frame).length;
    vidParts.push(`故事板 ${shCnt}镜` + (imgCnt ? ` · ${imgCnt}图` : ''));
  }
  else vidParts.push(state.video.singlePath ? '单图 ✓' : '纯文生');
  if (state.video.submode !== 'shots') vidParts.push(state.video.prompt?.trim() ? '提示词 ✓' : '待写词');
  if (state.video.controlnet && state.video.controlnet !== 'off') vidParts.push('CN');
  setCardSummary('pv-2', vidParts.join(' · '));
  const vSize = getActiveCanvasSize('video');
  setCardSummary('pv-3', `${vSize ? vSize + ' · ' : ''}${state.video.aspect === 'custom' ? '自定义' : state.video.mp + 'MP'} · ${state.video.seconds}s`);
  const pvSamp = document.getElementById('pvSampler')?.value || 'auto';
  const pvSteps = Number(document.getElementById('pvSteps')?.value || 0);
  const pvKnotsRaw = (document.getElementById('pvKnots')?.value || '').trim();
  const pvKnotPts = pvKnotsRaw ? pvKnotsRaw.split(/[\s,，]+/).filter(Boolean).length : 0;
  const pvStepTxt = pvKnotPts >= 2 ? `${pvKnotPts - 1}步(Sigmas)` : (pvSteps > 0 ? `${pvSteps}步` : '自动步');
  const pvCfg = document.getElementById('pvCfg')?.value || '1.0';
  setCardSummary('pv-4', `${pvSamp} · ${pvStepTxt} · CFG ${pvCfg}`);
  const vidPipe = _calcPipelineSizeInfo('video');
  setCardSummary('pv-5', vidPipe.luEnabled ? `${vidPipe.luLabel} ${vidPipe.luScale}× → ${vidPipe.stage2Size}` : `关闭 · ${vidPipe.baseSize}`);
  setCardSummary('pv-6', vidPipe.upEnabled ? `${vidPipe.upLabel} ${vidPipe.upScale}× → ${vidPipe.finalSize}` : `关闭 · ${vidPipe.stage2Size}`);

  // Image cards
  const piCkpt = document.getElementById('piCkpt')?.value || 'auto';
  setCardSummary('pi-1', piCkpt === 'auto' ? 'H3-Image · Auto' : piCkpt.slice(0, 22));
  const imgRefsCnt = (state.image.refs || []).length;
  setCardSummary('pi-2', `${imgRefsCnt ? `参考 ${imgRefsCnt}图 · ` : ''}${state.image.prompt?.trim() ? '提示词 ✓' : '待写词'}`);
  const iSize = getActiveCanvasSize('image');
  setCardSummary('pi-3', `${iSize ? iSize + ' · ' : ''}${state.image.aspect === 'custom' ? '自定义' : (state.image.mp || '4mp').toUpperCase()}`);
  const imgUp = _calcUpscaledSizeLabel('image');
  setCardSummary('pi-4', imgUp.enabled ? `${imgUp.engLabel} ${imgUp.scale}× → ${imgUp.outSize}` : `关闭 · ${imgUp.baseSize}`);

  // Upscale cards
  const u = state.upscale;
  setCardSummary('pu-1', `${u.inputName ? I18n.protect(u.inputName.slice(0, 14)) : '未选输入'} · ${u.upscaler} · ${u.scale}×`);
  setCardSummary('pu-2', `${String(u.quant || 'int8').toUpperCase()} · ${String(u.upscaler || '').startsWith('relay') ? `detail=${u.detail}` : `fix=${u.colorFix}`}`);
}

if (typeof document !== 'undefined' && typeof document.addEventListener === 'function') {
  document.addEventListener('click', (e) => {
    const hd = e.target?.closest?.('#proView .card > .pipe-hd');
    if (!hd) return;
    const op = e.target?.closest?.('button, a, select, input, summary, label');
    if (op && hd.contains(op)) return;
    const card = hd.parentElement;
    if (card.classList.contains('collapsed')) {
      expandStep(card.id, false);
    } else {
      card.classList.add('collapsed');
      syncRailFromDom();
      updateStepSummaries();
    }
  });
}

export function setMode(m, persist = false) {
  mode = m;
  document.getElementById('btn-beg').classList.toggle('active', m === 'beginner');
  document.getElementById('btn-pro').classList.toggle('active', m === 'pro');
  document.getElementById('beginnerView').classList.toggle('hidden', m !== 'beginner');
  document.getElementById('proView').classList.toggle('hidden', m !== 'pro');
  mountStage();
  ['swap', 'video', 'image'].forEach(k => renderRefmodLists(k));
  renderShotCards();
  renderUpscaleDrops();
  if (m === 'pro') { renderProRail(); renderRecipePills(); drawSig(); resetSteps(task); }
  syncBeginnerRecipeSelect();
  updateBeginnerSyncBanner();
  schedulePreview(true);
  syncLayoutStickyOffsets();
  if (persist) callApiJson('/api/settings', { method: 'POST', body: JSON.stringify({ user_ui_mode: m }) }).catch(() => {});
}

export function getSwapCtaLabel() {
  if (state.swap.engine === 'viggle_swap') return '开始 Viggle 换人';
  if (state.swap.engine === 'viggle_edit') return '开始 Viggle 视频编辑';
  return '开始人物替换';
}

export function setTask(t) {
  pauseAllStageVideos();
  task = t;
  ['swap', 'video', 'image', 'upscale'].forEach(k => {
    document.getElementById('tab-' + k)?.classList.toggle('active', k === t);
    document.getElementById('b-' + k)?.classList.toggle('hidden', k !== t);
    document.getElementById('p-' + k)?.classList.toggle('hidden', k !== t);
  });
  const ctas = { swap: getSwapCtaLabel(), video: '开始生成有声视频', image: '生成超清大图', upscale: '开始原生高清超分' };
  document.getElementById('bCta').textContent = ctas[t] || '开始生成';
  document.getElementById('pCta').textContent = ctas[t] || '开始生成';
  mountStage();
  if (mode === 'pro') { renderProRail(); resetSteps(t); }
  syncBatchUiFromState();
  updateBeginnerSyncBanner();
  schedulePreview(true);
  syncLayoutStickyOffsets();
}

export function syncBatchField(field, val) {
  const cur = state[task];
  if (!cur) return;
  if (field === 'count') cur.batchCount = Math.max(1, Math.min(10, Number(val) || 1));
  else if (field === 'seedMode') cur.batchSeedMode = ['random', 'increment', 'same'].includes(val) ? val : 'random';
  else if (field === 'outName') cur.outName = String(val || '');
  syncBatchUiFromState();
}

export function syncBatchUiFromState() {
  const cur = state[task];
  if (!cur) return;
  const cnt = Math.max(1, Math.min(10, Number(cur.batchCount) || 1));
  const sm = cur.batchSeedMode || 'random';
  const out = cur.outName || '';
  ['bBatchCount', 'pBatchCount'].forEach(id => { const el = document.getElementById(id); if (el) el.value = String(cnt); });
  ['bBatchSeedMode', 'pBatchSeedMode'].forEach(id => { const el = document.getElementById(id); if (el) el.value = sm; });
  ['bBatchSeedWrap', 'pBatchSeedWrap'].forEach(id => { const el = document.getElementById(id); if (el) el.classList.toggle('hidden', cnt <= 1); });
  ['bOutName', 'pOutName'].forEach(id => { const el = document.getElementById(id); if (el && el.value !== out) el.value = out; });
}

export function setSwapEngine(eng, opts = {}) {
  const prevEng = state.swap.engine || 'ref2va';
  const nextEng = ['ref2va', 'viggle_swap', 'viggle_edit'].includes(eng) ? eng : 'ref2va';
  state.swap.engine = nextEng;
  const isRemake = nextEng === 'viggle_swap' || nextEng === 'viggle_edit';
  const isEdit = nextEng === 'viggle_edit';

  document.querySelectorAll('#bSwapEngineSeg .seg-item, #pSwapEngineSeg .seg-item').forEach(b => {
    b.classList.toggle('active', b.dataset.val === nextEng);
  });
  const toggleEl = (id, hide) => { const el = document.getElementById(id); if (el) el.classList.toggle('hidden', !!hide); };
  toggleEl('bSwapExtraWrap', !isRemake);
  toggleEl('bSwapRef2vaFields', isEdit);
  toggleEl('bSwapEditFields', !isEdit);
  toggleEl('bSwapPinsRow', !isRemake);
  toggleEl('psPinsRow', !isRemake);
  toggleEl('bSwapBlurWrap', isEdit);
  toggleEl('bSwapLoraWrap', isRemake);
  toggleEl('bSwapOptsRow', isEdit);
  const bOptsRow = document.getElementById('bSwapOptsRow');
  if (bOptsRow) bOptsRow.className = isEdit ? 'hidden' : (isRemake ? '' : 'g2');
  toggleEl('psLoraWrap', isRemake);
  toggleEl('psRefTokensWrap', isRemake);
  const ckRow = document.getElementById('psCkptLoraRow');
  if (ckRow) ckRow.className = isRemake ? '' : 'g2';
  const encRow = document.getElementById('psEncCacheRow');
  if (encRow) encRow.className = isRemake ? 'g2' : 'g3';
  toggleEl('psRef2vaDescWrap', isEdit);
  toggleEl('psSwapFlagsRow', isEdit);
  toggleEl('psResetPromptBtn', isEdit);
  toggleEl('bSwapWatchPromptBtn', isEdit);
  toggleEl('psWatchPromptBtn', isEdit);
  toggleEl('bSwapDetectCutsBtn', isEdit);
  toggleEl('pSwapDetectCutsBtn', isEdit);

  const bT2 = document.getElementById('bSwapStep2Title');
  if (bT2) bT2.textContent = isEdit ? '描述视频修改与关键帧锚定' : (isRemake ? '描述新角色（可选关键帧锚定）' : '告诉 AI 怎么换');
  const pT2 = document.getElementById('psStep2Title');
  if (pT2) pT2.textContent = isEdit ? '编辑参考帧、原视频与编辑指令' : '角色图、原视频与定向指令';
  const pPL = document.getElementById('psPromptLabel');
  if (pPL) pPL.textContent = isEdit ? '视频编辑指令（必填，直接送入 Viggle Edit）' : '最终换人提示词（可自定义微调）';

  if (task === 'swap') {
    const lbl = getSwapCtaLabel();
    const bCta = document.getElementById('bCta');
    const pCta = document.getElementById('pCta');
    if (bCta) bCta.textContent = lbl;
    if (pCta) pCta.textContent = lbl;
  }

  if (!opts.preserveMp && prevEng !== nextEng) {
    if (isRemake && state.swap.mp === '0.98') {
      state.swap.mp = '0.57';
      const bMp = document.getElementById('bSwapMp');
      const pMp = document.getElementById('pSwapMp');
      if (bMp) bMp.value = '0.57';
      if (pMp) pMp.value = '0.57';
    } else if (!isRemake && (state.swap.mp === '0.38' || state.swap.mp === '0.57')) {
      state.swap.mp = '0.98';
      const bMp = document.getElementById('bSwapMp');
      const pMp = document.getElementById('pSwapMp');
      if (bMp) bMp.value = '0.98';
      if (pMp) pMp.value = '0.98';
    }
  }

  if (!expertOverride && !opts.preserveCkpt) {
    const ckEl = document.getElementById('psCkpt');
    const ckVal = (ckEl?.value || 'auto').toLowerCase();
    if (ckEl && ckVal !== 'auto') {
      const ckIsRemake = ckVal.includes('viggle') || ckVal.includes('remake');
      const ckIsEdit = ckIsRemake && ckVal.includes('edit');
      if ((isRemake && !ckIsRemake) || (!isRemake && ckIsRemake) || (nextEng === 'viggle_edit' && !ckIsEdit) || (nextEng === 'viggle_swap' && ckIsEdit)) {
        ckEl.value = 'auto';
      }
    }
  }

  const aspShow = state.swap.aspect === 'auto' ? (state.swap.vidMeta?.suggested_aspect || '9:16') : state.swap.aspect;
  const px = getActiveCanvasSize('swap');
  const bPx = document.getElementById('bSwapPxLbl');
  const pPx = document.getElementById('pSwapSizePill');
  if (bPx) bPx.textContent = px;
  if (pPx) pPx.textContent = `${state.swap.aspect === 'auto' ? '自动(' + aspShow + ')' : (state.swap.aspect === 'custom' ? '自定义' : aspShow)} · ${px}`;
  _refreshCustomSizeUi('swap');

  renderSwapDrops();
  renderSwapExtraList();
  updateSwapPinsHint();
  updateSwapCustomPreview();
  refreshCompatibilitySelects();
  _refreshChainedUpscaleUi('swap');
  if (!opts.silent) schedulePreview(true);
}

export function updateSwapPinsHint() {
  const clipDur = state.swap.durMode === 'preview_5s' ? 5.0 : (state.swap.vidMeta?.duration || 15.0);
  const estF = Math.max(1, Math.round(clipDur * 24));
  const refCnt = Math.max(1, (state.swap.rolePath ? 1 : 0) + state.swap.extraRefs.length);
  const msg = `当前片段约 ${estF} 帧 (0..${estF - 1}) · 参考图 ${refCnt} 张（可填帧号或 none,0，留空=不锚定）`;
  ['bSwapPinsHint', 'psPinsHint'].forEach(id => {
    const el = document.getElementById(id);
    if (el) el.textContent = msg;
  });
}

/* ================= SHARED FIELD SYNC (BEGINNER <-> PRO) ================= */
export function syncSwapField(field, val) {
  if (field === 'target') { state.swap.target = val; document.getElementById('bSwapTarget').value = val; document.getElementById('pSwapTarget').value = val; }
  if (field === 'role') { state.swap.roleDesc = val; document.getElementById('bSwapRoleDesc').value = val; document.getElementById('pSwapRoleDesc').value = val; }
  if (field === 'turn') { state.swap.isTurnaround = !!val; document.getElementById('bSwapTurn').checked = !!val; document.getElementById('pSwapTurn').checked = !!val; }
  if (field === 'aspect') { state.swap.aspect = val; document.getElementById('bSwapAspect').value = val; document.getElementById('pSwapAspect').value = val; }
  if (field === 'mp') { state.swap.mp = val; document.getElementById('bSwapMp').value = val; document.getElementById('pSwapMp').value = val; }
  if (field === 'dur') {
    state.swap.durMode = val;
    document.getElementById('bSwapDur').value = val;
    document.getElementById('pSwapDur').value = val;
    document.getElementById('bSwapStartWrap').classList.toggle('hidden', val !== 'preview_5s');
  }
  if (field === 'start') { state.swap.startSec = numOr(val, 0); document.getElementById('bSwapStart').value = val; document.getElementById('pSwapStart').value = val; }
  if (field === 'pins') {
    state.swap.pins = String(val || '');
    const bP = document.getElementById('bSwapPins');
    const pP = document.getElementById('psPins');
    if (bP && bP.value !== state.swap.pins) bP.value = state.swap.pins;
    if (pP && pP.value !== state.swap.pins) pP.value = state.swap.pins;
  }
  if (field === 'keyframeUntil') {
    state.swap.keyframeUntil = Math.max(0, Math.min(1, numOr(val, 0.9)));
    const pKu = document.getElementById('psKeyframeUntil');
    if (pKu && document.activeElement !== pKu) pKu.value = state.swap.keyframeUntil;
  }
  if (field === 'customPrompt') {
    state.swap.customPrompt = String(val || '');
    const bE = document.getElementById('bSwapEditPrompt');
    const pE = document.getElementById('pSwapCustomPrompt');
    if (bE && bE.value !== state.swap.customPrompt) bE.value = state.swap.customPrompt;
    if (pE && pE.value !== state.swap.customPrompt) pE.value = state.swap.customPrompt;
  }
  if (field === 'lora') {
    state.swap.lora = val;
    document.getElementById('bSwapLora').value = val;
    document.getElementById('psLora').value = val;
    document.getElementById('bSwapLoraStr').classList.toggle('hidden', val === 'none');
  }
  if (field === 'loraStr') { state.swap.loraStr = numOr(val, 1.0); document.getElementById('bSwapLoraStr').value = val; document.getElementById('psLoraStr').value = val; }
  if (field === 'blur') {
    const bm = ['none', 'head_only', 'full_body'].includes(val) ? val : 'none';
    state.swap.blurMode = bm;
    const bB = document.getElementById('bSwapBlur');
    const pB = document.getElementById('psBlur');
    if (bB && bB.value !== bm) bB.value = bm;
    if (pB && pB.value !== bm) pB.value = bm;
  }

  const aspShow = state.swap.aspect === 'auto' ? (state.swap.vidMeta?.suggested_aspect || '9:16') : state.swap.aspect;
  const px = getActiveCanvasSize('swap');
  document.getElementById('bSwapPxLbl').textContent = px;
  document.getElementById('pSwapSizePill').textContent = `${state.swap.aspect === 'auto' ? '自动(' + aspShow + ')' : (state.swap.aspect === 'custom' ? '自定义' : aspShow)} · ${px}`;
  _refreshCustomSizeUi('swap');
  updateSwapPinsHint();
  updateSwapCustomPreview();
  _refreshChainedUpscaleUi('swap');
  refreshOom();
  updateCli();
}

export function setSwapCharType(ct) {
  state.swap.charType = ct;
  document.querySelectorAll('#bSwapCharSeg .seg-item').forEach(b => b.classList.toggle('active', b.dataset.val === ct));
  document.getElementById('pSwapCharType').value = ct;
  updateSwapCustomPreview();
  updateCli();
}

export function updateSwapCustomPreview() {
  // Only show hint placeholder when user has not hand-edited customPrompt
  if (state.swap.customPrompt) return;
  const el = document.getElementById('pSwapCustomPrompt');
  if (!el) return;
  if (state.swap.engine === 'viggle_edit') {
    el.placeholder = '输入视频编辑指令（如：移除山坡上的风力发电机，保持光照与镜头运动不变）...';
  } else {
    el.placeholder = `自动拼装（${document.getElementById('pSwapStyle')?.value === 'h3_6section' ? 'H3六段式' : 'Tela简洁单句'}）：${state.swap.roleDesc || '等待角色描述'}`;
  }
}
export function resetSwapCustomPrompt() {
  state.swap.customPrompt = '';
  const bE = document.getElementById('bSwapEditPrompt');
  const pE = document.getElementById('pSwapCustomPrompt');
  if (bE) bE.value = '';
  if (pE) pE.value = '';
  updateSwapCustomPreview();
  toast('已恢复自动指令拼接');
}

export function setImgSubmode(sub) {
  state.image.submode = sub === 'inpaint' ? 'inpaint' : 'standard';
  document.querySelectorAll('#bImgSubSeg .seg-item, #pImgSubSeg .seg-item').forEach(b => b.classList.toggle('active', b.dataset.val === state.image.submode));
  document.getElementById('bi-inp-box')?.classList.toggle('hidden', state.image.submode !== 'inpaint');
  document.getElementById('pi-inp-box')?.classList.toggle('hidden', state.image.submode !== 'inpaint');
  if (state.image.submode === 'inpaint' && state.image.lora === 'none') state.image.lora = 'auto';
  else if (state.image.submode === 'standard' && state.image.lora === 'auto') state.image.lora = 'none';
  updateImgEngineBadge();
  refreshCompatibilitySelects();
  schedulePreview();
}

export function updateVidRefmodVisibility() {
  const hideRm = state.video.submode === 'shots' && state.video.shotsMode !== 'refmod';
  document.getElementById('bVidRefmodWrap')?.classList.toggle('hidden', hideRm);
  document.getElementById('pVidRefmodWrap')?.classList.toggle('hidden', hideRm);
}

export function syncShotsFollowFirst(checked) {
  state.video.shotsFollowFirst = !!checked;
  ['bShotsFollowFirst', 'pShotsFollowFirst'].forEach(id => {
    const el = document.getElementById(id);
    if (el) el.checked = !!checked;
  });
  schedulePreview();
}

export function syncShotsSplitExport(checked) {
  state.video.shotsSplitExport = !!checked;
  ['bShotsSplitExport', 'pShotsSplitExport'].forEach(id => {
    const el = document.getElementById(id);
    if (el) el.checked = !!checked;
  });
}

export function _findSameFamilyLoraForRole(curLora, targetRole) {
  if (!curLora || curLora === 'auto' || curLora === 'none') return null;
  const fam = inferLoraFamilyJs(curLora);
  if (!['pika', 'pika_8step', 'anyflow2', 'lightx2v'].includes(fam)) return null;
  const loras = appStatus?.models?.available_loras || [];
  const exact = loras.find(l => (l.role === targetRole || l.role === 'any') && inferLoraFamilyJs(l.filename) === fam);
  if (exact) return exact.filename;
  if (fam === 'pika') {
    const anyPika = loras.find(l => (l.role === targetRole || l.role === 'any') && String(l.filename || '').toLowerCase().includes('pika'));
    return anyPika ? anyPika.filename : 'auto';
  }
  return 'auto';
}

export function setShotsMode(m, opts = {}) {
  const sm = m === 'refmod' ? 'refmod' : 'frames';
  state.video.shotsMode = sm;
  document.querySelectorAll('#bShotsModeSeg .seg-item, #pShotsModeSeg .seg-item').forEach(b => {
    b.classList.toggle('active', b.dataset.val === sm);
  });
  document.getElementById('bShotsTopFrames')?.classList.toggle('hidden', sm !== 'frames');
  document.getElementById('pShotsTopFrames')?.classList.toggle('hidden', sm !== 'frames');
  const tipText = sm === 'refmod'
    ? '每镜可一次选多张图打包为 RefMod 并自动挂入该镜（不受首尾帧数量限制）。'
    : '每镜用文字描述切镜，可单独指定该镜首/尾帧或勾选承接上一镜。';
  ['bShotsModeTip', 'pShotsModeTip'].forEach(id => {
    const el = document.getElementById(id);
    if (el) el.textContent = tipText;
  });
  updateVidRefmodVisibility();
  if (!expertOverride) {
    const prevLora = state.video.lora;
    const role = inferVideoTargetRoleJs();
    const mapped = (prevLora && prevLora !== 'auto' && prevLora !== 'none' && ((role === 'fl2va' && prevLora.toLowerCase().includes('ref2v')) || (role === 'ref2va' && prevLora.toLowerCase().includes('fl2v'))))
      ? (_findSameFamilyLoraForRole(prevLora, role) || 'auto')
      : null;
    refreshCompatibilitySelects();
    if (mapped) syncVidField('lora', mapped, { silent: true });
  } else {
    refreshCompatibilitySelects();
  }
  renderShotCards();
  updateStepSummaries();
  if (!opts.silent) schedulePreview();
}

export function setVidSubmode(sub) {
  state.video.submode = sub;
  document.querySelectorAll('#bVidSubSeg .seg-item, #pVidSubSeg .seg-item').forEach(b => b.classList.toggle('active', b.dataset.val === sub));
  const subHints = {
    standard: '适用：纯文生视频，或单张参考图延展生成（I2VA）。',
    multiref: '适用：同一角色/场景做连续长片，支持 9 图 + 16 视 + 16 音配合 || 分段一次成片。',
    fl2va: '适用：已有起始首帧图或结束尾帧图，精准控制起止画面过渡（I2VA / FL2VA / L2VA）。',
    inpaint: '适用：基于原视频底板（--canvas）与遮罩做局部替换或面部精修（保留原音轨）。',
    shots: '适用：按镜头卡片拆分脚本；支持逐镜单独抽卡（单抽本镜）、接上镜尾帧或整条自动拆镜导出。',
  };
  ['bVidSubmodeHint', 'pVidSubmodeHint'].forEach(hid => {
    const hEl = document.getElementById(hid);
    if (hEl) hEl.textContent = subHints[sub] || '';
  });
  const map = { std: 'standard', multi: 'multiref', fl: 'fl2va', inp: 'inpaint', shots: 'shots' };
  Object.keys(map).forEach(k => {
    document.getElementById('bv-' + k + '-box')?.classList.toggle('hidden', map[k] !== sub);
    document.getElementById('pv-' + k + '-box')?.classList.toggle('hidden', map[k] !== sub);
  });
  document.getElementById('bVidPromptCard')?.classList.toggle('hidden', sub === 'shots');
  document.getElementById('pVidPromptWrap')?.classList.toggle('hidden', sub === 'shots');
  updateVidRefmodVisibility();
  if (sub === 'shots') setShotsMode(state.video.shotsMode || 'frames', { silent: true });
  if (!expertOverride) {
    const wantRefCkpt = sub === 'multiref' || sub === 'inpaint' || (sub === 'shots' && state.video.shotsMode === 'refmod');
    const wantFlCkpt = sub === 'fl2va' || (sub === 'shots' && state.video.shotsMode !== 'refmod');
    const ckptEl = document.getElementById('pvCkpt');
    const ckptVal = ckptEl?.value || 'auto';
    if (ckptVal !== 'auto') {
      const ckptLow = ckptVal.toLowerCase();
      const isRef = ckptLow.includes('ref2v') || ckptLow.includes('singularity');
      if ((wantFlCkpt && isRef) || (wantRefCkpt && !isRef)) {
        ckptEl.value = 'auto';
        toast(wantFlCkpt ? '已自动切回 FL2VA 底座' : '已自动切回 Ref2VA 底座');
      }
    }
    const prevLora = state.video.lora;
    const role = inferVideoTargetRoleJs();
    const lLow = String(prevLora || '').toLowerCase();
    let mappedLora = null;
    if (prevLora && prevLora !== 'auto' && prevLora !== 'none' && ((role === 'fl2va' && lLow.includes('ref2v')) || (role === 'ref2va' && lLow.includes('fl2v')))) {
      mappedLora = _findSameFamilyLoraForRole(prevLora, role) || 'auto';
    }
    refreshCompatibilitySelects();
    if (mappedLora) {
      syncVidField('lora', mappedLora, { silent: true });
      schedulePreview(true);
      return;
    }
  } else {
    refreshCompatibilitySelects();
  }
  schedulePreview(true);
}

export function alignSamplingForLora(val, silent = false) {
  if (expertOverride) return;
  const fam = inferLoraFamilyJs(val);
  const dwdEl = document.getElementById('pvDwd');
  if (dwdEl && fam !== 'none') dwdEl.value = '';
  const clearSparkOverrides = () => {
    document.getElementById('pvTau').value = '';
    document.getElementById('pvWarm').value = '';
    document.getElementById('pvMinRows').value = '';
  };
  if (fam === 'pika') {
    document.getElementById('pvSampler').value = 'lcm';
    document.getElementById('pvSteps').value = 0;
    document.getElementById('pvKnots').value = PIKA_6STEP_KNOTS;
    document.getElementById('pvShift').value = '';
    document.getElementById('pvCfg').value = 1.0;
    document.getElementById('pvStepCache').value = 'off';
    document.getElementById('pvSpark').value = 'on';
    clearSparkOverrides();
    activeRecipeId = 'builtin_pika6';
    state.video.proCustomized = false;
    if (!silent) toast('已联动对齐 Pika 6步 (LCM + 6步曲线 + 清空旧 warmup)');
  } else if (fam === 'pika_8step') {
    document.getElementById('pvSampler').value = 'euler';
    document.getElementById('pvSteps').value = 8;
    document.getElementById('pvKnots').value = '';
    document.getElementById('pvShift').value = '';
    document.getElementById('pvCfg').value = 1.0;
    document.getElementById('pvStepCache').value = 'off';
    document.getElementById('pvSpark').value = 'on';
    clearSparkOverrides();
    activeRecipeId = '';
    state.video.proCustomized = false;
  } else if (fam === 'lightx2v') {
    document.getElementById('pvSampler').value = 'euler';
    document.getElementById('pvSteps').value = 8;
    document.getElementById('pvKnots').value = '';
    document.getElementById('pvShift').value = '6/3';
    document.getElementById('pvCfg').value = 1.0;
    document.getElementById('pvStepCache').value = 'off';
    document.getElementById('pvSpark').value = 'on';
    clearSparkOverrides();
    activeRecipeId = 'builtin_lightx2v8';
    state.video.proCustomized = false;
    if (!silent) toast('已联动对齐 LightX2V 8步 (Euler + Shift 6/3 + 清空旧 Sigmas)');
  } else if (fam === 'anyflow2') {
    document.getElementById('pvSampler').value = 'euler';
    document.getElementById('pvSteps').value = 4;
    document.getElementById('pvKnots').value = '';
    document.getElementById('pvShift').value = '12/3';
    document.getElementById('pvCfg').value = 1.0;
    document.getElementById('pvStepCache').value = 'off';
    document.getElementById('pvSpark').value = 'on';
    clearSparkOverrides();
    activeRecipeId = 'builtin_anyflow2';
    state.video.proCustomized = false;
    if (!silent) toast('已联动对齐 AnyFlow 2.0 4步 (Euler + Shift 12/3 + CFG 1.0)');
  } else if (fam === 'auto') {
    document.getElementById('pvSampler').value = 'auto';
    document.getElementById('pvSteps').value = 0;
    document.getElementById('pvKnots').value = '';
    document.getElementById('pvShift').value = '';
    document.getElementById('pvCfg').value = 1.0;
    document.getElementById('pvStepCache').value = 'off';
    document.getElementById('pvSpark').value = 'auto';
    clearSparkOverrides();
    activeRecipeId = '';
    state.video.proCustomized = false;
  } else if (fam === 'none') {
    const curSamp = document.getElementById('pvSampler').value;
    const curKnots = document.getElementById('pvKnots').value.trim();
    const knotCnt = curKnots ? curKnots.split(/[\s,，]+/).filter(Boolean).length - 1 : 0;
    const hasDwd = !!(dwdEl && dwdEl.value);
    if (!hasDwd && (curSamp === 'lcm' || curSamp === 'piflow' || (knotCnt > 0 && knotCnt <= 8))) {
      document.getElementById('pvSampler').value = 'euler';
      document.getElementById('pvKnots').value = '';
      document.getElementById('pvSteps').value = 25;
      document.getElementById('pvShift').value = '';
      document.getElementById('pvStepCache').value = 'tea';
      clearSparkOverrides();
      activeRecipeId = 'builtin_native25_tea';
      state.video.proCustomized = false;
      if (!silent) toast('已关闭 LoRA，自动切回原生 25步 Euler + TeaCache');
    }
  }
  document.getElementById('pvNegWrap').classList.toggle('hidden', Number(document.getElementById('pvCfg').value || 1) <= 1);
  drawSig();
  renderRecipePills();
  syncBeginnerRecipeSelect();
  updateBeginnerSyncBanner();
}

export function onVideoCkptChange() {
  refreshCompatibilitySelects();
  const ckpt = document.getElementById('pvCkpt')?.value || 'auto';
  const low = ckpt.toLowerCase();
  if (!expertOverride) {
    const dwdEl = document.getElementById('pvDwd');
    if (dwdEl && dwdEl.value && ckpt !== 'auto' && (low.includes('nvfp4') || low.includes('int4') || low.includes('ref2v') || low.includes('singularity'))) {
      dwdEl.value = '';
      toast('所选底座不支持 pi-H3 DWD，已自动关闭 DWD');
    }
    const role = inferVideoTargetRoleJs();
    const lLow = String(state.video.lora || '').toLowerCase();
    if ((role === 'fl2va' && lLow.includes('ref2v')) || (role === 'ref2va' && lLow.includes('fl2v'))) {
      syncVidField('lora', 'auto');
      return;
    }
  }
  state.video.proCustomized = true;
  updateBeginnerSyncBanner();
  schedulePreview();
}

export function onSwapCkptChange() {
  const ckpt = (document.getElementById('psCkpt')?.value || 'auto').toLowerCase();
  if (!expertOverride && ckpt !== 'auto') {
    if (ckpt.includes('viggle') || ckpt.includes('remake')) {
      const wantEng = ckpt.includes('edit') ? 'viggle_edit' : 'viggle_swap';
      if (state.swap.engine !== wantEng) {
        setSwapEngine(wantEng, { preserveCkpt: true });
        return;
      }
    } else if (state.swap.engine !== 'ref2va') {
      setSwapEngine('ref2va', { preserveCkpt: true });
      return;
    }
  }
  refreshCompatibilitySelects();
  schedulePreview();
}

export function onVideoDwdChange() {
  const dwdVal = document.getElementById('pvDwd')?.value || '';
  if (dwdVal && !expertOverride) {
    const dits = appStatus?.models?.available_dit || [];
    const fl2vaInt8 = dits.find(d => d.role === 'fl2va' && d.precision === 'int8');
    if (fl2vaInt8) document.getElementById('pvCkpt').value = fl2vaInt8.filename;
    syncVidField('lora', 'none', { skipAlign: true });
    document.getElementById('pvLora2').value = '';
    document.getElementById('pvDitQuant').value = 'auto';
    document.getElementById('pvSampler').value = 'piflow';
    document.getElementById('pvSteps').value = 4;
    document.getElementById('pvKnots').value = '';
    document.getElementById('pvShift').value = '';
    document.getElementById('pvCfg').value = 1.0;
    document.getElementById('pvNegWrap').classList.add('hidden');
    document.getElementById('pvStepCache').value = 'off';
    document.getElementById('pvSpark').value = 'on';
    document.getElementById('pvTau').value = '';
    document.getElementById('pvWarm').value = '';
    document.getElementById('pvMinRows').value = '';
    document.getElementById('pvWinMode').value = 'off';
    document.getElementById('pvWinManualRow').classList.add('hidden');
    activeRecipeId = 'builtin_pih3_dwd';
    state.video.proCustomized = false;
    refreshCompatibilitySelects();
    renderRecipePills();
    syncBeginnerRecipeSelect();
    updateBeginnerSyncBanner();
    drawSig();
    toast('已联动切换至 pi-H3 4步 DWD (FL2VA INT8 + piflow 4步 + 单次直出)');
  } else if (!dwdVal && activeRecipeId === 'builtin_pih3_dwd') {
    activeRecipeId = '';
    if (!expertOverride) {
      document.getElementById('pvSampler').value = 'auto';
      document.getElementById('pvSteps').value = 0;
      document.getElementById('pvWinMode').value = 'auto';
    }
    renderRecipePills();
    syncBeginnerRecipeSelect();
    updateBeginnerSyncBanner();
  }
  schedulePreview();
}

export function markProCustom() {
  if (task === 'video') {
    activeRecipeId = '';
    state.video.proCustomized = true;
    renderRecipePills();
    syncBeginnerRecipeSelect();
    updateBeginnerSyncBanner();
  }
}

export function computeSchedulerKnots(preset, steps, shiftStr = '') {
  const name = String(preset || '').trim().toLowerCase();
  if (!['linear', 'simple', 'sgm_uniform', 'karras', 'beta'].includes(name)) return '';
  const n = Math.max(2, Math.min(60, Math.round(Number(steps) > 0 ? Number(steps) : 20)));
  const mShift = String(shiftStr || '').match(/([0-9]+(?:\.[0-9]+)?)/);
  let s = mShift ? parseFloat(mShift[1]) : 3.0;
  if (!Number.isFinite(s) || s <= 0) s = 3.0;
  s = Math.max(0.5, Math.min(20.0, s));

  const vals = [];
  const rho = 7.0, smin = 0.02, smax = 1.0;
  const minInv = Math.pow(smin, 1.0 / rho), maxInv = Math.pow(smax, 1.0 / rho);
  for (let i = 0; i <= n; i++) {
    if (i === 0) { vals.push(1); continue; }
    if (i === n) { vals.push(0); continue; }
    const t = 1.0 - (i / n);
    const r = i / n;
    let raw;
    if (name === 'linear') raw = t;
    else if (name === 'simple') raw = (s * t) / (1.0 + (s - 1.0) * t);
    else if (name === 'sgm_uniform') { const u = Math.pow(t, 0.75); raw = (s * u) / (1.0 + (s - 1.0) * u); }
    else if (name === 'karras') { const ks = Math.pow(maxInv + r * (minInv - maxInv), rho); raw = (ks - smin) / (smax - smin); }
    else raw = 0.25 * t + 0.75 * (0.5 * (1.0 - Math.cos(Math.PI * t)));
    let v = Math.round(Math.max(0.0001, Math.min(0.9999, raw)) * 10000) / 10000;
    if (vals.length && v >= vals[vals.length - 1]) v = Math.round(Math.max(0.0001, vals[vals.length - 1] - 0.0001) * 10000) / 10000;
    vals.push(v);
  }
  return vals.map(v => String(Number(v.toFixed(4)))).join(',');
}

export function onSchedulerPresetChange() {
  const sel = document.getElementById('pvScheduler');
  const kEl = document.getElementById('pvKnots');
  const stEl = document.getElementById('pvSteps');
  if (!sel || !kEl) return;
  const preset = sel.value;
  if (preset === 'custom') {
    try { kEl.focus(); } catch {}
    return;
  }
  if (!preset) {
    kEl.value = '';
    drawSig();
    markProCustom();
    enforceManualFoolproofing();
    schedulePreview();
    return;
  }
  const stepsVal = Number(stEl?.value || 0);
  const effSteps = stepsVal > 0 ? stepsVal : 20;
  if (stepsVal <= 0 && stEl) stEl.value = effSteps;
  const knotsCsv = computeSchedulerKnots(preset, effSteps, document.getElementById('pvShift')?.value || '');
  kEl.value = knotsCsv;
  drawSig();
  markProCustom();
  enforceManualFoolproofing();
  schedulePreview();
}

export function onShiftInput() {
  const preset = document.getElementById('pvScheduler')?.value || '';
  if (['linear', 'simple', 'sgm_uniform', 'karras', 'beta'].includes(preset)) {
    const effSteps = Number(document.getElementById('pvSteps')?.value || 0) || 20;
    const kEl = document.getElementById('pvKnots');
    if (kEl) {
      kEl.value = computeSchedulerKnots(preset, effSteps, document.getElementById('pvShift')?.value || '');
      drawSig();
    }
  }
  markProCustom();
  schedulePreview();
}

export function onStepsInput() {
  const s = Number(document.getElementById('pvSteps')?.value || 0);
  const schedSel = document.getElementById('pvScheduler');
  const preset = schedSel?.value || '';
  if (['linear', 'simple', 'sgm_uniform', 'karras', 'beta'].includes(preset)) {
    const effSteps = s > 0 ? s : 20;
    const kEl = document.getElementById('pvKnots');
    if (kEl) {
      kEl.value = computeSchedulerKnots(preset, effSteps, document.getElementById('pvShift')?.value || '');
      drawSig();
    }
  } else if (s > 0 && !expertOverride && document.getElementById('pvKnots')?.value.trim()) {
    document.getElementById('pvKnots').value = '';
    if (schedSel) schedSel.value = '';
    drawSig();
  }
  markProCustom();
  schedulePreview();
}

export function onKnotsInput() {
  const raw = document.getElementById('pvKnots')?.value.trim() || '';
  const schedSel = document.getElementById('pvScheduler');
  if (schedSel) schedSel.value = raw ? 'custom' : '';
  if (raw) {
    document.getElementById('pvSteps').value = 0;
    if (!expertOverride) {
      const fam = inferLoraFamilyJs(state.video.lora);
      const hasDwd = !!(document.getElementById('pvDwd')?.value);
      if (hasDwd) {
        toast('⚠ pi-H3 4步 DWD 模式不能填手动 Sigmas，请留空走 4 步 piflow');
      } else if (fam === 'lightx2v') {
        toast('⚠ LightX2V 8步 LoRA 填手动 Sigmas 会覆盖 Shift 6/3，建议留空');
      }
    }
  }
  drawSig();
  markProCustom();
  enforceManualFoolproofing();
  schedulePreview();
}

export function onCfgInput() {
  const el = document.getElementById('pvCfg');
  if (!el) return;
  let val = Number(el.value || 1.0);
  if (val > 1.0 && !expertOverride) {
    const fam = inferLoraFamilyJs(state.video.lora);
    const hasDwd = !!(document.getElementById('pvDwd')?.value);
    const wm = document.getElementById('pvWinMode')?.value || 'auto';
    if (hasDwd || fam === 'pika' || fam === 'pika_8step' || fam === 'lightx2v' || fam === 'anyflow2') {
      el.value = '1.0';
      val = 1.0;
      toast('⛔ 防呆拦截：蒸馏 LoRA / pi-H3 DWD / AnyFlow2 仅支持 CFG=1.0');
    } else if (wm === 'manual') {
      el.value = '1.0';
      val = 1.0;
      toast('⛔ 防呆拦截：手动分窗与 CFG > 1.0 引擎级互斥，请先关闭分窗再调高 CFG');
    }
  }
  document.getElementById('pvNegWrap').classList.toggle('hidden', val <= 1);
  markProCustom();
  enforceManualFoolproofing();
  schedulePreview();
}

export function onSamplerChange() {
  markProCustom();
  enforceManualFoolproofing();
  schedulePreview();
}

export function onStepCacheChange() {
  const sc = document.getElementById('pvStepCache')?.value || 'off';
  if (sc !== 'off' && !expertOverride) {
    const fam = inferLoraFamilyJs(state.video.lora);
    const hasDwd = !!(document.getElementById('pvDwd')?.value);
    if (hasDwd || fam === 'pika' || fam === 'pika_8step' || fam === 'lightx2v' || fam === 'anyflow2') {
      document.getElementById('pvStepCache').value = 'off';
      toast('⛔ 防呆拦截：4~8 步蒸馏加速流禁用 TeaCache 跳步，避免残影掉细节');
    }
  }
  markProCustom();
  enforceManualFoolproofing();
  schedulePreview();
}


export function enforceManualFoolproofing() {
  const fam = inferLoraFamilyJs(state.video.lora);
  const hasDwd = !!(document.getElementById('pvDwd')?.value);
  const cfgVal = Number(document.getElementById('pvCfg')?.value || 1.0);
  const winMode = document.getElementById('pvWinMode')?.value || 'auto';
  const knotsRaw = (document.getElementById('pvKnots')?.value || '').trim();

  // 1. pvSampler: disable illegal samplers when !expertOverride (respecting tela v0.5.3/v0.5.5 gates)
  const sampSel = document.getElementById('pvSampler');
  const caps = appStatus?.env?.doctor?.tela_caps || {};
  const nativeAllowed = ['euler', 'euler_ancestral', 'res_2s', 'res_multistep', 'dpmpp_2m', 'dpmpp_2m_sde', 'er_sde', 'dpmpp_3m_sde'];
  const multistepList = ['res_multistep', 'dpmpp_2m', 'dpmpp_2m_sde', 'er_sde', 'dpmpp_3m_sde'];
  if (sampSel) {
    let sampHint = '';
    for (const opt of sampSel.options) {
      const v = opt.value;
      const verBlocked = (v === 'res_multistep' && caps.res_multistep === false) ||
        (v === 'res_2s' && caps.res_2s === false) ||
        (['euler_ancestral', 'dpmpp_2m', 'dpmpp_2m_sde', 'er_sde', 'dpmpp_3m_sde'].includes(v) && caps.multistep_samplers === false);
      let dis = verBlocked;
      if (!dis && !expertOverride && v !== 'auto') {
        if (hasDwd && v !== 'piflow') dis = true;
        else if (!hasDwd && fam === 'pika' && v !== 'lcm') dis = true;
        else if (!hasDwd && (fam === 'lightx2v' || fam === 'pika_8step' || fam === 'anyflow2') && v !== 'euler') dis = true;
        else if (!hasDwd && fam === 'none' && !nativeAllowed.includes(v)) dis = true;
      }
      opt.disabled = dis;
    }
    const curSamp = sampSel.value;
    if (hasDwd) sampHint = 'DWD 锁定 piflow';
    else if (fam === 'pika') sampHint = 'Pika 6步仅配 lcm';
    else if (fam === 'lightx2v') sampHint = 'LightX2V 仅配 euler';
    else if (fam === 'anyflow2') sampHint = 'AnyFlow2 推荐 euler';
    else if (winMode === 'manual' && multistepList.includes(curSamp)) sampHint = '多步求解器分窗需配 --window-blend pin';
    else if (fam === 'none') sampHint = '原生支持 euler / dpmpp / er_sde 等';
    setFieldHint('pvSamplerHint', !expertOverride ? sampHint : '');
  }

  // 2. pvStepCache: disable TeaCache on <=8-step distilled pipelines when !expertOverride
  const scSel = document.getElementById('pvStepCache');
  const isShortDistill = hasDwd || fam === 'pika' || fam === 'pika_8step' || fam === 'lightx2v' || fam === 'anyflow2';
  if (scSel) {
    for (const opt of scSel.options) {
      opt.disabled = !expertOverride && isShortDistill && opt.value !== 'off';
    }
    if (!expertOverride && scSel.selectedOptions[0]?.disabled) scSel.value = 'off';
  }

  // 3. pvWinMode: disable manual windowing when DWD or CFG > 1.0
  const wmSel = document.getElementById('pvWinMode');
  if (wmSel) {
    for (const opt of wmSel.options) {
      opt.disabled = !expertOverride && opt.value === 'manual' && (hasDwd || cfgVal > 1.0);
    }
  }

  // 4. pvCfg inline hint
  if (hasDwd) setFieldHint('pvCfgHint', 'DWD 仅支持 CFG=1.0', 'warn');
  else if (fam === 'pika' || fam === 'lightx2v' || fam === 'pika_8step' || fam === 'anyflow2') setFieldHint('pvCfgHint', '蒸馏 LoRA 锁定 1.0', '');
  else if (winMode === 'manual') setFieldHint('pvCfgHint', '分窗与 CFG>1 互斥', 'warn');
  else setFieldHint('pvCfgHint', '');

  // 5. pvKnots inline hint
  if (hasDwd && knotsRaw) setFieldHint('pvKnotsHint', '⚠ pi-H3 DWD 应留空 Sigmas 走 4 步 piflow', 'err');
  else if (fam === 'lightx2v' && knotsRaw) setFieldHint('pvKnotsHint', '⚠ LightX2V 8步填手动 Sigmas 会吞掉 Shift 6/3', 'err');
  else if (knotsRaw) setFieldHint('pvKnotsHint', '优先级：已填 Sigmas 优先于「步数」框', '');
  else setFieldHint('pvKnotsHint', '');

  // 6. Spark / Warmup high-load hint
  const mpNum = parseFloat(state.video.mp) || 0.98;
  const mpSec = mpNum * (state.video.seconds || 5);
  const spVal = document.getElementById('pvSpark')?.value || 'auto';
  const warmVal = Number(document.getElementById('pvWarm')?.value || 0);
  if (mpSec >= 6.0 && (spVal === 'off' || warmVal >= 0.1)) {
    setFieldHint('pvSparkHint', `⚠ 当前 ${state.video.mp}MP × ${state.video.seconds}s 属于高负载，关闭 Spark 或 warmup=${warmVal} 会让前几步走 Dense 注意力大幅抬高显存与耗时。`, 'warn');
  } else {
    setFieldHint('pvSparkHint', '');
  }

  // 7. Swap psRefTokens vs psWinMode & codec_gazer foolproofing
  const psWm = document.getElementById('psWinMode')?.value || 'auto';
  const psRt = document.getElementById('psRefTokens');
  const noCodecGazer = appStatus?.env?.doctor?.codec_gazer === false;
  if (psRt) {
    for (const opt of psRt.options) {
      let dis = !expertOverride && psWm === 'manual' && opt.value !== 'full';
      if (!expertOverride && noCodecGazer && opt.value === 'codec') dis = true;
      opt.disabled = dis;
    }
    if (!expertOverride && psRt.selectedOptions[0]?.disabled) psRt.value = 'full';
    if (psWm === 'manual') {
      setFieldHint('psRefTokHint', '手动分窗下仅支持 full（引擎互斥）', 'warn');
    } else if (noCodecGazer) {
      setFieldHint('psRefTokHint', 'Windows 版未内置 CodecOPSD 分析器，请用右侧 DnA 参考缓存', '');
    } else if (lastPreviewPlan?.effective?.use_window && task === 'swap' && psRt.value !== 'full') {
      setFieldHint('psRefTokHint', '当前长片已自动滑窗，执行时自动回退 full', 'warn');
    } else {
      setFieldHint('psRefTokHint', '');
    }
  }
}

export function applyFieldHighlights(conflicts) {
  const allIds = [
    'pvCkpt','pvDitQuant','pvAttnQuant','pvLora','pvLoraMode','pvDwd','pvVaeDec','pvRefCache',
    'pvSampler','pvSteps','pvKnots','pvShift','pvCfg','pvStepCache','pvSpark','pvSparkReblockReuse','pvWarm','pvWinMode','pvExtra','pVidPrompt','pVidMp',
    'pvControlnet','pvCtrlMediaBtn','pvLuSeg','pvLatentUpscaler','pvLuMode','pvLuS1','pvLuS2','pvLuSize','pvLuDenoise','pvDialFold','bVidLatentUpscaler',
    'psCkpt','psDitQuant','psAttnQuant','psLora','psRefTokens','psRefCache','psVaeDec','psPins','bSwapPins','psKeyframeUntil','psWinMode','psSparkReblockReuse','psExtra','pSwapMp',
    'psControlnet','psCtrlMediaBtn','psLuSeg','psLatentUpscaler','psLuMode','psLuS1','psLuS2','psLuSize','psLuDenoise','psDialFold','bSwapLatentUpscaler',
    'piCkpt','piLora','piExtra','piDialFold'
  ];
  allIds.forEach(id => {
    const el = document.getElementById(id);
    if (el) { el.classList.remove('field-err', 'field-warn'); }
  });
  const mapIds = (c) => {
    const id = c.id || '';
    const t = [];
    if (id.includes('nvfp4') || id.includes('w4a4') || id.includes('quant_mismatch')) t.push('pvCkpt','pvDitQuant','psCkpt','psDitQuant');
    if (id.includes('attn_fp4') || id.includes('attn_fp8')) t.push('pvAttnQuant','psAttnQuant');
    if (id.includes('vae_dec')) t.push('pvVaeDec','psVaeDec');
    if (id.includes('ref_cache')) t.push('pvRefCache','psRefCache');
    if (id.includes('pins')) t.push('psPins','bSwapPins','psKeyframeUntil');
    if (id.includes('remake') || id.includes('image_ckpt') || id.includes('submode') || id.includes('swap_fl2va')) t.push('pvCkpt','psCkpt');
    if (id.includes('lowbit_lora_fold')) t.push('pvLoraMode');
    if (id.includes('dwd_requires')) t.push('pvDwd','pvCkpt');
    if (id.includes('dwd_with_lora')) t.push('pvDwd','pvLora');
    if (id.includes('dwd_sampling')) t.push('pvDwd','pvSampler','pvSteps','pvKnots');
    if (id.includes('lora_ckpt_role') || id.includes('special_adapter')) t.push('pvLora','psLora');
    if (id.includes('video_lora_on_image')) t.push('piLora');
    if (id.includes('pika_sampling') || id.includes('lightx2v_sampling') || id.includes('anyflow2_sampling') || id.includes('native_too_few')) t.push('pvSampler','pvKnots','pvSteps');
    if (id.includes('native_wrong_sampler') || id.includes('sampler_requires') || id.includes('invalid_sampler')) t.push('pvSampler');
    if (id.includes('multistep_window_blend')) t.push('pvSampler','pvWinBlend','psWinBlend');
    if (id.includes('invalid_knots')) t.push('pvKnots');
    if (id.includes('cfg')) t.push('pvCfg','pvWinMode');
    if (id.includes('teacache')) t.push('pvStepCache');
    if (id.includes('window_dwd') || id.includes('dwd_ignores_prompt')) t.push('pvWinMode','pvDwd');
    if (id.includes('window_without_prompt') || id.includes('window_beat_count') || id.includes('single_pass_with_prompt')) t.push('pvWinMode','pVidPrompt');
    if (id.includes('window_reftokens') || id.includes('codecopsd')) t.push('psRefTokens','psWinMode');
    if (id.includes('small_vram')) t.push('pVidMp','pSwapMp');
    if (id.includes('dense_attn')) t.push('pvSpark','pvWarm');
    if (id.includes('spark_reblock')) t.push('pvSparkReblockReuse','psSparkReblockReuse');
    if (id === 'latent_upscaler_invalid_steps' || id === 'latent_upscaler_split_steps_mismatch') {
      t.push('pvLuS1','pvLuS2','psLuS1','psLuS2');
    } else if (id === 'latent_upscaler_invalid_size') {
      t.push('pvLuSize','psLuSize');
    } else if (id === 'latent_upscaler_split_denoise_mutex' || id === 'latent_upscaler_upscale_only_dwd_mutex') {
      t.push('pvLuMode','psLuMode');
    } else if (id.includes('latent_upscaler')) {
      t.push('pvLatentUpscaler','psLatentUpscaler','bVidLatentUpscaler','bSwapLatentUpscaler');
    }
    if (id.includes('controlnet')) t.push('pvControlnet','pvCtrlMediaBtn','psControlnet','psCtrlMediaBtn');
    if (id.includes('dial_')) t.push('pvDialFold','psDialFold','piDialFold');
    if (id.includes('forced_single_pass')) t.push('pvWinMode','psWinMode');
    if (id.includes('extra_')) t.push('pvExtra','psExtra','piExtra');
    return t;
  };
  for (const c of (conflicts || [])) {
    const cls = c.severity === 'error' ? 'field-err' : (c.severity === 'warn' ? 'field-warn' : '');
    if (!cls) continue;
    for (const fid of mapIds(c)) {
      const el = document.getElementById(fid);
      if (!el) continue;
      if (cls === 'field-err') { el.classList.remove('field-warn'); el.classList.add('field-err'); }
      else if (!el.classList.contains('field-err')) el.classList.add('field-warn');
    }
  }
}

export function snapWindowInputs(prefix) {
  const fEl = document.getElementById(prefix + 'WinF');
  const oEl = document.getElementById(prefix + 'WinO');
  if (!fEl || !oEl) return;
  const wf = Math.max(4, Math.round(((Number(fEl.value) || 141) - 5) / 17)) * 17 + 5;
  const maxJ = Math.max(1, Math.floor((wf - 5) / 17) - 1);
  const wo = Math.max(1, Math.min(maxJ, Math.round(((Number(oEl.value) || 39) - 5) / 17))) * 17 + 5;
  if (Number(fEl.value) !== wf || Number(oEl.value) !== wo) {
    fEl.value = wf;
    oEl.value = wo;
    toast(`滑窗已对齐 MiniMax-H3 17k+5 相位网格：${wf} 帧 / 重叠 ${wo} 帧`);
  }
  schedulePreview();
}

export function toggleExpertOverride(on, opts = {}) {
  expertOverride = !!on;
  const pill = document.getElementById('pvExpertPill');
  const lbl = document.getElementById('pvExpertLbl');
  const chk = document.getElementById('pvExpertOverride');
  if (chk) chk.checked = expertOverride;
  if (pill) pill.classList?.toggle('on', expertOverride);
  if (lbl) lbl.textContent = expertOverride ? '🔓 自由实验模式' : '防呆联动中';
  if (!opts.skipSave && typeof fetch === 'function') {
    callApiJson('/api/settings', {
      method: 'POST',
      body: JSON.stringify({ expert_override_default: expertOverride }),
    }).catch(() => {});
  }
  refreshCompatibilitySelects();
  enforceManualFoolproofing();
  schedulePreview(true);
}

export function onVidDurPreset(prefix, val) {
  const isCust = val === 'custom';
  document.getElementById('bVidDurPreset').value = val;
  document.getElementById('pVidDurPreset').value = val;
  document.getElementById('bVidCustomSecWrap').classList.toggle('hidden', !isCust);
  document.getElementById('pVidCustomSecRow').classList.toggle('hidden', !isCust);
  if (!isCust) {
    state.video.durCustomMode = false;
    syncVidField('seconds', parseFloat(val));
  } else {
    state.video.durCustomMode = true;
    const input = document.getElementById(prefix === 'b' ? 'bVidCustomSec' : 'pVidCustomSec');
    if (input && document.activeElement !== input) input.value = state.video.seconds;
    syncVidField('seconds', state.video.seconds, { keepCustom: true });
    if (input) { try { input.focus(); input.select(); } catch {} }
  }
}

export function syncVidField(field, val, opts = {}) {
  if (field === 'prompt') { state.video.prompt = val; document.getElementById('bVidPrompt').value = val; document.getElementById('pVidPrompt').value = val; }
  if (field === 'aspect') { state.video.aspect = val; document.getElementById('bVidAspect').value = val; document.getElementById('pVidAspect').value = val; }
  if (field === 'mp') { state.video.mp = val; document.getElementById('bVidMp').value = val; document.getElementById('pVidMp').value = val; }
  if (field === 'seconds') {
    const parsed = parseFloat(val);
    // Partial/empty typing: keep the last valid seconds instead of hiding the custom box.
    if (!Number.isNaN(parsed) && parsed > 0) {
      state.video.seconds = Math.round(Math.max(0.5, Math.min(600, parsed)) * 100) / 100;
    }
    const keepCustom = opts.keepCustom === true || (opts.keepCustom !== false && state.video.durCustomMode);
    const bIn = document.getElementById('bVidCustomSec');
    const pIn = document.getElementById('pVidCustomSec');
    if (bIn && document.activeElement !== bIn) bIn.value = state.video.seconds;
    if (pIn && document.activeElement !== pIn) pIn.value = state.video.seconds;
    const presetKey = String(state.video.seconds);
    const isPreset = ['2.5', '3', '5', '10', '15', '20', '30', '45', '60', '90', '120'].includes(presetKey);
    const bPre = document.getElementById('bVidDurPreset');
    const pPre = document.getElementById('pVidDurPreset');
    if (keepCustom) {
      // Custom mode stays sticky: equal-to-preset values must NOT snap the selects
      // back or hide the focused custom input mid-typing.
      state.video.durCustomMode = true;
      if (bPre && bPre.value !== 'custom') bPre.value = 'custom';
      if (pPre && pPre.value !== 'custom') pPre.value = 'custom';
      document.getElementById('bVidCustomSecWrap')?.classList.remove('hidden');
      document.getElementById('pVidCustomSecRow')?.classList.remove('hidden');
    } else {
      const targetPre = isPreset ? presetKey : 'custom';
      if (bPre && bPre.value !== targetPre) bPre.value = targetPre;
      if (pPre && pPre.value !== targetPre) pPre.value = targetPre;
      document.getElementById('bVidCustomSecWrap')?.classList.toggle('hidden', isPreset);
      document.getElementById('pVidCustomSecRow')?.classList.toggle('hidden', isPreset);
      if (!isPreset) state.video.durCustomMode = true;
    }
  }
  if (field === 'audio') {
    state.video.audioMode = val;
    const bAud = document.getElementById('bVidAudio');
    if (bAud) {
      let cOpt = bAud.querySelector('option[value="custom_file"]');
      if (val === 'custom_file') {
        if (!cOpt) {
          cOpt = document.createElement('option');
          cOpt.value = 'custom_file';
          cOpt.textContent = '外部音轨驱动 (专业版)';
          bAud.appendChild(cOpt);
        }
        bAud.value = 'custom_file';
      } else {
        if (cOpt) cOpt.remove();
        bAud.value = val;
      }
    }
    const pAud = document.getElementById('pVidAudio');
    if (pAud) pAud.value = val;
    document.getElementById('pvAudioFileWrap')?.classList.toggle('hidden', val !== 'custom_file');
  }
  if (field === 'lora') {
    state.video.lora = val;
    const bEl = document.getElementById('bVidLora');
    const pEl = document.getElementById('pvLora');
    if (bEl) bEl.value = val;
    if (pEl) pEl.value = val;
    document.getElementById('bVidLoraStr').classList.toggle('hidden', val === 'none');
    if (!opts.skipAlign) alignSamplingForLora(val, !!opts.silent);
  }
  if (field === 'loraStr') { state.video.loraStr = numOr(val, 1.0); document.getElementById('bVidLoraStr').value = val; document.getElementById('pvLoraStr').value = val; }

  const sz = getActiveCanvasSize('video');
  const f = secToFrames(state.video.seconds);
  const realSec = (f / 24).toFixed(2);
  document.getElementById('bVidSizePill').textContent = `${sz} · ${f}f (${realSec}s)`;
  const bSnap = document.getElementById('bVidCustomSnapLbl');
  if (bSnap) bSnap.textContent = `→ ${f}f (${realSec}s)`;
  document.getElementById('pvGeoInfo').textContent = `${sz} · ${state.video.aspect === 'custom' ? '自定义' : state.video.mp + 'MP'} · ${f} 帧 (${realSec}s)`;
  document.getElementById('pVidCustomFramesLbl').textContent = `目标 ${state.video.seconds}s → 贴合最近 17k+5 网格：${f} 帧 (实际 ${realSec}s)`;
  _refreshCustomSizeUi('video');
  _refreshChainedUpscaleUi('video');
  schedulePreview();
}

export function syncImgField(field, val) {
  if (field === 'prompt') { state.image.prompt = val; document.getElementById('bImgPrompt').value = val; document.getElementById('pImgPrompt').value = val; }
  if (field === 'aspect') { state.image.aspect = val; document.getElementById('bImgAspect').value = val; document.getElementById('pImgAspect').value = val; }
  if (field === 'mp') { state.image.mp = val; document.getElementById('bImgMp').value = val; document.getElementById('pImgMp').value = val; }
  if (field === 'lora') {
    state.image.lora = val;
    document.getElementById('bImgLora').value = val;
    document.getElementById('piLora').value = val;
    document.getElementById('bImgLoraStr').classList.toggle('hidden', val === 'none');
  }
  if (field === 'loraStr') { state.image.loraStr = numOr(val, 0.8); document.getElementById('bImgLoraStr').value = val; document.getElementById('piLoraStr').value = val; }
  if (field === 'colorMatch') {
    const cm = val === 'reinhard' ? 'reinhard' : 'off';
    state.image.colorMatch = cm;
    const bCm = document.getElementById('bImgColorMatch');
    const pCm = document.getElementById('piColorMatch');
    if (bCm && bCm.value !== cm) bCm.value = cm;
    if (pCm && pCm.value !== cm) pCm.value = cm;
  }

  const sz = getActiveCanvasSize('image');
  document.getElementById('bImgSizePill').textContent = sz;
  document.getElementById('pImgSizePill').textContent = `${state.image.aspect === 'custom' ? '自定义' : `${state.image.aspect} · ${state.image.mp.toUpperCase()}`} (${sz})`;
  _refreshCustomSizeUi('image');
  _refreshChainedUpscaleUi('image');
  schedulePreview();
}

export function _calcPipelineSizeInfo(kind) {
  const st = state[kind] || {};
  const baseSize = getActiveCanvasSize(kind);
  const lu = String(st.latentUpscaler || 'off').trim();
  const luLow = lu.toLowerCase();
  const luEnabled = (kind === 'video' || kind === 'swap') && !!lu && luLow !== 'off' && luLow !== 'none';
  const luSz = String(st.latentUpscalerSize || '').trim();
  const luScale = luEnabled ? (Number(st.latentUpscalerScale) || 2) : 1;
  let stage2Size = baseSize;
  if (luEnabled) {
    if (/^\d+x\d+$/i.test(luSz)) {
      stage2Size = luSz.toLowerCase();
    } else {
      const m = String(baseSize).match(/^(\d+)x(\d+)$/i);
      if (m) stage2Size = `${Math.round(Number(m[1]) * luScale)}x${Math.round(Number(m[2]) * luScale)}`;
    }
  }
  const luLabel = luLow.includes('lms') ? 'LMS v0.1' : (luLow === '3d_conv_v1' || luLow.includes('3d_conv') ? '3D-Conv v1' : '潜空间二采');

  const up = String(st.upscaler || 'off').trim();
  const upLow = up.toLowerCase();
  const upEnabled = !!up && upLow !== 'off' && upLow !== 'none';
  const isRelay = !upLow.includes('seedvr2');
  const isRelayX4 = isRelay && (upLow.includes('relayvsr-x4') || upLow.includes('relayvsr_x4'));
  const upScale = upEnabled ? (isRelay ? (isRelayX4 ? 4 : 2) : (Number(st.upscalerScale) || 2)) : 1;
  let finalSize = stage2Size;
  const m2 = String(stage2Size).match(/^(\d+)x(\d+)$/i);
  if (upEnabled && m2) {
    finalSize = `${Math.round(Number(m2[1]) * upScale)}x${Math.round(Number(m2[2]) * upScale)}`;
  }
  const upLabel = upLow.includes('seedvr2-7b') ? 'SeedVR2 7B' : (upLow.includes('seedvr2') ? 'SeedVR2 3B' : 'RelayVSR');
  return {
    baseSize,
    luEnabled,
    luLabel,
    luScale,
    stage2Size,
    upEnabled,
    upLabel,
    upScale,
    isRelay,
    finalSize,
    chainedBoth: luEnabled && upEnabled,
  };
}

export function _calcUpscaledSizeLabel(kind) {
  const p = _calcPipelineSizeInfo(kind);
  if (p.upEnabled) {
    return { enabled: true, mode: 'pixel', baseSize: p.baseSize, outSize: p.finalSize, scale: p.upScale, isRelay: p.isRelay, engLabel: p.upLabel };
  }
  if (p.luEnabled) {
    return { enabled: true, mode: 'latent', baseSize: p.baseSize, outSize: p.stage2Size, scale: p.luScale, isRelay: false, engLabel: p.luLabel };
  }
  return { enabled: false, mode: 'off', baseSize: p.baseSize, outSize: p.baseSize, scale: 2, isRelay: true, engLabel: 'RelayVSR' };
}

export function _resolveBoundLatentUpscaler(selVal) {
  const raw = String(selVal || 'off').trim();
  const low = raw.toLowerCase();
  if (!raw || low === 'off' || low === 'none') return null;
  const lus = appStatus?.models?.available_latent_upscalers || [];
  let hit = lus.find(u => {
    const fn = String(u.filename || '').toLowerCase();
    const bn = fn.split('/').pop();
    return low === fn || low === bn;
  });
  if (!hit && (low === 'lms_v01' || low === 'lms-v01' || low === 'lms')) {
    hit = lus.find(u => String(u.variant || '').toLowerCase() === 'lms_v01' || String(u.filename || '').toLowerCase().includes('lms'));
  } else if (!hit && (low === '3d_conv_v1' || low === '3dconv_v1' || low === '3d-conv-v1')) {
    hit = lus.find(u => String(u.variant || '').toLowerCase() === '3d_conv_v1' || !String(u.filename || '').toLowerCase().includes('lms'));
  } else if (!hit && (low === 'auto' || low === 'default' || low === '3dconv' || low === '3d-conv')) {
    hit = lus[0] || null;
  }
  return hit || null;
}

export function _refreshChainedUpscaleUi(kind) {
  const st = state[kind];
  if (!st) return;
  const cfgMap = {
    swap: { bLuRes: 'bSwapLuRes', bLuBindHint: 'bSwapLuBindHint', bRes: 'bSwapUpRes', luSeg: 'psLuSeg', luBadge: 'psLuResBadge', luBindHint: 'psLuBindHint', luBody: 'psLuBody', toggle: 'psUpToggle', seg: 'psUpModeSeg', badge: 'psUpResBadge', chainBanner: 'psChainBanner', body: 'psUpBody', scale: 'psUpScale', relay: 'psUpRelayOpts', seed: 'psUpSeedOpts' },
    video: { bLuRes: 'bVidLuRes', bLuBindHint: 'bVidLuBindHint', bRes: 'bVidUpRes', luSeg: 'pvLuSeg', luBadge: 'pvLuResBadge', luBindHint: 'pvLuBindHint', luBody: 'pvLuBody', toggle: 'pvUpToggle', seg: 'pvUpModeSeg', badge: 'pvUpResBadge', chainBanner: 'pvChainBanner', body: 'pvUpBody', scale: 'pvUpScale', relay: 'pvUpRelayOpts', seed: 'pvUpSeedOpts' },
    image: { bLuRes: '', bLuBindHint: '', bRes: 'bImgUpRes', luSeg: '', luBadge: '', luBindHint: '', luBody: '', toggle: 'piUpToggle', seg: '', badge: 'piUpResBadge', chainBanner: '', body: 'piUpBody', scale: 'piUpScale', relay: 'piUpRelayOpts', seed: 'piUpSeedOpts' }
  }[kind];
  if (!cfgMap) return;
  const pipe = _calcPipelineSizeInfo(kind);

  // Latent Upscaler (Stage 2) controls & badges
  if (cfgMap.luSeg) {
    const luSegEl = document.getElementById(cfgMap.luSeg);
    if (luSegEl && luSegEl.children) {
      for (const btn of luSegEl.children) {
        btn?.classList?.toggle('active', btn?.dataset?.val === (pipe.luEnabled ? 'on' : 'off'));
      }
    }
    document.getElementById(cfgMap.luBody)?.classList?.toggle('hidden', !pipe.luEnabled);
    const luTxt = pipe.luEnabled ? `${pipe.luLabel} ${pipe.luScale}× → ${pipe.stage2Size}` : `直出 ${pipe.baseSize}`;
    [cfgMap.bLuRes, cfgMap.luBadge].forEach(id => {
      if (!id) return;
      const el = document.getElementById(id);
      if (el) {
        el.textContent = luTxt;
        el.className = `badge mono ${pipe.luEnabled ? 'b-green' : 'b-blue'}`;
      }
    });
    const hit = pipe.luEnabled ? _resolveBoundLatentUpscaler(st.latentUpscaler) : null;
    const bindHtml = !pipe.luEnabled
      ? ''
      : (hit
        ? `已绑定本地权重：<span class="mono" data-i18n-skip>${esc(hit.filename)} (${esc(String(hit.size_gb ?? '?'))}G · ${esc(String(hit.precision || '').toUpperCase())})</span>`
        : '未检测到本地权重，请点击「模型管家」下载（Tela 仅支持 .safetensors，不支持 .pth）');
    const proBindEl = cfgMap.luBindHint ? document.getElementById(cfgMap.luBindHint) : null;
    if (proBindEl) {
      proBindEl.innerHTML = bindHtml;
      if (proBindEl.style) proBindEl.style.color = hit ? 'var(--green)' : 'var(--amber)';
    }
    const begBindEl = cfgMap.bLuBindHint ? document.getElementById(cfgMap.bLuBindHint) : null;
    if (begBindEl) {
      begBindEl.classList?.toggle('hidden', !pipe.luEnabled);
      begBindEl.innerHTML = bindHtml;
      if (begBindEl.style) begBindEl.style.color = hit ? 'var(--green)' : 'var(--amber)';
    }
  }

  // Pixel Upscaler (Stage 3) controls & badges
  const tEl = document.getElementById(cfgMap.toggle);
  if (tEl) tEl.checked = pipe.upEnabled;
  const segEl = cfgMap.seg ? document.getElementById(cfgMap.seg) : null;
  if (segEl && segEl.children) {
    for (const btn of segEl.children) {
      btn?.classList?.toggle('active', btn?.dataset?.val === (pipe.upEnabled ? 'pixel' : 'off'));
    }
  }
  const bBody = document.getElementById(cfgMap.body);
  if (bBody) bBody.classList.toggle('hidden', !pipe.upEnabled);
  if (cfgMap.chainBanner) {
    document.getElementById(cfgMap.chainBanner)?.classList?.toggle('hidden', !pipe.chainedBoth);
  }
  const upTxt = pipe.upEnabled
    ? (pipe.chainedBoth ? `${pipe.baseSize} → ${pipe.stage2Size} → ${pipe.finalSize}` : `${pipe.upLabel} ${pipe.upScale}× → ${pipe.finalSize}`)
    : `直出 ${pipe.stage2Size}`;
  [cfgMap.bRes, cfgMap.badge].forEach(id => {
    if (!id) return;
    const el = document.getElementById(id);
    if (el) {
      el.textContent = upTxt;
      el.className = `badge mono ${pipe.upEnabled ? 'b-green' : 'b-blue'}`;
    }
  });
  const rEl = document.getElementById(cfgMap.relay);
  const sdEl = document.getElementById(cfgMap.seed);
  if (rEl) rEl.classList.toggle('hidden', !pipe.isRelay);
  if (sdEl) sdEl.classList.toggle('hidden', pipe.isRelay);
  const sEl = document.getElementById(cfgMap.scale);
  if (sEl && pipe.upEnabled && pipe.isRelay) {
    st.upscalerScale = pipe.upScale;
    sEl.value = String(pipe.upScale);
    sEl.disabled = true;
  } else if (sEl) {
    sEl.disabled = false;
  }
  updateStepSummaries();
}

export function setLatentUpscaleEnabled(kind, enabled) {
  const st = state[kind];
  if (!st) return;
  if (enabled) {
    let nextLu = (st.latentUpscaler && st.latentUpscaler !== 'off') ? st.latentUpscaler : st.lastLatentUpscaler;
    if (!nextLu || nextLu === 'off') {
      const lus = appStatus?.models?.available_latent_upscalers || [];
      const has3d = lus.some(u => u.variant === '3d_conv_v1' || !String(u.filename || '').toLowerCase().includes('lms'));
      const hasLms = lus.some(u => u.variant === 'lms_v01' || String(u.filename || '').toLowerCase().includes('lms'));
      nextLu = has3d ? '3d_conv_v1' : (hasLms ? 'lms_v01' : (lus[0]?.filename || '3d_conv_v1'));
    }
    syncLatentUpscale(kind, 'latentUpscaler', nextLu);
  } else {
    syncLatentUpscale(kind, 'latentUpscaler', 'off');
  }
}

export function setChainedUpscaleMode(kind, mode) {
  const st = state[kind];
  if (!st) return;
  if (mode === 'latent') {
    setLatentUpscaleEnabled(kind, true);
    return;
  }
  if (mode === 'pixel') {
    const next = (st.upscaler && st.upscaler !== 'off') ? st.upscaler : (st.lastUpscaler || 'relayvsr');
    syncChainedUpscale(kind, 'upscaler', next);
  } else {
    syncChainedUpscale(kind, 'upscaler', 'off');
  }
}

export function syncLatentUpscale(kind, field, val) {
  const st = state[kind];
  if (!st) return;
  const px = kind === 'video' ? 'pv' : 'ps';
  if (field === 'latentUpscaler') {
    const v = String(val || 'off');
    st.latentUpscaler = v;
    if (v !== 'off') {
      st.lastLatentUpscaler = v;
    }
    const sel = document.getElementById(px + 'LatentUpscaler');
    if (sel && document.activeElement !== sel) sel.value = v;
    const bEl = document.getElementById(kind === 'video' ? 'bVidLatentUpscaler' : 'bSwapLatentUpscaler');
    if (bEl && document.activeElement !== bEl) {
      const bVal = (v === 'auto') ? '3d_conv_v1' : v;
      if ([...(bEl.options || [])].some(o => o.value === bVal)) bEl.value = bVal;
    }
  } else if (field === 'mode') {
    st.latentUpscalerMode = String(val || 'split');
  } else if (field === 's1') {
    const s = String(val ?? '').trim();
    st.latentUpscalerS1 = s ? Math.max(0, Math.round(numOr(s, 0))) : 0;
  } else if (field === 's2') {
    const s = String(val ?? '').trim();
    st.latentUpscalerS2 = s ? Math.max(0, Math.round(numOr(s, 0))) : 0;
  } else if (field === 'splitSigma') {
    st.latentUpscalerSplitSigma = String(val || '').trim();
  } else if (field === 'denoise') {
    st.latentUpscalerDenoise = Math.max(0.05, Math.min(1.0, numOr(val, 0.45)));
  } else if (field === 'scaleSel') {
    if (val === 'custom') {
      if (!st.latentUpscalerSize) st.latentUpscalerSize = getActiveCanvasSize(kind) || '1920x1088';
      const szEl = document.getElementById(px + 'LuSize');
      if (szEl) szEl.value = st.latentUpscalerSize;
    } else {
      st.latentUpscalerSize = '';
      st.latentUpscalerScale = Number(val) || 2;
    }
  } else if (field === 'size') {
    st.latentUpscalerSize = String(val || '').trim();
  }
  const lm = st.latentUpscalerMode || 'split';
  document.getElementById(px + 'LuSplitRow')?.classList?.toggle('hidden', lm !== 'split');
  document.getElementById(px + 'LuRefineRow')?.classList?.toggle('hidden', lm !== 'refine');
  const scaleSelEl = document.getElementById(px + 'LuScaleSel');
  document.getElementById(px + 'LuSizeRow')?.classList?.toggle('hidden', scaleSelEl?.value !== 'custom' && !st.latentUpscalerSize);
  _refreshRefineStepsHint(kind);
  _refreshChainedUpscaleUi(kind);
  schedulePreview();
}

export function _refreshRefineStepsHint(kind, luMeta = null) {
  if (kind !== 'video' && kind !== 'swap') return;
  const st = state[kind] || {};
  const px = kind === 'video' ? 'pv' : 'ps';
  const el = document.getElementById(px + 'LuRefineStepsHint');
  if (!el) return;
  const dn = Math.max(0.05, Math.min(1.0, numOr(st.latentUpscalerDenoise, 0.45)));
  let baseSteps = 0;
  let stage2Steps = 0;
  if (luMeta && Number(luMeta.refine_stage2_steps) > 0) {
    baseSteps = Number(luMeta.refine_base_steps) || 8;
    stage2Steps = Number(luMeta.refine_stage2_steps);
  } else {
    const rawSteps = Number(document.getElementById(px + 'Steps')?.value || 0);
    const loraLow = String(st.lora || 'auto').toLowerCase();
    const defSteps = (loraLow === 'none') ? 20 : 8;
    baseSteps = rawSteps > 0 ? rawSteps : defSteps;
    stage2Steps = Math.max(Math.min(baseSteps, 4), Math.ceil(baseSteps * dn));
  }
  el.textContent = `预计二段高分精修约 ${stage2Steps} 步（总 ${baseSteps} 步 × denoise ${dn.toFixed(2)}，至少 4 步）`;
}

export function syncControlField(kind, field, val) {
  const st = state[kind];
  if (!st) return;
  if (field === 'controlnet') st.controlnet = String(val || 'off');
  else if (field === 'strength') st.controlStrength = Math.max(0.1, Math.min(2.0, numOr(val, 1.0)));
  else if (field === 'start') st.controlStart = Math.max(0, Math.min(1, numOr(val, 0)));
  else if (field === 'end') st.controlEnd = Math.max(0, Math.min(1, numOr(val, 1)));
  renderControlUi(kind);
  schedulePreview();
}

export function clearControlMedia(kind) {
  const st = state[kind];
  if (!st) return;
  st.controlMedia = '';
  st.controlName = '';
  renderControlUi(kind);
  schedulePreview();
}

export function renderControlUi(kind) {
  const st = state[kind];
  if (!st) return;
  const px = kind === 'video' ? 'pv' : 'ps';
  const sel = document.getElementById(px + 'Controlnet');
  if (sel && document.activeElement !== sel && [...(sel.options || [])].some(o => o.value === (st.controlnet || 'off'))) {
    sel.value = st.controlnet || 'off';
  }
  const on = (st.controlnet && st.controlnet !== 'off') || !!st.controlMedia;
  document.getElementById(px + 'CnOpts')?.classList?.toggle('hidden', !on);
  const btn = document.getElementById(px + 'CtrlMediaBtn');
  if (btn) btn.textContent = st.controlName || '选择引导视频或图片';
  document.getElementById(px + 'CtrlClrBtn')?.classList?.toggle('hidden', !st.controlMedia);
  const badge = document.getElementById(px + 'CnBadge');
  if (badge) {
    badge.textContent = on ? `${st.controlStrength ?? 1.0}` : '关闭';
  }
}

export function addDialItem(kind, item = null) {
  if (!state[kind]) return;
  if (!Array.isArray(state[kind].dials)) state[kind].dials = [];
  const avail = appStatus?.models?.available_dials || [];
  state[kind].dials.push({
    file: String(item?.file || avail[0]?.filename || ''),
    strength: item?.strength != null ? numOr(item.strength, 1.0) : 1.0,
    hold: !!item?.hold
  });
  renderDialList(kind);
  schedulePreview();
}

export function updateDialItem(kind, idx, field, val) {
  const list = state[kind]?.dials || [];
  if (!list[idx]) return;
  if (field === 'file') list[idx].file = String(val || '');
  else if (field === 'strength') list[idx].strength = Math.max(-5, Math.min(5, numOr(val, 1.0)));
  else if (field === 'hold') list[idx].hold = !!val;
  renderDialList(kind);
  schedulePreview();
}

export function removeDialItem(kind, idx) {
  if (!state[kind]?.dials) return;
  state[kind].dials.splice(idx, 1);
  renderDialList(kind);
  schedulePreview();
}

export function _serializeDials(kind) {
  return (state[kind]?.dials || [])
    .filter(d => d && String(d.file || '').trim())
    .map(d => ({
      file: String(d.file).trim(),
      strength: Number.isFinite(Number(d.strength)) ? Number(d.strength) : 1.0,
      hold: !!d.hold
    }));
}

export function renderDialList(kind) {
  const px = kind === 'video' ? 'pv' : (kind === 'swap' ? 'ps' : 'pi');
  const box = document.getElementById(px + 'DialsList');
  const cntEl = document.getElementById(px + 'DialCnt');
  const list = state[kind]?.dials || [];
  if (cntEl) cntEl.textContent = list.length ? `${list.length} 项` : '关闭';
  if (!box) return;
  const dials = appStatus?.models?.available_dials || [];
  if (!list.length) {
    box.innerHTML = '';
    return;
  }
  box.innerHTML = list.map((item, idx) => {
    const curFile = String(item?.file || '');
    const curKnown = dials.some(d => d.filename === curFile);
    const optsHtml = `<option value="">选择 Dial...</option>`
      + (curFile && !curKnown ? `<option value="${esc(curFile)}" selected data-i18n-skip>${esc(curFile)}</option>` : '')
      + dials.map(d => `<option value="${esc(d.filename)}"${d.filename === curFile ? ' selected' : ''} data-i18n-skip>${esc(d.filename)}</option>`).join('');
    const stVal = item?.strength != null ? item.strength : 1.0;
    return `
      <div style="display:flex;gap:5px;align-items:center;">
        <select style="flex:1;" onchange="updateDialItem('${kind}',${idx},'file',this.value)">${optsHtml}</select>
        <input type="number" class="mono" value="${esc(stVal)}" step="0.1" min="-5" max="5" style="width:58px;" title="Dial 方向强度" oninput="updateDialItem('${kind}',${idx},'strength',this.value)" />
        <label style="display:flex;align-items:center;gap:3px;font-size:11.5px;white-space:nowrap;cursor:pointer;" title="开启 :hold 正交锁定当前特征方向"><input type="checkbox"${item?.hold ? ' checked' : ''} onchange="updateDialItem('${kind}',${idx},'hold',this.checked)" /> <span data-i18n-skip>:hold</span></label>
        <button type="button" class="btn btn-sm" onclick="removeDialItem('${kind}',${idx})" title="移除此 Dial">×</button>
      </div>`;
  }).join('');
}

export function syncSparkReblockReuse(kind, val) {
  const st = state[kind];
  if (!st) return;
  st.sparkReblockReuse = (val === 'off') ? 'off' : 'on';
  const el = document.getElementById((kind === 'video' ? 'pv' : 'ps') + 'SparkReblockReuse');
  if (el && document.activeElement !== el) el.value = st.sparkReblockReuse;
  schedulePreview();
}

export function _formatRefWithModifiers(it) {
  if (!it || !it.path) return '';
  let out = String(it.path);
  const sz = String(it.sizeMode || '').trim().toLowerCase();
  if (sz === 'match' || sz === 'max') out += ':' + sz;
  if (it.promptOnly) out += ':prompt';
  return out;
}

export function setRefItemMod(group, idx, field, val) {
  const arr = group === 'vidMulti' ? state.video.multiItems : (group === 'imgRef' ? state.image.refs : state.swap.extraRefs);
  if (!arr || !arr[idx]) return;
  if (field === 'sizeMode') arr[idx].sizeMode = String(val || '');
  if (group === 'vidMulti') renderVidMultiList();
  else if (group === 'imgRef') renderImgRefList();
  else renderSwapExtraList();
  schedulePreview();
}

export function toggleRefPromptOnly(group, idx) {
  const arr = group === 'vidMulti' ? state.video.multiItems : (group === 'imgRef' ? state.image.refs : state.swap.extraRefs);
  if (!arr || !arr[idx]) return;
  arr[idx].promptOnly = !arr[idx].promptOnly;
  if (group === 'vidMulti') renderVidMultiList();
  else if (group === 'imgRef') renderImgRefList();
  else renderSwapExtraList();
  schedulePreview();
}

export function toggleChainedUpscale(kind, enabled) {
  const st = state[kind];
  if (!st) return;
  if (enabled) {
    if (kind === 'video' || kind === 'swap') {
      st.upscaleMode = 'pixel';
    }
    const next = (st.upscaler && st.upscaler !== 'off') ? st.upscaler : (st.lastUpscaler || 'relayvsr');
    syncChainedUpscale(kind, 'upscaler', next);
  } else {
    if ((kind === 'video' || kind === 'swap') && st.upscaleMode === 'pixel') st.upscaleMode = 'off';
    syncChainedUpscale(kind, 'upscaler', 'off');
  }
}

export function syncChainedUpscale(kind, field, val) {
  const st = state[kind];
  if (!st) return;
  if (field === 'upscaler') {
    const v = String(val || 'off');
    if (v !== 'off') {
      st.lastUpscaler = v;
      if (kind === 'video' || kind === 'swap') {
        st.upscaleMode = 'pixel';
      }
    } else if ((kind === 'video' || kind === 'swap') && st.upscaleMode === 'pixel') {
      st.upscaleMode = 'off';
    }
    st.upscaler = v;
  } else if (field === 'scale') st.upscalerScale = Number(val) || 2;
  else if (field === 'quant') st.upscalerQuant = String(val || 'int8');
  else if (field === 'detail') {
    st.upscalerDetail = Math.max(0, Math.min(1, numOr(val, 1.0)));
  } else if (field === 'interval') {
    st.upscalerInterval = Math.max(1, Math.min(120, Math.round(numOr(val, 15))));
  } else if (field === 'colorFix') st.upscalerColorFix = String(val || 'lab');
  else if (field === 'tile') st.upscalerTile = Math.max(0, Math.round(Number(val) || 0));

  const mapIds = {
    swap: { upscaler: ['bSwapUpscaler', 'psUpscaler'], scale: ['psUpScale'], quant: ['psUpQuant'], detail: ['psUpDetail'], interval: ['psUpInterval'], colorFix: ['psUpColorFix'], tile: ['psUpTile'] },
    video: { upscaler: ['bVidUpscaler', 'pvUpscaler'], scale: ['pvUpScale'], quant: ['pvUpQuant'], detail: ['pvUpDetail'], interval: ['pvUpInterval'], colorFix: ['pvUpColorFix'], tile: ['pvUpTile'] },
    image: { upscaler: ['bImgUpscaler', 'piUpscaler'], scale: ['piUpScale'], quant: ['piUpQuant'], detail: ['piUpDetail'], colorFix: ['piUpColorFix'], tile: ['piUpTile'] }
  }[kind];
  if (mapIds?.[field]) {
    const vMap = {
      upscaler: st.upscaler,
      scale: String(st.upscalerScale),
      quant: st.upscalerQuant,
      detail: String(st.upscalerDetail),
      interval: String(st.upscalerInterval),
      colorFix: st.upscalerColorFix,
      tile: String(st.upscalerTile)
    };
    mapIds[field].forEach(id => {
      const el = document.getElementById(id);
      if (el && document.activeElement !== el) el.value = vMap[field];
    });
  }
  _refreshChainedUpscaleUi(kind);
  schedulePreview();
}

export function syncUpscaleField(field, val) {
  const u = state.upscale;
  if (field === 'upscaler') u.upscaler = String(val || 'relayvsr');
  else if (field === 'scale') u.scale = Number(val) || 2;
  else if (field === 'quant') u.quant = String(val || 'int8');
  else if (field === 'detail') u.detail = Math.max(0, Math.min(1, numOr(val, 1.0)));
  else if (field === 'interval') u.interval = Math.max(1, Math.round(numOr(val, 15)));
  else if (field === 'colorFix') u.colorFix = String(val || 'lab');
  else if (field === 'batchSize') u.batchSize = Math.max(0, Math.round(numOr(val, 0)));
  else if (field === 'overlap') u.overlap = Math.max(0, Math.round(numOr(val, 2)));
  else if (field === 'tile') u.tile = Math.max(0, Math.round(numOr(val, 0)));
  else if (field === 'tileOverlap') u.tileOverlap = Math.max(0, Math.round(numOr(val, 64)));
  else if (field === 'noise') u.noise = Math.max(0, Math.min(2, numOr(val, 1.0)));

  const upLow = String(u.upscaler || '').toLowerCase();
  const isRelay = !upLow.includes('seedvr2');
  const isRelayX4 = isRelay && (upLow.includes('relayvsr-x4') || upLow.includes('relayvsr_x4'));
  if (isRelay) u.scale = isRelayX4 ? 4 : 2;
  [['bUpEngine', 'puEngine', u.upscaler], ['bUpScale', 'puScale', String(u.scale)], ['bUpQuant', 'puQuant', u.quant]].forEach(([a, b, v]) => {
    const ea = document.getElementById(a), eb = document.getElementById(b);
    if (ea) ea.value = v;
    if (eb) eb.value = v;
  });
  ['bUpScale', 'puScale'].forEach(id => { const el = document.getElementById(id); if (el) el.disabled = isRelay; });
  ['bUpDetail', 'puDetail'].forEach(id => { const el = document.getElementById(id); if (el && document.activeElement !== el) el.value = u.detail; });
  ['bUpInterval', 'puInterval'].forEach(id => { const el = document.getElementById(id); if (el && document.activeElement !== el) el.value = u.interval; });
  ['bUpBatch', 'puBatch'].forEach(id => { const el = document.getElementById(id); if (el && document.activeElement !== el) el.value = u.batchSize; });
  ['bUpOverlap', 'puOverlap'].forEach(id => { const el = document.getElementById(id); if (el && document.activeElement !== el) el.value = u.overlap; });
  ['bUpTile', 'puTile'].forEach(id => { const el = document.getElementById(id); if (el && document.activeElement !== el) el.value = u.tile; });
  ['bUpTileOverlap', 'puTileOverlap'].forEach(id => { const el = document.getElementById(id); if (el && document.activeElement !== el) el.value = u.tileOverlap; });
  ['bUpNoise', 'puNoise'].forEach(id => { const el = document.getElementById(id); if (el && document.activeElement !== el) el.value = u.noise; });
  ['bUpColorFix', 'puColorFix'].forEach(id => { const el = document.getElementById(id); if (el) el.value = u.colorFix; });
  document.getElementById('bUpRelayRow')?.classList.toggle('hidden', !isRelay);
  document.getElementById('bUpSeedRow')?.classList.toggle('hidden', isRelay);
  document.getElementById('puRelayOptsRow')?.classList.toggle('hidden', !isRelay);
  document.getElementById('puSeedOptsRow')?.classList.toggle('hidden', isRelay);
  schedulePreview();
}

export function renderUpscaleDrops() {
  const u = state.upscale;
  const isVid = u.inputMediaType === 'video' || /\.(mp4|mov|mkv|webm|avi)$/i.test(u.inputName || '');
  const metaTxt = (u.inputMeta?.width && u.inputMeta?.height) ? `${u.inputMeta.width}×${u.inputMeta.height}` : '';
  const html = u.inputUrl
    ? `${isVid ? `<video class="drop-thumb" src="${esc(u.inputUrl)}" muted></video>` : `<img class="drop-thumb" ${thumbAttrs(u.inputUrl, u.inputName)} />`}<span class="drop-replace" onclick="event.stopPropagation();pickFile('upscaleInput')">更换</span>${metaTxt ? `<span class="drop-meta-pill">${metaTxt}</span>` : ''}<div style="display:flex;align-items:center;gap:6px;width:100%;justify-content:space-between;"><span style="font-size:12px;font-weight:600;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;" data-i18n-skip>${esc(u.inputName)}</span><button type="button" class="btn btn-sm" onclick="event.stopPropagation();clearUpscaleInput()">清除</button></div>`
    : `<div style="font-size:13px;font-weight:600;">拖入 MP4 / MOV 视频或 PNG / JPG 图片</div><div class="sub">原生 RelayVSR / SeedVR2（自动保留原片 FPS 与音轨）</div>`;
  ['bUpDrop', 'pUpDrop'].forEach(id => {
    const el = document.getElementById(id);
    if (el) { el.innerHTML = html; el.classList.toggle('filled', !!u.inputUrl); }
  });
  updateStepSummaries();
}

export function clearUpscaleInput() {
  state.upscale.inputPath = '';
  state.upscale.inputUrl = '';
  state.upscale.inputName = '';
  state.upscale.inputMediaType = '';
  state.upscale.inputMeta = null;
  renderUpscaleDrops();
  schedulePreview();
}

export function onWinModeChange(prefix) {
  const m = document.getElementById(prefix + 'WinMode').value;
  document.getElementById(prefix + 'WinManualRow').classList.toggle('hidden', m !== 'manual');
  if (prefix === 'pv' && m !== 'auto') state.video.proCustomized = true;
  enforceManualFoolproofing();
  updateBeginnerSyncBanner();
  schedulePreview();
}

export function syncBeginnerRecipeSelect() {
  const sel = document.getElementById('bVidRecipe');
  if (!sel) return;
  const html = `<option value="">自动推荐（省心防爆）</option>` +
    recipes.map(r => `<option value="${esc(r.id)}">${esc(r.builtin ? r.name : I18n.protect(r.name))}${r.builtin ? '' : ' [自定义]'}</option>`).join('');
  sel.innerHTML = html;
  sel.value = activeRecipeId && recipes.some(r => r.id === activeRecipeId) ? activeRecipeId : '';
}

export function updateBeginnerSyncBanner() {
  const box = document.getElementById('bProSyncNote');
  const txt = document.getElementById('bProSyncTxt');
  if (!box || !txt) return;
  if (task !== 'video' || mode !== 'beginner') {
    box.classList.add('hidden');
    return;
  }
  const activeR = recipes.find(r => r.id === activeRecipeId);
  if (state.video.proCustomized) {
    txt.textContent = '已继承专业模式的自定义采样参数（新手模式自动保护显存与滑窗安全）';
    box.classList.remove('hidden');
  } else if (activeR) {
    txt.textContent = `当前流派：${activeR.builtin ? activeR.name : I18n.protect(activeR.name)}（与专业模式同步，已开启防爆保护）`;
    box.classList.remove('hidden');
  } else {
    box.classList.add('hidden');
  }
}

export function onBeginnerRecipeChange(rid) {
  if (!rid) {
    resetVideoToAuto();
    return;
  }
  applyRecipe(rid, { preserveCanvas: true });
}

export function resetVideoToAuto() {
  activeRecipeId = '';
  state.video.proCustomized = false;
  document.getElementById('pvCkpt').value = 'auto';
  document.getElementById('pvDitQuant').value = 'auto';
  document.getElementById('pvAttnQuant').value = 'auto';
  document.getElementById('pvVaeDec').value = 'int8';
  document.getElementById('pvRefCache').value = 'off';
  document.getElementById('pvLoraMode').value = 'auto';
  document.getElementById('pvLora2').value = '';
  state.video.extraLoras = [];
  renderExtraLoras('video');
  document.getElementById('pvDwd').value = '';
  document.getElementById('pvSampler').value = 'auto';
  document.getElementById('pvSteps').value = 0;
  document.getElementById('pvShift').value = '';
  document.getElementById('pvCfg').value = 1.0;
  document.getElementById('pvNegWrap').classList.add('hidden');
  document.getElementById('pvKnots').value = '';
  const schedSelRst = document.getElementById('pvScheduler');
  if (schedSelRst) schedSelRst.value = '';
  document.getElementById('pvSpark').value = 'auto';
  syncSparkReblockReuse('video', 'on');
  document.getElementById('pvTau').value = '';
  document.getElementById('pvWarm').value = '';
  document.getElementById('pvMinRows').value = '';
  document.getElementById('pvStepCache').value = 'off';
  document.getElementById('pvWinMode').value = 'auto';
  document.getElementById('pvWinManualRow').classList.add('hidden');
  document.getElementById('pvExtra').value = '';
  refreshCompatibilitySelects();
  syncVidField('lora', 'auto', { skipAlign: true });
  renderRecipePills();
  syncBeginnerRecipeSelect();
  updateBeginnerSyncBanner();
  drawSig();
  schedulePreview(true);
  toast('已恢复自动推荐配置');
}

export function resetBeginnerAuto() {
  resetVideoToAuto();
}

/* ================= REAL-HARDWARE OOM & LIVE L0-L6 CONFLICT GUARD ================= */
export function refreshOom() {
  schedulePreview();
}

export function autoFixOom() {
  const vp = lastPreviewPlan?.vram_plan;
  if (vp?.commit_tight) {
    openModal('settingsModal');
    toast('可在设置中开启 text=int4 减压');
    return;
  }
  if (task === 'video') {
    if (mode === 'pro' && document.getElementById('pvWinMode')?.value === 'off' && !document.getElementById('pvDwd')?.value) {
      document.getElementById('pvWinMode').value = 'auto';
      document.getElementById('pvWinManualRow').classList.add('hidden');
      toast('已切回「自动滑窗」，防止长视频爆显存');
    } else {
      syncVidField('mp', '0.5');
      toast('已调整为 0.5 MP 安全档位');
    }
  } else if (task === 'swap') {
    if (mode === 'pro' && document.getElementById('psWinMode')?.value === 'off') {
      document.getElementById('psWinMode').value = 'auto';
      document.getElementById('psWinManualRow').classList.add('hidden');
      toast('换人已切回「自动滑窗」');
    } else {
      syncSwapField('mp', '0.5');
      toast('已调整为 0.5 MP 安全档位');
    }
  } else {
    openModal('settingsModal');
    toast('可在设置中开启 text=int4 减压或调低显存安全线');
  }
  schedulePreview(true);
}

/* ================= FILE UPLOADS ================= */
export function pickFile(target) {
  filePickTarget = target;
  const inp = document.getElementById('globalFileInput');
  inp.value = '';
  const isShotRm = target.startsWith('shotRefmod:');
  inp.multiple = (target === 'vidMulti' || target === 'imgRef' || target === 'swapExtra' || target === 'refmodSrc' || isShotRm);
  if (target === 'comfyJson') inp.accept = '.json,application/json';
  else if (target === 'swapVid' || target === 'vidCanvas' || target === 'vidDetectCuts') inp.accept = 'video/*';
  else if (target === 'vidMask') inp.accept = 'image/*,video/*';
  else if (target === 'vidAudio') inp.accept = '.wav,.mp3,.m4a,.flac,.ogg,audio/*';
  else if (target === 'upscaleInput' || target === 'vidControl' || target === 'swapControl') inp.accept = 'image/*,video/*';
  else if (target === 'vidMulti' || target === 'refmodSrc' || isShotRm) inp.accept = 'image/*,video/*,.wav,.mp3,.m4a,.flac,.ogg';
  else inp.accept = 'image/*';
  inp.click();
}

export async function onFileInputChange(e) {
  const files = Array.from(e.target.files || []);
  if (!files.length) return;
  await uploadFilesToTarget(filePickTarget, files);
}

export function classifyDroppedFile(f) {
  const mime = (f?.type || '').toLowerCase();
  const name = (f?.name || '').toLowerCase();
  if (name.endsWith('.json') || mime === 'application/json') return 'json';
  if (mime.startsWith('video/') || /\.(mp4|mov|mkv|webm|avi)$/.test(name)) return 'video';
  if (mime.startsWith('audio/') || /\.(wav|mp3|m4a|flac|ogg|aac)$/.test(name)) return 'audio';
  if (mime.startsWith('image/') || /\.(png|jpe?g|webp|bmp|gif|tiff?|avif)$/.test(name)) return 'image';
  return 'other';
}

export function acceptDroppedFile(target, f) {
  const kind = classifyDroppedFile(f);
  if (target === 'comfyJson') return kind === 'json' ? '' : '请拖入工作流配置文件';
  if (target === 'swapVid' || target === 'vidCanvas' || target === 'vidDetectCuts') return kind === 'video' ? '' : '该上传框仅支持视频文件';
  if (target === 'vidAudio') return kind === 'audio' ? '' : '该上传框仅支持音频文件';
  if (target === 'vidMask' || target === 'upscaleInput' || target === 'vidControl' || target === 'swapControl') return (kind === 'image' || kind === 'video') ? '' : '该上传框仅支持图片或视频文件';
  if (target === 'vidMulti' || target === 'refmodSrc' || target.startsWith('shotRefmod:')) return (kind === 'image' || kind === 'video' || kind === 'audio') ? '' : '请拖入图片或音视频文件';
  return kind === 'image' ? '' : '该上传框仅支持图片文件';
}

export async function uploadFilesToTarget(target, fileList) {
  const raw = Array.from(fileList || []);
  if (!target || !raw.length) return;
  if (target === 'comfyJson') {
    const err = acceptDroppedFile(target, raw[0]);
    if (err) { toast(err); return; }
    const txt = await raw[0].text();
    document.getElementById('comfyJsonInput').value = txt;
    parseComfyJson();
    return;
  }
  const isShotRm = target.startsWith('shotRefmod:');
  const allowMulti = isShotRm || ['vidMulti', 'imgRef', 'swapExtra', 'refmodSrc'].includes(target);
  const files = allowMulti ? raw : [raw[0]];
  const batchShotRm = [];
  for (const f of files) {
    const typeErr = acceptDroppedFile(target, f);
    if (typeErr) { toast(typeErr); continue; }
    try {
      const fd = new FormData();
      fd.append('file', f);
      const resp = await fetch('/api/upload', { method: 'POST', body: fd });
      const data = await resp.json();
      if (!resp.ok) throw new Error(data.detail || '上传失败');
      if (isShotRm) {
        batchShotRm.push({ path: data.path, url: data.url, name: data.orig_name, media_type: data.media_type });
      } else {
        applyUploadedFile(target, data);
      }
    } catch (err) {
      toast(err.message);
    }
  }
  if (isShotRm && batchShotRm.length) {
    const shotIdx = Number(target.split(':')[1]);
    openRefmodModal('video', { shotIdx, prefillRefs: batchShotRm });
  }
}

export function bindDropZones() {
  if (window._dropZonesBound) return;
  window._dropZonesBound = true;
  let activeDrop = null;
  const clearDrop = () => {
    if (activeDrop) { activeDrop.classList.remove('dragover'); activeDrop = null; }
  };
  const findDropTarget = (node) => {
    if (activeRefDrag) return null;
    const drop = node?.closest?.('.drop[onclick*="pickFile("]');
    if (!drop) return null;
    const m = (drop.getAttribute('onclick') || '').match(/pickFile\('([^']+)'\)/);
    return m ? { drop, target: m[1] } : null;
  };
  const hasFiles = (dt) => !activeRefDrag && !!dt && Array.from(dt.types || []).includes('Files');

  document.addEventListener('dragenter', (e) => {
    if (!hasFiles(e.dataTransfer)) return;
    e.preventDefault();
    const hit = findDropTarget(e.target);
    if (activeDrop && activeDrop !== hit?.drop) clearDrop();
    if (hit) { activeDrop = hit.drop; activeDrop.classList.add('dragover'); }
  });
  document.addEventListener('dragover', (e) => {
    if (!hasFiles(e.dataTransfer)) return;
    e.preventDefault();
    const hit = findDropTarget(e.target);
    if (activeDrop && activeDrop !== hit?.drop) clearDrop();
    if (hit) {
      e.dataTransfer.dropEffect = 'copy';
      activeDrop = hit.drop;
      activeDrop.classList.add('dragover');
    } else {
      e.dataTransfer.dropEffect = 'none';
    }
  });
  document.addEventListener('dragleave', (e) => {
    if (!e.relatedTarget || (activeDrop && !activeDrop.contains(e.relatedTarget))) {
      clearDrop();
    }
  });
  document.addEventListener('drop', (e) => {
    const hit = findDropTarget(e.target);
    clearDrop();
    if (!hasFiles(e.dataTransfer)) return;
    e.preventDefault();
    e.stopPropagation();
    const files = e.dataTransfer?.files;
    if (!files?.length) return;
    if (!hit) { toast('请将文件拖入虚线上传框内'); return; }
    uploadFilesToTarget(hit.target, files);
  });
}

export function _classifyRatioJs(w, h) {
  if (!w || !h) return '';
  const r = w / h;
  if (r >= 2.05) return '21:9';
  if (r >= 1.55) return '16:9';
  if (r >= 1.15) return '4:3';
  if (r <= 0.65) return '9:16';
  if (r <= 0.88) return '3:4';
  return '1:1';
}

export function applySuggestedMediaAspect(kind, meta, fallbackUrl = '') {
  const applyAsp = (asp, w, h) => {
    if (!asp) return;
    if (kind === 'video') {
      if (state.video.aspect !== 'custom' && state.video.aspect !== asp) {
        syncVidField('aspect', asp);
        toast(`已按素材尺寸${w && h ? ` (${w}×${h})` : ''} 自动切换视频比例为 ${asp}`);
      }
    } else if (kind === 'image') {
      if (state.image.aspect !== 'custom' && state.image.aspect !== asp) syncImgField('aspect', asp);
    }
  };
  if (meta && meta.probed && meta.suggested_aspect) {
    applyAsp(meta.suggested_aspect, meta.width, meta.height);
    return;
  }
  if (fallbackUrl && typeof Image === 'function') {
    const img = new Image();
    img.onload = () => {
      const w = img.naturalWidth || 0;
      const h = img.naturalHeight || 0;
      const asp = _classifyRatioJs(w, h);
      if (asp) applyAsp(asp, w, h);
    };
    img.src = fallbackUrl;
  }
}

export function applyUploadedFile(target, d) {
  if (target === 'swapRole') {
    state.swap.rolePath = d.path; state.swap.roleUrl = d.url; state.swap.roleName = d.orig_name;
    renderSwapDrops();
    updateSwapPinsHint();
    if (state.swap.engine !== 'viggle_edit' && appStatus?.llm_enabled && appStatus?.config?.llm_auto_analyze) aiAnalyzeSwap('role');
  } else if (target === 'swapVid') {
    state.swap.vidPath = d.path; state.swap.vidUrl = d.url; state.swap.vidName = d.orig_name; state.swap.vidMeta = d.meta;
    const vDur = Number(d.meta?.duration || 0);
    if (vDur > 0) {
      if (vDur <= 5.5) syncSwapField('start', 0);
      else if ((state.swap.startSec || 0) + 5.17 > vDur) syncSwapField('start', Math.max(0, Math.floor((vDur - 5.2) * 2) / 2));
    }
    renderSwapDrops();
    syncSwapField('aspect', state.swap.aspect);
    if (state.swap.engine !== 'viggle_edit' && appStatus?.llm_enabled && appStatus?.config?.llm_auto_analyze) aiAnalyzeSwap('video');
  } else if (target === 'swapExtra') {
    if (state.swap.extraRefs.length < 6) state.swap.extraRefs.push({ path: d.path, url: d.url, name: d.orig_name });
    renderSwapExtraList();
  } else if (target === 'swapMask') {
    state.swap.maskPath = d.path; state.swap.maskName = d.orig_name;
    document.getElementById('psMaskBtn').textContent = d.orig_name;
    document.getElementById('psMaskClr').classList.remove('hidden');
  } else if (target === 'vidSingle') {
    state.video.singlePath = d.path; state.video.singleUrl = d.url; state.video.singleName = d.orig_name; state.video.singleMeta = d.meta || null;
    renderVidDrops();
    applySuggestedMediaAspect('video', d.meta, d.url);
  } else if (target === 'vidMulti') {
    const imgCount = state.video.multiItems.filter(x => x.media_type === 'image').length;
    const vidCount = state.video.multiItems.filter(x => x.media_type === 'video').length;
    const audCount = state.video.multiItems.filter(x => x.media_type === 'audio').length;
    if (d.media_type === 'image' && imgCount >= 9) {
      toast('多参模式最多支持 9 张参考图片'); return;
    }
    if (d.media_type === 'video' && vidCount >= 16) {
      toast('多视频参考上限为 16 个视频'); return;
    }
    if (d.media_type === 'audio' && audCount >= 16) {
      toast('多参模式最多 16 个参考音频'); return;
    }
    state.video.multiItems.push({ path: d.path, url: d.url, name: d.orig_name, media_type: d.media_type });
    renderVidMultiList();
  } else if (target === 'vidFirst') {
    const hadFirst = !!state.video.firstPath;
    state.video.firstPath = d.path; state.video.firstUrl = d.url; state.video.firstName = d.orig_name; state.video.firstMeta = d.meta || null;
    renderVidDrops();
    if (!hadFirst || !state.video.lastPath) applySuggestedMediaAspect('video', d.meta, d.url);
    if (state.video.submode === 'shots') renderShotCards();
  } else if (target === 'vidLast') {
    state.video.lastPath = d.path; state.video.lastUrl = d.url; state.video.lastName = d.orig_name; state.video.lastMeta = d.meta || null;
    renderVidDrops();
    if (!state.video.firstPath) applySuggestedMediaAspect('video', d.meta, d.url);
  } else if (target === 'shotsGlobalRef') {
    if (!Array.isArray(state.video.shotsRefs)) state.video.shotsRefs = [];
    if (state.video.shotsRefs.length >= 9) return toast('全局参考图最多支持 9 张');
    state.video.shotsRefs.push({ path: d.path, url: d.url, name: d.orig_name, media_type: d.media_type || 'image', sizeMode: '', promptOnly: false });
    renderShotsGlobalRefs();
    refreshCompatibilitySelects();
    updateStepSummaries();
  } else if (target.startsWith('shotRef:')) {
    const idx = Number(target.split(':')[1]);
    const sh = (state.video.shots || [])[idx];
    if (sh) {
      if (!Array.isArray(sh.ref)) sh.ref = sh.ref ? [String(sh.ref)] : [];
      if (!Array.isArray(sh.refMeta)) sh.refMeta = [];
      if (sh.ref.length >= 9) return toast('单镜参考图最多支持 9 张');
      sh.ref.push(d.path);
      sh.refMeta.push({ path: d.path, url: d.url, name: d.orig_name });
      renderShotCards();
      refreshCompatibilitySelects();
      updateStepSummaries();
    }
  } else if (target.startsWith('shotFirst:') || target.startsWith('shotLast:')) {
    const idx = Number(target.split(':')[1]);
    const sh = (state.video.shots || [])[idx];
    if (sh) {
      if (target.startsWith('shotFirst:')) {
        sh.first_frame = d.path; sh.first_url = d.url; sh.first_name = d.orig_name;
        if (idx > 0 && sh.chain !== false) {
          sh.chain = false;
          toast('已指定首帧图，自动关闭承接上一镜');
        }
      } else {
        sh.last_frame = d.path; sh.last_url = d.url; sh.last_name = d.orig_name;
      }
      renderShotCards();
      updateStepSummaries();
    }
  } else if (target === 'vidAudio') {
    state.video.audioPath = d.path; state.video.audioName = d.orig_name;
    document.getElementById('pvAudioBtn').textContent = d.orig_name;
  } else if (target === 'vidCanvas') {
    state.video.canvasPath = d.path; state.video.canvasUrl = d.url; state.video.canvasName = d.orig_name;
    renderInpaintDrops('video');
    applySuggestedMediaAspect('video', d.meta, d.url);
  } else if (target === 'vidMask') {
    state.video.maskPath = d.path; state.video.maskUrl = d.url; state.video.maskName = d.orig_name;
    renderInpaintDrops('video');
  } else if (target === 'imgCanvas') {
    state.image.canvasPath = d.path; state.image.canvasUrl = d.url; state.image.canvasName = d.orig_name;
    renderInpaintDrops('image');
  } else if (target === 'imgMask') {
    state.image.maskPath = d.path; state.image.maskUrl = d.url; state.image.maskName = d.orig_name;
    renderInpaintDrops('image');
  } else if (target === 'refmodSrc') {
    refmodDraftRefs.push({ path: d.path, url: d.url, name: d.orig_name, media_type: d.media_type });
    renderRefmodDraftList();
  } else if (target === 'imgRef') {
    if (state.image.refs.length < 9) state.image.refs.push({ path: d.path, url: d.url, name: d.orig_name });
    renderImgRefList();
  } else if (target === 'vidControl') {
    state.video.controlMedia = d.path; state.video.controlName = d.orig_name;
    if (!state.video.controlnet || state.video.controlnet === 'off') state.video.controlnet = 'auto';
    renderControlUi('video');
    schedulePreview();
  } else if (target === 'swapControl') {
    state.swap.controlMedia = d.path; state.swap.controlName = d.orig_name;
    if (!state.swap.controlnet || state.swap.controlnet === 'off') state.swap.controlnet = 'auto';
    renderControlUi('swap');
    schedulePreview();
  } else if (target === 'vidDetectCuts') {
    applyDetectedCutsFromVideo(d.path);
    return;
  } else if (target === 'upscaleInput') {
    state.upscale.inputPath = d.path;
    state.upscale.inputUrl = d.url;
    state.upscale.inputName = d.orig_name;
    state.upscale.inputMediaType = d.media_type || (/\.(mp4|mov|mkv|webm|avi)$/i.test(d.orig_name || '') ? 'video' : 'image');
    state.upscale.inputMeta = d.meta || null;
    renderUpscaleDrops();
  }
  updateCli();
}

export function clearSwapMask() {
  state.swap.maskPath = ''; state.swap.maskName = '';
  document.getElementById('psMaskBtn').textContent = '选择掩码图';
  document.getElementById('psMaskClr').classList.add('hidden');
  updateCli();
}

/* ================= @ REFERENCE AUTOCOMPLETE & LIGHTBOX ================= */
export function getRefCandidatesForInput(el) {
  if (el?.id === 'promptExpandTextarea' && _promptExpandTarget) {
    el = _promptExpandTarget;
  }
  const id = el?.id || '';
  const out = [];
  const add = (tag, name, url, kind = 'image') => out.push({ tag, name: name || '', url: url || '', kind });
  if (id === 'bVidPrompt' || id === 'pVidPrompt') {
    const v = state.video;
    if (v.submode === 'multiref') {
      let p = 0, vi = 0, au = 0;
      (v.multiItems || []).forEach(it => {
        if (it.media_type === 'video') add(`<Video ${++vi}>`, it.name, '', 'video');
        else if (it.media_type === 'audio') add(`<Audio ${++au}>`, it.name, '', 'audio');
        else add(`<Picture ${++p}>`, it.name, it.url, 'image');
      });
    } else if (v.submode === 'fl2va') {
      if (v.firstUrl) add('<Picture 1>', '首帧 · ' + v.firstName, v.firstUrl, 'image');
      if (v.lastUrl) add('<Picture 2>', '尾帧 · ' + v.lastName, v.lastUrl, 'image');
    } else if (v.singleUrl) {
      add('<Picture 1>', v.singleName, v.singleUrl, 'image');
    }
  } else if (id === 'bSwapEditPrompt' || id === 'pSwapCustomPrompt') {
    if (state.swap.roleUrl) add('<Picture 1>', state.swap.roleName || '角色图', state.swap.roleUrl, 'image');
    (state.swap.extraRefs || []).forEach((x, i) => add(`<Picture ${i + 2}>`, x.name, x.url, 'image'));
    if (state.swap.vidUrl) add('<Video 1>', state.swap.vidName || '原视频', '', 'video');
  } else if (id === 'bImgPrompt' || id === 'pImgPrompt') {
    (state.image.refs || []).forEach((x, i) => add(`<Picture ${i + 1}>`, x.name, x.url, 'image'));
  }
  return out;
}


export function hideRefPop() {
  const box = document.getElementById('refPop');
  if (box) box.classList.remove('show');
  refPopState.el = null; refPopState.items = []; refPopState.idx = 0;
}

export function renderRefPop() {
  const box = document.getElementById('refPop');
  if (!box || !refPopState.el) return;
  const items = refPopState.items;
  const head = items[0]?.off ? '' : '<div class="rh">插入素材引用 · ↑↓ 选择，Enter 确认，Esc 取消</div>';
  box.innerHTML = head + items.map((it, i) => {
    if (it.off) return `<div class="ri off"><span class="nm">${esc(it.name)}</span></div>`;
    const sw = it.url
      ? `<img src="${esc(it.url)}" alt="" />`
      : `<div class="swatch" style="min-width:26px;height:26px;padding:0 5px;font-size:10px;background:${it.kind === 'video' ? '#0EA5E9' : '#7C3AED'};">${it.kind === 'video' ? '视频' : '音频'}</div>`;
    return `<div class="ri${i === refPopState.idx ? ' on' : ''}" data-i="${i}">${sw}<span class="tg mono" data-i18n-skip>${esc(it.tag)}</span><span class="nm" data-i18n-skip>${esc(it.name)}</span></div>`;
  }).join('');
  box.classList.add('show');
  const r = refPopState.el.getBoundingClientRect();
  const bh = Math.min(box.offsetHeight || 160, 260);
  const bw = Math.min(box.offsetWidth || 320, 380);
  box.style.left = Math.round(Math.max(10, Math.min(r.left + 8, window.innerWidth - bw - 12))) + 'px';
  const below = r.bottom + 5;
  const topPos = (below + bh + 10 <= window.innerHeight) ? below : Math.max(64, r.top - bh - 5);
  box.style.top = Math.round(topPos) + 'px';
  box.querySelectorAll('.ri[data-i]').forEach(node => {
    node.addEventListener('mousedown', ev => { ev.preventDefault(); pickRefItem(Number(node.dataset.i)); });
  });
}

export function updateRefPop(ta) {
  const pos = ta.selectionStart ?? 0;
  const m = ta.value.slice(0, pos).match(/(^|[^\w@])@([^\s\n@]{0,20})$/u);
  if (!m) { hideRefPop(); return; }
  const at = pos - m[2].length - 1;
  const all = getRefCandidatesForInput(ta);
  const q = m[2].toLowerCase();
  let items = q ? all.filter(x => (x.tag + ' ' + x.name).toLowerCase().includes(q)) : all.slice();
  if (!all.length) items = [{ tag: '', name: '当前尚未上传参考素材，请先在上方添加图片或视频', url: '', off: true }];
  else if (!items.length) { hideRefPop(); return; }
  refPopState.el = ta; refPopState.at = at; refPopState.items = items; refPopState.idx = 0;
  renderRefPop();
}

export function pickRefItem(i) {
  const it = refPopState.items[i], ta = refPopState.el;
  if (!it || it.off || !ta) return;
  const at = refPopState.at, pos = ta.selectionStart ?? ta.value.length;
  const txt = ta.value.slice(0, at) + it.tag + ' ' + ta.value.slice(pos);
  hideRefPop();
  if (ta.id === 'bVidPrompt' || ta.id === 'pVidPrompt') syncVidField('prompt', txt);
  else if (ta.id === 'bSwapEditPrompt' || ta.id === 'pSwapCustomPrompt') syncSwapField('customPrompt', txt);
  else if (ta.id === 'bImgPrompt' || ta.id === 'pImgPrompt') syncImgField('prompt', txt);
  else ta.value = txt;
  ta.focus();
  const np = at + it.tag.length + 1;
  ta.setSelectionRange(np, np);
}

export function bindRefAutocomplete(ta) {
  if (!ta) return;
  ta.addEventListener('input', () => updateRefPop(ta));
  ta.addEventListener('click', () => updateRefPop(ta));
  ta.addEventListener('keydown', e => {
    const box = document.getElementById('refPop');
    if (!box?.classList.contains('show') || refPopState.el !== ta) return;
    if (refPopState.items[0]?.off) { if (e.key === 'Escape') { e.preventDefault(); hideRefPop(); } return; }
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      e.preventDefault();
      const n = refPopState.items.length;
      refPopState.idx = (refPopState.idx + (e.key === 'ArrowDown' ? 1 : n - 1)) % n;
      renderRefPop();
    } else if (e.key === 'Enter' || e.key === 'Tab') {
      e.preventDefault(); pickRefItem(refPopState.idx);
    } else if (e.key === 'Escape') {
      e.preventDefault(); hideRefPop();
    }
  });
  ta.addEventListener('blur', () => setTimeout(hideRefPop, 150));
}

export function previewBySrc(src, name) {
  if (!src) return;
  document.getElementById('imgLightboxImg').src = src;
  document.getElementById('imgLightboxName').textContent = name || '';
  document.getElementById('imgLightbox').classList.add('show');
}

export function thumbAttrs(url, name) {
  return `src="${esc(url)}" data-nm="${esc(name || '')}" onclick="event.stopPropagation();previewBySrc(this.src,this.dataset.nm)" title="点击查看大图"`;
}

export function closePreview() {
  const box = document.getElementById('imgLightbox');
  if (!box || !box.classList.contains('show')) return;
  box.classList.remove('show');
  document.getElementById('imgLightboxImg').src = '';
}

export function clearSwapRole() {
  state.swap.rolePath = ''; state.swap.roleUrl = ''; state.swap.roleName = '';
  renderSwapDrops();
  updateSwapPinsHint();
  schedulePreview();
}

export function renderSwapDrops() {
  const isEdit = state.swap.engine === 'viggle_edit';
  const hasRefmod = (state.swap.refmods || []).length > 0;
  const rHtml = state.swap.roleUrl
    ? `<img class="drop-thumb" ${thumbAttrs(state.swap.roleUrl, state.swap.roleName)} /><span class="drop-replace" onclick="event.stopPropagation();pickFile('swapRole')">更换</span><div style="display:flex;align-items:center;gap:6px;width:100%;justify-content:space-between;"><span style="font-size:12px;font-weight:600;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;" data-i18n-skip>${esc(state.swap.roleName)}</span><button type="button" class="btn btn-sm" onclick="event.stopPropagation();clearSwapRole()">清除</button></div>`
    : (isEdit
        ? `<div class="swatch" style="background:#2563EB;">关键帧</div><div style="font-size:13px;font-weight:600;">编辑参考图 #1${hasRefmod ? '（可选）' : ''}</div><div class="sub">${hasRefmod ? '已挂载 RefMod · 可留空直跑' : '修图后的关键帧'}</div>`
        : `<div class="swatch" style="background:#2563EB;" data-i18n-key="badge.character">角色</div><div style="font-size:13px;font-weight:600;">新角色照片${hasRefmod ? '（可选）' : ''}</div><div class="sub">${hasRefmod ? '已挂载 RefMod · 可留空直跑' : '正面全身 / 半身'}</div>`);
  const durStr = state.swap.vidMeta?.duration ? `${state.swap.vidMeta.width}×${state.swap.vidMeta.height} · ${state.swap.vidMeta.duration}s` : 'MP4 / MOV';
  const vHtml = state.swap.vidUrl
    ? `<video class="drop-thumb" src="${esc(state.swap.vidUrl)}" muted style="cursor:pointer;"></video><span class="drop-replace" onclick="event.stopPropagation();pickFile('swapVid')">更换</span><div style="font-size:12px;font-weight:600;max-width:100%;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;" data-i18n-skip>${esc(state.swap.vidName)}</div><div class="sub mono">${durStr}</div>`
    : `<div class="swatch" style="background:#0EA5E9;">视频</div><div style="font-size:13px;font-weight:600;">${isEdit ? '待编辑原视频' : '原动作视频'}</div><div class="sub">MP4 / MOV</div>`;
  ['bSwapRoleDrop', 'pSwapRoleDrop'].forEach(id => { const el = document.getElementById(id); if (el) { el.innerHTML = rHtml; el.classList.toggle('filled', !!state.swap.roleUrl); } });
  ['bSwapVidDrop', 'pSwapVidDrop'].forEach(id => { const el = document.getElementById(id); if (el) { el.innerHTML = vHtml; el.classList.toggle('filled', !!state.swap.vidUrl); } });
  updateStepSummaries();
}


export function reorderRefList(group, fromIdx, toIdx) {
  const map = {
    swapExtra: { list: () => state.swap.extraRefs, render: () => { renderSwapExtraList(); updateCli(); } },
    vidMulti: { list: () => state.video.multiItems, render: () => { renderVidMultiList(); updateCli(); } },
    imgRef: { list: () => state.image.refs, render: () => { renderImgRefList(); updateCli(); } },
    refmodDraft: { list: () => refmodDraftRefs, render: () => renderRefmodDraftList() },
  };
  const cfg = map[group];
  if (!cfg) return;
  const arr = cfg.list();
  if (!Array.isArray(arr) || fromIdx < 0 || toIdx < 0 || fromIdx >= arr.length || toIdx >= arr.length || fromIdx === toIdx) return;
  const [moved] = arr.splice(fromIdx, 1);
  arr.splice(toIdx, 0, moved);
  cfg.render();
}

export function attachRefReorderHandlers(containerIds, group) {
  for (const id of containerIds) {
    const el = document.getElementById(id);
    if (!el || el.dataset.dragBound === '1' || typeof el.addEventListener !== 'function') continue;
    el.dataset.dragBound = '1';
    el.addEventListener('dragstart', (e) => {
      const chip = e.target?.closest?.('.ref-chip[data-ref-idx]');
      if (!chip || chip.dataset.refGroup !== group) return;
      if (['INPUT', 'TEXTAREA', 'SELECT', 'BUTTON'].includes(e.target?.tagName || '')) {
        e.preventDefault();
        return;
      }
      const index = Number(chip.dataset.refIdx);
      if (Number.isNaN(index)) return;
      activeRefDrag = { group, index };
      chip.classList.add('dragging');
      if (e.dataTransfer) {
        e.dataTransfer.effectAllowed = 'move';
        e.dataTransfer.setData(TELA_REF_DRAG_MIME, JSON.stringify({ group, index }));
      }
    });
    el.addEventListener('dragover', (e) => {
      if (!activeRefDrag || activeRefDrag.group !== group) return;
      const chip = e.target?.closest?.('.ref-chip[data-ref-idx]');
      e.preventDefault();
      if (e.dataTransfer) e.dataTransfer.dropEffect = 'move';
      el.querySelectorAll('.ref-chip.drag-over').forEach(n => { if (n !== chip) n.classList.remove('drag-over'); });
      if (chip && chip.dataset.refGroup === group && Number(chip.dataset.refIdx) !== activeRefDrag.index) {
        chip.classList.add('drag-over');
      }
    });
    el.addEventListener('dragleave', (e) => {
      const chip = e.target?.closest?.('.ref-chip[data-ref-idx]');
      if (chip && !chip.contains(e.relatedTarget)) chip.classList.remove('drag-over');
    });
    el.addEventListener('drop', (e) => {
      if (!activeRefDrag || activeRefDrag.group !== group) return;
      e.preventDefault();
      e.stopPropagation();
      const chip = e.target?.closest?.('.ref-chip[data-ref-idx]');
      let fromIdx = activeRefDrag.index;
      try {
        const raw = e.dataTransfer?.getData(TELA_REF_DRAG_MIME);
        if (raw) {
          const parsed = JSON.parse(raw);
          if (parsed?.group === group && typeof parsed.index === 'number') fromIdx = parsed.index;
        }
      } catch {}
      const toIdx = chip ? Number(chip.dataset.refIdx) : -1;
      activeRefDrag = null;
      el.querySelectorAll('.ref-chip.dragging,.ref-chip.drag-over').forEach(n => n.classList.remove('dragging', 'drag-over'));
      if (!Number.isNaN(toIdx) && toIdx >= 0 && toIdx !== fromIdx) {
        reorderRefList(group, fromIdx, toIdx);
      }
    });
    el.addEventListener('dragend', () => {
      activeRefDrag = null;
      el.querySelectorAll('.ref-chip.dragging,.ref-chip.drag-over').forEach(n => n.classList.remove('dragging', 'drag-over'));
    });
  }
}

export function _refChipOrdHtml(group, i, len) {
  return len > 1
    ? `<span class="ref-ord-btns"><button type="button" class="btn btn-sm" style="padding:1px 5px;font-size:11px;" ${i === 0 ? 'disabled' : ''} onclick="event.stopPropagation();reorderRefList('${group}',${i},${i - 1})" title="上移">↑</button><button type="button" class="btn btn-sm" style="padding:1px 5px;font-size:11px;" ${i === len - 1 ? 'disabled' : ''} onclick="event.stopPropagation();reorderRefList('${group}',${i},${i + 1})" title="下移">↓</button></span>`
    : '';
}

export function renderSwapExtraList() {
  const isRemake = state.swap.engine === 'viggle_swap' || state.swap.engine === 'viggle_edit';
  const len = state.swap.extraRefs.length;
  const html = state.swap.extraRefs.map((x, i) => `
    <div class="ref-chip" draggable="true" data-ref-group="swapExtra" data-ref-idx="${i}" title="可拖动调整参考顺序">
      <div style="display:flex;align-items:center;gap:8px;min-width:0;">
        <span class="ref-drag-handle" data-i18n-skip>⋮⋮</span>
        <img ${thumbAttrs(x.url, x.name)} /><span class="badge b-blue mono">${isRemake ? 'Ref #' + (i + 2) : '&lt;Picture ' + (i + 2) + '&gt;'}</span>
        <span style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap;" data-i18n-skip>${esc(x.name)}</span>
      </div>
      <div style="display:flex;align-items:center;gap:4px;flex-shrink:0;">
        ${!isRemake ? `<select style="width:auto;min-width:66px;padding:2px 4px;font-size:11px;" onchange="setRefItemMod('swapExtra',${i},'sizeMode',this.value)"><option value="">Auto</option><option value="match"${x.sizeMode==='match'?' selected':''} data-i18n-skip>:match</option><option value="max"${x.sizeMode==='max'?' selected':''} data-i18n-skip>:max</option></select>` : ''}
        ${!isRemake ? `<button type="button" class="btn btn-sm${x.promptOnly?' btn-blue':''}" style="padding:1px 6px;font-size:11px;" title="纯语义读入提示词（不编码潜空间）" onclick="event.stopPropagation();toggleRefPromptOnly('swapExtra',${i})" data-i18n-skip>:prompt</button>` : ''}
        ${_refChipOrdHtml('swapExtra', i, len)}
        <button class="btn btn-sm" onclick="event.stopPropagation();state.swap.extraRefs.splice(${i},1);renderSwapExtraList();updateCli()">×</button>
      </div>
    </div>`).join('');
  ['bSwapExtraList', 'pSwapExtraList'].forEach(id => {
    const el = document.getElementById(id);
    if (el) el.innerHTML = html;
  });
  attachRefReorderHandlers(['bSwapExtraList', 'pSwapExtraList'], 'swapExtra');
  updateSwapPinsHint();
  updateStepSummaries();
}

export function _dropDimPill(meta) {
  return (meta && meta.probed && meta.width && meta.height)
    ? `<span class="drop-meta-pill">${meta.width}×${meta.height} · ${esc(meta.suggested_aspect || '')}</span>`
    : '';
}

export function renderVidDrops() {
  const sMeta = _dropDimPill(state.video.singleMeta);
  const sHtml = state.video.singleUrl
    ? `<img class="drop-thumb" ${thumbAttrs(state.video.singleUrl, state.video.singleName)} /><span class="drop-replace" onclick="event.stopPropagation();pickFile('vidSingle')">更换</span>${sMeta}<div style="display:flex;align-items:center;gap:8px;width:100%;justify-content:space-between;"><span style="font-size:12px;font-weight:600;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;" data-i18n-skip>${esc(state.video.singleName)}</span><button class="btn btn-sm" onclick="event.stopPropagation();state.video.singlePath='';state.video.singleUrl='';state.video.singleName='';state.video.singleMeta=null;renderVidDrops();updateCli()">清除</button></div>`
    : `<div style="font-size:13px;font-weight:600;">拖入一张首帧图（可选）</div><div class="sub">不传图就是纯文字生成有声视频</div>`;
  ['bVidRefDrop', 'pVidRefDrop'].forEach(id => { const el = document.getElementById(id); el.innerHTML = sHtml; el.classList.toggle('filled', !!state.video.singleUrl); });

  const renderFrameSlot = (ids, url, name, meta, kindKey, labelPrefix, emptyTitle, emptySub) => {
    const dimHtml = _dropDimPill(meta);
    const html = url
      ? `<img class="drop-thumb" ${thumbAttrs(url, name)} /><span class="drop-replace" onclick="event.stopPropagation();pickFile('${kindKey === 'first' ? 'vidFirst' : 'vidLast'}')">更换</span>${dimHtml}<div style="display:flex;align-items:center;gap:6px;width:100%;justify-content:space-between;"><span style="font-size:11.5px;font-weight:600;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;"><span>${labelPrefix}</span><span data-i18n-skip>: </span><span data-i18n-skip>${esc(name)}</span></span><button type="button" class="btn btn-sm" onclick="event.stopPropagation();clearVidFrame('${kindKey}')">清除</button></div>`
      : `<div style="font-weight:600;">${emptyTitle}</div><div class="sub">${emptySub}</div>`;
    ids.forEach(id => {
      const el = document.getElementById(id);
      if (el) { el.innerHTML = html; el.classList.toggle('filled', !!url); }
    });
  };
  renderFrameSlot(['bVidFirstDrop', 'pVidFirstDrop'], state.video.firstUrl, state.video.firstName, state.video.firstMeta, 'first', '首帧', '起始首帧图', '画面起点');
  renderFrameSlot(['bVidLastDrop', 'pVidLastDrop'], state.video.lastUrl, state.video.lastName, state.video.lastMeta, 'last', '尾帧', '结束尾帧图', '画面终点');
  renderFrameSlot(['bShotFirstDrop', 'pShotFirstDrop'], state.video.firstUrl, state.video.firstName, state.video.firstMeta, 'first', '首帧', '开场起步首帧', '可选 · 默认接力起点');
  renderFrameSlot(['bShotLastDrop', 'pShotLastDrop'], state.video.lastUrl, state.video.lastName, state.video.lastMeta, 'last', '尾帧', '最终收尾尾帧', '可选 · 末镜收尾图');
  renderShotsGlobalRefs();
  refreshCompatibilitySelects();
  updateStepSummaries();
}

export function renderShotsGlobalRefs() {
  const list = Array.isArray(state.video.shotsRefs) ? state.video.shotsRefs : [];
  const html = list.map((it, idx) => {
    const thumb = it.url ? `<img ${thumbAttrs(it.url, it.name)} />` : `<div class="swatch" style="background:#0EA5E9;">图</div>`;
    return `<div class="ref-chip">
      <div style="display:flex;align-items:center;gap:7px;min-width:0;">${thumb}<span class="badge b-blue mono">&lt;Picture ${idx + 1}&gt;</span><span style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap;" data-i18n-skip>${esc(it.name || _shotBaseName(it.path))}</span></div>
      <button type="button" class="btn btn-sm" onclick="event.stopPropagation();removeShotsGlobalRef(${idx})">×</button>
    </div>`;
  }).join('');
  ['bShotsGlobalRefsList', 'pShotsGlobalRefsList'].forEach(id => {
    const el = document.getElementById(id);
    if (!el) return;
    el.innerHTML = html;
    el.classList?.toggle('hidden', list.length === 0);
  });
}

export function removeShotsGlobalRef(idx) {
  if (!Array.isArray(state.video.shotsRefs)) return;
  state.video.shotsRefs.splice(idx, 1);
  renderShotsGlobalRefs();
  refreshCompatibilitySelects();
  schedulePreview();
}

export function removeShotRef(shotIdx, refIdx) {
  const sh = (state.video.shots || [])[shotIdx];
  if (!sh || !Array.isArray(sh.ref)) return;
  sh.ref.splice(refIdx, 1);
  if (Array.isArray(sh.refMeta)) sh.refMeta.splice(refIdx, 1);
  renderShotCards();
  refreshCompatibilitySelects();
  schedulePreview();
}

export function clearVidFrame(kindKey) {
  if (kindKey === 'first') {
    state.video.firstPath = ''; state.video.firstUrl = ''; state.video.firstName = ''; state.video.firstMeta = null;
  } else {
    state.video.lastPath = ''; state.video.lastUrl = ''; state.video.lastName = ''; state.video.lastMeta = null;
  }
  renderVidDrops();
  if (state.video.submode === 'shots') renderShotCards();
  updateCli();
}

export function renderVidMultiList() {
  let pIdx = 0, vIdx = 0, aIdx = 0;
  const len = state.video.multiItems.length;
  const html = state.video.multiItems.map((it, idx) => {
    let tag = '';
    if (it.media_type === 'video') tag = `<Video ${++vIdx}>`;
    else if (it.media_type === 'audio') tag = `<Audio ${++aIdx}>`;
    else tag = `<Picture ${++pIdx}>`;
    const isAud = it.media_type === 'audio';
    const isImg = !isAud && it.media_type !== 'video';
    const thumb = it.media_type === 'image' ? `<img ${thumbAttrs(it.url, it.name)} />` : `<div class="swatch" style="background:${it.media_type==='video'?'#0EA5E9':'#7C3AED'};">${it.media_type==='video'?'视频':'音频'}</div>`;
    return `<div class="ref-chip" draggable="true" data-ref-group="vidMulti" data-ref-idx="${idx}" title="可拖动调整参考顺序">
      <div style="display:flex;align-items:center;gap:8px;min-width:0;"><span class="ref-drag-handle" data-i18n-skip>⋮⋮</span>${thumb}<span class="badge b-blue mono">${esc(tag)}</span><span style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap;" data-i18n-skip>${esc(it.name)}</span></div>
      <div style="display:flex;align-items:center;gap:4px;flex-shrink:0;">
        ${isImg ? `<select style="width:auto;min-width:66px;padding:2px 4px;font-size:11px;" onchange="setRefItemMod('vidMulti',${idx},'sizeMode',this.value)"><option value="">Auto</option><option value="match"${it.sizeMode==='match'?' selected':''} data-i18n-skip>:match</option><option value="max"${it.sizeMode==='max'?' selected':''} data-i18n-skip>:max</option></select>` : ''}
        ${!isAud ? `<button type="button" class="btn btn-sm${it.promptOnly?' btn-blue':''}" style="padding:1px 6px;font-size:11px;" title="纯语义读入提示词（不编码潜空间）" onclick="event.stopPropagation();toggleRefPromptOnly('vidMulti',${idx})" data-i18n-skip>:prompt</button>` : ''}
        ${_refChipOrdHtml('vidMulti', idx, len)}
        <button class="btn btn-sm" onclick="event.stopPropagation();state.video.multiItems.splice(${idx},1);renderVidMultiList();updateCli()">×</button>
      </div>
    </div>`;
  }).join('');
  document.getElementById('bVidMultiList').innerHTML = html;
  document.getElementById('pVidMultiList').innerHTML = html;
  attachRefReorderHandlers(['bVidMultiList', 'pVidMultiList'], 'vidMulti');
  updateStepSummaries();
}

export function renderImgRefList() {
  const len = state.image.refs.length;
  const html = state.image.refs.map((x, i) => `
    <div class="ref-chip" draggable="true" data-ref-group="imgRef" data-ref-idx="${i}" title="可拖动调整参考顺序">
      <div style="display:flex;align-items:center;gap:8px;min-width:0;">
        <span class="ref-drag-handle" data-i18n-skip>⋮⋮</span>
        <img ${thumbAttrs(x.url, x.name)} /><span class="badge b-blue mono">&lt;Picture ${i+1}&gt;</span>
        <span style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap;" data-i18n-skip>${esc(x.name)}</span>
      </div>
      <div style="display:flex;align-items:center;gap:4px;flex-shrink:0;">
        <select style="width:auto;min-width:66px;padding:2px 4px;font-size:11px;" onchange="setRefItemMod('imgRef',${i},'sizeMode',this.value)"><option value="">Auto</option><option value="match"${x.sizeMode==='match'?' selected':''} data-i18n-skip>:match</option><option value="max"${x.sizeMode==='max'?' selected':''} data-i18n-skip>:max</option></select>
        <button type="button" class="btn btn-sm${x.promptOnly?' btn-blue':''}" style="padding:1px 6px;font-size:11px;" title="纯语义读入提示词（不编码潜空间）" onclick="event.stopPropagation();toggleRefPromptOnly('imgRef',${i})" data-i18n-skip>:prompt</button>
        ${_refChipOrdHtml('imgRef', i, len)}
        <button class="btn btn-sm" onclick="event.stopPropagation();state.image.refs.splice(${i},1);renderImgRefList();updateCli()">×</button>
      </div>
    </div>`).join('');
  document.getElementById('bImgRefList').innerHTML = html;
  document.getElementById('pImgRefList').innerHTML = html;
  attachRefReorderHandlers(['bImgRefList', 'pImgRefList'], 'imgRef');
  updateStepSummaries();
}

export function syncInpaintField(kind, field, val) {
  const st = state[kind];
  if (!st) return;
  if (field === 'denoise') st.denoise = Math.max(0.05, Math.min(1.0, Number(val) || 0.75));
  else if (field === 'maskGrow') st.maskGrow = Math.max(0, Math.min(128, Math.round(Number(val) || 0)));
  else if (field === 'maskFeather') st.maskFeather = Math.max(0, Math.min(128, Math.round(Number(val) || 0)));
  else if (field === 'maskInvert') st.maskInvert = !!val;
  else if (field === 'facefix') st.facefix = !!val;
  else if (field === 'diffDiffusion') st.diffDiffusion = val || 'auto';

  const px = kind === 'video' ? ['bv', 'pv'] : ['bi', 'pi'];
  px.forEach(p => {
    const syncNum = (s, v) => { const el = document.getElementById(p + s); if (el && document.activeElement !== el) el.value = String(v); };
    const syncChk = (s, v) => { const el = document.getElementById(p + s); if (el) el.checked = !!v; };
    syncNum('Denoise', st.denoise);
    syncNum('MaskGrow', st.maskGrow);
    syncNum('MaskFeather', st.maskFeather);
    syncChk('MaskInv', st.maskInvert);
    syncChk('Facefix', st.facefix);
    const ddEl = document.getElementById(p + 'DiffDiff');
    if (ddEl) ddEl.value = st.diffDiffusion || 'auto';
  });
  schedulePreview();
}

export function renderInpaintDrops(kind) {
  const st = state[kind];
  if (!st) return;
  const isVid = kind === 'video';
  const cIds = isVid ? ['bVidCanvasDrop', 'pVidCanvasDrop'] : ['bImgCanvasDrop', 'pImgCanvasDrop'];
  const mIds = isVid ? ['bVidMaskDrop', 'pVidMaskDrop'] : ['bImgMaskDrop', 'pImgMaskDrop'];
  const cHtml = st.canvasUrl
    ? `${isVid && st.canvasName.match(/\.(mp4|mov|mkv|webm)$/i) ? `<video class="drop-thumb" src="${esc(st.canvasUrl)}" muted></video>` : `<img class="drop-thumb" ${thumbAttrs(st.canvasUrl, st.canvasName)} />`}<span class="drop-replace" onclick="event.stopPropagation();pickFile('${isVid ? 'vidCanvas' : 'imgCanvas'}')">更换</span><div style="display:flex;gap:6px;width:100%;justify-content:space-between;align-items:center;"><span style="font-size:12px;font-weight:600;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;" data-i18n-skip>${esc(st.canvasName)}</span><button type="button" class="btn btn-sm" onclick="event.stopPropagation();state['${kind}'].canvasPath='';state['${kind}'].canvasUrl='';state['${kind}'].canvasName='';renderInpaintDrops('${kind}');schedulePreview()">清除</button></div>`
    : `<div style="font-weight:600;">${isVid ? '原视频底板 (--canvas)' : '待修改底图 (--canvas)'}</div><div class="sub">${isVid ? '自动保留原视频音轨' : 'PNG / JPG'}</div>`;
  const mHtml = st.maskUrl
    ? `${st.maskName.match(/\.(mp4|mov|mkv|webm)$/i) ? `<video class="drop-thumb" src="${esc(st.maskUrl)}" muted></video>` : `<img class="drop-thumb" ${thumbAttrs(st.maskUrl, st.maskName)} />`}<span class="drop-replace" onclick="event.stopPropagation();pickFile('${isVid ? 'vidMask' : 'imgMask'}')">更换</span><div style="display:flex;gap:6px;width:100%;justify-content:space-between;align-items:center;"><span style="font-size:11.5px;font-weight:600;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;" data-i18n-skip>${esc(st.maskName)}</span><button type="button" class="btn btn-sm" onclick="event.stopPropagation();state['${kind}'].maskPath='';state['${kind}'].maskUrl='';state['${kind}'].maskName='';renderInpaintDrops('${kind}');schedulePreview()">清除</button></div>`
    : `<div style="font-weight:600;">黑白遮罩 (--mask)</div><div class="sub">白=重绘 · 黑=保留</div>`;
  cIds.forEach(id => { const el = document.getElementById(id); if (el) { el.innerHTML = cHtml; el.classList.toggle('filled', !!st.canvasUrl); } });
  mIds.forEach(id => { const el = document.getElementById(id); if (el) { el.innerHTML = mHtml; el.classList.toggle('filled', !!st.maskUrl); } });
}

export function addRefmodFromSelect(kind, selId) {
  const sel = document.getElementById(selId);
  const name = (sel?.value || '').trim();
  if (!name) return toast('请先选择或新建 RefMod 模块');
  const list = state[kind]?.refmods || [];
  if (list.some(x => x.name === name)) return toast('该 RefMod 已挂载');
  list.push({ name, strength: 1.0, copies: 1 });
  renderRefmodLists(kind);
  schedulePreview();
}

export function _normalizeRefmodItems(list) {
  if (!Array.isArray(list)) return [];
  return list.map(rm => {
    if (rm && typeof rm === 'object') {
      const parsedSt = Number(rm.strength);
      return {
        name: String(rm.name || '').trim(),
        strength: Number.isFinite(parsedSt) ? Math.max(0, Math.min(1, parsedSt)) : 1.0,
        copies: Math.max(1, Number(rm.copies) || 1)
      };
    }
    const p = _parseShotRefmodItem(rm);
    return { name: p.name, strength: p.strength, copies: 1 };
  }).filter(rm => rm.name);
}

export function setGlobalRefmodStrength(kind, idx, rawVal) {
  const list = state[kind]?.refmods || [];
  if (!list[idx]) return;
  const st = Math.max(0, Math.min(1, numOr(rawVal, 1.0)));
  list[idx].strength = st;
  const map = { swap: ['bsRefmodList', 'psRefmodList'], video: ['bvRefmodList', 'pvRefmodList'], image: ['biRefmodList', 'piRefmodList'] };
  (map[kind] || []).forEach(cid => {
    const inp = document.getElementById(cid)?.querySelectorAll('.rm-str-inp')[idx];
    if (inp && document.activeElement !== inp) inp.value = String(st);
  });
  schedulePreview();
}

export function renderRefmodLists(kind) {
  state[kind].refmods = _normalizeRefmodItems(state[kind]?.refmods || []);
  const list = state[kind].refmods;
  const html = list.map((rm, idx) => `
    <span class="pill active">
      <span class="mono" data-i18n-skip>${esc(rm.name)}</span>
      <input type="number" class="mono rm-str-inp" value="${rm.strength ?? 1.0}" min="0" max="1" step="0.1" title="权重强度 (0~1)" onchange="setGlobalRefmodStrength('${kind}',${idx},this.value)" />
      <span class="pill-del" onclick="state['${kind}'].refmods.splice(${idx},1);renderRefmodLists('${kind}');schedulePreview()">×</span>
    </span>`).join('');
  const map = { swap: ['bsRefmodList', 'psRefmodList'], video: ['bvRefmodList', 'pvRefmodList'], image: ['biRefmodList', 'piRefmodList'] };
  (map[kind] || []).forEach(id => { const el = document.getElementById(id); if (el) el.innerHTML = html; });
  if (kind === 'swap') renderSwapDrops();
}

export function _shotBaseName(p) {
  const s = String(p || '').trim();
  const pos = Math.max(s.lastIndexOf('/'), s.lastIndexOf('\\'));
  return pos >= 0 ? s.slice(pos + 1) : s;
}

export function _parseShotRefmodItem(raw) {
  const s = String(raw || '').trim();
  const idx = s.lastIndexOf(':');
  if (idx > 0 && idx > s.lastIndexOf('/') && idx > s.lastIndexOf('\\')) {
    const val = Number(s.slice(idx + 1));
    if (!Number.isNaN(val)) return { name: s.slice(0, idx), strength: Math.max(0, Math.min(1, val)) };
  }
  return { name: s, strength: 1.0 };
}

export function clearShotFrame(idx, slot) {
  const sh = (state.video.shots || [])[idx];
  if (!sh) return;
  if (slot === 'first') {
    sh.first_frame = ''; sh.first_url = ''; sh.first_name = '';
  } else {
    sh.last_frame = ''; sh.last_url = ''; sh.last_name = '';
  }
  renderShotCards();
  updateStepSummaries();
  updateCli();
}

export function addShotRefmod(idx, val) {
  if (!val) return;
  if (val === '__NEW__') { openRefmodModal('video'); return; }
  const sh = (state.video.shots || [])[idx];
  if (!sh) return;
  const list = Array.isArray(sh.refmod) ? [...sh.refmod] : (sh.refmod ? [String(sh.refmod)] : []);
  if (list.some(x => _parseShotRefmodItem(x).name === val)) return toast('该 RefMod 已挂载');
  list.push(val);
  sh.refmod = list;
  renderShotCards();
  updateCli();
}

export function setShotRefmodStrength(idx, rmIdx, rawVal) {
  const sh = (state.video.shots || [])[idx];
  if (!sh) return;
  if (!Array.isArray(sh.refmod)) {
    sh.refmod = sh.refmod ? String(sh.refmod).split(',').map(s => s.trim()).filter(Boolean) : [];
  }
  if (sh.refmod[rmIdx] == null) return;
  const parsed = _parseShotRefmodItem(sh.refmod[rmIdx]);
  const st = Math.max(0, Math.min(1, numOr(rawVal, 1.0)));
  sh.refmod[rmIdx] = Math.abs(st - 1.0) < 1e-6 ? parsed.name : `${parsed.name}:${st}`;
  ['bVidShotsList', 'pVidShotsList'].forEach(cid => {
    const card = document.getElementById(cid)?.querySelectorAll?.('.shot-card')?.[idx];
    const inp = card?.querySelectorAll?.('.rm-str-inp')?.[rmIdx];
    if (inp && document.activeElement !== inp) inp.value = String(st);
  });
  updateCli();
}

export function syncShotField(idx, field, val) {
  const sh = (state.video.shots || [])[idx];
  if (!sh) return;
  if (field === 'prompt') sh.prompt = String(val || '');
  else if (field === 'seconds') sh.seconds = Math.max(1, Number(val) || 5);
  else if (field === 'chain') sh.chain = !!val;
  ['bVidShotsList', 'pVidShotsList'].forEach(cid => {
    const card = document.getElementById(cid)?.querySelectorAll?.('.shot-card')?.[idx];
    if (!card) return;
    if (field === 'prompt') {
      const ta = card.querySelector('textarea');
      if (ta && document.activeElement !== ta) ta.value = sh.prompt;
    } else if (field === 'seconds') {
      const secInp = card.querySelector('.shot-sec-inp');
      if (secInp && document.activeElement !== secInp) secInp.value = String(sh.seconds);
    } else if (field === 'chain') {
      const chk = card.querySelector('input[type="checkbox"]');
      if (chk && !chk.disabled) chk.checked = !!sh.chain;
    }
  });
  schedulePreview();
}

export function removeShotRefmod(idx, rmIdx) {
  const sh = (state.video.shots || [])[idx];
  if (!sh) return;
  if (!Array.isArray(sh.refmod)) {
    sh.refmod = sh.refmod ? String(sh.refmod).split(',').map(s => s.trim()).filter(Boolean) : [];
  }
  if (rmIdx < 0 || rmIdx >= sh.refmod.length) return;
  sh.refmod.splice(rmIdx, 1);
  renderShotCards();
  updateCli();
}

export function deleteSelectedRefmod(selId) {
  const sel = document.getElementById(selId);
  const name = (sel?.value || '').trim();
  if (!name) return toast('请先在下拉框中选择要删除的 RefMod');
  deleteRefmodByName(name);
}

export async function deleteRefmodByName(rawName) {
  const stem = _parseShotRefmodItem(rawName).name;
  if (!stem) return;
  if (!confirm(I18n.text(`确定从磁盘永久删除 RefMod 模块「${I18n.protect(stem)}」？删除后需要重新编译才可使用。`))) return;
  try {
    await callApiJson('/api/refmods/' + encodeURIComponent(stem), { method: 'DELETE' });
    ['swap', 'video', 'image'].forEach(k => {
      if (state[k]?.refmods) {
        state[k].refmods = state[k].refmods.filter(x => String(x.name || '').toLowerCase() !== stem.toLowerCase());
      }
    });
    (state.video.shots || []).forEach(sh => {
      if (!sh) return;
      if (Array.isArray(sh.refmod)) {
        sh.refmod = sh.refmod.filter(x => _parseShotRefmodItem(x).name.toLowerCase() !== stem.toLowerCase());
      } else if (typeof sh.refmod === 'string' && _parseShotRefmodItem(sh.refmod).name.toLowerCase() === stem.toLowerCase()) {
        sh.refmod = [];
      }
    });
    ['swap', 'video', 'image'].forEach(k => renderRefmodLists(k));
    if (state.video.submode === 'shots') renderShotCards();
    await loadStatus();
    renderRefmodModalExisting();
    schedulePreview();
    toast(`已从磁盘删除 RefMod：${stem}`);
  } catch (err) {
    toast(err.message);
  }
}

export function renderRefmodModalExisting() {
  const box = document.getElementById('rmExistingList');
  if (!box) return;
  const rms = appStatus?.models?.available_refmods || [];
  if (!rms.length) {
    box.innerHTML = '<div class="sub">暂无已编译的 RefMod 文件</div>';
    return;
  }
  box.innerHTML = rms.map(r => `
    <div class="rm-mgr-row">
      <div style="min-width:0;display:flex;align-items:center;gap:7px;">
        <span class="mono" style="font-weight:600;" data-i18n-skip>${esc(r.name)}</span>
        <span class="badge b-blue">${esc(r.concept || 'latent')}</span>
        <span class="sub mono">${r.size_mb}M${r.from_fallback ? ' · 只读' : ''}</span>
      </div>
      ${r.from_fallback ? '<span class="sub">外部只读</span>' : `<button type="button" class="btn btn-sm" style="color:var(--red);" onclick="deleteRefmodByName('${esc(r.name)}')">删除文件</button>`}
    </div>`).join('');
}

export function renderShotCards() {
  const shots = state.video.shots || [];
  const sm = state.video.shotsMode === 'refmod' ? 'refmod' : 'frames';
  const availRms = appStatus?.models?.available_refmods || [];
  const rmOptsHtml = `<option value="">挂已有 RefMod...</option>`
    + availRms.map(r => `<option value="${esc(r.name)}" data-i18n-skip>${esc(r.name)} (${r.concept || 'latent'})</option>`).join('');

  const html = shots.map((sh, i) => {
    const hasFirst = !!(sh.first_frame || '').trim();
    const hasLast = !!(sh.last_frame || '').trim();
    const firstName = sh.first_name || _shotBaseName(sh.first_frame);
    const lastName = sh.last_name || _shotBaseName(sh.last_frame);
    const firstThumb = sh.first_url || '';
    const lastThumb = sh.last_url || '';
    const shotRms = Array.isArray(sh.refmod) ? sh.refmod : (sh.refmod ? [String(sh.refmod)] : []);

    let hdCtrl = '';
    let ftHtml = '';
    let pillsHtml = '';

    if (sm === 'refmod') {
      hdCtrl = i === 0
        ? `<span class="badge b-blue">场景打包起步</span>`
        : `<label style="font-weight:400;display:flex;align-items:center;gap:4px;cursor:pointer;"><input type="checkbox" ${sh.chain !== false ? 'checked' : ''} onchange="syncShotField(${i},'chain',this.checked)" /> 承接上一镜</label>`;
      ftHtml = `
        <div class="drop shot-refmod-build" onclick="pickFile('shotRefmod:${i}')">+ 选多张图做成 RefMod</div>
        <select class="shot-rm-sel" onchange="addShotRefmod(${i},this.value);this.value=''">${rmOptsHtml}</select>`;
      if (shotRms.length) {
        pillsHtml = `<div class="pill-row">${shotRms.map((raw, rIdx) => {
          const rm = _parseShotRefmodItem(raw);
          return `<span class="pill active"><span class="mono" data-i18n-skip>${esc(rm.name)}</span><input type="number" class="mono rm-str-inp" value="${rm.strength}" min="0" max="1" step="0.1" title="权重强度 (0~1)" onchange="setShotRefmodStrength(${i},${rIdx},this.value)" /><span class="pill-del" onclick="removeShotRefmod(${i},${rIdx})">×</span></span>`;
        }).join('')}</div>`;
      }
    } else {
      hdCtrl = i === 0
        ? `<span class="badge ${hasFirst || state.video.firstPath ? 'b-blue' : ''}">${hasFirst ? '本镜已传首帧' : (state.video.firstPath ? '用顶部首帧起步' : '文字/首帧起手')}</span>`
        : `<label style="font-weight:400;display:flex;align-items:center;gap:4px;cursor:pointer;"><input type="checkbox" ${!hasFirst && sh.chain !== false ? 'checked' : ''} ${hasFirst ? 'disabled' : ''} onchange="syncShotField(${i},'chain',this.checked)" /> ${hasFirst ? '已定本镜首帧' : '承接上一镜'}</label>`;
      const firstDrop = hasFirst
        ? `<div class="drop shot-mini-drop filled" onclick="pickFile('shotFirst:${i}')">${firstThumb ? `<img ${thumbAttrs(firstThumb, firstName)} />` : ''}<span class="shot-mini-txt"><span>首帧</span><span class="shot-mini-sep" data-i18n-skip>:</span><span class="shot-mini-name" data-i18n-skip title="${esc(firstName)}">${esc(firstName)}</span></span><button type="button" class="shot-mini-clr" onclick="event.stopPropagation();clearShotFrame(${i},'first')" title="清除">×</button></div>`
        : `<div class="drop shot-mini-drop" onclick="pickFile('shotFirst:${i}')">+ 首帧</div>`;
      const lastDrop = hasLast
        ? `<div class="drop shot-mini-drop filled" onclick="pickFile('shotLast:${i}')">${lastThumb ? `<img ${thumbAttrs(lastThumb, lastName)} />` : ''}<span class="shot-mini-txt"><span>尾帧</span><span class="shot-mini-sep" data-i18n-skip>:</span><span class="shot-mini-name" data-i18n-skip title="${esc(lastName)}">${esc(lastName)}</span></span><button type="button" class="shot-mini-clr" onclick="event.stopPropagation();clearShotFrame(${i},'last')" title="清除">×</button></div>`
        : `<div class="drop shot-mini-drop" onclick="pickFile('shotLast:${i}')">+ 尾帧</div>`;
      ftHtml = `${firstDrop}${lastDrop}`;
    }
    const prevClip = i > 0 ? shots[i - 1] : null;
    const canChainPrev = !!(sm !== 'refmod' && i > 0 && prevClip && prevClip.clip_rel);
    const clipBadge = sh.clip_rel
      ? `<span class="badge b-green" title="${esc(sh.clip_name || sh.clip_rel)}">已出片</span>`
      : '';
    const shotOpsHtml = `
      <div style="display:flex;gap:5px;align-items:center;flex-wrap:wrap;margin-top:5px;">
        <button type="button" class="btn btn-sm btn-blue" onclick="renderSingleShot(${i})">${sh.clip_rel ? '重抽本镜' : '单抽本镜'}</button>
        ${canChainPrev ? `<button type="button" class="btn btn-sm" onclick="chainPrevShotLastFrame(${i})">接上镜尾帧</button>` : ''}
        ${clipBadge}
      </div>`;
    const shotRefs = Array.isArray(sh.ref) ? sh.ref : (typeof sh.ref === 'string' && sh.ref.trim() ? [sh.ref.trim()] : []);
    const shotRefMetas = Array.isArray(sh.refMeta) ? sh.refMeta : [];
    const shotRefStripHtml = `
      <div class="shot-ref-strip">
        <button type="button" class="btn btn-sm" onclick="pickFile('shotRef:${i}')">+ 本镜参考图</button>
        ${shotRefs.map((rp, rIdx) => {
          const rm = shotRefMetas[rIdx] || {};
          const nm = rm.name || _shotBaseName(rp);
          const u = rm.url || '';
          return `<span class="shot-ref-pill">${u ? `<img ${thumbAttrs(u, nm)} />` : ''}<span class="sr-nm" data-i18n-skip title="${esc(nm)}">${esc(nm)}</span><button type="button" class="shot-mini-clr" onclick="event.stopPropagation();removeShotRef(${i},${rIdx})" title="移除参考图">×</button></span>`;
        }).join('')}
      </div>`;

    return `
    <div class="shot-card">
      <div class="shot-card-hd">
        <span class="shot-idx"><span>镜头</span><span class="mono" data-i18n-skip>${i + 1}</span></span>
        <div style="display:flex;gap:8px;align-items:center;">
          <label style="font-weight:400;display:flex;align-items:center;gap:4px;"><input type="number" class="mono shot-sec-inp" value="${sh.seconds ?? 5}" min="1" max="30" step="0.5" style="width:54px;padding:3px 5px;" oninput="syncShotField(${i},'seconds',this.value)" />s</label>
          ${hdCtrl}
          <button type="button" class="btn btn-sm prompt-exp-btn" onclick="openShotPromptExpand(${i},this)" title="放大编辑本镜提示词">⤢ 放大</button>
          ${shots.length > 1 ? `<button type="button" class="btn btn-sm" onclick="state.video.shots.splice(${i},1);renderShotCards();updateStepSummaries();schedulePreview()">×</button>` : ''}
        </div>
      </div>
      <textarea rows="2" placeholder="描述第 ${i + 1} 镜画面、运镜、动作与声景..." oninput="syncShotField(${i},'prompt',this.value)">${esc(sh.prompt || '')}</textarea>
      <div class="shot-card-ft">${ftHtml}</div>
      ${shotRefStripHtml}
      ${pillsHtml}
      ${shotOpsHtml}
    </div>`;
  }).join('');
  ['bVidShotsList', 'pVidShotsList'].forEach(id => { const el = document.getElementById(id); if (el) el.innerHTML = html; });
  const readyClips = shots.filter(sh => sh && sh.clip_path).length;
  ['bBtnConcatShots', 'pBtnConcatShots'].forEach(id => {
    const btn = document.getElementById(id);
    if (!btn) return;
    btn.classList.toggle('hidden', readyClips < 2);
    if (readyClips >= 2) btn.textContent = `拼接已出分镜 (${readyClips})`;
  });
}

export async function chainPrevShotLastFrame(idx) {
  const prev = (state.video.shots || [])[idx - 1];
  const target = (state.video.shots || [])[idx];
  if (!target || !prev || !prev.clip_rel) return toast('上一镜尚未单独成片，无法提取尾帧');
  try {
    toast(`正在提取第 ${idx} 镜尾帧...`);
    const res = await callApiJson('/api/extract-last-frame', {
      method: 'POST',
      body: JSON.stringify({ kind: 'video', rel: prev.clip_rel, name: prev.clip_name || prev.clip_rel }),
    });
    target.first_frame = res.path;
    target.first_url = res.url;
    target.first_name = res.name;
    renderShotCards();
    schedulePreview(true);
    toast(`已提取第 ${idx} 镜尾帧并设为第 ${idx + 1} 镜首帧`);
  } catch (err) {
    toast(err.message);
  }
}

export async function renderSingleShot(idx) {
  const sh = (state.video.shots || [])[idx];
  if (!sh) return;
  const sm = state.video.shotsMode === 'refmod' ? 'refmod' : 'frames';
  const fPath = String(sh.first_frame || (idx === 0 ? state.video.firstPath : '') || '').trim();
  const lPath = String(sh.last_frame || '').trim();
  const shotRms = Array.isArray(sh.refmod) ? sh.refmod : (sh.refmod ? [String(sh.refmod)] : []);
  if (!(sh.prompt || '').trim() && !fPath && !lPath && !shotRms.length) {
    return toast(`请先填写第 ${idx + 1} 镜的提示词或上传首尾帧`);
  }
  const prevSub = state.video.submode;
  const basePayload = buildTaskPayload(true);
  let targetSub = 'standard';
  if (sm !== 'refmod' && (fPath || lPath)) targetSub = 'fl2va';
  const mergedRefmods = sm === 'refmod'
    ? _normalizeRefmodItems([...(basePayload.refmods || []), ...shotRms])
    : [];
  const shotPayload = {
    ...basePayload,
    video_submode: targetSub,
    prompt: String(sh.prompt || '').trim(),
    seconds: Number(sh.seconds) || 5,
    first_frame: targetSub === 'fl2va' ? fPath : '',
    last_frame: targetSub === 'fl2va' ? lPath : '',
    ref_image: (targetSub === 'standard' && fPath) ? fPath : '',
    refmods: mergedRefmods,
    shots: [],
    shots_split_export: false,
    batch_count: 1,
    checkpoint: (basePayload.checkpoint && basePayload.checkpoint !== 'auto') ? basePayload.checkpoint : 'auto',
    lora: sh.lora || basePayload.lora,
    sampler: sh.sampler || basePayload.sampler,
    steps: (sh.steps != null && String(sh.steps).trim() !== '') ? Math.round(Number(sh.steps)) : basePayload.steps,
    cfg: (sh.cfg != null && String(sh.cfg).trim() !== '') ? Number(sh.cfg) : basePayload.cfg,
    knots: sh.knots || basePayload.knots,
    shift: sh.shift || basePayload.shift,
    seed: (sh.seed != null && String(sh.seed).trim() !== '') ? Math.round(Number(sh.seed)) : basePayload.seed,
    prompt_neg: sh.prompt_neg || basePayload.prompt_neg,
    out_name: basePayload.out_name ? `${basePayload.out_name}_shot${idx + 1}` : '',
  };
  if (targetSub === 'fl2va' && shotPayload.checkpoint.toLowerCase().includes('ref2v')) {
    shotPayload.checkpoint = 'auto';
  }
  try {
    const pre = await callApiJson('/api/preview-cmd', {
      method: 'POST',
      body: JSON.stringify({ task: 'video', mode, fresh: true, params: shotPayload }),
    });
    if (pre.has_errors) {
      renderConflictsAndVram(pre);
      return toast(pre.conflicts?.find(c => c.severity === 'error')?.message || '单镜参数存在冲突');
    }
    const wasBusy = !!(queueSnap?.active || appStatus?.task?.running || (!queueSnap?.paused && (queueSnap?.pending_count || 0) > 0));
    pendingSingleShotIdx = idx;
    const res = await callApiJson('/api/generate/video', { method: 'POST', body: JSON.stringify(shotPayload) });
    if (res?.queue) applyQueueSnapshot(res.queue);
    if (!sseSource) callStartTaskWatch(wasBusy);
    toast(`已加入单镜渲染：镜头 ${idx + 1}`);
  } catch (err) {
    pendingSingleShotIdx = -1;
    toast(err.message);
  }
  state.video.submode = prevSub;
}

export async function concatRenderedShots() {
  const ready = (state.video.shots || []).filter(sh => sh && sh.clip_path);
  if (ready.length < 2) return toast('至少需要 2 个已单独出片的镜头才能拼接');
  try {
    toast(`正在拼接 ${ready.length} 个分镜视频...`);
    const res = await callApiJson('/api/storyboard/concat', {
      method: 'POST',
      body: JSON.stringify({
        clips: ready.map(sh => sh.clip_path),
        out_name: state.video.outName ? `${state.video.outName}_concat` : '',
      }),
    });
    await refreshGallerySafe();
    const found = galleryItems.find(x => (x.rel || x.name) === (res.rel || res.name)) || res;
    if (found) {
      activeStageItem = found;
      renderActiveStage();
      renderGallery();
    }
    toast(`已拼接 ${res.clip_count || ready.length} 个分镜：${res.name || ''}`);
  } catch (err) {
    toast(err.message);
  }
}

export function addShotCard() {
  state.video.shots.push({ prompt: '', seconds: 5, chain: true });
  renderShotCards();
  updateStepSummaries();
  schedulePreview();
}

export function importShotsJsonDialog() {
  const cur = JSON.stringify(state.video.shots || [], null, 2);
  const raw = prompt(I18n.text('粘贴 --shots JSON 数组（或 {"shots":[...]}）：'), cur);
  if (!raw) return;
  try {
    const parsed = JSON.parse(raw);
    const arr = Array.isArray(parsed) ? parsed : (Array.isArray(parsed?.shots) ? parsed.shots : null);
    if (!arr || !arr.length) throw new Error('JSON 须为非空 shots 数组');
    state.video.shots = arr.map(s => ({
      ...s,
      prompt: String(s?.prompt || ''),
      seconds: Number(s?.seconds) || 5,
      chain: s?.chain !== false,
    }));
    const hasRm = state.video.shots.some(s => (Array.isArray(s.refmod) && s.refmod.length) || (typeof s.refmod === 'string' && s.refmod.trim()));
    setShotsMode(hasRm ? 'refmod' : 'frames', { silent: true });
    updateStepSummaries();
    schedulePreview();
    toast(`已导入 ${arr.length} 个分镜`);
  } catch (err) { toast('JSON 解析失败：' + err.message); }
}

export function openRefmodModal(defaultKind, opts = {}) {
  const hasTarget = opts && opts.shotIdx != null && !Number.isNaN(Number(opts.shotIdx));
  const shotIdx = hasTarget ? Number(opts.shotIdx) : -1;
  pendingShotRefmodAttach = hasTarget ? { shotIdx, expectedName: '' } : null;
  refmodDraftRefs = Array.isArray(opts?.prefillRefs) ? [...opts.prefillRefs] : [];
  const defaultName = hasTarget ? `shot_${shotIdx + 1}_${String(Math.floor(Date.now() / 1000)).slice(-4)}` : '';
  document.getElementById('rmName').value = opts?.defaultName || defaultName;
  document.getElementById('rmDesc').value = '';
  document.getElementById('rmConcept').value = defaultKind === 'swap' ? 'character' : 'scene';
  const noteEl = document.getElementById('rmAutoTargetNote');
  if (noteEl) {
    noteEl.classList.toggle('hidden', !hasTarget);
    if (hasTarget) noteEl.textContent = `编译完成后将自动挂入：镜头 ${shotIdx + 1}`;
  }
  renderRefmodDraftList();
  renderRefmodModalExisting();
  openModal('refmodModal');
}

export function renderRefmodDraftList() {
  const box = document.getElementById('rmSrcList');
  if (!box) return;
  const len = refmodDraftRefs.length;
  box.innerHTML = refmodDraftRefs.map((it, idx) => `
    <div class="ref-chip" draggable="true" data-ref-group="refmodDraft" data-ref-idx="${idx}" title="可拖动调整参考顺序">
      <div style="display:flex;align-items:center;gap:8px;min-width:0;">
        <span class="ref-drag-handle" data-i18n-skip>⋮⋮</span>
        ${it.url && it.media_type === 'image' ? `<img ${thumbAttrs(it.url, it.name)} />` : `<span class="badge b-blue">${esc(it.media_type || 'file')}</span>`}
        <span style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap;" data-i18n-skip>${esc(it.name)}</span>
      </div>
      <div style="display:flex;align-items:center;gap:4px;flex-shrink:0;">
        ${_refChipOrdHtml('refmodDraft', idx, len)}
        <button type="button" class="btn btn-sm" onclick="event.stopPropagation();refmodDraftRefs.splice(${idx},1);renderRefmodDraftList()">×</button>
      </div>
    </div>`).join('') || '<div class="sub">尚未选择参考素材（支持图片、视频或音频）</div>';
  attachRefReorderHandlers(['rmSrcList'], 'refmodDraft');
}

export async function submitBuildRefmod() {
  const name = document.getElementById('rmName').value.trim();
  if (!name) return toast('请填写模块名称');
  if (!refmodDraftRefs.length) return toast('请先选择至少 1 个参考素材');
  if (pendingShotRefmodAttach) pendingShotRefmodAttach.expectedName = name;
  try {
    await callApiJson('/api/refmod', {
      method: 'POST',
      body: JSON.stringify({
        name,
        ref_items: refmodDraftRefs.map(x => x.path),
        concept: document.getElementById('rmConcept').value,
        retention: document.getElementById('rmRetention').value,
        dtype: document.getElementById('rmDtype').value,
        ref_size_mode: document.getElementById('rmSizeMode')?.value || '1mp',
        description: document.getElementById('rmDesc').value.trim(),
      })
    });
    closeModal('refmodModal');
    callStartTaskWatch();
    toast('开始编译 RefMod：' + name);
  } catch (err) {
    pendingShotRefmodAttach = null;
    toast(err.message);
  }
}

/* ================= AI PROMPT ASSISTANTS ================= */
export async function aiAnalyzeSwap(kind, btn) {
  const origTxt = btn ? I18n.sourceText(btn) : '';
  if (btn) { btn.disabled = true; btn.textContent = '识别中...'; }
  try {
    const body = kind === 'role' ? { role_image: state.swap.rolePath } : { guide_video: state.swap.vidPath };
    if (kind === 'role' && !state.swap.rolePath) throw new Error('请先上传角色参考图');
    if (kind === 'video' && !state.swap.vidPath) throw new Error('请先上传原动作视频');
    const res = await callApiJson('/api/analyze-media', { method: 'POST', body: JSON.stringify(body) });
    if (kind === 'role') {
      syncSwapField('role', res.role_desc || '');
      if (res.char_type) setSwapCharType(res.char_type);
      syncSwapField('turn', !!res.is_turnaround);
      toast(res.crop_warning || 'AI 已识别角色外观');
    } else {
      syncSwapField('target', res.target_desc || '');
      document.getElementById('bSwapShotNote').textContent = res.shot_note || '';
      const pSn = document.getElementById('pSwapShotNote');
      if (pSn) pSn.textContent = res.shot_note || '';
      toast(res.shot_note || 'AI 已分析原视频主体');
    }
  } catch (err) {
    toast(err.message);
  } finally {
    if (btn) { btn.disabled = false; btn.textContent = origTxt; }
  }
}

export async function aiPolishSwap(btn) {
  const isEdit = state.swap.engine === 'viggle_edit';
  const raw = isEdit ? (state.swap.customPrompt || '') : (state.swap.customPrompt || state.swap.roleDesc || '');
  if (!raw.trim()) return toast(isEdit ? '请输入视频编辑指令' : '请先输入或识别新角色特征');
  const orig = I18n.sourceText(btn);
  btn.disabled = true; btn.textContent = '扩写中...';
  try {
    const res = await callApiJson('/api/polish-prompt', {
      method: 'POST',
      body: JSON.stringify({
        mode: isEdit ? 'viggle_edit' : 'swap',
        raw_text: raw,
        target_desc: state.swap.target,
        char_type: state.swap.charType,
        prompt_style: document.getElementById('pSwapStyle').value,
        is_turnaround: state.swap.isTurnaround,
        keep_bg: document.getElementById('psKeepBg').checked,
        blur_mode: (isEdit && mode !== 'pro') ? 'none' : (state.swap.blurMode || 'none'),
        extra_ref_count: state.swap.extraRefs.length
      })
    });
    syncSwapField('customPrompt', res.prompt);
    captureDraftPrompt('swap', res.prompt);
    if (res.h3_validation && res.h3_validation.ok === false) {
      toast('AI 已生成换人提示词，但 H3 格式校验未完全通过，请检查六段结构');
    } else {
      toast(isEdit ? 'AI 已生成完整视频编辑指令' : 'AI 已生成完整换人提示词');
    }
  } catch (err) { toast(err.message); }
  finally { btn.disabled = false; btn.textContent = orig; }
}

export async function aiWatchSwapPrompt(btn) {
  if ((state.swap.engine || 'ref2va') === 'viggle_edit') {
    toast('Viggle 编辑模式无需使用换人看片写词，请改用『AI 写词 / 扩写』');
    return;
  }
  if (!state.swap.rolePath) { toast('请先上传目标角色参考图'); return; }
  if (!state.swap.vidPath) { toast('请先上传原动作视频'); return; }
  const btnEl = btn || document.getElementById(mode === 'pro' ? 'psWatchPromptBtn' : 'bSwapWatchPromptBtn');
  const orig = btnEl ? (typeof I18n !== 'undefined' && typeof I18n.sourceText === 'function' ? I18n.sourceText(btnEl) : btnEl.textContent) : '';
  if (btnEl) { btnEl.disabled = true; btnEl.textContent = '看片写词中...'; }
  try {
    const promptStyle = mode === 'pro'
      ? (document.getElementById('pSwapStyle')?.value || 'h3_6section')
      : 'h3_6section';
    const keepBgEl = document.getElementById('psKeepBg');
    const keepBg = mode === 'pro' && keepBgEl ? !!keepBgEl.checked : true;
    const audioMode = document.getElementById('psAudio')?.value || 'auto';
    const seconds = state.swap.durMode === 'preview_5s' ? 5.0 : Number(state.swap.vidMeta?.duration || 0);
    const res = await callApiJson('/api/swap/watch-prompt', {
      method: 'POST',
      body: JSON.stringify({
        role_image: state.swap.rolePath,
        guide_video: state.swap.vidPath,
        extra_images: (state.swap.extraRefs || []).map(x => x.path),
        prompt_style: promptStyle,
        swap_engine: state.swap.engine || 'ref2va',
        keep_bg: keepBg,
        keep_audio: audioMode !== 'mute',
        blur_mode: state.swap.blurMode || 'none',
        seconds,
        notes: state.swap.target || ''
      })
    });
    const meta = res.meta || {};
    if (meta.char_type) setSwapCharType(meta.char_type);
    if (typeof meta.is_turnaround === 'boolean') syncSwapField('turn', meta.is_turnaround);
    if (meta.target_desc) syncSwapField('target', meta.target_desc);
    syncSwapField('customPrompt', res.prompt || '');
    captureDraftPrompt('swap', res.prompt || '');
    const warnCnt = Array.isArray(res.lint_warnings) ? res.lint_warnings.length : 0;
    const warnSuffix = warnCnt ? `（${warnCnt} 条提示词密度建议）` : '';
    if (mode !== 'pro') {
      setMode('pro');
      expandStep('ps-2');
      toast(`AI 看片写词已生成提示词，已切至专家模式展示完整指令${warnSuffix}`);
    } else {
      toast(`AI 看片写词已生成换人提示词${warnSuffix}`);
    }
  } catch (err) {
    toast(err.message);
  } finally {
    if (btnEl) { btnEl.disabled = false; btnEl.textContent = orig; }
  }
}

export function triggerStoryboardDetectCuts() {
  pickFile('vidDetectCuts');
}

export async function applyDetectedCutsFromVideo(videoPath) {
  if (!videoPath) return;
  try {
    const res = await callApiJson('/api/video/detect-cuts', {
      method: 'POST',
      body: JSON.stringify({ video_path: videoPath })
    });
    const segs = Array.isArray(res.segments) ? res.segments : [];
    if (!segs.length) {
      toast('未检测到有效分段');
      return;
    }
    state.video.shots = segs.map((seg, idx) => ({
      prompt: '',
      seconds: Math.max(1, Number(seg.duration) || 5),
      frames: Number(seg.target_frames) || undefined,
      chain: idx > 0
    }));
    setVidSubmode('shots');
    renderShotCards();
    updateStepSummaries();
    schedulePreview();
    const cutsCnt = Array.isArray(res.cuts) ? res.cuts.length : 0;
    toast(`已识别 ${cutsCnt} 个切点，拆分为 ${segs.length} 个分镜`);
  } catch (err) {
    toast(err.message);
  }
}

export async function detectSwapGuideCuts() {
  if (!state.swap.vidPath) { toast('请先上传原动作视频'); return; }
  const btns = ['bSwapDetectCutsBtn', 'pSwapDetectCutsBtn'].map(id => document.getElementById(id)).filter(Boolean);
  const orig = btns.map(b => (typeof I18n !== 'undefined' && typeof I18n.sourceText === 'function' ? I18n.sourceText(b) : b.textContent));
  btns.forEach(b => { b.disabled = true; b.textContent = '检测中...'; });
  try {
    const res = await callApiJson('/api/video/detect-cuts', {
      method: 'POST',
      body: JSON.stringify({ video_path: state.swap.vidPath })
    });
    const cuts = Array.isArray(res.cuts) ? res.cuts : [];
    const segs = Array.isArray(res.segments) ? res.segments : [];
    const note = cuts.length
      ? `检测到 ${cuts.length} 处硬切 (${cuts.map(c => `${c}s`).join(', ')})，共 ${segs.length} 段`
      : `未检测到硬切 · 单镜连续 (${res.duration || 0}s)`;
    const bSn = document.getElementById('bSwapShotNote');
    const pSn = document.getElementById('pSwapShotNote');
    if (bSn) bSn.textContent = note;
    if (pSn) pSn.textContent = note;
    toast(note);
  } catch (err) {
    toast(err.message);
  } finally {
    btns.forEach((b, idx) => { b.disabled = false; b.textContent = orig[idx]; });
  }
}

export async function aiVideoPrompt(btn, opts = {}) {
  const btnEl = btn || [...document.querySelectorAll('button[onclick*="aiVideoPrompt"]')].find(b => b.offsetParent !== null) || null;
  const orig = btnEl ? I18n.sourceText(btnEl) : '';
  if (btnEl) { btnEl.disabled = true; btnEl.textContent = '生成中...'; }
  try {
    let imgs = [], otherRefs = [], frameRole = '';
    if (state.video.submode === 'multiref') {
      imgs = state.video.multiItems.filter(x => x.media_type === 'image').map(x => x.path);
      let v = 0, a = 0;
      state.video.multiItems.forEach(x => { if (x.media_type === 'video') otherRefs.push(`<Video ${++v}>`); if (x.media_type === 'audio') otherRefs.push(`<Audio ${++a}>`); });
    } else if (state.video.submode === 'fl2va') {
      if (state.video.firstPath) imgs.push(state.video.firstPath);
      if (state.video.lastPath) imgs.push(state.video.lastPath);
      if (imgs.length === 1) frameRole = state.video.firstPath ? 'first' : 'last';
    } else if (state.video.singlePath) {
      imgs = [state.video.singlePath];
    }

    const rawPrompt = state.video.prompt || '';
    const targetSec = Number(state.video.seconds || 5);
    const vidRefsCount = state.video.submode === 'multiref'
      ? state.video.multiItems.filter(x => x.media_type === 'video').length
      : 0;
    let windowBeats = Math.max(0, Number(opts.forceBeats || 0)) || 1;
    if (windowBeats <= 1) {
      if (rawPrompt.includes('||')) {
        windowBeats = Math.max(1, rawPrompt.split('||').map(s => s.trim()).filter(Boolean).length);
      } else if (mode === 'pro' && document.getElementById('pvWinMode')?.value === 'manual') {
        const totalF = secToFrames(targetSec);
        const wf = Number(document.getElementById('pvWinF')?.value || 141);
        const wo = Number(document.getElementById('pvWinO')?.value || 39);
        if (totalF > wf) {
          windowBeats = 1 + Math.ceil((totalF - wf) / Math.max(17, wf - wo));
        }
      } else if (targetSec > 22 && !['inpaint', 'shots'].includes(state.video.submode) && vidRefsCount < 2) {
        const totalF = secToFrames(targetSec);
        windowBeats = Math.max(2, 1 + Math.ceil(Math.max(0, totalF - 209) / 170));
      }
    }

    let res;
    if (imgs.length > 0) {
      res = await callApiJson('/api/ai-write-prompt', {
        method: 'POST',
        body: JSON.stringify({
          mode: state.video.submode === 'multiref' ? 'video_multiref' : (state.video.submode === 'fl2va' ? 'video_fl2va' : 'video_standard'),
          images: imgs, frame_role: frameRole, other_refs: otherRefs, user_text: rawPrompt,
          seconds: targetSec, window_beats: windowBeats
        })
      });
    } else {
      res = await callApiJson('/api/polish-prompt', {
        method: 'POST',
        body: JSON.stringify({
          mode: state.video.submode === 'multiref' ? 'video_multiref' : 'video_base',
          raw_text: rawPrompt, seconds: targetSec, window_beats: windowBeats
        })
      });
    }
    syncVidField('prompt', res.prompt);
    captureDraftPrompt('video', res.prompt);
    const outBeats = Number(res.window_beats || 1);
    if (outBeats >= 2 && document.getElementById('pvWinMode')?.value === 'off') {
      document.getElementById('pvWinMode').value = 'auto';
      schedulePreview(true);
    }
    aiVidPromptFailed = false;
    if (res.h3_validation && res.h3_validation.ok === false) {
      toast('AI 提示词已写入，但 H3 格式校验未完全通过，请检查分段或首行对齐');
    } else {
      toast(outBeats >= 2
        ? `AI 已按 ${outBeats} 段 || 分窗写入提示词`
        : `AI 提示词已写入（${targetSec}s 单次直出节奏）`);
    }
  } catch (err) {
    aiVidPromptFailed = true;
    toast(err.message);
  }
  finally { if (btnEl) { btnEl.disabled = false; btnEl.textContent = orig; } }
}

export async function aiImagePrompt(btn) {
  const orig = I18n.sourceText(btn);
  btn.disabled = true; btn.textContent = '生成中...';
  try {
    const submode = state.image.submode || 'standard';
    const facefix = !!state.image.facefix;
    const aspect = state.image.aspect || '';
    let res;
    if (state.image.refs.length > 0) {
      res = await callApiJson('/api/ai-write-prompt', {
        method: 'POST',
        body: JSON.stringify({
          mode: 'image',
          images: state.image.refs.map(x => x.path),
          user_text: state.image.prompt,
          image_submode: submode,
          facefix,
          aspect
        })
      });
    } else {
      res = await callApiJson('/api/polish-prompt', {
        method: 'POST',
        body: JSON.stringify({
          mode: 'image',
          raw_text: state.image.prompt,
          image_submode: submode,
          facefix,
          aspect
        })
      });
    }
    syncImgField('prompt', res.prompt);
    captureDraftPrompt('image', res.prompt);
    toast('AI 摄影提示词已写入');
  } catch (err) { toast(err.message); }
  finally { btn.disabled = false; btn.textContent = orig; }
}

export function insertCutSymbol() {
  syncVidField('prompt', (state.video.prompt ? state.video.prompt.trimEnd() + '\n|| ' : '第一段画面描述...\n|| 第二段画面描述...'));
}
export function fillVidTemplate() {
  const sub = state.video.submode || 'standard';
  if (sub === 'inpaint') {
    syncVidField('prompt', 'Restore clean, seamless details inside the masked region while matching the surrounding motion, lighting, camera grain, and background of the source video.');
    return;
  }
  if (sub === 'multiref') {
    const items = Array.isArray(state.video.multiItems) ? state.video.multiItems : [];
    const picN = Math.max(1, items.filter(x => x.media_type === 'image').length);
    const vidN = items.filter(x => x.media_type === 'video').length;
    const audN = items.filter(x => x.media_type === 'audio').length;
    const subDefs = Array.from({ length: picN }, (_, i) => `<Subject ${i + 1}> is the character or visual element from <Picture ${i + 1}>, wearing consistent garments and keeping exact details.`);
    for (let j = 1; j <= vidN; j++) subDefs.push(`<Video ${j}> supplies camera motion and choreography reference.`);
    for (let k = 1; k <= audN; k++) subDefs.push(`<Audio ${k}> supplies synchronized audio guidance.`);
    const retLines = Array.from({ length: picN }, (_, i) => `<Subject ${i + 1}> (appears in [Shot 1]): fully_preserved - appearance, proportions, and clothing from <Picture ${i + 1}>.`);
    const leadSubs = Array.from({ length: picN }, (_, i) => `<Subject ${i + 1}>`).join(' and ');
    syncVidField('prompt', [
      'subject_definitions:',
      ...subDefs,
      '',
      'summary:',
      `[reference generation] A multi-reference scene featuring ${leadSubs} in cohesive lighting and cinematic framing.`,
      '',
      'retention_analysis:',
      ...retLines,
      '',
      'detailed_description:',
      `[Shot 1] Medium cinematic tracking shot framing ${leadSubs} performing continuous natural action with consistent spatial layout and authentic textures.`,
      '',
      'overall_soundscape:',
      'Natural ambient environment sounds and crisp physical foley matching the action.',
      '',
      'non_diegetic_music:',
      'N/A'
    ].join('\n'));
    return;
  }
  const baseBody = 'integrated_multimodal_description:\n[Shot 1] Medium cinematic tracking shot, ...\n\noverall_soundscape:\nNatural ambient environment sounds and crisp physical foley.\n\nnon_diegetic_music:\nN/A';
  if (sub === 'fl2va') {
    const sec = Number(state.video.seconds || 5);
    const eff = ((typeof secToFrames === 'function' ? secToFrames(sec) : Math.max(22, Math.round(sec * 24))) / 24).toFixed(2);
    const hasFirst = !!state.video.firstPath;
    const hasLast = !!state.video.lastPath;
    let align = `How the reference pictures align with the target video — Picture 1 (from Shot 1) aligns with the 0.00-second mark of the target video; Picture 2 (from Shot 1) aligns with the ${eff}-second mark of the target video.`;
    if (hasFirst && !hasLast) {
      align = 'For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.';
    } else if (!hasFirst && hasLast) {
      align = `How the reference pictures align with the target video — <Picture 1> (from [Shot 1]) aligns with the ${eff}-second mark of the target video.`;
    }
    syncVidField('prompt', `${align}\n\n${baseBody}`);
    return;
  }
  if (sub === 'standard' && state.video.singlePath) {
    syncVidField('prompt', `For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n${baseBody}`);
    return;
  }
  syncVidField('prompt', baseBody);
}
export function fillImgTemplate() {
  const sub = state.image.submode || 'standard';
  const refsN = Array.isArray(state.image.refs) ? Math.min(9, state.image.refs.length) : 0;
  if (sub === 'inpaint' && state.image.facefix) {
    syncImgField('prompt', 'Restore sharp natural facial features, clear eyes, and authentic skin pores inside the masked area, seamlessly matching the surrounding skin tone, directional lighting, and subtle film grain.');
    return;
  }
  if (sub === 'inpaint') {
    const msg = refsN > 0
      ? 'Seamlessly blend the clothing and surface details from <Picture 1> into the masked area, matching the surrounding perspective, ambient lighting, shadows, and natural film grain.'
      : 'Restore crisp, seamless visual details inside the masked area so the new surface matches surrounding perspective, directional lighting, color grading, and natural texture.';
    syncImgField('prompt', msg);
    return;
  }
  if (refsN >= 2) {
    const picTags = Array.from({ length: refsN }, (_, i) => `<Picture ${i + 1}>`).join(' and ');
    syncImgField('prompt', `Front three-quarter medium shot combining ${picTags} in one unified still photograph, preserving each subject's exact identity, garment fabrics, and proportions, lit by soft directional window light with shallow depth of field and crisp natural skin texture.`);
    return;
  }
  if (refsN === 1) {
    syncImgField('prompt', 'Front three-quarter medium close-up editorial portrait of the character from <Picture 1>, keeping exact facial structure, hairstyle, and outfit fabric weave, illuminated by soft natural side window light against an uncluttered neutral backdrop, captured on a 50mm lens f/1.8 with subtle fine film grain.');
    return;
  }
  syncImgField('prompt', 'Front three-quarter medium close-up studio editorial portrait, shot on 50mm lens f/1.8, soft natural window side lighting illuminating crisp woven wool fabric and authentic skin texture, calm uncluttered warm gray backdrop, subtle fine film grain.');
}
export function fillSwapTemplate() {
  if ((state.swap.engine || 'ref2va') === 'viggle_edit') {
    syncSwapField('customPrompt', 'Remove the background pedestrians in <Video 1> while preserving the camera motion, street lighting, and main subject unchanged.');
    return;
  }
  const style = document.getElementById('pSwapStyle')?.value || 'concise';
  const targetRaw = (state.swap.target || '').trim();
  const target = targetRaw ? `the ${targetRaw}` : 'the main person';
  const roleRaw = (state.swap.roleDesc || '').trim();
  const role = roleRaw || 'the character';
  const subjectLead = roleRaw ? `the character (${roleRaw})` : 'the character';
  const extraN = Array.isArray(state.swap.extraRefs) ? Math.min(6, state.swap.extraRefs.length) : 0;
  const extraList = Array.from({ length: extraN }, (_, i) => `<Picture ${i + 2}>`).join(', ');
  const keepBg = document.getElementById('psKeepBg') ? !!document.getElementById('psKeepBg').checked : true;
  const keepAudio = (document.getElementById('psAudio')?.value || 'auto') !== 'mute';
  const others = keepBg ? 'other people, scene background, camera movement and lighting' : 'other people and camera movement';

  if (style === 'h3_6section') {
    const defs = [
      'subject_definitions:',
      `<Subject 1> is ${subjectLead} from <Picture 1>.`,
    ];
    for (let i = 2; i <= extraN + 1; i++) {
      defs.push(`<Picture ${i}> provides supplementary outfit or prop details for <Subject 1>.`);
    }
    defs.push(`<Subject 2> is ${target} in <Video 1>, the one being replaced.`);
    defs.push(`<Subject 3> is everything else in <Video 1>: the ${others}.`);
    defs.push('<Video 1> is the source reference video.');
    if (keepAudio) defs.push('<Audio 1> is the synchronized audio track of <Video 1> and is reused.');
    const ret = [
      '',
      'summary:',
      `[video editing + reference generation${keepAudio ? ' + audio reuse' : ''}] Replace <Subject 2> in <Video 1> with <Subject 1> while keeping <Subject 3> consistent.`,
      '',
      'retention_analysis:',
      '<Subject 1> (appears in [Shot 1]): fully_preserved - face, hairstyle, skin tone, and outfit from <Picture 1>.',
      '<Subject 2> (position and motion): attribute_transfer - exact posture, position, actions, and timing transferred to <Subject 1>.',
      `<Subject 3> (appears in [Shot 1]): fully_preserved - ${others} stay consistent with <Video 1>.`,
    ];
    if (keepAudio) ret.push('<Audio 1>: fully_copy - original synchronized audio track reused 1:1.');
    const tail = [
      '',
      'detailed_description:',
      `[Shot 1] In the same framing as <Video 1>, <Subject 1> occupies the exact position of ${target}${extraList ? `, incorporating details from ${extraList},` : ','} performing the same actions and timing while ${others} match <Video 1>.`,
      '',
      'overall_soundscape:',
      keepAudio ? 'The original synchronized audio of <Audio 1> continues uninterrupted.' : 'Natural ambient sound matching the scene.',
      '',
      'non_diegetic_music:',
      'N/A',
    ];
    syncSwapField('customPrompt', [...defs, ...ret, ...tail].join('\n'));
    return;
  }

  const extraClause = extraList ? ` (incorporating details from ${extraList})` : '';
  syncSwapField('customPrompt', `Replace ${target} in <Video 1> with ${role} from <Picture 1>${extraClause}, keeping the exact face, hairstyle, skin tone, and clothing from <Picture 1> consistent in every frame, repeating the same actions and timing, and keeping the ${others} from <Video 1>.`);
}

/* ================= RECIPES & COMFYUI EXTRACTOR ================= */
export function showRecipeHover(id) {
  const tip = document.getElementById('recipeHoverTip');
  if (!tip) return;
  if (!id) {
    const active = recipes.find(x => x.id === activeRecipeId);
    if (active) {
      tip.innerHTML = `<strong>当前流派 · ${esc(active.builtin ? active.name : I18n.protect(active.name))}：</strong>${esc(active.desc || '')}`;
    } else if (state.video.proCustomized) {
      tip.innerHTML = `<strong>手动调参模式：</strong>当前未使用预设流派，防呆引擎正在实时拦截采样器 / LoRA / CFG / 分窗等参数冲突。`;
    } else {
      tip.innerHTML = `<strong>自动省心模式：</strong>按当前硬件与子模式自动匹配最佳底座与 LoRA；鼠标悬停上方 6 张卡片可查看各流派详情。`;
    }
    return;
  }
  if (id === '__auto__') {
    tip.innerHTML = `<strong>自动 / 重置默认：</strong>清空所有手动残留（Sigmas / Warmup / DWD / Shift），回到省心自动匹配与显存防爆状态。`;
    return;
  }
  const r = recipes.find(x => x.id === id);
  if (r) {
    tip.innerHTML = `<strong>${esc(r.builtin ? r.name : I18n.protect(r.name))}：</strong>${esc(r.desc || '')}`;
  }
}

export function renderRecipePills() {
  const row = document.getElementById('recipePillRow');
  const builtins = recipes.filter(r => r.builtin);
  const customs = recipes.filter(r => !r.builtin);
  if (row) {
    const cards = builtins.map(r => {
      const title = r.short_name || r.name;
      const sub = r.short_sub || r.badge || '';
      const isAct = activeRecipeId === r.id;
      return `<button class="rcard ${isAct ? 'active' : ''}" title="${esc((r.name || '') + '：' + (r.desc || ''))}"
        onmouseenter="showRecipeHover('${esc(r.id)}')" onfocus="showRecipeHover('${esc(r.id)}')" onmouseleave="showRecipeHover('')"
        onclick="applyRecipe('${esc(r.id)}', { preserveCanvas: true })">
        <div class="rcard-top"><span class="rcard-t">${esc(title)}</span>${r.badge ? `<span class="rcard-tag">${esc(r.badge)}</span>` : ''}</div>
        <div class="rcard-s">${esc(sub)}</div>
      </button>`;
    });
    row.innerHTML = cards.join('');
  }
  const rstBtn = document.getElementById('btnResetRecipeAuto');
  if (rstBtn) {
    rstBtn.classList.toggle('btn-blue', !activeRecipeId);
    rstBtn.textContent = !activeRecipeId && state.video.proCustomized ? '手动调参 · 重置自动' : '恢复自动默认';
  }
  const custWrap = document.getElementById('customRecipeWrap');
  const custSel = document.getElementById('customRecipeSel');
  if (custWrap && custSel) {
    custWrap.classList.toggle('hidden', customs.length === 0);
    custSel.innerHTML = `<option value="">选择已保存的自定义 / ComfyUI 配方 (${customs.length})...</option>` +
      customs.map(r => `<option value="${esc(r.id)}" data-i18n-skip>${esc(r.name)}</option>`).join('');
    if (customs.some(r => r.id === activeRecipeId)) custSel.value = activeRecipeId;
  }
  showRecipeHover('');
  syncBeginnerRecipeSelect();
}

export function deleteSelectedCustomRecipe() {
  const id = document.getElementById('customRecipeSel')?.value;
  if (!id) return toast('请先在下拉菜单选择要删除的自定义配方');
  deleteRecipe(id);
}

export function applyRecipe(id, opts = {}) {
  const r = recipes.find(x => x.id === id);
  if (!r) return;
  activeRecipeId = id;
  state.video.proCustomized = false;
  const p = r.params || {};
  const isCustom = !r.builtin;
  const dits = (appStatus?.models?.available_dit || []).filter(d => d.role !== 'image');
  const loras = appStatus?.models?.available_loras || [];
  const dwds = appStatus?.models?.available_dwd_adapters || [];

  // Restore saved expert override before option matching so custom combos stay enabled
  if (isCustom && typeof p.expert_override === 'boolean' && p.expert_override !== expertOverride) {
    toggleExpertOverride(p.expert_override, { skipSave: true });
  }

  // L1 + L2: Resolve checkpoint cleanly (exact match first for user-saved recipes)
  const ckptSel = document.getElementById('pvCkpt');
  if (isCustom && p.checkpoint && ckptSel && [...ckptSel.options].some(o => o.value === p.checkpoint)) {
    ckptSel.value = p.checkpoint;
  } else {
    let wantRole = p.prefer_role || '';
    if (wantRole === 'auto_submode') {
      wantRole = (state.video.submode === 'multiref' || (state.video.submode === 'standard' && state.video.singlePath)) ? 'ref2va' : 'fl2va';
    }
    if (wantRole) {
      let matchDit = null;
      if (p.prefer_precision) {
        matchDit = dits.find(d => d.role === wantRole && d.precision === p.prefer_precision);
      }
      if (!matchDit) matchDit = dits.find(d => d.role === wantRole);
      if (ckptSel) ckptSel.value = matchDit ? matchDit.filename : 'auto';
    } else if (ckptSel) {
      ckptSel.value = 'auto';
    }
  }
  const dqEl = document.getElementById('pvDitQuant');
  const aqEl = document.getElementById('pvAttnQuant');
  const lmEl = document.getElementById('pvLoraMode');
  if (dqEl) dqEl.value = (isCustom && p.dit_quant && [...dqEl.options].some(o => o.value === p.dit_quant)) ? p.dit_quant : 'auto';
  if (aqEl) aqEl.value = (isCustom && p.attn_quant && [...aqEl.options].some(o => o.value === p.attn_quant)) ? p.attn_quant : 'auto';
  if (lmEl) lmEl.value = (isCustom && p.lora_mode && [...lmEl.options].some(o => o.value === p.lora_mode)) ? p.lora_mode : 'auto';

  const lora2El = document.getElementById('pvLora2');
  const lora2StrEl = document.getElementById('pvLora2Str');
  if (isCustom && p.lora2 && lora2El && [...lora2El.options].some(o => o.value === p.lora2)) {
    lora2El.value = p.lora2;
    if (lora2StrEl && p.lora2_strength != null) lora2StrEl.value = p.lora2_strength;
  } else {
    if (lora2El) lora2El.value = '';
    if (lora2StrEl) lora2StrEl.value = 0.8;
  }
  state.video.extraLoras = (isCustom && Array.isArray(p.extra_loras)) ? p.extra_loras.map(x => ({ ...x })) : [];
  renderExtraLoras('video');

  // DWD adapter (explicitly cleared unless recipe requests one!)
  const dwdEl = document.getElementById('pvDwd');
  if (dwdEl) {
    if (p.dwd_adapter === 'auto_pih3') {
      dwdEl.value = dwds[0]?.filename || '';
    } else if (p.dwd_adapter && [...dwdEl.options].some(o => o.value === p.dwd_adapter)) {
      dwdEl.value = p.dwd_adapter;
    } else {
      dwdEl.value = '';
    }
  }

  refreshCompatibilitySelects();

  // L3: LoRA & Sampling (ALWAYS reset every sampling field so zero stale parameters survive!)
  const targetRole = inferVideoTargetRoleJs();
  let chosenLora = 'none';
  if (p.lora === 'none') chosenLora = 'none';
  else if (p.lora === 'auto_lightx2v') {
    const lx = loras.find(l => l.filename.toLowerCase().includes('fl2v_turbo_8step'));
    chosenLora = lx ? lx.filename : 'auto';
  } else if (p.lora === 'auto_anyflow2') {
    const af = loras.find(l => l.filename.toLowerCase().includes('anyflow') && l.role === targetRole)
            || loras.find(l => l.filename.toLowerCase().includes('anyflow'));
    chosenLora = af ? af.filename : 'auto';
  } else if (p.lora === 'auto_pika') {
    const pk = loras.find(l => l.filename.toLowerCase().includes('pika') && l.role === targetRole)
            || loras.find(l => l.filename.toLowerCase().includes('pika'));
    chosenLora = pk ? pk.filename : 'auto';
  } else if (p.lora) {
    const sel = document.getElementById('pvLora');
    const canUse = [...(sel?.options || [])].some(o => o.value === p.lora && (expertOverride || !o.disabled));
    chosenLora = canUse ? p.lora : 'auto';
  }
  syncVidField('lora', chosenLora, { skipAlign: true });
  syncVidField('loraStr', p.lora_strength != null ? p.lora_strength : 1.0);

  document.getElementById('pvSampler').value = p.sampler || 'auto';
  document.getElementById('pvSteps').value = isCustom ? (p.steps ?? 0) : (p.knots ? 0 : (p.steps ?? 0));
  document.getElementById('pvShift').value = p.shift || '';
  document.getElementById('pvCfg').value = p.cfg ?? 1.0;
  document.getElementById('pvNegWrap').classList.toggle('hidden', Number(p.cfg || 1) <= 1);
  document.getElementById('pvKnots').value = p.knots || '';
  const schedEl = document.getElementById('pvScheduler');
  if (schedEl) schedEl.value = (isCustom && p.scheduler_preset != null) ? p.scheduler_preset : (p.knots ? 'custom' : '');
  document.getElementById('pvSpark').value = p.spark_mode || 'auto';
  syncSparkReblockReuse('video', p.spark_reblock_reuse || 'on');
  document.getElementById('pvTau').value = p.spark_tau ?? '';
  document.getElementById('pvWarm').value = p.spark_warmup ?? '';
  document.getElementById('pvMinRows').value = p.spark_min_rows ?? '';
  document.getElementById('pvStepCache').value = p.step_cache || 'off';
  const wm = p.window_mode || 'auto';
  document.getElementById('pvWinMode').value = wm;
  document.getElementById('pvWinManualRow').classList.toggle('hidden', wm !== 'manual');

  if (p.text_encoder) {
    const teSel = document.getElementById('pvTextEnc');
    if ([...teSel.options].some(o => o.value === p.text_encoder)) teSel.value = p.text_encoder;
  }
  const preserveCanvas = opts.preserveCanvas !== undefined ? !!opts.preserveCanvas : !!r.builtin;
  if (!preserveCanvas) {
    if (p.size) {
      const pair = _parseSizePairJs(p.size, 2560);
      if (pair) { state.video.customW = pair[0]; state.video.customH = pair[1]; }
    }
    if (p.aspect) syncVidField('aspect', p.aspect);
    if (p.mp) syncVidField('mp', p.mp);
    if (p.seconds) {
      const durOpts = ['2.5','3','5','10','15','20','30','45','60','90','120'];
      const sStr = String(p.seconds);
      if (durOpts.includes(sStr)) onVidDurPreset('p', sStr);
      else { onVidDurPreset('p', 'custom'); syncVidField('seconds', p.seconds); }
    }
  }
  renderRecipePills();
  updateBeginnerSyncBanner();
  drawSig();
  schedulePreview(true);
  toast('已应用流派：' + (r.builtin ? r.name : I18n.protect(r.name)));
}

export async function saveCurrentAsRecipe() {
  const name = prompt(I18n.text('给当前专业采样配方起个名字：'), I18n.text('我的自定义配方') + ' ' + (recipes.filter(x => !x.builtin).length + 1));
  if (!name || !name.trim()) return;
  const params = {
    prefer_role: inferVideoTargetRoleJs(),
    checkpoint: document.getElementById('pvCkpt')?.value || 'auto',
    dit_quant: document.getElementById('pvDitQuant')?.value || 'auto',
    attn_quant: document.getElementById('pvAttnQuant')?.value || 'auto',
    lora: state.video.lora, lora_strength: state.video.loraStr,
    lora_mode: document.getElementById('pvLoraMode')?.value || 'auto',
    lora2: document.getElementById('pvLora2')?.value || '',
    lora2_strength: numOr(document.getElementById('pvLora2Str')?.value, 0.8),
    extra_loras: _serializeExtraLoras('video'),
    dwd_adapter: document.getElementById('pvDwd').value,
    sampler: document.getElementById('pvSampler').value,
    scheduler_preset: document.getElementById('pvScheduler')?.value || '',
    steps: Number(document.getElementById('pvSteps').value) || 0,
    cfg: Number(document.getElementById('pvCfg').value) || 1.0,
    shift: document.getElementById('pvShift').value.trim(),
    knots: document.getElementById('pvKnots').value.trim(),
    spark_mode: document.getElementById('pvSpark').value,
    spark_reblock_reuse: state.video.sparkReblockReuse || 'on',
    spark_tau: document.getElementById('pvTau').value ? Number(document.getElementById('pvTau').value) : null,
    spark_warmup: document.getElementById('pvWarm').value ? Number(document.getElementById('pvWarm').value) : null,
    spark_min_rows: document.getElementById('pvMinRows').value ? Number(document.getElementById('pvMinRows').value) : null,
    step_cache: document.getElementById('pvStepCache').value,
    window_mode: document.getElementById('pvWinMode').value,
    text_encoder: document.getElementById('pvTextEnc').value,
    expert_override: !!expertOverride,
    aspect: state.video.aspect, mp: state.video.mp, seconds: state.video.seconds,
    size: state.video.aspect === 'custom' ? getActiveCanvasSize('video') : ''
  };
  try {
    const res = await callApiJson('/api/recipes', { method: 'POST', body: JSON.stringify({ name: name.trim(), params }) });
    recipes = res.recipes;
    activeRecipeId = res.recipe.id;
    state.video.proCustomized = false;
    renderRecipePills();
    updateBeginnerSyncBanner();
    toast('已永久保存到 studio_recipes.json：' + I18n.protect(res.recipe.name));
  } catch (err) { toast(err.message); }
}

export async function deleteRecipe(id) {
  try {
    const res = await callApiJson('/api/recipes/' + encodeURIComponent(id), { method: 'DELETE' });
    recipes = res.recipes;
    if (activeRecipeId === id) activeRecipeId = '';
    renderRecipePills();
    updateBeginnerSyncBanner();
    toast('已删除自定义配方');
  } catch (err) { toast(err.message); }
}

export function invalidateParsedComfy() {
  parsedComfyCache = null;
  const out = document.getElementById('comfyParseResult');
  if (out) out.innerHTML = '';
  document.getElementById('comfySaveNameWrap')?.classList.add('hidden');
  const btn = document.getElementById('btnSaveComfyRecipe');
  if (btn) btn.disabled = true;
}

export async function parseComfyJson() {
  const raw = document.getElementById('comfyJsonInput').value.trim();
  if (!raw) {
    invalidateParsedComfy();
    return toast('请先粘贴或打开 ComfyUI JSON 文件');
  }
  try {
    const res = await callApiJson('/api/recipes/parse-comfy', { method: 'POST', body: JSON.stringify({ raw_json: raw }) });
    parsedComfyCache = res;
    const out = document.getElementById('comfyParseResult');
    out.innerHTML = `
      <div style="background:var(--green-s);border:1px solid var(--green-l);border-radius:10px;padding:11px 13px;">
        <strong style="color:var(--green);">已提取的高价值画质参数 (${res.highlights.length} 项)</strong>
        <div style="margin-top:6px;display:flex;flex-direction:column;gap:4px;color:var(--ink-2);">
          ${res.highlights.map(h => `<div>• <b>${esc(h.key)}</b>：${esc(h.value)}</div>`).join('')}
        </div>
      </div>
      ${res.mapped.length ? `<div style="background:var(--blue-s);border:1px solid var(--blue-l);border-radius:10px;padding:10px 13px;color:var(--blue);"><strong>自动映射说明</strong>${res.mapped.map(m => `<div style="margin-top:3px;">• ${esc(m)}</div>`).join('')}</div>` : ''}
      ${res.ignored.length ? `<div style="background:var(--soft);border:1px solid var(--line);border-radius:10px;padding:10px 13px;color:var(--ink-3);"><strong>已自动跳过 (无需在 Tela 使用)</strong>${res.ignored.map(m => `<div style="margin-top:3px;">• ${esc(m)}</div>`).join('')}</div>` : ''}
    `;
    document.getElementById('comfyRecipeName').value = res.suggested_name || '导入的 ComfyUI 配方';
    document.getElementById('comfySaveNameWrap').classList.remove('hidden');
    document.getElementById('btnSaveComfyRecipe').disabled = false;
  } catch (err) {
    invalidateParsedComfy();
    toast(err.message);
  }
}

export async function saveParsedComfyRecipe() {
  if (!parsedComfyCache) return;
  const name = document.getElementById('comfyRecipeName').value.trim() || '导入的 ComfyUI 配方';
  try {
    const res = await callApiJson('/api/recipes', {
      method: 'POST',
      body: JSON.stringify({ name, source: 'comfyui', badge: 'ComfyUI导入', desc: '从 ComfyUI JSON 提取保存', params: parsedComfyCache.params })
    });
    recipes = res.recipes;
    if (document.getElementById('comfyImportPrompt').checked) {
      if (parsedComfyCache.extracted_prompt) syncVidField('prompt', parsedComfyCache.extracted_prompt);
      if (parsedComfyCache.params?.seed >= 0) document.getElementById('pvSeed').value = parsedComfyCache.params.seed;
    }
    applyRecipe(res.recipe.id);
    closeModal('comfyModal');
  } catch (err) { toast(err.message); }
}

export function drawSig() {
  const el = document.getElementById('pvKnots');
  if (!el) return;
  const raw = el.value.trim();
  const vals = raw ? raw.split(/[\s,，]+/).filter(Boolean).map(Number) : [];
  const svg = document.getElementById('pvSigSvg');
  const st = document.getElementById('pvSigSt');
  let valid = vals.length >= 2 && vals.every(n => !Number.isNaN(n) && n >= 0 && n <= 1);
  for (let i = 1; i < vals.length; i++) if (!(vals[i] < vals[i - 1])) valid = false;
  let h = `<line x1="24" y1="8" x2="390" y2="8" stroke="#E5E7EB" stroke-dasharray="3 3"/><line x1="24" y1="50" x2="390" y2="50" stroke="#E5E7EB"/>
           <text x="2" y="12" fill="#9CA3AF" font-size="9.5" class="mono">1.0</text><text x="2" y="53" fill="#9CA3AF" font-size="9.5" class="mono">0.0</text>`;
  if (!raw || !valid) {
    st.style.color = raw ? 'var(--red)' : 'var(--ink-3)';
    st.textContent = raw ? '需 0~1 严格递减' : '自动步数';
    svg.innerHTML = h; return;
  }
  st.style.color = 'var(--green)'; st.textContent = `${vals.length - 1} 步`;
  const pts = vals.map((v, i) => [24 + (366 * i) / (vals.length - 1), 50 - v * 42]);
  const d = pts.map((p, i) => (i ? 'L' : 'M') + p[0].toFixed(1) + ',' + p[1].toFixed(1)).join(' ');
  h += `<path d="${d} L390,50 L24,50 Z" fill="rgba(37,99,235,0.10)"/><path d="${d}" fill="none" stroke="#2563EB" stroke-width="2"/>`;
  pts.forEach(p => { h += `<circle cx="${p[0].toFixed(1)}" cy="${p[1].toFixed(1)}" r="2.4" fill="#2563EB"/>`; });
  svg.innerHTML = h;
}

export function buildTaskPayload(forSubmit = false) {
  const isPro = mode === 'pro';
  if (task === 'swap') {
    const clipDur = state.swap.durMode === 'preview_5s' ? 5.0 : (state.swap.vidMeta?.duration || 15.0);
    const isRemake = state.swap.engine === 'viggle_swap' || state.swap.engine === 'viggle_edit';
    const body = {
      swap_engine: state.swap.engine || 'ref2va',
      checkpoint: isPro ? document.getElementById('psCkpt').value : 'auto',
      lora: isRemake ? 'none' : state.swap.lora,
      lora_strength: state.swap.loraStr,
      extra_loras: (isPro && !isRemake) ? _serializeExtraLoras('swap') : [],
      dit_quant: isPro ? (document.getElementById('psDitQuant')?.value || 'auto') : 'auto',
      attn_quant: isPro ? (document.getElementById('psAttnQuant')?.value || 'auto') : 'auto',
      vae_dec_quant: isPro ? (document.getElementById('psVaeDec')?.value || 'int8') : 'int8',
      text_encoder: isPro ? document.getElementById('psTextEnc').value : '',
      ref_tokens: (!isRemake && isPro) ? document.getElementById('psRefTokens').value : 'full',
      use_codecopsd: !isRemake && isPro && document.getElementById('psRefTokens').value === 'codec',
      ref_cache: isPro ? (document.getElementById('psRefCache')?.value || 'off') : 'off',
      pins: isRemake ? (state.swap.pins || '') : '',
      keyframe_until: isRemake ? (state.swap.keyframeUntil ?? 0.9) : 0.9,
      ref_mask: isPro ? state.swap.maskPath : '',
      role_image: state.swap.rolePath || (forSubmit ? '' : (state.swap.refmods.length ? '' : '<role_image>')),
      extra_ref_images: (!isPro && !isRemake) ? [] : state.swap.extraRefs.map(x => isRemake ? x.path : _formatRefWithModifiers(x)),
      refmods: _normalizeRefmodItems(state.swap.refmods),
      guide_video: state.swap.vidPath || (forSubmit ? '' : '<guide_video>'),
      role_desc: state.swap.roleDesc,
      target_desc: state.swap.target,
      custom_prompt: (isPro || state.swap.engine === 'viggle_edit') ? state.swap.customPrompt : '',
      char_type: state.swap.charType,
      prompt_style: isPro ? document.getElementById('pSwapStyle').value : 'concise',
      is_turnaround: state.swap.isTurnaround,
      keep_bg: isPro ? document.getElementById('psKeepBg').checked : true,
      // viggle_edit uses pins/keyframes (no blur preprocessing) — never leak a stale blurMode
      blur_mode: state.swap.engine === 'viggle_edit' ? 'none' : (state.swap.blurMode || 'none'),
      guide_mp: isPro ? document.getElementById('psGuideMp').value : 'auto',
      duration_mode: state.swap.durMode,
      start_sec: state.swap.startSec,
      aspect: state.swap.aspect,
      mp: state.swap.mp,
      size: state.swap.aspect === 'custom' ? getActiveCanvasSize('swap') : 'auto',
      steps: isPro ? Math.round(numOr(document.getElementById('psSteps').value, 0)) : 0,
      spark_mode: isPro ? (document.getElementById('psSpark')?.value || 'auto') : 'auto',
      spark_reblock_reuse: isPro ? (state.swap.sparkReblockReuse || document.getElementById('psSparkReblockReuse')?.value || 'on') : 'on',
      window_mode: isPro ? (document.getElementById('psWinMode')?.value || 'auto') : 'auto',
      window_frames: isPro ? Math.round(numOr(document.getElementById('psWinF')?.value, 141)) : 141,
      window_overlap: isPro ? Math.round(numOr(document.getElementById('psWinO')?.value, 39)) : 39,
      window_blend: isPro ? (document.getElementById('psWinBlend')?.value || 'auto') : 'auto',
      audio_mode: isPro ? document.getElementById('psAudio').value : 'auto',
      crf: isPro ? Math.round(numOr(document.getElementById('psCrf').value, 16)) : 16,
      pix_fmt: isPro ? document.getElementById('psPixFmt').value : 'yuv420p',
      cuda_graph: isPro ? document.getElementById('psCudaGraph').value : 'auto',
      seed: isPro ? Math.round(numOr(document.getElementById('psSeed').value, -1)) : -1,
      out_name: state.swap.outName || '',
      batch_count: Number(state.swap.batchCount) || 1,
      batch_seed_mode: state.swap.batchSeedMode || 'random',
      upscaler: state.swap.upscaler || 'off',
      upscaler_scale: Number(state.swap.upscalerScale) || 2,
      upscaler_quant: state.swap.upscalerQuant || 'int8',
      upscaler_detail: Number.isFinite(Number(state.swap.upscalerDetail)) ? Number(state.swap.upscalerDetail) : 1.0,
      upscaler_interval: Math.round(numOr(state.swap.upscalerInterval, 15)),
      upscaler_color_fix: state.swap.upscalerColorFix || 'lab',
      upscaler_tile: Math.round(numOr(state.swap.upscalerTile, 0)),
      latent_upscaler: state.swap.latentUpscaler || 'off',
      latent_upscaler_mode: state.swap.latentUpscalerMode || 'split',
      latent_upscaler_s1: state.swap.latentUpscalerS1 > 0 ? Math.round(numOr(state.swap.latentUpscalerS1, 0)) : 0,
      latent_upscaler_s2: state.swap.latentUpscalerS2 > 0 ? Math.round(numOr(state.swap.latentUpscalerS2, 0)) : 0,
      latent_upscaler_split_sigma: state.swap.latentUpscalerSplitSigma !== '' && state.swap.latentUpscalerSplitSigma != null ? Number(state.swap.latentUpscalerSplitSigma) : null,
      latent_upscaler_denoise: numOr(state.swap.latentUpscalerDenoise, 0.45),
      latent_upscaler_scale: Number(state.swap.latentUpscalerScale) || 2,
      latent_upscaler_size: state.swap.latentUpscalerSize || '',
      controlnet: isPro ? (state.swap.controlnet || 'off') : 'off',
      control_media: isPro ? (state.swap.controlMedia || '') : '',
      controlnet_strength: numOr(state.swap.controlStrength, 1.0),
      controlnet_start: numOr(state.swap.controlStart, 0.0),
      controlnet_end: numOr(state.swap.controlEnd, 1.0),
      dials: isPro ? _serializeDials('swap') : [],
      extra_args: isPro ? document.getElementById('psExtra').value : '',
      expert_override: isPro && expertOverride
    };
    if (!forSubmit) body.clip_duration = clipDur;
    return body;
  }
  if (task === 'upscale') {
    return {
      input_path: state.upscale.inputPath || '',
      upscaler: state.upscale.upscaler || 'relayvsr',
      scale: Number(state.upscale.scale) || 2,
      quant: state.upscale.quant || 'int8',
      detail: Number.isFinite(Number(state.upscale.detail)) ? Number(state.upscale.detail) : 1.0,
      interval: Math.round(numOr(state.upscale.interval, 15)),
      color_fix: state.upscale.colorFix || 'lab',
      batch_size: Math.round(numOr(state.upscale.batchSize, 0)),
      overlap: Math.round(numOr(state.upscale.overlap, 2)),
      tile: Math.round(numOr(state.upscale.tile, 0)),
      tile_overlap: Math.round(numOr(state.upscale.tileOverlap, 64)),
      noise: Math.max(0, Math.min(2, numOr(state.upscale.noise, 1.0))),
      crf: isPro ? Math.round(numOr(document.getElementById('puCrf')?.value, 16)) : 16,
      pix_fmt: isPro ? (document.getElementById('puPixFmt')?.value || 'yuv420p') : 'yuv420p',
      seed: isPro ? Math.round(numOr(document.getElementById('puSeed')?.value, -1)) : -1,
      out_name: state.upscale.outName || '',
      batch_count: Number(state.upscale.batchCount) || 1,
      batch_seed_mode: state.upscale.batchSeedMode || 'random',
      extra_args: isPro ? (document.getElementById('puExtra')?.value || '') : ''
    };
  }
  if (task === 'video') {
    const vsub = state.video.submode || 'standard';
    const isShotsRefmod = vsub === 'shots' && state.video.shotsMode === 'refmod';
    const isShotsFrames = vsub === 'shots' && !isShotsRefmod;
    const carrySampling = isPro || !!activeRecipeId || state.video.proCustomized;
    const dwdVal = carrySampling ? (document.getElementById('pvDwd')?.value || '') : '';
    const ckptVal = isPro
      ? (document.getElementById('pvCkpt')?.value || 'auto')
      : (dwdVal ? (document.getElementById('pvCkpt')?.value || 'auto') : 'auto');
    const cleanShots = vsub === 'shots'
      ? (state.video.shots || []).map(sh => {
          const copy = { prompt: String(sh.prompt || ''), seconds: Number(sh.seconds) || 5, chain: sh.chain !== false };
          // Preserve per-shot overrides verbatim (each maps to a valid --shots spec key)
          if (sh.frames != null && String(sh.frames).trim() !== '') copy.frames = Math.round(Number(sh.frames));
          if (sh.seed != null && String(sh.seed).trim() !== '') copy.seed = Math.round(Number(sh.seed));
          if (sh.cfg != null && String(sh.cfg).trim() !== '') copy.cfg = Number(sh.cfg);
          if (String(sh.prompt_neg || '').trim()) copy.prompt_neg = String(sh.prompt_neg);
          if (sh.lora) copy.lora = String(sh.lora);
          if (sh.sampler) copy.sampler = String(sh.sampler);
          if (sh.steps != null && String(sh.steps).trim() !== '') copy.steps = Math.round(Number(sh.steps));
          if (sh.knots) copy.knots = String(sh.knots);
          if (sh.shift) copy.shift = String(sh.shift);
          if (Array.isArray(sh.ref) && sh.ref.length) copy.ref = [...sh.ref];
          else if (typeof sh.ref === 'string' && sh.ref.trim()) copy.ref = sh.ref.trim();
          if (isShotsRefmod) {
            if (Array.isArray(sh.refmod) && sh.refmod.length) copy.refmod = [...sh.refmod];
            else if (typeof sh.refmod === 'string' && sh.refmod.trim()) copy.refmod = sh.refmod.trim();
          } else {
            if (sh.first_frame) copy.first_frame = sh.first_frame;
            if (sh.last_frame) copy.last_frame = sh.last_frame;
          }
          return copy;
        })
      : [];
    return {
      checkpoint: ckptVal,
      lora: state.video.lora, lora_strength: state.video.loraStr,
      lora_mode: isPro ? document.getElementById('pvLoraMode').value : 'auto',
      lora2: isPro ? document.getElementById('pvLora2').value : '',
      lora2_strength: isPro ? Math.max(0, Math.min(2, numOr(document.getElementById('pvLora2Str').value, 0.8))) : 0.8,
      extra_loras: isPro ? _serializeExtraLoras('video') : [],
      dwd_adapter: dwdVal,
      text_encoder: isPro ? document.getElementById('pvTextEnc').value : '',
      dit_quant: isPro ? document.getElementById('pvDitQuant').value : 'auto',
      attn_quant: isPro ? document.getElementById('pvAttnQuant').value : 'auto',
      vae_enc_quant: isPro ? document.getElementById('pvVaeEnc').value : 'auto',
      vae_dec_quant: isPro ? document.getElementById('pvVaeDec').value : 'auto',
      cuda_graph: isPro ? document.getElementById('pvCudaGraph').value : 'auto',
      ref_vlm_drop: isPro ? document.getElementById('pvRefVlmDrop').value : 'auto',
      ref_cache: isPro ? (document.getElementById('pvRefCache')?.value || 'off') : 'off',
      crf: isPro ? Math.round(numOr(document.getElementById('pvCrf').value, 16)) : 16,
      pix_fmt: isPro ? document.getElementById('pvPixFmt').value : 'yuv420p',
      prompt: vsub === 'shots' ? '' : state.video.prompt,
      prompt_neg: carrySampling ? (document.getElementById('pvNeg')?.value || '') : '',
      keep_raw_prompt: isPro ? document.getElementById('pvKeepRaw').checked : false,
      video_submode: vsub,
      ref_image: vsub === 'standard' ? state.video.singlePath : '',
      ref_items: vsub === 'multiref'
        ? state.video.multiItems.map(x => _formatRefWithModifiers(x))
        : (vsub === 'shots' ? (state.video.shotsRefs || []).map(x => _formatRefWithModifiers(x)) : []),
      first_frame: (vsub === 'fl2va' || isShotsFrames) ? state.video.firstPath : '',
      last_frame: (vsub === 'fl2va' || isShotsFrames) ? state.video.lastPath : '',
      audio_file: state.video.audioMode === 'custom_file' ? state.video.audioPath : '',
      canvas_path: vsub === 'inpaint' ? state.video.canvasPath : '',
      mask_path: vsub === 'inpaint' ? state.video.maskPath : '',
      mask_invert: vsub === 'inpaint' ? !!state.video.maskInvert : false,
      mask_grow: vsub === 'inpaint' ? Math.round(numOr(state.video.maskGrow, 0)) : 0,
      mask_feather: vsub === 'inpaint' ? Math.round(numOr(state.video.maskFeather, 0)) : 0,
      denoise: vsub === 'inpaint' ? (Number(state.video.denoise) || 0.85) : 0.85,
      diff_diffusion: vsub === 'inpaint' ? (state.video.diffDiffusion || 'auto') : 'auto',
      facefix: vsub === 'inpaint' ? !!state.video.facefix : false,
      refmods: (vsub !== 'shots' || isShotsRefmod) ? _normalizeRefmodItems(state.video.refmods) : [],
      shots: cleanShots,
      shots_follow_first: state.video.shotsFollowFirst !== false,
      shots_split_export: !!state.video.shotsSplitExport,
      aspect: state.video.aspect,
      mp: state.video.mp,
      size: state.video.aspect === 'custom' ? getActiveCanvasSize('video') : '',
      seconds: state.video.seconds,
      sampler: carrySampling ? document.getElementById('pvSampler').value : 'auto',
      steps: carrySampling ? Math.round(numOr(document.getElementById('pvSteps').value, 0)) : 0,
      cfg: carrySampling ? (Number(document.getElementById('pvCfg').value) || 1.0) : 1.0,
      shift: carrySampling ? document.getElementById('pvShift').value.trim() : '',
      knots: carrySampling ? document.getElementById('pvKnots').value.trim() : '',
      spark_mode: carrySampling ? document.getElementById('pvSpark').value : 'auto',
      spark_reblock_reuse: isPro ? (state.video.sparkReblockReuse || document.getElementById('pvSparkReblockReuse')?.value || 'on') : 'on',
      spark_tau: carrySampling && document.getElementById('pvTau').value ? Number(document.getElementById('pvTau').value) : null,
      spark_warmup: carrySampling && document.getElementById('pvWarm').value ? Number(document.getElementById('pvWarm').value) : null,
      spark_min_rows: carrySampling && document.getElementById('pvMinRows').value ? Number(document.getElementById('pvMinRows').value) : null,
      step_cache: carrySampling ? document.getElementById('pvStepCache').value : 'off',
      window_mode: isPro ? document.getElementById('pvWinMode').value : (dwdVal ? 'off' : 'auto'),
      window_frames: isPro ? Math.round(numOr(document.getElementById('pvWinF').value, 141)) : 141,
      window_overlap: isPro ? Math.round(numOr(document.getElementById('pvWinO').value, 39)) : 39,
      window_blend: isPro ? document.getElementById('pvWinBlend').value : 'auto',
      window_rope: isPro ? document.getElementById('pvWinRope').value : 'local',
      audio_mode: state.video.audioMode,
      seed: isPro ? Math.round(numOr(document.getElementById('pvSeed').value, -1)) : -1,
      out_name: state.video.outName || '',
      batch_count: Number(state.video.batchCount) || 1,
      batch_seed_mode: state.video.batchSeedMode || 'random',
      upscaler: state.video.upscaler || 'off',
      upscaler_scale: Number(state.video.upscalerScale) || 2,
      upscaler_quant: state.video.upscalerQuant || 'int8',
      upscaler_detail: Number.isFinite(Number(state.video.upscalerDetail)) ? Number(state.video.upscalerDetail) : 1.0,
      upscaler_interval: Math.round(numOr(state.video.upscalerInterval, 15)),
      upscaler_color_fix: state.video.upscalerColorFix || 'lab',
      upscaler_tile: Math.round(numOr(state.video.upscalerTile, 0)),
      latent_upscaler: state.video.latentUpscaler || 'off',
      latent_upscaler_mode: state.video.latentUpscalerMode || 'split',
      latent_upscaler_s1: state.video.latentUpscalerS1 > 0 ? Math.round(numOr(state.video.latentUpscalerS1, 0)) : 0,
      latent_upscaler_s2: state.video.latentUpscalerS2 > 0 ? Math.round(numOr(state.video.latentUpscalerS2, 0)) : 0,
      latent_upscaler_split_sigma: state.video.latentUpscalerSplitSigma !== '' && state.video.latentUpscalerSplitSigma != null ? Number(state.video.latentUpscalerSplitSigma) : null,
      latent_upscaler_denoise: numOr(state.video.latentUpscalerDenoise, 0.45),
      latent_upscaler_scale: Number(state.video.latentUpscalerScale) || 2,
      latent_upscaler_size: state.video.latentUpscalerSize || '',
      controlnet: isPro ? (state.video.controlnet || 'off') : 'off',
      control_media: isPro ? (state.video.controlMedia || '') : '',
      controlnet_strength: numOr(state.video.controlStrength, 1.0),
      controlnet_start: numOr(state.video.controlStart, 0.0),
      controlnet_end: numOr(state.video.controlEnd, 1.0),
      dials: isPro ? _serializeDials('video') : [],
      extra_args: isPro ? document.getElementById('pvExtra').value : '',
      expert_override: isPro && expertOverride
    };
  }
  const imgSub = state.image.submode || 'standard';
  const isImgInpaint = imgSub === 'inpaint';
  return {
    image_submode: imgSub,
    checkpoint: isPro ? document.getElementById('piCkpt').value : 'auto',
    lora: state.image.lora, lora_strength: state.image.loraStr,
    extra_loras: isPro ? _serializeExtraLoras('image') : [],
    image_vae: isPro ? document.getElementById('piImgVae').value : 'auto',
    text_encoder: isPro ? document.getElementById('piTextEnc').value : '',
    prompt: state.image.prompt,
    keep_raw_prompt: isPro ? document.getElementById('piKeepRaw').checked : false,
    aspect: state.image.aspect,
    megapixels: state.image.mp,
    size: state.image.aspect === 'custom' ? getActiveCanvasSize('image') : '',
    ref_images: state.image.refs.map(x => _formatRefWithModifiers(x)),
    canvas_path: isImgInpaint ? state.image.canvasPath : '',
    mask_path: isImgInpaint ? state.image.maskPath : '',
    mask_invert: isImgInpaint ? !!state.image.maskInvert : false,
    mask_grow: isImgInpaint ? (Number(state.image.maskGrow) || 0) : 0,
    mask_feather: isImgInpaint ? (Number(state.image.maskFeather) || 0) : 0,
    denoise: isImgInpaint ? (Number(state.image.denoise) || 0.75) : 0.75,
    diff_diffusion: isImgInpaint ? (state.image.diffDiffusion || 'auto') : 'auto',
    facefix: isImgInpaint ? !!state.image.facefix : false,
    refmods: _normalizeRefmodItems(state.image.refmods),
    steps: isPro ? Math.round(numOr(document.getElementById('piSteps').value, 0)) : 0,
    cfg: isPro ? (Number(document.getElementById('piCfg').value) || 1.0) : 1.0,
    seed: isPro ? Math.round(numOr(document.getElementById('piSeed').value, -1)) : -1,
    out_name: state.image.outName || '',
    batch_count: Number(state.image.batchCount) || 1,
    batch_seed_mode: state.image.batchSeedMode || 'random',
    upscaler: state.image.upscaler || 'off',
    upscaler_scale: Number(state.image.upscalerScale) || 2,
    upscaler_quant: state.image.upscalerQuant || 'int8',
    upscaler_detail: Number.isFinite(Number(state.image.upscalerDetail)) ? Number(state.image.upscalerDetail) : 1.0,
    upscaler_interval: Math.round(numOr(state.image.upscalerInterval, 15)),
    upscaler_color_fix: state.image.upscalerColorFix || 'lab',
    upscaler_tile: Math.round(numOr(state.image.upscalerTile, 0)),
    color_match: state.image.colorMatch || 'off',
    dials: isPro ? _serializeDials('image') : [],
    extra_args: isPro ? document.getElementById('piExtra').value : '',
    expert_override: isPro && expertOverride
  };
}

export function renderModelReadiness(result) {
  modelReadiness = result;
  const ready = Boolean(result?.ready);
  const reasons = result?.reasons || [];
  for (const prefix of ['b', 'p']) {
    const panel = document.getElementById(prefix + 'ModelReadiness');
    if (!panel) continue;
    panel.classList.toggle('is-blocked', reasons.length > 0);
    const message = panel.querySelector('span');
    if (message) message.textContent = ready ? '当前模式模型已就绪' : (reasons.join('；') || '正在检查当前模式的模型…');
    panel.querySelector('button')?.classList.toggle('hidden', ready || !reasons.length);
    for (const id of [prefix + 'Cta', prefix + 'QueueAdd']) {
      const button = document.getElementById(id);
      if (!button) continue;
      button.disabled = !ready;
    }
  }
}

export function openModelReadinessDetails() {
  openModal('modelsModal');
  const fold = document.getElementById('mgrDetailsFold');
  if (fold) fold.open = true;
}

export function schedulePreview(immediate = false) {
  updateStepSummaries();
  if (_workspacePrefsReady) saveWorkspacePrefs();
  if (appStatus) {
    const p = buildTaskPayload(false);
    const key = JSON.stringify([task, appStatus.config?.models_dir, p.swap_engine, p.video_submode,
      p.image_submode, p.checkpoint, p.lora, p.lora2, p.extra_loras, p.text_encoder, p.image_vae, p.upscaler]);
    if (key !== readinessKey) {
      readinessKey = key;
      renderModelReadiness(null);
    }
  }
  ++previewSeq;
  clearTimeout(previewTimer);
  previewTimer = setTimeout(runLivePreview, immediate ? 15 : 130);
}

export function updateCli() {
  schedulePreview();
}

export async function applyFixPatch(patch) {
  if (!patch || typeof patch !== 'object') return;
  if (patch.recipe_id) {
    applyRecipe(patch.recipe_id, { preserveCanvas: true });
    return;
  }
  const setOptVal = (id, v) => { const el = document.getElementById(id); if (el && v != null) el.value = v; };
  if (task === 'upscale') {
    if (patch.upscaler != null) syncUpscaleField('upscaler', patch.upscaler);
    if (patch.scale != null || patch.upscaler_scale != null) syncUpscaleField('scale', patch.scale ?? patch.upscaler_scale);
    if (patch.quant != null || patch.upscaler_quant != null) syncUpscaleField('quant', patch.quant ?? patch.upscaler_quant);
    if (patch.tile != null || patch.upscaler_tile != null) syncUpscaleField('tile', patch.tile ?? patch.upscaler_tile);
    if (patch.tile_overlap != null) syncUpscaleField('tileOverlap', patch.tile_overlap);
    if (patch.overlap != null) syncUpscaleField('overlap', patch.overlap);
    if (patch.batch_size != null) syncUpscaleField('batchSize', patch.batch_size);
    if (patch.noise != null) syncUpscaleField('noise', patch.noise);
    if (patch.detail != null) syncUpscaleField('detail', patch.detail);
    if (patch.interval != null) syncUpscaleField('interval', patch.interval);
    if (patch.color_fix != null) syncUpscaleField('colorFix', patch.color_fix);
    if (patch.extra_args != null) setOptVal('puExtra', patch.extra_args);
  } else if (task === 'video') {
    if (patch.checkpoint != null) document.getElementById('pvCkpt').value = patch.checkpoint;
    if (patch.dit_quant != null) document.getElementById('pvDitQuant').value = patch.dit_quant;
    if (patch.attn_quant != null) document.getElementById('pvAttnQuant').value = patch.attn_quant;
    if (patch.vae_enc_quant != null) document.getElementById('pvVaeEnc').value = patch.vae_enc_quant;
    if (patch.vae_dec_quant != null) document.getElementById('pvVaeDec').value = patch.vae_dec_quant;
    if (patch.ref_cache != null) document.getElementById('pvRefCache').value = patch.ref_cache;
    if (patch.lora_mode != null) document.getElementById('pvLoraMode').value = patch.lora_mode;
    if (patch.lora2 != null) document.getElementById('pvLora2').value = patch.lora2;
    if (Array.isArray(patch.extra_loras)) { state.video.extraLoras = patch.extra_loras.map(x => ({ ...x })); renderExtraLoras('video'); }
    if (patch.extra_lora_mode != null && Array.isArray(state.video.extraLoras)) {
      state.video.extraLoras.forEach(x => { if (x.mode === 'fold' || x.mode === 'auto') x.mode = patch.extra_lora_mode; });
      renderExtraLoras('video');
    }
    if (patch.dwd_adapter != null) document.getElementById('pvDwd').value = patch.dwd_adapter;
    refreshCompatibilitySelects();
    if (patch.lora != null) syncVidField('lora', patch.lora, { skipAlign: true });
    if (patch.sampler != null) { document.getElementById('pvSampler').value = patch.sampler; state.video.proCustomized = true; }
    if (patch.steps != null) { document.getElementById('pvSteps').value = patch.steps; state.video.proCustomized = true; }
    if (patch.knots != null) { document.getElementById('pvKnots').value = patch.knots; state.video.proCustomized = true; }
    if (patch.shift != null) { document.getElementById('pvShift').value = patch.shift; state.video.proCustomized = true; }
    if (patch.cfg != null) {
      document.getElementById('pvCfg').value = patch.cfg;
      document.getElementById('pvNegWrap').classList.toggle('hidden', Number(patch.cfg) <= 1);
      state.video.proCustomized = true;
    }
    if (patch.step_cache != null) { document.getElementById('pvStepCache').value = patch.step_cache; state.video.proCustomized = true; }
    if (patch.spark_mode != null) { document.getElementById('pvSpark').value = patch.spark_mode; state.video.proCustomized = true; }
    if ('spark_tau' in patch) document.getElementById('pvTau').value = patch.spark_tau ?? '';
    if ('spark_warmup' in patch) document.getElementById('pvWarm').value = patch.spark_warmup ?? '';
    if ('spark_min_rows' in patch) document.getElementById('pvMinRows').value = patch.spark_min_rows ?? '';
    if (patch.window_mode != null) {
      document.getElementById('pvWinMode').value = patch.window_mode;
      document.getElementById('pvWinManualRow').classList.toggle('hidden', patch.window_mode !== 'manual');
    }
    if (patch.window_frames != null) document.getElementById('pvWinF').value = patch.window_frames;
    if (patch.window_overlap != null) document.getElementById('pvWinO').value = patch.window_overlap;
    if (patch.window_blend != null) document.getElementById('pvWinBlend').value = patch.window_blend;
    if (patch.denoise != null) syncInpaintField('video', 'denoise', patch.denoise);
    if (patch.aspect != null) syncVidField('aspect', patch.aspect);
    if (patch.size != null) {
      const pair = _parseSizePairJs(patch.size, 2560);
      if (pair) { state.video.customW = pair[0]; state.video.customH = pair[1]; syncVidField('aspect', 'custom'); }
    }
    if (patch.mp != null) syncVidField('mp', patch.mp);
    if (patch.seconds != null) {
      const s = String(patch.seconds);
      if (['2.5', '3', '5', '10', '15', '20', '30', '45', '60', '90', '120'].includes(s)) onVidDurPreset('p', s);
      else { onVidDurPreset('p', 'custom'); syncVidField('seconds', patch.seconds, { keepCustom: true }); }
    }
    if (patch.audio_mode != null) syncVidField('audio', patch.audio_mode);
    if (patch.video_submode != null) setVidSubmode(patch.video_submode);
    if (patch.upscaler != null) syncChainedUpscale('video', 'upscaler', patch.upscaler);
    if (patch.upscaler_scale != null) syncChainedUpscale('video', 'scale', patch.upscaler_scale);
    if (patch.upscaler_quant != null) syncChainedUpscale('video', 'quant', patch.upscaler_quant);
    if (patch.upscaler_detail != null) syncChainedUpscale('video', 'detail', patch.upscaler_detail);
    if (patch.upscaler_interval != null) syncChainedUpscale('video', 'interval', patch.upscaler_interval);
    if (patch.upscaler_color_fix != null) syncChainedUpscale('video', 'colorFix', patch.upscaler_color_fix);
    if (patch.upscaler_tile != null) syncChainedUpscale('video', 'tile', patch.upscaler_tile);
    if (patch.latent_upscaler != null) syncLatentUpscale('video', 'latentUpscaler', patch.latent_upscaler);
    if (patch.latent_upscaler_mode != null) { setOptVal('pvLuMode', patch.latent_upscaler_mode); syncLatentUpscale('video', 'mode', patch.latent_upscaler_mode); }
    if (patch.latent_upscaler_s1 != null) { setOptVal('pvLuS1', patch.latent_upscaler_s1 || ''); syncLatentUpscale('video', 's1', patch.latent_upscaler_s1); }
    if (patch.latent_upscaler_s2 != null) { setOptVal('pvLuS2', patch.latent_upscaler_s2 || ''); syncLatentUpscale('video', 's2', patch.latent_upscaler_s2); }
    if ('latent_upscaler_split_sigma' in patch) { setOptVal('pvLuSplitSigma', patch.latent_upscaler_split_sigma ?? ''); syncLatentUpscale('video', 'splitSigma', patch.latent_upscaler_split_sigma ?? ''); }
    if (patch.latent_upscaler_denoise != null) { setOptVal('pvLuDenoise', patch.latent_upscaler_denoise); syncLatentUpscale('video', 'denoise', patch.latent_upscaler_denoise); }
    if (patch.latent_upscaler_size != null) { setOptVal('pvLuSize', patch.latent_upscaler_size); syncLatentUpscale('video', 'size', patch.latent_upscaler_size); }
    if (patch.latent_upscaler_scale != null) { setOptVal('pvLuScaleSel', String(patch.latent_upscaler_scale)); syncLatentUpscale('video', 'scaleSel', patch.latent_upscaler_scale); }
    if (patch.controlnet != null) syncControlField('video', 'controlnet', patch.controlnet);
    if (patch.control_media != null && !patch.control_media) clearControlMedia('video');
    if (patch.controlnet_strength != null) { setOptVal('pvCnStr', patch.controlnet_strength); syncControlField('video', 'strength', patch.controlnet_strength); }
    if (patch.controlnet_start != null) { setOptVal('pvCnStart', patch.controlnet_start); syncControlField('video', 'start', patch.controlnet_start); }
    if (patch.controlnet_end != null) { setOptVal('pvCnEnd', patch.controlnet_end); syncControlField('video', 'end', patch.controlnet_end); }
    if (Array.isArray(patch.dials)) { state.video.dials = []; renderDialList('video'); }
    if (patch.spark_reblock_reuse != null) syncSparkReblockReuse('video', patch.spark_reblock_reuse);
    if (patch.ai_split_beats != null) {
      await aiVideoPrompt(null, { forceBeats: Number(patch.ai_split_beats) });
    }
    if (patch.extra_args != null) document.getElementById('pvExtra').value = patch.extra_args;
    if (state.video.proCustomized && activeRecipeId) {
      activeRecipeId = '';
      renderRecipePills();
      syncBeginnerRecipeSelect();
      updateBeginnerSyncBanner();
    }
    drawSig();
  } else if (task === 'swap') {
    if (patch.swap_engine != null) setSwapEngine(patch.swap_engine, { preserveCkpt: patch.checkpoint == null, preserveMp: true, silent: true });
    if (patch.checkpoint != null) document.getElementById('psCkpt').value = patch.checkpoint;
    if (patch.dit_quant != null) document.getElementById('psDitQuant').value = patch.dit_quant;
    if (patch.attn_quant != null) document.getElementById('psAttnQuant').value = patch.attn_quant;
    if (patch.vae_dec_quant != null) document.getElementById('psVaeDec').value = patch.vae_dec_quant;
    if (patch.ref_cache != null) document.getElementById('psRefCache').value = patch.ref_cache;
    if (patch.pins != null) syncSwapField('pins', patch.pins);
    if (patch.duration_mode != null) syncSwapField('dur', patch.duration_mode);
    if (patch.keyframe_until != null) syncSwapField('keyframeUntil', patch.keyframe_until);
    if (patch.ref_mask != null) {
      state.swap.maskPath = String(patch.ref_mask || '');
      const clrBtn = document.getElementById('psMaskClr');
      if (clrBtn) clrBtn.classList.toggle('hidden', !state.swap.maskPath);
      const mBtn = document.getElementById('psMaskBtn');
      if (mBtn) mBtn.textContent = _shotBaseName(state.swap.maskPath) || '上传黑白遮罩 (可选)';
    }
    refreshCompatibilitySelects();
    if (patch.lora != null) syncSwapField('lora', patch.lora);
    if (patch.lora_mode != null) setOptVal('psLoraMode', patch.lora_mode);
    if (patch.lora2 != null) setOptVal('psLora2', patch.lora2);
    if (Array.isArray(patch.extra_loras)) { state.swap.extraLoras = patch.extra_loras.map(x => ({ ...x })); renderExtraLoras('swap'); }
    if (patch.extra_lora_mode != null && Array.isArray(state.swap.extraLoras)) {
      state.swap.extraLoras.forEach(x => { if (x.mode === 'fold' || x.mode === 'auto') x.mode = patch.extra_lora_mode; });
      renderExtraLoras('swap');
    }
    if (patch.ref_tokens != null) document.getElementById('psRefTokens').value = patch.ref_tokens;
    if (patch.steps != null) document.getElementById('psSteps').value = patch.steps;
    if (patch.cfg != null) setOptVal('psCfg', patch.cfg);
    if (patch.sampler != null) setOptVal('psSampler', patch.sampler);
    if (patch.knots != null) setOptVal('psKnots', patch.knots);
    if (patch.shift != null) setOptVal('psShift', patch.shift);
    if (patch.step_cache != null) setOptVal('psStepCache', patch.step_cache);
    if (patch.spark_mode != null) setOptVal('psSpark', patch.spark_mode);
    if ('spark_tau' in patch) setOptVal('psTau', patch.spark_tau ?? '');
    if ('spark_warmup' in patch) setOptVal('psWarm', patch.spark_warmup ?? '');
    if ('spark_min_rows' in patch) setOptVal('psMinRows', patch.spark_min_rows ?? '');
    if (patch.window_mode != null) {
      document.getElementById('psWinMode').value = patch.window_mode;
      document.getElementById('psWinManualRow').classList.toggle('hidden', patch.window_mode !== 'manual');
    }
    if (patch.window_frames != null) document.getElementById('psWinF').value = patch.window_frames;
    if (patch.window_overlap != null) document.getElementById('psWinO').value = patch.window_overlap;
    if (patch.window_blend != null) { const wbEl = document.getElementById('psWinBlend'); if (wbEl) wbEl.value = patch.window_blend; }
    if (patch.aspect != null) syncSwapField('aspect', patch.aspect);
    if (patch.size != null) {
      const pair = _parseSizePairJs(patch.size, 2560);
      if (pair) { state.swap.customW = pair[0]; state.swap.customH = pair[1]; syncSwapField('aspect', 'custom'); }
    }
    if (patch.mp != null) syncSwapField('mp', patch.mp);
    if (patch.upscaler != null) syncChainedUpscale('swap', 'upscaler', patch.upscaler);
    if (patch.upscaler_scale != null) syncChainedUpscale('swap', 'scale', patch.upscaler_scale);
    if (patch.upscaler_quant != null) syncChainedUpscale('swap', 'quant', patch.upscaler_quant);
    if (patch.upscaler_detail != null) syncChainedUpscale('swap', 'detail', patch.upscaler_detail);
    if (patch.upscaler_interval != null) syncChainedUpscale('swap', 'interval', patch.upscaler_interval);
    if (patch.upscaler_color_fix != null) syncChainedUpscale('swap', 'colorFix', patch.upscaler_color_fix);
    if (patch.upscaler_tile != null) syncChainedUpscale('swap', 'tile', patch.upscaler_tile);
    if (patch.latent_upscaler != null) syncLatentUpscale('swap', 'latentUpscaler', patch.latent_upscaler);
    if (patch.latent_upscaler_mode != null) { setOptVal('psLuMode', patch.latent_upscaler_mode); syncLatentUpscale('swap', 'mode', patch.latent_upscaler_mode); }
    if (patch.latent_upscaler_s1 != null) { setOptVal('psLuS1', patch.latent_upscaler_s1 || ''); syncLatentUpscale('swap', 's1', patch.latent_upscaler_s1); }
    if (patch.latent_upscaler_s2 != null) { setOptVal('psLuS2', patch.latent_upscaler_s2 || ''); syncLatentUpscale('swap', 's2', patch.latent_upscaler_s2); }
    if ('latent_upscaler_split_sigma' in patch) { setOptVal('psLuSplitSigma', patch.latent_upscaler_split_sigma ?? ''); syncLatentUpscale('swap', 'splitSigma', patch.latent_upscaler_split_sigma ?? ''); }
    if (patch.latent_upscaler_denoise != null) { setOptVal('psLuDenoise', patch.latent_upscaler_denoise); syncLatentUpscale('swap', 'denoise', patch.latent_upscaler_denoise); }
    if (patch.latent_upscaler_size != null) { setOptVal('psLuSize', patch.latent_upscaler_size); syncLatentUpscale('swap', 'size', patch.latent_upscaler_size); }
    if (patch.latent_upscaler_scale != null) { setOptVal('psLuScaleSel', String(patch.latent_upscaler_scale)); syncLatentUpscale('swap', 'scaleSel', patch.latent_upscaler_scale); }
    if (patch.controlnet != null) syncControlField('swap', 'controlnet', patch.controlnet);
    if (patch.control_media != null && !patch.control_media) clearControlMedia('swap');
    if (Array.isArray(patch.dials)) { state.swap.dials = []; renderDialList('swap'); }
    if (patch.spark_reblock_reuse != null) syncSparkReblockReuse('swap', patch.spark_reblock_reuse);
    if (patch.extra_args != null) document.getElementById('psExtra').value = patch.extra_args;
  } else {
    if (patch.aspect != null) syncImgField('aspect', patch.aspect);
    if (patch.size != null) {
      const pair = _parseSizePairJs(patch.size, 6144);
      if (pair) { state.image.customW = pair[0]; state.image.customH = pair[1]; syncImgField('aspect', 'custom'); }
    }
    if (patch.checkpoint != null) document.getElementById('piCkpt').value = patch.checkpoint;
    if (patch.denoise != null) syncInpaintField('image', 'denoise', patch.denoise);
    if (patch.facefix != null) syncInpaintField('image', 'facefix', !!patch.facefix);
    if (patch.diff_diffusion != null) syncInpaintField('image', 'diffDiffusion', patch.diff_diffusion);
    refreshCompatibilitySelects();
    if (patch.lora != null) syncImgField('lora', patch.lora);
    if (Array.isArray(patch.extra_loras)) { state.image.extraLoras = patch.extra_loras.map(x => ({ ...x })); renderExtraLoras('image'); }
    if (patch.extra_lora_mode != null && Array.isArray(state.image.extraLoras)) {
      state.image.extraLoras.forEach(x => { if (x.mode === 'fold' || x.mode === 'auto') x.mode = patch.extra_lora_mode; });
      renderExtraLoras('image');
    }
    if (patch.steps != null) document.getElementById('piSteps').value = patch.steps;
    if (patch.cfg != null) document.getElementById('piCfg').value = patch.cfg;
    if (patch.sampler != null) setOptVal('piSampler', patch.sampler);
    if (patch.knots != null) setOptVal('piKnots', patch.knots);
    if (patch.dit_quant != null) setOptVal('piDitQuant', patch.dit_quant);
    if (patch.attn_quant != null) setOptVal('piAttnQuant', patch.attn_quant);
    if (patch.vae_dec_quant != null) setOptVal('piVaeDec', patch.vae_dec_quant);
    updateImgEngineBadge();
    if (patch.upscaler != null) syncChainedUpscale('image', 'upscaler', patch.upscaler);
    if (patch.upscaler_scale != null) syncChainedUpscale('image', 'scale', patch.upscaler_scale);
    if (patch.upscaler_quant != null) syncChainedUpscale('image', 'quant', patch.upscaler_quant);
    if (patch.upscaler_detail != null) syncChainedUpscale('image', 'detail', patch.upscaler_detail);
    if (patch.upscaler_interval != null) syncChainedUpscale('image', 'interval', patch.upscaler_interval);
    if (patch.upscaler_color_fix != null) syncChainedUpscale('image', 'colorFix', patch.upscaler_color_fix);
    if (patch.upscaler_tile != null) syncChainedUpscale('image', 'tile', patch.upscaler_tile);
    if (patch.extra_args != null) document.getElementById('piExtra').value = patch.extra_args;
  }
  if (!(task === 'video' && aiVidPromptFailed)) toast('已一键修复参数冲突');
  aiVidPromptFailed = false;
  schedulePreview(true);
}

export function renderConflictsAndVram(plan) {
  lastPreviewPlan = plan;
  const out = document.getElementById('pCliOut');
  if (out && plan.cmd_display) out.textContent = plan.cmd_display;

  // Render VRAM bar identically in Beginner & Pro
  const vp = plan.vram_plan || {};
  const bar = document.getElementById(mode === 'beginner' ? 'bOomBar' : 'pOomBar');
  const txt = document.getElementById(mode === 'beginner' ? 'bOomTxt' : 'pOomTxt');
  const pol = document.getElementById(mode === 'beginner' ? 'bOomPolicy' : 'pOomPolicy');
  const fix = document.getElementById(mode === 'beginner' ? 'bOomFix' : 'pOomFix');
  if (bar && txt) {
    bar.className = 'oom-bar' + (vp.level === 'err' ? ' err' : (vp.level === 'warn' ? ' warn' : ''));
    txt.textContent = vp.summary || '硬件就绪';
    if (pol) {
      const polText = String(vp.active_policy_summary || '').trim();
      pol.textContent = polText;
      pol.classList?.toggle('hidden', !polText);
    }
    if (fix) fix.classList.toggle('hidden', !(vp.commit_tight || vp.stream_floor_tight || (vp.level === 'warn' && vp.anti_wddm_triggered && task !== 'image')));
  }
  if (task === 'video' || task === 'swap') {
    _refreshRefineStepsHint(task, plan.latent_upscaler_meta || null);
  }

  // Render L0-L6 conflicts in BOTH Beginner & Pro boxes
  const conflicts = plan.conflicts || [];
  applyFieldHighlights(conflicts);
  enforceManualFoolproofing();
  const box = document.getElementById(mode === 'beginner' ? 'bConflictBox' : 'pConflictBox');
  const otherBox = document.getElementById(mode === 'beginner' ? 'pConflictBox' : 'bConflictBox');
  if (otherBox) otherBox.classList.add('hidden');
  if (box) {
    if (!conflicts.length) {
      box.classList.add('hidden');
      box.innerHTML = '';
    } else {
      box.classList.remove('hidden');
      box.innerHTML = conflicts.map((c, idx) => {
        const cls = c.severity === 'error' ? 'err' : (c.severity === 'warn' ? 'warn' : 'info');
        const icon = c.severity === 'error' ? '⛔' : (c.severity === 'warn' ? '⚠' : 'ℹ');
        const hasFix = c.fix_label && c.fix_patch && Object.keys(c.fix_patch).length > 0;
        return `<div class="conflict-item ${cls}">
          <div class="conflict-msg">
            <span class="layer-tag mono">${esc(c.layer || 'L3')}</span>
            <span>${icon} ${esc(c.message)}</span>
          </div>
          ${hasFix ? `<button class="btn btn-sm" onclick="applyFixPatch(lastPreviewPlan.conflicts[${idx}].fix_patch)">${esc(c.fix_label)}</button>` : ''}
        </div>`;
      }).join('');
    }
  }
}

export async function runLivePreview() {
  if (!appStatus) return;
  clearTimeout(previewTimer);
  const seq = ++previewSeq;
  try {
    const plan = await fetchWithAbort('preview-cmd', '/api/preview-cmd', {
      method: 'POST',
      body: JSON.stringify({ task, mode, params: buildTaskPayload(false) })
    });
    if (seq !== previewSeq) return;
    renderConflictsAndVram(plan);
    renderModelReadiness(plan.readiness);
  } catch (err) {
    if (err && err.name === 'AbortError') return;
    if (seq === previewSeq) renderModelReadiness({ready: false, reasons: ['模型检查暂不可用，请刷新后重试']});
  }
}


export function openPreflightModal(plan) {
  preflightPlan = plan;
  const eff = plan.effective || {};
  const vp = plan.vram_plan || {};
  const conflicts = plan.conflicts || [];
  const hasErr = !!plan.has_errors;
  const hasFixable = conflicts.some(c => c.fix_patch && Object.keys(c.fix_patch).length > 0);

  document.getElementById('pfTitle').textContent = hasErr
    ? '⛔ 运行前最终参数检查：发现阻断冲突'
    : (plan.has_warnings ? '⚠ 运行前最终参数检查：发现风险 / 自动保护提醒' : '✅ 参数体检通过，可立即运行');
  document.getElementById('pfSub').textContent = hasErr
    ? '以下参数冲突会导致引擎报错、画质崩坏或严重降速，请先一键修复后再启动。'
    : (plan.has_warnings ? '未发现阻断性错误，但检测到性能/显存风险提示，建议一键优化或确认后继续。' : '所有 L0–L6 优先级规则与显存安全线已全部通过！');

  // Standalone upscale renders ONLY clean upscaler chips — no bogus DiT/LoRA/canvas/
  // single-pass/(串联) chips that only make sense for generation tasks.
  const chips = task === 'upscale'
    ? [
        ...(eff.gpu_count > 1 || eff.gpu_device > 0 ? [`GPU #${eff.gpu_device}`] : []),
        `独立超分: ${eff.upscaler || 'relayvsr'}`,
        ...(eff.scale ? [`${Number(eff.scale)}×`] : []),
        ...(eff.gpu_limit > 0 ? [`GPU上限: ${eff.gpu_limit}%`] : []),
        eff.vram_budget ? `按块流式: ${eff.vram_budget}` : '全块常驻',
      ]
    : [
        ...(eff.gpu_count > 1 || eff.gpu_device > 0 ? [`GPU #${eff.gpu_device}`] : []),
        ...(eff.swap_engine === 'viggle_swap' ? ['Viggle Remake 换人 (6步)'] : (eff.swap_engine === 'viggle_edit' ? ['Viggle Remake 编辑 (6步)'] : [])),
        ...(eff.pins ? [`Pins: ${eff.pins}`] : []),
        ...(eff.attn_quant === 'fp4' ? ['Attn: FP4 (50系)'] : []),
        ...(eff.ref_cache && eff.ref_cache !== 'off' ? [`RefCache: ${eff.ref_cache}`] : []),
        `底座: ${eff.checkpoint || 'auto'}`,
        `LoRA: ${eff.lora || 'none'}`,
        `画布: ${eff.size || '-'} · ${eff.frames || 1}f`,
        ...(eff.video_submode === 'shots' && eff.shots_count ? [`故事板连拍: ${eff.shots_count} 镜`] : []),
        ...((eff.refmods || []).length ? [`RefMod: ${eff.refmods.length}`] : []),
        ...(eff.gpu_limit > 0 ? [`GPU上限: ${eff.gpu_limit}%`] : []),
        eff.use_window ? `分窗: ${eff.actual_windows || 2}窗 (${eff.window_frames}/${eff.window_overlap}f)` : '单次整段直出',
        eff.vram_budget ? `按块流式: ${eff.vram_budget}` : '全块常驻',
        ...(eff.upscaler && eff.upscaler !== 'off'
          ? [`超分: ${eff.upscaler_family === 'relayvsr' ? 'RelayVSR' : 'SeedVR2'} (串联)`]
          : []),
      ];
  document.getElementById('pfSnap').innerHTML = chips.map(t => `<span class="pf-chip">${esc(t)}</span>`).join('');

  const listEl = document.getElementById('pfList');
  if (!conflicts.length) {
    listEl.innerHTML = `<div class="conflict-item info"><div class="conflict-msg"><span class="layer-tag mono">OK</span><span>✅ 全部参数无冲突，已通过实时显存体检。</span></div></div>`;
  } else {
    listEl.innerHTML = conflicts.map((c, idx) => {
      const cls = c.severity === 'error' ? 'err' : (c.severity === 'warn' ? 'warn' : 'info');
      const icon = c.severity === 'error' ? '⛔' : (c.severity === 'warn' ? '⚠' : 'ℹ');
      const hasFix = c.fix_label && c.fix_patch && Object.keys(c.fix_patch).length > 0;
      return `<div class="conflict-item ${cls}">
        <div class="conflict-msg"><span class="layer-tag mono">${esc(c.layer || 'L3')}</span><span>${icon} ${esc(c.message)}</span></div>
        ${hasFix ? `<button class="btn btn-sm" onclick="preflightFixOne(${idx})">${esc(c.fix_label)}</button>` : ''}
      </div>`;
    }).join('');
  }

  const pfBar = document.getElementById('pfVramBar');
  pfBar.className = 'oom-bar' + (vp.level === 'err' ? ' err' : (vp.level === 'warn' ? ' warn' : ''));
  document.getElementById('pfVramTxt').textContent = vp.summary || '硬件就绪';

  document.getElementById('pfBtnFixAll').classList.toggle('hidden', !hasFixable);
  const btnProceed = document.getElementById('pfBtnProceed');
  btnProceed.classList.toggle('hidden', hasErr);
  btnProceed.textContent = plan.has_warnings ? '知晓风险，继续运行' : '立即开始运行';

  openModal('preflightModal');
}

export async function preflightRecheck() {
  const pre = await callApiJson('/api/preview-cmd', {
    method: 'POST',
    body: JSON.stringify({ task, mode, fresh: true, params: buildTaskPayload(false) })
  });
  renderConflictsAndVram(pre);
  openPreflightModal(pre);
}

export async function preflightFixOne(idx) {
  const patch = preflightPlan?.conflicts?.[idx]?.fix_patch;
  if (!patch) return;
  await applyFixPatch(patch);
  await preflightRecheck();
}

export async function preflightFixAll() {
  const conflicts = preflightPlan?.conflicts || [];
  let applied = 0;
  for (const c of conflicts) {
    if (c.fix_patch && Object.keys(c.fix_patch).length > 0) {
      await applyFixPatch(c.fix_patch);
      applied++;
    }
  }
  if (applied) await preflightRecheck();
}

export function confirmPreflightRun() {
  closeModal('preflightModal');
  submitGeneration(true, pendingQueueMode);
}

export async function submitGeneration(skipWarningConfirm = false, queueMode = false) {
  if (_submittingGen) return;
  if (!modelReadiness?.ready) return toast(modelReadiness?.reasons?.[0] || '正在检查当前模式的模型');
  _submittingGen = true;
  pendingQueueMode = !!queueMode;
  try {
    if (task === 'swap') {
      if ((!state.swap.rolePath && !(state.swap.refmods || []).length) || !state.swap.vidPath) {
        if (mode === 'pro') expandStep('ps-2');
        return toast(state.swap.engine === 'viggle_edit' ? '请先上传编辑参考图和待编辑原视频' : '请先上传角色参考图和原动作视频');
      }
      if (state.swap.engine === 'viggle_edit' && !state.swap.customPrompt.trim()) {
        if (mode === 'pro') expandStep('ps-2');
        return toast('请输入视频编辑指令');
      }
    }
    if (task === 'upscale') {
      if (!state.upscale.inputPath) {
        if (mode === 'pro') expandStep('pu-1');
        return toast('请先选择或拖入要超分的视频或图片文件');
      }
    }
    if (task === 'video') {
      const vsub = state.video.submode || 'standard';
      if (vsub === 'fl2va' && !state.video.firstPath && !state.video.lastPath) {
        if (mode === 'pro') expandStep('pv-2');
        return toast('首尾帧模式请至少上传起始首帧或结束尾帧图');
      }
      if (vsub === 'multiref' && !(state.video.multiItems || []).length && !(state.video.refmods || []).length) {
        if (mode === 'pro') expandStep('pv-2');
        return toast('多参合拍模式请先添加至少 1 个参考素材或 RefMod');
      }
      if (vsub === 'inpaint') {
        if (!state.video.canvasPath) {
          if (mode === 'pro') expandStep('pv-2');
          return toast('局部重绘模式请先上传原视频底板 (--canvas)');
        }
        if (state.video.facefix && !state.video.maskPath) {
          if (mode === 'pro') expandStep('pv-2');
          return toast('开启局部精修 (--facefix) 请同时上传黑白遮罩 (--mask)');
        }
      }
      if (vsub === 'shots') {
        const hasShot = (state.video.shots || []).some(s => (s.prompt || '').trim());
        if (!hasShot) {
          if (mode === 'pro') expandStep('pv-2');
          return toast('请至少填写第 1 镜的分镜提示词');
        }
      } else if (!state.video.prompt.trim()) {
        if (mode === 'pro') expandStep('pv-2');
        return toast('请先输入画面与声音描述');
      }
    }
    if (task === 'image') {
      if (state.image.submode === 'inpaint') {
        if (!state.image.canvasPath) {
          if (mode === 'pro') expandStep('pi-2');
          return toast('局部重绘模式请先上传待修改底图 (--canvas)');
        }
        if (state.image.facefix && !state.image.maskPath) {
          if (mode === 'pro') expandStep('pi-2');
          return toast('开启 --facefix 局部精修请先上传黑白遮罩 (--mask)');
        }
      }
      if (!(state.image.submode === 'inpaint' && state.image.facefix) && !state.image.prompt.trim()) {
        if (mode === 'pro') expandStep('pi-2');
        return toast('请先输入生图提示词');
      }
    }

    // Mandatory fresh pre-flight parameter & real-time VRAM check before EVERY launch!
    const pre = await callApiJson('/api/preview-cmd', {
      method: 'POST',
      body: JSON.stringify({ task, mode, fresh: true, params: buildTaskPayload(false) })
    });
    renderConflictsAndVram(pre);

    if (pre.has_errors || (pre.has_warnings && !skipWarningConfirm)) {
      openPreflightModal(pre);
      return;
    }

    const wasBusy = !!(queueSnap?.active || appStatus?.task?.running || (!queueSnap?.paused && (queueSnap?.pending_count || 0) > 0));
    let res;
    if (task === 'swap') {
      res = await callApiJson('/api/generate/swap', { method: 'POST', body: JSON.stringify(buildTaskPayload(true)) });
    } else if (task === 'video') {
      res = await callApiJson('/api/generate/video', { method: 'POST', body: JSON.stringify(buildTaskPayload(true)) });
    } else if (task === 'upscale') {
      res = await callApiJson('/api/generate/upscale', { method: 'POST', body: JSON.stringify(buildTaskPayload(true)) });
    } else {
      res = await callApiJson('/api/generate/image', { method: 'POST', body: JSON.stringify(buildTaskPayload(true)) });
    }
    if (res?.queue) applyQueueSnapshot(res.queue);
    loadPromptBank();
    if (!sseSource) callStartTaskWatch(wasBusy);
    const added = Number(res?.queued || 1);
    if (added > 1 || queueMode || wasBusy) {
      toast(`已加入批量队列（新增 ${added} 项，队列共 ${res?.queue?.total_queued || added} 项）`);
    }
  } catch (err) {
    toast(err.message);
  } finally {
    _submittingGen = false;
  }
}

/* ================= STAGE & GALLERY & HANDOFF ================= */
export function selectGalleryItem(item) {
  activeStageItem = item;
  if (item.kind && item.kind !== task) setTask(item.kind);
  else renderActiveStage();
  renderGallery();
}

export function pauseAllStageVideos() {
  ['vidSwapOrig', 'vidSwapOut', 'vidCurtOrig', 'vidCurtOut', 'vidXrayOrig', 'vidXrayOut', 'vidMainOut', 'vidUpOut'].forEach(id => {
    const v = document.getElementById(id);
    if (v) { try { v.pause(); } catch {} }
  });
}

export function clearActiveStage() {
  pauseAllStageVideos();
  activeStageItem = null;
  ['vidSwapOrig', 'vidSwapOut', 'vidCurtOrig', 'vidCurtOut', 'vidXrayOrig', 'vidXrayOut', 'vidMainOut', 'vidUpOut', 'imgUpOut', 'imgMainOut'].forEach(id => {
    const el = document.getElementById(id);
    if (!el) return;
    try { el.removeAttribute?.('src'); if ('src' in el) el.src = ''; } catch {}
  });
  ['stSwapMeta', 'stVidMeta', 'stImgMeta', 'stUpMeta'].forEach(id => {
    const el = document.getElementById(id);
    if (el) el.textContent = '';
  });
  renderActiveStage();
  renderGallery();
}

export function renderActiveStage() {
  pauseAllStageVideos();
  const it = activeStageItem;
  if (task === 'swap') {
    const has = !!(it && it.kind === 'swap');
    document.getElementById('stSwapEmpty')?.classList.toggle('hidden', has);
    document.getElementById('stSwapMedia')?.classList.toggle('hidden', !has);
    document.getElementById('stSwapDl')?.classList.toggle('hidden', !has);
    document.getElementById('stSwapLastFrame')?.classList.toggle('hidden', !has);
    document.getElementById('stSwapToUp')?.classList.toggle('hidden', !has);
    document.getElementById('stSwapClear')?.classList.toggle('hidden', !has);
    document.getElementById('stSwapReuse')?.classList.toggle('hidden', !(has && it.meta?.params));
    if (has) {
      const seedTag = (it.meta?.seed != null && Number(it.meta.seed) >= 0) ? `seed=${it.meta.seed}` : '';
      const durTag = it.meta?.duration ? `${it.meta.duration}s` : '';
      document.getElementById('stSwapMeta').textContent = [it.meta?.size || '', durTag, seedTag, it.time_str || ''].filter(Boolean).join(' · ');
      document.getElementById('stSwapDl').href = it.url;
      document.getElementById('vidSwapOut').src = it.url;
      document.getElementById('vidCurtOut').src = it.url;
      const vxOut = document.getElementById('vidXrayOut');
      if (vxOut) vxOut.src = it.url;
      document.getElementById('vidSwapOrig').src = it.orig_url || it.url;
      document.getElementById('vidCurtOrig').src = it.orig_url || it.url;
      const vxOrig = document.getElementById('vidXrayOrig');
      if (vxOrig) vxOrig.src = it.orig_url || it.url;
      pauseAllStageVideos();
    }
  } else if (task === 'video') {
    const has = !!(it && it.kind === 'video');
    document.getElementById('stVidEmpty')?.classList.toggle('hidden', has);
    document.getElementById('stVidMedia')?.classList.toggle('hidden', !has);
    document.getElementById('stVidDl')?.classList.toggle('hidden', !has);
    document.getElementById('stVidLastFrame')?.classList.toggle('hidden', !has);
    document.getElementById('stVidToUp')?.classList.toggle('hidden', !has);
    document.getElementById('stVidClear')?.classList.toggle('hidden', !has);
    document.getElementById('stVidReuse')?.classList.toggle('hidden', !(has && it.meta?.params));
    if (has) {
      const seedTag = (it.meta?.seed != null && Number(it.meta.seed) >= 0) ? `seed=${it.meta.seed}` : '';
      document.getElementById('stVidMeta').textContent = [it.meta?.size || '', it.meta?.seconds ? `${it.meta.seconds}s` : '', seedTag, it.size_mb ? `${it.size_mb}MB` : ''].filter(Boolean).join(' · ');
      document.getElementById('stVidDl').href = it.url;
      const mv = document.getElementById('vidMainOut');
      mv.src = it.url;
      try { mv.pause(); } catch {}
    }
  } else if (task === 'upscale') {
    const has = !!(it && it.kind === 'upscale');
    document.getElementById('stUpEmpty')?.classList.toggle('hidden', has);
    document.getElementById('stUpMedia')?.classList.toggle('hidden', !has);
    document.getElementById('stUpDl')?.classList.toggle('hidden', !has);
    document.getElementById('stUpAgain')?.classList.toggle('hidden', !has);
    document.getElementById('stUpClear')?.classList.toggle('hidden', !has);
    document.getElementById('stUpReuse')?.classList.toggle('hidden', !(has && it.meta?.params));
    const imgUp = document.getElementById('imgUpOut');
    const vidUp = document.getElementById('vidUpOut');
    if (has) {
      const isVid = !/\.(png|jpe?g|webp)$/i.test(it.name || it.url || '');
      const seedTag = (it.meta?.seed != null && Number(it.meta.seed) >= 0) ? `seed=${it.meta.seed}` : '';
      document.getElementById('stUpMeta').textContent = [it.meta?.upscaler_family || '超分', `${it.meta?.scale || 2}×`, it.meta?.size || '', seedTag, it.size_mb ? `${it.size_mb}MB` : ''].filter(Boolean).join(' · ');
      document.getElementById('stUpDl').href = it.url;
      imgUp?.classList.toggle('hidden', isVid);
      vidUp?.classList.toggle('hidden', !isVid);
      if (isVid && vidUp) { vidUp.src = it.url; try { vidUp.pause(); } catch {} }
      else if (imgUp) imgUp.src = it.url;
    } else {
      imgUp?.classList.add('hidden');
      vidUp?.classList.add('hidden');
    }
  } else {
    const has = !!(it && it.kind === 'image');
    document.getElementById('stImgEmpty')?.classList.toggle('hidden', has);
    document.getElementById('stImgMedia')?.classList.toggle('hidden', !has);
    ['stImgToSwap', 'stImgToVid', 'stImgToUp', 'stImgClear', 'stImgDl'].forEach(id => document.getElementById(id)?.classList.toggle('hidden', !has));
    document.getElementById('stImgReuse')?.classList.toggle('hidden', !(has && it.meta?.params));
    if (has) {
      const seedTag = (it.meta?.seed != null && Number(it.meta.seed) >= 0) ? `seed=${it.meta.seed}` : '';
      document.getElementById('stImgMeta').textContent = [it.meta?.size || '', it.meta?.used_h3_image_dit ? 'H3-Image' : '单帧', seedTag, it.size_mb ? `${it.size_mb}MB` : ''].filter(Boolean).join(' · ');
      document.getElementById('stImgDl').href = it.url;
      document.getElementById('imgMainOut').src = it.url;
    }
  }
}

export function handoffActiveToUpscale() {
  if (!activeStageItem || !activeStageItem.path) return toast('请先选择一个已生成的成片');
  state.upscale.inputPath = activeStageItem.path;
  state.upscale.inputUrl = activeStageItem.url;
  state.upscale.inputName = activeStageItem.name || _shotBaseName(activeStageItem.path);
  state.upscale.inputMediaType = /\.(png|jpe?g|webp)$/i.test(state.upscale.inputName) ? 'image' : 'video';
  state.upscale.inputMeta = (activeStageItem.width && activeStageItem.height) ? { width: activeStageItem.width, height: activeStageItem.height } : null;
  renderUpscaleDrops();
  setTask('upscale');
  toast('已载入至「高清超分」，可立即开始 2×/4× 超分');
}

export function selectGalleryByName(rel) {
  const g = (galleryItems || []).find(x => (x.rel || x.name) === rel || x.name === rel);
  if (g) selectGalleryItem(g);
}

export function setGalPage(val, isDelta = false) {
  const cur = galPageByTask[task] || 1;
  galPageByTask[task] = isDelta ? (cur + Number(val || 0)) : Number(val || 1);
  renderGallery();
}

export function renderGallery() {
  const row = document.getElementById('galRow');
  if (!row) return;
  const pager = document.getElementById('galPager');
  const pInfo = document.getElementById('galPageInfo');
  const pPrev = document.getElementById('galPrevBtn');
  const pNext = document.getElementById('galNextBtn');
  const titles = { swap: '最近换人', video: '最近视频', image: '最近生图', upscale: '最近超分' };
  const empties = {
    swap: '暂无换人作品，生成后会自动展示在这里',
    video: '暂无视频作品，生成后会自动展示在这里',
    image: '暂无生图作品，生成后会自动展示在这里',
    upscale: '暂无超分作品，超分完成后会自动展示在这里'
  };
  const titleEl = document.getElementById('galTitle');
  if (titleEl) titleEl.textContent = `${titles[task] || '最近作品'}（点击回看 / 复用参数）`;
  const list = (galleryItems || []).filter(g => g.kind === task);
  if (!list.length) {
    row.innerHTML = `<div class="sub" style="grid-column:1/-1;text-align:center;padding:14px;">${empties[task] || '暂无历史作品，生成后会自动展示在这里'}</div>`;
    pager?.classList?.add('hidden');
    return;
  }
  const total = list.length;
  const totalPages = Math.max(1, Math.ceil(total / GAL_PAGE_SIZE));
  const curPage = Math.max(1, Math.min(totalPages, Number(galPageByTask[task]) || 1));
  galPageByTask[task] = curPage;
  const slice = list.slice((curPage - 1) * GAL_PAGE_SIZE, curPage * GAL_PAGE_SIZE);
  if (pager) pager.classList?.toggle('hidden', totalPages <= 1);
  if (pInfo) pInfo.textContent = I18n.text(`${curPage} / ${totalPages} · 共 ${total} 项`);
  if (pPrev) pPrev.disabled = curPage <= 1;
  if (pNext) pNext.disabled = curPage >= totalPages;

  const tagMap = { swap: '换人', video: '视频', image: '图片', upscale: '超分' };
  row.innerHTML = slice.map(g => {
    const key = g.rel || g.name;
    const isAct = activeStageItem && ((activeStageItem.rel || activeStageItem.name) === key);
    const orientCls = g.orientation === 'portrait' ? 'gal-portrait' : (g.orientation === 'square' ? 'gal-square' : 'gal-landscape');
    const isImgCard = g.kind === 'image' || (g.kind === 'upscale' && /\.(png|jpe?g|webp)$/i.test(g.name || g.url || ''));
    return `
    <div class="gal-card ${isAct ? 'active' : ''}" data-rel="${esc(key)}" onclick="selectGalleryByName(this.dataset.rel)">
      <div class="gal-th ${orientCls}">
        ${isImgCard ? `<img src="${esc(g.url)}" loading="lazy" />` : `<video src="${esc(g.url)}" muted preload="metadata"></video>`}
        <span class="gal-t">${tagMap[g.kind] || g.kind}</span>
        <button class="gal-x" title="删除作品" data-kind="${esc(g.kind)}" data-name="${esc(g.name)}" data-rel="${esc(key)}" onclick="event.stopPropagation();deleteGallery(this.dataset.kind,this.dataset.name,this.dataset.rel)">×</button>
      </div>
      <div data-i18n-skip class="gal-n mono" title="${esc(key)}">${esc(key)}</div>
    </div>`;
  }).join('');
}

export async function deleteGallery(kind, name, rel = '') {
  const disp = rel || name;
  if (!confirm(I18n.text('确定删除作品 ' + I18n.protect(disp) + '？'))) return;
  try {
    await callApiJson('/api/gallery/delete', { method: 'POST', body: JSON.stringify({ kind, name, rel: rel || name }) });
    if (activeStageItem && ((activeStageItem.rel || activeStageItem.name) === disp)) activeStageItem = null;
    await loadGallery();
    renderActiveStage();
    toast('已删除');
  } catch (err) { toast(err.message); }
}

export async function extractLastFrameToVideo(kindArg = '', relArg = '') {
  const kind = kindArg || activeStageItem?.kind || '';
  const rel = relArg || activeStageItem?.rel || activeStageItem?.name || '';
  if (!['video', 'swap'].includes(kind) || !rel) {
    return toast('请先选择一个已生成的视频作品');
  }
  try {
    toast('正在提取视频最后一帧...');
    const res = await callApiJson('/api/extract-last-frame', {
      method: 'POST',
      body: JSON.stringify({ kind, rel, name: rel })
    });
    closeTaskDrawer();
    const prevVidLora = state.video.lora;
    if (state.video.submode === 'fl2va') {
      state.video.firstPath = res.path;
      state.video.firstUrl = res.url;
      state.video.firstName = res.name;
      state.video.firstMeta = null;
    } else {
      state.video.singlePath = res.path;
      state.video.singleUrl = res.url;
      state.video.singleName = res.name;
      state.video.singleMeta = null;
      setVidSubmode('standard');
      if (prevVidLora && prevVidLora !== 'auto' && prevVidLora !== 'none') {
        const mapped = _findSameFamilyLoraForRole(prevVidLora, inferVideoTargetRoleJs());
        if (mapped) syncVidField('lora', mapped, { silent: true });
      }
    }
    setTask('video');
    renderVidDrops();
    const frameMeta = (res.width && res.height)
      ? { probed: true, width: res.width, height: res.height, suggested_aspect: _classifyRatioJs(res.width, res.height) }
      : null;
    applySuggestedMediaAspect('video', frameMeta, res.url);
    schedulePreview(true);
    toast('已提取视频尾帧并设为下一段视频首帧');
  } catch (err) {
    toast(err.message);
  }
}

export function handoffImage(dest) {
  if (!activeStageItem || activeStageItem.kind !== 'image' || !activeStageItem.path) return;
  if (dest === 'swap') {
    state.swap.rolePath = activeStageItem.path;
    state.swap.roleUrl = activeStageItem.url;
    state.swap.roleName = activeStageItem.name;
    renderSwapDrops();
    setTask('swap');
    toast('已将此图直接设为「视频换人」角色图');
  } else {
    state.video.singlePath = activeStageItem.path;
    state.video.singleUrl = activeStageItem.url;
    state.video.singleName = activeStageItem.name;
    state.video.singleMeta = (activeStageItem.width && activeStageItem.height)
      ? { probed: true, width: activeStageItem.width, height: activeStageItem.height, suggested_aspect: activeStageItem.aspect }
      : null;
    setVidSubmode('standard');
    renderVidDrops();
    setTask('video');
    applySuggestedMediaAspect('video', state.video.singleMeta, activeStageItem.url);
    toast('已将此图直接设为「视频生成」首帧图');
  }
}

export function reuseActiveStageMeta() {
  const p = activeStageItem?.meta?.params;
  if (!p) return toast('该作品无保存的参数元数据');
  applyMetaParamsToWorkspace(activeStageItem.kind, p);
  toast('已从 .meta.json 完整恢复该作品参数');
}

export function applyMetaParamsToWorkspace(kind, p) {
  if (!p || !['video', 'image', 'swap', 'upscale'].includes(kind)) return;
  if (task !== kind) setTask(kind);
  const setIfOpt = (id, val, fb) => {
    const el = document.getElementById(id);
    if (!el || val == null) return;
    el.value = [...el.options].some(o => o.value === val) ? val : (fb ?? el.value);
  };
  const _restoreUploadUrl = (pathStr) => {
    const s = String(pathStr || '').trim();
    const bn = _shotBaseName(s);
    if (!bn) return '';
    if (/[\\/]uploads[\\/]/i.test(s)) return '/outputs/uploads/' + encodeURIComponent(bn);
    const outM = s.match(/[\\/]outputs[\\/](videos|swaps|images|upscales)[\\/](.+)$/i);
    if (outM) return '/outputs/' + outM[1].toLowerCase() + '/' + outM[2].replace(/\\/g, '/').split('/').map(encodeURIComponent).join('/');
    return '';
  };
  const _guessMediaType = (pathStr) => {
    const low = String(pathStr || '').toLowerCase();
    if (/\.(mp4|mov|mkv|webm|avi)$/.test(low)) return 'video';
    if (/\.(wav|mp3|m4a|flac|ogg|aac)$/.test(low)) return 'audio';
    return 'image';
  };
  if (p.out_name != null) syncBatchField('outName', p.out_name);
  if (kind === 'upscale') {
    const prevUpPath = state.upscale.inputPath;
    state.upscale.inputPath = p.input_path || '';
    state.upscale.inputName = _shotBaseName(p.input_path);
    state.upscale.inputUrl = _restoreUploadUrl(p.input_path);
    state.upscale.inputMediaType = p.input_path ? _guessMediaType(p.input_path) : '';
    // Input changed -> the cached probe (dimensions/fps) is stale.
    if (p.input_path !== prevUpPath) state.upscale.inputMeta = null;
    renderUpscaleDrops();
    if (p.upscaler) syncUpscaleField('upscaler', p.upscaler);
    if (p.scale != null) syncUpscaleField('scale', p.scale);
    if (p.quant) syncUpscaleField('quant', p.quant);
    if (p.detail != null) syncUpscaleField('detail', p.detail);
    if (p.interval != null) syncUpscaleField('interval', p.interval);
    if (p.color_fix) syncUpscaleField('colorFix', p.color_fix);
    if (p.batch_size != null) syncUpscaleField('batchSize', p.batch_size);
    if (p.overlap != null) syncUpscaleField('overlap', p.overlap);
    if (p.tile != null) syncUpscaleField('tile', p.tile);
    if (p.tile_overlap != null) syncUpscaleField('tileOverlap', p.tile_overlap);
    if (p.noise != null) syncUpscaleField('noise', p.noise);
    if (p.crf != null && document.getElementById('puCrf')) document.getElementById('puCrf').value = p.crf;
    setIfOpt('puPixFmt', p.pix_fmt || 'yuv420p', 'yuv420p');
    if (p.seed != null && document.getElementById('puSeed')) document.getElementById('puSeed').value = p.seed;
    if (p.extra_args != null && document.getElementById('puExtra')) document.getElementById('puExtra').value = p.extra_args;
    schedulePreview(true);
  } else if (kind === 'video') {
    const prevS = state.video.singlePath;
    state.video.singlePath = p.ref_image || '';
    state.video.singleName = _shotBaseName(p.ref_image);
    state.video.singleUrl = p.ref_image ? ((p.ref_image === prevS && state.video.singleUrl) ? state.video.singleUrl : _restoreUploadUrl(p.ref_image)) : '';
    state.video.multiItems = Array.isArray(p.ref_items)
      ? p.ref_items.filter(Boolean).map(rp => ({ path: rp, url: _restoreUploadUrl(rp), name: _shotBaseName(rp), media_type: _guessMediaType(rp) }))
      : [];
    renderVidMultiList();
    const prevC = state.video.canvasPath;
    state.video.canvasPath = p.canvas_path || '';
    state.video.canvasName = _shotBaseName(p.canvas_path);
    state.video.canvasUrl = p.canvas_path ? ((p.canvas_path === prevC && state.video.canvasUrl) ? state.video.canvasUrl : _restoreUploadUrl(p.canvas_path)) : '';
    const prevM = state.video.maskPath;
    state.video.maskPath = p.mask_path || '';
    state.video.maskName = _shotBaseName(p.mask_path);
    state.video.maskUrl = p.mask_path ? ((p.mask_path === prevM && state.video.maskUrl) ? state.video.maskUrl : _restoreUploadUrl(p.mask_path)) : '';
    state.video.audioPath = p.audio_file || '';
    state.video.audioName = _shotBaseName(p.audio_file);
    const pvAudBtn = document.getElementById('pvAudioBtn');
    if (pvAudBtn) pvAudBtn.textContent = state.video.audioName || '选择外部音频文件';
    if (p.first_frame != null) {
      const prevF = state.video.firstPath;
      state.video.firstPath = p.first_frame || '';
      state.video.firstName = _shotBaseName(p.first_frame);
      state.video.firstUrl = p.first_frame
        ? ((p.first_frame === prevF && state.video.firstUrl) ? state.video.firstUrl : _restoreUploadUrl(p.first_frame))
        : '';
    }
    if (p.last_frame != null) {
      const prevL = state.video.lastPath;
      state.video.lastPath = p.last_frame || '';
      state.video.lastName = _shotBaseName(p.last_frame);
      state.video.lastUrl = p.last_frame
        ? ((p.last_frame === prevL && state.video.lastUrl) ? state.video.lastUrl : _restoreUploadUrl(p.last_frame))
        : '';
    }
    if (p.video_submode != null || p.ref_image != null || p.canvas_path != null) {
      // Legacy entries without video_submode must fall back to standard, not keep stale UI
      const sub = ['standard', 'multiref', 'fl2va', 'inpaint', 'shots'].includes(p.video_submode) ? p.video_submode : 'standard';
      setVidSubmode(sub);
    }
    if (Array.isArray(p.shots) && p.shots.length) {
      state.video.shots = p.shots.map(s => ({
        ...s,
        first_name: s.first_name || _shotBaseName(s.first_frame),
        last_name: s.last_name || _shotBaseName(s.last_frame),
        first_url: s.first_url || _restoreUploadUrl(s.first_frame),
        last_url: s.last_url || _restoreUploadUrl(s.last_frame),
      }));
      const hasRm = state.video.shots.some(s => (Array.isArray(s.refmod) && s.refmod.length) || (typeof s.refmod === 'string' && s.refmod.trim()));
      setShotsMode(hasRm ? 'refmod' : 'frames', { silent: true });
    }
    if (typeof p.shots_follow_first === 'boolean') syncShotsFollowFirst(p.shots_follow_first);
    if (typeof p.shots_split_export === 'boolean') syncShotsSplitExport(p.shots_split_export);
    renderVidDrops();
    renderInpaintDrops('video');
    if (p.denoise != null) syncInpaintField('video', 'denoise', p.denoise);
    if (p.mask_grow != null) syncInpaintField('video', 'maskGrow', p.mask_grow);
    if (p.mask_feather != null) syncInpaintField('video', 'maskFeather', p.mask_feather);
    if (p.mask_invert != null) syncInpaintField('video', 'maskInvert', !!p.mask_invert);
    if (p.diff_diffusion != null) syncInpaintField('video', 'diffDiffusion', p.diff_diffusion);
    if (p.facefix != null) syncInpaintField('video', 'facefix', !!p.facefix);
    state.video.refmods = _normalizeRefmodItems(p.refmods || []);
    renderRefmodLists('video');
    if (p.prompt != null) syncVidField('prompt', p.prompt);
    if (p.size) {
      const pair = _parseSizePairJs(p.size, 2560);
      if (pair) { state.video.customW = pair[0]; state.video.customH = pair[1]; }
    }
    if (p.aspect) syncVidField('aspect', p.aspect);
    if (p.mp) syncVidField('mp', p.mp);
    if (p.seconds) {
      const s = String(p.seconds);
      if (['2.5','3','5','10','15','20','30','45','60','90','120'].includes(s)) onVidDurPreset('p', s);
      else { onVidDurPreset('p', 'custom'); syncVidField('seconds', p.seconds, { keepCustom: true }); }
    }
    if (p.audio_mode) syncVidField('audio', p.audio_mode);
    if (p.keep_raw_prompt != null) document.getElementById('pvKeepRaw').checked = !!p.keep_raw_prompt;
    if (p.prompt_neg != null) document.getElementById('pvNeg').value = p.prompt_neg;
    setIfOpt('pvCkpt', p.checkpoint || 'auto', 'auto');
    setIfOpt('pvTextEnc', p.text_encoder || '', '');
    setIfOpt('pvDitQuant', p.dit_quant || 'auto', 'auto');
    setIfOpt('pvAttnQuant', p.attn_quant || 'auto', 'auto');
    setIfOpt('pvVaeEnc', p.vae_enc_quant || 'auto', 'auto');
    setIfOpt('pvVaeDec', p.vae_dec_quant || 'int8', 'int8');
    setIfOpt('pvRefCache', p.ref_cache || 'off', 'off');
    setIfOpt('pvLoraMode', p.lora_mode || 'auto', 'auto');
    setIfOpt('pvLora2', p.lora2 || '', '');
    if (p.lora2_strength != null) document.getElementById('pvLora2Str').value = p.lora2_strength;
    state.video.extraLoras = Array.isArray(p.extra_loras) ? p.extra_loras.map(x => ({ ...x })) : [];
    renderExtraLoras('video');
    setIfOpt('pvDwd', p.dwd_adapter || '', '');
    refreshCompatibilitySelects();
    if (p.lora != null) {
      const lEl = document.getElementById('pvLora');
      const okL = !lEl || [...lEl.options].some(o => o.value === p.lora);
      syncVidField('lora', okL ? p.lora : 'auto', { skipAlign: true });
    }
    if (p.lora_strength != null) syncVidField('loraStr', p.lora_strength);
    setIfOpt('pvSampler', p.sampler || 'auto', 'auto');
    document.getElementById('pvSteps').value = p.knots ? 0 : (p.steps ?? 0);
    document.getElementById('pvKnots').value = p.knots || '';
    document.getElementById('pvShift').value = p.shift || '';
    document.getElementById('pvCfg').value = p.cfg ?? 1.0;
    document.getElementById('pvNegWrap').classList.toggle('hidden', Number(p.cfg || 1) <= 1);
    document.getElementById('pvSpark').value = p.spark_mode || 'auto';
    document.getElementById('pvTau').value = p.spark_tau ?? '';
    document.getElementById('pvWarm').value = p.spark_warmup ?? '';
    document.getElementById('pvMinRows').value = p.spark_min_rows ?? '';
    document.getElementById('pvStepCache').value = p.step_cache || 'off';
    const wm = p.window_mode || 'auto';
    document.getElementById('pvWinMode').value = wm;
    document.getElementById('pvWinManualRow').classList.toggle('hidden', wm !== 'manual');
    if (p.window_frames) document.getElementById('pvWinF').value = p.window_frames;
    if (p.window_overlap) document.getElementById('pvWinO').value = p.window_overlap;
    setIfOpt('pvWinBlend', p.window_blend || 'auto', 'auto');
    setIfOpt('pvWinRope', p.window_rope || 'local', 'local');
    if (p.crf != null) document.getElementById('pvCrf').value = p.crf;
    setIfOpt('pvPixFmt', p.pix_fmt || 'yuv420p', 'yuv420p');
    setIfOpt('pvCudaGraph', p.cuda_graph || 'auto', 'auto');
    setIfOpt('pvRefVlmDrop', p.ref_vlm_drop || 'auto', 'auto');
    if (p.seed != null) document.getElementById('pvSeed').value = p.seed;
    syncChainedUpscale('video', 'upscaler', p.upscaler || 'off');
    if (p.upscaler_scale != null) syncChainedUpscale('video', 'scale', p.upscaler_scale);
    if (p.upscaler_quant != null) syncChainedUpscale('video', 'quant', p.upscaler_quant);
    if (p.upscaler_detail != null) syncChainedUpscale('video', 'detail', p.upscaler_detail);
    if (p.upscaler_interval != null) syncChainedUpscale('video', 'interval', p.upscaler_interval);
    if (p.upscaler_color_fix != null) syncChainedUpscale('video', 'colorFix', p.upscaler_color_fix);
    if (p.upscaler_tile != null) syncChainedUpscale('video', 'tile', p.upscaler_tile);
    syncLatentUpscale('video', 'latentUpscaler', p.latent_upscaler || 'off');
    setIfOpt('pvLuMode', p.latent_upscaler_mode || 'split', 'split');
    syncLatentUpscale('video', 'mode', p.latent_upscaler_mode || 'split');
    document.getElementById('pvLuS1').value = (p.latent_upscaler_s1 && Number(p.latent_upscaler_s1) > 0) ? p.latent_upscaler_s1 : '';
    syncLatentUpscale('video', 's1', p.latent_upscaler_s1 || 0);
    document.getElementById('pvLuS2').value = (p.latent_upscaler_s2 && Number(p.latent_upscaler_s2) > 0) ? p.latent_upscaler_s2 : '';
    syncLatentUpscale('video', 's2', p.latent_upscaler_s2 || 0);
    syncLatentUpscale('video', 'denoise', p.latent_upscaler_denoise ?? 0.45);
    syncSparkReblockReuse('video', p.spark_reblock_reuse || 'on');
    state.video.dials = Array.isArray(p.dials) ? p.dials.map(x => ({ ...x })) : [];
    renderDialList('video');
    syncControlField('video', 'controlnet', p.controlnet || 'off');
    if (p.extra_args != null) document.getElementById('pvExtra').value = p.extra_args;
    activeRecipeId = '';
    state.video.proCustomized = true;
    renderRecipePills();
    updateBeginnerSyncBanner();
    drawSig();
    schedulePreview(true);
  } else if (kind === 'image') {
    const imgRefs = Array.isArray(p.ref_images) ? p.ref_images.filter(Boolean) : (p.ref_image ? [p.ref_image] : []);
    state.image.refs = imgRefs.map(rp => ({ path: rp, url: _restoreUploadUrl(rp), name: _shotBaseName(rp) }));
    renderImgRefList();
    state.image.canvasPath = p.canvas_path || '';
    state.image.canvasName = _shotBaseName(p.canvas_path);
    state.image.canvasUrl = _restoreUploadUrl(p.canvas_path);
    state.image.maskPath = p.mask_path || '';
    state.image.maskName = _shotBaseName(p.mask_path);
    state.image.maskUrl = _restoreUploadUrl(p.mask_path);
    renderInpaintDrops('image');
    if (p.image_submode != null || p.canvas_path != null) {
      const imgSub = ['standard', 'inpaint'].includes(p.image_submode) ? p.image_submode : 'standard';
      setImgSubmode(imgSub);
    }
    if (p.denoise != null) syncInpaintField('image', 'denoise', p.denoise);
    if (p.mask_grow != null) syncInpaintField('image', 'maskGrow', p.mask_grow);
    if (p.mask_feather != null) syncInpaintField('image', 'maskFeather', p.mask_feather);
    if (p.mask_invert != null) syncInpaintField('image', 'maskInvert', !!p.mask_invert);
    if (p.diff_diffusion != null) syncInpaintField('image', 'diffDiffusion', p.diff_diffusion);
    if (p.facefix != null) syncInpaintField('image', 'facefix', !!p.facefix);
    state.image.refmods = _normalizeRefmodItems(p.refmods || []);
    renderRefmodLists('image');
    if (p.prompt != null) syncImgField('prompt', p.prompt);
    if (p.size) {
      const pair = _parseSizePairJs(p.size, 6144);
      if (pair) { state.image.customW = pair[0]; state.image.customH = pair[1]; }
    }
    if (p.aspect) syncImgField('aspect', p.aspect);
    if (p.megapixels) syncImgField('mp', p.megapixels);
    if (p.keep_raw_prompt != null) document.getElementById('piKeepRaw').checked = !!p.keep_raw_prompt;
    setIfOpt('piCkpt', p.checkpoint || 'auto', 'auto');
    setIfOpt('piImgVae', p.image_vae || 'auto', 'auto');
    setIfOpt('piTextEnc', p.text_encoder || '', '');
    updateImgEngineBadge();
    refreshCompatibilitySelects();
    if (p.lora != null) {
      const lEl = document.getElementById('piLora');
      const okL = !lEl || [...lEl.options].some(o => o.value === p.lora);
      syncImgField('lora', okL ? p.lora : 'none');
    }
    if (p.lora_strength != null) syncImgField('loraStr', p.lora_strength);
    state.image.extraLoras = Array.isArray(p.extra_loras) ? p.extra_loras.map(x => ({ ...x })) : [];
    renderExtraLoras('image');
    if (p.steps != null) document.getElementById('piSteps').value = p.steps;
    if (p.cfg != null) document.getElementById('piCfg').value = p.cfg;
    if (p.seed != null) document.getElementById('piSeed').value = p.seed;
    syncChainedUpscale('image', 'upscaler', p.upscaler || 'off');
    if (p.upscaler_scale != null) syncChainedUpscale('image', 'scale', p.upscaler_scale);
    if (p.upscaler_quant != null) syncChainedUpscale('image', 'quant', p.upscaler_quant);
    if (p.upscaler_detail != null) syncChainedUpscale('image', 'detail', p.upscaler_detail);
    if (p.upscaler_color_fix != null) syncChainedUpscale('image', 'colorFix', p.upscaler_color_fix);
    if (p.upscaler_tile != null) syncChainedUpscale('image', 'tile', p.upscaler_tile);
    syncImgField('colorMatch', p.color_match || 'off');
    if (p.extra_args != null) document.getElementById('piExtra').value = p.extra_args;
    schedulePreview(true);
  } else if (kind === 'swap') {
    const prevGuide = state.swap.vidPath;
    state.swap.rolePath = p.role_image || '';
    state.swap.roleName = _shotBaseName(p.role_image);
    state.swap.roleUrl = _restoreUploadUrl(p.role_image);
    state.swap.vidPath = p.guide_video || '';
    state.swap.vidName = _shotBaseName(p.guide_video);
    state.swap.vidUrl = _restoreUploadUrl(p.guide_video);
    // Guide changed -> cached probe (suggested aspect/duration) is stale.
    if (p.guide_video !== prevGuide) state.swap.vidMeta = null;
    state.swap.extraRefs = Array.isArray(p.extra_ref_images)
      ? p.extra_ref_images.filter(Boolean).map(rp => ({ path: rp, url: _restoreUploadUrl(rp), name: _shotBaseName(rp) }))
      : [];
    state.swap.maskPath = p.ref_mask || '';
    const psMaskBtn = document.getElementById('psMaskBtn');
    if (psMaskBtn) psMaskBtn.textContent = _shotBaseName(p.ref_mask) || '上传黑白遮罩 (可选)';
    document.getElementById('psMaskClr')?.classList.toggle('hidden', !state.swap.maskPath);
    renderSwapDrops();
    renderSwapExtraList();
    if (p.swap_engine != null || p.guide_video != null) {
      // Legacy entries without swap_engine must fall back to ref2va, not keep stale UI
      const eng = ['ref2va', 'viggle_swap', 'viggle_edit'].includes(p.swap_engine) ? p.swap_engine : 'ref2va';
      setSwapEngine(eng, { preserveCkpt: true, preserveMp: true, silent: true });
    }
    if (p.role_desc != null) syncSwapField('role', p.role_desc);
    if (p.target_desc != null) syncSwapField('target', p.target_desc);
    if (p.custom_prompt != null) syncSwapField('customPrompt', p.custom_prompt);
    if (p.pins != null) syncSwapField('pins', p.pins);
    if (p.keyframe_until != null) syncSwapField('keyframeUntil', p.keyframe_until);
    if (p.size) {
      const pair = _parseSizePairJs(p.size, 2560);
      if (pair) { state.swap.customW = pair[0]; state.swap.customH = pair[1]; }
    }
    if (p.aspect) syncSwapField('aspect', p.aspect);
    if (p.mp) syncSwapField('mp', p.mp);
    if (p.duration_mode) syncSwapField('dur', p.duration_mode);
    if (p.start_sec != null) syncSwapField('start', p.start_sec);
    if (p.is_turnaround != null) syncSwapField('turn', !!p.is_turnaround);
    if (p.char_type) setSwapCharType(p.char_type);
    setIfOpt('pSwapStyle', p.prompt_style || 'concise', 'concise');
    if (p.keep_bg != null) document.getElementById('psKeepBg').checked = !!p.keep_bg;
    syncSwapField('blur', p.blur_mode || 'none');
    setIfOpt('psAudio', p.audio_mode || 'auto', 'auto');
    setIfOpt('psSpark', p.spark_mode || 'auto', 'auto');
    setIfOpt('psCkpt', p.checkpoint || 'auto', 'auto');
    setIfOpt('psTextEnc', p.text_encoder || '', '');
    setIfOpt('psDitQuant', p.dit_quant || 'auto', 'auto');
    setIfOpt('psAttnQuant', p.attn_quant || 'auto', 'auto');
    setIfOpt('psVaeDec', p.vae_dec_quant || 'int8', 'int8');
    setIfOpt('psRefCache', p.ref_cache || 'off', 'off');
    setIfOpt('psGuideMp', p.guide_mp || 'auto', 'auto');
    refreshCompatibilitySelects();
    if (p.lora != null) {
      const swLEl = document.getElementById('psLora');
      const swOkL = !swLEl || [...swLEl.options].some(o => o.value === p.lora);
      syncSwapField('lora', swOkL ? p.lora : 'auto');
    }
    if (p.lora_strength != null) syncSwapField('loraStr', p.lora_strength);
    state.swap.extraLoras = Array.isArray(p.extra_loras) ? p.extra_loras.map(x => ({ ...x })) : [];
    renderExtraLoras('swap');
    if (p.ref_tokens) document.getElementById('psRefTokens').value = p.ref_tokens;
    state.swap.refmods = _normalizeRefmodItems(p.refmods || []);
    renderRefmodLists('swap');
    if (p.window_mode) {
      document.getElementById('psWinMode').value = p.window_mode;
      document.getElementById('psWinManualRow').classList.toggle('hidden', p.window_mode !== 'manual');
    }
    if (p.window_frames) document.getElementById('psWinF').value = p.window_frames;
    if (p.window_overlap) document.getElementById('psWinO').value = p.window_overlap;
    setIfOpt('psWinBlend', p.window_blend || 'auto', 'auto');
    if (p.steps != null) document.getElementById('psSteps').value = p.steps;
    if (p.seed != null) document.getElementById('psSeed').value = p.seed;
    if (p.crf != null) document.getElementById('psCrf').value = p.crf;
    setIfOpt('psPixFmt', p.pix_fmt || 'yuv420p', 'yuv420p');
    setIfOpt('psCudaGraph', p.cuda_graph || 'auto', 'auto');
    syncChainedUpscale('swap', 'upscaler', p.upscaler || 'off');
    if (p.upscaler_scale != null) syncChainedUpscale('swap', 'scale', p.upscaler_scale);
    if (p.upscaler_quant != null) syncChainedUpscale('swap', 'quant', p.upscaler_quant);
    if (p.upscaler_detail != null) syncChainedUpscale('swap', 'detail', p.upscaler_detail);
    if (p.upscaler_interval != null) syncChainedUpscale('swap', 'interval', p.upscaler_interval);
    if (p.upscaler_color_fix != null) syncChainedUpscale('swap', 'colorFix', p.upscaler_color_fix);
    if (p.upscaler_tile != null) syncChainedUpscale('swap', 'tile', p.upscaler_tile);
    syncLatentUpscale('swap', 'latentUpscaler', p.latent_upscaler || 'off');
    setIfOpt('psLuMode', p.latent_upscaler_mode || 'split', 'split');
    syncLatentUpscale('swap', 'mode', p.latent_upscaler_mode || 'split');
    document.getElementById('psLuS1').value = (p.latent_upscaler_s1 && Number(p.latent_upscaler_s1) > 0) ? p.latent_upscaler_s1 : '';
    syncLatentUpscale('swap', 's1', p.latent_upscaler_s1 || 0);
    document.getElementById('psLuS2').value = (p.latent_upscaler_s2 && Number(p.latent_upscaler_s2) > 0) ? p.latent_upscaler_s2 : '';
    syncLatentUpscale('swap', 's2', p.latent_upscaler_s2 || 0);
    syncLatentUpscale('swap', 'denoise', p.latent_upscaler_denoise ?? 0.45);
    syncSparkReblockReuse('swap', p.spark_reblock_reuse || 'on');
    state.swap.dials = Array.isArray(p.dials) ? p.dials.map(x => ({ ...x })) : [];
    renderDialList('swap');
    syncControlField('swap', 'controlnet', p.controlnet || 'off');
    if (p.extra_args != null) document.getElementById('psExtra').value = p.extra_args;
    schedulePreview(true);
  }
}

/* ================= TWO-LIST TASK DRAWER (BATCH QUEUE + HISTORY) ================= */
export function openTaskDrawer(tab = 'queue') {
  const mask = document.getElementById('taskDrawerModal');
  if (mask) mask.classList.add('open');
  switchTaskDrawerTab(tab);
  refreshQueueAndHistory();
}

export function closeTaskDrawer() {
  document.getElementById('taskDrawerModal')?.classList.remove('open');
}

export function switchTaskDrawerTab(tab) {
  taskDrawerTab = tab === 'history' ? 'history' : 'queue';
  document.getElementById('tdTabQueue')?.classList.toggle('active', taskDrawerTab === 'queue');
  document.getElementById('tdTabHistory')?.classList.toggle('active', taskDrawerTab === 'history');
  document.getElementById('tdPaneQueue')?.classList.toggle('hidden', taskDrawerTab !== 'queue');
  document.getElementById('tdPaneHistory')?.classList.toggle('hidden', taskDrawerTab !== 'history');
  if (taskDrawerTab === 'history') loadHistoryList();
  else renderBatchQueuePane();
}

export function applyQueueSnapshot(snap) {
  if (!snap || typeof snap !== 'object') return;
  queueSnap = snap;
  syncGalleryForCompletedTask(snap);
  const totalQ = Number(snap.total_queued || 0);
  const histCnt = Number(snap.history_count || 0);
  const topBadge = document.getElementById('taskDrawerBadge');
  if (topBadge) {
    topBadge.textContent = String(totalQ);
    topBadge.classList.toggle('idle', totalQ === 0);
  }
  const qCntEl = document.getElementById('tdCntQueue');
  if (qCntEl) {
    qCntEl.textContent = String(totalQ);
    qCntEl.classList.toggle('idle', totalQ === 0);
  }
  const hCntEl = document.getElementById('tdCntHistory');
  if (hCntEl) {
    hCntEl.textContent = String(histCnt);
    hCntEl.classList.toggle('idle', histCnt === 0);
  }
  if (document.getElementById('taskDrawerModal')?.classList.contains('open')) {
    renderBatchQueuePane();
  }
}

export async function refreshQueueAndHistory() {
  try {
    const q = await callApiJson('/api/queue');
    applyQueueSnapshot(q);
  } catch {}
  await loadHistoryList();
}

export function _kindBadgeLabel(kind) {
  if (kind === 'swap') return '视频换人';
  if (kind === 'video') return '视频生成';
  if (kind === 'image') return '超清生图';
  if (kind === 'upscale') return '高清超分';
  return kind || '任务';
}

export function _statusBadgeLabel(st) {
  if (st === 'running') return '执行中';
  if (st === 'queued' || st === 'pending') return '排队中';
  if (st === 'done') return '成功';
  if (st === 'failed') return '失败';
  if (st === 'canceled') return '已取消';
  return st || '';
}

export function _seedModeLabel(sm) {
  if (sm === 'same') return '固定同种子';
  if (sm === 'increment') return '递增种子';
  return '随机抽卡';
}

export function renderBatchQueuePane() {
  const sumEl = document.getElementById('tdQueueSummary');
  const pauseBtn = document.getElementById('btnQueuePause');
  const listEl = document.getElementById('tdQueueList');
  if (!listEl) return;

  const active = queueSnap?.active || null;
  const pending = queueSnap?.pending || [];
  const paused = !!queueSnap?.paused;

  if (pauseBtn) pauseBtn.textContent = paused ? '恢复排队' : '暂停后续排队';
  if (sumEl) {
    if (queueSnap?.system_busy) sumEl.textContent = `系统维护中：${queueSnap.system_title || ''}`;
    else if (active && pending.length) sumEl.textContent = paused ? `执行中 1 项 · 已暂停后续 ${pending.length} 项` : `执行中 1 项 · 排队等待 ${pending.length} 项`;
    else if (active) sumEl.textContent = '执行中 1 项';
    else if (pending.length) sumEl.textContent = paused ? `队列已暂停 · 待跑 ${pending.length} 项` : `排队等待 ${pending.length} 项`;
    else sumEl.textContent = '队列空闲';
  }

  const parts = [];
  if (active) {
    const srcTag = active.source === 'mcp' ? '<span class="td-pill mcp" data-i18n-skip>LAN MCP</span>' : '';
    const seedTxt = active.seed >= 0 ? `seed=${active.seed}` : '随机种子';
    parts.push(`<div class="td-card active-run">
      <div class="td-card-top">
        <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
          <span class="td-pill running">执行中</span>
          <span class="td-pill canceled">${_kindBadgeLabel(active.kind)}</span>
          ${srcTag}
          <span class="td-card-title" data-i18n-skip>${esc(active.title)}</span>
        </div>
        <div class="td-ops">
          <button type="button" class="btn btn-sm" onclick="closeTaskDrawer();openLastTaskLog()">查看日志</button>
          <button type="button" class="btn btn-sm btn-red" onclick="removeQueueTask('${esc(active.id)}')">停止当前</button>
        </div>
      </div>
      <div class="td-meta-row">
        <span class="mono" data-i18n-skip>${esc(seedTxt)}</span>
        ${active.out_name ? `<span class="mono" data-i18n-skip>${esc(active.out_name)}</span>` : ''}
        <span data-i18n-skip>${esc(active.progress_text || '')}</span>
      </div>
      ${active.prompt ? `<div class="td-prompt" data-i18n-skip>${esc(active.prompt.slice(0, 180))}</div>` : ''}
    </div>`);
  }

  pending.forEach((it, idx) => {
    const srcTag = it.source === 'mcp' ? '<span class="td-pill mcp" data-i18n-skip>LAN MCP</span>' : '';
    const seedTxt = it.seed >= 0 ? `seed=${it.seed}` : '随机种子';
    parts.push(`<div class="td-card">
      <div class="td-card-top">
        <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
          <span class="td-pill queued mono" data-i18n-skip>#${idx + 1}</span>
          <span class="td-pill canceled">${_kindBadgeLabel(it.kind)}</span>
          ${srcTag}
          <span class="td-card-title" data-i18n-skip>${esc(it.title)}</span>
        </div>
        <div class="td-ops">
          <button type="button" class="btn btn-sm" ${idx === 0 ? 'disabled' : ''} title="上移" onclick="reorderPendingTask('${esc(it.id)}','up')">↑</button>
          <button type="button" class="btn btn-sm" ${idx === pending.length - 1 ? 'disabled' : ''} title="下移" onclick="reorderPendingTask('${esc(it.id)}','down')">↓</button>
          <button type="button" class="btn btn-sm" title="移出队列" onclick="removeQueueTask('${esc(it.id)}')">×</button>
        </div>
      </div>
      <div class="td-meta-row">
        <span class="mono" data-i18n-skip>${esc(seedTxt)}</span>
        ${it.batch_total > 1 ? `<span>${_seedModeLabel(it.seed_mode)}</span>` : ''}
        ${it.out_name ? `<span class="mono" data-i18n-skip>${esc(it.out_name)}</span>` : ''}
      </div>
      ${it.prompt ? `<div class="td-prompt" data-i18n-skip>${esc(it.prompt.slice(0, 160))}</div>` : ''}
    </div>`);
  });

  if (!parts.length) {
    listEl.innerHTML = '<div class="empty-stage" style="padding:28px 16px;"><div style="font-weight:700;color:var(--ink-2);">当前没有运行或排队中的批量任务</div><div class="sub">可在左侧设置「连跑次数」与「种子策略」批量抽卡，或点击「+ 加入队列」连续排单。</div></div>';
  } else {
    listEl.innerHTML = parts.join('');
  }
}

export async function toggleQueuePause() {
  try {
    const res = await callApiJson('/api/queue/pause', { method: 'POST', body: JSON.stringify({ paused: !queueSnap?.paused }) });
    if (res.queue) applyQueueSnapshot(res.queue);
    if (!res.paused && (res.queue?.active || (res.queue?.pending_count || 0) > 0) && !sseSource) {
      callStartTaskWatch(true);
    }
    toast(res.paused ? '已暂停后续排队（当前任务完成后停止）' : '已恢复批量队列执行');
  } catch (err) { toast(err.message); }
}

export async function reorderPendingTask(id, direction) {
  try {
    const res = await callApiJson(`/api/queue/${encodeURIComponent(id)}/reorder`, {
      method: 'POST',
      body: JSON.stringify({ direction })
    });
    if (res.queue) applyQueueSnapshot(res.queue);
  } catch (err) { toast(err.message); }
}

export async function removeQueueTask(id) {
  try {
    const res = await callApiJson(`/api/queue/${encodeURIComponent(id)}`, { method: 'DELETE' });
    if (res.queue) applyQueueSnapshot(res.queue);
    toast(res.action === 'canceling_active' ? '正在停止当前运行任务...' : '已移出批量队列');
  } catch (err) { toast(err.message); }
}

export async function clearPendingQueue() {
  if (!(queueSnap?.pending_count > 0)) return toast('当前没有待跑任务');
  if (!confirm(I18n.text('确定清空全部排队中的待跑任务？'))) return;
  try {
    const res = await callApiJson('/api/queue/clear', { method: 'POST' });
    if (res.queue) applyQueueSnapshot(res.queue);
    toast(`已清空 ${res.cleared || 0} 条待跑任务`);
  } catch (err) { toast(err.message); }
}

export function debouncedLoadHistory() {
  clearTimeout(historySearchTimer);
  historySearchTimer = setTimeout(loadHistoryList, 200);
}

export async function loadHistoryList() {
  try {
    const kind = document.getElementById('thKindFilter')?.value || '';
    const status = document.getElementById('thStatusFilter')?.value || '';
    const search = (document.getElementById('thSearchInput')?.value || '').trim();
    const qs = new URLSearchParams({ kind, status, search, limit: '200' }).toString();
    const data = await callApiJson('/api/history?' + qs);
    historyItems = data.items || [];
    const hCntEl = document.getElementById('tdCntHistory');
    if (hCntEl) {
      const tot = Number(data.total ?? historyItems.length);
      hCntEl.textContent = String(tot);
      hCntEl.classList.toggle('idle', tot === 0);
    }
    const validIds = new Set(historyItems.map(x => x.id));
    historySelected = new Set([...historySelected].filter(id => validIds.has(id)));
    renderHistoryPane();
  } catch {}
}

export function toggleHistorySelectAll(checked) {
  historySelected.clear();
  if (checked) historyItems.forEach(it => historySelected.add(it.id));
  renderHistoryPane();
}

export function toggleHistorySelectOne(id, checked) {
  if (checked) historySelected.add(id);
  else historySelected.delete(id);
  const selAll = document.getElementById('thSelAll');
  if (selAll) selAll.checked = historyItems.length > 0 && historyItems.every(it => historySelected.has(it.id));
}

export function _historyParamsTableHtml(params) {
  if (!params || typeof params !== 'object') return '';
  const keys = [
    'checkpoint', 'lora', 'lora_strength', 'swap_engine', 'video_submode', 'aspect', 'mp', 'megapixels',
    'seconds', 'duration_mode', 'sampler', 'steps', 'cfg', 'seed', 'out_name',
    'upscaler', 'scale', 'quant', 'detail', 'interval', 'color_fix', 'batch_size', 'overlap', 'tile', 'tile_overlap', 'noise',
  ];
  const rows = [];
  keys.forEach(k => {
    const v = params[k];
    if (v !== undefined && v !== null && v !== '') {
      rows.push(`<tr><td class="mono" data-i18n-skip>${esc(k)}</td><td class="mono" data-i18n-skip>${esc(typeof v === 'object' ? JSON.stringify(v) : String(v))}</td></tr>`);
    }
  });
  if (!rows.length) return '';
  return `<details class="fold" style="padding:4px 8px;"><summary style="font-size:11.5px;">查看完整参数</summary><table class="td-kv">${rows.join('')}</table></details>`;
}

export function renderHistoryPane() {
  const listEl = document.getElementById('tdHistoryList');
  if (!listEl) return;
  const selAll = document.getElementById('thSelAll');
  if (selAll) selAll.checked = historyItems.length > 0 && historyItems.every(it => historySelected.has(it.id));

  if (!historyItems.length) {
    listEl.innerHTML = '<div class="empty-stage" style="padding:28px 16px;"><div style="font-weight:700;color:var(--ink-2);">暂无历史任务记录</div><div class="sub">完成的生图、生视频与换人任务会自动持久化到这里，支持回看与重跑。</div></div>';
    return;
  }

  listEl.innerHTML = historyItems.map(it => {
    const st = it.status || 'done';
    const checked = historySelected.has(it.id) ? 'checked' : '';
    const srcTag = it.source === 'mcp' ? '<span class="td-pill mcp" data-i18n-skip>LAN MCP</span>' : '';
    const outPath = it.output_path || it.result?.path || '';
    const isImgOut = /\.(png|jpe?g|webp)$/i.test(it.output_rel || it.output_name || it.result_url || '');
    const canLastFrame = st === 'done' && ['video', 'swap', 'upscale'].includes(it.kind) && !isImgOut && (it.output_rel || it.output_name);
    const thumbHtml = (st === 'done' && it.result_url)
      ? ((it.kind === 'image' || (it.kind === 'upscale' && /\.(png|jpe?g|webp)$/i.test(it.output_name || it.result_url || '')))
          ? `<a href="${esc(it.result_url)}" target="_blank" rel="noopener"><img class="td-thumb" src="${esc(it.result_url)}" loading="lazy" /></a>`
          : `<video class="td-thumb" src="${esc(it.result_url)}" muted preload="metadata"></video>`)
      : '';
    const timeTxt = (it.finished_at || it.created_at || '').replace('T', ' ').slice(5, 16);
    const seedTxt = it.seed >= 0 ? `seed=${it.seed}` : '随机种子';
    return `<div class="td-card">
      <div class="td-card-top">
        <div style="display:flex;align-items:flex-start;gap:7px;min-width:0;flex:1;">
          <input type="checkbox" ${checked} style="margin-top:3px;width:auto;" onchange="toggleHistorySelectOne('${esc(it.id)}', this.checked)" />
          <div style="display:flex;flex-direction:column;gap:4px;min-width:0;flex:1;">
            <div style="display:flex;align-items:center;gap:5px;flex-wrap:wrap;">
              <span class="td-pill ${esc(st)}">${_statusBadgeLabel(st)}</span>
              <span class="td-pill canceled">${_kindBadgeLabel(it.kind)}</span>
              ${srcTag}
              <span class="td-card-title" data-i18n-skip>${esc(it.title)}</span>
            </div>
            <div class="td-meta-row">
              <span class="mono" data-i18n-skip>${esc(timeTxt)}</span>
              ${it.elapsed_text ? `<span data-i18n-skip>${esc(it.elapsed_text)}</span>` : ''}
              <span class="mono" data-i18n-skip>${esc(seedTxt)}</span>
              ${it.output_rel ? `<span class="mono" data-i18n-skip>${esc(it.output_rel)}</span>` : ''}
            </div>
          </div>
        </div>
        ${thumbHtml}
      </div>
      ${it.prompt ? `<div class="td-prompt" data-i18n-skip>${esc(it.prompt.slice(0, 180))}</div>` : ''}
      ${it.error ? `<div class="td-err" data-i18n-skip>${esc(it.error)}</div>` : ''}
      <div class="td-ops">
        <button type="button" class="btn btn-sm btn-blue" onclick="rerunHistoryTask('${esc(it.id)}')">直接重跑</button>
        <button type="button" class="btn btn-sm" onclick="prefillFromHistory('${esc(it.id)}')">回填修改</button>
        ${canLastFrame ? `<button type="button" class="btn btn-sm" data-kind="${esc(it.kind)}" data-rel="${esc(it.output_rel || it.output_name)}" onclick="extractLastFrameToVideo(this.dataset.kind, this.dataset.rel)">尾帧续拍</button>` : ''}
        ${(st === 'done' && outPath) ? `<button type="button" class="btn btn-sm" onclick="handoffHistoryToUpscale('${esc(it.id)}')">2× 超分</button>` : ''}
        ${(st === 'done' && it.result_url) ? `<a class="btn btn-sm" href="${esc(it.result_url)}" download>下载</a>` : ''}
        <button type="button" class="btn btn-sm" onclick="deleteHistoryTask('${esc(it.id)}')">删除</button>
      </div>
      ${_historyParamsTableHtml(it.params)}
    </div>`;
  }).join('');
}

export async function rerunHistoryTask(id) {
  try {
    const res = await callApiJson(`/api/history/${encodeURIComponent(id)}/rerun`, { method: 'POST' });
    if (res.queue) applyQueueSnapshot(res.queue);
    if (!sseSource) callStartTaskWatch(true);
    switchTaskDrawerTab('queue');
    toast('已按原参数重新加入批量队列');
  } catch (err) { toast(err.message); }
}

export function handoffHistoryToUpscale(id) {
  const it = historyItems.find(x => x.id === id);
  const outPath = it?.output_path || it?.result?.path || '';
  if (!it || !outPath) return toast('未找到该历史成片路径');
  state.upscale.inputPath = outPath;
  state.upscale.inputUrl = it.result_url || '';
  state.upscale.inputName = it.output_name || _shotBaseName(outPath);
  state.upscale.inputMediaType = /\.(png|jpe?g|webp)$/i.test(state.upscale.inputName) ? 'image' : 'video';
  state.upscale.inputMeta = null;
  renderUpscaleDrops();
  setTask('upscale');
  closeTaskDrawer();
  toast('已载入至「高清超分」');
}

export function prefillFromHistory(id) {
  const it = historyItems.find(x => x.id === id);
  if (!it || !it.params) return toast('该历史记录缺少可回填参数');
  applyMetaParamsToWorkspace(it.kind, it.params);
  closeTaskDrawer();
  toast('已将历史参数回填到工作台');
}

export async function deleteHistoryTask(id) {
  try {
    await callApiJson(`/api/history/${encodeURIComponent(id)}`, { method: 'DELETE' });
    historySelected.delete(id);
    await loadHistoryList();
    toast('已删除历史记录');
  } catch (err) { toast(err.message); }
}

export async function deleteSelectedHistory() {
  const ids = [...historySelected];
  if (!ids.length) return toast('请先勾选要删除的历史记录');
  if (!confirm(I18n.text(`确定删除所选 ${ids.length} 条历史记录？`))) return;
  try {
    await callApiJson('/api/history/delete-many', { method: 'POST', body: JSON.stringify({ ids }) });
    historySelected.clear();
    await loadHistoryList();
    toast('已完成批量删除');
  } catch (err) { toast(err.message); }
}

export async function clearAllHistory() {
  if (!historyItems.length) return toast('当前没有历史记录');
  if (!confirm(I18n.text('确定清空全部历史任务记录？该操作不可恢复。'))) return;
  try {
    await callApiJson('/api/history/clear', { method: 'POST', body: JSON.stringify({ confirm: true }) });
    historySelected.clear();
    await loadHistoryList();
    toast('已清空全部历史任务');
  } catch (err) { toast(err.message); }
}


export async function toggleSwapPip() {
  if (document.pictureInPictureElement) {
    await document.exitPictureInPicture().catch(() => {});
    return;
  }
  const isXray = !document.getElementById('sw-xray-box')?.classList.contains('hidden');
  const vOrig = document.getElementById(isXray ? 'vidXrayOrig' : 'vidCurtOrig');
  const vOut = document.getElementById(isXray ? 'vidXrayOut' : 'vidCurtOut');
  if (!vOrig || !vOut || !vOut.src) return toast('请先加载对比视频');

  const probeCvs = document.createElement('canvas');
  const probeVid = document.createElement('video');
  if (typeof probeCvs.captureStream !== 'function' || typeof probeVid.requestPictureInPicture !== 'function') {
    return toast('当前浏览器不支持画中画小窗');
  }

  if (!_swapPipState) {
    const cvs = probeCvs;
    const pipVid = probeVid;
    pipVid.muted = true;
    pipVid.playsInline = true;
    pipVid.addEventListener('leavepictureinpicture', () => {
      if (_swapPipState) _swapPipState.active = false;
    });
    _swapPipState = { cvs, ctx: cvs.getContext('2d'), pipVid, active: false };
  }
  const { cvs, ctx, pipVid } = _swapPipState;
  cvs.width = vOut.videoWidth || vOrig.videoWidth || 720;
  cvs.height = vOut.videoHeight || vOrig.videoHeight || 1280;
  _swapPipState.active = true;

  const drawLoop = () => {
    if (!_swapPipState || !_swapPipState.active) return;
    const modeXray = !document.getElementById('sw-xray-box')?.classList.contains('hidden');
    const vo = document.getElementById(modeXray ? 'vidXrayOrig' : 'vidCurtOrig');
    const vn = document.getElementById(modeXray ? 'vidXrayOut' : 'vidCurtOut');
    ctx.fillStyle = '#0F172A';
    ctx.fillRect(0, 0, cvs.width, cvs.height);
    if (modeXray) {
      const aOrig = Number(document.getElementById('xrayOrigRange')?.value ?? 100) / 100;
      const aOut = Number(document.getElementById('xrayOutRange')?.value ?? 50) / 100;
      if (vo && vo.readyState >= 2) { ctx.globalAlpha = aOrig; ctx.drawImage(vo, 0, 0, cvs.width, cvs.height); }
      if (vn && vn.readyState >= 2) { ctx.globalAlpha = aOut; ctx.drawImage(vn, 0, 0, cvs.width, cvs.height); }
      ctx.globalAlpha = 1;
    } else {
      if (vo && vo.readyState >= 2) ctx.drawImage(vo, 0, 0, cvs.width, cvs.height);
      const pct = parseFloat(document.getElementById('curtLine')?.style.left || '50') / 100;
      const sx = Math.round(cvs.width * pct);
      if (vn && vn.readyState >= 2 && sx < cvs.width) {
        ctx.save();
        ctx.beginPath();
        ctx.rect(sx, 0, cvs.width - sx, cvs.height);
        ctx.clip();
        ctx.drawImage(vn, 0, 0, cvs.width, cvs.height);
        ctx.restore();
      }
      ctx.fillStyle = '#FFFFFF';
      ctx.fillRect(sx - 1, 0, 2, cvs.height);
    }
    requestAnimationFrame(drawLoop);
  };
  drawLoop();
  if (!pipVid.srcObject) pipVid.srcObject = cvs.captureStream(30);
  await pipVid.play().catch(() => {});
  if (vOut.paused) { vOut.play().catch(() => {}); }
  await pipVid.requestPictureInPicture().catch(err => {
    _swapPipState.active = false;
    toast('小窗打开失败：' + err.message);
  });
}

export function toggleSwapFullscreen() {
  const isXray = !document.getElementById('sw-xray-box')?.classList.contains('hidden');
  const target = isXray
    ? document.querySelector('#sw-xray-box .xray-box')
    : document.getElementById('sw-curt-box');
  if (!target) return;
  if (document.fullscreenElement) {
    document.exitFullscreen().catch(() => {});
  } else if (target.requestFullscreen) {
    target.requestFullscreen().catch(() => {});
  }
}

export function initSwapSeekSync() {
  [['vidCurtOrig', 'vidCurtOut'], ['vidXrayOrig', 'vidXrayOut']].forEach(([origId, outId]) => {
    const vOrig = document.getElementById(origId);
    const vOut = document.getElementById(outId);
    if (!vOrig || !vOut || vOut._fullSyncBound) return;
    vOut._fullSyncBound = true;

    const syncTime = () => {
      if (Math.abs(vOrig.currentTime - vOut.currentTime) > 0.04) {
        try { vOrig.currentTime = vOut.currentTime; } catch {}
      }
    };
    vOut.addEventListener('play', () => { syncTime(); vOrig.play().catch(() => {}); });
    vOut.addEventListener('pause', () => { vOrig.pause(); syncTime(); });
    vOut.addEventListener('seeking', syncTime);
    vOut.addEventListener('seeked', syncTime);
    vOut.addEventListener('ratechange', () => { vOrig.playbackRate = vOut.playbackRate; });
  });
}

export function setSwapStage(m) {
  const prevIds = !document.getElementById('sw-xray-box')?.classList.contains('hidden')
    ? ['vidXrayOut', 'vidXrayOrig']
    : (!document.getElementById('sw-curt-box')?.classList.contains('hidden')
        ? ['vidCurtOut', 'vidCurtOrig']
        : ['vidSwapOut', 'vidSwapOrig']);
  let curTime = 0;
  let wasPlaying = false;
  for (const id of prevIds) {
    const v = document.getElementById(id);
    if (v && v.src) {
      if (v.currentTime > 0) curTime = v.currentTime;
      if (!v.paused && !v.ended) wasPlaying = true;
      break;
    }
  }
  pauseAllStageVideos();
  document.getElementById('swm-side')?.classList.toggle('active', m === 'side');
  document.getElementById('swm-curt')?.classList.toggle('active', m === 'curtain');
  document.getElementById('swm-xray')?.classList.toggle('active', m === 'xray');
  document.getElementById('sw-side-box')?.classList.toggle('hidden', m !== 'side');
  document.getElementById('sw-curt-box')?.classList.toggle('hidden', m !== 'curtain');
  document.getElementById('sw-xray-box')?.classList.toggle('hidden', m !== 'xray');
  if (m === 'xray') updateXrayOpacity();
  initSwapSeekSync();
  const nextIds = m === 'xray'
    ? ['vidXrayOrig', 'vidXrayOut']
    : (m === 'curtain' ? ['vidCurtOrig', 'vidCurtOut'] : ['vidSwapOrig', 'vidSwapOut']);
  nextIds.forEach(id => {
    const v = document.getElementById(id);
    if (v && v.src) {
      try { if (Number.isFinite(curTime)) v.currentTime = curTime; } catch {}
      if (wasPlaying) v.play().catch(() => {});
    }
  });
}

export function updateXrayOpacity(triggerEl) {
  const root = (triggerEl && triggerEl.closest) ? triggerEl.closest('#sw-xray-box') : document.getElementById('sw-xray-box');
  if (!root) return;
  const origPct = Number(root.querySelector('#xrayOrigRange')?.value ?? 100);
  const outPct = Number(root.querySelector('#xrayOutRange')?.value ?? 50);
  const vOrig = root.querySelector('#vidXrayOrig');
  const vOut = root.querySelector('#vidXrayOut');
  if (vOrig) vOrig.style.opacity = String(origPct / 100);
  if (vOut) vOut.style.opacity = String(outPct / 100);
  ['#xrayOrigVal', '#xrayOrigCap'].forEach(sel => { const el = root.querySelector(sel); if (el) el.textContent = origPct + '%'; });
  ['#xrayOutVal', '#xrayOutCap'].forEach(sel => { const el = root.querySelector(sel); if (el) el.textContent = outPct + '%'; });
}

export function resetXrayOpacity(which, triggerEl) {
  const root = (triggerEl && triggerEl.closest) ? triggerEl.closest('#sw-xray-box') : document.getElementById('sw-xray-box');
  if (!root) return;
  const target = root.querySelector(which === 'orig' ? '#xrayOrigRange' : '#xrayOutRange');
  if (target) target.value = which === 'orig' ? '100' : '50';
  updateXrayOpacity(root);
}

export function dragCurt(e) {
  const boxEl = document.getElementById('sw-curt-box');
  if (!boxEl) return;
  const box = boxEl.getBoundingClientRect();
  if (!box || box.width <= 0) return;
  const cy = e.touches ? e.touches[0].clientY : e.clientY;
  // Ignore pointer/touch events on the native bottom video control bar so scrubbing/seeking never moves the curtain.
  if (Number.isFinite(cy) && (box.bottom - cy) < 54) return;
  const cx = e.touches ? e.touches[0].clientX : e.clientX;
  const p = Math.max(4, Math.min(96, ((cx - box.left) / box.width) * 100));
  document.getElementById('curtTop').style.clipPath = `inset(0 0 0 ${p}%)`;
  document.getElementById('curtLine').style.left = p + '%';
}

export function syncPlaySwap(play) {
  const isCurtain = !document.getElementById('sw-curt-box')?.classList.contains('hidden');
  const isXray = !document.getElementById('sw-xray-box')?.classList.contains('hidden');
  const activeIds = isXray ? ['vidXrayOrig', 'vidXrayOut'] : (isCurtain ? ['vidCurtOrig', 'vidCurtOut'] : ['vidSwapOrig', 'vidSwapOut']);
  const allSwapIds = ['vidSwapOrig', 'vidSwapOut', 'vidCurtOrig', 'vidCurtOut', 'vidXrayOrig', 'vidXrayOut'];
  allSwapIds.filter(id => !activeIds.includes(id)).forEach(id => {
    const v = document.getElementById(id); if (v) { try { v.pause(); } catch {} }
  });
  activeIds.forEach(id => {
    const v = document.getElementById(id);
    if (v && v.src) { if (play) v.play().catch(() => {}); else v.pause(); }
  });
}

export function syncResetSwap() {
  ['vidSwapOrig', 'vidSwapOut', 'vidCurtOrig', 'vidCurtOut', 'vidXrayOrig', 'vidXrayOut'].forEach(id => {
    const v = document.getElementById(id);
    if (v) { try { v.pause(); v.currentTime = 0; } catch {} }
  });
}
export async function openOutputFolder() {
  await callApiJson('/api/open-folder', { method: 'POST' }).catch(() => {});
}

registerActions({
  loadStatus,
  loadRecipes,
  loadPromptBank,
  getPromptTextByKind,
  applyPromptEntry,
  captureDraftPrompt,
  saveCurrentPrompt,
  savePromptFromTemp,
  deletePromptEntry,
  fillPromptById,
  renderPromptHistories,
  loadGallery,
  refreshGallerySafe,
  syncGalleryForCompletedTask,
  renderTopHardware,
  inferLoraFamilyJs,
  inferCkptPrecisionJs,
  inferVideoTargetRoleJs,
  buildGroupedLoraHtml,
  populateModelSelectors,
  renderExtraLoras,
  addExtraLora,
  updateExtraLora,
  removeExtraLora,
  _serializeExtraLoras,
  populateRefmodSelects,
  refreshCompatibilitySelects,
  updateImgEngineBadge,
  mountStage,
  renderProRail,
  stepCardsOf,
  syncRailActive,
  syncRailFromDom,
  expandStep,
  resetSteps,
  setCardSummary,
  updateStepSummaries,
  setMode,
  getSwapCtaLabel,
  setTask,
  syncBatchField,
  syncBatchUiFromState,
  setSwapEngine,
  updateSwapPinsHint,
  syncSwapField,
  setSwapCharType,
  updateSwapCustomPreview,
  resetSwapCustomPrompt,
  setImgSubmode,
  updateVidRefmodVisibility,
  syncShotsFollowFirst,
  syncShotsSplitExport,
  _findSameFamilyLoraForRole,
  setShotsMode,
  setVidSubmode,
  alignSamplingForLora,
  onVideoCkptChange,
  onSwapCkptChange,
  onVideoDwdChange,
  markProCustom,
  computeSchedulerKnots,
  onSchedulerPresetChange,
  onShiftInput,
  onStepsInput,
  onKnotsInput,
  onCfgInput,
  onSamplerChange,
  onStepCacheChange,
  enforceManualFoolproofing,
  applyFieldHighlights,
  snapWindowInputs,
  toggleExpertOverride,
  onVidDurPreset,
  syncVidField,
  syncImgField,
  _calcPipelineSizeInfo,
  _calcUpscaledSizeLabel,
  _resolveBoundLatentUpscaler,
  _refreshChainedUpscaleUi,
  setLatentUpscaleEnabled,
  setChainedUpscaleMode,
  syncLatentUpscale,
  _refreshRefineStepsHint,
  syncControlField,
  clearControlMedia,
  renderControlUi,
  addDialItem,
  updateDialItem,
  removeDialItem,
  _serializeDials,
  renderDialList,
  syncSparkReblockReuse,
  _formatRefWithModifiers,
  setRefItemMod,
  toggleRefPromptOnly,
  toggleChainedUpscale,
  syncChainedUpscale,
  syncUpscaleField,
  renderUpscaleDrops,
  clearUpscaleInput,
  onWinModeChange,
  syncBeginnerRecipeSelect,
  updateBeginnerSyncBanner,
  onBeginnerRecipeChange,
  resetVideoToAuto,
  resetBeginnerAuto,
  refreshOom,
  autoFixOom,
  pickFile,
  onFileInputChange,
  classifyDroppedFile,
  acceptDroppedFile,
  uploadFilesToTarget,
  bindDropZones,
  _classifyRatioJs,
  applySuggestedMediaAspect,
  applyUploadedFile,
  clearSwapMask,
  getRefCandidatesForInput,
  hideRefPop,
  renderRefPop,
  updateRefPop,
  pickRefItem,
  bindRefAutocomplete,
  previewBySrc,
  thumbAttrs,
  closePreview,
  clearSwapRole,
  renderSwapDrops,
  reorderRefList,
  attachRefReorderHandlers,
  _refChipOrdHtml,
  renderSwapExtraList,
  _dropDimPill,
  renderVidDrops,
  renderShotsGlobalRefs,
  removeShotsGlobalRef,
  removeShotRef,
  clearVidFrame,
  renderVidMultiList,
  renderImgRefList,
  syncInpaintField,
  renderInpaintDrops,
  addRefmodFromSelect,
  _normalizeRefmodItems,
  setGlobalRefmodStrength,
  renderRefmodLists,
  _shotBaseName,
  _parseShotRefmodItem,
  clearShotFrame,
  addShotRefmod,
  setShotRefmodStrength,
  syncShotField,
  removeShotRefmod,
  deleteSelectedRefmod,
  deleteRefmodByName,
  renderRefmodModalExisting,
  renderShotCards,
  chainPrevShotLastFrame,
  renderSingleShot,
  concatRenderedShots,
  addShotCard,
  importShotsJsonDialog,
  openRefmodModal,
  renderRefmodDraftList,
  submitBuildRefmod,
  aiAnalyzeSwap,
  aiPolishSwap,
  aiWatchSwapPrompt,
  triggerStoryboardDetectCuts,
  applyDetectedCutsFromVideo,
  detectSwapGuideCuts,
  aiVideoPrompt,
  aiImagePrompt,
  insertCutSymbol,
  fillVidTemplate,
  fillImgTemplate,
  fillSwapTemplate,
  showRecipeHover,
  renderRecipePills,
  deleteSelectedCustomRecipe,
  applyRecipe,
  saveCurrentAsRecipe,
  deleteRecipe,
  invalidateParsedComfy,
  parseComfyJson,
  saveParsedComfyRecipe,
  drawSig,
  buildTaskPayload,
  renderModelReadiness,
  openModelReadinessDetails,
  schedulePreview,
  updateCli,
  applyFixPatch,
  renderConflictsAndVram,
  runLivePreview,
  openPreflightModal,
  preflightRecheck,
  preflightFixOne,
  preflightFixAll,
  confirmPreflightRun,
  submitGeneration,
  selectGalleryItem,
  pauseAllStageVideos,
  clearActiveStage,
  renderActiveStage,
  handoffActiveToUpscale,
  selectGalleryByName,
  setGalPage,
  renderGallery,
  deleteGallery,
  extractLastFrameToVideo,
  handoffImage,
  reuseActiveStageMeta,
  applyMetaParamsToWorkspace,
  openTaskDrawer,
  closeTaskDrawer,
  switchTaskDrawerTab,
  applyQueueSnapshot,
  refreshQueueAndHistory,
  _kindBadgeLabel,
  _statusBadgeLabel,
  _seedModeLabel,
  renderBatchQueuePane,
  toggleQueuePause,
  reorderPendingTask,
  removeQueueTask,
  clearPendingQueue,
  debouncedLoadHistory,
  loadHistoryList,
  toggleHistorySelectAll,
  toggleHistorySelectOne,
  _historyParamsTableHtml,
  renderHistoryPane,
  rerunHistoryTask,
  handoffHistoryToUpscale,
  prefillFromHistory,
  deleteHistoryTask,
  deleteSelectedHistory,
  clearAllHistory,
  toggleSwapPip,
  toggleSwapFullscreen,
  initSwapSeekSync,
  setSwapStage,
  updateXrayOpacity,
  resetXrayOpacity,
  dragCurt,
  syncPlaySwap,
  syncResetSwap,
  openOutputFolder,
});
