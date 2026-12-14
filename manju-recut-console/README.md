# manju-recut-console（漫剧重剪控制台 · 只读）

从 2026-12-14 那次 Trae 会话（"漫剧重剪 / manju-recut"）里**不依赖真实生图/生视频的部分**
隔离出来的本地控制台：时间轴只读聚合、曲库离线特征（R-AUD-09）、幕级 BGM 入点建议、
卡点音效 A04 事件表、A02 v2 schema 门禁，以及一个可看的时间轴页面。

## 与仓库其余部分（Tela-H3-Studio）的边界

| 维度 | 约定 |
|---|---|
| 代码依赖 | 只在 `third_party/tela_studio/launcher.py` 借用了根目录 `run_tela.py` 的两个纯函数（UTF-8 stdio、空闲端口），来源见 [docs/BORROWED.md](docs/BORROWED.md) |
| 第三方依赖 | **零**：只用 Python 标准库 + `ffmpeg`（仅特征提取时解码音频） |
| 运行时耦合 | 只通过 HTTP 访问 Tela：`/api/queue`、`/api/queue/pause`、`/api/task/cancel`；Tela 不在线时返回 `DEGRADE_PASS` |
| 数据 | 全部落在本目录 `data/<project>/`；不读写根目录的 `studio_config.json`、`outputs/`、`models/` |
| 反向影响 | 根目录 `studio/`、`tools/`、`tests/` 不 import 本目录任何模块；本目录也不 import 它们 |
| 引擎 | 不派发生成任务、不申请显存、不改 tela 引擎 |

## 本地启动

```bash
cd manju-recut-console
python3 console_server.py --port 17920 --no-browser
# 浏览器打开 http://127.0.0.1:17920/
```

重造演示数据与特征（可重跑、产物确定）：

```bash
python3 tools/make_demo_project.py                 # data/demo/*.json + 合成床乐
python3 tools/gen_bgm_features.py --project demo   # R-AUD-09 → features/bgm_features.json
```

> 根目录 `.gitignore` 的 `assets/` 规则会排除 `data/demo/assets/`，因此演示用的合成床乐
> （`bed_a.wav` / `bed_b.wav`）不入库；它们由 `make_demo_project.py` 确定性再生成。
> 已入库的 `features/bgm_features.json` 是这两首的特征结果，所以只读页面不跑脚本也能用。

跑测试：

```bash
python3 -m unittest discover -s tests -p "test_*.py"
```

## 目录

```
manju-recut-console/
├── console_server.py   标准库 HTTP：9 个 GET（全只读）+ 2 个 POST（仅 Tela 透传）
├── recut/
│   ├── store.py        路径解析 / 原子写 / mtime 快照（路径穿越防线）
│   ├── timeline.py     屏 6 聚合 + 镜槽四态 + at/target→V01 落点解析
│   ├── bgm_features.py R-AUD-09：能量弧 / 测速（抗倍频）/ 拍点 / 结构边界
│   ├── bgm_match.py    幕级滑窗相关 + 结构吸附 + 拍格锚定 + top3/无音乐基线
│   ├── sfx_place.py    A04：六类映射 + 峰值补偿 + 峰值对拍 + 稀疏化
│   ├── schema.py       A02 v2 写入门（in_s/out_s 必填）
│   └── tela_bridge.py  Tela 队列只读桥（含降级）
├── web/                屏 6 单页前端
├── tools/              make_demo_project.py、gen_bgm_features.py
├── tests/              71 条 unittest（含只读性 mtime 断言）
├── data/demo/          演示项目（14 剪段 / 12 镜 / 7 幕 / 3 条 BGM 段）
├── third_party/tela_studio/  借用片段（含来源行号）
└── docs/               ARCHITECTURE / BORROWED / AUDIO_TRACKS / S1_DECISIONS
```

## 已实现 / 未实现

已实现：9 轨时间轴、四态判据、落点诚实留空、曲库特征、幕级入点建议、A04 卡点放置、
A02 v2 校验、Tela 队列降级桥。

未实现（刻意不做）：写回通道（拖拽改段/段级重铺，属 J-b/J-c 需人闸）、真实 CLAP/Essentia
特征、hook 试听播放器、A03 原片裁床替换流水线、V2A 接入、多集矩阵与审计权限。
