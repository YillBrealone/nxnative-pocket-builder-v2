#!/usr/bin/env python3
"""Add the in-game "Skip the start screen next time" row to a synced engine tree.

What it adds:

* `dm/ios/Sources/DmEnvPref.h` / `.m` (new) read and rewrite one `KEY=VALUE` line of the app's
  `Documents/env.txt`, the file `main.m` reads before the bundled `dm/env.txt`.
* `dm/ios/Sources/DmLauncherPref.m` (new) is the thin `DM_LAUNCHER` wrapper over it, so the settings
  screen can be switched off and on from the row.
* `dm/ios/Sources/DmGameMenu.h` declares the two C functions for Swift.
* `dm/ios/Sources/GameMenu.swift` puts the toggle in the in-game gear menu.

Two patch editions ship side by side, because the NX2Apple queue rewrites `GameMenu.swift` and
`DmGameMenu.h` before our step runs (patches 0012, 0039, 0040, 0083 there), so the surrounding
context differs from the plain `seedds/nxnative` tree:

* ``standard``  - `patches/launcher-toggle/standard.patch`, the seedds/nxnative tree (Standard build).
* ``nx2apple``  - `patches/launcher-toggle/nx2apple.patch`, the same files after the NX2Apple queue.

``--variant auto`` picks from the tree (the NX2Apple queue's Amiibo submenu is the tell). The new
`.m` files are copied from `patches/env-prefs` and `patches/launcher-toggle` and are shared by both editions,
and `project.yml` lists `Sources` as a folder, so xcodegen compiles the new file without an edit.

Every marker is checked on its own, so a tree that already carries the work is left alone instead of
being rejected. If both patches drift out of context (an upstream rebase), the same three edits are
applied by anchor instead, so the row still lands; `git apply` stays the first choice because it
keeps the result a reviewable, reversible diff.
"""

from __future__ import annotations

import argparse
from pathlib import Path
import shutil
import subprocess
import sys

REPO_ROOT = Path(__file__).resolve().parents[1]
PATCH_DIR = REPO_ROOT / "patches/launcher-toggle"
DEFAULT_PATCH = PATCH_DIR / "standard.patch"
SOURCE_FILE = PATCH_DIR / "DmLauncherPref.m"
ENV_PREF_DIR = REPO_ROOT / "patches/env-prefs"

# Shipped as files, copied into the tree: the shared env.txt line editor and this feature's wrapper.
SOURCES_TO_COPY = {
    "DmEnvPref.h": ENV_PREF_DIR / "DmEnvPref.h",
    "DmEnvPref.m": ENV_PREF_DIR / "DmEnvPref.m",
    "DmLauncherPref.m": SOURCE_FILE,
}
SOURCES = "dm/ios/Sources"

EDITIONS: dict[str, Path] = {
    "standard": PATCH_DIR / "standard.patch",
    "nx2apple": PATCH_DIR / "nx2apple.patch",
}

REQUIRED_MARKERS = {
    f"{SOURCES}/DmEnvPref.m": "dm_env_pref_set_bool",
    f"{SOURCES}/DmLauncherPref.m": "dm_launcher_skip_set",
    f"{SOURCES}/DmGameMenu.h": "dm_launcher_skip_state",
    f"{SOURCES}/GameMenu.swift": "Skip the start screen next time",
}

REQUIRED_FILES = (f"{SOURCES}/GameMenu.swift", f"{SOURCES}/DmGameMenu.h")

# The NX2Apple queue's Amiibo picker (patch 0083) is the only place `amiiboSubmenu` lives.
NX2APPLE_TELL = "amiiboSubmenu"

HEADER_ANCHOR = "bool dm_setting_live(const char *env, const char *value);"
HEADER_DECLARATIONS = (
    "bool dm_launcher_skip_state(void);   // DmLauncherPref.m: whether the next start goes straight into the game (DM_LAUNCHER=0)",
    "void dm_launcher_skip_set(bool skip);   // DmLauncherPref.m: writes that choice to Documents/env.txt, where the next start reads it",
)
SWIFT_ANCHOR = "    // First, above the layout and the settings: it is the one mid-game action a player reaches for often"
SWIFT_BLOCK = """    // The start screen on or off for the next launch. It is the one launcher choice that cannot wait for the settings screen: a player
    // who skipped it could not reach that screen to undo it (DmLauncherPref.m writes DM_LAUNCHER to Documents/env.txt).
    let skipStartScreen = UIAction(title: "Skip the start screen next time", state: dm_launcher_skip_state() ? .on : .off) { _ in
        dm_launcher_skip_set(!dm_launcher_skip_state())
    }
    skipStartScreen.subtitle = dm_launcher_skip_state() ? "On: the game starts at once (from the next launch)" : "Off: the settings screen shows first (from the next launch)"
    items.append(UIMenu(options: .displayInline, children: [skipStartScreen]))
"""


