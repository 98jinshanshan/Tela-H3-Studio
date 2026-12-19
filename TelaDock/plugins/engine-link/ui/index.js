/* engine-link UI: topbar three-state lamp + detail popover + settings section. */
const STATE_URL = '/__dock/api/engine-link/state';
const RECONNECT_URL = '/__dock/api/engine-link/reconnect';

function css(el, text) {
  if (el) el.textContent = text;
}

async function fetchState() {
  try {
    return await window.TelaDock.http.get(STATE_URL);
  } catch (err) {
    return {
      light: 'red',
      engine: { state: 'error', reason: String(err.message || err) },
      protocol: null,
      protocol_available: false,
      active_job: null,
      degraded: true,
      notes: ['engine-link backend unavailable'],
    };
  }
}

function paintLamp(btn, st) {
  const lamp = btn.querySelector('.el-lamp');
  if (lamp) lamp.dataset.light = st.light || 'grey';
  const label = btn.querySelector('.el-label');
  const eng = st.engine || {};
  let text = '引擎';
  if (st.light === 'green') text = eng.state === 'busy' ? '引擎忙碌' : '引擎就绪';
  else if (st.light === 'amber') text = '引擎连接中';
  else if (st.light === 'red') text = '引擎断开';
  else text = '引擎离线';
  css(label, text);
  const job = st.active_job;
  btn.title = [
    `引擎 ${eng.state || 'unknown'}${eng.version ? ' · v' + eng.version : ''}`,
    eng.tela_port ? `端口 :${eng.tela_port}` : '',
    eng.reason ? `原因：${eng.reason}` : '',
    job ? `当前作业 ${job.job_id} (${job.state} ${(job.progress || {}).percent || 0}%)` : '',
    st.protocol ? `协议 ${st.protocol.protocol} · ${st.protocol.engine_version || ''}` : '协议不可用（tep-server 未启用）',
    (st.notes || []).join('；'),
  ].filter(Boolean).join('\n');
}

function buildPopover(anchor, st) {
  const old = document.getElementById('engine-link-popover');
  if (old) old.remove();
  const pop = document.createElement('div');
  pop.id = 'engine-link-popover';
  pop.className = 'el-popover';
  const eng = st.engine || {};
  const proto = st.protocol;
  const rows = [
    ['灯态', st.light || '-'],
    ['引擎状态', `${eng.state || '-'}${eng.reason ? ' · ' + eng.reason : ''}`],
    ['版本', eng.version || '-'],
    ['端口', eng.tela_port || '-'],
    ['运行时长', eng.uptime_sec != null ? `${eng.uptime_sec}s` : '-'],
    ['协议', proto ? `${proto.protocol} · ready=${proto.ready}` : '不可用（tep-server 停用）'],
    ['完整性', proto ? (proto.integrity_ok ? '通过' : '未通过') : '-'],
    ['可用 Profile', proto ? (proto.profiles || []).join('、') : '-'],
  ];
  const job = st.active_job;
  rows.push(['当前作业', job ? `${job.job_id} · ${job.state} · ${(job.progress || {}).percent || 0}%` : '无']);
  pop.innerHTML = `
    <div class="el-pop-title">引擎与外部接入</div>
    <dl class="el-pop-rows">${rows.map(([k, v]) =>
      `<div class="el-pop-row"><dt>${k}</dt><dd>${String(v)}</dd></div>`).join('')}</dl>
    <div class="el-pop-actions">
      <button type="button" class="el-btn" data-el="reconnect">重新探活</button>
      <button type="button" class="el-btn" data-el="dock">打开 Dock 面板</button>
    </div>`;
  document.body.appendChild(pop);
  const rect = anchor.getBoundingClientRect();
  pop.style.top = `${rect.bottom + 8}px`;
  pop.style.left = `${Math.max(8, Math.min(rect.left, window.innerWidth - 330))}px`;
  pop.querySelector('[data-el="reconnect"]').addEventListener('click', async (ev) => {
    ev.target.disabled = true;
    try {
      await window.TelaDock.http.post(RECONNECT_URL);
      const fresh = await fetchState();
      paintLamp(anchor, fresh);
      buildPopover(anchor, fresh);
    } catch (err) {
      console.error('[engine-link] reconnect failed', err);
    } finally {
      ev.target.disabled = false;
    }
  });
  pop.querySelector('[data-el="dock"]').addEventListener('click', () => {
    window.TelaDock.actions.openDock();
  });
  setTimeout(() => {
    document.addEventListener('mousedown', function onDoc(ev) {
      if (!pop.contains(ev.target) && ev.target !== anchor && !anchor.contains(ev.target)) {
        pop.remove();
        document.removeEventListener('mousedown', onDoc);
      }
    });
  }, 0);
}

