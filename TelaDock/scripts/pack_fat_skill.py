# -*- coding: utf-8 -*-
"""Pack the tela-engine fat skill (TSK-1 S3 / 形态 B).

Builds dist/tela-engine-fat-skill-<version>.zip containing:

  tela-engine/
    SKILL.md  WORKFLOW.md          <- WorkBuddy thin shell + workflow
    scripts/tela.py                <- kernel CLI (stdlib only)
    assets/bundle.json             <- plugin/Dock version lock
    assets/teladock/               <- full TelaDock runtime (run_dock.py, dock/,
                                      plugins/, requirements-free subset)

Usage:
    py -3.11 scripts/pack_fat_skill.py [--out dist] [--skip-tests]
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import time
import zipfile
from pathlib import Path

DOCK_ROOT = Path(__file__).resolve().parents[1]
SKILL_SRC = DOCK_ROOT / "skills" / "tela-engine"
BUNDLE = SKILL_SRC / "assets" / "bundle.json"

EXCLUDE_DIRS = {
    "__pycache__", ".git", ".pytest_cache", "node_modules",
    "data", "dist", ".venv", "venv",
}
EXCLUDE_SUFFIX = (".pyc", ".pyo", ".log")


def _bundle() -> dict:
    return json.loads(BUNDLE.read_text(encoding="utf-8"))


def _plugin_versions() -> dict[str, str]:
    out: dict[str, str] = {}
    for manifest in sorted((DOCK_ROOT / "plugins").glob("*/plugin.json")):
        try:
            data = json.loads(manifest.read_text(encoding="utf-8"))
            out[str(data.get("id"))] = str(data.get("version"))
        except Exception:
            continue
    return out


def _check_bundle_lock(bundle: dict) -> list[str]:
    """Warn when assets/bundle.json plugin versions disagree with disk."""
    warnings: list[str] = []
    actual = _plugin_versions()
    for entry in bundle.get("plugins", []):
        pid = str(entry.get("id"))
        want = str(entry.get("version", "")).lstrip("^~")
        have = actual.get(pid)
        if have is None:
            warnings.append(f"plugin {pid} declared in bundle but missing on disk")
        elif want and have != want:
            warnings.append(f"plugin {pid}: bundle={want} disk={have}")
    return warnings


def _should_skip(path: Path) -> bool:
    parts = set(path.parts)
    if parts & EXCLUDE_DIRS:
        return True
    if path.suffix in EXCLUDE_SUFFIX:
        return True
    return False


def _copy_tree(src: Path, dst: Path) -> int:
    """Copy src -> dst skipping runtime junk; returns file count."""
    count = 0
    for path in sorted(src.rglob("*")):
        if _should_skip(path.relative_to(src)):
            continue
        rel = path.relative_to(src)
        target = dst / rel
        if path.is_dir():
            target.mkdir(parents=True, exist_ok=True)
        elif path.is_file():
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, target)
            count += 1
    return count


def run_tests() -> None:
    print("[pack] running contract tests (skippable with --skip-tests) ...")
    proc = subprocess.run(
        [sys.executable, "-m", "unittest", "discover", "-s", "tests", "-q"],
        cwd=str(DOCK_ROOT), capture_output=True, text=True,
    )
    tail = (proc.stdout or "")[-1500:] + (proc.stderr or "")[-1500:]
    if proc.returncode != 0:
        print("[pack] TESTS FAILED:\n" + tail)
        raise SystemExit(1)
    print("[pack] tests OK")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Pack the tela-engine fat skill")
    ap.add_argument("--out", default=str(DOCK_ROOT / "dist"), help="output directory")
    ap.add_argument("--skip-tests", action="store_true")
    args = ap.parse_args(argv)

    bundle = _bundle()
    version = str(bundle.get("skill_version", "0.1.0"))
    warnings = _check_bundle_lock(bundle)
    for w in warnings:
        print(f"[pack][warn] {w}")

    if not args.skip_tests:
        run_tests()

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d_%H%M%S")
    stage = out_dir / f"_stage_{stamp}"
    if stage.exists():
        shutil.rmtree(stage)
    skill_dir = stage / "tela-engine"

    # 1) kernel: SKILL.md / WORKFLOW.md / scripts / assets (bundle.json)
    (skill_dir / "scripts").mkdir(parents=True, exist_ok=True)
    (skill_dir / "assets").mkdir(parents=True, exist_ok=True)
    shutil.copy2(SKILL_SRC / "SKILL.md", skill_dir / "SKILL.md")
    shutil.copy2(SKILL_SRC / "WORKFLOW.md", skill_dir / "WORKFLOW.md")
    shutil.copy2(SKILL_SRC / "scripts" / "tela.py", skill_dir / "scripts" / "tela.py")
    shutil.copy2(BUNDLE, skill_dir / "assets" / "bundle.json")

    # 2) bundled runtime: TelaDock/ -> assets/teladock/
    n = _copy_tree(DOCK_ROOT, skill_dir / "assets" / "teladock")
    # drop our own pack outputs if they leaked in
    for leaked in (skill_dir / "assets" / "teladock" / "dist").glob("*"):
        if leaked.is_file():
            leaked.unlink()
    print(f"[pack] runtime files: {n}")

    # 3) zip
    zip_path = out_dir / f"tela-engine-fat-skill-{version}.zip"
    if zip_path.exists():
        zip_path.unlink()
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for path in sorted(stage.rglob("*")):
            if path.is_file():
                zf.write(path, path.relative_to(stage))
    shutil.rmtree(stage)

    size_mb = zip_path.stat().st_size / (1024 * 1024)
    print(f"[pack] {zip_path}  ({size_mb:.1f} MB)")
    print("[pack] done. Unzip anywhere; run `py -3.11 scripts/tela.py boot` to use.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
