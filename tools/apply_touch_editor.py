#!/usr/bin/env python3
"""Apply the Touch Controls Layout Editor onto a synced engine tree.

Two editions of the editor ship side by side:

* ``nx2apple``       - one patch for the NX2Apple tree (``patches/nx2apple-touch-editor``).
* ``compat``         - one patch per source file of the iOS 16/17 & Metal 3 compat tree
                       (``patches/compat-touch-editor``): the shared ``DmPadEditor.h`` +
                       ``DmPadEditorRuntime.inc``, the Modern Metal 4 ``DmGamepad.m``/
                       ``DmGameMenu.h``/``GameMenu.swift`` host, the Classic 2D ``DmGamepad.m``
                       host, and the ``DmGamepad_legacy.inc`` host that the Metal 3 renderer of
                       the same tree compiles instead of ``DmGamepad.m``.

``--variant auto`` picks from the tree: a compat tree that swaps ``DmGamepad.m`` for
``DmGamepad_legacy.inc`` under the Metal 3 renderer gets both compat hosts, the Classic
edition gets its own, and everything else gets the NX2Apple patch.

Every patch is checked on its own markers, so a tree that already carries one half of the
work is topped up instead of being rejected. ``git apply --3way`` resolves routine upstream
context shifts without brittle whole-file SHA-256 locks.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from pathlib import Path
import subprocess
import sys

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_PATCH = REPO_ROOT / "patches/nx2apple-touch-editor/touch-controls-editor.patch"
COMPAT_PATCH_DIR = REPO_ROOT / "patches/compat-touch-editor"

COMPAT_SOURCES = "dm/ios/Sources"
COMPAT_SHARED = COMPAT_PATCH_DIR / "compat-shared.patch"
COMPAT_MODERN = COMPAT_PATCH_DIR / "compat-modern.patch"
COMPAT_CLASSIC = COMPAT_PATCH_DIR / "compat-classic.patch"
COMPAT_CLASSIC_MENU = COMPAT_PATCH_DIR / "compat-classic-menu.patch"
COMPAT_LEGACY_INC = COMPAT_PATCH_DIR / "compat-legacy-inc.patch"

# Files the Classic edition ships whole (no anchors to patch): the in-game Settings sheet and the small env.txt
# writer it shares with the pad. They are copied, so a future edit never depends on matching a patch context.
CLASSIC_SOURCES = {
    "dm/ios/Sources/DmPadSettings.h": COMPAT_PATCH_DIR / "DmPadSettings.h",
    "dm/ios/Sources/DmPadEnvPref.h": COMPAT_PATCH_DIR / "DmPadEnvPref.h",
    # The in-game menu itself: the Classic engine has no GameMenu.swift of its own, so both files arrive whole.
    "dm/ios/Sources/DmGameMenu.h": COMPAT_PATCH_DIR / "DmGameMenu.h",
    "dm/ios/Sources/GameMenu.swift": COMPAT_PATCH_DIR / "GameMenu.swift",
}

NX2APPLE_MARKERS = {
    "dm/ios/Sources/DmPadGeometry.h": "dm_pad_custom_encode",
    "dm/ios/Sources/DmGamepad.m": "dm_pad_edit_begin",
    "dm/ios/Sources/DmGameMenu.h": "dm_pad_edit_offered",
    "dm/ios/Sources/GameMenu.swift": "Edit Touch Layout",
}

# Kept for callers that imported the old single-variant names.
REQUIRED_MARKERS = NX2APPLE_MARKERS


@dataclass(frozen=True)
class Step:
    """One patch, its markers, and the files it needs to find in the tree."""

    patch: Path
    markers: dict[str, str]
    requires: tuple[str, ...] = ()

    def missing_requirements(self, engine_dir: Path) -> list[str]:
        return [rel for rel in self.requires if not (engine_dir / rel).is_file()]

    def applied(self, engine_dir: Path) -> bool:
        for rel, marker in self.markers.items():
            target = engine_dir / rel
            if not target.is_file():
                return False
            if marker not in target.read_text(encoding="utf-8", errors="replace"):
                return False
        return True


SHARED_STEP = Step(
    COMPAT_SHARED,
    {
        f"{COMPAT_SOURCES}/DmPadEditor.h": "DmPadEditState",
        f"{COMPAT_SOURCES}/DmPadEditorRuntime.inc": "padEditBeginUI",
    },
)
MODERN_STEP = Step(
    COMPAT_MODERN,
    {
        f"{COMPAT_SOURCES}/DmGamepad.m": "dm_pad_edit_offered",
        f"{COMPAT_SOURCES}/DmGameMenu.h": "dm_pad_edit_offered",
        f"{COMPAT_SOURCES}/GameMenu.swift": "Edit Touch Layout",
    },
    requires=(f"{COMPAT_SOURCES}/DmGamepad.m", f"{COMPAT_SOURCES}/DmGameMenu.h", f"{COMPAT_SOURCES}/GameMenu.swift"),
)
CLASSIC_STEP = Step(
    COMPAT_CLASSIC,
    {
        f"{COMPAT_SOURCES}/DmGamepad.m": "DmPadEditorRuntime.inc",
        f"{COMPAT_SOURCES}/DmPadSettings.h": "DmPadSettingsSheet",
        f"{COMPAT_SOURCES}/DmPadEnvPref.h": "dm_pad_env_set",
    },
    requires=(f"{COMPAT_SOURCES}/DmGamepad.m",),
)
LEGACY_INC_STEP = Step(
    COMPAT_LEGACY_INC,
    {f"{COMPAT_SOURCES}/DmGamepad_legacy.inc": "DmPadEditorRuntime.inc"},
    requires=(f"{COMPAT_SOURCES}/DmGamepad_legacy.inc",),
)

# The in-game menu's C side, applied after the editor: GameMenu.swift's callers (the pad's layout, the live
# settings, Quit) and the bridging header that lets Swift see them.
CLASSIC_MENU_STEP = Step(
    COMPAT_CLASSIC_MENU,
    {
        f"{COMPAT_SOURCES}/DmGamepad.m": "dm_pad_layout_offered",
        f"{COMPAT_SOURCES}/front_ios.m": "dm_setting_live",
        f"{COMPAT_SOURCES}/GameMenu.swift": "gameMenuModel",
        f"{COMPAT_SOURCES}/Launcher.swift": "gameMenuModel",
        f"{COMPAT_SOURCES}/LauncherSettings.swift": "func choose",
        f"{COMPAT_SOURCES}/DmIOS-Bridging-Header.h": "DmGameMenu.h",
    },
    requires=(f"{COMPAT_SOURCES}/DmGamepad.m", f"{COMPAT_SOURCES}/front_ios.m", f"{COMPAT_SOURCES}/GameMenu.swift"),
)

VARIANTS: dict[str, tuple[Step, ...]] = {
    # Both renderers of one compat tree compile a different host: Metal 4 uses DmGamepad.m,
    # the 16.1/17.0 Metal 3 renderer includes DmGamepad_legacy.inc from it.
    "compat": (SHARED_STEP, MODERN_STEP, LEGACY_INC_STEP),
    "compat-modern": (SHARED_STEP, MODERN_STEP),
    "compat-classic": (SHARED_STEP, CLASSIC_STEP, CLASSIC_MENU_STEP),
    "compat-legacy-inc": (SHARED_STEP, LEGACY_INC_STEP),
}


def brace_delta(path: Path) -> int:
    text = path.read_text(encoding="utf-8")
    return text.count("{") - text.count("}")


def verify_brace_balance(path: Path) -> None:
    delta = brace_delta(path)
    if delta != 0:
        raise RuntimeError(f"Unbalanced braces in {path}: {{={'+' if delta > 0 else ''}{delta}")


def verify_brace_delta(path: Path, expected: int) -> None:
    """`DmGamepad_legacy.inc` ships with a pre-existing imbalance; the patch must not add to it."""
    delta = brace_delta(path)
    if delta != expected:
        raise RuntimeError(
            f"Brace balance changed in {path}: was {'+' if expected > 0 else ''}{expected}, now {'+' if delta > 0 else ''}{delta}"
        )


def is_already_applied(engine_dir: Path, variant: str = "nx2apple") -> bool:
    if variant == "nx2apple":
        return all(
            (engine_dir / rel).is_file()
            and marker in (engine_dir / rel).read_text(encoding="utf-8", errors="replace")
            for rel, marker in NX2APPLE_MARKERS.items()
        )
    steps = VARIANTS.get(variant)
    if steps is None:
        raise RuntimeError(f"Unknown variant {variant!r}; expected one of {sorted(VARIANTS)} or 'nx2apple'")
    return all(step.applied(engine_dir) for step in steps)


def detect_variant(engine_dir: Path) -> str:
    """Pick the edition from the tree, so a workflow does not have to know it."""
    src = engine_dir / COMPAT_SOURCES
    gamepad = src / "DmGamepad.m"
    if not gamepad.is_file():
        raise RuntimeError(
            f"Expected {gamepad} in --engine-dir. "
            "Run `python3 tools/engine.py sync` (or download the engine) before applying the Touch Controls Layout Editor."
        )
    text = gamepad.read_text(encoding="utf-8", errors="replace")
    modern_renderer_switch = "DM_NVN_MODERN_RENDERER" in text
    if (src / "DmGamepad_legacy.inc").is_file() and modern_renderer_switch:
        return "compat"          # one tree, both hosts: Metal 4 in DmGamepad.m, Metal 3 in the .inc
    if modern_renderer_switch:
        return "compat-modern"
    # The Classic edition is the widmonstertony host: it always declares DmMenuButton and the pad editor. The menu
    # header is no longer a marker, because the Classic edition now carries the in-game menu too.
    legacy_host = "dm_pad_menu_takes" in text or "DmMenuButton" in text
    if legacy_host:
        return "compat-classic"
    if (src / "DmPadGeometry.h").is_file():
        return "nx2apple"
    return "compat-classic"


def _run(cmd: list[str], engine_dir: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, cwd=engine_dir, capture_output=True, text=True)


def _in_git_work_tree(engine_dir: Path) -> bool:
    """`git apply --3way` needs a repository (and the patch's blobs); plain apply does not."""
    res = _run(["git", "rev-parse", "--is-inside-work-tree"], engine_dir)
    return res.returncode == 0 and res.stdout.strip() == "true"


def _apply_exact_or_three_way(engine_dir: Path, patch: Path) -> None:
    """Plain `git apply` first: it is exact and works outside a repository.

    A synced engine tree is often not a checkout, so `--3way` is only a fallback for a tree
    that really is a repository and where the index blobs still exist.
    """
    check = _run(["git", "apply", "--check", str(patch)], engine_dir)
    if check.returncode == 0:
        res = _run(["git", "apply", "--whitespace=nowarn", str(patch)], engine_dir)
        if res.returncode != 0:
            raise RuntimeError(f"{patch.name} failed to apply to {engine_dir}:\n{(res.stderr or res.stdout).strip()}")
        return

    exact_detail = (check.stderr or check.stdout).strip()
    if _in_git_work_tree(engine_dir):
        three = _run(["git", "apply", "--3way", "--check", str(patch)], engine_dir)
        if three.returncode == 0:
            res = _run(["git", "apply", "--3way", "--whitespace=nowarn", str(patch)], engine_dir)
            if res.returncode == 0:
                return
            exact_detail = (res.stderr or res.stdout).strip()
        else:
            exact_detail += "\n" + (three.stderr or three.stdout).strip()
    raise RuntimeError(f"{patch.name} did not apply cleanly to {engine_dir}:\n{exact_detail}")


def apply_step(engine_dir: Path, step: Step, check_only: bool = False) -> bool:
    """Apply one patch. Returns False when it was already in place."""
    missing = step.missing_requirements(engine_dir)
    if missing:
        raise RuntimeError(
            "Expected engine source file(s) missing: "
            + ", ".join(missing)
            + ". Sync the engine before applying the Touch Controls Layout Editor."
        )
    if not step.patch.is_file():
        raise RuntimeError(f"Touch Controls Layout Editor patch not found: {step.patch}")
    if step.applied(engine_dir):
        print(f"  {step.patch.name}: already applied (idempotent).")
        return False

    if step.patch == COMPAT_CLASSIC:   # whole-file drops the Classic patch cannot carry
        for rel, src in CLASSIC_SOURCES.items():
            target = engine_dir / rel
            if src.is_file() and (not target.is_file() or target.read_text(encoding="utf-8", errors="replace") != src.read_text(encoding="utf-8")):
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(src.read_text(encoding="utf-8"), encoding="utf-8")
                print(f"  {rel}: copied from {src.name}.")

    before = {rel: brace_delta(engine_dir / rel) for rel in step.markers if (engine_dir / rel).is_file()}

    check = _run(["git", "apply", "--check", str(step.patch)], engine_dir)
    if check.returncode != 0 and not _in_git_work_tree(engine_dir):
        detail = (check.stderr or check.stdout).strip()
        raise RuntimeError(f"{step.patch.name} did not apply cleanly to {engine_dir}:\n{detail}")
    if check_only:
        if check.returncode == 0 or _in_git_work_tree(engine_dir):
            print(f"  {step.patch.name}: check passed (--check).")
            return False
    _apply_exact_or_three_way(engine_dir, step.patch)

    for rel, marker in step.markers.items():
        target = engine_dir / rel
        content = target.read_text(encoding="utf-8")
        if marker not in content:
            raise RuntimeError(f"Post-apply verification failed: marker {marker!r} missing in {rel}")
        verify_brace_delta(target, before.get(rel, 0))
    print(f"  {step.patch.name}: applied.")
    return True


def apply_patch(engine_dir: Path, patch_path: Path | None = None, check_only: bool = False, variant: str = "auto") -> None:
    """Apply the editor for `variant` (default: detect it from the tree)."""
    if patch_path is not None:
        # An explicit --patch keeps the original single-file entry point.
        step = Step(patch_path, NX2APPLE_MARKERS, (f"{COMPAT_SOURCES}/DmGamepad.m",))
        apply_step(engine_dir, step, check_only=check_only)
        _verify_tests(engine_dir)
        return

    if variant == "auto":
        variant = detect_variant(engine_dir)
        print(f"Touch Controls Layout Editor: detected variant {variant!r}.")
    if variant == "nx2apple":
        step = Step(DEFAULT_PATCH, NX2APPLE_MARKERS, (f"{COMPAT_SOURCES}/DmGamepad.m",))
        if step.applied(engine_dir):
            print("Touch Controls Layout Editor is already applied (idempotent).")
        else:
            apply_step(engine_dir, step, check_only=check_only)
    elif variant in VARIANTS:
        for step in VARIANTS[variant]:
            apply_step(engine_dir, step, check_only=check_only)
    else:
        raise RuntimeError(f"Unknown variant {variant!r}; expected 'auto', 'nx2apple' or one of {sorted(VARIANTS)}")

    if not check_only:
        _verify_tests(engine_dir)
        if variant == "compat-classic":
            verify_classic_host(engine_dir)
        print(f"Verified the Touch Controls Layout Editor across {COMPAT_SOURCES} ({variant}).")


CLASSIC_REQUIRED_INCLUDES = (
    "#include \"DmPadEditor.h\"",
    "#include \"DmPadSettings.h\"",
)
# Every symbol the cards and the sheet bring in that DmGamepad.m must see an include for before its interface.
CLASSIC_NEEDS = {
    "DmPadEditState": "DmPadEditor.h",
    "DmPadEditCard": "DmPadEditor.h",
    "DmPadMacroCard": "DmPadEditor.h",
    "DmPadSettingsSheet": "DmPadSettings.h",
}


def verify_classic_host(engine_dir: Path) -> None:
    """Compile-adjacent checks the marker scan cannot make.

    The Classic host is Objective-C: an include that arrives after the @interface, or a symbol the editor
    cards use but the host never includes, only fails on the macOS runner. These are cheap imitations of
    the two mistakes that actually bite: include order, and a whole-file drop the patch does not carry.
    """
    sources = engine_dir / COMPAT_SOURCES
    host = sources / "DmGamepad.m"
    text = host.read_text(encoding="utf-8", errors="replace")
    interface = text.find("@interface DmGamepad : UIView")
    if interface < 0:
        raise RuntimeError(f"{host} no longer declares @interface DmGamepad")
    for inc in CLASSIC_REQUIRED_INCLUDES:
        at = text.find(inc)
        if at < 0:
            raise RuntimeError(f"{host}: missing {inc}")
        if at > interface:
            raise RuntimeError(f"{host}: {inc} must come before @interface DmGamepad (it is at offset {at}, the interface at {interface})")
    for symbol, header in CLASSIC_NEEDS.items():
        if symbol not in text:
            raise RuntimeError(f"{host}: the host never references {symbol}; the {header} integration is incomplete")
    for rel in CLASSIC_SOURCES:
        target = engine_dir / rel
        if not target.is_file() or not target.read_text(encoding="utf-8", errors="replace").strip():
            raise RuntimeError(f"{target}: the Classic edition ships this file whole and it is missing or empty")
    editor = (sources / "DmPadEditor.h").read_text(encoding="utf-8", errors="replace")
    if "dm_edit_gap" not in editor:
        raise RuntimeError(f"{sources}/DmPadEditor.h: the card rows' flexible gap helper (dm_edit_gap) is gone")
    for button_title in ('@"Hide"',):
        if button_title not in editor:
            raise RuntimeError(f"{sources}/DmPadEditor.h: the collapse button title {button_title} is gone")
    # The Classic door is the gear between - and +, as on the other engines.
    for marker in ('gearshape.fill', 'padGearCenter'):
        if marker not in text:
            raise RuntimeError(f"{host}: the Settings gear ({marker}) is missing; the pad has no way into its settings")
    # A UIButton subview on the pad would eat the game's touches unless the host filters them.
    if 'hitTest:' not in text:
        raise RuntimeError(f"{host}: the gear needs -hitTest:withEvent: so it only takes touches in its own circle")
    # The sheet's panel takes its height from its body. A scroll view with no intrinsic height collapsed it to a
    # thin bar once; keep the panel anchored to its content and free of a nested scroll view.
    sheet = (sources / "DmPadSettings.h").read_text(encoding="utf-8", errors="replace")
    if "UIScrollView" in sheet:
        raise RuntimeError(f"{sources}/DmPadSettings.h: a scroll view with no height collapses the panel; size it from its body")
    for anchor in ("body.topAnchor constraintEqualToAnchor:_panel.topAnchor",
                   "body.bottomAnchor constraintEqualToAnchor:_panel.bottomAnchor"):
        if anchor not in sheet:
            raise RuntimeError(f"{sources}/DmPadSettings.h: the panel must be pinned to its body ({anchor} missing)")
    if "UIModalPresentationOverFullScreen" not in sheet:
        raise RuntimeError(f"{sources}/DmPadSettings.h: the sheet must not take the game's window")
    # The in-game menu: GameMenu.swift builds it, so every C symbol it calls has to exist on this engine's side, and
    # Swift can only see them through the bridging header. A missing one is a link error on the macOS runner.
    menu_swift = sources / "GameMenu.swift"
    if not menu_swift.is_file():
        raise RuntimeError(f"{menu_swift}: the in-game menu is missing; the gear would fall back to the settings sheet")
    bridging = (sources / "DmIOS-Bridging-Header.h").read_text(encoding="utf-8", errors="replace")
    for header in ("DmGameMenu.h",):
        if header not in bridging:
            raise RuntimeError(f"{sources}/DmIOS-Bridging-Header.h: {header} must be visible to Swift, or the menu cannot call the pad")
    hosting = {"DmGamepad.m": ("int dm_pad_layout(void)", "bool dm_pad_layout_offered(int", "void dm_pad_layout_set(int",
                               "void dm_gamepad_touch_feedback(bool", "gearshape.fill"),
               "front_ios.m": ("bool dm_setting_live(const char *env", "void *dm_quit_menu(void)")}
    for name, symbols in hosting.items():
        body = (sources / name).read_text(encoding="utf-8", errors="replace")
        for symbol in symbols:
            if symbol not in body:
                raise RuntimeError(f"{sources}/{name}: {symbol!r} is missing; GameMenu.swift calls it and would not link")
    if "gameMenuModel = model" not in (sources / "Launcher.swift").read_text(encoding="utf-8", errors="replace"):
        raise RuntimeError(f"{sources}/Launcher.swift: the launcher must hand its model to the in-game menu (gameMenuModel)")
    settings_swift = (sources / "LauncherSettings.swift").read_text(encoding="utf-8", errors="replace")
    for fn in ("func choose(_ s: Setting", "func offeredOptions("):
        if fn not in settings_swift:
            raise RuntimeError(f"{sources}/LauncherSettings.swift: {fn!r} is missing; the menu saves choices through it")
    # The editor is reached from the game menu. Shipping the menu without its "Edit Touch Layout" row silently
    # removes the only way in, which is exactly what happened once: the compat engine adds that row in
    # compat-modern.patch, which the Classic variant never applies.
    menu_text = (sources / "GameMenu.swift").read_text(encoding="utf-8", errors="replace")
    for need in ("Edit Touch Layout", "dm_pad_edit_begin()", "dm_pad_edit_offered()"):
        if need not in menu_text:
            raise RuntimeError(f"{sources}/GameMenu.swift: {need!r} is missing; the menu would offer no way into the Touch Controls Layout Editor")
    header = (sources / "DmGameMenu.h").read_text(encoding="utf-8", errors="replace")
    for need in ("bool dm_pad_edit_offered(void)", "void dm_pad_edit_begin(void)"):
        if need not in header:
            raise RuntimeError(f"{sources}/DmGameMenu.h: {need!r} is missing; GameMenu.swift calls it and would not link")


def _verify_tests(engine_dir: Path) -> None:
    test_file = engine_dir / "dm/ios/tests/pad_geometry/pad_geometry_check.m"
    if test_file.is_file():
        verify_brace_balance(test_file)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument(
        "--engine-dir",
        type=Path,
        default=Path.cwd(),
        help="Root of the synced engine tree containing dm/ios/Sources",
    )
    parser.add_argument(
        "--variant",
        default="auto",
        choices=["auto", "nx2apple", "compat", "compat-modern", "compat-classic", "compat-legacy-inc"],
        help="Which edition to apply (default: detect from the tree)",
    )
    parser.add_argument(
        "--patch",
        type=Path,
        default=None,
        help=f"Apply one specific patch instead of a variant (default NX2Apple: {DEFAULT_PATCH.name})",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Verify patch applicability without modifying files",
    )
    args = parser.parse_args(argv)
    try:
        apply_patch(args.engine_dir.resolve(), args.patch.resolve() if args.patch else None, check_only=args.check, variant=args.variant)
    except Exception as exc:
        print(f"::error::{exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
