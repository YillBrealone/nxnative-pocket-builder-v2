# Migrating from Pocket Builder v1 to v2

`nxnative-pocket-builder-v2` replaces the monolithic 4,400+ line `generic-ipa-builder.yml` from v1 with three focused, maintainable workflows while keeping your v1 secrets and workflow inputs familiar.

> Note: Your original `YillBrealone/nxnative-pocket-builder` (v1) repository remains untouched as an archival reference.

---

## Workflow Mapping

| v1 `device` Option / Workflow | v2 Workflow | Notes |
| --- | --- | --- |
| `Generic IPA Builder` -> `iPhone 15 Pro/Pro Max or newer - NX2Apple Patched (Default)` | **`NxNative - NX2Apple IPA Builder`** (`nx2apple-ipa-builder.yml`) | Tracks `LNPANDY/NX2Apple@main` (`Xcode 27.2`) and includes an optional `controls_editor` toggle (`true` by default). |
| `Controls Editor` (`controls-editor.yml`) | **`NxNative - NX2Apple IPA Builder`** (`nx2apple-ipa-builder.yml`) | The separate v2 Controls Editor workflow was removed as a duplicate of the NX2Apple builder: the editor is on there by default (`controls_editor: true`) and `dm/ios/tests/test_pad_geometry.py` runs in that case. Set `controls_editor: false` if you ever want the same engine without the editor. |
| `Generic IPA Builder` -> `iPhone 15 Pro/Pro Max or newer (standard)` | **`NxNative - Standard IPA Builder`** (`nxnative-standard-ipa-builder.yml`) | Tracks `seedds/nxnative@main` (`Xcode 27.2`) cleanly without fork patches. |
| `Generic IPA Builder` -> `iPad (2020 A12Z) / iPhone 15 or older (Metal 3 + BC fallback)` | **`NxNative - Compat (iOS 16/17 & Metal 3) IPA Builder`** (`nxnative-compat-ipa-builder.yml`) | Tracks `widmonstertony/nxnative@ios16-ios17-compat`, exposes `minimum_ios` (`16.1`, `17.0`, or `26.0`) and `legacy_target` (`m2` or `a10x`), and gains an optional `controls_editor` toggle (`true` by default) carrying the Touch Controls Layout Editor into the Classic Metal 3 and Metal 4 modes alike. |

---

## Secret & Variable Compatibility

No changes to your secret names are required. Copy the same repository secrets into `nxnative-pocket-builder-v2` (**Settings -> Secrets and variables -> Actions**):

- `Keys_URL`
- `Game_URL` *(optional)*
- `Update_URL` *(optional)*
- `DLC_URL` *(optional)*

Optional repository variables (`GOFILE_UPLOAD=false`, `PYTHON_DOWNLOAD_CACHE=false`) also work identically to v1.

---

## Key Improvements in v2

1. **Up-to-Date Upstream Engines & Xcode 27.2**: All three engine tracks are synced to current upstream HEADs targeting `xcode-27` / `Xcode 27.2` (`Apple metal version 32023.922`), matching upstream CI.
2. **No Brittle SHA-256 Source Locks**: v1 embedded dozens of whole-file SHA-256 locks (`SOURCE_SETS`, game-specific binary hashes, and inline patch scripts) that broke whenever upstream modified a single line. v2 uses `git apply --3way` (`tools/apply_touch_editor.py`) and structural AST/brace-verified transforms (`tools/apply_pocket_upgrades.py`) verified automatically by `track-upstreams.yml`.
3. **Coherent Classic iOS 16/17 Export**: Instead of mixing a modern shader translator with a legacy renderer header, `nxnative-compat-ipa-builder.yml` exports `widmonstertony/nxnative`'s coherent classic engine + translator transactionally (`export-classic-compat`) and localizes all host UI strings to 100% English.
