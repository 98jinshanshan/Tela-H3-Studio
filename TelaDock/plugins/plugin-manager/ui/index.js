/* plugin-manager UI: minimal topbar entry on Tela pages, full panel on /__dock/. */
const ENGINE_STATE_URL = '/__dock/api/headless-engine/state';
const PLUGIN_URL = '/__dock/api/plugin-manager/plugins';

function dotClass(state) {
  if (state === 'ready' || state === 'busy') return 'dock-dot ready';
  if (state === 'warming' || state === 'draining') return 'dock-dot warming';
  if (state === 'error') return 'dock-dot error';
  return 'dock-dot';
}

async function engineState() {
  try {
    const data = await window.TelaDock.http.get(ENGINE_STATE_URL);
    return data.engine || {};
  } catch (err) {
    return { state: 'error', reason: 'headless-engine plugin unavailable' };
  }
}

function mountTopbar(host, pluginId) {
  host.mountSlot('topbar.right.before_settings', (el) => {
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'dock-topbar-button';
    btn.title = 'Tela Dock 插件宿主：状态与插件管理';
    btn.innerHTML = '<span class="dock-dot"></span><span>Dock</span>';
    btn.addEventListener('click', () => host.actions.openDock());
    el.appendChild(btn);

    const paint = async () => {
      const engine = await engineState();
      const dot = btn.querySelector('.dock-dot');
      if (dot) dot.className = dotClass(engine.state);
      btn.title = `Tela Dock · 引擎 ${engine.state || 'unknown'}${engine.reason ? ' · ' + engine.reason : ''}`;
    };
    paint();
    setInterval(paint, 5000);
  }, { pluginId });
}

function renderPlugins(container, plugins) {
  const list = container.querySelector('[data-dock="plugins"]');
  if (!list) return;
  list.innerHTML = '';
  for (const p of plugins) {
    const li = document.createElement('li');
    li.className = 'dock-plugin-item';
    const info = document.createElement('div');
    info.innerHTML = `<div class="dock-plugin-name">${p.name || p.id}</div>`
      + `<div class="dock-plugin-meta">${p.id} · v${p.version} · ${p.type || 'service'} · ${p.enabled ? '已启用' : '已停用'}${p.error ? ' · ' + p.error : ''}</div>`;
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'dock-btn';
    btn.textContent = p.enabled ? '停用' : '启用';
    btn.addEventListener('click', async () => {
      btn.disabled = true;
      try {
        await window.TelaDock.http.post(`/__dock/api/plugin-manager/${encodeURIComponent(p.id)}/${p.enabled ? 'disable' : 'enable'}`);
        await loadPlugins(container);
      } catch (err) {
        console.error('[TelaDock] plugin toggle failed', err);
      } finally {
        btn.disabled = false;
      }
    });
    li.appendChild(info);
    li.appendChild(btn);
    list.appendChild(li);
  }
}

async function loadPlugins(container) {
  try {
    const data = await window.TelaDock.http.get(PLUGIN_URL);
    renderPlugins(container, data.plugins || []);
  } catch (err) {
    const list = container.querySelector('[data-dock="plugins"]');
    if (list) list.innerHTML = `<li class="dock-error">插件列表加载失败：${err.message}</li>`;
  }
}

/* ---------- D4 全家桶 ---------- */
const BUNDLES_URL = '/__dock/api/plugin-manager/bundles';

function bundleRow(b) {
  const li = document.createElement('li');
  li.className = 'dock-plugin-item';
  const info = document.createElement('div');
  info.innerHTML = `<div class="dock-plugin-name">${b.id || '?'}</div>`
    + `<div class="dock-plugin-meta">v${b.version || '?'} · ${b.plugins?.length || 0} 插件`
    + ` · 套餐 ${b.profiles?.join('/') || '-'}`
    + `${b.valid === false ? ' · <span class="dock-error">清单无效</span>' : ''}`
    + `${b.error ? ' · ' + b.error : ''}</div>`;
  li.appendChild(info);

  if (b.id && b.valid !== false) {
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'dock-btn';
    btn.textContent = '安装';
    btn.title = `一键安装 ${b.id}（默认 full 套餐，自动备份 registry）`;
    btn.addEventListener('click', async () => {
      btn.disabled = true;
      btn.textContent = '安装中…';
      try {
        const res = await window.TelaDock.http.post(BUNDLES_URL + '/install',
          { bundle: b.id, profile: 'full' });
        const on = (res.applied || []).filter((a) => a.enabled).length;
        const off = (res.applied || []).filter((a) => !a.enabled).length;
        btn.textContent = `已装 (+${on}/-${off})`;
        btn.title = `快照: ${res.snapshot || '-'}`;
        if (res.notes?.length) console.info('[TelaDock] bundle notes', res.notes);
      } catch (err) {
        btn.textContent = '失败';
        btn.title = err.message + (err.body ? ` · ${err.body}` : '');
        console.error('[TelaDock] bundle install failed', err);
      } finally {
        btn.disabled = false;
      }
    });
    li.appendChild(btn);
  }
  return li;
}

