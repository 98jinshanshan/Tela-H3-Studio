/* TelaDock frontend SDK: slots, HTTP, events and Tela action bridge. */
(() => {
  if (window.TelaDock) return;
  const BASE = '/__dock';
  const cfg = window.TELA_DOCK_CONFIG || {};
  const page = location.pathname.startsWith(BASE) ? 'dock' : 'tela';
  const listeners = new Map();
  let source = null;

  function ensureSource() {
    if (source) return source;
    source = new EventSource(`${BASE}/events`);
    source.onmessage = () => {};
    return source;
  }

  function floatingRoot() {
    let root = document.getElementById('tela-dock-floating');
    if (!root) {
      root = document.createElement('div');
      root.id = 'tela-dock-floating';
      root.className = 'dock-floating';
      document.body.appendChild(root);
    }
    return root;
  }

  /* ---- unified settings tab (D: 插件统一标签页) ----
   * Creates a 插件 tab in the official #settingsModal tab bar plus an empty
   * .dock-plugins-pane that the settings.section slot targets. Official
   * switchSettingsTab() only knows its own five tabs, so it is wrapped to
   * deactivate ours and hide the pane whenever an official tab is chosen. */
  const SETTINGS_TAB_ID = 'dock-plugins';

  function ensureSettingsTab() {
    if (page !== 'tela') return null;
    const tabs = document.querySelector('#settingsModal .cfg-tabs');
    const body = document.querySelector('#settingsModal .modal-b');
    if (!tabs || !body) return null;
    let pane = document.getElementById('cfgPane-' + SETTINGS_TAB_ID);
    if (!pane) {
      pane = document.createElement('div');
      pane.id = 'cfgPane-' + SETTINGS_TAB_ID;
      pane.className = 'cfg-pane hidden dock-plugins-pane';
      body.appendChild(pane);
    }
    let btn = tabs.querySelector('[data-tab="' + SETTINGS_TAB_ID + '"]');
    if (!btn) {
      btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'cfg-tab';
      btn.dataset.tab = SETTINGS_TAB_ID;
      btn.textContent = '插件';
      btn.title = 'Tela Dock 插件提供的功能';
      const showPane = () => {
        tabs.querySelectorAll('.cfg-tab').forEach((b) => b.classList.toggle('active', b === btn));
        body.querySelectorAll('.cfg-pane').forEach((p) => p.classList.toggle('hidden', p !== pane));
      };
      btn.addEventListener('click', showPane);
      tabs.appendChild(btn);
      // Belt and braces: hide our pane whenever an official tab is clicked,
      // even if switchSettingsTab is not yet on window (module load order).
      tabs.addEventListener('click', (ev) => {
        const t = ev.target;
        if (t instanceof Element && t.classList.contains('cfg-tab') && t !== btn) {
          pane.classList.add('hidden');
          btn.classList.remove('active');
        }
      });
      const orig = window.switchSettingsTab;
      if (typeof orig === 'function' && !window.__telaDockSettingsTabPatched) {
        window.switchSettingsTab = function patched(tab) {
          const ret = orig.apply(this, arguments);
          btn.classList.remove('active');
          pane.classList.add('hidden');
          return ret;
        };
        window.__telaDockSettingsTabPatched = true;
      }
    }
    return pane;
  }

  function resolveTarget(name) {
    const slots = (cfg.adapter && cfg.adapter.slots) || {};
    const rule = slots[name] || {};
    let target = null;
    if (rule.selector) {
      try { target = document.querySelector(rule.selector); } catch (_) {}
    }
    if (!target && page === 'dock') {
      target = document.getElementById('dock-slots') || document.getElementById('dock-page');
    }
    if (!target) target = floatingRoot();
    return { target, mode: rule.mode || 'append' };
  }

  function mountSlot(name, handler, opts = {}) {
    const slots = (cfg.adapter && cfg.adapter.slots) || {};
    const rule = slots[name] || {};
    const holder = document.createElement('div');
    holder.className = `dock-slot dock-slot--${name.replace(/[^a-z0-9]+/gi, '-')}`;
    holder.dataset.dockSlot = name;
    const ctx = { element: holder, page, adapter: cfg.adapter || {}, pluginId: opts.pluginId || '', config: cfg };
    let placed = false;
    const place = (target, mode) => {
      if (placed || !target) return false;
      placed = true;
      if (mode === 'prepend' && target.firstChild) target.insertBefore(holder, target.firstChild);
      else if (mode === 'after' && target.insertAdjacentElement) target.insertAdjacentElement('afterend', holder);
      else target.appendChild(holder);
      try { handler(holder, ctx); } catch (err) {
        holder.textContent = `[Dock slot error: ${name}]`;
        console.error('[TelaDock] slot error', name, err);
      }
      return true;
    };
    const direct = () => {
      if (!rule.selector) return false;
      let target = null;
      try { target = document.querySelector(rule.selector); } catch (_) {}
      return !!target && place(target, rule.mode || 'append');
    };
    if (direct()) return { element: holder, ctx, unmount() { holder.remove(); } };
    if (rule.selector && page === 'tela') {
      // Target may not exist yet (e.g. a pane another plugin creates): poll
      // briefly before falling back, so sections never leak to the floating
      // container when the real home is about to appear.
      let tries = 0;
      const timer = setInterval(() => {
        tries += 1;
        if (direct() || tries >= 40) {
          clearInterval(timer);
          if (!placed) { const fb = resolveTarget(name); place(fb.target, fb.mode); }
        }
      }, 250);
      return { element: holder, ctx, unmount() { clearInterval(timer); holder.remove(); } };
    }
    const fb = resolveTarget(name);
    place(fb.target, fb.mode);
    return { element: holder, ctx, unmount() { holder.remove(); } };
  }

  async function http(path, init = {}) {
    const resp = await fetch(path.startsWith('/') ? path : `${BASE}/${path}`, {
      credentials: 'same-origin',
      ...init,
    });
    const type = resp.headers.get('content-type') || '';
    const body = type.includes('json') ? await resp.json() : await resp.text();
    if (!resp.ok) throw Object.assign(new Error(`HTTP ${resp.status}`), { status: resp.status, body });
    return body;
  }

  /* ---- in-page Dock overlay (E: popup instead of a new browser window) ---- */
  let dockOverlay = null;
  function openDockOverlay() {
    if (dockOverlay) { dockOverlay.style.display = 'flex'; return; }
    dockOverlay = document.createElement('div');
    dockOverlay.id = 'tela-dock-overlay';
    dockOverlay.style.cssText = 'position:fixed;inset:0;z-index:2147483100;display:flex;'
      + 'align-items:center;justify-content:center;padding:24px;'
      + 'background:rgba(15,23,42,.42);backdrop-filter:blur(4px);';
    const frame = document.createElement('iframe');
    frame.src = `${BASE}/`;
    frame.title = 'Tela Dock';
    frame.style.cssText = 'width:min(960px,96vw);height:min(760px,92vh);border:1px solid '
      + 'var(--dock-border,#d1d5db);border-radius:14px;background:#fff;'
      + 'box-shadow:0 24px 60px rgba(15,23,42,.28);';
    const close = document.createElement('button');
    close.type = 'button';
    close.textContent = '×';
    close.title = '关闭';
    close.style.cssText = 'position:absolute;top:14px;right:18px;width:34px;height:34px;'
      + 'border-radius:50%;border:1px solid var(--dock-border,#d1d5db);background:#fff;'
      + 'font-size:20px;line-height:1;cursor:pointer;color:#111;';
    const hide = () => { if (dockOverlay) dockOverlay.style.display = 'none'; };
    close.addEventListener('click', hide);
    dockOverlay.addEventListener('click', (ev) => { if (ev.target === dockOverlay) hide(); });
    dockOverlay.appendChild(frame);
    dockOverlay.appendChild(close);
    document.body.appendChild(dockOverlay);
    window.addEventListener('message', (ev) => {
      if (ev.data && ev.data.type === 'tela-dock-close') hide();
    });
  }

  const api = {
    base: BASE,
    page,
    config: cfg,
    mountSlot,
    ensureSettingsTab,
    http: {
      get: (p) => http(p),
      post: (p, body) => http(p, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: body === undefined ? '' : JSON.stringify(body),
      }),
      del: (p) => http(p, { method: 'DELETE' }),
    },
    on(topic, fn) {
      if (typeof topic !== 'string' || typeof fn !== 'function') return () => {};
      if (!listeners.has(topic)) listeners.set(topic, []);
      listeners.get(topic).push(fn);
      ensureSource().addEventListener(topic, (ev) => {
        let data = {};
        try { data = JSON.parse(ev.data || '{}'); } catch (_) {}
        fn(data);
      });
      return () => {
        const arr = listeners.get(topic) || [];
        const idx = arr.indexOf(fn);
        if (idx >= 0) arr.splice(idx, 1);
      };
    },
    actions: {
      openDock() { openDockOverlay(); },
      closeDock() { if (dockOverlay) dockOverlay.style.display = 'none'; },
      openModal(id) { try { return window.openModal?.(id); } catch (_) {} },
      setTask(task) { try { return window.setTask?.(task); } catch (_) {} },
      setMode(mode) { try { return window.setMode?.(mode, true); } catch (_) {} },
    },
  };

  window.TelaDock = api;
})();
