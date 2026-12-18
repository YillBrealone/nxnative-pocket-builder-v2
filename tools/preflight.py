#!/usr/bin/env python3
"""L0 static preflight validator for nxnative-pocket-builder-v2.

Runs in seconds on Linux without macOS runners, Xcode, secrets, or game data.
Checks:
1. `manifests/engines.json` schema, 40-char commit SHA pins, and required tracks.
2. Exact synchronization between `manifests/engines.json` and the `ref:` pins inside
   the 3 builder workflows (`nx2apple-ipa-builder.yml`,
   `nxnative-standard-ipa-builder.yml`, `nxnative-compat-ipa-builder.yml`).
3. GitHub Actions workflow syntax & supply-chain rules:
   - Every `uses:` reference is pinned to an immutable 40-char commit SHA.
   - Only documented secret names are referenced.
   - No `pr merge`, `--auto`, or `auto-merge` commands exist in workflows.
   - No literal Han characters appear in workflow YAML or Pocket Builder scripts/patches.
4. The Classic engine revision a compat build actually compiles (`CLASSIC` in the
   upstream `scripts/build_tonton_ios.py`) is the one the manifest pins.
5. Python syntax compilation (`py_compile`) across all `tools/*.py`.
6. Repository hygiene: no accidental keys, certificates, or game packages committed.
"""

from __future__ import annotations

import json
import os
import py_compile
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MANIFEST_PATH = ROOT / "manifests" / "engines.json"
WORKFLOWS_DIR = ROOT / ".github" / "workflows"

HEX40_RE = re.compile(r"^[0-9a-f]{40}$")
USES_RE = re.compile(r"^\s*-?\s*uses:\s*([^\s#]+)", re.M)
SECRET_REF_RE = re.compile(r"secrets\.([A-Za-z0-9_]+)")
CHECKOUT_BLOCK_RE = re.compile(
    r"repository:\s*([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+).*?ref:\s*([0-9a-fA-F]{40})",
    re.S,
)
HAN_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")

ALLOWED_SECRETS = {
    "GITHUB_TOKEN",
    "Game_URL",
    "Update_URL",
    "DLC_URL",
    "Keys_URL",
    "UPSTREAM_TRACK_TOKEN",
}

EXPECTED_TRACKS = {
    "nx2apple": "LNPANDY/NX2Apple",
    "standard": "seedds/nxnative",
    "compat": "widmonstertony/nxnative",
}

WORKFLOW_SLOT_FILES = {
    "nx2apple": WORKFLOWS_DIR / "nx2apple-ipa-builder.yml",
    "standard": WORKFLOWS_DIR / "nxnative-standard-ipa-builder.yml",
    "compat": WORKFLOWS_DIR / "nxnative-compat-ipa-builder.yml",
}

SLOT_EXPECTED_TRACK = {
    "nx2apple": "nx2apple",
    "standard": "standard",
    "compat": "compat",
}

FORBIDDEN_EXTS = {
    ".nsp",
    ".xci",
    ".nsz",
    ".xcz",
    ".nup",
    ".ipa",
    ".keys",
    ".p12",
    ".pfx",
    ".mobileprovision",
}

FORBIDDEN_FILENAMES = {
    "prod.keys",
    "title.keys",
    "keys.txt",
}

FORBIDDEN_WORKFLOW_STRINGS = (
    "gh pr merge",
    "--auto",
    "auto-merge",
)


def extract_checkout_pins(workflow_text: str) -> dict[str, str]:
    pins: dict[str, str] = {}
    lines = workflow_text.splitlines()
    current_repo: str | None = None
    for line in lines:
        repo_match = re.match(r"^\s*repository:\s*([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)\s*$", line)
        if repo_match:
            current_repo = repo_match.group(1)
            continue
        if current_repo is not None:
            ref_match = re.match(r"^\s*ref:\s*([^\s#]+)", line)
            if ref_match:
                pins[current_repo] = ref_match.group(1).strip("'\"")
                current_repo = None
            elif re.match(r"^\s*-\s+name:", line):
                current_repo = None
    return pins


