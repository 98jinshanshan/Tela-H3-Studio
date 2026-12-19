/* model-status UI: 「刷新模型状态」 button inside the model manager toolbar.
 *
 * D5 (基线归零): the button used to live in the protected studio/static/index.html
 * as a local customization (inside the .lbl row above #mgrPkgGrid). It moves
 * here so the official baseline stays pristine (TDK-1 §7 step 2/3). The button
 * only calls the official global loadStatus(), so behaviour is identical to the
 * legacy inline button.
 */
const BTN_ID = 'dock-model-refresh';

function ensureButton() {
  const grid = document.getElementById('mgrPkgGrid');
  if (!grid || !grid.parentElement) return false;
  // Official markup: .lbl row (span + 全选全部功能) sits above .pkg-grid.
  // The legacy custom button lived inside that .lbl row — same placement here.
  const lbl = grid.parentElement.querySelector('.lbl') || grid.parentElement;
  let btn = document.getElementById(BTN_ID);
  if (btn && btn.parentElement !== lbl) lbl.appendChild(btn); // re-attach
  if (!btn) {
    btn = document.createElement('button');
    btn.type = 'button';
    btn.id = BTN_ID;
    btn.className = 'btn btn-sm';
    btn.textContent = '刷新模型状态';
    btn.title = '重新拉取模型安装/下载状态';
    btn.addEventListener('click', async () => {
      btn.disabled = true;
      try {
        await globalThis.loadStatus?.();
        if (document.getElementById('modelsModal')
            && document.getElementById('modelsModal').classList.contains('open')) {
          globalThis.renderModelManager?.();
        }
      } finally {
        btn.disabled = false;
      }
    });
    lbl.appendChild(btn);
  }
  return true;
}

export async function register({ host, page, pluginId }) {
  if (page !== 'tela') return; // button belongs to the Tela model modal only
  let tries = 0;
  const tick = () => ensureButton();
  if (tick()) return;
  // #mgrPkgGrid lives in index.html but may appear late on slow loads; poll
  // briefly, then keep a light interval because renderModelManager() rebuilds
  // sibling rows (the button itself is never inside the rebuilt subtree).
  const timer = setInterval(() => {
    tries += 1;
    if (tick() || tries > 60) clearInterval(timer);
  }, 500);
  setInterval(() => {
    if (!document.getElementById(BTN_ID)) tick();
  }, 4000);
  host.on('plugins.changed', tick);
}
