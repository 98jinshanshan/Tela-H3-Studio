/* update-git-safe UI: 「安全拉取仓库更新」 button + last-result note.
 *
 * D5 (基线归零): the button, result area and git-safe logic used to live in the
 * protected studio/static/index.html + system-modals.js as local customizations.
 * They move here so the official baseline stays pristine (TDK-1 §7 step 2/3/4).
 *
 * - Button mounts into #updActionsRow (update modal) with the official styling
 *   of the neighbouring #btnApplyUpdate, and calls the plugin's own
 *   POST /__dock/api/update-git-safe/apply (drain -> fetch -> 3-way merge ->
 *   resume), not the removed official /api/update/git-safe route.
 * - Visibility mirrors the official can_git_safe_update semantics: only when the
 *   official update check says an update is available, the tree is git-managed,
 *   and no pending apply is waiting.
 * - Result note renders below #updSummaryTxt from the plugin state endpoint.
 */
const APPLY_URL = '/__dock/api/update-git-safe/apply';
const STATE_URL = '/__dock/api/update-git-safe/state';
const CHECK_URL = '/api/update/check?force=0';

const BTN_STYLE = 'background:var(--blue);color:#fff;border:none;padding:6px 14px;';

// Visible stage machine for the git-safe pull (D6: progress + retry).
const STAGE_LABEL = {
  idle: '空闲',
  checking: '① 核对上游版本元数据',
  fetching: '② 拉取上游标签（网络传输）',
  merging: '③ 白名单三方合并（保留本地修改）',
  backing_up: '④ 备份旧版本',
  restarting: '⑤ 重启引擎加载新版本',
  done: '✓ 完成',
  failed: '✗ 失败',
  working: '进行中',
};
const STAGE_PCT = { checking: 5, fetching: 25, merging: 60, backing_up: 80, restarting: 92, done: 100, failed: 0 };

async function officialUpdateInfo() {
  try {
    return await window.TelaDock.http.get(CHECK_URL);
  } catch (_) {
    return null; // official engine not reachable — keep button hidden
  }
}

async function pluginState() {
  try {
    return await window.TelaDock.http.get(STATE_URL);
  } catch (_) {
    return null;
  }
}

function resultText(gr, curVer) {
  const kept = Array.isArray(gr.preserved) ? gr.preserved : [];
  const pieces = [`上次安全更新至 v${gr.to_version || curVer}：更新 ${((gr.updated || []).length + (gr.merged || []).length)} 个文件`];
  if ((gr.merged || []).length) pieces.push(`其中自动合并 ${gr.merged.length} 个`);
  if (kept.length) pieces.push(`保留本地修改 ${kept.length} 个`);
  let txt = pieces.join('，') + '。';
  if (kept.length) {
    const names = kept.slice(0, 5).map((x) => x.path).join('、');
    txt += ` 未覆盖的本地文件：${names}${kept.length > 5 ? ' 等' : ''}。`;
    if (gr.preserved_dir) txt += ` 上游版本已另存至 ${gr.preserved_dir} 供手动合并。`;
  }
  if (gr.app_updated === false) txt += ' 版本文件保留本地版，手动合并后才会切换版本号。';
  return txt;
}

async function refresh(row, note) {
  const [info, st] = await Promise.all([officialUpdateInfo(), pluginState()]);
  const btn = document.getElementById('dock-git-safe-update');
  if (btn) {
    const show = !!(
      info && info.ok && info.update_available && info.git_managed
      && !info.pending_apply && st && st.is_git_repo && !st.busy
    );
    btn.classList.toggle('hidden', !show);
  }
  if (note) {
    const gr = st && st.last_result && st.last_result.action === 'git_safe_update' && st.last_result.ok
      ? st.last_result : null;
    if (gr) {
      note.textContent = resultText(gr, (info && info.current_version) || '');
      note.classList.remove('hidden');
    } else {
      note.textContent = '';
      note.classList.add('hidden');
    }
  }
}

