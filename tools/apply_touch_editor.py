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
# The same editor host, rebased onto the classic export of the 4bb2f47f pin. The pin's
# DmGamepad_legacy.inc drifted two lines around the panel declaration, so the old patch only
# landed with fuzz; this one is regenerated against the pin and applies strictly.
COMPAT_PIN_LEGACY_INC = COMPAT_PATCH_DIR / "compat-pin-legacy-inc.patch"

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

# The classic export moved from b5ac83de to 4bb2f47f, and that tree ships its own in-game menu:
# GameMenu.swift, DmGameMenu.h and the dm_pad_custom_* / dm_pad_tap_* API. Copying our classic
# menu over it would discard upstream's work (Take Screenshot, Touch controls, PrewarmUpload, the
# settings sliders), and it would not compile either, because our copy calls dm_pad_layout_* and the
# pad editor C functions that upstream's DmGamepad does not have under those names.
#
# So on that tree we graft instead of replace: add the "Edit Touch Layout" row that our editor
# needs, and leave everything else upstream's. The row is inserted right after the Controls
# section's rows, which is where our own menu put it.
GRAFT_ROW_ANCHOR = """    if !placed && !controls.isEmpty { items.insert(UIMenu(options: .displayInline, children: controls), at: 0) }
"""
GRAFT_ROW_ADDITION = """    // Pocket Builder: open the Touch Controls Layout Editor (DmPadEditorRuntime.inc) from this menu.
    if dm_pad_edit_offered() {
        let editLayout = UIAction(title: "Edit Touch Layout") { _ in dm_pad_edit_begin() }
        let row = UIMenu(options: .displayInline, children: [editLayout])
        items.insert(row, at: min(1, items.count))
    }
"""


# The row calls two C functions the classic host used to get from compat-classic.patch (which edited the
# b5ac83de DmGamepad.m and does not apply to the pin's DmGamepad_legacy.inc). Define them beside the
# layout API the pin already exports, so GameMenu.swift and the bridging header see them.
EDIT_API_ANCHOR = """void dm_pad_layout_set(int layout) { if (dm_pad_layout_offered(layout)) [g_view setPadLayout:layout]; }
"""
EDIT_API_ADDITION = """
// Pocket Builder: the in-game menu's "Edit Touch Layout" row (GameMenu.swift, grafted above) opens the editor
// from here. Offered when the pad is on screen and not in Tap, where the editor has nothing to draw.
bool dm_pad_edit_offered(void) { return g_view != nil && [g_view padLayout] != 2; }
void dm_pad_edit_begin(void) { [g_view padEditBeginUI]; }
"""

# Upstream's menu drives the pad through nine C functions (DmGameMenu.h: scale, opacity, the per-group
# show/hide toggles, custom-offered / custom-changed / custom-reset). The modern DmGamepad.m branch
# defines them next to its own state; DmGamepad_legacy.inc -- the host this pin's 16.1/17.0 Metal 3
# build compiles -- never had them, so GameMenu.o fails the link with nine undefined symbols. Define
# them here: scale and opacity ride on the editor's saved DmPadEditState (the cards agree with the
# menu), the group toggles live in g_menu_show / DmPadShow (the key the modern branch uses).
MENU_HELPERS_ANCHOR = """@interface DmGamepad : UIView
"""
MENU_HELPERS_ADDITION = """// Pocket Builder: the in-game menu's Touch controls section (GameMenu.swift) hides groups of controls
// through the C API at the end of this file. The four slots are left stick, D-pad, right stick, L3 / R3.
static BOOL g_menu_show[4] = {YES, YES, YES, YES};
static BOOL g_menu_swap_face = NO;   // A/B and X/Y swapped on the touch diamond (the modern front's own key)
static BOOL menu_group_on(int g) { return g < 0 || g > 3 || g_menu_show[g]; }
static BOOL menu_hide_key(int b) {   // the D-pad's four directions and the L3 / R3 clicks
    if (b == B_LEFT || b == B_UP || b == B_RIGHT || b == B_DOWN) return !menu_group_on(1);
    if (b == B_LS || b == B_RS) return !menu_group_on(3);
    return NO;
}
static void menu_load_prefs(void) {
    static BOOL once; if (once) return; once = YES;
    NSArray *show = [NSUserDefaults.standardUserDefaults arrayForKey:@"DmPadShow"];
    if (show.count == 4) for (int i = 0; i < 4; i++) g_menu_show[i] = [show[i] intValue] != 0;
    g_menu_swap_face = [NSUserDefaults.standardUserDefaults boolForKey:@"DmPadSwapFace"];
}
static void menu_save_prefs(void) {
    NSMutableArray *a = [NSMutableArray arrayWithCapacity:4];
    for (int i = 0; i < 4; i++) [a addObject:@(g_menu_show[i] ? 1 : 0)];
    [NSUserDefaults.standardUserDefaults setObject:a forKey:@"DmPadShow"];
}
@interface DmGamepad : UIView
"""

