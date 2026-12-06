#!/usr/bin/env python3
"""Apply the Touch Controls Layout Editor patch onto a synced NX2Apple tree.

Expects `dm/ios/Sources/DmGamepad.m` to exist in `--engine-dir` (default: cwd).
Uses `git apply --3way` so routine upstream context shifts in NX2Apple resolve
cleanly without brittle whole-file SHA-256 locks.
"""

from __future__ import annotations

import argparse
from pathlib import Path
import subprocess
import sys

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_PATCH = REPO_ROOT / "patches/nx2apple-touch-editor/touch-controls-editor.patch"

REQUIRED_MARKERS = {
    "dm/ios/Sources/DmPadGeometry.h": "dm_pad_custom_encode",
    "dm/ios/Sources/DmGamepad.m": "dm_pad_edit_begin",
    "dm/ios/Sources/DmGameMenu.h": "dm_pad_edit_offered",
    "dm/ios/Sources/GameMenu.swift": "Edit Touch Layout",
}


def verify_brace_balance(path: Path) -> None:
    text = path.read_text(encoding="utf-8")
    opens = text.count("{")
    closes = text.count("}")
    if opens != closes:
        raise RuntimeError(f"Unbalanced braces in {path}: {{={opens} != }}={closes}")


def is_already_applied(engine_dir: Path) -> bool:
    for rel, marker in REQUIRED_MARKERS.items():
        target = engine_dir / rel
        if not target.is_file():
            return False
        if marker not in target.read_text(encoding="utf-8", errors="replace"):
            return False
    return True


def apply_patch(engine_dir: Path, patch_path: Path, check_only: bool = False) -> None:
    if not patch_path.is_file():
        raise RuntimeError(f"Touch Controls Editor patch not found: {patch_path}")
    for rel in REQUIRED_MARKERS:
        target = engine_dir / rel
        if not target.is_file():
            raise RuntimeError(
                f"Expected NX2Apple source file missing: {target}. "
                "Run `python3 tools/engine.py sync` before applying the Touch Controls Editor."
            )

    if is_already_applied(engine_dir):
        print("Touch Controls Layout Editor is already applied (idempotent).")
        return

    check_cmd = ["git", "apply", "--3way", "--check", str(patch_path)]
    res = subprocess.run(check_cmd, cwd=engine_dir, capture_output=True, text=True)
    if res.returncode != 0:
        detail = (res.stderr or res.stdout).strip()
        raise RuntimeError(
            f"Touch Controls Layout Editor patch did not apply cleanly to {engine_dir}:\n{detail}"
        )

    if check_only:
        print("Touch Controls Layout Editor patch check passed (--check).")
        return

    apply_cmd = ["git", "apply", "--3way", "--whitespace=nowarn", str(patch_path)]
    subprocess.run(apply_cmd, cwd=engine_dir, check=True)

    for rel, marker in REQUIRED_MARKERS.items():
        target = engine_dir / rel
        content = target.read_text(encoding="utf-8")
        if marker not in content:
            raise RuntimeError(f"Post-apply verification failed: marker {marker!r} missing in {rel}")
        verify_brace_balance(target)

    test_file = engine_dir / "dm/ios/tests/pad_geometry/pad_geometry_check.m"
    if test_file.is_file():
        verify_brace_balance(test_file)

    print("Applied and verified Touch Controls Layout Editor across dm/ios/Sources and pad_geometry tests.")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--engine-dir",
        type=Path,
        default=Path.cwd(),
        help="Root of the synced NX2Apple source tree containing dm/ios/Sources",
    )
    parser.add_argument(
        "--patch",
        type=Path,
        default=DEFAULT_PATCH,
        help="Path to touch-controls-editor.patch",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Verify patch applicability without modifying files",
    )
    args = parser.parse_args(argv)
    try:
        apply_patch(args.engine_dir.resolve(), args.patch.resolve(), check_only=args.check)
    except Exception as exc:
        print(f"::error::{exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
