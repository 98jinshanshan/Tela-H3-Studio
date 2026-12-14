# -*- coding: utf-8 -*-
"""曲库离线特征预处理 CLI（R-AUD-09）。

用法::

    python tools/gen_bgm_features.py --project demo
    python tools/gen_bgm_features.py --project demo --glob "assets/bgm/*.wav"
    python tools/gen_bgm_features.py --audio a.mp3 b.mp3 --out /tmp/features.json

产物写 ``data/<project>/features/bgm_features.json``；纯本地、零 GPU、不碰生成链。
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from recut import bgm_features, store  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="BGM 离线特征提取")
    parser.add_argument("--project", help="项目 ID（读取 data/<id>/assets/bgm）")
    parser.add_argument("--glob", default="assets/bgm/*", help="相对项目目录的素材通配")
    parser.add_argument("--audio", nargs="*", help="直接指定音频文件（绕过项目目录）")
    parser.add_argument("--out", help="输出路径（默认写到项目 features/bgm_features.json）")
    parser.add_argument("--bucket", type=float, default=bgm_features.DEFAULT_BUCKET_S)
    args = parser.parse_args(argv)

    if args.audio:
        files = [Path(p) for p in args.audio]
        out_path = Path(args.out) if args.out else Path("bgm_features.json")
    elif args.project:
        base = store.project_dir(args.project)
        files = sorted(base.glob(args.glob))
        out_path = Path(args.out) if args.out else base / "features" / "bgm_features.json"
    else:
        parser.error("需要 --project 或 --audio")

    if not files:
        print(f"[bgm_features] 没找到音频：{args.glob}", file=sys.stderr)
        return 2

    library = bgm_features.build_library(files, bucket_s=args.bucket)
    for track in library["tracks"]:
        src = Path(track["src"])
        if str(src).startswith(str(ROOT)):
            track["src"] = str(src.relative_to(ROOT))
    store.write_json_atomic(out_path, library)

    print(f"[bgm_features] {library['track_count']} ok / {library['failed_count']} failed -> {out_path}", flush=True)
    for failed in library["failed"]:
        print(f"  ! {failed['src']}: {failed['error']}", file=sys.stderr)
    return 0 if library["track_count"] else 1


if __name__ == "__main__":
    sys.exit(main())
