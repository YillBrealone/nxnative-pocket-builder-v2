## Summary

- **Affected workflow(s) / track(s)**: (`nx2apple`, `controls`, `standard`, `compat`, `tools/`, or `docs/`)
- **What changed**:

## Verification Checklist

- [ ] `python3 tools/preflight.py` passes locally and in CI (`Preflight (L0)`).
- [ ] All GitHub Action `uses:` references remain pinned to 40-character commit SHAs.
- [ ] `manifests/engines.json` and `.github/workflows/*.yml` `ref:` pins match.
- [ ] No `prod.keys`, certificates, private URLs, or game packages are included.
- [ ] If Touch Controls Editor or host patches changed: verified `tools/apply_touch_editor.py` and `tools/apply_pocket_upgrades.py` cleanly against target engine tree(s).