def check_manifest(errors: list[str]) -> dict:
    if not MANIFEST_PATH.is_file():
        errors.append(f"Missing manifest: {MANIFEST_PATH}")
        return {}
    try:
        data = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        errors.append(f"Invalid JSON in {MANIFEST_PATH}: {exc}")
        return {}

    if data.get("schema") != 2:
        errors.append(f"manifests/engines.json: expected schema=2, got {data.get('schema')!r}")

    tracks = data.get("tracks")
    if not isinstance(tracks, dict):
        errors.append("manifests/engines.json: missing 'tracks' object")
        return {}

    for track_id, expected_repo in EXPECTED_TRACKS.items():
        track = tracks.get(track_id)
        if not isinstance(track, dict):
            errors.append(f"manifests/engines.json: missing track '{track_id}'")
            continue
        if track.get("repository") != expected_repo:
            errors.append(
                f"manifests/engines.json: track '{track_id}' repository={track.get('repository')!r}, expected {expected_repo!r}"
            )
        if not isinstance(track.get("branch"), str) or not track["branch"].strip():
            errors.append(f"manifests/engines.json: track '{track_id}' missing non-empty branch")
        wpins = track.get("workflow_pins")
        if not isinstance(wpins, dict) or not wpins:
            errors.append(f"manifests/engines.json: track '{track_id}' missing workflow_pins")
            continue
        for slot, sha in wpins.items():
            if SLOT_EXPECTED_TRACK.get(slot) != track_id:
                errors.append(
                    f"manifests/engines.json: track '{track_id}' has unexpected slot {slot!r}"
                )
            if not isinstance(sha, str) or not HEX40_RE.match(sha):
                errors.append(
                    f"manifests/engines.json: track '{track_id}' workflow_pins.{slot}={sha!r} is not a 40-char lowercase hex SHA"
                )
        editor = track.get("touch_editor")
        if isinstance(editor, dict):
            patch = editor.get("patch")
            if isinstance(patch, str) and not (ROOT / patch).is_file():
                errors.append(f"manifests/engines.json: track '{track_id}' touch_editor.patch missing on disk: {patch}")
            patch_dir = editor.get("patch_dir")
            if isinstance(patch_dir, str):
                variants = editor.get("variants")
                if not isinstance(variants, dict) or not variants:
                    errors.append(f"manifests/engines.json: track '{track_id}' touch_editor.patch_dir needs a 'variants' object")
                else:
                    for variant, files in variants.items():
                        if not isinstance(files, list) or not files:
                            errors.append(f"manifests/engines.json: track '{track_id}' touch_editor variant '{variant}' needs a file list")
                            continue
                        for name in files:
                            if not (ROOT / patch_dir / name).is_file():
                                errors.append(
                                    f"manifests/engines.json: track '{track_id}' touch_editor variant '{variant}' file missing: {patch_dir}/{name}"
                                )
        upins = track.get("upstream_nxnative_pin")
        if upins is not None:
            if not isinstance(upins, dict):
                errors.append(f"manifests/engines.json: track '{track_id}' upstream_nxnative_pin must be an object")
            else:
                for slot, sha in upins.items():
                    if not isinstance(sha, str) or not HEX40_RE.match(sha):
                        errors.append(
                            f"manifests/engines.json: track '{track_id}' upstream_nxnative_pin.{slot}={sha!r} invalid"
                        )
    return data


CLASSIC_DECL_RE = re.compile(r"^CLASSIC\s*=\s*['\"]([0-9a-f]{40})['\"]", re.M)


