#!/usr/bin/env python3
"""Add the in-game "Swap A/B and X/Y" row to a synced engine tree.

What it adds:

* `dm/ios/Sources/DmEnvPref.h` / `.m` (new) read and rewrite one `KEY=VALUE` line of the app's
  `Documents/env.txt`, the file `main.m` reads before the bundled `dm/env.txt`.
* `dm/ios/Sources/DmPadSwap.m` (new) holds the switch: `DM_PAD_SWAP_ABXY` (set at boot from either
  env file) plus the A/B, X/Y swap of a pressed-button mask.
* `dm/ios/Sources/DmGameMenu.h` declares the three functions for Swift and `DmGamepad.m`.
* `dm/ios/Sources/GameMenu.swift` puts the toggle in the in-game gear menu.
* `dm/ios/Sources/DmGamepad.m` applies it to every physical pad's face buttons as they are read, so
  tapping the row changes the buttons at once, with no restart.

These are anchor edits rather than a patch on purpose: `DmGamepad.m` is the file the NX2Apple queue
rewrites most (0009, 0011, 0012, 0020, 0021, 0041, 0050, 0080) and the one the Touch Controls Layout
Editor patch rewrites again, so a patch cut against one of those trees would miss the others. The three
anchors below are single lines that all of them keep; every edit is idempotent by marker, and a tree
that carries the work already is left untouched.
"""

from __future__ import annotations

import argparse
from pathlib import Path
import shutil
import sys

REPO_ROOT = Path(__file__).resolve().parents[1]
PATCH_DIR = REPO_ROOT / "patches/pad-swap"
ENV_PREF_DIR = REPO_ROOT / "patches/env-prefs"
SOURCES = "dm/ios/Sources"

# Shipped as files, copied into the tree: shared env.txt line editor + this feature's wrapper.
SOURCES_TO_COPY = {
    "DmEnvPref.h": ENV_PREF_DIR / "DmEnvPref.h",
    "DmEnvPref.m": ENV_PREF_DIR / "DmEnvPref.m",
    "DmPadSwap.m": PATCH_DIR / "DmPadSwap.m",
}

MARKERS = {
    f"{SOURCES}/DmEnvPref.m": "dm_env_pref_set_bool",
    f"{SOURCES}/DmPadSwap.m": "dm_pad_swap_abxy_set",
    f"{SOURCES}/DmGameMenu.h": "dm_pad_swap_abxy_state",
    f"{SOURCES}/GameMenu.swift": "Swap A/B and X/Y",
    f"{SOURCES}/DmGamepad.m": "dm_pad_swap_face(m)",
}

REQUIRED_FILES = (f"{SOURCES}/GameMenu.swift", f"{SOURCES}/DmGameMenu.h", f"{SOURCES}/DmGamepad.m")

HEADER_ANCHOR = "bool dm_setting_live(const char *env, const char *value);"
HEADER_DECLARATIONS = (
    "bool dm_pad_swap_abxy_state(void);   // DmPadSwap.m: a physical pad's face buttons follow its printed labels (DM_PAD_SWAP_ABXY=1)",
    "void dm_pad_swap_abxy_set(bool on);   // DmPadSwap.m: writes that choice to Documents/env.txt for the next launch too",
    "uint64_t dm_pad_swap_face(uint64_t m);   // DmPadSwap.m: A <-> B and X <-> Y in a pressed-button mask (DmGamepad.m)",
)

SWIFT_ANCHOR = "    // First, above the layout and the settings: it is the one mid-game action a player reaches for often"
SWIFT_BLOCK = """    // Which way a physical pad's face buttons are read. It applies to the button events that follow it (DmGamepad.m
    // reads dm_pad_swap_abxy_state() per event), and DmPadSwap.m writes DM_PAD_SWAP_ABXY to Documents/env.txt so the
    // next launch starts the same way.
    let swapABXY = UIAction(title: "Swap A/B and X/Y", state: dm_pad_swap_abxy_state() ? .on : .off) { _ in
        dm_pad_swap_abxy_set(!dm_pad_swap_abxy_state())
    }
    swapABXY.subtitle = dm_pad_swap_abxy_state() ? "On: the pad's own A, B, X and Y (Xbox-style pads)" : "Off: Switch layout, the bottom button is B"
    items.append(UIMenu(options: .displayInline, children: [swapABXY]))
"""

GAMEPAD_ANCHOR = "uint64_t m = dm_pad_face(g);"
GAMEPAD_LINE = "    if (!dm_pad_labelled(c) && dm_pad_swap_abxy_state()) m = dm_pad_swap_face(m);   // DM_PAD_SWAP_ABXY=1: the letters on the pad, not the Switch positions"


def brace_delta(path: Path) -> int:
    text = path.read_text(encoding="utf-8")
    return text.count("{") - text.count("}")


def verify_brace_delta(path: Path, expected: int) -> None:
    delta = brace_delta(path)
    if delta != expected:
        raise RuntimeError(f"Brace balance changed in {path}: expected {expected:+d}, now {delta:+d}")


