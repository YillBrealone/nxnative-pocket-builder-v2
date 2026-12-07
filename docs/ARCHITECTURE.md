# Architecture Overview (`nxnative-pocket-builder-v2`)

## Design Goals

1. **Modular, Syncable Engine Workflows**: Instead of embedding 4,400+ lines of inline Python and whole-file SHA-256 source locks inside one monolithic YAML file, `v2` separates the three upstream NxNative engine tracks into clean ~300-line workflows backed by reusable Python tools under `tools/` and Git-format patches under `patches/`; the Touch Controls Layout Editor rides along as a patch set rather than a workflow of its own.
2. **Upstream-Safe Patching**: Pocket Builder host upgrades (`tools/apply_pocket_upgrades.py`) and the Touch Controls Layout Editor (`tools/apply_touch_editor.py` + `git apply --3way`) validate structural post-conditions (brace parity, required C/Swift symbols, `py_compile`, and zero literal Han characters in host UI sources) rather than brittle whole-file SHA-256 hashes, allowing daily upstream commits to land cleanly.
3. **Zero-Cost Linux Static Gate (`Preflight L0`)**: Every push and pull request runs `tools/preflight.py` on `ubuntu-24.04` in seconds without consuming `xcode-27` macOS runner minutes or requiring game secrets.
4. **Controlled Upstream Tracking**: `tools/track_upstream.py` and `.github/workflows/track-upstreams.yml` inspect live upstream HEADs, verify patch compatibility on candidate pins, and open manual-review pull requests (`upstream/<track>-<slot>`), never auto-merging.

---

## Repository Layout

```text
.github/
  pull_request_template.md
  workflows/
    nx2apple-ipa-builder.yml           # Primary Metal 4 builder (LNPANDY/NX2Apple + Touch Controls Layout Editor, on by default)
    nxnative-standard-ipa-builder.yml  # Pure upstream seedds/nxnative builder
    nxnative-compat-ipa-builder.yml    # iOS/iPadOS 16.1, 17.0 (Classic Metal 3 + BC fallback) & 26.0 builder
    preflight.yml                      # Linux L0 static validator
    track-upstreams.yml                # Daily / manual candidate PR opener for upstream engine pins
docs/
  ARCHITECTURE.md
  MIGRATION.md
  MULTIPLAYER.md                       # LAN play (local wireless), mesh-VPN play over the internet, and the Compat track's limits
manifests/
  engines.json                         # Canonical 40-char SHA pins for all 3 tracks and their builder workflows
patches/
  nx2apple-touch-editor/
    touch-controls-editor.patch        # Full-index 3-way Git patch for DmPadGeometry.h, DmGamepad.m, DmGameMenu.h, GameMenu.swift & tests
  compat-touch-editor/
    DmPadEditor.h                      # The editor's model, cards and layout state (shared by every compat host)
    DmPadEditorRuntime.inc             # The editor's runtime: draw, drag, cards, macros, persistence (included by each host)
    compat-shared.patch                # Adds the two files above to dm/ios/Sources
    compat-modern.patch                # iOS 26 Metal 4 host: DmGamepad.m, DmGameMenu.h, GameMenu.swift
    compat-classic.patch               # Classic 2D host: its own DmGamepad.m
    compat-legacy-inc.patch            # iOS 16.1/17.0 Metal 3 host: DmGamepad_legacy.inc
tools/
  apply_pocket_upgrades.py             # Cross-engine EFAULT retry fix, 100% English host UI localization, stick tuning & separate-RomFS hook
  apply_touch_editor.py                # Variant-aware installer & brace/marker verifier for the Touch Controls Layout Editor (nx2apple | compat | compat-classic | auto)
  ci_helpers.py                        # Toolchain smoke checks, deterministic shader cache hashing, GoFile upload, IPA inspection & log redaction
  preflight.py                         # L0 static validator (manifest/workflow parity, pinned Action SHAs, secret/key hygiene)
  prepare_packages.py                  # Parallel download, archive extraction (RAR/ZIP/7z), NSZ decompression, NCA Title ID probe & IPA naming
  track_upstream.py                    # Upstream GitHub HEAD resolver and manifest/workflow pin updater
README.md
TROUBLESHOOTING.md
```

---

## Engine Tracks & Toolchain Alignment

All 3 builder workflows run on GitHub's `xcode-27` image with `DEVELOPER_DIR=/Applications/Xcode_27.2.app/Contents/Developer` and `.NET 10.0.x`:

1. **`nx2apple` (`LNPANDY/NX2Apple@main`)**
   - Synced via `python tools/engine.py sync` onto its pinned `seedds/nxnative` base (`.upstream-ref`) plus the NX2Apple patch queue.
   - Supports the ported **Touch Controls Layout Editor** (`patches/nx2apple-touch-editor/touch-controls-editor.patch`), verified in CI via `dm/ios/tests/test_pad_geometry.py`.
2. **`standard` (`seedds/nxnative@main`)**
   - Unpatched upstream reference engine with Pocket Builder host reliability (`hle_fs.c` converging `EFAULT` retry) and separate-RomFS handoff support.
3. **`compat` (`widmonstertony/nxnative@ios16-ios17-compat`)**
   - When `minimum_ios` is `16.1` or `17.0`, `tools/ci_helpers.py export-classic-compat` invokes `scripts/build_tonton_ios.py`'s `classic_engine()` to export the coherent Classic Metal 3 engine + shader translator (`DM_IOS_RENDERER=legacy`, `DM_LEGACY_TARGET=m2` or `a10x`), then localizes all Simplified Chinese host UI strings to English.
   - When `minimum_ios` is `26.0`, builds directly from the compatibility branch's modern Metal 4 tree (`DM_IOS_RENDERER=metal4`).
   - Carries the **Touch Controls Layout Editor** through `patches/compat-touch-editor/`: `tools/apply_touch_editor.py --variant auto` inspects the tree and installs `compat-shared.patch` plus the host patch that matches it — `compat-modern.patch` + `compat-legacy-inc.patch` on the compatibility branch (one `DmGamepad.m` wrapper compiles the Metal 4 host directly and `#include`s `DmGamepad_legacy.inc` for the Metal 3 renderer), and `compat-classic.patch` on the exported Classic 2D tree, which has no `DmGamepad_legacy.inc`, `DmGameMenu.h` or `GameMenu.swift` at all. Each host gets its own menu entry (`GameMenu.swift` row on Metal 4, the on-screen `Edit Touch Layout` pill on Classic), and every patch is idempotent, brace-checked and verified by its own markers.