def check_classic_engine_pin(manifest: dict, errors: list[str]) -> None:
    """The compat workflow builds a *revision inside* the pinned branch, not the branch tip.

    `ci_helpers.py export-classic-compat` exports whatever `CLASSIC` names in the pinned
    branch's `scripts/build_tonton_ios.py`. The editor patches and the manifest describe that
    revision, so a pin whose `CLASSIC` moved on would ship an untested engine. Read the
    workflow's compat `ref:` from disk and match the declared revision against the track.
    """
    track = (manifest.get("tracks") or {}).get("compat") or {}
    compiled = track.get("classic_engine_pin")
    if not isinstance(compiled, str) or not HEX40_RE.match(compiled):
        errors.append("manifests/engines.json: track 'compat' needs classic_engine_pin as a 40-char lowercase hex SHA")
        return
    workflow = WORKFLOW_SLOT_FILES["compat"]
    if not workflow.is_file():
        return
    text = workflow.read_text(encoding="utf-8")
    m = re.search(r"widmonstertony/nxnative.*?ref:\s*([0-9a-fA-F]{40})", text, re.S)
    if not m:
        errors.append(f"{workflow.name}: could not find the widmonstertony/nxnative checkout pin")
        return
    branch_pin = m.group(1).lower()
    recorded = track.get("classic_engine_pin_source_pin")
    if recorded and recorded != branch_pin:
        errors.append(
            f"manifests/engines.json: track 'compat' classic_engine_pin was read at {recorded[:12]}, "
            f"but the workflow now checks out {branch_pin[:12]}; re-read CLASSIC and update the manifest"
        )
    # Pocket Builder now chooses the classic revision: the workflow passes --classic-pin, and
    # export-classic-compat builds that instead of whatever CLASSIC the branch happens to carry. When the
    # workflow names a pin, that is the authority and there is nothing to look up.
    cli = re.search(r"--classic-pin\s+([0-9a-fA-F]{40})", text)
    if cli:
        if cli.group(1).lower() != compiled:
            errors.append(
                f"{workflow.name}: --classic-pin {cli.group(1)[:12]} but the manifest pins "
                f"classic_engine_pin={compiled[:12]}; the editor patches build the classic revision"
            )
        return
    # No override: the branch's own CLASSIC decides. In CI (PREFLIGHT_REQUIRE_NETWORK=1) a failure to
    # reach GitHub is an error, so a broken guard cannot pass silently; locally it is skipped, because
    # preflight must still run in a bare sandbox and developers are not always online.
    if os.environ.get("PREFLIGHT_OFFLINE") == "1":
        return
    strict = os.environ.get("PREFLIGHT_REQUIRE_NETWORK") == "1"
    import base64
    import urllib.request
    # api.github.com, not raw.githubusercontent.com: the API host is reachable from the same
    # places the rest of this repo talks to GitHub, and answers with the file base64-encoded.
    url = f"https://api.github.com/repos/widmonstertony/nxnative/contents/scripts/build_tonton_ios.py?ref={branch_pin}"
    try:
        req = urllib.request.Request(url, headers={"Accept": "application/vnd.github+json", "User-Agent": "preflight"})
        token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
        if token:
            req.add_header("Authorization", f"Bearer {token}")
        with urllib.request.urlopen(req, timeout=20) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        source = base64.b64decode(payload["content"]).decode("utf-8", "replace")
    except Exception as exc:  # noqa: BLE001 - see above: fatal in CI, skipped locally
        message = f"compat classic pin: could not read CLASSIC from {branch_pin[:12]} ({exc.__class__.__name__}: {exc})"
        if strict:
            errors.append(message)
        else:
            print(f"  ({message}; skipped)", file=sys.stderr)
        return
    found = CLASSIC_DECL_RE.search(source)
    if not found:
        errors.append("compat classic pin: no CLASSIC declaration in scripts/build_tonton_ios.py at the pinned branch")
        return
    if found.group(1) != compiled:
        errors.append(
            f"compat classic pin: CLASSIC at {branch_pin[:12]} is {found.group(1)[:12]}, "
            f"but the manifest pins classic_engine_pin={compiled[:12]}; the editor patches build the CLASSIC revision"
        )


