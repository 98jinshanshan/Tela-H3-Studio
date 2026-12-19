/* TelaDock bootstrap: load config, SDK and enabled UI plugins. */
(async () => {
  const BASE = '/__dock';
  try {
    const cfg = await fetch(`${BASE}/config.json`, { cache: 'no-store' }).then((r) => r.json());
    cfg.page = location.pathname.startsWith(BASE) ? 'dock' : 'tela';
    window.TELA_DOCK_CONFIG = cfg;
  } catch (err) {
    console.error('[TelaDock] config load failed', err);
    return;
  }

  if (!document.getElementById('tela-dock-root')) {
    const root = document.createElement('div');
    root.id = 'tela-dock-root';
    document.body.appendChild(root);
  }

  await import(`${BASE}/sdk.js`);
  const dock = window.TelaDock;
  if (!dock) return;

  // Create the unified 插件 tab + pane BEFORE plugins register their
  // settings.section slots, so they land inside the official modal directly.
  try { dock.ensureSettingsTab?.(); } catch (err) {
    console.error('[TelaDock] settings tab init failed', err);
  }

  let manifest;
  try {
    manifest = await fetch(`${BASE}/manifest.json`, { cache: 'no-store' }).then((r) => r.json());
  } catch (err) {
    console.error('[TelaDock] manifest load failed', err);
    return;
  }

  for (const plugin of manifest.plugins || []) {
    if (!plugin.ui) continue;
    try {
      const mod = await import(`${plugin.ui}?v=${encodeURIComponent(plugin.version || '0')}`);
      if (typeof mod.register === 'function') {
        await mod.register({ pluginId: plugin.id, plugin, host: dock, page: dock.page });
      }
    } catch (err) {
      console.error(`[TelaDock] UI plugin ${plugin.id} failed`, err);
    }
  }
})();