def is_applied(engine_dir: Path) -> bool:
    for rel, marker in MARKERS.items():
        target = engine_dir / rel
        if not target.is_file() or marker not in target.read_text(encoding="utf-8", errors="replace"):
            return False
    return True


def anchors_present(engine_dir: Path) -> list[str]:
    """The anchor lines this tree is missing, exactly-once required."""
    missing: list[str] = []
    header = (engine_dir / f"{SOURCES}/DmGameMenu.h").read_text(encoding="utf-8", errors="replace").splitlines()
    swift = (engine_dir / f"{SOURCES}/GameMenu.swift").read_text(encoding="utf-8", errors="replace").splitlines()
    gamepad = (engine_dir / f"{SOURCES}/DmGamepad.m").read_text(encoding="utf-8", errors="replace").splitlines()
    if sum(1 for row in header if row.startswith(HEADER_ANCHOR)) != 1:
        missing.append(f"{SOURCES}/DmGameMenu.h: {HEADER_ANCHOR}")
    if sum(1 for row in swift if row == SWIFT_ANCHOR) != 1:
        missing.append(f"{SOURCES}/GameMenu.swift: {SWIFT_ANCHOR.strip()}")
    if sum(1 for row in gamepad if row.lstrip().startswith(GAMEPAD_ANCHOR)) != 1:
        missing.append(f"{SOURCES}/DmGamepad.m: {GAMEPAD_ANCHOR}")
    return missing


def verify_sources() -> None:
    for name, source in SOURCES_TO_COPY.items():
        if not source.is_file():
            raise RuntimeError(f"Bundled source not found: {source}")


def copy_sources(engine_dir: Path) -> None:
    verify_sources()
    for name, source in SOURCES_TO_COPY.items():
        target = engine_dir / SOURCES / name
        wanted = source.read_text(encoding="utf-8")
        if target.is_file() and target.read_text(encoding="utf-8", errors="replace") == wanted:
            continue
        shutil.copyfile(source, target)


def _insert_after(path: Path, anchor: str, lines: list[str]) -> None:
    rows = path.read_text(encoding="utf-8").splitlines(keepends=True)
    hits = [i for i, row in enumerate(rows) if row.lstrip().startswith(anchor)]
    if len(hits) != 1:
        raise RuntimeError(f"{path}: expected one line starting {anchor!r}, found {len(hits)}")
    rows[hits[0] + 1 : hits[0] + 1] = [line + "\n" for line in lines]
    path.write_text("".join(rows), encoding="utf-8")


def _insert_before(path: Path, anchor: str, block: str) -> None:
    rows = path.read_text(encoding="utf-8").splitlines(keepends=True)
    hits = [i for i, row in enumerate(rows) if row.rstrip("\n") == anchor]
    if len(hits) != 1:
        raise RuntimeError(f"{path}: expected one line equal to {anchor.strip()!r}, found {len(hits)}")
    rows[hits[0] : hits[0]] = [block]
    path.write_text("".join(rows), encoding="utf-8")


def apply_toggle(engine_dir: Path, check_only: bool = False) -> None:
    missing = [rel for rel in REQUIRED_FILES if not (engine_dir / rel).is_file()]
    if missing:
        raise RuntimeError(
            "Expected engine source file(s) missing: "
            + ", ".join(missing)
            + ". Sync the engine before adding the in-game controller swap."
        )
    if is_applied(engine_dir):
        print("In-game 'Swap A/B and X/Y' row is already applied (idempotent).")
        return

    absent = anchors_present(engine_dir)
    if absent:
        raise RuntimeError("Anchor line(s) not found exactly once, so the edit would be guesswork:\n  " + "\n  ".join(absent))

    if check_only:
        verify_sources()
        print("In-game 'Swap A/B and X/Y' row check passed (--check).")
        return

    before = {rel: brace_delta(engine_dir / rel) for rel in (f"{SOURCES}/DmGameMenu.h", f"{SOURCES}/GameMenu.swift", f"{SOURCES}/DmGamepad.m")}
    copy_sources(engine_dir)
    _insert_after(engine_dir / SOURCES / "DmGameMenu.h", HEADER_ANCHOR, list(HEADER_DECLARATIONS))
    _insert_before(engine_dir / SOURCES / "GameMenu.swift", SWIFT_ANCHOR, SWIFT_BLOCK)
    _insert_after(engine_dir / SOURCES / "DmGamepad.m", GAMEPAD_ANCHOR, [GAMEPAD_LINE])

    for rel, marker in MARKERS.items():
        target = engine_dir / rel
        if marker not in target.read_text(encoding="utf-8"):
            raise RuntimeError(f"Post-apply verification failed: marker {marker!r} missing in {rel}")
        if rel in before:
            verify_brace_delta(target, before[rel])
    print("Added the in-game 'Swap A/B and X/Y' row and its Documents/env.txt writer.")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--engine-dir", type=Path, default=Path.cwd(), help="Root of the synced engine tree containing dm/ios/Sources")
    parser.add_argument("--check", action="store_true", help="Verify the anchors and the shipped files without modifying anything")
    args = parser.parse_args(argv)
    try:
        apply_toggle(args.engine_dir.resolve(), check_only=args.check)
    except Exception as exc:
        print(f"::error::{exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