def check_workflows(manifest: dict, errors: list[str]) -> None:
    if not WORKFLOWS_DIR.is_dir():
        errors.append(f"Missing workflows directory: {WORKFLOWS_DIR}")
        return

    workflow_files = sorted(WORKFLOWS_DIR.glob("*.yml")) + sorted(WORKFLOWS_DIR.glob("*.yaml"))
    if not workflow_files:
        errors.append("No workflow YAML files found under .github/workflows/")
        return

    # Ensure obsolete v1 monolithic workflow is not present
    if (WORKFLOWS_DIR / "generic-ipa-builder.yml").exists():
        errors.append("Obsolete monolithic workflow generic-ipa-builder.yml must not exist in v2")

    slot_pins: dict[str, dict[str, str]] = {}
    for wf in workflow_files:
        text = wf.read_text(encoding="utf-8")

        if HAN_RE.search(text):
            errors.append(f"{wf.name}: contains literal Han characters; keep workflows 100% English")

        for m in USES_RE.finditer(text):
            target = m.group(1).strip("'\"")
            if target.startswith("./"):
                continue
            if "@" not in target:
                errors.append(f"{wf.name}: unpinned action reference '{target}'")
                continue
            _, ref = target.rsplit("@", 1)
            if not HEX40_RE.match(ref):
                errors.append(f"{wf.name}: action '{target}' must be pinned to a 40-char lowercase commit SHA")

        for m in SECRET_REF_RE.finditer(text):
            sec = m.group(1)
            if sec not in ALLOWED_SECRETS:
                errors.append(f"{wf.name}: undocumented secret 'secrets.{sec}'")

        for forbidden in FORBIDDEN_WORKFLOW_STRINGS:
            if forbidden in text:
                errors.append(f"{wf.name}: forbidden auto-merge token '{forbidden}' found")

        # Job-level `if:` (4 spaces indent) cannot reference `inputs.` or `matrix.` in GitHub Actions
        for m in re.finditer(r"^ {4}if:([\s\S]*?)(?=\n {4}[a-z-]+:|\Z)", text, re.M):
            if re.search(r"(?<![.\w])(inputs|matrix)\.", m.group(1)):
                errors.append(
                    f"{wf.name}: job-level `if:` cannot reference `inputs.` or `matrix.` directly"
                )

    for slot, wf_path in WORKFLOW_SLOT_FILES.items():
        if not wf_path.is_file():
            errors.append(f"Missing required builder workflow for slot '{slot}': {wf_path.name}")
            continue
        slot_pins[slot] = extract_checkout_pins(wf_path.read_text(encoding="utf-8"))
        if len(slot_pins[slot]) != 1:
            errors.append(
                f"{wf_path.name}: expected exactly 1 external engine checkout pin, found {slot_pins[slot]}"
            )

    tracks = manifest.get("tracks", {})
    for track_id, track in tracks.items():
        if not isinstance(track, dict):
            continue
        repo = track.get("repository")
        wpins = track.get("workflow_pins", {})
        if not isinstance(wpins, dict):
            continue
        for slot, expected_sha in wpins.items():
            actual_sha = slot_pins.get(slot, {}).get(repo)
            wf_name = WORKFLOW_SLOT_FILES[slot].name if slot in WORKFLOW_SLOT_FILES else slot
            if actual_sha != expected_sha:
                errors.append(
                    f"Pin mismatch for {track_id} ({repo}) in {wf_name}: "
                    f"workflow has {actual_sha!r}, manifests/engines.json has {expected_sha!r}"
                )


