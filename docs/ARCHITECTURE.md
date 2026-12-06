# Architecture (`nxnative-pocket-builder-v2`)

## 1. Design Goals

1. **Zero-modification builder parity:** Carry over the audited Generic IPA Builder and Controls Editor workflows byte-for-byte from v1 so every existing source-hash guard, shader toolchain check, disk-space safeguard, and build-environment inventory behaves identically.
2. **Free Mac runner execution via public repo:** Run in a **public** repository so GitHub Actions standard `xcode-27` (Xcode 27.1) macOS runners are free and unlimited, while enforcing strict secret hygiene so private keys and game URLs are never exposed.
3. **Single-branch + manifest-backed pin governance:** Replace v1's drifting multi-branch workflow copies and coarse repo-wide pin trackers with a single `manifests/engines.json` source of truth, a per-slot updater (`tools/track_upstream.py`), and an automated L0 static preflight gate (`tools/preflight.py`).
4. **Honest validation levels:** Track L0 / L1 / L2 / L3 validation per `(track, workflow)` slot and **never round up** a static check or patch check into an IPA or hardware compatibility claim.

---

## 2. Repository Layout

```text
.
├── .github/
│   ├── pull_request_template.md          # L0/L1/L2/L3 + safety checklist
│   └── workflows/
│       ├── generic-ipa-builder.yml       # Byte-for-byte copy of v1 build.yml
│       ├── controls-editor.yml           # Byte-for-byte copy of v1 nxnative-ipa-builder-controls-test.yml
│       ├── preflight.yml                 # L0 static checker + tracker no-diff self-test
│       └── track-upstreams.yml           # Matrix per-(track,workflow) candidate PR opener
├── docs/
│   ├── ARCHITECTURE.md                   # This document
│   └── MIGRATION.md                      # v1 -> v2 cutover provenance & ledger
├── experiments/
│   └── pocket-settings/                  # Quarantined reference-only steps (NOT ACTIVE)
│       ├── README.md
│       └── pocket-steps.reference.yml
├── manifests/
│   └── engines.json                      # Canonical (track, workflow) -> 40-hex SHA pin map
├── tools/
│   ├── preflight.py                      # L0 validator (YAML, pins, secrets, merge/key guards)
│   └── track_upstream.py                 # Single-slot pin resolver & surgical YAML updater
├── .gitignore                            # Blocks *.ipa, NSP/NSZ/XCI/XCZ/NUP, prod.keys, .env
├── README.md                             # Operator guide & per-slot validation ledger
└── TROUBLESHOOTING.md                    # Build/runtime troubleshooting (with v2 branch note)
```

---

## 3. Engine Pin Architecture & Single-Slot Tracking

### Why Per-Slot (`track` x `workflow`) Matters

Both Mac builder workflows contain inline SHA-256 source-file guards tailored to the exact upstream commit they check out. Notably, `nx2apple` pins **different** audited commits across the two workflows:

- `nx2apple` / `generic`: `3739300556114bcb51937a62c7392464b1196939` (`LNPANDY/NX2Apple@main`)
- `nx2apple` / `controls`: `4ab27a53ccb25545fc72dde841320ce5010c399d` (`LNPANDY/NX2Apple@main`)
- `standard` / `generic` & `controls`: `20b59b6e59a9b8f060c19cd3894dacf4e5f4d68a` (`seedds/nxnative@main`)
- `a12z-legacy` / `generic` & `controls`: `b5ac83de5c3c01ab30b3e0dbac8eaf32fe2f9b14` (`widmonstertony/nxnative@ios16-ios17-compat`)

At v2 creation, upstream HEADs had already advanced substantially beyond these audited pins (**588 commits ahead** on `nx2apple`, **1697 commits ahead** on `standard`, and **1556 commits ahead** on `a12z-legacy`). Updating both workflows blindly in lockstep — or auto-merging upstream bumps — would trip inline source-hash guards or break touch-editor patches.

### `tools/track_upstream.py`