function ensureButton(row) {
  let btn = document.getElementById('dock-git-safe-update');
  if (btn && btn.parentElement !== row) row.appendChild(btn);
  if (!btn) {
    btn = document.createElement('button');
    btn.type = 'button';
    btn.id = 'dock-git-safe-update';
    btn.className = 'btn btn-sm hidden';
    btn.style.cssText = BTN_STYLE;
    btn.textContent = '安全拉取仓库更新（保留本地修改）';
    btn.addEventListener('click', async () => {
      btn.disabled = true;
      const note = document.getElementById('dock-git-safe-result');
      const retry = ensureRetry(btn.parentElement || btn);
      try {
        const ack = await window.TelaDock.http.post(APPLY_URL, {});
        if (ack && ack.already_latest) {
          if (note) {
            note.textContent = `✓ 当前已是最新版本（v${ack.to_version || ''}），无需更新。`;
            note.classList.remove('hidden');
          }
          btn.classList.add('hidden');
          return;
        }
        btn.classList.add('hidden');
        if (retry) retry.classList.add('hidden');
        if (note) {
          note.textContent = ack && ack.tag
            ? `正在安全拉取上游仓库标签 ${ack.tag}：仅更新未改动文件，本地修改将自动保留…`
            : '正在安全拉取上游仓库：仅更新未改动文件，本地修改将自动保留…';
          note.classList.remove('hidden');
        }
        // Visible run record: poll the plugin state until the apply finishes
        // (official callStartTaskWatch is module-private, not reachable here).
        let ticks = 0;
        const timer = setInterval(async () => {
          ticks += 1;
          const st = await pluginState();
          window.__dgsLastState = st;
          if (st) renderProgress(st);
          if (!st || (!st.busy && (ticks > 2 || st.progress?.stage === 'done'
              || st.progress?.stage === 'failed')) || ticks > 900) {
            clearInterval(timer);
            showRetryIfFailed();
            refresh(null, note);
            if (st && st.progress?.stage === 'failed' && note) {
              note.textContent = `安全更新失败：${st.last_error || '未知错误'}（可点击"重试安全拉取"，已拉取的标签对象会复用）`;
              note.classList.remove('hidden');
            }
          } else if (note && st.busy && st.progress?.detail) {
            note.textContent = `${STAGE_LABEL[st.progress.stage] || '进行中'}：${st.progress.detail}`;
          }
        }, 1500);
      } catch (err) {
        if (note) {
          note.textContent = `安全更新失败：${String(err.message || err)}（可点击"重试安全拉取"）`;
          note.classList.remove('hidden');
        }
        if (retry) retry.classList.remove('hidden');
        console.error('[update-git-safe] apply failed', err);
        refresh(null, note);
      } finally {
        btn.disabled = false;
      }
    });
    // Insert right after the official 一键下载并更新重启 button when present.
    const anchor = document.getElementById('btnApplyUpdate');
    if (anchor && anchor.parentElement === row) anchor.insertAdjacentElement('afterend', btn);
    else row.appendChild(btn);
  }
}

function ensureNote(summary) {
  let note = document.getElementById('dock-git-safe-result');
  if (note && note.parentElement !== summary.parentElement) {
    summary.parentElement.insertBefore(note, summary.nextSibling);
  }
  if (!note) {
    note = document.createElement('div');
    note.id = 'dock-git-safe-result';
    note.className = 'sub hidden';
    note.style.lineHeight = '1.5';
    summary.insertAdjacentElement('afterend', note);
  }
  return note;
}