function mountLamp(host, pluginId) {
  host.mountSlot('topbar.right.before_settings', (el) => {
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'dock-topbar-button el-lamp-btn';
    btn.innerHTML = '<span class="el-lamp" data-light="grey"></span><span class="el-label">引擎…</span>';
    el.appendChild(btn);

    let timer = null;
    const refresh = async () => {
      const st = await fetchState();
      paintLamp(btn, st);
      const pop = document.getElementById('engine-link-popover');
      if (pop) buildPopover(btn, st);
      return st;
    };
    btn.addEventListener('click', async () => {
      const st = await refresh();
      buildPopover(btn, st);
    });
    refresh();
    timer = setInterval(refresh, 5000);

    host.on('engine.state', refresh);
    host.on('task.updated', refresh);
    host.on('plugins.changed', refresh);
  }, { pluginId });
}

function mountSettings(host, pluginId) {
  host.mountSlot('settings.section', (el) => {
    const box = document.createElement('section');
    box.className = 'el-settings';
    box.innerHTML = `
      <h3 class="el-settings-title">外部接入（engine-link）</h3>
      <div class="el-settings-body" data-el="body">加载中…</div>`;
    el.appendChild(box);

    const paint = async () => {
      const st = await fetchState();
      const body = box.querySelector('[data-el="body"]');
      const eng = st.engine || {};
      const proto = st.protocol;
      body.innerHTML = `
        <div class="el-kv"><span>灯态</span><b data-el="lamp" data-light="${st.light || 'grey'}">${st.light || '-'}</b></div>
        <div class="el-kv"><span>引擎</span><b>${eng.state || '-'}${eng.version ? ' · v' + eng.version : ''}${eng.tela_port ? ' · :' + eng.tela_port : ''}</b></div>
        <div class="el-kv"><span>协议</span><b>${proto ? `${proto.protocol}（manifest ready=${proto.ready}）` : '不可用 — tep-server 未启用或引擎离线'}</b></div>
        <div class="el-kv"><span>完整性</span><b>${proto ? (proto.integrity_ok ? '通过 ' + String(proto.manifest_sha256 || '').slice(0, 16) : '未通过') : '-'}</b></div>
        <div class="el-kv"><span>当前作业</span><b>${st.active_job ? `${st.active_job.job_id} · ${st.active_job.state}` : '无'}</b></div>
        <button type="button" class="el-btn" data-el="reconnect">重新探活</button>`;
      body.querySelector('[data-el="reconnect"]').addEventListener('click', async (ev) => {
        ev.target.disabled = true;
        try { await window.TelaDock.http.post(RECONNECT_URL); } finally { paint(); }
      });
    };
    paint();
    host.on('engine.state', paint);
    host.on('task.updated', paint);
    host.on('plugins.changed', paint);
  }, { pluginId });
}

export async function register({ host, page, pluginId }) {
  // Tela page: lamp in the topbar + settings section (adapter falls back to a
  // floating container when #settingsModal is not in the DOM yet).
  // /__dock/ page: the settings panel lands on #dock-slots via the fallback.
  mountSettings(host, pluginId);
  if (page === 'tela') mountLamp(host, pluginId);
}