- Accepts `--track {nx2apple,standard,a12z-legacy}` and `--workflow {generic,controls}`, plus optional `--dry-run` and `--upstream-sha`.
- Reads `manifests/engines.json`, queries `api.github.com/repos/{repo}/commits/{branch}` and `compare/{base}...{head}` (`ahead_by`), and prints current pin, upstream HEAD, and commits ahead.
- When writing, updates **only** that single `repository:` + `ref:` checkout block in the mapped workflow file (aborting if anything other than 1 exact match is found or if the inline ref disagrees with the manifest) and updates that single slot in `manifests/engines.json`.

### `.github/workflows/track-upstreams.yml`

- Runs daily at `17 8 * * *` or via `workflow_dispatch` with `track`, `workflow`, and `dry_run` inputs.
- A `prep` job expands the requested `(track, workflow)` matrix (up to 6 independent slots).
- Each matrix job checks out `github.ref` using `secrets.UPSTREAM_TRACKER_TOKEN`, resolves upstream HEAD, reuses or creates `automation/<track>-<workflow>-<sha12>`, runs `tools/track_upstream.py` + `tools/preflight.py`, pushes the candidate branch, and opens a PR with the L0/L1/L2/L3 validation checklist.
- **Never merges PRs automatically.** Human validation is mandatory before merging any pin bump.

---

## 4. Security, Public-Repo Privacy & Artifact Retention

- **Public repo visibility warning:** Because `nxnative-pocket-builder-v2` is public (enabling free/unlimited standard `xcode-27` Mac runners), anything typed into `workflow_dispatch` inputs is visible on public workflow run pages. Operators should configure **`Game_URL`**, **`Update_URL`**, and **`DLC_URL`** as repository secrets and leave the form URL inputs blank.
- **Strict secret allowlist (enforced by `tools/preflight.py`):**
  1. `Keys_URL` — required `prod.keys` download link for IPA builds.
  2. `Game_URL` — saved base game download link.
  3. `Update_URL` — saved update package download link.
  4. `DLC_URL` — saved DLC download link.
  5. `UPSTREAM_TRACKER_TOKEN` — required by `track-upstreams.yml` to push `automation/*` branches and open candidate PRs.
- **GoFile & artifact retention:**
  - GoFile uploads remain enabled by default with a **5-hour expiry**; set Actions variable `GOFILE_UPLOAD=false` to disable GoFile while retaining 1-day GitHub Actions ZIP artifacts.
  - No PEM secret keys, `.ipa`, game dumps, or `prod.keys` may ever be committed (enforced by `.gitignore` and `tools/preflight.py`).

---

## 5. Validation Gates (Never Rounded Up)

| Level | Name | Gate Definition | Automated or Manual |
|---|---|---|---|
| **L0** | Preflight | `python3 tools/preflight.py` passes: all `.github/workflows/*.yml` parse under PyYAML, `manifests/engines.json` tracks/upstreams/40-hex pins match inline workflow refs, secret allowlist clean, no auto-merge strings, no key material, no active references to `experiments/`. | Automated (`preflight.yml`) |
| **L1** | Patch Application | Engine checkout + inline source-hash guards + Python source patch steps succeed on the runner. | Dispatched workflow step verification |
| **L2** | IPA Artifact | Full `Build IPA` run on `xcode-27` with owner secrets completes Xcode compilation, shader build, verification checks, and uploads an unsigned `.ipa` artifact. | Manual `workflow_dispatch` + owner secrets |
| **L3** | Device | Unsigned `.ipa` signed/installed (e.g., LiveContainer) and tested in-game on physical target iPhone/iPad hardware. | Manual hardware test |

All six `(track, workflow)` slots start at **L0 PASS / L1–L3 PENDING** in v2 until secrets are added and builds are run.

---

## 6. Quarantined & Excluded Material

- **Pocket settings (`experiments/pocket-settings/`):** Quarantined as inactive reference material (`pocket-steps.reference.yml`). In v1 (`02ecefb72cb8`, run 10), it passed its source-hash guard and applied its patch step, but failed a source-test assertion in `Test settings and CPU motion regressions (no game data)` pre-Xcode with no IPA produced. `tools/preflight.py` fails if any workflow references `pocket-settings`.
- **LEGO diagnostics:** Intentionally not migrated from v1 experiments.
- **v1 Repository (`YillBrealone/nxnative-pocket-builder`):** Preserved completely untouched at `5c0a3f800c809841ea8508bead2e5bbb8f8b73a5` as a clean rollback baseline.