/* ---- D6: progress bar + retry (visible stage machine) ---- */
function ensureProgress(note) {
  let bar = document.getElementById('dock-git-safe-progress');
  if (bar) return bar;
  bar = document.createElement('div');
  bar.id = 'dock-git-safe-progress';
  bar.className = 'hidden';
  bar.style.cssText = 'margin:6px 0 2px;max-width:560px;';
  bar.innerHTML =
    '<div style="display:flex;justify-content:space-between;font-size:12px;'
    + 'color:var(--text-2,#666);margin-bottom:3px;">'
    + '<span class="dgs-stage">准备中…</span><span class="dgs-pct">0%</span></div>'
    + '<div style="height:8px;background:rgba(0,0,0,.08);border-radius:6px;overflow:hidden;">'
    + '<div class="dgs-fill" style="height:100%;width:0;background:var(--blue,#3b82f6);'
    + 'transition:width .4s;"></div></div>'
    + '<div class="dgs-detail sub" style="margin-top:3px;font-size:11px;'
    + 'color:var(--text-3,#999);word-break:break-all;"></div>';
  note.insertAdjacentElement('beforebegin', bar);
  return bar;
}

function renderProgress(st) {
  const bar = ensureProgress(document.getElementById('dock-git-safe-result'));
  const pr = (st && st.progress) || {};
  const stage = pr.stage || (st && st.busy ? 'working' : 'idle');
  const pct = typeof pr.pct === 'number' ? pr.pct : (STAGE_PCT[stage] || 0);
  bar.classList.remove('hidden');
  const q = (c) => bar.querySelector(c);
  q('.dgs-stage').textContent = STAGE_LABEL[stage] || stage;
  q('.dgs-pct').textContent = pct + '%';
  q('.dgs-fill').style.width = Math.max(0, Math.min(100, pct)) + '%';
  q('.dgs-fill').style.background = stage === 'failed'
    ? 'var(--red,#ef4444)' : (stage === 'done' ? 'var(--green,#22c55e)' : 'var(--blue,#3b82f6)');
  if (pr.detail) q('.dgs-detail').textContent = pr.detail;
  if (!st || (!st.busy && stage === 'idle')) bar.classList.add('hidden');
}

function ensureRetry(row) {
  let rb = document.getElementById('dock-git-safe-retry');
  if (rb && rb.parentElement !== row) row.appendChild(rb);
  if (!rb) {
    rb = document.createElement('button');
    rb.type = 'button';
    rb.id = 'dock-git-safe-retry';
    rb.className = 'btn btn-sm hidden';
    rb.textContent = '重试安全拉取';
    rb.title = '上一次安全拉取失败后，点击重试（git fetch 可断点续传，已下载的标签对象会复用）';
    rb.addEventListener('click', () => {
      const btn = document.getElementById('dock-git-safe-update');
      rb.classList.add('hidden');
      if (btn) { btn.classList.remove('hidden'); btn.click(); }
    });
    row.appendChild(rb);
  }
  return rb;
}

function showRetryIfFailed() {
  const st = window.__dgsLastState;
  const rb = document.getElementById('dock-git-safe-retry');
  if (!rb) return;
  const failed = st && st.progress && st.progress.stage === 'failed';
  rb.classList.toggle('hidden', !failed);
}

export async function register({ host, page, pluginId }) {
  if (page !== 'tela') return;
  let tries = 0;
  const tick = () => {
    const row = document.getElementById('updActionsRow');
    const summary = document.getElementById('updSummaryTxt');
    if (!row || !summary) return false;
    ensureButton(row);
    ensureNote(summary);
    refresh(row, document.getElementById('dock-git-safe-result'));
    return true;
  };
  if (tick()) return;
  const timer = setInterval(() => {
    tries += 1;
    if (tick() || tries > 60) clearInterval(timer);
  }, 500);
  // Official renderUpdateModal() toggles sibling buttons but never rebuilds
  // #updActionsRow, so the mounted nodes survive; re-check visibility anyway.
  setInterval(() => {
    if (document.getElementById('updActionsRow')) {
      refresh(null, document.getElementById('dock-git-safe-result'));
    }
  }, 5000);
  host.on('plugins.changed', tick);
}
