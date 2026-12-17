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
    const { target, mode } = resolveTarget(name);
    const holder = document.createElement('div');
    holder.className = `dock-slot dock-slot--${name.replace(/[^a-z0-9]+/gi, '-')}`;
    holder.dataset.dockSlot = name;
    if (mode === 'prepend' && target.firstChild) target.insertBefore(holder, target.firstChild);
    else if (mode === 'after' && target.insertAdjacentElement) target.insertAdjacentElement('afterend', holder);
    else target.appendChild(holder);
    const ctx = { element: holder, page, adapter: cfg.adapter || {}, pluginId: opts.pluginId || '', config: cfg };
    let result = null;
    try { result = handler(holder, ctx); } catch (err) {
      holder.textContent = `[Dock slot error: ${name}]`;
      console.error('[TelaDock] slot error', name, err);
    }
    return { element: holder, ctx, result, unmount() { holder.remove(); } };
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

  const api = {
    base: BASE,
    page,
    config: cfg,
    mountSlot,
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
      openDock() { window.open(`${BASE}/`, '_blank', 'noopener'); },
      openModal(id) { try { return window.openModal?.(id); } catch (_) {} },
      setTask(task) { try { return window.setTask?.(task); } catch (_) {} },
      setMode(mode) { try { return window.setMode?.(mode, true); } catch (_) {} },
    },
  };

  window.TelaDock = api;
})();
