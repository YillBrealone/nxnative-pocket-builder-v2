## Summary

- **Target slot(s) / scope:** <!-- e.g. nx2apple/generic, docs, tooling -->
- **Change summary:** <!-- What changed and why -->

## Validation Level Reached (Never Round Up)

Check **only** the validation levels actually completed and evidenced for every affected `(track, workflow)` slot:

- [ ] **L0 — Preflight (`tools/preflight.py`):** YAML valid, `manifests/engines.json` pins match inline workflow `repository:` + `ref:` pins, secret allowlist clean, no auto-merge or key material.
- [ ] **L1 — Patch application:** Source-hash guards and inline patch steps verified cleanly against the pinned engine source tree.
- [ ] **L2 — IPA artifact:** Manual `workflow_dispatch` build on `xcode-27` Mac runner completed with configured secrets and produced an unsigned `.ipa` artifact (link run URL below).
- [ ] **L3 — Device verification:** Unsigned `.ipa` installed and tested on physical target iPhone/iPad hardware.

**Evidence / Actions run URL(s):**
- L0:
- L1:
- L2:
- L3:

## Safety & Repository Hygiene Checklist

- [ ] No keys (`prod.keys`), game dumps, private URLs, or PEM/cryptographic secret keys committed.
- [ ] Only allowlisted secrets referenced (`Keys_URL`, `Game_URL`, `Update_URL`, `DLC_URL`, `UPSTREAM_TRACKER_TOKEN`).
- [ ] Source-hash guards were **not** weakened or bypassed to force a green build.
- [ ] No unattended merge commands introduced in workflows (human review required before merge).
- [ ] Validation ledger in `README.md` / `docs/MIGRATION.md` reflects only verified levels (never rounded up).
