/* design/v3/data.demo.js
 * 演示数据（C-09：曲库真库 1290 曲，此处仅 6 曲 + 基线；界面已标注「演示数据」）。
 * 结构严格对齐 specs/001-recut-console/data-model.md：Node / NodeState / ArtifactRow /
 * LedgerEvent / VersionRef / Cut / BeatEvent / BgmTrack / ProviderHealth / AuditFinding / SuspendedAccount。
 * 这是原型数据，不是真源；真源在 data/<proj>/。
 */
window.DEMO = (function () {
  const T = (h, m, s) => `2026-12-14T${String(h).padStart(2, '0')}:${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}Z`;

  /* ── 41 节点（与 docs/DESIGN_BASELINE.md §2.1 逐一相同） ── */
  const NODES = [
    // 拆解 8（屏1）
    { id: 's0_video', title: '镜头切分', kind: 'auto', group: 'decompose', screen: 1, state: 'done', note: '检测到 12 镜 / 154 切点', up_bad: [], deliverables: [{ path: '01-decompose/shots.json', bytes: 18234, mtime: T(9, 12, 3), exists: true, kind: 'json' }] },
    { id: 's0_audio', title: '音轨分离', kind: 'auto', group: 'decompose', screen: 1, state: 'done', note: 'demucs 4-stem', up_bad: [], deliverables: [{ path: '01-decompose/audio/vocals.wav', bytes: 4410000, mtime: T(9, 14, 40), exists: true, kind: 'audio' }] },
    { id: 's0_text', title: '台词转写', kind: 'auto', group: 'decompose', screen: 1, state: 'done', note: 'whisper-large · 12 段', up_bad: [], deliverables: [{ path: '01-decompose/transcript.json', bytes: 9210, mtime: T(9, 18, 11), exists: true, kind: 'json' }] },
    { id: 's0_rms', title: '能量曲线', kind: 'auto', group: 'decompose', screen: 1, state: 'done', note: '10Hz 采样', up_bad: [], deliverables: [{ path: '01-decompose/rms.json', bytes: 33012, mtime: T(9, 19, 2), exists: true, kind: 'json' }] },
    { id: 'roots', title: '母题 / 根决策', kind: 'agent', group: 'decompose', screen: 1, heavy: true, state: 'gated', note: '待人确认：三条母题候选', up_bad: [], deliverables: [{ path: '01-decompose/roots.md', bytes: 4211, mtime: T(9, 31, 20), exists: true, kind: 'text' }] },
    { id: 's0_assemble', title: '拆解装配', kind: 'auto', group: 'decompose', screen: 1, state: 'idle', note: '等待 roots 确认', up_bad: ['roots'], deliverables: [{ path: '01-decompose/decompose.json', bytes: null, mtime: null, exists: false, kind: 'json' }] },
    { id: 's0_review', title: '拆解复核', kind: 'agent', group: 'decompose', screen: 1, state: 'gated', note: '待人复核：镜表与转写对齐', up_bad: [], deliverables: [{ path: '01-decompose/review.md', bytes: 2210, mtime: T(9, 34, 8), exists: true, kind: 'text' }] },
    { id: 'contract', title: '输入契约校验', kind: 'auto', group: 'decompose', screen: 1, state: 'done', note: '0 漂移', up_bad: [], deliverables: [{ path: '_logs/contract_snapshot.json', bytes: 1544, mtime: T(9, 35, 0), exists: true, kind: 'json' }] },

    // 重做 24（屏2–屏4）
    { id: 'b0b1', title: '六拍结构 / 分集改编', kind: 'agent', group: 'redo', screen: 2, heavy: true, state: 'done', note: 'B1 已定稿（人审通过）', up_bad: [], deliverables: [{ path: '02-newcontent/B1_六拍结构表.json', bytes: 6712, mtime: T(10, 2, 14), exists: true, kind: 'json' }] },
    { id: 'b2_write', title: '分集稿撰写', kind: 'agent', group: 'redo', screen: 2, heavy: true, state: 'done', note: '逐字人审通过 · 2,184 字', up_bad: [], deliverables: [{ path: '02-newcontent/B2_分集稿.md', bytes: 10240, mtime: T(10, 41, 9), exists: true, kind: 'text' }] },
    { id: 'b2_convert', title: '结构化转换', kind: 'auto', group: 'redo', screen: 2, state: 'done', note: '24 段 / 7 幕', up_bad: [], deliverables: [{ path: '02-newcontent/B2_convert.json', bytes: 18340, mtime: T(10, 44, 31), exists: true, kind: 'json' }] },
    { id: 'b2_profanity', title: '违禁词检查', kind: 'auto', group: 'redo', screen: 2, state: 'waived', note: '1 处豁免（"血" 已登记 Q-AUD-05）', up_bad: [], deliverables: [{ path: '02-newcontent/profanity_report.json', bytes: 3120, mtime: T(10, 45, 2), exists: true, kind: 'json' }] },
    { id: 'b2_deai', title: '去 AI 味', kind: 'auto', group: 'redo', screen: 2, state: 'done', note: '改写 14 处', up_bad: [], deliverables: [{ path: '02-newcontent/deai_report.json', bytes: 4410, mtime: T(10, 47, 40), exists: true, kind: 'json' }] },
    { id: 's7_calibrate', title: '语速校准', kind: 'auto', group: 'redo', screen: 3, state: 'done', note: '4.6 字/秒', up_bad: [], deliverables: [{ path: '03-dub/_calib.json', bytes: 812, mtime: T(11, 2, 3), exists: true, kind: 'json' }] },
    { id: 's7_voices', title: '音色选型', kind: 'auto', group: 'redo', screen: 3, state: 'done', note: '5 角色 · 主音色 v3', up_bad: [], deliverables: [{ path: '03-dub/voices/voices.json', bytes: 2410, mtime: T(11, 5, 22), exists: true, kind: 'json' }] },
    { id: 's7_plan', title: '配音计划', kind: 'auto', group: 'redo', screen: 3, state: 'done', note: '24 段 / 1 旁白', up_bad: [], deliverables: [{ path: '03-dub/_s7_plan.json', bytes: 5820, mtime: T(11, 7, 41), exists: true, kind: 'json' }] },
    { id: 's7_synth', title: '语音合成', kind: 'auto', group: 'redo', screen: 3, state: 'done', note: '24/24 段合成', up_bad: [], deliverables: [{ path: '03-dub/segments/', bytes: 18432000, mtime: T(11, 26, 9), exists: true, kind: 'audio' }] },
    { id: 's7_measure', title: '时长测量', kind: 'auto', group: 'redo', screen: 3, state: 'done', note: '总长 68.4s', up_bad: [], deliverables: [{ path: '03-dub/measure.json', bytes: 4102, mtime: T(11, 27, 30), exists: true, kind: 'json' }] },
    { id: 's7_atempo', title: '变速偏移表', kind: 'auto', group: 'redo', screen: 3, state: 'done', note: '最大 atempo 1.08', up_bad: [], deliverables: [{ path: '03-dub/atempo.json', bytes: 2980, mtime: T(11, 29, 12), exists: true, kind: 'json' }] },
    { id: 's9_voice', title: '旁白事件 A01', kind: 'auto', group: 'redo', screen: 3, state: 'done', note: '1 条旁白轨', up_bad: [], deliverables: [{ path: 'timeline/A01_narration.json', bytes: 1840, mtime: T(11, 31, 55), exists: true, kind: 'json' }] },
    { id: 's7_measure2', title: '复测 / 时长闸', kind: 'auto', group: 'redo', screen: 3, state: 'done', note: 'PASS · 偏差 0.3s', up_bad: [], deliverables: [{ path: '03-dub/measure2.json', bytes: 2210, mtime: T(11, 33, 18), exists: true, kind: 'json' }] },
    { id: 'b3', title: '选镜重排', kind: 'auto', group: 'redo', screen: 4, state: 'done', note: '12 镜 → 剪段表', up_bad: [], deliverables: [{ path: 'timeline/V01_cuts.json', bytes: 12420, mtime: T(11, 40, 2), exists: true, kind: 'json' }] },
    { id: 'b4', title: '语义锚点', kind: 'auto', group: 'redo', screen: 4, state: 'done', note: '4 事件 / BEAT_INDEX 7 幕', up_bad: [], deliverables: [{ path: 'timeline/B4_events.json', bytes: 7420, mtime: T(11, 44, 26), exists: true, kind: 'json' }] },
    { id: 'g_frame', title: '帧骨架', kind: 'auto', group: 'redo', screen: 4, state: 'done', note: '12 帧', up_bad: [], deliverables: [{ path: '04-gen/frames/', bytes: 6291456, mtime: T(11, 46, 4), exists: true, kind: 'image' }] },
    { id: 'b4_anchor', title: '锚点补采', kind: 'agent', group: 'redo', screen: 4, heavy: true, state: 'fail', note: '第 2 轮：锚点缺失 L007（重试 1/3）', up_bad: [], deliverables: [{ path: '04-gen/anchors.json', bytes: 920, mtime: T(11, 52, 40), exists: true, kind: 'json' }] },
    { id: 'g_prompt', title: '提示词编组', kind: 'auto', group: 'redo', screen: 4, state: 'done', note: '12 条 · 扩写关闭', up_bad: [], deliverables: [{ path: '04-gen/prompts.json', bytes: 8120, mtime: T(11, 55, 10), exists: true, kind: 'json' }] },
    { id: 'g_img', title: '生图', kind: 'auto', group: 'redo', screen: 4, heavy: true, state: 'done', note: '12 镜 × 2 候选', up_bad: [], deliverables: [{ path: '04-gen/gen/', bytes: 15728640, mtime: T(12, 18, 33), exists: true, kind: 'image' }] },
    { id: 'g_select', title: '双段闸人审', kind: 'agent', group: 'redo', screen: 4, heavy: true, state: 'gated', note: '待选：L005–L008 视频段', up_bad: [], deliverables: [{ path: '_ids/ledger.json', bytes: 18234, mtime: T(12, 26, 11), exists: true, kind: 'json' }] },
    { id: 'g_video', title: '生视频', kind: 'auto', group: 'redo', screen: 4, heavy: true, state: 'running', progress: 62, note: 'L005 62% · 队列 1', up_bad: [], deliverables: [{ path: '04-gen/vid/', bytes: 48234496, mtime: T(12, 41, 2), exists: true, kind: 'video' }] },
    { id: 'g_probe', title: '生成探针', kind: 'auto', group: 'redo', screen: 4, state: 'queued', note: '排队第 1', up_bad: [], deliverables: [{ path: '04-gen/probe.json', bytes: null, mtime: null, exists: false, kind: 'json' }] },
    { id: 'g_framerate', title: '帧率 / 时长规整', kind: 'auto', group: 'redo', screen: 4, state: 'idle', note: '等待 g_probe', up_bad: ['g_probe'], deliverables: [{ path: '04-gen/framerate.json', bytes: null, mtime: null, exists: false, kind: 'json' }] },
    { id: 'g_upscale', title: '放大', kind: 'auto', group: 'redo', screen: 4, heavy: true, state: 'stale', note: '上游 g_video 有新产物', up_bad: [], deliverables: [{ path: '04-gen/upscale/', bytes: 91234567, mtime: T(11, 20, 8), exists: true, kind: 'video' }] },

    // 组装 9（屏5 六个 + 屏6 三个）
    { id: 'params_adapt', title: '参数适配', kind: 'auto', group: 'assemble', screen: 5, state: 'blocked', note: '上游 g_upscale 陈旧', up_bad: ['g_upscale'], deliverables: [{ path: 'state_ADAPT.json', bytes: null, mtime: null, exists: false, kind: 'json' }] },
    { id: 's9_plan', title: '铺轨计划', kind: 'auto', group: 'assemble', screen: 5, state: 'idle', note: '', up_bad: ['params_adapt'], deliverables: [{ path: '05-assemble/plan.json', bytes: null, mtime: null, exists: false, kind: 'json' }] },
    { id: 's9_sfx', title: '音效铺床 A03', kind: 'auto', group: 'assemble', screen: 5, state: 'idle', note: '', up_bad: ['s9_plan'], deliverables: [{ path: 'timeline/A03_sfx.json', bytes: null, mtime: null, exists: false, kind: 'json' }] },
    { id: 's9_cards', title: '卡片轨', kind: 'auto', group: 'assemble', screen: 5, state: 'idle', note: '', up_bad: ['s9_plan'], deliverables: [{ path: 'CARD_card_track.json', bytes: null, mtime: null, exists: false, kind: 'json' }] },
    { id: 's9_bgm', title: 'BGM 段化 A02', kind: 'auto', group: 'assemble', screen: 5, state: 'idle', note: '等待铺轨计划', up_bad: ['s9_plan'], deliverables: [{ path: 'timeline/A02_bgm.json', bytes: null, mtime: null, exists: false, kind: 'json' }] },
    { id: 's9_verify', title: '铺轨校验', kind: 'auto', group: 'assemble', screen: 5, state: 'idle', note: '', up_bad: ['s9_bgm', 's9_sfx'], deliverables: [{ path: '05-assemble/verify.json', bytes: null, mtime: null, exists: false, kind: 'json' }] },
    { id: 's9_compile', title: '成片合成', kind: 'auto', group: 'assemble', screen: 6, heavy: true, state: 'idle', note: '', up_bad: ['s9_verify'], deliverables: [{ path: '05-assemble/s9_out.mp4', bytes: null, mtime: null, exists: false, kind: 'video' }] },
    { id: 's9_qc', title: '成片 QC', kind: 'auto', group: 'assemble', screen: 6, state: 'idle', note: '', up_bad: ['s9_compile'], deliverables: [{ path: '05-assemble/qc.json', bytes: null, mtime: null, exists: false, kind: 'json' }] },
    { id: 'audit', title: '审计门禁', kind: 'auto', group: 'assemble', screen: 6, state: 'idle', note: '', up_bad: ['s9_qc'], deliverables: [{ path: '_logs/audit.json', bytes: null, mtime: null, exists: false, kind: 'json' }] }
  ];

  /* ── 项目 ── */
  const PROJECTS = [
    { project_id: 'demo', title: '漫剧重剪 · 演示项目', episode: 'EP01', fps: 24, duration_s: 72.0, updated_at: T(12, 41, 2), source: 'D:/shows/EP01.mp4' },
    { project_id: 'demo2', title: '雨夜追凶 · 第 2 集', episode: 'EP02', fps: 24, duration_s: 88.5, updated_at: T(11, 2, 44), source: 'D:/shows/EP02.mp4' },
    { project_id: 'demo3', title: '旧城往事 · 第 3 集', episode: 'EP03', fps: 25, duration_s: 64.0, updated_at: T(8, 20, 0), source: 'D:/shows/EP03.mp4' }
  ];

  /* ── 幕（7） ── */
  const ACTS = [
    { act_id: 'A1', name: '冷开场钩', role: 'cold_open', t0: 0.0, dur: 8.0 },
    { act_id: 'A2', name: '铺垫', role: 'setup', t0: 8.0, dur: 10.0 },
    { act_id: 'A3', name: '冲突', role: 'conflict', t0: 18.0, dur: 12.0 },
    { act_id: 'A4', name: '转折', role: 'turn', t0: 30.0, dur: 12.0 },
    { act_id: 'A5', name: '升级', role: 'escalation', t0: 42.0, dur: 10.0 },
    { act_id: 'A6', name: '高潮', role: 'climax', t0: 52.0, dur: 12.0 },
    { act_id: 'A7', name: '收束', role: 'resolution', t0: 64.0, dur: 8.0 }
  ];

  /* ── 剪段表 V01（12 镜） ── */
  const CUTS = [
    { cut_id: 'C01', lens_id: 'L001', src_in: 0.0, src_out: 5.2, dst_in: 0.0, dst_out: 5.2, act_id: 'A1', shot: '特写 / 雨夜车窗' },
    { cut_id: 'C02', lens_id: 'L002', src_in: 5.4, src_out: 11.0, dst_in: 5.2, dst_out: 10.8, act_id: 'A1', shot: '中景 / 下车' },
    { cut_id: 'C03', lens_id: 'L003', src_in: 12.0, src_out: 19.6, dst_in: 10.8, dst_out: 18.4, act_id: 'A2', shot: '全景 / 巷口' },
    { cut_id: 'C04', lens_id: 'L004', src_in: 20.0, src_out: 27.2, dst_in: 18.4, dst_out: 25.6, act_id: 'A2', shot: '近景 / 回头' },
    { cut_id: 'C05', lens_id: 'L005', src_in: 28.0, src_out: 35.4, dst_in: 25.6, dst_out: 33.0, act_id: 'A3', shot: '特写 / 手机屏幕' },
    { cut_id: 'C06', lens_id: 'L006', src_in: 36.0, src_out: 43.1, dst_in: 33.0, dst_out: 40.1, act_id: 'A3', shot: '双人 / 对峙' },
    { cut_id: 'C07', lens_id: 'L007', src_in: 44.0, src_out: 51.0, dst_in: 40.1, dst_out: 47.1, act_id: 'A4', shot: '中景 / 摔门' },
    { cut_id: 'C08', lens_id: 'L008', src_in: 52.0, src_out: 58.2, dst_in: 47.1, dst_out: 53.3, act_id: 'A4', shot: '空镜 / 雨' },
    { cut_id: 'C09', lens_id: 'L009', src_in: 59.0, src_out: 64.0, dst_in: 53.3, dst_out: 58.3, act_id: 'A5', shot: '特写 / 手抖' },
    { cut_id: 'C10', lens_id: 'L010', src_in: 65.0, src_out: 70.6, dst_in: 58.3, dst_out: 63.9, act_id: 'A6', shot: '追跑 / 手持' },
    { cut_id: 'C11', lens_id: 'L011', src_in: 71.0, src_out: 76.4, dst_in: 63.9, dst_out: 69.3, act_id: 'A6', shot: '摔倒 / 慢门' },
    { cut_id: 'C12', lens_id: 'L012', src_in: 77.0, src_out: 82.0, dst_in: 69.3, dst_out: 72.0, act_id: 'A7', shot: '远景 / 车灯' }
  ];

  /* ── 账本事件（E-05 五段制） ── */
  const LEDGER = [
    { event_id: 'EP01.GEN.L001-01', cat: 'GEN', lens_id: 'L001', at: T(11, 10, 4), t: 0.0, path: '04-gen/gen/L001.png', reason: null, supersedes: null },
    { event_id: 'EP01.GEN.L001-02', cat: 'GEN', lens_id: 'L001', at: T(11, 12, 18), t: 0.0, path: '04-gen/gen/L001_alt.png', reason: null, supersedes: 'EP01.GEN.L001-01' },
    { event_id: 'EP01.VID.L001-01', cat: 'VID', lens_id: 'L001', at: T(11, 26, 11), t: 0.0, path: '04-gen/vid/L001.mp4', reason: null, supersedes: null },
    { event_id: 'EP01.VID.L001-02', cat: 'VID', lens_id: 'L001', at: T(12, 2, 5), t: 0.0, path: '04-gen/vid/L001_v2.mp4', reason: null, supersedes: 'EP01.VID.L001-01' },
    { event_id: 'EP01.GEN.L002-01', cat: 'GEN', lens_id: 'L002', at: T(11, 12, 40), t: 5.2, path: '04-gen/gen/L002.png', reason: null, supersedes: null },
    { event_id: 'EP01.VID.L002-01', cat: 'VID', lens_id: 'L002', at: T(11, 31, 2), t: 5.2, path: '04-gen/vid/L002.mp4', reason: null, supersedes: null },
    { event_id: 'EP01.GEN.L003-01', cat: 'GEN', lens_id: 'L003', at: T(11, 14, 22), t: 10.8, path: '04-gen/gen/L003.png', reason: null, supersedes: null },
    { event_id: 'EP01.VID.L003-03', cat: 'VID', lens_id: 'L003', at: T(11, 44, 51), t: 10.8, path: '04-gen/vid/L003.mp4', reason: null, supersedes: null },
    { event_id: 'EP01.SEL.L003-01', cat: 'SEL', lens_id: 'L003', at: T(11, 46, 2), t: 10.8, path: '04-gen/vid/L003.mp4', reason: '构图更稳，面部一致性高', supersedes: null },
    { event_id: 'EP01.SEL.L004-01', cat: 'SEL', lens_id: 'L004', at: T(11, 48, 30), t: 18.4, path: '04-gen/vid/L004.mp4', reason: '回头动机清楚', supersedes: null },
    { event_id: 'EP01.GEN.L005-01', cat: 'GEN', lens_id: 'L005', at: T(11, 16, 55), t: 25.6, path: '04-gen/gen/L005.png', reason: null, supersedes: null },
    { event_id: 'EP01.VID.L005-01', cat: 'VID', lens_id: 'L005', at: T(12, 40, 12), t: 25.6, path: '04-gen/vid/L005.mp4', reason: null, supersedes: null },
    { event_id: 'EP01.AUD.L005-01', cat: 'AUD', lens_id: 'L005', at: T(12, 41, 2), t: 25.6, path: '03-dub/segments/S05.wav', reason: null, supersedes: null },
    { event_id: 'EP01.SFX.L006-01', cat: 'SFX', lens_id: 'L006', at: T(11, 21, 8), t: 33.0, path: 'sfx/thunder_01.wav', reason: null, supersedes: null },
    { event_id: 'EP01.BGM.A3-01', cat: 'BGM', lens_id: 'L006', at: T(11, 22, 40), t: 18.0, path: 'bgm/low_tide.mp3', reason: '幕A3 首推', supersedes: null },
    { event_id: 'EP01.GEN.L007-01', cat: 'GEN', lens_id: 'L007', at: T(11, 52, 40), t: 40.1, path: '04-gen/gen/L007.png', reason: null, supersedes: null },
    { event_id: 'EP01.SEL.L007-01', cat: 'SEL', lens_id: 'L007', at: T(12, 3, 12), t: 40.1, path: '04-gen/gen/L007.png', reason: '驳回：眼神不看镜头', supersedes: null },
    { event_id: 'EP01.VID.L008-01', cat: 'VID', lens_id: 'L008', at: T(12, 7, 33), t: 47.1, path: '04-gen/vid/L008.mp4', reason: null, supersedes: null },
    { event_id: 'EP01.SEL.L008-01', cat: 'SEL', lens_id: 'L008', at: T(12, 8, 0), t: 47.1, path: '04-gen/vid/L008.mp4', reason: '空镜可用作转场', supersedes: null },
    { event_id: 'EP01.AUD.L009-01', cat: 'AUD', lens_id: 'L009', at: T(12, 9, 44), t: 53.3, path: '03-dub/segments/S09.wav', reason: null, supersedes: null },
    { event_id: 'EP01.BGM.A6-01', cat: 'BGM', lens_id: 'L010', at: T(12, 10, 2), t: 52.0, path: 'bgm/rising_line.mp3', reason: '幕A6 首推', supersedes: null },
    { event_id: 'EP01.SFX.L011-01', cat: 'SFX', lens_id: 'L011', at: T(12, 12, 20), t: 63.9, path: 'sfx/impact_02.wav', reason: null, supersedes: null },
    { event_id: 'EP01.GEN.L012-01', cat: 'GEN', lens_id: 'L012', at: T(12, 14, 5), t: 69.3, path: '04-gen/gen/L012.png', reason: null, supersedes: null },
    { event_id: 'EP01.SEL.L012-01', cat: 'SEL', lens_id: 'L012', at: T(12, 15, 30), t: 69.3, path: '04-gen/gen/L012.png', reason: '收尾大远景', supersedes: null },
    { event_id: 'EP01.AUD.L012-01', cat: 'AUD', lens_id: 'L012', at: T(12, 16, 40), t: 69.3, path: '03-dub/segments/S24.wav', reason: null, supersedes: null },
    { event_id: 'EP01.SFX.L012-01', cat: 'SFX', lens_id: 'L012', at: T(12, 17, 10), t: 69.3, path: 'sfx/rain_tail.wav', reason: null, supersedes: null },
    { event_id: 'EP01.BGM.A7-01', cat: 'BGM', lens_id: 'L012', at: T(12, 18, 0), t: 64.0, path: 'bgm/afterglow.mp3', reason: '幕A7 首推', supersedes: null }
  ];

  /* ── 曲库（演示 6 曲，C-09） ── */
  const TRACKS = [
    { track_id: 'bgm-low-tide', title: 'Low Tide', artist: 'Demo Library', dur: 132, bpm: 72, genre: 'ambient', energy: [0.2, 0.3, 0.45, 0.5, 0.35, 0.6, 0.4], in_s: 18 },
    { track_id: 'bgm-neon-rain', title: 'Neon Rain', artist: 'Demo Library', dur: 148, bpm: 84, genre: 'synthwave', energy: [0.3, 0.5, 0.7, 0.6, 0.8, 0.65, 0.5], in_s: 24 },
    { track_id: 'bgm-rising-line', title: 'Rising Line', artist: 'Demo Library', dur: 121, bpm: 96, genre: 'cinematic', energy: [0.25, 0.45, 0.65, 0.85, 0.9, 0.7, 0.55], in_s: 12 },
    { track_id: 'bgm-afterglow', title: 'Afterglow', artist: 'Demo Library', dur: 160, bpm: 68, genre: 'piano', energy: [0.15, 0.25, 0.35, 0.3, 0.45, 0.4, 0.25], in_s: 30 },
    { track_id: 'bgm-iron-heart', title: 'Iron Heart', artist: 'Demo Library', dur: 140, bpm: 110, genre: 'trailer', energy: [0.4, 0.6, 0.9, 0.95, 0.85, 0.7, 0.6], in_s: 16 },
    { track_id: 'bgm-static-hush', title: 'Static Hush', artist: 'Demo Library', dur: 155, bpm: 78, genre: 'dark', energy: [0.2, 0.4, 0.55, 0.7, 0.6, 0.5, 0.3], in_s: 20 }
  ];

  /* 幕级候选：每幕 top-3 + 无音乐基线（R-UI-10） */
  const BGM_CANDIDATES = [
    { act_id: 'A1', top: [{ id: 'bgm-low-tide', score: 0.91, reason: '能量弧贴合冷开场' }, { id: 'bgm-static-hush', score: 0.86, reason: '低频铺底' }, { id: 'bgm-neon-rain', score: 0.74, reason: '氛围接近' }] },
    { act_id: 'A2', top: [{ id: 'bgm-static-hush', score: 0.88, reason: '低调推进' }, { id: 'bgm-low-tide', score: 0.8, reason: '延续 A1' }, { id: 'bgm-afterglow', score: 0.7, reason: '留白' }] },
    { act_id: 'A3', top: [{ id: 'bgm-neon-rain', score: 0.93, reason: '冲突段能量抬升' }, { id: 'bgm-iron-heart', score: 0.85, reason: '张力强' }, { id: 'bgm-rising-line', score: 0.78, reason: '渐进' }] },
    { act_id: 'A4', top: [{ id: 'bgm-rising-line', score: 0.9, reason: '转折上扬' }, { id: 'bgm-neon-rain', score: 0.82, reason: '同族延续' }, { id: 'bgm-iron-heart', score: 0.76, reason: '硬切' }] },
    { act_id: 'A5', top: [{ id: 'bgm-iron-heart', score: 0.89, reason: '升级段推力' }, { id: 'bgm-rising-line', score: 0.84, reason: '继续抬升' }, { id: 'bgm-neon-rain', score: 0.71, reason: '保底' }] },
    { act_id: 'A6', top: [{ id: 'bgm-rising-line', score: 0.95, reason: '高潮峰值对齐' }, { id: 'bgm-iron-heart', score: 0.9, reason: '峰值高' }, { id: 'bgm-neon-rain', score: 0.8, reason: '节奏密' }] },
    { act_id: 'A7', top: [{ id: 'bgm-afterglow', score: 0.92, reason: '收束留白' }, { id: 'bgm-low-tide', score: 0.81, reason: '冷却' }, { id: 'bgm-static-hush', score: 0.68, reason: '尾音延长' }] }
  ];

  /* ── 审计发现 ── */
  const AUDIT = [
    { level: 'WARN', code: 'A02_SLOT', event_id: 'EP01.BGM.A3-01', message: 'A02 段化 in_s/out_s 未填（写回需人闸）', at: T(12, 20, 2) },
    { level: 'WARN', code: 'SLOT_STALE', event_id: 'EP01.VID.L005-01', message: '镜 L005 视频段候选早于最新首帧（陈旧 1 轮）', at: T(12, 40, 12) },
    { level: 'INFO', code: 'WAIVER', event_id: 'EP01.AUD.L009-01', message: '违禁词「血」已豁免，登记 Q-AUD-05', at: T(10, 45, 2) },
    { level: 'INFO', code: 'LEDGER', event_id: 'EP01.GEN.L001-02', message: '候选已被替代，父事件保留可查', at: T(11, 12, 18) },
    { level: 'INFO', code: 'TRASH', event_id: 'EP01.SEL.L007-01', message: '驳回候选已入 _trash/2026-12-14/', at: T(12, 3, 12) }
  ];

  /* ── 悬账（Q-*） ── */
  const SUSPENDED = [
    { id: 'Q-AUD-03', title: '屏6 交付段是否独立成屏（C-01）', opened_at: '2026-12-13', blocking_nodes: ['s9_compile'], owner: '产品', status: 'open' },
    { id: 'Q-AUD-05', title: '违禁词「血」豁免口径', opened_at: '2026-12-13', blocking_nodes: ['b2_profanity'], owner: '内容', status: 'open' },
    { id: 'Q-AUD-06', title: 'R-UI-02 原文缺失，健康面板定义待补', opened_at: '2026-12-14', blocking_nodes: [], owner: '产品', status: 'open' },
    { id: 'Q-AUD-07', title: '需求总数 21 还是 22（C-03）', opened_at: '2026-12-14', blocking_nodes: [], owner: '产品', status: 'open' },
    { id: 'Q-AUD-08', title: 'R-UI-12 与视觉体系是否同号（C-04）', opened_at: '2026-12-14', blocking_nodes: [], owner: '设计', status: 'open' }
  ];

  /* ── provider 健康 ── */
  const PROVIDERS = {
    console: { ok: true, label: '控制台', detail: 'console_server.py · 17920' },
    tela_app: { reachable: true, base_url: 'http://127.0.0.1:17860', latency_ms: 3, version: '0.5.19', label: 'Tela 主应用' },
    tela_mcp: { reachable: false, base_url: 'http://127.0.0.1:17890', degrade: 'DEGRADE_PASS', label: 'Tela MCP' },
    ffmpeg: { ok: true, exit_code: 0, first_line: 'ffmpeg version 7.0.1 Copyright (c) 2000-2024 the FFmpeg developers', label: 'ffmpeg' },
    contract_snapshot: { param_hash: 'sha1:9f3c1a7e', drift: 0, version: '0.5.19' }
  };

  /* ── 台词转写（屏1） ── */
  const TRANSCRIPT = [
    { t: 0.8, lens: 'L001', who: '旁白', text: '雨下了一整夜。' },
    { t: 5.6, lens: 'L002', who: '沈砚', text: '你确定是这里？' },
    { t: 11.2, lens: 'L003', who: '旁白', text: '巷口没有灯，只有水声。' },
    { t: 19.0, lens: 'L004', who: '林晚', text: '有人在看我们。' },
    { t: 28.6, lens: 'L005', who: '沈砚', text: '这条信息……是三年前发的。' },
    { t: 36.4, lens: 'L006', who: '林晚', text: '那就说明他一直在等。' }
  ];

  /* ── 分集稿正文（屏2，逐字不折叠） ── */
  const SCRIPT = [
    '# EP01 · 雨夜来客',
    '',
    '## 第一幕 · 冷开场钩',
    '雨点砸在车窗上，像有人用指节敲玻璃。',
    '沈砚没有开雨刷。他盯着巷口那盏坏掉的路灯，直到后座传来一声很轻的呼吸。',
    '「你确定是这里？」林晚问。',
    '他没有回答，只是把手机翻过来，屏幕朝下扣在腿上。',
    '',
    '## 第二幕 · 铺垫',
    '巷子比记忆里更窄。墙皮剥落的地方露出了旧砖，砖缝里长着细白的霉。',
    '沈砚走在前面，脚步很慢。他在数门牌。',
    '十七号。十九号。二十一号的门是虚掩的。',
    '林晚忽然停下：「有人在看我们。」',
    '他没有回头。「别停，继续走。」',
    '',
    '## 第三幕 · 冲突',
    '手机在口袋里震了一下。',
    '沈砚掏出来，屏幕上是一条三年前的短信——发送时间显示为 2023 年 11 月 4 日 02:17。',
    '「这条信息……是三年前发的。」他的声音很平。',
    '林晚接过手机，指尖有点抖：「那就说明他一直在等。」',
    '雨忽然大了。远处传来铁门被风撞上的声音，一下，又一下。',
    '',
    '## 第四幕 · 转折',
    '二十一号的门开了。',
    '门后没有人，只有一盏亮着的台灯，和桌上摊开的本子。',
    '本子的第一页写着一行字：你们来晚了三天。',
    '',
    '## 第五幕 · 升级',
    '沈砚翻到第二页。上面是他自己的笔迹。',
    '林晚退后半步，撞到了门框。「这不是你写的。」',
    '「我知道。」他说。',
    '',
    '## 第六幕 · 高潮',
    '楼上的地板响了一声。',
    '两个人同时抬头。天花板的水渍正在缓慢地扩大，像一张脸。',
    '',
    '## 第七幕 · 收束',
    '车灯从巷口扫过来，又退回去。',
    '沈砚合上本子，把它塞进外套内袋。',
    '「走。」',
    '他们没有回头。雨还在下。'
  ];

  /* ── 六拍结构表（屏2） ── */
  const BEATS = [
    { beat: 'B1', name: '钩子', range: '0–8s', goal: '雨夜 + 一条三年前的短信', tension: 3 },
    { beat: 'B2', name: '铺垫', range: '8–18s', goal: '巷口、门牌、被注视感', tension: 4 },
    { beat: 'B3', name: '第一次转折', range: '18–30s', goal: '短信时间戳异常', tension: 6 },
    { beat: 'B4', name: '升级', range: '30–42s', goal: '门开、无人、本子', tension: 7 },
    { beat: 'B5', name: '高潮', range: '42–64s', goal: '自己的笔迹 + 天花板水渍', tension: 9 },
    { beat: 'B6', name: '收束', range: '64–72s', goal: '车灯扫过、离开、雨未停', tension: 5 }
  ];

  /* ── 音色（屏3） ── */
  const VOICES = [
    { role: '沈砚', voice: 'male_calm_v3', cps: 4.6, segs: 9, note: '低音、克制' },
    { role: '林晚', voice: 'female_soft_v2', cps: 5.1, segs: 8, note: '气声偏多' },
    { role: '旁白', voice: 'narrator_neutral_v1', cps: 4.2, segs: 1, note: '匀速、无起伏' },
    { role: '路人', voice: 'male_rough_v1', cps: 4.8, segs: 2, note: '粗粝' },
    { role: '电话音', voice: 'phone_fx_v1', cps: 4.4, segs: 4, note: '带滤波' }
  ];

  /* ── 生成候选（屏4 g_select） ── */
  const CANDIDATES = {
    image: [
      { id: 'EP01.GEN.L005-01', lens: 'L005', thumb: 'gen/L005.png', faces: { composition: 4, consistency: 5, sharpness: 4, style: 5 }, note: '手机屏幕高光自然' },
      { id: 'EP01.GEN.L005-02', lens: 'L005', thumb: 'gen/L005_alt.png', faces: { composition: 3, consistency: 3, sharpness: 4, style: 4 }, note: '手指比例偏长' }
    ],
    video: [
      { id: 'EP01.VID.L005-01', lens: 'L005', thumb: 'vid/L005.mp4', faces: { composition: 4, consistency: 4, sharpness: 3, style: 4 }, note: '第 18 帧有轻微抖动' },
      { id: 'EP01.VID.L005-02', lens: 'L005', thumb: 'vid/L005_v2.mp4', faces: { composition: 5, consistency: 4, sharpness: 4, style: 5 }, note: '节奏更贴台词' }
    ]
  };

  /* ── 影响预演（L3，真源 GET /impact/{nid}） ── */
  function impact(nodeId) {
    const idx = NODES.findIndex((n) => n.id === nodeId);
    if (idx < 0) return null;
    const downstream = NODES.slice(idx + 1);
    const artifacts = downstream.reduce((s, n) => s + n.deliverables.length, 0);
    return {
      node_id: nodeId,
      downstream_count: downstream.length,
      downstream: downstream.map((n) => n.id),
      artifacts_affected: artifacts,
      recompute_cost: `${downstream.length} 节点 / ${artifacts} 产物`,
      source: 'compute()',
      stale_predicted: downstream.length
    };
  }

  /* ── 项目变体：切换项目时状态整体变化（证明「项目切换 → 8 屏重载」） ── */
  function nodesFor(projectId) {
    if (projectId === 'demo') return NODES;
    const clone = JSON.parse(JSON.stringify(NODES));
    if (projectId === 'demo2') {
      clone.forEach((n) => {
        if (n.id === 'b4_anchor') { n.state = 'done'; n.note = '第 1 轮补采成功'; }
        if (n.id === 'g_select') { n.state = 'done'; n.note = '已选定 L005–L008'; }
        if (n.id === 'g_video') { n.state = 'fail'; n.progress = null; n.note = 'CUDA OOM（重试 2/3）'; }
        if (n.id === 'g_probe') { n.state = 'idle'; n.up_bad = ['g_video']; }
        if (n.id === 'roots') { n.state = 'done'; n.note = '母题已确认'; }
        if (n.id === 's0_assemble') { n.state = 'done'; n.note = '装配完成'; n.up_bad = []; n.deliverables[0].exists = true; n.deliverables[0].bytes = 9120; }
      });
    }
    if (projectId === 'demo3') {
      clone.forEach((n) => {
        n.state = n.group === 'decompose' ? 'done' : 'idle';
        n.progress = null;
        n.note = n.group === 'decompose' ? '已拆解' : '未开始';
        n.up_bad = [];
        if (n.group !== 'decompose') n.deliverables.forEach((d) => { d.exists = false; d.bytes = null; d.mtime = null; });
      });
    }
    return clone;
  }

  return { NODES, PROJECTS, ACTS, CUTS, LEDGER, TRACKS, BGM_CANDIDATES, AUDIT, SUSPENDED, PROVIDERS, TRANSCRIPT, SCRIPT, BEATS, VOICES, CANDIDATES, impact, nodesFor };
})();