LAYOUT_HOOK_ANCHOR = """    for (int b = 0; b < B_N; b++) _key[b].hidden = _tap || (fullOnly(b) && !_full);
    _ring.hidden = _knob.hidden = _tap;
"""
LAYOUT_HOOK_ADDITION = """    for (int b = 0; b < B_N; b++) _key[b].hidden = _tap || (fullOnly(b) && !_full) || menu_hide_key(b);
    _ring.hidden = _knob.hidden = _tap || !menu_group_on(0);
"""

# The modern front swaps A/B and X/Y with one XOR in its facePos (DmGamepad.m: "Switch positions <->
# Xbox positions"). The legacy facePos keeps each key's own editor item after the geometry lookup, so
# the XOR belongs in that lookup alone: the labels and the fired bits travel with their keys.
FACE_SWAP_ANCHOR = """    dm_face_offset offset = dm_face_layout_offset(&_faceLayout, (unsigned)b);
"""
FACE_SWAP_ADDITION = """    dm_face_offset offset = dm_face_layout_offset(&_faceLayout, (unsigned)(g_menu_swap_face ? b ^ 1 : b));   // B_A<->B_B, B_X<->B_Y: Switch positions <-> Xbox positions
"""

# The C side calls applyLayout (the layer visibility pass); the class defines it but its @interface
# did not declare it for callers outside the implementation.
INTERFACE_DECL_ANCHOR = """- (void)padEditGeometryChanged;
"""
INTERFACE_DECL_ADDITION = """- (void)padEditGeometryChanged;
- (void)applyLayout;
"""

MENU_API_ADDITION = """
// Pocket Builder: the in-game menu's "Touch controls" rows (GameMenu.swift, DmGameMenu.h). Scale and
// opacity ride on the editor's saved state so the cards and the menu agree; the group toggles are the
// g_menu_show slots above and DmPadShow in NSUserDefaults (the modern front's own key).
int dm_pad_scale(void) { menu_load_prefs(); return g_view ? (int)([g_view padEditState].scale * 100 + 0.5) : 100; }
void dm_pad_scale_set(int pct) {
    if (!g_view || pct < 40 || pct > 400) return;
    [[g_view padEditState] setScale:pct / 100.0];
    [[g_view padEditState] save];
    [g_view padEditGeometryChanged];
}
int dm_pad_opacity(void) { menu_load_prefs(); return g_view ? (int)([g_view padEditState].opacity * 100 + 0.5) : 100; }
void dm_pad_opacity_set(int pct) {
    if (!g_view || pct < 15 || pct > 100) return;
    [[g_view padEditState] setOpacity:pct / 100.0];
    [[g_view padEditState] save];
    [g_view padEditApplyOpacity];
}
bool dm_pad_control_shown(int control) { menu_load_prefs(); return menu_group_on(control); }
void dm_pad_control_set(int control, bool on) {
    if (control < 0 || control > 3) return;
    menu_load_prefs();
    if (g_menu_show[control] == (BOOL)on) return;
    g_menu_show[control] = on;
    menu_save_prefs();
    [g_view applyLayout];
}
bool dm_pad_tap(void) { return g_view && [g_view padLayout] == 2; }
bool dm_pad_tap_offered(void) { return dm_opmode() == 0; }
void dm_pad_tap_set(bool on) { if (g_view) [g_view setPadLayout:(on ? 2 : 0)]; }
bool dm_pad_swap_face(void) { menu_load_prefs(); return g_menu_swap_face; }
void dm_pad_swap_face_set(bool on) {
    menu_load_prefs();
    if (g_menu_swap_face == (BOOL)on) return;
    g_menu_swap_face = on;
    if (on) [NSUserDefaults.standardUserDefaults setBool:YES forKey:@"DmPadSwapFace"];
    else [NSUserDefaults.standardUserDefaults removeObjectForKey:@"DmPadSwapFace"];
    if (g_view) [g_view padEditGeometryChanged];
}
bool dm_pad_custom_offered(void) { return dm_pad_edit_offered(); }
bool dm_pad_custom_changed(void) {
    menu_load_prefs();
    if (g_menu_swap_face) return YES;
    for (int i = 0; i < 4; i++) if (!g_menu_show[i]) return YES;
    return g_view && [[g_view padEditState] hasEdits];
}
void dm_pad_custom_reset(void) {
    menu_load_prefs();
    for (int i = 0; i < 4; i++) g_menu_show[i] = YES;
    g_menu_swap_face = NO;
    for (NSString *k in @[@"DmPadShow", @"DmPadSwapFace"]) [NSUserDefaults.standardUserDefaults removeObjectForKey:k];
    if (g_view) {
        DmPadEditState *state = [g_view padEditState];
        [state resetAll:YES];
        [state setScale:1];
        [state setOpacity:1];
        [state save];
        [g_view applyLayout];
        [g_view padEditApplyOpacity];
        [g_view padEditGeometryChanged];
    }
}
"""