def brace_delta(path: Path) -> int:
    text = path.read_text(encoding="utf-8")
    return text.count("{") - text.count("}")


def verify_brace_delta(path: Path, expected: int) -> None:
    delta = brace_delta(path)
    if delta != expected:
        raise RuntimeError(f"Brace balance changed in {path}: expected {expected:+d}, now {delta:+d}")


def is_applied(engine_dir: Path) -> bool:
    for rel, marker in REQUIRED_MARKERS.items():
        target = engine_dir / rel
        if not target.is_file() or marker not in target.read_text(encoding="utf-8", errors="replace"):
            return False
    return True


def detect_variant(engine_dir: Path) -> str:
    """The NX2Apple queue's rewrite of GameMenu.swift adds the Amiibo submenu; the plain tree has none."""
    swift = (engine_dir / f"{SOURCES}/GameMenu.swift").read_text(encoding="utf-8", errors="replace")
    return "nx2apple" if NX2APPLE_TELL in swift else "standard"


def _run(cmd: list[str], engine_dir: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, cwd=engine_dir, capture_output=True, text=True)


def _in_git_work_tree(engine_dir: Path) -> bool:
    res = _run(["git", "rev-parse", "--is-inside-work-tree"], engine_dir)
    return res.returncode == 0 and res.stdout.strip() == "true"


def _patch_applies(engine_dir: Path, patch: Path) -> tuple[bool, str]:
    check = _run(["git", "apply", "--check", str(patch)], engine_dir)
    if check.returncode == 0:
        return True, ""
    detail = (check.stderr or check.stdout).strip()
    if _in_git_work_tree(engine_dir):
        three = _run(["git", "apply", "--3way", "--check", str(patch)], engine_dir)
        if three.returncode == 0:
            return True, ""
        detail += "\n" + (three.stderr or three.stdout).strip()
    return False, detail


def _apply(engine_dir: Path, patch: Path) -> None:
    """Plain `git apply` first (it works outside a checkout), `--3way` only as a fallback."""
    check = _run(["git", "apply", "--check", str(patch)], engine_dir)
    if check.returncode == 0:
        res = _run(["git", "apply", "--whitespace=nowarn", str(patch)], engine_dir)
        if res.returncode != 0:
            raise RuntimeError(f"{patch.name} failed to apply to {engine_dir}:\n{(res.stderr or res.stdout).strip()}")
        return
    if _in_git_work_tree(engine_dir):
        res = _run(["git", "apply", "--3way", "--whitespace=nowarn", str(patch)], engine_dir)
        if res.returncode == 0:
            return
        raise RuntimeError(f"{patch.name} failed to apply to {engine_dir}:\n{(res.stderr or res.stdout).strip()}")
    raise RuntimeError(f"{patch.name} did not apply cleanly to {engine_dir}:\n{(check.stderr or check.stdout).strip()}")


def ensure_source_file(engine_dir: Path, check_only: bool) -> bool:
    """Copy the shared env.txt editor and the wrapper in; true when every file is already there byte for byte."""
    complete = True
    for name, source in SOURCES_TO_COPY.items():
        if not source.is_file():
            raise RuntimeError(f"Bundled source not found: {source}")
        target = engine_dir / SOURCES / name
        wanted = source.read_text(encoding="utf-8")
        if target.is_file() and target.read_text(encoding="utf-8", errors="replace") == wanted:
            continue
        complete = False
        if not check_only:
            shutil.copyfile(source, target)
    return complete


def _insert_after(path: Path, anchor: str, lines: list[str]) -> None:
    text = path.read_text(encoding="utf-8")
    rows = text.splitlines(keepends=True)
    hits = [i for i, row in enumerate(rows) if row.startswith(anchor)]
    if len(hits) != 1:
        raise RuntimeError(f"{path}: expected one line starting {anchor!r}, found {len(hits)}")
    rows[hits[0] + 1 : hits[0] + 1] = [line + "\n" for line in lines]
    path.write_text("".join(rows), encoding="utf-8")


def _insert_before(path: Path, anchor: str, block: str) -> None:
    text = path.read_text(encoding="utf-8")
    rows = text.splitlines(keepends=True)
    hits = [i for i, row in enumerate(rows) if row.rstrip("\n") == anchor]
    if len(hits) != 1:
        raise RuntimeError(f"{path}: expected one line equal to {anchor.strip()!r}, found {len(hits)}")
    rows[hits[0] : hits[0]] = [block]
    path.write_text("".join(rows), encoding="utf-8")


def anchors_present(engine_dir: Path) -> bool:
    """True when both anchor lines the fallback needs are in the tree, exactly once each."""
    header = engine_dir / f"{SOURCES}/DmGameMenu.h"
    swift = engine_dir / f"{SOURCES}/GameMenu.swift"
    header_rows = header.read_text(encoding="utf-8", errors="replace").splitlines()
    swift_rows = swift.read_text(encoding="utf-8", errors="replace").splitlines()
    return (
        sum(1 for row in header_rows if row.startswith(HEADER_ANCHOR)) == 1
        and sum(1 for row in swift_rows if row == SWIFT_ANCHOR) == 1
    )


