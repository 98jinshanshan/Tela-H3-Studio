# -*- coding: utf-8 -*-
"""下载 sfx-kit v1.0.0 的 CC0 WAV 到 gitignored 的 assets/sfx_kit/。

设计：
- 只下载索引里的 id，路径固定为 sounds/<category>/<id>.wav；
- 已存在且 sha256 一致 → 跳过；不一致 → 重新下载；
- 用 .part 临时文件，支持 Range 断点续传；下载后逐文件校验 sha256；
- --check 只报告，不写文件；缺素材时退出码 1，方便 CI/人工确认。

不会提交任何 WAV：assets/ 已在仓库 .gitignore 中排除。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_INDEX = ROOT / "docs/sfx_kit/sounds.index.json"
DEFAULT_DEST = ROOT / "assets" / "sfx_kit"
PIN_COMMIT = "71815349a59fd9aa157fd61fedb2ae8482c96f39"
RAW_BASE = f"https://raw.githubusercontent.com/wyzowl/sfx-kit/{PIN_COMMIT}/"


def load_entries(index_path: Path) -> List[Dict[str, Any]]:
    data = json.loads(Path(index_path).read_text(encoding="utf-8"))
    entries = data.get("entries")
    if not isinstance(entries, list) or not entries:
        raise SystemExit(f"索引没有 entries：{index_path}")
    return entries


def source_relpath(entry: Dict[str, Any]) -> str:
    return f"sounds/{entry['category']}/{entry['id']}.wav"


def source_url(entry: Dict[str, Any]) -> str:
    return RAW_BASE + urllib.parse.quote(source_relpath(entry), safe="/")


def dest_path(dest: Path, entry: Dict[str, Any]) -> Path:
    return Path(dest) / f"{entry['id']}.wav"


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def check_assets(entries: Iterable[Dict[str, Any]], dest: Path) -> Dict[str, Any]:
    present: List[str] = []
    missing: List[str] = []
    mismatch: List[str] = []
    for entry in entries:
        path = dest_path(dest, entry)
        if not path.is_file():
            missing.append(entry["id"])
            continue
        if sha256_file(path) == entry.get("sha256"):
            present.append(entry["id"])
        else:
            mismatch.append(entry["id"])
    return {
        "present": len(present),
        "missing": len(missing),
        "mismatch": len(mismatch),
        "present_ids": present,
        "missing_ids": missing,
        "mismatch_ids": mismatch,
    }


def _download_one(entry: Dict[str, Any], dest: Path, timeout: float) -> str:
    """返回 downloaded / verified / failed。"""
    target = dest_path(dest, entry)
    if target.is_file() and sha256_file(target) == entry.get("sha256"):
        return "verified"
    if target.is_file():
        target.unlink()

    part = target.with_suffix(target.suffix + ".part")
    offset = part.stat().st_size if part.is_file() else 0
    headers = {"User-Agent": "manju-recut-console-sfx-kit/1.0"}
    if offset:
        headers["Range"] = f"bytes={offset}-"
    request = urllib.request.Request(source_url(entry), headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            append = bool(offset and getattr(response, "status", 200) == 206)
            if not append and part.exists():
                part.unlink()
            with part.open("ab" if append else "wb") as handle:
                shutil.copyfileobj(response, handle)
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        return f"failed:{exc}"

    if sha256_file(part) != entry.get("sha256"):
        part.unlink(missing_ok=True)
        return "failed:sha256"
    target.parent.mkdir(parents=True, exist_ok=True)
    part.replace(target)
    return "downloaded"


def download_assets(entries: Iterable[Dict[str, Any]], dest: Path, timeout: float) -> Dict[str, Any]:
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    report = {"downloaded": 0, "verified": 0, "failed": 0, "errors": []}
    for entry in entries:
        status = _download_one(entry, dest, timeout)
        if status == "downloaded":
            report["downloaded"] += 1
            print(f"[ok] {entry['id']}")
        elif status == "verified":
            report["verified"] += 1
        else:
            report["failed"] += 1
            report["errors"].append({"id": entry["id"], "error": status.split(":", 1)[-1]})
            print(f"[fail] {entry['id']}: {status.split(':', 1)[-1]}", file=sys.stderr)
    return report


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="下载 sfx-kit v1.0.0 CC0 WAV（不入库）")
    parser.add_argument("--check", action="store_true", help="只校验已下载文件，不联网、不写入")
    parser.add_argument("--dest", default=str(DEFAULT_DEST), help="目标目录（默认 assets/sfx_kit）")
    parser.add_argument("--index", default=str(DEFAULT_INDEX), help="索引路径")
    parser.add_argument("--timeout", type=float, default=30.0, help="单文件超时秒数")
    args = parser.parse_args(argv)

    entries = load_entries(Path(args.index))
    dest = Path(args.dest)
    print(f"sfx-kit v1.0.0 commit={PIN_COMMIT} entries={len(entries)} dest={dest}")

    if args.check:
        report = check_assets(entries, dest)
        print(
            f"present={report['present']} missing={report['missing']} "
            f"mismatch={report['mismatch']}"
        )
        if report["missing"]:
            print("missing sample: " + ", ".join(report["missing_ids"][:5]))
        if report["mismatch"]:
            print("mismatch sample: " + ", ".join(report["mismatch_ids"][:5]))
        return 0 if not report["missing"] and not report["mismatch"] else 1

    report = download_assets(entries, dest, args.timeout)
    print(
        f"downloaded={report['downloaded']} verified={report['verified']} "
        f"failed={report['failed']}"
    )
    for item in report["errors"][:10]:
        print(f"  {item['id']}: {item['error']}", file=sys.stderr)
    return 0 if report["failed"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
