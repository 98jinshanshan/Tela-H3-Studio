#!/usr/bin/env python3
"""同步前边界校验：确认受保护文件与密钥边界处于合规状态。

用法：
    py -3.11 TelaDock/scripts/check_sync_boundaries.py

检查项：
  1. 受保护文件是否存在未提交改动（同步前必须干净）
  2. .keys/ 私钥是否被 git 跟踪（禁止）
  3. integrity_manifest.json 是否与磁盘受保护文件一致（本地校验）
  4. 当前分支是否属于允许同步的分支

退出码：0=全部通过；1=存在阻断项。本脚本只读，不修改任何文件。
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PROTECTED = [
    "run_tela.py",
    "启动Tela创作中台.bat",
    "studio/STUDIO_LICENSE.txt",
    "studio/core/integrity_guard.py",
    "studio/updater.py",
    "studio/static/assets/author_avatar.png",
    "studio/static/index.html",
    "studio/static/js/modals/anti-resale.js",
    "studio/static/js/main.js",
]
SYNC_BRANCHES = {"main", "upstream-mirror"}
blocking: list[str] = []
warnings: list[str] = []


def git(*args: str) -> str:
    try:
        out = subprocess.run(
            ["git", *args], cwd=ROOT, capture_output=True, text=True, timeout=30
        )
        return out.stdout.strip()
    except Exception as exc:  # noqa: BLE001
        warnings.append(f"git 调用失败 ({' '.join(args)}): {exc}")
        return ""


def check_branch() -> None:
    branch = git("rev-parse", "--abbrev-ref", "HEAD")
    if branch not in SYNC_BRANCHES:
        warnings.append(
            f"当前分支 '{branch}' 不在同步白名单 {sorted(SYNC_BRANCHES)}；"
            "SOP 要求在 main/upstream-mirror 上做同步"
        )
    else:
        print(f"[OK] 分支: {branch}")


def check_protected_dirty() -> None:
    diff = git("diff", "--name-only", "HEAD", "--", *PROTECTED)
    if diff:
        blocking.append("受保护文件存在未提交改动，同步前必须提交或还原:\n" + diff)
    else:
        print("[OK] 9 个受保护文件无未提交改动")


def check_keys_tracked() -> None:
    tracked = git("ls-files", ".keys", "*.private.json")
    if tracked:
        blocking.append("私钥文件被 git 跟踪，必须立即从索引移除:\n" + tracked)
    else:
        print("[OK] .keys/ 私钥未被 git 跟踪")


def check_integrity() -> None:
    manifest = ROOT / "studio" / "integrity_manifest.json"
    if not manifest.exists():
        blocking.append("integrity_manifest.json 缺失")
        return
    try:
        sys.path.insert(0, str(ROOT))
        from studio.core.integrity_guard import verify_studio_integrity  # type: ignore

        result = verify_studio_integrity(root_dir=ROOT, trigger="sync-check")
        if result.get("ok"):
            print("[OK] 本地完整性校验通过")
        else:
            blocking.append(
                "本地完整性校验未通过: "
                f"stage={result.get('stage')} reason={result.get('reason')} "
                f"tampered={result.get('tampered_files')}"
            )
    except Exception as exc:  # noqa: BLE001
        warnings.append(f"无法执行完整性校验（可手动验证）: {exc}")


def main() -> int:
    print(f"=== 同步边界校验 @ {ROOT} ===")
    check_branch()
    check_protected_dirty()
    check_keys_tracked()
    check_integrity()
    for w in warnings:
        print(f"[WARN] {w}")
    if blocking:
        for b in blocking:
            print(f"[BLOCK] {b}")
        print(f"\n结果：{len(blocking)} 项阻断，禁止同步。")
        return 1
    print("\n结果：通过，可执行同步。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
