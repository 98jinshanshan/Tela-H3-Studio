/* design/v3/app.js — 8 屏高保真可点击原型（无构建、无依赖、demo 数据内联）
 * 仅演示信息架构与交互，不含业务实现；真实状态词应来自 runner compute()（D-02）。
 */
(function () {
  'use strict';

  const D = window.DEMO;

  const SYM = { idle: '○', queued: '◷', running: '◐', gated: '⏸', done: '●', fail: '✕', waived: '⊘', stale: '⟳', blocked: '⛔' };
  const LABEL = { idle: '未跑', queued: '排队', running: '在跑', gated: '待人闸', done: '已过', fail: '失败', waived: '豁免', stale: '陈旧', blocked: 'blocked' };
  const ORDER = ['idle', 'queued', 'running', 'gated', 'done', 'fail', 'waived', 'stale', 'blocked'];
  const SLOT_LABEL = { selected: '选定', passed: '过闸', producing: '在产', pending: '待产' };

  const SCREENS = [
    { n: 0, title: '总览', sub: '41 节点 DAG · 九态', group: '概览', tail: '41' },
    { n: 1, title: '拆解段', sub: '屏1 · 拆解', group: '阶段工作台', tail: '8' },
    { n: 2, title: '改编段', sub: '屏2 · 改编', group: '阶段工作台', tail: '5' },
    { n: 3, title: '配音段', sub: '屏3 · 配音', group: '阶段工作台', tail: '8' },
    { n: 4, title: '生成段', sub: '屏4 · 生成', group: '阶段工作台', tail: '11' },
    { n: 5, title: '铺轨段', sub: '屏5 · 铺轨', group: '阶段工作台', tail: '6' },
    { n: 6, title: '作品库', sub: '屏6 · 交付 + 账本', group: '交付', tail: '3' },
    { n: 7, title: '治理台', sub: '屏7 · 横切治理', group: '治理', tail: '横切' }
  ];

  const S = {
    screen: 0,
    project: 'demo',
    selected: null,
    filterState: null,
    theme: 'dark',
    tab7: 'audit',
    gateTab: 'image',
    stageTab2: 'profanity',
    ledger: { cat: 'all', lens: 'all', ep: 'all', since: '', limit: 8, offset: 0 },
    lineagePath: '05-assemble/s9_out.mp4'
  };

  /* ───────── 工具 ───────── */
  const $ = (sel, root) => (root || document).querySelector(sel);
  const $$ = (sel, root) => Array.from((root || document).querySelectorAll(sel));
  const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const nodes = () => D.nodesFor(S.project);
  const project = () => D.PROJECTS.find((p) => p.project_id === S.project) || D.PROJECTS[0];
  const nodeById = (id) => nodes().find((n) => n.id === id);

  function fmtBytes(b) {
    if (b == null) return '—';
    if (b < 1024) return b + ' B';
    if (b < 1024 * 1024) return (b / 1024).toFixed(1) + ' KB';
    return (b / 1024 / 1024).toFixed(1) + ' MB';
  }
  function fmtTime(iso) {
    if (!iso) return '—';
    return iso.slice(5, 16).replace('T', ' ');
  }
  function stateBadge(st, withLabel) {
    return `<span class="state-badge" data-state="${st}"><span class="sym">${SYM[st]}</span>${withLabel === false ? '' : LABEL[st]}</span>`;
  }
  function relTime(iso) {
    if (!iso) return '—';
    const t = Date.parse(iso);
    const diff = (Date.now() - t) / 1000;
    if (diff < 3600) return Math.max(1, Math.round(diff / 60)) + ' 分钟前';
    if (diff < 86400) return Math.round(diff / 3600) + ' 小时前';
    return Math.round(diff / 86400) + ' 天前';
  }

  /* ───────── 路由 ───────── */
  function parseHash() {
    const raw = location.hash.replace(/^#\/?/, '');
    const [seg, query] = raw.split('?');
    const m = /^screen([0-7])$/.exec(seg || '');
    if (m) S.screen = Number(m[1]);
    if (query) {
      const q = new URLSearchParams(query);
      const p = q.get('project');
      if (p && D.PROJECTS.some((x) => x.project_id === p)) S.project = p;
    }
  }
  function route(n, push) {
    if (n === S.screen && !push) return;
    S.screen = n;
    S.selected = null;
    if (push !== false) location.hash = `#/screen${n}?project=${S.project}`;
    renderAll();
  }

  /* ───────── 外壳 ───────── */
  function renderNav() {
    const list = $('#nav-list');
    let html = '';
    let lastGroup = '';
    SCREENS.forEach((s) => {
      if (s.group !== lastGroup) {
        html += `<div class="nav-group">${esc(s.group)}</div>`;
        lastGroup = s.group;
      }
      html += `<button class="nav-item ${s.n === S.screen ? 'active' : ''}" data-screen="${s.n}" type="button">
        <span class="idx">S${s.n}</span><span>${esc(s.title)}</span><span class="tail">${esc(s.tail)}</span>
      </button>`;
    });
    list.innerHTML = html;
    $$('.nav-item', list).forEach((b) => b.addEventListener('click', () => route(Number(b.dataset.screen))));
  }

  function renderProjectSelect() {
    const sel = $('#project-select');
    sel.innerHTML = D.PROJECTS.map((p) => `<option value="${p.project_id}" ${p.project_id === S.project ? 'selected' : ''}>${esc(p.title)}</option>`).join('');
    sel.onchange = () => {
      S.project = sel.value;
      S.selected = null;
      S.ledger.offset = 0;
      location.hash = `#/screen${S.screen}?project=${S.project}`;
      renderAll();
      toast(`已切换到「${project().title}」· 8 屏数据整体重载`);
    };
  }

  function renderHealth() {
    const P = D.PROVIDERS;
    const items = [
      { key: 'console', ok: P.console.ok, label: '控制台', val: 'ok' },
      { key: 'tela_app', ok: P.tela_app.reachable, label: 'Tela :17860', val: P.tela_app.reachable ? P.tela_app.version : '离线' },
      { key: 'tela_mcp', ok: P.tela_mcp.reachable, label: 'MCP :17890', val: P.tela_mcp.reachable ? 'ok' : '<span class="degrade">DEGRADE_PASS</span>' },
      { key: 'ffmpeg', ok: P.ffmpeg.ok, label: 'ffmpeg', val: P.ffmpeg.ok ? 'exit 0' : '缺失' }
    ];
    $('#health').innerHTML = items.map((i) =>
      `<span class="health-chip" data-ok="${i.ok}" title="${esc(i.label)}"><span class="health-dot"></span>${esc(i.label)} · ${i.val}</span>`
    ).join('');
  }

  function renderCrumbs() {
    const sc = SCREENS[S.screen];
    $('#crumbs').innerHTML = `<span class="crumb-stage">屏${sc.n} · ${esc(sc.title)}</span>
      <span class="crumb-sub">${esc(sc.sub)} · ${esc(project().title)}（${esc(project().episode)}）</span>`;
  }

  function renderAll() {
    renderNav();
    renderProjectSelect();
    renderHealth();
    renderCrumbs();
    renderView();
    renderInspector();
  }

  /* ───────── 视图分发 ───────── */
  function renderView() {
    const v = $('#view');
    v.scrollTop = 0;
    if (S.screen === 0) v.innerHTML = viewOverview();
    else if (S.screen >= 1 && S.screen <= 5) v.innerHTML = viewStage(S.screen);
    else if (S.screen === 6) v.innerHTML = viewLibrary();
    else v.innerHTML = viewGovernance();
    bindView();
  }

  function bindView() {
    $$('[data-node]').forEach((elm) => {
      if (elm.dataset.node && !elm.dataset.bound) {
        elm.dataset.bound = '1';
        elm.addEventListener('click', (e) => {
          e.stopPropagation();
          selectNode(elm.dataset.node);
        });
      }
    });
    $$('[data-screen-link]').forEach((b) => b.addEventListener('click', () => route(Number(b.dataset.screenLink))));
    $$('[data-action]').forEach((b) => {
      if (!b.dataset.bound) {
        b.dataset.bound = '1';
        b.addEventListener('click', () => handleAction(b));
      }
    });
    $$('[data-artifact]').forEach((a) => {
      if (!a.dataset.bound) {
        a.dataset.bound = '1';
        a.addEventListener('click', () => openArtifact(a.dataset.artifact, a.dataset.kind));
      }
    });
    $$('[data-legend-state]').forEach((c) => {
      c.addEventListener('click', () => {
        const st = c.dataset.legendState;
        S.filterState = S.filterState === st ? null : st;
        renderView();
      });
    });
    $$('[data-tab7]').forEach((t) => t.addEventListener('click', () => { S.tab7 = t.dataset.tab7; renderView(); }));
    $$('[data-gatetab]').forEach((t) => t.addEventListener('click', () => { S.gateTab = t.dataset.gatetab; renderView(); }));
    $$('[data-stage-tab]').forEach((t) => t.addEventListener('click', () => { S.stageTab2 = t.dataset.stageTab; renderView(); }));
    const ledgerCat = $('#filter-cat');
    if (ledgerCat) ledgerCat.addEventListener('change', () => { S.ledger.cat = ledgerCat.value; S.ledger.offset = 0; renderView(); });
    const ledgerLens = $('#filter-lens');
    if (ledgerLens) ledgerLens.addEventListener('change', () => { S.ledger.lens = ledgerLens.value; S.ledger.offset = 0; renderView(); });
    const ledgerEp = $('#filter-ep');
    if (ledgerEp) ledgerEp.addEventListener('change', () => { S.ledger.ep = ledgerEp.value; S.ledger.offset = 0; renderView(); });
    const ledgerSince = $('#filter-since');
    if (ledgerSince) ledgerSince.addEventListener('change', () => { S.ledger.since = ledgerSince.value; S.ledger.offset = 0; renderView(); });
    const prev = $('#ledger-prev');
    if (prev) prev.addEventListener('click', () => { S.ledger.offset = Math.max(0, S.ledger.offset - S.ledger.limit); renderView(); });
    const next = $('#ledger-next');
    if (next) next.addEventListener('click', () => { S.ledger.offset += S.ledger.limit; renderView(); });
    $$('[data-lineage]').forEach((b) => b.addEventListener('click', () => { S.lineagePath = b.dataset.lineage; route(6); }));
  }

  /* ───────── 屏0 总览 ───────── */
  function viewOverview() {
    const ns = nodes();
    const by = (st) => ns.filter((n) => n.state === st).length;
    const actPct = (a) => ((a.t0 / project().duration_s) * 100).toFixed(2);

    return `<div class="view-inner">
      ${D.PROVIDERS.tela_mcp.reachable ? '' : `<div class="notice" data-req="R-UI-02"><strong>降级提示（DEGRADE_PASS）</strong>
        <span>Tela MCP :17890 不可达。这是设计特性：HTTP 仍为 200，节点状态词保持 compute() 原值，其余面板照常可用。</span></div>`}

      <div class="kpi-grid" data-req="R-UI-03">
        <div class="stat-card"><span class="stat-value">41</span><span class="stat-label">节点总数 · 8 / 24 / 9</span></div>
        <div class="stat-card" data-tone="ok"><span class="stat-value">${by('done')}</span><span class="stat-label">● 已过</span></div>
        <div class="stat-card" data-tone="warn"><span class="stat-value">${by('gated')}</span><span class="stat-label">⏸ 待人闸</span></div>
        <div class="stat-card"><span class="stat-value">${by('running') + by('queued')}</span><span class="stat-label">◐ 在跑 / ◷ 排队</span></div>
        <div class="stat-card" data-tone="err"><span class="stat-value">${by('stale') + by('fail')}</span><span class="stat-label">⟳ 陈旧 / ✕ 失败</span></div>
        <div class="stat-card"><span class="stat-value">${by('blocked') + by('waived')}</span><span class="stat-label">⛔ blocked / ⊘ 豁免</span></div>
      </div>

      <section class="panel" data-req="R-UI-03">
        <header class="panel-head">
          <div><h3>41 节点 DAG</h3><p class="sub">三列分组 8 拆解 / 24 重做 / 9 组装 · 点节点查看详情与依赖影响</p></div>
          <div class="panel-tools legend" id="legend">${legendHTML(ns)}</div>
        </header>
        <div class="panel-body">
          <div class="act-bar" title="七幕时间条">
            ${D.ACTS.map((a) => `<div class="act-seg" data-hot="${a.t0 <= 30 ? 1 : 0}" style="flex:${a.dur};" title="${a.name} ${a.t0}s–${(a.t0 + a.dur).toFixed(1)}s">${esc(a.act_id)} ${esc(a.name)}</div>`).join('')}
          </div>
          <div class="dag-wrap" style="margin-top:14px;">
            <div class="dag">
              ${dagCol('拆解', 'decompose', ns)}
              ${dagCol('重做', 'redo', ns)}
              ${dagCol('组装', 'assemble', ns)}
            </div>
          </div>
        </div>
      </section>

      <div class="grid-2">
        <section class="panel" data-req="R-UI-05">
          <header class="panel-head"><div><h3>数据真源四表</h3><p class="sub">控制台零写入 · mtime 只读</p></div><span class="chip" data-tone="ok">read_only</span></header>
          <div class="panel-body tight"><table class="tbl">
            <thead><tr><th>真源</th><th>产物</th><th class="num">字节</th><th>mtime</th><th>状态</th></tr></thead>
            <tbody>${truthRows(ns)}</tbody>
          </table></div>
        </section>
        <section class="panel" data-req="R-LEDGER-01">
          <header class="panel-head"><div><h3>账本最近事件</h3><p class="sub">event_id 五段制 · 全库唯一</p></div><button class="btn btn-ghost btn-sm" data-screen-link="6">查看作品库 →</button></header>
          <div class="panel-body tight"><table class="tbl">
            <thead><tr><th>event_id</th><th>cat</th><th>lens</th><th>t</th><th>at</th></tr></thead>
            <tbody>${D.LEDGER.slice(-6).reverse().map((e) => `<tr>
              <td class="mono">${esc(e.event_id)}</td><td>${esc(e.cat)}</td><td class="mono">${esc(e.lens_id)}</td>
              <td class="num">${e.t == null ? '—' : e.t.toFixed(1)}s</td><td class="mono">${fmtTime(e.at)}</td></tr>`).join('')}</tbody>
          </table></div>
        </section>
      </div>
    </div>`;
  }

  function legendHTML(ns) {
    return ORDER.map((st) => {
      const count = ns.filter((n) => n.state === st).length;
      return `<button class="legend-chip" data-legend-state="${st}" aria-pressed="${S.filterState === st}" title="筛选 ${LABEL[st]}">
        <span class="sym" style="color:var(--state-${st})">${SYM[st]}</span>${LABEL[st]}<span class="num">${count}</span></button>`;
    }).join('');
  }

  function dagCol(label, group, ns) {
    const items = ns.filter((n) => n.group === group);
    return `<div class="dag-col">
      <div class="dag-col-head"><strong>${label}</strong><span>${items.length} 节点</span></div>
      ${items.map((n) => `<button class="dag-node ${S.selected === n.id ? 'selected' : ''} ${S.filterState && S.filterState !== n.state ? 'dim' : ''}"
        data-node="${n.id}" data-state="${n.state}" type="button">
        <span class="n-title">${esc(n.title)}</span>
        <span class="n-state">${stateBadge(n.state, false)}</span>
        <span class="n-id">${esc(n.id)}${n.kind === 'agent' ? ' · agent' : ''}${n.progress != null ? ' · ' + n.progress + '%' : ''}</span>
      </button>`).join('')}
    </div>`;
  }

  function truthRows(ns) {
    const rows = [
      { name: 'V01_cuts', path: 'timeline/V01_cuts.json', st: 'done' },
      { name: 'B4_events', path: 'timeline/B4_events.json', st: 'done' },
      { name: 'A01–A04', path: 'timeline/A01_narration.json', st: 'done' },
      { name: 'state + ledger', path: 'state.json · ledger.json', st: 'done' }
    ];
    return rows.map((r) => {
      const n = ns.find((x) => x.deliverables.some((d) => d.path === r.path)) || ns.find((x) => x.group === 'decompose' && x.state === 'done');
      const d = n && n.deliverables[0];
      return `<tr><td><span class="mono">${esc(r.name)}</span></td><td class="mono muted">${esc(r.path)}</td>
        <td class="num">${fmtBytes(d ? d.bytes : null)}</td><td class="mono">${fmtTime(d ? d.mtime : null)}</td>
        <td>${stateBadge(r.st, false)}</td></tr>`;
    }).join('');
  }

  /* ───────── 屏1–5 阶段工作台 ───────── */
  function viewStage(screen) {
    const ns = nodes().filter((n) => n.screen === screen);
    const done = ns.filter((n) => n.state === 'done').length;
    const stageName = { 1: '拆解段', 2: '改编段', 3: '配音段', 4: '生成段', 5: '铺轨段' }[screen];
    const req = { 1: 'R-UI-05 R-UI-09', 2: 'R-UI-09', 3: 'R-UI-05', 4: 'R-UI-11 R-TELA-02', 5: 'R-UI-10 R-UI-05' }[screen];

    return `<div class="view-inner">
      <div class="stage-head" data-req="${req}">
        <div class="stage-title">
          <h2>屏${screen} · ${stageName}</h2>
          <span class="sub">${ns.length} 节点 · 状态词来自 compute()，本页不判定</span>
        </div>
        <div class="progress-line">
          <span>${done}/${ns.length} 已过</span>
          <div class="progress-bar"><i style="width:${(done / ns.length * 100).toFixed(0)}%"></i></div>
          <span class="mono muted">${project().episode} · ${project().duration_s}s</span>
        </div>
      </div>

      <div class="node-strip">${ns.map((n) => `<button class="node-chip ${S.selected === n.id ? 'selected' : ''}" data-node="${n.id}" data-state="${n.state}" type="button">
        <span class="c-title">${esc(n.title)}</span>
        <span class="c-id">${esc(n.id)} · ${SYM[n.state]} ${LABEL[n.state]}</span>
      </button>`).join('')}</div>

      ${stageBody(screen, ns)}
    </div>`;
  }

  function stageBody(screen, ns) {
    if (screen === 1) return stageDecompose();
    if (screen === 2) return stageRewrite();
    if (screen === 3) return stageDub();
    if (screen === 4) return stageGen();
    return stageAssemble();
  }

  function stageDecompose() {
    const shots = D.CUTS.map((c, i) => `<tr><td class="mono">L${String(i + 1).padStart(3, '0')}</td><td>${esc(c.shot)}</td>
      <td class="num">${c.src_in.toFixed(1)}–${c.src_out.toFixed(1)}s</td><td class="num">${(c.src_out - c.src_in).toFixed(1)}s</td>
      <td>${stateBadge(i < 11 ? 'done' : 'gated', false)}</td></tr>`).join('');
    const rms = [0.2, 0.45, 0.3, 0.7, 0.55, 0.9, 0.4, 0.75, 0.35, 0.6, 0.85, 0.5, 0.65, 0.3, 0.8, 0.45];
    const pts = rms.map((v, i) => `${(i / (rms.length - 1)) * 100},${(1 - v) * 40}`).join(' ');
    return `
      <div class="grid-2">
        <section class="panel" data-req="R-UI-05">
          <header class="panel-head"><div><h3>镜表 · 12 镜 / 154 切点</h3><p class="sub">01-decompose/shots.json</p></div><span class="chip">s0_video · 已过</span></header>
          <div class="panel-body tight"><div class="tbl-scroll"><table class="tbl">
            <thead><tr><th>镜号</th><th>画面</th><th class="num">源区间</th><th class="num">时长</th><th>闸</th></tr></thead>
            <tbody>${shots}</tbody></table></div></div>
        </section>
        <div class="stack">
          <section class="panel" data-req="R-UI-09">
            <header class="panel-head"><div><h3>台词转写</h3><p class="sub">whisper-large · 12 段</p></div><span class="chip">s0_text</span></header>
            <div class="panel-body"><table class="tbl">
              <thead><tr><th class="num">t</th><th>镜</th><th>角色</th><th>台词</th></tr></thead>
              <tbody>${D.TRANSCRIPT.map((l) => `<tr><td class="num">${l.t.toFixed(1)}s</td><td class="mono">${l.lens}</td><td>${esc(l.who)}</td><td>${esc(l.text)}</td></tr>`).join('')}</tbody>
            </table></div>
          </section>
          <section class="panel">
            <header class="panel-head"><div><h3>能量曲线</h3><p class="sub">10Hz · 用于卡点与音效铺床</p></div></header>
            <div class="panel-body">
              <svg viewBox="0 0 100 40" preserveAspectRatio="none" style="width:100%;height:72px;">
                <polyline points="${pts}" fill="none" stroke="var(--state-running)" stroke-width="1.6"></polyline>
              </svg>
              <div class="flex small muted" style="justify-content:space-between"><span>0s</span><span>36s</span><span>72s</span></div>
            </div>
          </section>
        </div>
      </div>

      <div class="grid-2">
        ${agentCard('roots', '母题 / 根决策', '三条母题候选：① 迟到的真相 ② 被安排的相遇 ③ 雨夜的见证者。', 'R-UI-04')}
        ${agentCard('s0_review', '拆解复核', '镜表与转写对齐 12/12；L007 存在 0.4s 音画偏移，建议保留。', 'R-UI-04')}
      </div>

      <section class="panel">
        <header class="panel-head"><div><h3>输入契约校验</h3><p class="sub">_logs/contract_snapshot.json</p></div><span class="chip" data-tone="ok">0 漂移</span></header>
        <div class="panel-body">
          <div class="check-row"><span class="mark ok">✓</span>x86 源片编码 H.264 / AAC · 24fps</div>
          <div class="check-row"><span class="mark ok">✓</span>参数表哈希 sha1:9f3c1a7e 与 tela 0.5.19 一致</div>
          <div class="check-row"><span class="mark ok">✓</span>41 节点 deliverables 声明齐全（41/41）</div>
          <div class="check-row"><span class="mark warn">!</span>L007 音画偏移 0.4s 已登记（不阻塞）</div>
        </div>
      </section>`;
  }

  function agentCard(id, title, note, req) {
    const n = nodeById(id) || { state: 'idle', kind: 'agent' };
    return `<section class="panel" data-req="${req}">
      <header class="panel-head"><div><h3>${esc(title)}</h3><p class="sub">agent 节点 · 只发起任务，不代跑（do_run()=0）</p></div>${stateBadge(n.state)}</header>
      <div class="panel-body">
        <p class="small" style="color:var(--color-text-dim)">${esc(note)}</p>
        <div class="flex" style="margin-top:10px;">
          <button class="btn btn-primary" data-action="agent-task" data-node="${id}" type="button">发起 agent 任务</button>
          <button class="btn" data-action="review-artifact" data-path="01-decompose/roots.md" data-kind="text" type="button">查看产物</button>
          <span class="small muted">需人确认 · 回执落 runner_receipts.json</span>
        </div>
      </div>
    </section>`;
  }

  function stageRewrite() {
    const chars = D.SCRIPT.join('\n').length;
    const prof = [
      { word: '血', count: 1, where: 'L009', state: 'waived' },
      { word: '死', count: 0, where: '—', state: 'done' },
      { word: '滚', count: 0, where: '—', state: 'done' }
    ];
    const deai = [
      { before: '雨点砸在车窗上，仿佛有人敲玻璃。', after: '雨点砸在车窗上，像有人用指节敲玻璃。', kind: '比喻具体化' },
      { before: '他的心情十分复杂。', after: '他把手机翻过来，屏幕朝下扣在腿上。', kind: '动作替代心理' },
      { before: '时间仿佛静止了。', after: '十七号。十九号。二十一号的门是虚掩的。', kind: '删除套话' }
    ];
    return `
      <div class="grid-1-2">
        <section class="panel" data-req="R-UI-09">
          <header class="panel-head"><div><h3>六拍结构表</h3><p class="sub">B1_六拍结构表.json · 7 幕压缩为 6 拍</p></div></header>
          <div class="panel-body tight"><table class="tbl">
            <thead><tr><th>拍</th><th>功能</th><th>区间</th><th>张力</th></tr></thead>
            <tbody>${D.BEATS.map((b) => `<tr><td class="mono">${b.beat}</td><td>${esc(b.name)}<div class="small muted">${esc(b.goal)}</div></td>
              <td class="mono">${esc(b.range)}</td><td><div class="progress-bar" style="width:64px"><i style="width:${b.tension * 10}%;background:var(--state-running)"></i></div></td></tr>`).join('')}</tbody>
          </table></div>
        </section>
        <section class="panel" data-req="R-UI-09">
          <header class="panel-head">
            <div><h3>分集稿 · 逐字人审</h3><p class="sub">B2_分集稿.md · ${chars.toLocaleString('zh-CN')} 字符 · 不截断 / 不折叠 / 不摘要</p></div>
            <button class="btn btn-sm" data-action="approve-text" type="button">逐字审完 · 通过</button>
          </header>
          <div class="panel-body"><div class="script-text">${D.SCRIPT.map((l) => l.startsWith('#') ? `<h2>${esc(l.replace(/^#+\s*/, ''))}</h2>` : esc(l)).join('\n')}</div></div>
        </section>
      </div>

      <section class="panel">
        <header class="panel-head">
          <div class="tabs" style="border:0">
            <button class="tab ${S.stageTab2 === 'profanity' ? 'active' : ''}" data-stage-tab="profanity" type="button">违禁词检查<span class="count">1 豁免</span></button>
            <button class="tab ${S.stageTab2 === 'deai' ? 'active' : ''}" data-stage-tab="deai" type="button">去 AI 味<span class="count">14 处</span></button>
          </div>
          <span class="sub">b2_profanity · b2_deai</span>
        </header>
        <div class="panel-body tight">
          ${S.stageTab2 === 'profanity'
            ? `<table class="tbl"><thead><tr><th>词</th><th class="num">命中</th><th>位置</th><th>处置</th><th></th></tr></thead><tbody>
                ${prof.map((p) => `<tr><td>${esc(p.word)}</td><td class="num">${p.count}</td><td class="mono">${esc(p.where)}</td>
                  <td>${stateBadge(p.state)}</td><td class="num">${p.count ? '<button class="btn btn-sm" data-action="waive" data-node="b2_profanity" data-risk="L1" type="button">撤销豁免</button>' : '—'}</td></tr>`).join('')}
              </tbody></table>`
            : `<table class="tbl"><thead><tr><th>改前</th><th>改后</th><th>手法</th></tr></thead><tbody>
                ${deai.map((d) => `<tr><td class="muted">${esc(d.before)}</td><td>${esc(d.after)}</td><td><span class="chip">${esc(d.kind)}</span></td></tr>`).join('')}
              </tbody></table>`}
        </div>
      </section>`;
  }

  function stageDub() {
    const segs = [
      { id: 'S01', role: '旁白', t0: 0.8, need: 4.6, real: 4.5, ok: true },
      { id: 'S02', role: '沈砚', t0: 5.6, need: 5.2, real: 5.0, ok: true },
      { id: 'S05', role: '沈砚', t0: 28.6, need: 6.1, real: 6.5, ok: false },
      { id: 'S06', role: '林晚', t0: 36.4, need: 5.4, real: 5.2, ok: true }
    ];
    return `
      <div class="grid-3">
        <section class="panel">
          <header class="panel-head"><div><h3>语速校准</h3><p class="sub">state.S7_CALIB</p></div><span class="chip" data-tone="ok">4.6 字/秒</span></header>
          <div class="panel-body">
            <div class="kv"><dt>基准语速</dt><dd class="mono">4.6 cps</dd><dt>容差</dt><dd class="mono">±6%</dd><dt>采样</dt><dd>24 段合成样本</dd></div>
            <div class="hr"></div>
            <div class="flex small muted"><span>慢</span><div class="progress-bar" style="flex:1"><i style="width:58%"></i></div><span>快</span></div>
            <p class="small muted" style="margin-top:8px">校准值由 s7_measure 统计，UI 只读展示，不允许手改（改则下游全量 stale）。</p>
          </div>
        </section>
        <section class="panel">
          <header class="panel-head"><div><h3>音色选型</h3><p class="sub">03-dub/voices</p></div></header>
          <div class="panel-body tight"><table class="tbl">
            <thead><tr><th>角色</th><th>音色</th><th class="num">cps</th><th class="num">段</th></tr></thead>
            <tbody>${D.VOICES.map((v) => `<tr><td>${esc(v.role)}</td><td class="mono small">${esc(v.voice)}</td><td class="num">${v.cps}</td><td class="num">${v.segs}</td></tr>`).join('')}</tbody>
          </table></div>
        </section>
        <section class="panel">
          <header class="panel-head"><div><h3>时长闸</h3><p class="sub">s7_measure2 · 复测</p></div><span class="chip" data-tone="warn">1 段超限</span></header>
          <div class="panel-body">
            ${segs.map((s) => `<div class="check-row">
              <span class="mark ${s.ok ? 'ok' : 'warn'}">${s.ok ? '✓' : '!'}</span>
              <span class="mono small">${s.id}</span><span>${esc(s.role)}</span>
              <span class="ml-auto mono small ${s.ok ? 'muted' : 'warn-text'}">${s.need.toFixed(1)}s → ${s.real.toFixed(1)}s</span>
            </div>`).join('')}
            <div class="hr"></div>
            <p class="small muted">S05 超限 0.4s，可走 atempo 1.08 或改稿；决策权在人（R-UI-12 L2）。</p>
          </div>
        </section>
      </div>

      <div class="grid-2">
        <section class="panel">
          <header class="panel-head"><div><h3>配音计划</h3><p class="sub">03-dub/_s7_plan.json · 24 段 / 1 旁白</p></div></header>
          <div class="panel-body tight"><div class="tbl-scroll"><table class="tbl">
            <thead><tr><th>段</th><th>角色</th><th class="num">入点</th><th class="num">需求</th><th class="num">实测</th><th>结果</th></tr></thead>
            <tbody>${segs.concat(segs).map((s, i) => `<tr><td class="mono">${s.id}${i >= 4 ? 'b' : ''}</td><td>${esc(s.role)}</td>
              <td class="num">${s.t0.toFixed(1)}s</td><td class="num">${s.need.toFixed(1)}s</td><td class="num">${s.real.toFixed(1)}s</td>
              <td>${stateBadge(s.ok ? 'done' : 'stale', false)}</td></tr>`).join('')}</tbody></table></div></div>
        </section>
        <section class="panel">
          <header class="panel-head"><div><h3>A01 旁白事件</h3><p class="sub">timeline/A01_narration.json</p></div><span class="chip">1 条</span></header>
          <div class="panel-body">
            <div class="art-row" data-artifact="timeline/A01_narration.json" data-kind="json">
              <span class="a-path">timeline/A01_narration.json</span><span class="a-meta">${fmtBytes(1840)} · ${fmtTime('2026-12-14T11:31:55Z')}</span>
            </div>
            <div class="hr"></div>
            <div class="check-row"><span class="mark ok">✓</span>旁白与 B4 事件时间对齐（偏差 0.1s）</div>
            <div class="check-row"><span class="mark ok">✓</span>无重叠、无负时长</div>
            <div class="check-row"><span class="mark ok">✓</span>响度 −16 LUFS ±0.5</div>
          </div>
        </section>
      </div>`;
  }

  function stageGen() {
    const cutRows = D.CUTS.map((c, i) => {
      const slot = i < 8 ? 'selected' : i < 10 ? 'passed' : i === 10 ? 'producing' : 'pending';
      return `<tr><td class="mono">${c.lens_id}</td><td>${esc(c.shot)}</td>
        <td class="num">${c.dst_in.toFixed(1)}–${c.dst_out.toFixed(1)}s</td>
        <td><span class="slot-badge" data-slot="${slot}">${SLOT_LABEL[slot]}</span></td>
        <td class="num"><button class="btn btn-sm btn-ghost" data-action="gate" data-node="g_select" type="button">闸</button></td></tr>`;
    }).join('');

    const cands = D.CANDIDATES[S.gateTab];
    const faceLabel = { composition: '构图', consistency: '一致性', sharpness: '清晰度', style: '风格' };

    return `
      <div class="grid-2">
        <section class="panel" data-req="R-UI-05">
          <header class="panel-head"><div><h3>选镜重排 · 剪段表</h3><p class="sub">timeline/V01_cuts.json · 落点基准</p></div><span class="chip">12 镜</span></header>
          <div class="panel-body tight"><div class="tbl-scroll"><table class="tbl">
            <thead><tr><th>镜</th><th>画面</th><th class="num">成片区间</th><th>镜槽四态</th><th></th></tr></thead>
            <tbody>${cutRows}</tbody></table></div></div>
        </section>
        <div class="stack">
          <section class="panel" data-req="R-TELA-04">
            <header class="panel-head"><div><h3>生成源 · provider</h3><p class="sub">M3 防腐层 · 离线不报错</p></div><span class="health-chip" data-ok="true"><span class="health-dot"></span>Tela 0.5.19</span></header>
            <div class="panel-body">
              <div class="kv">
                <dt>主应用</dt><dd class="mono">http://127.0.0.1:17860 · 3ms</dd>
                <dt>MCP</dt><dd><span class="state-badge" data-state="waived"><span class="sym">⊘</span>DEGRADE_PASS</span></dd>
                <dt>契约</dt><dd class="mono">sha1:9f3c1a7e · drift 0</dd>
                <dt>队列</dt><dd>in-flight 1 · pending 2（R-DISP-01）</dd>
              </div>
              <div class="flex" style="margin-top:10px;">
                <button class="btn btn-sm" data-action="pause" data-risk="L1" type="button">暂停队列</button>
                <button class="btn btn-sm btn-danger" data-action="cancel-task" data-risk="L1" type="button">取消在跑</button>
                <button class="btn btn-sm" data-action="contract" data-risk="L2" type="button">契约漂移检测</button>
              </div>
            </div>
          </section>
          <section class="panel">
            <header class="panel-head"><div><h3>生成进度</h3><p class="sub">heavy 节点 · 在飞 ≤ 1</p></div></header>
            <div class="panel-body" style="display:grid;gap:6px;">
              ${['g_frame', 'g_img', 'g_select', 'g_video', 'g_probe', 'g_framerate', 'g_upscale'].map((id) => {
                const n = nodeById(id);
                return `<div class="check-row"><span class="mono small" style="width:96px">${id}</span>${stateBadge(n.state)}
                  <span class="ml-auto mono small muted">${n.progress != null ? n.progress + '%' : (n.note || '')}</span></div>`;
              }).join('')}
            </div>
          </section>
        </div>
      </div>

      <section class="panel" data-req="R-UI-11">
        <header class="panel-head">
          <div><h3>双段闸人审 · 验收参照卡</h3><p class="sub">图段选首帧 / 视频段选成片 · 四人面 + 左列原片镜窗</p></div>
          <div class="tabs" style="border:0">
            <button class="tab ${S.gateTab === 'image' ? 'active' : ''}" data-gatetab="image" type="button">图段<span class="count">2</span></button>
            <button class="tab ${S.gateTab === 'video' ? 'active' : ''}" data-gatetab="video" type="button">视频段<span class="count">2</span></button>
          </div>
        </header>
        <div class="panel-body">
          <div class="gate-grid">
            ${cands.map((c) => `<div class="gate-card">
              <div class="shot-window"><span>原片镜窗</span><span class="lens">${c.lens} · src ${D.CUTS.find((x) => x.lens_id === c.lens).src_in.toFixed(1)}s</span></div>
              <div>
                <div class="flex" style="justify-content:space-between;">
                  <strong class="mono small">${esc(c.id)}</strong>
                  <span class="chip">${S.gateTab === 'image' ? '首帧' : '成片'}</span>
                </div>
                <div class="faces">${Object.keys(c.faces).map((k) => `<div class="face"><span>${faceLabel[k]}</span>
                  <span class="bar"><i style="width:${c.faces[k] * 20}%"></i></span><span class="v">${c.faces[k]}/5</span></div>`).join('')}</div>
                <p class="small muted">${esc(c.note)}</p>
                <div class="flex" style="margin-top:8px;">
                  <button class="btn btn-sm btn-primary" data-action="select-candidate" data-cand="${c.id}" data-risk="L1" type="button">采纳</button>
                  <button class="btn btn-sm btn-danger" data-action="reject-candidate" data-cand="${c.id}" data-risk="L2" type="button">驳回</button>
                  <button class="btn btn-sm btn-ghost" data-action="preview-candidate" data-cand="${c.id}" data-kind="${S.gateTab === 'image' ? 'image' : 'video'}" type="button">放大</button>
                </div>
              </div>
            </div>`).join('')}
          </div>
          <p class="small muted" style="margin-top:10px;">驳回理由必须记录并保留可追溯；驳回后该格不整体降透明（与「未生成」区分）。</p>
        </div>
      </section>`;
  }

  function stageAssemble() {
    const tracks = [
      { name: 'V01', color: 'var(--track-v01)', segs: D.CUTS.map((c) => [c.dst_in, c.dst_out]) },
      { name: 'A01', color: 'var(--track-narration)', segs: [[0.8, 5.3], [11.2, 16.8], [28.6, 34.7]] },
      { name: 'A02', color: 'var(--track-bgm)', segs: [[0, 18], [18, 30], [30, 42], [42, 64], [64, 72]] },
      { name: 'A03', color: 'var(--track-fx)', segs: [[10.8, 11.4], [33.0, 33.8], [63.9, 64.6]] },
      { name: 'A04', color: 'var(--track-beat)', segs: [[5.2, 5.4], [18.4, 18.6], [47.1, 47.4], [69.3, 69.6]] }
    ];
    const W = 900, H = 24 * tracks.length + 12, DUR = project().duration_s;
    const x = (t) => 96 + (t / DUR) * (W - 110);
    const bars = tracks.map((t, i) => `
      <text class="track-label" x="6" y="${i * 24 + 18}">${t.name}</text>
      ${t.segs.map((s) => `<rect x="${x(s[0]).toFixed(1)}" y="${i * 24 + 6}" width="${Math.max(2, x(s[1]) - x(s[0])).toFixed(1)}" height="13" rx="2" fill="${t.color}" opacity="0.9"><title>${t.name} ${s[0]}–${s[1]}s</title></rect>`).join('')}
    `).join('');
    const ticks = [0, 12, 24, 36, 48, 60, 72].map((t) => `<text class="track-label" x="${x(t).toFixed(1)}" y="${H + 2}">${t}s</text>`).join('');

    return `
      <section class="panel" data-req="R-UI-05">
        <header class="panel-head"><div><h3>铺轨计划 · 五轨</h3><p class="sub">05-assemble/plan.json · 真源 V01 落点解析</p></div><span class="chip">72.0s · 24fps</span></header>
        <div class="panel-body timeline-box">
          <svg class="timeline-svg" viewBox="0 0 ${W} ${H + 10}" width="100%" height="${H + 10}">${bars}${ticks}</svg>
        </div>
      </section>

      <div class="grid-2-1">
        <section class="panel" data-req="R-UI-10">
          <header class="panel-head"><div><h3>BGM 曲库 · 幕级候选</h3><p class="sub">每幕 top-3 + 无音乐基线 · 试听占位（不写 A02）</p></div><span class="chip" data-tone="warn">演示数据</span></header>
          <div class="panel-body" style="display:grid;gap:14px;max-height:640px;overflow:auto;">
            ${D.BGM_CANDIDATES.map((act) => {
              const a = D.ACTS.find((x) => x.act_id === act.act_id);
              return `<div class="bgm-act">
                <div class="bgm-act-head"><strong>${act.act_id} · ${esc(a.name)}</strong><span class="small muted mono">${a.t0.toFixed(0)}–${(a.t0 + a.dur).toFixed(0)}s</span></div>
                ${act.top.map((cand) => {
                  const tr = D.TRACKS.find((t) => t.track_id === cand.id);
                  return `<div class="bgm-track">
                    <span class="t-title">${esc(tr.title)}<span class="chip">${esc(tr.genre)}</span></span>
                    <span class="t-bpm">${tr.bpm} BPM</span>
                    <svg class="spark" viewBox="0 0 56 18">${sparkline(tr.energy)}</svg>
                    <span class="score"><i style="width:${(cand.score * 100).toFixed(0)}%"></i></span>
                    <button class="btn btn-sm" data-action="audition" data-track="${tr.track_id}" data-in="${tr.in_s}" type="button">试听</button>
                  </div>`;
                }).join('')}
                <div class="bgm-track baseline">
                  <span class="t-title">无音乐基线<span class="chip">对照</span></span>
                  <span class="t-bpm">—</span><span></span><span class="score"><i style="width:0%"></i></span>
                  <button class="btn btn-sm btn-ghost" data-action="audition" data-track="baseline" data-in="0" type="button">试听</button>
                </div>
              </div>`;
            }).join('')}
          </div>
        </section>

        <div class="stack">
          <section class="panel">
            <header class="panel-head"><div><h3>参数适配</h3><p class="sub">state_ADAPT.json</p></div>${stateBadge('blocked')}</header>
            <div class="panel-body">
              <div class="kv"><dt>分辨率</dt><dd class="mono">1.5MP 档</dd><dt>扩写</dt><dd>关闭</dd><dt>帧率</dt><dd class="mono">24 → 24</dd>
                <dt>上游</dt><dd class="err-text">g_upscale 陈旧</dd></div>
              <p class="small muted" style="margin-top:8px">blocked 时执行按钮禁用，必须先处理上游（点 up_bad 项可跳转）。</p>
            </div>
          </section>
          <section class="panel">
            <header class="panel-head"><div><h3>铺轨校验</h3><p class="sub">s9_verify · 6 项</p></div></header>
            <div class="panel-body">
              <div class="check-row"><span class="mark ok">✓</span>五轨时长一致 72.0s</div>
              <div class="check-row"><span class="mark ok">✓</span>无重叠冲突</div>
              <div class="check-row"><span class="mark ok">✓</span>A02 段化 in_s/out_s 齐备</div>
              <div class="check-row"><span class="mark warn">!</span>A03 两处峰值补偿待确认</div>
              <div class="check-row"><span class="mark ok">✓</span>卡片轨 4 条不越界</div>
              <div class="check-row"><span class="mark ok">✓</span>响度 −16 LUFS</div>
            </div>
          </section>
        </div>
      </div>

      <section class="panel">
        <header class="panel-head"><div><h3>A03 音效铺床</h3><p class="sub">timeline/A03_sfx.json · 事件驱动</p></div><span class="chip">3 事件</span></header>
        <div class="panel-body tight"><table class="tbl">
          <thead><tr><th>事件</th><th>素材</th><th class="num">入点</th><th class="num">时长</th><th>峰值补偿</th></tr></thead>
          <tbody>
            <tr><td class="mono">EP01.SFX.L006-01</td><td class="mono">sfx/thunder_01.wav</td><td class="num">33.0s</td><td class="num">1.8s</td><td>−3 dB</td></tr>
            <tr><td class="mono">EP01.SFX.L011-01</td><td class="mono">sfx/impact_02.wav</td><td class="num">63.9s</td><td class="num">0.7s</td><td>−1 dB</td></tr>
            <tr><td class="mono">EP01.SFX.L012-01</td><td class="mono">sfx/rain_tail.wav</td><td class="num">69.3s</td><td class="num">2.6s</td><td>0 dB</td></tr>
          </tbody></table></div>
      </section>`;
  }

  function sparkline(arr) {
    const pts = arr.map((v, i) => `${(i / (arr.length - 1)) * 54 + 1},${17 - v * 14}`).join(' ');
    return `<polyline points="${pts}"></polyline>`;
  }

  /* ───────── 屏6 作品库 ───────── */
  function viewLibrary() {
    const ns = nodes();
    const delivery = ns.filter((n) => n.screen === 6);
    const evs = filteredLedger();
    const total = evs.length;
    const page = evs.slice(S.ledger.offset, S.ledger.offset + S.ledger.limit);
    const lensOptions = ['all'].concat(D.CUTS.map((c) => c.lens_id).slice(0, 8));
    const cats = ['all', 'GEN', 'VID', 'SEL', 'AUD', 'SFX', 'BGM'];

    return `<div class="view-inner">
      <div class="stage-head">
        <div class="stage-title"><h2>屏6 · 作品库</h2><span class="sub">交付段 3 节点 + ledger 全量 + 版本血缘（同屏两区，C-01 自洽解）</span></div>
        <div class="flex">
          <button class="btn" data-action="open-project" type="button">打开已有项目</button>
          <button class="btn" data-action="export" data-risk="L3" type="button">导出交付包</button>
        </div>
      </div>

      <div class="kpi-grid" style="grid-template-columns:repeat(3,minmax(0,1fr))">
        ${delivery.map((n) => `<div class="stat-card">
          <span class="stat-value" style="font-size:var(--text-lg)">${esc(n.title)}</span>
          <span class="stat-label">${stateBadge(n.state)} · ${esc(n.id)}</span>
        </div>`).join('')}
      </div>

      <div class="grid-2-1">
        <section class="panel" data-req="R-LEDGER-02">
          <header class="panel-head">
            <div><h3>账本</h3><p class="sub">event_id 五段制 · 支持 cat / lens / ep / 时间窗四维筛选</p></div>
            <span class="chip mono">${total} 条</span>
          </header>
          <div class="panel-body" style="display:grid;gap:10px;">
            <div class="flex">
              <label class="field" style="min-width:110px;"><span>类别 cat</span>
                <select id="filter-cat">${cats.map((c) => `<option value="${c}" ${S.ledger.cat === c ? 'selected' : ''}>${c === 'all' ? '全部' : c}</option>`).join('')}</select>
              </label>
              <label class="field" style="min-width:96px;"><span>镜号 lens</span>
                <select id="filter-lens">${lensOptions.map((l) => `<option value="${l}" ${S.ledger.lens === l ? 'selected' : ''}>${l === 'all' ? '全部' : l}</option>`).join('')}</select>
              </label>
              <label class="field" style="min-width:90px;"><span>集号 ep</span>
                <select id="filter-ep"><option value="all">全部</option><option value="EP01" ${S.ledger.ep === 'EP01' ? 'selected' : ''}>EP01</option><option value="EP02" ${S.ledger.ep === 'EP02' ? 'selected' : ''}>EP02</option></select>
              </label>
              <label class="field" style="min-width:130px;"><span>时间窗 since</span>
                <input id="filter-since" type="date" value="${S.ledger.since}" /></label>
            </div>
            <div class="tbl-scroll">
              <table class="tbl">
                <thead><tr><th>event_id</th><th>cat</th><th>lens</th><th class="num">t</th><th>at</th><th>血缘</th></tr></thead>
                <tbody>${page.length ? page.map((e) => `<tr>
                  <td class="mono">${esc(e.event_id)}</td><td><span class="chip">${esc(e.cat)}</span></td><td class="mono">${esc(e.lens_id)}</td>
                  <td class="num">${e.t == null ? '—' : e.t.toFixed(1) + 's'}</td><td class="mono">${fmtTime(e.at)}</td>
                  <td>${e.supersedes ? `<button class="btn btn-sm btn-ghost" data-lineage="${esc(e.path)}" type="button">替代链</button>` : '<span class="muted small">—</span>'}</td>
                </tr>`).join('') : `<tr><td colspan="6"><div class="empty">当前筛选无事件</div></td></tr>`}</tbody>
              </table>
            </div>
            <div class="flex small muted">
              <span class="mono">${S.ledger.offset + 1}–${Math.min(S.ledger.offset + S.ledger.limit, total)} / ${total}</span>
              <div class="ml-auto flex">
                <button class="btn btn-sm" id="ledger-prev" type="button" ${S.ledger.offset === 0 ? 'disabled' : ''}>上一页</button>
                <button class="btn btn-sm" id="ledger-next" type="button" ${S.ledger.offset + S.ledger.limit >= total ? 'disabled' : ''}>下一页</button>
              </div>
            </div>
          </div>
        </section>

        <div class="stack">
          <section class="panel" data-req="R-UI-07">
            <header class="panel-head"><div><h3>版本血缘</h3><p class="sub">mtime 倒序 · sha1 比对</p></div><span class="chip" data-tone="ok">断点 0</span></header>
            <div class="panel-body" style="display:grid;gap:8px;">
              ${lineageTree()}
            </div>
          </section>
          <section class="panel">
            <header class="panel-head"><div><h3>交付产物</h3><p class="sub">s9_compile / s9_qc / audit</p></div></header>
            <div class="panel-body" style="display:grid;gap:6px;">
              ${delivery.map((n) => n.deliverables.map((d) => `<div class="art-row ${d.exists ? '' : 'missing'}" data-artifact="${esc(d.path)}" data-kind="${d.kind}">
                <span class="a-path">${esc(d.path)}</span><span class="a-meta">${fmtBytes(d.bytes)} · ${fmtTime(d.mtime)}</span>
              </div>`).join('')).join('')}
            </div>
          </section>
        </div>
      </div>
    </div>`;
  }

  function filteredLedger() {
    return D.LEDGER.filter((e) => {
      if (S.ledger.cat !== 'all' && e.cat !== S.ledger.cat) return false;
      if (S.ledger.lens !== 'all' && e.lens_id !== S.ledger.lens) return false;
      if (S.ledger.ep !== 'all' && !e.event_id.startsWith(S.ledger.ep)) return false;
      if (S.ledger.since && e.at.slice(0, 10) < S.ledger.since) return false;
      return true;
    });
  }

  function lineageTree() {
    const versions = [
      { mtime: '2026-12-14T12:40:12Z', sha1: '9c2f4a7d1b', bytes: 48234496, current: true, note: 'g_video L005 重出' },
      { mtime: '2026-12-14T11:26:11Z', sha1: '77ab0e93c2', bytes: 47185920, current: false, note: '首版' }
    ];
    const chain = [
      { node: 'b3', path: 'timeline/V01_cuts.json', exists: true },
      { node: 'g_img', path: '04-gen/gen/L005.png', exists: true },
      { node: 'g_video', path: '04-gen/vid/L005.mp4', exists: true },
      { node: 's9_compile', path: '05-assemble/s9_out.mp4', exists: false }
    ];
    return `<div class="small muted">当前产物 <code>${esc(S.lineagePath)}</code></div>
      ${chain.map((c, i) => `<div class="check-row" style="border-left:2px solid ${c.exists ? 'var(--color-line-strong)' : 'var(--color-err)'};padding-left:8px;">
        <span class="mark ${c.exists ? 'ok' : 'fail'}">${c.exists ? '✓' : '✕'}</span>
        <span class="mono small">${c.node}</span><span class="mono small muted">${esc(c.path)}</span>
        <span class="ml-auto small ${c.exists ? 'muted' : 'err-text'}">${c.exists ? '存在' : '未生成'}</span>
      </div>`).join('')}
      <div class="hr"></div>
      ${versions.map((v, i) => `<div class="check-row">
        <span class="mark ${v.current ? 'ok' : 'warn'}">${v.current ? '●' : '○'}</span>
        <span class="mono small">${v.sha1}</span>
        <span class="small muted">${fmtTime(v.mtime)} · ${fmtBytes(v.bytes)}</span>
        <span class="ml-auto small ${v.current ? 'ok-text' : 'muted'}">${v.current ? '当前' : v.note}</span>
      </div>`).join('')}
      <p class="small muted">版本对比：mtime 倒序，sha1 不同才视为新版本；删除一律进 <code>_trash/2026-12-14/</code>，30 天可恢复。</p>`;
  }

  /* ───────── 屏7 治理台 ───────── */
  function viewGovernance() {
    const tabs = [
      { id: 'audit', name: '审计流水', count: D.AUDIT.length },
      { id: 'matrix', name: '多集矩阵', count: D.PROJECTS.length },
      { id: 'provider', name: 'provider 健康', count: 4 },
      { id: 'ai', name: 'AI 接入', count: 3 },
      { id: 'suspended', name: '悬账', count: D.SUSPENDED.length }
    ];
    return `<div class="view-inner">
      <div class="stage-head">
        <div class="stage-title"><h2>屏7 · 治理台</h2><span class="sub">横切视图 · 审计 / 多集 / provider / AI 三通道 / 悬账集中裁决</span></div>
        <span class="chip" data-tone="ok">0 FAIL</span>
      </div>
      <section class="panel">
        <header class="panel-head" style="padding-bottom:0;">
          <div class="tabs">
            ${tabs.map((t) => `<button class="tab ${S.tab7 === t.id ? 'active' : ''}" data-tab7="${t.id}" type="button">${esc(t.name)}<span class="count">${t.count}</span></button>`).join('')}
          </div>
        </header>
        <div class="panel-body">${govBody()}</div>
      </section>
    </div>`;
  }

  function govBody() {
    if (S.tab7 === 'audit') {
      return `<div class="flex" style="margin-bottom:10px;">
          <span class="chip" data-tone="ok">FAIL 0</span><span class="chip" data-tone="warn">WARN 2</span><span class="chip">INFO 3</span>
          <button class="btn btn-sm ml-auto" data-action="run-audit" data-risk="L2" type="button">重跑审计门禁</button>
        </div>
        <table class="tbl"><thead><tr><th>级别</th><th>code</th><th>event_id</th><th>说明</th><th>at</th></tr></thead>
        <tbody>${D.AUDIT.map((a) => `<tr><td><span class="level-badge" data-level="${a.level}">${a.level}</span></td>
          <td class="mono small">${esc(a.code)}</td><td class="mono small">${esc(a.event_id)}</td><td>${esc(a.message)}</td><td class="mono small muted">${fmtTime(a.at)}</td></tr>`).join('')}</tbody></table>
        <p class="small muted" style="margin-top:10px;">audit 节点 0 FAIL 才可交付；豁免必须留痕并在账本可查（R-LEDGER-01）。</p>`;
    }
    if (S.tab7 === 'matrix') {
      return `<table class="tbl"><thead><tr><th>项目</th><th>集</th><th class="num">时长</th><th class="num">节点</th><th>拆解</th><th>重做</th><th>组装</th><th>状态</th></tr></thead>
        <tbody>${D.PROJECTS.map((p) => {
          const ns = D.nodesFor(p.project_id);
          const cnt = (g) => ns.filter((n) => n.group === g && n.state === 'done').length;
          const all = ns.filter((n) => n.state === 'done').length;
          return `<tr><td>${esc(p.title)}</td><td class="mono">${esc(p.episode)}</td><td class="num">${p.duration_s}s</td>
            <td class="num">41</td><td class="num">${cnt('decompose')}/8</td><td class="num">${cnt('redo')}/24</td><td class="num">${cnt('assemble')}/9</td>
            <td>${stateBadge(all === 41 ? 'done' : 'running', false)} ${all}/41</td></tr>`;
        }).join('')}</tbody></table>
        <div class="flex" style="margin-top:12px;"><button class="btn btn-sm" data-action="open-project" type="button">切换项目</button>
        <span class="small muted">多集共享同一 41 节点 DAG 定义，状态按项目独立计算。</span></div>`;
    }
    if (S.tab7 === 'provider') {
      const P = D.PROVIDERS;
      return `<div class="grid-2">
        <div class="stack">
          ${[['console', P.console], ['tela_app', P.tela_app], ['tela_mcp', P.tela_mcp], ['ffmpeg', P.ffmpeg]].map(([k, v]) => {
            const ok = v.ok != null ? v.ok : v.reachable;
            return `<div class="check-row"><span class="mark ${ok ? 'ok' : 'warn'}">${ok ? '✓' : '!'}</span>
              <strong>${esc(v.label)}</strong><span class="mono small muted">${esc(v.base_url || (v.first_line || ''))}</span>
              <span class="ml-auto">${ok ? '<span class="chip" data-tone="ok">ok</span>' : '<span class="chip" data-tone="warn">DEGRADE_PASS</span>'}</span></div>`;
          }).join('')}
          <div class="hr"></div>
          <div class="kv"><dt>参数表哈希</dt><dd class="mono">${esc(P.contract_snapshot.param_hash)}</dd>
            <dt>契约漂移</dt><dd>${P.contract_snapshot.drift} 条</dd><dt>引擎版本</dt><dd class="mono">${esc(P.contract_snapshot.version)}</dd></div>
          <div class="flex"><button class="btn btn-sm" data-action="contract" data-risk="L2" type="button">契约漂移检测</button>
            <button class="btn btn-sm btn-danger" data-action="tela-stop" data-risk="L3" type="button">停止 Tela 进程</button></div>
        </div>
        <div class="stack">
          <div class="notice"><strong>离线是设计特性</strong><span>MCP 不可达时返回 HTTP 200 + DEGRADE_PASS，页面不显示红色错误；alive 与 reachable 分开报告。</span></div>
          <div class="panel" style="border-style:dashed;"><div class="panel-body small muted">
            端口固定：Tela 主应用 <code>:17860</code> · MCP <code>:17890</code> · 本控制台 <code>:17920</code>（占用顺序挑号）。<code>:17891</code> 仅历史。
          </div></div>
        </div>
      </div>`;
    }
    if (S.tab7 === 'ai') {
      const channels = [
        { name: 'CLI', entry: 'runner.py run/status', caps: 41, receipts: 12 },
        { name: 'HTTP', entry: 'POST /api/run/{nid}', caps: 41, receipts: 12 },
        { name: 'MCP', entry: 'mcp_server.py', caps: 41, receipts: 12 }
      ];
      return `<div class="grid-2">
        <section>
          <div class="section-label">三通道同源（R-AI-01）</div>
          <table class="tbl" style="margin-top:6px;"><thead><tr><th>通道</th><th>入口</th><th class="num">能力</th><th class="num">回执</th><th>旁路</th></tr></thead>
          <tbody>${channels.map((c) => `<tr><td>${c.name}</td><td class="mono small">${esc(c.entry)}</td><td class="num">${c.caps}</td><td class="num">${c.receipts}</td><td><span class="chip" data-tone="ok">0</span></td></tr>`).join('')}</tbody></table>
          <p class="small muted" style="margin-top:8px;">三通道回执落同一 <code>runner_receipts.json</code>；旁路接口数 0。</p>
        </section>
        <section>
          <div class="section-label">分级人闸（R-AI-02）</div>
          <table class="tbl" style="margin-top:6px;"><thead><tr><th>节点类型</th><th>AI 可执行</th><th>需人确认</th><th>未确认执行数</th></tr></thead>
          <tbody>
            <tr><td>auto</td><td><span class="chip" data-tone="ok">是</span></td><td>否</td><td class="num">0</td></tr>
            <tr><td>agent（6 个）</td><td><span class="chip" data-tone="warn">仅派发</span></td><td>是</td><td class="num">0</td></tr>
            <tr><td>heavy（GPU）</td><td>否</td><td>是</td><td class="num">0</td></tr>
          </tbody></table>
          <div class="hr"></div>
          <div class="check-row"><span class="mark ok">✓</span>AI 改产物后下游立即 ⟳ 陈旧失效</div>
          <div class="check-row"><span class="mark ok">✓</span>绕过 compute() 改 state.json → 审计记 drift</div>
        </section>
      </div>`;
    }
    return `<table class="tbl"><thead><tr><th>编号</th><th>悬账</th><th>登记日</th><th>阻塞节点</th><th>责任人</th><th>状态</th><th></th></tr></thead>
      <tbody>${D.SUSPENDED.map((q) => `<tr>
        <td class="mono">${esc(q.id)}</td><td>${esc(q.title)}</td><td class="mono small">${esc(q.opened_at)}</td>
        <td class="mono small">${q.blocking_nodes.length ? q.blocking_nodes.map(esc).join(' · ') : '—'}</td>
        <td>${esc(q.owner)}</td><td><span class="chip" data-tone="warn">${esc(q.status)}</span></td>
        <td class="num"><button class="btn btn-sm" data-action="resolve-suspended" data-q="${esc(q.id)}" data-risk="L2" type="button">裁决</button></td>
      </tr>`).join('')}</tbody></table>
      <p class="small muted" style="margin-top:10px;">悬账是人裁项，本原型不代裁；裁决结果写入审计流水与账本（可追溯）。</p>`;
  }

  /* ───────── 右栏检查器 ───────── */
  function renderInspector() {
    const app = $('#app');
    const insp = $('#inspector');
    if (!S.selected) {
      app.classList.remove('has-inspector');
      insp.hidden = true;
      insp.innerHTML = '';
      return;
    }
    const n = nodeById(S.selected);
    if (!n) return;
    app.classList.add('has-inspector');
    insp.hidden = false;

    const idx = nodes().findIndex((x) => x.id === n.id);
    const downstream = nodes().slice(idx + 1);
    const actions = [];
    if (n.state === 'blocked') {
      actions.push(`<button class="btn btn-sm btn-danger" disabled type="button">⛔ blocked · 不可执行</button>`);
    } else if (n.kind === 'agent') {
      actions.push(`<button class="btn btn-sm btn-primary" data-action="agent-task" data-node="${n.id}" type="button">发起 agent 任务（需人确认）</button>`);
    } else {
      actions.push(`<button class="btn btn-sm" data-action="run-node" data-node="${n.id}" data-risk="L2" type="button">重跑节点</button>`);
    }
    if (downstream.length) {
      actions.push(`<button class="btn btn-sm" data-action="chain-rerun" data-node="${n.id}" data-risk="L3" type="button">链重跑下游 ${downstream.length}</button>`);
    }
    if (n.state === 'running' || n.state === 'queued') {
      actions.push(`<button class="btn btn-sm btn-danger" data-action="cancel-task" data-node="${n.id}" data-risk="L1" type="button">取消任务</button>`);
    }
    if (n.state === 'fail' || n.state === 'stale' || n.state === 'waived') {
      actions.push(`<button class="btn btn-sm" data-action="waive" data-node="${n.id}" data-risk="L1" type="button">${n.state === 'waived' ? '撤销豁免' : '豁免（留痕）'}</button>`);
    }

    insp.innerHTML = `<div class="inspector-head">
      <div><h2>${esc(n.title)}</h2><p class="sub mono">${esc(n.id)} · ${n.kind} · 屏${n.screen}</p></div>
      <button class="icon-btn" id="inspector-close" type="button" aria-label="关闭">×</button>
    </div>
    <div class="inspector-body">
      <div class="flex">${stateBadge(n.state)}${n.progress != null ? `<span class="chip">${n.progress}%</span>` : ''}
        <span class="chip">${n.group === 'decompose' ? '拆解' : n.group === 'redo' ? '重做' : '组装'}</span></div>

      ${n.progress != null ? `<div class="progress-bar"><i style="width:${n.progress}%"></i></div>` : ''}
      <p class="small" style="color:var(--color-text-dim)">${esc(n.note || '无备注')}</p>

      ${n.up_bad && n.up_bad.length ? `<div>
        <div class="section-label">up_bad（上游未过）</div>
        <div class="chip-row" style="margin-top:4px;">${n.up_bad.map((u) => `<button class="chip" data-node="${u}" type="button">${esc(u)}</button>`).join('')}</div>
      </div>` : ''}

      <div>
        <div class="section-label">产物（路径 / 字节 / mtime / 存在性 / 预览）</div>
        <div style="display:grid;gap:6px;margin-top:6px;">
          ${n.deliverables.map((d) => `<div class="art-row ${d.exists ? '' : 'missing'}" data-artifact="${esc(d.path)}" data-kind="${d.kind}">
            <span class="a-path">${esc(d.path)}</span>
            <span class="a-meta">${fmtBytes(d.bytes)} · ${fmtTime(d.mtime)} <span class="kind-tag">${d.kind}</span></span>
          </div>`).join('')}
        </div>
      </div>

      <div>
        <div class="section-label">影响（与 compute() 同源）</div>
        <div class="kv" style="margin-top:4px;">
          <dt>下游节点</dt><dd class="mono">${downstream.length}</dd>
          <dt>受影响产物</dt><dd class="mono">${downstream.reduce((s, x) => s + x.deliverables.length, 0)}</dd>
          <dt>重算成本</dt><dd>${downstream.length} 节点 / ${downstream.reduce((s, x) => s + x.deliverables.length, 0)} 产物</dd>
        </div>
      </div>

      <div class="flex" style="align-items:stretch;">${actions.join('')}</div>
      <div class="hr"></div>
      <div class="section-label">最近回执</div>
      <div class="small mono muted">round 1 · exit 0 · ${n.deliverables[0] ? fmtTime(n.deliverables[0].mtime) : '—'}</div>
      <button class="btn btn-sm" data-lineage="${esc(n.deliverables[0] ? n.deliverables[0].path : '')}" type="button">在作品库查看血缘 →</button>
    </div>`;

    const close = $('#inspector-close');
    if (close) close.addEventListener('click', () => { S.selected = null; renderInspector(); syncNodeSelection(); });
    $$('#inspector [data-node]').forEach((b) => b.addEventListener('click', (e) => { e.stopPropagation(); selectNode(b.dataset.node); }));
    $$('#inspector [data-artifact]').forEach((a) => a.addEventListener('click', () => openArtifact(a.dataset.artifact, a.dataset.kind)));
    $$('#inspector [data-action]').forEach((b) => b.addEventListener('click', () => handleAction(b)));
    const lin = $$('#inspector [data-lineage]');
    lin.forEach((b) => b.addEventListener('click', () => { S.lineagePath = b.dataset.lineage; route(6); }));
  }

  function selectNode(id) {
    S.selected = id;
    renderInspector();
    syncNodeSelection();
  }
  function syncNodeSelection() {
    $$('[data-node]').forEach((el) => {
      if (el.classList.contains('dag-node') || el.classList.contains('node-chip')) {
        el.classList.toggle('selected', el.dataset.node === S.selected);
      }
    });
  }

  /* ───────── 动作 / 三级防护 ───────── */
  function handleAction(btn) {
    const action = btn.dataset.action;
    const nodeId = btn.dataset.node;
    const risk = btn.dataset.risk;

    if (action === 'open-project') return openProjectModal();
    if (action === 'review-artifact') return openArtifact(btn.dataset.path, btn.dataset.kind);
    if (action === 'agent-task') {
      return toast(`已发起 agent 任务：${nodeId} · 仅派发，未调用 do_run()（R-UI-04 A 变体）`, { tone: 'ok' });
    }
    if (action === 'audition') {
      return toast(`试听 ${btn.dataset.track === 'baseline' ? '无音乐基线' : btn.dataset.track} · ${btn.dataset.in}s 起 15s hook（占位，不写 A02）`);
    }
    if (action === 'preview-candidate') {
      return openArtifact(btn.dataset.cand, btn.dataset.kind === 'image' ? 'image' : 'video');
    }
    if (action === 'select-candidate') {
      return l1(`已采纳候选 ${btn.dataset.cand}`, '撤销采纳');
    }
    if (action === 'reject-candidate') {
      return openRejectModal(btn.dataset.cand);
    }
    if (action === 'gate') {
      S.selected = 'g_select';
      renderInspector();
      return;
    }
    if (action === 'approve-text') {
      return l2('通过分集稿人审', '本次通过将解除 b2_convert 的 gate，后续 7 个节点可执行。', nodeId || 'b2_write', () => toast('分集稿人审已通过（回执已落 runner_receipts.json）', { tone: 'ok' }));
    }
    if (action === 'run-node') {
      const n = nodeById(nodeId);
      if (n && n.state === 'blocked') return toast(`⛔ ${nodeId} 被上游阻塞：${n.up_bad.join(', ')} · do_run() 调用 0`, { tone: 'err' });
      return l2(`重跑节点 ${nodeId}`, `将重新执行 ${nodeId} 并覆盖其产物；下游 ${nodes().length - nodes().findIndex((x) => x.id === nodeId) - 1} 个节点会转入陈旧。`, nodeId);
    }
    if (action === 'chain-rerun') {
      return l3(nodeId, '链重跑下游');
    }
    if (action === 'waive') {
      return l1(`已为 ${nodeId} 登记豁免（留痕至 audit）`, '撤销豁免');
    }
    if (action === 'cancel-task') {
      return l1('已取消任务，排队项数量不变（R-DISP-01）', '恢复任务');
    }
    if (action === 'pause') {
      return l1('队列已暂停 paused=true', '取消暂停');
    }
    if (action === 'contract') {
      return l2('契约漂移检测', '将对比上下游 schema 快照，输出新增 / 删除 / 类型变更三类差异；检测器超时判 uncertain 转人工。', 'contract');
    }
    if (action === 'tela-stop') {
      return l3('tela_process', '停止 Tela 进程');
    }
    if (action === 'export') {
      return l3('s9_compile', '导出交付包');
    }
    if (action === 'run-audit') {
      return l2('重跑审计门禁', 'audit 节点 0 FAIL 才允许交付；重跑会写 _logs/audit.json。', 'audit');
    }
    if (action === 'resolve-suspended') {
      return l2(`裁决悬账 ${btn.dataset.q}`, '裁决结果将写入审计流水与账本，不可一键撤销（L2）。', null, () => toast(`悬账 ${btn.dataset.q} 已裁决（L2 · 无撤销入口）`, { tone: 'ok' }));
    }
    if (risk === 'L1') return l1('已执行（L1）', '撤销');
    if (risk === 'L2') return l2('确认执行', '该操作不可一键撤销。', nodeId);
    if (risk === 'L3') return l3(nodeId || 'b3', '影响预演');
  }

  function l1(msg, undoLabel) {
    toast(msg, {
      tone: 'ok',
      action: {
        label: undoLabel,
        onClick: () => toast('已执行反操作，并留审计（L1 撤销）', { tone: 'ok' })
      },
      countdown: 5
    });
  }

  function l2(title, desc, nodeId, onConfirm) {
    openModal({
      title: `L2 · ${title}`,
      body: `<p class="small" style="color:var(--color-text-dim)">${esc(desc)}</p>
        <div class="notice" style="border-color:rgba(232,163,61,.4);">
          <strong>四问确认（缺一不可）</strong>
          <div class="check-row"><span class="mark warn">1</span>影响对象数：${nodeId ? (nodes().length - nodes().findIndex((x) => x.id === nodeId) - 1) + ' 个下游节点' : '1 个动作'}</div>
          <div class="check-row"><span class="mark warn">2</span>是否可恢复：否（L2 不提供一键撤销）</div>
          <div class="check-row"><span class="mark warn">3</span>预估成本：${nodeId ? '重算 ' + (nodes().length - nodes().findIndex((x) => x.id === nodeId) - 1) + ' 节点' : '单步操作'}</div>
          <div class="check-row"><span class="mark warn">4</span>替代路径：${nodeId ? '仅重跑当前节点（不链重跑）' : '取消并稍后处理'}</div>
        </div>
        <label class="field"><span>备注（可选，落审计）</span><input id="l2-reason" placeholder="例：S05 超限 0.4s，改用 atempo 1.08" /></label>`,
      confirmLabel: '确认执行',
      onConfirm: () => {
        closeModal();
        if (onConfirm) onConfirm();
        else toast('已受理并写入回执（L2 · 无撤销入口）', { tone: 'ok' });
      }
    });
  }

  function l3(nodeId, label) {
    const imp = D.impact(nodeId) || { downstream_count: 0, artifacts_affected: 0, recompute_cost: '—', downstream: [], source: 'compute()' };
    openModal({
      title: `L3 · ${label} · 影响预演`,
      body: `<div class="notice" style="border-color:rgba(240,97,109,.4);">
          <strong>影响预演（真源 GET /impact/${esc(nodeId)}，与 compute() 同源）</strong>
          <div class="kv" style="margin-top:6px;">
            <dt>下游节点</dt><dd class="mono">${imp.downstream_count}</dd>
            <dt>受影响产物</dt><dd class="mono">${imp.artifacts_affected}</dd>
            <dt>重算成本</dt><dd>${esc(imp.recompute_cost)}</dd>
            <dt>预计转陈旧</dt><dd class="mono">${imp.stale_predicted}</dd>
          </div>
        </div>
        <div class="small muted">下游：${imp.downstream.slice(0, 10).map((x) => `<span class="chip mono">${esc(x)}</span>`).join(' ')}${imp.downstream.length > 10 ? ' …' : ''}</div>
        <label class="field"><span>确认备注（落审计）</span><input id="l3-reason" placeholder="例：b3 剪段调整，接受下游全量重算" /></label>
        <p class="small warn-text">L3 执行后不提供一键撤销入口；如需可撤销，应降级为 L1 单项操作。</p>`,
      confirmLabel: '确认并执行',
      onConfirm: () => {
        closeModal();
        toast(`已受理「${label}」· 下游 ${imp.downstream_count} 节点将重算（L3 · 无撤销）`, { tone: 'ok' });
      }
    });
  }

  function openRejectModal(cand) {
    openModal({
      title: 'L2 · 驳回候选',
      body: `<p class="small muted">驳回理由必须记录并保留可追溯；该格不整体降透明（与「未生成」区分）。</p>
        <label class="field"><span>驳回理由（必填）</span><input id="reject-reason" placeholder="例：眼神不看镜头 / 手指比例偏长" /></label>
        <p class="small">候选：<code>${esc(cand)}</code></p>`,
      confirmLabel: '确认驳回',
      onConfirm: () => {
        const val = ($('#reject-reason') || {}).value || '';
        closeModal();
        toast(`已驳回 ${cand}${val ? ' · 理由：' + val : '（未填理由，已按空处理）'}`, { tone: 'ok' });
      }
    });
  }

  /* ───────── 预览抽屉 ───────── */
  function openArtifact(path, kind) {
    S.previewPath = path;
    const d = findArtifact(path);
    const k = kind || (d && d.kind) || guessKind(path);
    $('#drawer-title').textContent = path;
    $('#drawer-sub').textContent = `${k} · ${d ? fmtBytes(d.bytes) : '演示'} · ${d ? fmtTime(d.mtime) : '—'} · 只读预览`;
    $('#drawer-body').innerHTML = previewBody(k, path);
    $('#drawer-foot').innerHTML = `<span>预览零写盘 · mtime 不变</span>
      <div class="flex">
        <button class="btn btn-sm" data-action="lineage-from-drawer" type="button">查看血缘</button>
        <button class="btn btn-sm" data-action="download" type="button">下载</button>
      </div>`;
    $('#drawer').hidden = false;
    $('#scrim').hidden = false;
    $$('#drawer-body [data-action]').forEach((b) => b.addEventListener('click', () => handleAction(b)));
    $$('#drawer-foot [data-action]').forEach((b) => b.addEventListener('click', () => {
      if (b.dataset.action === 'lineage-from-drawer') { closeDrawer(); S.lineagePath = path; route(6); }
      else toast('原型：下载入口占位（真实实现走 GET /api/artifact?mode=preview）');
    }));
  }

  function findArtifact(path) {
    for (const n of nodes()) {
      const hit = n.deliverables.find((x) => x.path === path);
      if (hit) return hit;
    }
    return null;
  }
  function guessKind(path) {
    if (/\.(png|jpg|jpeg|webp)$/i.test(path)) return 'image';
    if (/\.(mp4|mov|webm)$/i.test(path)) return 'video';
    if (/\.(wav|mp3|flac)$/i.test(path)) return 'audio';
    if (/\.json$/i.test(path)) return 'json';
    return 'text';
  }

  function previewBody(kind, path) {
    if (kind === 'image') {
      return `<div class="preview-img"><span>首帧预览（演示占位）</span></div>
        <div class="faces">${['构图', '一致性', '清晰度', '风格'].map((f, i) => `<div class="face"><span>${f}</span><span class="bar"><i style="width:${(4 + (i % 2)) * 20}%"></i></span><span class="v">${4 + (i % 2)}/5</span></div>`).join('')}</div>
        <p class="small muted">五类只读预览之一：图片走 &lt;img&gt;，不在页面内生成新文件。</p>`;
    }
    if (kind === 'video') {
      return `<div class="preview-video"><div class="play">▶</div><span>视频预览（占位 · 支持 Range 请求）</span></div>
        <div class="kv"><dt>容器</dt><dd class="mono">mp4 / h264</dd><dt>音轨</dt><dd>已剥离（-an）</dd><dt>时长</dt><dd class="mono">5.2s</dd></div>`;
    }
    if (kind === 'audio') {
      const wave = Array.from({ length: 48 }, (_, i) => 6 + Math.round(16 * Math.abs(Math.sin(i * 0.7)))).map((h) => `<i style="height:${h}px"></i>`).join('');
      return `<div class="audio-bar"><span class="time">00:00</span><div class="wave">${wave}</div><span class="time">00:15</span></div>
        <div class="flex"><button class="btn btn-sm" data-action="audition" data-track="preview" data-in="12" type="button">试听 15s hook</button>
        <span class="small muted">试听不写 A02；写回需人闸并落 in_s / out_s。</span></div>`;
    }
    if (kind === 'json') {
      const sample = {
        path,
        project_id: S.project,
        schema: 'A02 v2',
        events: [{ event_id: 'EP01.BGM.A3-01', in_s: 18.0, out_s: 30.0, track: 'low_tide.mp3' }],
        warnings: [],
        read_only: true
      };
      return `<div class="json-tree">${jsonTree(sample)}</div>`;
    }
    return `<pre class="preview-text">${esc(D.SCRIPT.slice(0, 14).join('\n'))}</pre>
      <p class="small muted">文本逐字渲染、不折叠、不做省略号；超过 200 KB 时按页切分但每页仍逐字。</p>`;
  }

  function jsonTree(obj, indent) {
    indent = indent || 0;
    const pad = '  '.repeat(indent);
    if (obj === null) return `<span class="j-null">null</span>`;
    if (typeof obj === 'string') return `<span class="j-str">"${esc(obj)}"</span>`;
    if (typeof obj === 'number') return `<span class="j-num">${obj}</span>`;
    if (typeof obj === 'boolean') return `<span class="j-num">${obj}</span>`;
    if (Array.isArray(obj)) {
      return `[\n${obj.map((v) => pad + '  ' + jsonTree(v, indent + 1)).join(',\n')}\n${pad}]`;
    }
    return `{\n${Object.keys(obj).map((k) => `${pad}  <span class="j-key">"${esc(k)}"</span>: ${jsonTree(obj[k], indent + 1)}`).join(',\n')}\n${pad}}`;
  }
  function closeDrawer() {
    $('#drawer').hidden = true;
    $('#scrim').hidden = true;
  }

  /* ───────── 弹窗 / Toast ───────── */
  function openModal(opts) {
    $('#modal-title').textContent = opts.title;
    $('#modal-body').innerHTML = opts.body;
    $('#modal-foot').innerHTML = `<button class="btn" id="modal-cancel" type="button">取消</button>
      <button class="btn btn-primary" id="modal-confirm" type="button">${esc(opts.confirmLabel || '确认')}</button>`;
    $('#modal-root').hidden = false;
    $('#modal-close').onclick = closeModal;
    $('#modal-cancel').onclick = closeModal;
    $('#modal-confirm').onclick = () => opts.onConfirm && opts.onConfirm();
  }
  function closeModal() { $('#modal-root').hidden = true; }

  function openProjectModal() {
    openModal({
      title: '打开已有项目（R-UI-01）',
      body: `<p class="small muted">数据源 <code>GET /api/projects</code> · 选中后 8 屏整体重载，URL 带 <code>?project=&lt;id&gt;</code>。</p>
        <div style="display:grid;gap:8px;">
          ${D.PROJECTS.map((p) => `<button class="project-item" data-project="${p.project_id}" aria-current="${p.project_id === S.project}" type="button">
            <span class="p-title">${esc(p.title)}</span><span class="p-meta">${esc(p.episode)} · ${p.duration_s}s</span>
            <span class="p-id">${esc(p.project_id)} · ${esc(p.source)}</span><span class="p-meta">最后修改 ${relTime(p.updated_at)}</span>
          </button>`).join('')}
        </div>
        <div class="hr"></div>
        <p class="small muted">新建项目需先登记源片路径（未登记来源会被拒绝，列表项数不变）。</p>
        <button class="btn" id="btn-create" type="button">＋ 新建项目（源片登记）</button>`,
      confirmLabel: '关闭',
      onConfirm: closeModal
    });
    $$('#modal-body [data-project]').forEach((b) => b.addEventListener('click', () => {
      const id = b.dataset.project;
      closeModal();
      if (id === S.project) return;
      S.project = id;
      S.selected = null;
      S.ledger.offset = 0;
      location.hash = `#/screen${S.screen}?project=${S.project}`;
      renderAll();
      toast(`已打开「${project().title}」· 8 屏数据整体重载`);
    }));
    const create = $('#btn-create');
    if (create) create.addEventListener('click', () => toast('原型：新建流程占位（需源片登记校验）'));
  }

  function toast(msg, opts) {
    opts = opts || {};
    const root = $('#toast-root');
    const el = document.createElement('div');
    el.className = 'toast';
    el.innerHTML = `<span>${opts.tone === 'err' ? '⛔ ' : opts.tone === 'ok' ? '✓ ' : ''}${esc(msg)}</span>`;
    const act = document.createElement('span');
    act.className = 'toast-act';
    if (opts.action) {
      const b = document.createElement('button');
      b.className = 'btn btn-sm';
      b.textContent = opts.action.label;
      b.onclick = () => { opts.action.onClick(); el.remove(); };
      act.appendChild(b);
    }
    if (opts.countdown) {
      const cd = document.createElement('span');
      cd.className = 'countdown';
      let left = opts.countdown;
      cd.textContent = left + 's';
      const timer = setInterval(() => {
        left -= 1;
        cd.textContent = left + 's';
        if (left <= 0) { clearInterval(timer); el.remove(); }
      }, 1000);
      act.appendChild(cd);
    }
    el.appendChild(act);
    root.appendChild(el);
    if (!opts.action && !opts.countdown) setTimeout(() => el.remove(), 3200);
  }

  /* ───────── 全局事件 ───────── */
  $('#btn-theme').addEventListener('click', () => {
    S.theme = S.theme === 'dark' ? 'light' : 'dark';
    document.documentElement.dataset.theme = S.theme;
  });
  $('#drawer-close').addEventListener('click', closeDrawer);
  $('#scrim').addEventListener('click', closeDrawer);
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') {
      if (!$('#drawer').hidden) return closeDrawer();
      if (!$('#modal-root').hidden) return closeModal();
      if (S.selected) { S.selected = null; renderInspector(); syncNodeSelection(); }
    }
  });
  window.addEventListener('hashchange', () => {
    parseHash();
    renderNav();
    renderCrumbs();
    renderProjectSelect();
    renderView();
    renderInspector();
  });

  /* ───────── 启动 ───────── */
  parseHash();
  renderAll();
  // 首次进入给一个可发现的起点
  if (!location.hash) history.replaceState(null, '', `#/screen${S.screen}?project=${S.project}`);
})();