def check_python_and_patches(errors: list[str]) -> None:
    tools_dir = ROOT / "tools"
    for py_file in sorted(tools_dir.glob("*.py")):
        try:
            py_compile.compile(str(py_file), doraise=True)
        except py_compile.PyCompileError as exc:
            errors.append(f"Python syntax error in {py_file.relative_to(ROOT)}: {exc}")
        txt = py_file.read_text(encoding="utf-8")
        if HAN_RE.search(txt):
            errors.append(f"{py_file.relative_to(ROOT)}: contains literal Han characters (use ASCII/\\u escapes)")

    expected_patch_files = [
        ROOT / "patches/nx2apple-touch-editor/touch-controls-editor.patch",
        # compat-touch-editor: the staged editor sources plus one patch per host file
        ROOT / "patches/compat-touch-editor/DmPadEditor.h",
        ROOT / "patches/compat-touch-editor/DmPadEditorRuntime.inc",
        ROOT / "patches/compat-touch-editor/compat-shared.patch",
        ROOT / "patches/compat-touch-editor/compat-modern.patch",
        ROOT / "patches/compat-touch-editor/compat-classic.patch",
        ROOT / "patches/compat-touch-editor/compat-legacy-inc.patch",
        # launcher-toggle: the in-game "Skip the start screen next time" row, one patch per tree
        ROOT / "patches/launcher-toggle/DmLauncherPref.m",
        ROOT / "patches/launcher-toggle/standard.patch",
        ROOT / "patches/launcher-toggle/nx2apple.patch",
        # env-prefs: the Documents/env.txt line editor both in-game rows share; pad-swap: the controller one
        ROOT / "patches/env-prefs/DmEnvPref.h",
        ROOT / "patches/env-prefs/DmEnvPref.m",
        ROOT / "patches/pad-swap/DmPadSwap.m",
    ]
    for patch_file in expected_patch_files:
        if not patch_file.is_file():
            errors.append(f"Missing Touch Controls Layout Editor file: {patch_file.relative_to(ROOT)}")
            continue
        ptxt = patch_file.read_text(encoding="utf-8")
        if HAN_RE.search(ptxt):
            errors.append(f"{patch_file.relative_to(ROOT)}: contains literal Han characters")
        if patch_file.suffix == ".patch":
            for line in ptxt.splitlines():
                if line.startswith("diff --git ") and ("a/dev/null" in line or "b//dev/null" in line):
                    errors.append(f"{patch_file.relative_to(ROOT)}: malformed new-file header {line!r}")


def check_repo_hygiene(errors: list[str]) -> None:
    for p in ROOT.rglob("*"):
        if ".git" in p.parts or "__pycache__" in p.parts:
            continue
        if not p.is_file():
            continue
        rel = p.relative_to(ROOT)
        if p.name.lower() in FORBIDDEN_FILENAMES or p.suffix.lower() in FORBIDDEN_EXTS:
            errors.append(f"Forbidden sensitive or binary game artifact in tree: {rel}")
            continue
        if p.stat().st_size <= 1_000_000 and p.suffix.lower() in {
            ".yml",
            ".yaml",
            ".json",
            ".py",
            ".sh",
            ".md",
            ".txt",
            ".patch",
        }:
            sample = p.read_text(encoding="utf-8", errors="replace")
            key_markers = ("-----BEGIN " + "PRIVATE KEY-----", "-----BEGIN RSA " + "PRIVATE KEY-----")
            if any(m in sample for m in key_markers):
                errors.append(f"Private key material detected in {rel}")


def main() -> int:
    errors: list[str] = []
    manifest = check_manifest(errors)
    if manifest:
        check_workflows(manifest, errors)
        check_classic_engine_pin(manifest, errors)
    check_python_and_patches(errors)
    check_repo_hygiene(errors)

    if errors:
        print("Preflight FAILED with the following issue(s):", file=sys.stderr)
        for err in errors:
            print(f"  - {err}", file=sys.stderr)
        return 1

    tracks = manifest.get("tracks", {})
    print("Preflight PASSED:")
    for tid, tdata in tracks.items():
        pins = ", ".join(f"{k}={v[:12]}" for k, v in tdata.get("workflow_pins", {}).items())
        print(f"  - {tid} ({tdata['repository']}@{tdata['branch']}): {pins}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
