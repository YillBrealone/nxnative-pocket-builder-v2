# Pocket Settings Experiment (Reference Only — Inactive / Unresolved)

> **Status: REFERENCE ONLY — NOT ACTIVE — UNRESOLVED.**
> No workflow in `.github/workflows/` references this directory, and `tools/preflight.py` enforces that separation.

## Origin

`pocket-steps.reference.yml` contains a verbatim extraction of two steps from `YillBrealone/nxnative-pocket-builder` branch `pocket-settings-test` (`02ecefb72cb8364ae9d72455d807f80ef44b7178`, `.github/workflows/build.yml`):

1. `Apply guarded settings, phone recenter and profile FPS update`
2. `Test settings and CPU motion regressions (no game data)`

## Why It Is Inactive

During testing in v1 (run 10 on `pocket-settings-test`):

- The `EXPECTED` source-hash guard passed against the post-patch engine checkout.
- Step 1 (`Apply guarded settings, phone recenter and profile FPS update`) applied cleanly.
- Step 2 (`Test settings and CPU motion regressions (no game data)`) **failed a source-test assertion pre-Xcode**, halting the workflow before any Xcode compilation or IPA packaging occurred.
- **No IPA artifact was produced**, and no device testing (L3) was ever reached.

Rather than carrying a diverging long-lived `pocket-settings-test` branch into v2 or weakening assertions to force a green check, the experimental steps are quarantined here strictly for reference.

## Re-Audit Conditions Before Any Re-Activation

Before any portion of `pocket-steps.reference.yml` may be proposed in an active workflow PR:

1. **Diagnose and fix the failing assertion** in `Test settings and CPU motion regressions (no game data)` locally against the exact post-existing-patch engine source tree — never delete or weaken a regression assertion just to make it pass.
2. **Re-compute and verify `EXPECTED` SHA-256 source guards** across every targeted `(track, workflow)` engine variant pinned in `manifests/engines.json`.
3. **Gate behind an opt-in workflow input** (default `false`) on a candidate PR branch rather than creating a separate divergent workflow branch.
4. **Complete human-gated validation in order without rounding up:**
   - **L0:** `python3 tools/preflight.py` passes.
   - **L1:** Patch application + CPU regression unit tests pass on the runner.
   - **L2:** Dispatched `xcode-27` Mac runner build completes and produces an unsigned IPA artifact.
   - **L3:** Verified on physical iPhone / iPad hardware (including live controller vs. phone motion handoff and FPS target behavior).