BRIDGE_ANCHOR = """#import "DmGameMenu.h"
"""
BRIDGE_ADDITION = """#import "DmGameMenu.h"
// Pocket Builder: the Touch Controls Layout Editor's entry points (DmGamepad_legacy.inc), called by the
// grafted "Edit Touch Layout" row in GameMenu.swift.
bool dm_pad_edit_offered(void);
void dm_pad_edit_begin(void);
"""


def bridge_editor_api(engine_dir: Path) -> list[str]:
    """Export the editor entry points and the menu's pad API from the classic host; let Swift see them."""
    done: list[str] = []
    inc = engine_dir / COMPAT_SOURCES / "DmGamepad_legacy.inc"
    if inc.is_file():
        text = inc.read_text(encoding="utf-8")
        if "dm_pad_edit_begin" not in text:
            if text.count(EDIT_API_ANCHOR) != 1:
                raise RuntimeError(f"pad layout API moved in {inc}: cannot place the editor entry points")
            text = text.replace(EDIT_API_ANCHOR, EDIT_API_ANCHOR + EDIT_API_ADDITION, 1)
            done.append("DmGamepad_legacy.inc")
        if "dm_pad_custom_reset" not in text:
            # The menu API: the group-toggle state above the class, the two visibility hooks in
            # applyLayout, the diamond swap in facePos, the applyLayout declaration for the C
            # callers, then the fourteen functions the menu calls.
            for anchor, addition, what in (
                (MENU_HELPERS_ANCHOR, MENU_HELPERS_ADDITION, "the menu group toggles"),
                (LAYOUT_HOOK_ANCHOR, LAYOUT_HOOK_ADDITION, "the applyLayout visibility hooks"),
                (FACE_SWAP_ANCHOR, FACE_SWAP_ADDITION, "the facePos swap-face hook"),
                (INTERFACE_DECL_ANCHOR, INTERFACE_DECL_ADDITION, "the applyLayout declaration"),
                (EDIT_API_ANCHOR + EDIT_API_ADDITION, EDIT_API_ANCHOR + EDIT_API_ADDITION + MENU_API_ADDITION, "the menu pad API"),
            ):
                if text.count(anchor) != 1:
                    raise RuntimeError(f"{what} cannot be placed in {inc}: the anchor moved")
                text = text.replace(anchor, addition, 1)
            if not done:
                done.append("DmGamepad_legacy.inc")
        inc.write_text(text, encoding="utf-8")
    header = engine_dir / COMPAT_SOURCES / "DmIOS-Bridging-Header.h"
    if header.is_file():
        text = header.read_text(encoding="utf-8")
        if "dm_pad_edit_begin" not in text:
            if text.count(BRIDGE_ANCHOR) != 1:
                raise RuntimeError(f"bridging header anchor moved in {header}")
            header.write_text(text.replace(BRIDGE_ANCHOR, BRIDGE_ADDITION), encoding="utf-8")
            done.append("DmIOS-Bridging-Header.h")
    return done