async function loadBundles(container) {
  const list = container.querySelector('[data-dock="bundles"]');
  if (!list) return;
  try {
    const data = await window.TelaDock.http.get(BUNDLES_URL);
    const bundles = data.bundles || [];
    const installs = data.installs || [];
    list.innerHTML = '';
    if (!bundles.length) {
      list.innerHTML = '<li class="dock-plugin-meta">没有可用的 bundle 清单（bundles/*.json）</li>';
      return;
    }
    for (const b of bundles) list.appendChild(bundleRow(b));

    const last = installs.find((i) => !i.rolled_back);
    const foot = container.querySelector('[data-dock="bundles-foot"]');
    if (foot) {
      if (last) {
        foot.innerHTML = '';
        const rb = document.createElement('button');
        rb.type = 'button';
        rb.className = 'dock-btn';
        rb.textContent = `回滚 ${last.bundle}（${last.at || ''}）`;
        rb.addEventListener('click', async () => {
          rb.disabled = true;
          rb.textContent = '回滚中…';
          try {
            const res = await window.TelaDock.http.post(BUNDLES_URL + '/rollback',
              { bundle: last.bundle });
            rb.textContent = `已回滚（${(res.changed || []).length} 项变更）`;
            await loadPlugins(container);
          } catch (err) {
            rb.textContent = '回滚失败';
            rb.title = err.message;
            console.error('[TelaDock] bundle rollback failed', err);
          } finally {
            rb.disabled = false;
          }
        });
        foot.appendChild(rb);
      } else {
        foot.innerHTML = '<span class="dock-plugin-meta">暂无可回滚的安装记录</span>';
      }
    }
  } catch (err) {
    list.innerHTML = `<li class="dock-error">全家桶列表加载失败：${err.message}</li>`;
  }
}

function mountPanel(host, pluginId) {
  host.mountSlot('dock.main', (el) => {
    el.innerHTML = `
      <section class="dock-manager">
        <div class="dock-engine-summary">
          <span class="dock-dot" data-dock="dot"></span>
          <span data-dock="engine">引擎状态加载中…</span>
        </div>
        <h2 style="font-size:15px;margin:18px 0 8px;">全家桶（一键安装 / 回滚）</h2>
        <ul class="dock-plugin-list" data-dock="bundles"></ul>
        <div style="margin-top:8px;" data-dock="bundles-foot"></div>
        <h2 style="font-size:15px;margin:18px 0 8px;">已安装插件</h2>
        <ul class="dock-plugin-list" data-dock="plugins"></ul>
        <p class="dock-plugin-meta" style="margin-top:14px;">
          此页面由 plugin-manager 插件挂载；关闭 Tela 页面不影响后台引擎。
        </p>
      </section>`;

    const paint = async () => {
      const engine = await engineState();
      const dot = el.querySelector('[data-dock="dot"]');
      const text = el.querySelector('[data-dock="engine"]');
      if (dot) dot.className = dotClass(engine.state);
      if (text) {
        const version = engine.version ? ` · v${engine.version}` : '';
        const port = engine.tela_port ? ` · :${engine.tela_port}` : '';
        text.textContent = `引擎 ${engine.state || 'unknown'}${version}${port}${engine.reason ? ' · ' + engine.reason : ''}`;
      }
    };

    paint();
    loadPlugins(el);
    loadBundles(el);
    setInterval(paint, 4000);
    host.on('engine.state', paint);
    host.on('plugins.changed', () => { loadPlugins(el); loadBundles(el); });
  }, { pluginId });
}

export async function register({ host, page, pluginId }) {
  if (page === 'tela') mountTopbar(host, pluginId);
  else mountPanel(host, pluginId);
}
