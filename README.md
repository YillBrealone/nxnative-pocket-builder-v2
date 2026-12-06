# NxNative Pocket Builder v2

Build unsigned iPhone or iPad apps (`.ipa`) from your own Nintendo Switch game dumps on GitHub Actions Mac runners — operable directly from Safari on an iPhone, iPad, or desktop browser.

> **Current validation status:** This v2 repository scaffold has been validated at **L0 (Preflight)** only. **No IPA build (L2) or device run (L3) is claimed in v2 yet** — L2 requires repository secrets (`Keys_URL`, etc.) configured by the owner plus a manually dispatched build producing an `.ipa` artifact. See the [Per-Slot Validation Ledger](#per-slot-validation-ledger) below.

---

## Why v2 Is Public (Runner & Privacy Model)

- **Free / unlimited standard Mac runners:** `YillBrealone/nxnative-pocket-builder-v2` is intentionally **public** so GitHub Actions standard `xcode-27` (Xcode 27.1) macOS runners are free and unlimited without burning private-repo macOS minute quotas.
- **Public run visibility — prefer Secrets over form URLs:** Because this is a public repository, `workflow_dispatch` form inputs are visible on public Actions run pages and logs. **Prefer storing `Game_URL`, `Update_URL`, and `DLC_URL` as repository Actions Secrets** and leaving the dispatch form URL fields blank, rather than pasting download links into the dispatch popup.
- **Required secrets:**
  - `Keys_URL` (**required** for builds): direct download URL to your own `prod.keys`. Never commit `prod.keys` or game files.
  - `Game_URL`, `Update_URL`, `DLC_URL` (**recommended** optional secrets): default base game, update, and DLC download URLs used when form URL fields are left blank.
  - `UPSTREAM_TRACKER_TOKEN` (**required** for automated upstream tracker PR creation): PAT / fine-grained token with `contents: write` and `pull-requests: write` on this repository so `.github/workflows/track-upstreams.yml` can push `automation/*` branches and open candidate PRs.
- **GoFile & artifact retention:**
  - **GoFile remains enabled by default** with a **5-hour expiry** window for convenient mobile downloads. Set the repository Actions variable **`GOFILE_UPLOAD=false`** to disable GoFile uploads while keeping GitHub Actions artifacts enabled.
  - GitHub Actions artifacts (IPA ZIP, separate `romfs.img`, redacted build log, and `NxNative-Build-Environment`) are retained for **1 day**.
  - Optional Python pip `http-v2` download cache can be disabled via **`PYTHON_DOWNLOAD_CACHE=false`**. Keep **Shader cache off** for initial tests and for the Downwell / A Short Hike legacy workarounds.

---

## Workflows

| Workflow | File | Purpose |
|---|---|---|
| **NxNative - Generic IPA Builder** | `.github/workflows/generic-ipa-builder.yml` | Primary unsigned `.ipa` builder across all three engine tracks (`xcode-27` Mac runner). |
| **NxNative - Controls Editor Test** | `.github/workflows/controls-editor.yml` | Separate controls/touch-layout editor builder (`xcode-27` Mac runner). |
| **Preflight (L0)** | `.github/workflows/preflight.yml` | Fast Linux static gate: YAML validity, `manifests/engines.json` <-> workflow pin parity, secret allowlist, merge/key safety, and tracker dry-run self-test. |
| **Track upstream pins** | `.github/workflows/track-upstreams.yml` | Daily (`17 8 * * *`) + manual single-slot upstream drift tracker. Opens human-reviewed candidate PRs per `(track, workflow)` slot; **never auto-merges**. |

---

## Engine Tracks & Starting Upstream Drift

Single source of truth: [`manifests/engines.json`](manifests/engines.json) (enforced against inline workflow `repository:` + `ref:` pins by `python3 tools/preflight.py`).

| Track ID | Dropdown Label | Upstream (`repo@branch`) | `generic` Pin | `controls` Pin | Upstream Drift at v2 Cutover |
|---|---|---|---|---|---|
| `nx2apple` | NX2Apple Patched (Default) | `LNPANDY/NX2Apple@main` | `373930055611` (`3739300556114bcb51937a62c7392464b1196939`) | `4ab27a53ccb2` (`4ab27a53ccb25545fc72dde841320ce5010c399d`) | **588 commits ahead** of starting pin |
| `standard` | Standard nxnative | `seedds/nxnative@main` | `20b59b6e59a9` (`20b59b6e59a9b8f060c19cd3894dacf4e5f4d68a`) | `20b59b6e59a9` (`20b59b6e59a9b8f060c19cd3894dacf4e5f4d68a`) | **1697 commits ahead** of starting pin |
| `a12z-legacy` | Metal 3 + BC fallback (A12Z / legacy) | `widmonstertony/nxnative@ios16-ios17-compat` | `b5ac83de5c3c` (`b5ac83de5c3c01ab30b3e0dbac8eaf32fe2f9b14`) | `b5ac83de5c3c` (`b5ac83de5c3c01ab30b3e0dbac8eaf32fe2f9b14`) | **1556 commits ahead** of starting pin |

> Note: `nx2apple` intentionally pins two different audited revisions between `generic` (`373930055611...`) and `controls` (`4ab27a53ccb2...`) to match their respective inline source-hash guards.

---

## Validation Levels & Per-Slot Validation Ledger

Validation levels are strict and **never rounded up**:

- **L0 — Preflight:** `python3 tools/preflight.py` passes (YAML syntax, manifest-to-workflow pin sync, secret allowlist, no auto-merge strings, no private key material).
- **L1 — Patch application:** Engine source-hash guards and inline patch steps apply cleanly on the runner.
- **L2 — IPA artifact:** Manual `workflow_dispatch` build with owner-configured secrets completes on `xcode-27` and produces an unsigned `.ipa` artifact.
- **L3 — Device:** Unsigned `.ipa` installed and verified on physical target iOS/iPadOS hardware.

### Per-Slot Validation Ledger (v2)

All 6 builder slots are **PENDING** L1/L2/L3 verification in v2 until secrets are added by the owner and builds are dispatched:

| Slot (`track` / `workflow`) | Pin SHA | L0 (Preflight) | L1 (Patch App) | L2 (IPA Artifact) | L3 (Device) |
|---|---|---|---|---|---|
| `nx2apple` / `generic` | `3739300556114bcb51937a62c7392464b1196939` | PASS | PENDING | PENDING | PENDING |
| `nx2apple` / `controls` | `4ab27a53ccb25545fc72dde841320ce5010c399d` | PASS | PENDING | PENDING | PENDING |
| `standard` / `generic` | `20b59b6e59a9b8f060c19cd3894dacf4e5f4d68a` | PASS | PENDING | PENDING | PENDING |
| `standard` / `controls` | `20b59b6e59a9b8f060c19cd3894dacf4e5f4d68a` | PASS | PENDING | PENDING | PENDING |
| `a12z-legacy` / `generic` | `b5ac83de5c3c01ab30b3e0dbac8eaf32fe2f9b14` | PASS | PENDING | PENDING | PENDING |
| `a12z-legacy` / `controls` | `b5ac83de5c3c01ab30b3e0dbac8eaf32fe2f9b14` | PASS | PENDING | PENDING | PENDING |

---

## Quick Start for Repository Owner

1. Open **Settings -> Secrets and variables -> Actions** in `YillBrealone/nxnative-pocket-builder-v2`.
2. Add **`Keys_URL`** (required) and **`Game_URL`** (plus optional **`Update_URL`** / **`DLC_URL`**) as **Repository secrets** so your URLs are never exposed in public `workflow_dispatch` inputs.
3. Add **`UPSTREAM_TRACKER_TOKEN`** if you want `.github/workflows/track-upstreams.yml` to open candidate pin-update PRs.
4. Optionally set Actions variable **`GOFILE_UPLOAD=false`** if you only want 1-day GitHub Actions ZIP artifacts and no 5-hour GoFile uploads.
5. Open **Actions**, choose **NxNative - Generic IPA Builder** or **NxNative - Controls Editor Test**, click **Run workflow** on `main`, leave URL fields blank to use your saved secrets, and run **Build IPA (Default)**.

---

## Scope, Quarantined Experiments & Rollback

- **Pocket settings experiment (`experiments/pocket-settings/`):** **Inactive and unvalidated.** Extracted for reference only from v1 `pocket-settings-test` (`02ecefb72cb8`); run 10 passed its source-set guard and applied the update, but failed a CPU regression assertion pre-Xcode with no IPA produced. No active workflow references it.
- **LEGO diagnostics:** Intentionally **not migrated** to v2.
- **Rollback safety:** The original v1 repository (`YillBrealone/nxnative-pocket-builder` @ `5c0a3f800c809841ea8508bead2e5bbb8f8b73a5`) remains completely **untouched** as an immediate rollback baseline.

---

## Documentation

- [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) — Repository layout, manifest/tracker design, security boundaries, and validation gates.
- [`docs/MIGRATION.md`](docs/MIGRATION.md) — v1 -> v2 provenance, SHA-256 verification, upstream commit drift, what was excluded, and owner post-cutover steps.
- [`experiments/pocket-settings/README.md`](experiments/pocket-settings/README.md) — Status and re-audit requirements for the quarantined Pocket settings steps.
- [`TROUBLESHOOTING.md`](TROUBLESHOOTING.md) — Step-by-step build and runtime troubleshooting guide.