def graft_editor_row(engine_dir: Path) -> bool:
    """Add our "Edit Touch Layout" row to the pin's own GameMenu.swift. True when it is there."""
    menu = engine_dir / COMPAT_SOURCES / "GameMenu.swift"
    if not menu.is_file():
        return False
    text = menu.read_text(encoding="utf-8")
    if "Edit Touch Layout" in text:
        return True
    if text.count(GRAFT_ROW_ANCHOR) != 1:
        return False
    menu.write_text(text.replace(GRAFT_ROW_ANCHOR, GRAFT_ROW_ANCHOR + GRAFT_ROW_ADDITION), encoding="utf-8")
    return True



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
PIN_LEGACY_INC_STEP = Step(
    COMPAT_PIN_LEGACY_INC,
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
    # The engine pin from 4bb2f47f on: one tree that ships upstream's own in-game menu and both pad
    # hosts (DmGamepad.m for Metal 4, DmGamepad_legacy.inc for Metal 3). Our editor lands on the legacy
    # host and its row is grafted into upstream's menu, which is kept as it is.
    "compat-pin": (SHARED_STEP, PIN_LEGACY_INC_STEP),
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
        # The pin's own classic export ships its in-game menu (GameMenu.swift + DmGameMenu.h) and the
        # dm_pad_custom_* API. There our editor must graft into that menu, not replace it.
        if (src / "GameMenu.swift").is_file() and "dm_pad_custom_offered" in (src / "DmGameMenu.h").read_text(encoding="utf-8", errors="replace"):
            return "compat-pin"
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
    if check_only:
        # A plain `git apply --check` is the exact test. It used to be skipped for a tree that is a
        # git checkout, because `--3way` can still resolve a drifted patch there, but that made
        # `--check` answer "passed" for a patch that does not apply at all -- which is exactly the
        # state NX2Apple's editor was in after upstream replaced dm_pad_layout_*. So: exact check
        # first, and a `--3way` check only as the fallback a real apply would use.
        if check.returncode == 0:
            print(f"  {step.patch.name}: check passed (--check).")
            return False
        three = _run(["git", "apply", "--3way", "--check", str(step.patch)], engine_dir) if _in_git_work_tree(engine_dir) else check
        if three.returncode == 0:
            print(f"  {step.patch.name}: check passed (--3way).")
            return False
        detail = (three.stderr or three.stdout or check.stderr or check.stdout).strip()
        raise RuntimeError(f"{step.patch.name} did not apply cleanly to {engine_dir}:\n{detail}")
    if check.returncode != 0 and not _in_git_work_tree(engine_dir):
        detail = (check.stderr or check.stdout).strip()
        raise RuntimeError(f"{step.patch.name} did not apply cleanly to {engine_dir}:\n{detail}")
    _apply_exact_or_three_way(engine_dir, step.patch)

    for rel, marker in step.markers.items():
        target = engine_dir / rel
        content = target.read_text(encoding="utf-8")
        if marker not in content:
            raise RuntimeError(f"Post-apply verification failed: marker {marker!r} missing in {rel}")
        verify_brace_delta(target, before.get(rel, 0))
    print(f"  {step.patch.name}: applied.")
    return True


def graft_settings_sheet(engine_dir: Path) -> list[str]:
    """The pad's one button and its one panel (variant compat-pin).

    The layout pill at the top centre is the pad's only button: a tap opens DmPadSettings.h's sheet --
    the 2D / 3D / Tap choice, the pad's size and opacity, and Edit Touch Layout together -- and a long
    press still opens the editor directly. The panel's whole files arrive as copies (they have no patch
    anchors to match), and three wiring points are anchored insertions into DmGamepad_legacy.inc.
    Returns the names of whatever this pass changed (empty on the idempotent second pass).
    """
    sources = engine_dir / COMPAT_SOURCES
    changed: list[str] = []
    for name in ("DmPadEnvPref.h", "DmPadSettings.h"):   # the sheet needs the env.txt reader beside it
        src = COMPAT_PATCH_DIR / name
        dst = sources / name
        if src.is_file() and (not dst.is_file() or dst.read_text(encoding="utf-8", errors="replace") != src.read_text(encoding="utf-8")):
            dst.write_text(src.read_text(encoding="utf-8"), encoding="utf-8")
            changed.append(name)
    inc = sources / "DmGamepad_legacy.inc"
    text = inc.read_text(encoding="utf-8", errors="replace")

    def splice(anchor: str, addition: str, tag: str) -> None:
        nonlocal text
        if addition.strip() in text:
            return   # already grafted
        if text.count(anchor) != 1:
            raise RuntimeError(
                f"Could not graft {tag} into {inc.name}: anchor {anchor!r} is missing or ambiguous."
            )
        text = text.replace(anchor, anchor + addition, 1)
        changed.append(tag)

    splice(
        '#include "DmPadEditor.h"',
        '\n#include "DmPadEnvPref.h"\n#include "DmPadSettings.h"',
        "the panel's includes",
    )
    splice(
        "    BOOL _padSwapLong;",
        "\n    DmPadSettingsSheet *_padSettings;   // the one panel behind the pad's one button",
        "the panel's ivar",
    )
    splice(
        "// ---- Touch ----",
        """// ---- The pad's one button and its one panel (DmPadSettings.h) ----
// A tap on the layout pill at the top centre opens this sheet: the 2D / 3D / Tap choice, the pad's
// size and opacity, and Edit Touch Layout in one place, so no second button and no separate settings
// screen are needed. A long press on the same pill still opens the editor directly.
- (void)padEditOpenSettings {
    if (_tap || _padOff || _padEditing) return;
    [self reset];   // no key stays held behind the panel
    UIViewController *host = self.window.rootViewController;
    if (!host || host.presentedViewController) return;
    int layout = pad_force_full() ? 1 : _tap ? 2 : _full ? 1 : 0;
    DmPadEditState *st = [self padEditState];
    DmPadSettingsSheet *sheet = [[DmPadSettingsSheet alloc] initWithLayout:layout tapAvailable:(dm_opmode() == 0)
                                                                   opacity:st.opacity scale:st.scale
                                                                opacityMin:DM_PAD_OPACITY_MIN
                                                                  scaleMin:DM_PAD_SCALE_MIN scaleMax:DM_PAD_SCALE_MAX];
    __weak DmGamepad *weak = self;
    sheet.onLayout = ^(int l) {
        DmGamepad *s = weak; if (s) [s setPadLayout:l];   // applied at once and saved for the next start
    };
    sheet.onEditLayout = ^ {
        DmGamepad *s = weak; if (!s) return;
        [s padEditCloseSettings];
        dispatch_after(dispatch_time(DISPATCH_TIME_NOW, (int64_t)(0.25 * NSEC_PER_SEC)), dispatch_get_main_queue(), ^{
            DmGamepad *t = weak; if (t && !t->_padEditing) [t padEditBeginUI];
        });
    };
    sheet.onOpacity = ^(CGFloat v) {
        DmGamepad *s = weak; if (!s) return;
        DmPadEditState *state = [s padEditState];
        state.opacity = fmax(DM_PAD_OPACITY_MIN, fmin(1, v));
        [state save];
        [s padEditApplyOpacity];
    };
    sheet.onScale = ^(CGFloat v) {   // the whole pad, exactly as the editor card's "All Size" slider
        DmGamepad *s = weak; if (!s) return;
        DmPadEditState *state = [s padEditState];
        state.scale = fmax(DM_PAD_SCALE_MIN, fmin(DM_PAD_SCALE_MAX, v));
        [state save];
        [s padEditGeometryChanged];
    };
    sheet.onClose = ^{
        DmGamepad *s = weak; if (s) [s padEditCloseSettings];
    };
    _padSettings = sheet;
    [host presentViewController:sheet animated:YES completion:nil];
    LOG("front end: in-game settings opened");
}
- (void)padEditCloseSettings {
    DmPadSettingsSheet *sheet = _padSettings;
    _padSettings = nil;
    [sheet dismissViewControllerAnimated:YES completion:nil];
}

// ---- Touch ----""",
        "the panel's open/close",
    )
    inc.write_text(text, encoding="utf-8")
    return changed


def _apply_pin_grafts(engine_dir: Path) -> None:
    """Put the editor's row into the pin's own menu and export its entry points (variant compat-pin)."""
    if not graft_editor_row(engine_dir):
        raise RuntimeError(
            "Could not graft the 'Edit Touch Layout' row into the pin's GameMenu.swift: "
            "the controls anchor moved. Update GRAFT_ROW_ANCHOR in tools/apply_touch_editor.py."
        )
    bridged = bridge_editor_api(engine_dir)
    panel = graft_settings_sheet(engine_dir)
    # An empty list on a second pass means they are already there, which is the idempotent case.
    inc = engine_dir / COMPAT_SOURCES / "DmGamepad_legacy.inc"
    header = engine_dir / COMPAT_SOURCES / "DmIOS-Bridging-Header.h"
    for path in (inc, header):
        if path.is_file() and "dm_pad_edit_begin" not in path.read_text(encoding="utf-8", errors="replace"):
            raise RuntimeError(f"Could not export the editor entry points into {path.name}.")
    sheet_src = engine_dir / COMPAT_SOURCES / "DmPadSettings.h"
    if not sheet_src.is_file() or "DmPadSettingsSheet" not in sheet_src.read_text(encoding="utf-8", errors="replace"):
        raise RuntimeError("Could not place DmPadSettings.h (the pad's one panel) into dm/ios/Sources.")
    where = ", ".join(bridged) if bridged else "already exported"
    panel_where = ", ".join(panel) if panel else "already grafted"
    print(f"  grafted the 'Edit Touch Layout' row into GameMenu.swift; entry points: {where}; pad panel: {panel_where}.")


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
        if variant == "compat-pin" and not check_only:
            _apply_pin_grafts(engine_dir)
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
