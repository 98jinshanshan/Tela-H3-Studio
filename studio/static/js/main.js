/* ============================================================================
 * Tela Studio Frontend ESM Entrypoint & Deterministic Boot Sequence
 * ========================================================================== */

import {
  store,
  state,
  saveWorkspacePrefs,
  restoreWorkspacePrefs,
} from './core/store-schema.js';
import {
  registerActions,
  initActionDelegation,
  initHwDock,
  initLayoutStickyObserver,
  syncLayoutStickyOffsets,
  startHwWatch,
  getThemePref,
  syncThemeControls,
} from './core/binding-actions.js';
import { bindTermScrollListener } from './core/api-stream.js';
import { initModalHost, checkStudioUpdate } from './modals/system-modals.js';
import {
  loadStatus,
  loadRecipes,
  loadPromptBank,
  loadGallery,
  syncVidField,
  syncImgField,
  syncSwapField,
  syncUpscaleField,
  bindRefAutocomplete,
  bindDropZones,
  setShotsMode,
  schedulePreview,
} from './workspaces/_transitional.js';

export async function bootStudioApp() {
  if (globalThis._studioBootStarted) return;
  globalThis._studioBootStarted = true;
  syncThemeControls();
  try {
    window.matchMedia?.('(prefers-color-scheme: dark)').addEventListener('change', () => {
      if (getThemePref() === 'auto') syncThemeControls('auto');
    });
  } catch {}
  const i18nReady = (typeof window !== 'undefined' && window.I18n)
    ? window.I18n.ready
    : (typeof I18n !== 'undefined' ? I18n.ready : null);
  if (i18nReady) await i18nReady;
  initActionDelegation();
  initModalHost();
  initHwDock();
  initLayoutStickyObserver();
  bindTermScrollListener();
  syncVidField('aspect', '16:9');
  syncImgField('aspect', '9:16');
  syncSwapField('aspect', 'auto');
  syncUpscaleField('upscaler', state.upscale.upscaler);
  ['bVidPrompt', 'pVidPrompt', 'bSwapEditPrompt', 'pSwapCustomPrompt', 'bImgPrompt', 'pImgPrompt', 'promptExpandTextarea'].forEach(id => {
    bindRefAutocomplete(document.getElementById(id));
  });
  bindDropZones();
  setShotsMode('frames', { silent: true });
  await Promise.all([loadStatus(), loadRecipes(), loadPromptBank(), loadGallery()]);
  restoreWorkspacePrefs();
  store._workspacePrefsReady = true;
  schedulePreview(true);
  syncLayoutStickyOffsets();
  startHwWatch();
  if (store.appStatus?.config?.auto_check_update !== false) {
    checkStudioUpdate(false, { silent: true });
  }
}

registerActions({ bootStudioApp });

if (typeof window !== 'undefined') {
  window.addEventListener?.('beforeunload', () => { saveWorkspacePrefs(true); });
}
if (typeof document !== 'undefined') {
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', bootStudioApp);
  } else if (document.readyState === 'interactive' || document.readyState === 'complete') {
    bootStudioApp();
  }
}
