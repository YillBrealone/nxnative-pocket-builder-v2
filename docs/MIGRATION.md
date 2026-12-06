# Migration Guide (`nxnative-pocket-builder` -> `nxnative-pocket-builder-v2`)

## 1. Migration Summary & Rollback Baseline

- **Source repository (untouched rollback baseline):** `YillBrealone/nxnative-pocket-builder` @ `main` commit `5c0a3f800c809841ea8508bead2e5bbb8f8b73a5` (plus read-only reference extraction from branch `pocket-settings-test` @ `02ecefb72cb8364ae9d72455d807f80ef44b7178`).
- **Target repository:** `YillBrealone/nxnative-pocket-builder-v2` (**public** repository so standard `xcode-27` Mac runners are free/unlimited).
- **Old repo status:** `YillBrealone/nxnative-pocket-builder` was **not modified** in any way and remains available as an immediate rollback option.

---

## 2. Byte-for-Byte Builder Provenance

| v2 Path | Source Path (`5c0a3f800c809841ea8508bead2e5bbb8f8b73a5`) | Verified SHA-256 |
|---|---|---|
| `.github/workflows/generic-ipa-builder.yml` | `.github/workflows/build.yml` | `d9e05bed67fd920977c3287e4535f5785aee47805ce00293c59e540065187e7e` |
| `.github/workflows/controls-editor.yml` | `.github/workflows/nxnative-ipa-builder-controls-test.yml` | `caafa8b1899e3bcc6c0fc64de518a9a8ef2caa914a84b36f2cb6bcf27c9d94e2` |

Both Mac builder workflows preserve GoFile temporary uploads (5-hour expiry; disable with Actions variable `GOFILE_UPLOAD=false`), 1-day GitHub artifact retention, pip `http-v2` download cache (`PYTHON_DOWNLOAD_CACHE=false` to disable), optional shader cache, and all inline source-hash and shader-toolchain guards.

---

## 3. Structural Changes in v2

1. **Public repository & secret-first workflow:**
   - Standard `xcode-27` Mac runners are free/unlimited on public repos.
   - Because `workflow_dispatch` inputs are publicly visible on run pages in a public repo, **prefer `Game_URL`, `Update_URL`, and `DLC_URL` repository secrets** over pasting URLs into dispatch form fields.
   - **`Keys_URL`** remains a required repository secret for builds.
   - **`UPSTREAM_TRACKER_TOKEN`** is required for `.github/workflows/track-upstreams.yml` to push candidate branches and open PRs.
2. **Manifest + single-slot upstream tracking:**
   - Replaced the three coarse v1 tracker workflows (`track-nx2apple.yml`, `track-nxnative-standard.yml`, `track-nxnative-a12z.yml`, which updated all `.github/workflows/*.yml` together) with `manifests/engines.json`, `tools/track_upstream.py`, and `.github/workflows/track-upstreams.yml`.
   - This preserves the intentional split where `nx2apple` pins `3739300556114bcb51937a62c7392464b1196939` in `generic` and `4ab27a53ccb25545fc72dde841320ce5010c399d` in `controls`.
   - At cutover assessment, upstream HEADs were **588 commits ahead** (`nx2apple` / `LNPANDY/NX2Apple@main`), **1697 commits ahead** (`standard` / `seedds/nxnative@main`), and **1556 commits ahead** (`a12z-legacy` / `widmonstertony/nxnative@ios16-ios17-compat`) of the starting pins.
3. **L0 Preflight CI (`tools/preflight.py` + `.github/workflows/preflight.yml`):**
   - Validates all workflow YAML files, verifies `manifests/engines.json` pins match inline workflow `repository:` + `ref:` checkouts, enforces the 5-secret allowlist, blocks auto-merge patterns and private key material, and self-tests `tools/track_upstream.py`.
4. **What was quarantined or not migrated:**
   - **Pocket settings experiment (`experiments/pocket-settings/`):** Extracted verbatim from `pocket-settings-test` (`02ecefb72cb8`) as **inactive / unvalidated** reference material (`pocket-steps.reference.yml`). Run 10 in v1 passed the source-set guard and applied the update, then failed a CPU regression assertion pre-Xcode with no IPA produced. No workflow references these files.
   - **LEGO diagnostics:** Intentionally **not migrated**.
   - **Branch-split instructions:** `TROUBLESHOOTING.md` was copied from v1 `main` with a prepended v2 note superseding old multi-branch (`main` vs. `pocket-settings-test`) instructions.

---

## 4. Validation Levels & Starting Ledger (Never Rounded Up)

Validation levels are strictly defined and **never rounded up**:

- **L0:** Static preflight (`tools/preflight.py` + `Preflight (L0)` workflow).
- **L1:** Patch application & source-hash guard pass on runner.
- **L2:** Full `workflow_dispatch` build with owner secrets producing an unsigned `.ipa` artifact.
- **L3:** Physical iOS/iPadOS device installation and runtime verification.

**No IPA build (L2) is claimed at cutover.** All six `(track, workflow)` slots start with L1/L2/L3 **PENDING**:

| Track | Workflow | Starting Pin | Upstream Drift at Cutover | L0 | L1 | L2 | L3 |
|---|---|---|---|---|---|---|---|
| `nx2apple` | `generic` | `3739300556114bcb51937a62c7392464b1196939` | 588 commits behind `main` | PASS | PENDING | PENDING | PENDING |
| `nx2apple` | `controls` | `4ab27a53ccb25545fc72dde841320ce5010c399d` | 588+ commits behind `main` | PASS | PENDING | PENDING | PENDING |
| `standard` | `generic` | `20b59b6e59a9b8f060c19cd3894dacf4e5f4d68a` | 1697 commits behind `main` | PASS | PENDING | PENDING | PENDING |
| `standard` | `controls` | `20b59b6e59a9b8f060c19cd3894dacf4e5f4d68a` | 1697 commits behind `main` | PASS | PENDING | PENDING | PENDING |
| `a12z-legacy` | `generic` | `b5ac83de5c3c01ab30b3e0dbac8eaf32fe2f9b14` | 1556 commits behind `ios16-ios17-compat` | PASS | PENDING | PENDING | PENDING |
| `a12z-legacy` | `controls` | `b5ac83de5c3c01ab30b3e0dbac8eaf32fe2f9b14` | 1556 commits behind `ios16-ios17-compat` | PASS | PENDING | PENDING | PENDING |

---

## 5. Owner Post-Cutover Checklist

1. Configure repository secrets under **Settings -> Secrets and variables -> Actions**:
   - `Keys_URL` (required for IPA builds)
   - `Game_URL`, `Update_URL`, `DLC_URL` (strongly preferred over public dispatch form URLs)
   - `UPSTREAM_TRACKER_TOKEN` (required for `Track upstream pins` to push candidate branches and create PRs)
2. Optionally set Actions variable `GOFILE_UPLOAD=false` if GoFile (5-hour expiry) is undesired.
3. Dispatch **NxNative - Generic IPA Builder** or **NxNative - Controls Editor Test** on `main` (leaving form URL fields blank to pull from secrets) to advance individual slots from **PENDING** to **L2** (artifact produced) and **L3** (verified on device).