def anchor_edit(engine_dir: Path) -> None:
    """The same edits the patches carry, made by anchor, for a tree whose context drifted."""
    _insert_after(engine_dir / f"{SOURCES}/DmGameMenu.h", HEADER_ANCHOR, list(HEADER_DECLARATIONS))
    _insert_before(engine_dir / f"{SOURCES}/GameMenu.swift", SWIFT_ANCHOR, SWIFT_BLOCK)


def apply_patch(
    engine_dir: Path,
    patch_path: Path | None = None,
    check_only: bool = False,
    variant: str = "auto",
) -> None:
    missing = [rel for rel in REQUIRED_FILES if not (engine_dir / rel).is_file()]
    if missing:
        raise RuntimeError(
            "Expected engine source file(s) missing: "
            + ", ".join(missing)
            + ". Sync the engine before adding the in-game launcher toggle."
        )
    for source in SOURCES_TO_COPY.values():
        if not source.is_file():
            raise RuntimeError(f"Shared launcher toggle source not found: {source}")
    if is_applied(engine_dir):
        print("In-game launcher toggle is already applied (idempotent).")
        return

    if patch_path is not None:
        editions = [("custom", patch_path)]
    elif variant != "auto":
        if variant not in EDITIONS:
            raise RuntimeError(f"Unknown variant {variant!r}; expected one of {sorted(EDITIONS)} or 'auto'")
        editions = [(variant, EDITIONS[variant])]
    else:
        detected = detect_variant(engine_dir)
        editions = [(detected, EDITIONS[detected])]
        other = "standard" if detected == "nx2apple" else "nx2apple"
        editions.append((other, EDITIONS[other]))

    first_detail = ""
    chosen: tuple[str, Path] | None = None
    for name, patch in editions:
        if not patch.is_file():
            raise RuntimeError(f"Launcher toggle patch not found: {patch}")
        ok, detail = _patch_applies(engine_dir, patch)
        if ok:
            chosen = (name, patch)
            break
        first_detail += f"\n[{name}] {detail}"
    if chosen is None:
        first_detail = first_detail.strip()

    if check_only:
        if chosen is not None:
            print(f"In-game launcher toggle patch check passed ({chosen[0]} edition).")
            return
        if anchors_present(engine_dir):
            # The anchor edit would still land the row when the run happens.
            print("In-game launcher toggle: patches drifted out of context; the anchor edit would apply it.")
            return
        raise RuntimeError(f"No launcher toggle patch applies to {engine_dir}:\n{first_detail}")

    before = {rel: brace_delta(engine_dir / rel) for rel in REQUIRED_FILES}
    if chosen is None and not anchors_present(engine_dir):
        raise RuntimeError(
            f"No launcher toggle patch applies to {engine_dir}, and the anchor lines the fallback needs are missing:\n{first_detail}"
        )
    ensure_source_file(engine_dir, check_only=False)
    if chosen is not None:
        _apply(engine_dir, chosen[1])
        print(f"Applied the {chosen[0]} edition of the in-game launcher toggle patch.")
    else:
        anchor_edit(engine_dir)
        # Expected when the tree carries further edits to these two files (the Touch Controls Layout Editor
        # rewrites both), and when DmGamepad.m-level features ran first: the anchors are checked, so the row
        # lands the same way. Not a warning, and nothing to re-cut.
        print("GameMenu.swift/DmGameMenu.h carry other edits in this tree, so the row was added by anchor edit.")
        print(f"(Patch detail: {first_detail.splitlines()[0] if first_detail else 'none'})")

    for rel, marker in REQUIRED_MARKERS.items():
        target = engine_dir / rel
        content = target.read_text(encoding="utf-8")
        if marker not in content:
            raise RuntimeError(f"Post-apply verification failed: marker {marker!r} missing in {rel}")
        if rel in before:
            verify_brace_delta(target, before[rel])
    print("Added the in-game 'Skip the start screen next time' row and its env.txt writer.")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--engine-dir", type=Path, default=Path.cwd(), help="Root of the synced engine tree containing dm/ios/Sources")
    parser.add_argument("--patch", type=Path, default=None, help="Apply this patch instead of the bundled editions")
    parser.add_argument("--variant", choices=["auto", "standard", "nx2apple"], default="auto", help="Which edition to use (default: read the tree)")
    parser.add_argument("--check", action="store_true", help="Verify patch applicability without modifying files")
    args = parser.parse_args(argv)
    patch = args.patch.resolve() if args.patch else None
    try:
        apply_patch(args.engine_dir.resolve(), patch, check_only=args.check, variant=args.variant)
    except Exception as exc:
        print(f"::error::{exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
