# The classic export move (2026-12)

## What changed

`scripts/build_tonton_ios.py` in `widmonstertony/nxnative` exports the iOS 16/17 build from a
separate pin, `CLASSIC`, not from the track pin. That pin was frozen at **`b5ac83de`**, dated
**2026-11-07** — older than the 2026-11-23 track pin we had been tracking.

So for the whole life of the "Compat" build, `CLASSIC` decided everything the iPad actually ran,
and bumping the track pin changed almost nothing: comparing the classic export of `117bfe2b` and
`4bb2f47f` gave **zero** differences in compiled sources, and a single graphics fix
(`nvn_zero_image_runtime.h`) in the whole tree.

Moved to the track pin **`4bb2f47f`** (2026-12-11).

## Why the old pin existed

`classic_engine()` is a pile of exact-text overlays written against `b5ac83de`. Pointing `CLASSIC`
at a newer commit silently breaks the export, which is almost certainly why it stayed put.

Checking every overlay against `4bb2f47f`: **15 of 21 broke** — but only because **upstream had
already absorbed our changes**, not because the fixes were lost:

| Overlay | State at `4bb2f47f` |
|---|---|
| D16 depth-clear quantization | landed upstream |
| 2D-array image-atomic record + reflection | landed upstream |
| `DM_IOS_DEPLOYMENT_TARGET`-aware `gen_build.py` | landed upstream |
| Legacy-resource audit hook in `build_ipa.sh` | landed upstream |
| NUP support in `build_ipa_from_nsp.py` | landed upstream |
| Packaging hook (profile recording) | still needed |

So the export got **simpler**: only the packaging hook is overlaid now.

## What the editor does on the new tree

`4bb2f47f`'s classic tree ships its own in-game menu — `GameMenu.swift`, `DmGameMenu.h`, and the
`dm_pad_custom_*` / `dm_pad_tap_*` API. Copying our menu over it would delete upstream's Take
Screenshot, Touch controls, PrewarmUpload and settings sliders, and would not compile either:
our copy calls `dm_pad_layout_*` and pad-editor entry points that this `DmGamepad_legacy.inc`
does not export.

So `apply_touch_editor.py` grows a `compat-pin` variant:

* `compat-shared.patch` — the editor model and runtime, unchanged.
* `compat-pin-legacy-inc.patch` — the editor host, **regenerated** against the pin's
  `DmGamepad_legacy.inc`. The old `compat-legacy-inc.patch` only landed with fuzz 1 (two lines
  drifted around the panel declaration); this one applies strictly.
* `graft_editor_row()` — inserts the `Edit Touch Layout` row into the pin's own menu.
* `bridge_editor_api()` — defines `dm_pad_edit_offered` / `dm_pad_edit_begin` beside the pin's
  layout API and declares them in the bridging header so Swift can call them.

Upstream's menu and all of its features are kept.

## Verification

* export, `apply_pocket_upgrades`, `apply_touch_editor` — all clean, and idempotent on a second pass.
* the four renderer backports in `classic_renderer_fixes.py` still apply.
* `DM_LEGACY_TARGET` gate still accepts `a10x` / `m2`; the A12Z (Apple5) still takes the native
  layered path.
* `dm_pad_layout*` is untouched, and the editor's include order and brace balance are unchanged.
* **Not yet proven: an actual `xcodebuild`.** No macOS here. A device build is the remaining step.
