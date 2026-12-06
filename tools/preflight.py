#!/usr/bin/env python3
"""L0 Preflight checker for nxnative-pocket-builder-v2.

Runnable as `python3 tools/preflight.py`. Exits 1 on any check failure.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
WORKFLOWS_DIR = REPO_ROOT / ".github" / "workflows"
MANIFEST_PATH = REPO_ROOT / "manifests" / "engines.json"

EXPECTED_TRACKS: dict[str, tuple[str, str]] = {
    "nx2apple": ("LNPANDY/NX2Apple", "main"),
    "standard": ("seedds/nxnative", "main"),
    "a12z-legacy": ("widmonstertony/nxnative", "ios16-ios17-compat"),
}

WORKFLOW_SLOT_FILES: dict[str, Path] = {
    "generic": WORKFLOWS_DIR / "generic-ipa-builder.yml",
    "controls": WORKFLOWS_DIR / "controls-editor.yml",
}

ALLOWED_SECRETS = {
    "Keys_URL",
    "Game_URL",
    "Update_URL",
    "DLC_URL",
    "UPSTREAM_TRACKER_TOKEN",
}

FORBIDDEN_WORKFLOW_STRINGS = (
    "pr merge",
    "--auto",
    "auto-merge",
)

HEX40_RE = re.compile(r"^[0-9a-f]{40}$")
SECRET_REF_RE = re.compile(
    r"\bsecrets(?:\.([A-Za-z0-9_]+)|\[\s*['\"]([^'\"]+)['\"]\s*\])"
)
PRIVATE_KEY_RE = re.compile(
    r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----|\bPRIVATE KEY\b",
)
EXPERIMENTS_REF_RE = re.compile(
    r"experiments/pocket-settings|pocket-steps\.reference\.yml"
)


def extract_checkout_pins(doc: Any) -> dict[str, list[str]]:
    """Extract repository -> [ref, ...] from checkout steps in a parsed workflow."""
    pins: dict[str, list[str]] = {}
    if not isinstance(doc, dict):
        return pins
    jobs = doc.get("jobs")
    if not isinstance(jobs, dict):
        return pins
    for job in jobs.values():
        if not isinstance(job, dict):
            continue
        steps = job.get("steps")
        if not isinstance(steps, list):
            continue
        for step in steps:
            if not isinstance(step, dict):
                continue
            with_cfg = step.get("with")
            if not isinstance(with_cfg, dict):
                continue
            if "repository" in with_cfg:
                repo = str(with_cfg["repository"])
                ref = str(with_cfg.get("ref", ""))
                pins.setdefault(repo, []).append(ref)
    return pins


def extract_inline_checkout_pins_text(text: str) -> dict[str, list[str]]:
    """Also verify inline `repository:` + `ref:` pairs directly in raw YAML text."""
    pins: dict[str, list[str]] = {}
    lines = text.splitlines()
    for idx, line in enumerate(lines):
        stripped = line.strip()
        if not stripped.startswith("repository:"):
            continue
        repo = stripped.split(":", 1)[1].strip().strip("'\"")
        found_ref = ""
        base_indent = len(line) - len(line.lstrip())
        for j in range(idx + 1, min(idx + 12, len(lines))):
            cand = lines[j]
            cand_strip = cand.strip()
            if not cand_strip or cand_strip.startswith("#"):
                continue
            cand_indent = len(cand) - len(cand.lstrip())
            if cand_indent < base_indent or cand_strip.startswith("- "):
                break
            if cand_strip.startswith("ref:"):
                found_ref = cand_strip.split(":", 1)[1].strip().strip("'\"")
                break
        pins.setdefault(repo, []).append(found_ref)
    return pins


def iter_tracked_text_files(root: Path) -> list[Path]:
    skip_dirs = {".git", "__pycache__", ".venv", "node_modules"}
    result: list[Path] = []
    for path in sorted(root.rglob("*")):
        if any(part in skip_dirs for part in path.parts):
            continue
        if path.is_file():
            result.append(path)
    return result


def main() -> int:
    errors: list[str] = []

    # 1. Parse all .github/workflows/*.yml with PyYAML + check forbidden strings & secrets
    if not WORKFLOWS_DIR.is_dir():
        errors.append(f"Missing workflows directory: {WORKFLOWS_DIR}")
        workflow_files: list[Path] = []
    else:
        workflow_files = sorted(WORKFLOWS_DIR.glob("*.yml")) + sorted(
            WORKFLOWS_DIR.glob("*.yaml")
        )
        if not workflow_files:
            errors.append("No workflow YAML files found in .github/workflows/")

    parsed_workflows: dict[Path, Any] = {}
    raw_workflows: dict[Path, str] = {}

    for wf in workflow_files:
        rel = wf.relative_to(REPO_ROOT)
        try:
            text = wf.read_text(encoding="utf-8")
        except Exception as exc:
            errors.append(f"{rel}: failed to read file: {exc}")
            continue
        raw_workflows[wf] = text

        try:
            doc = yaml.safe_load(text)
            if not isinstance(doc, dict):
                errors.append(f"{rel}: YAML top-level structure is not a mapping")
            else:
                parsed_workflows[wf] = doc
        except Exception as exc:
            errors.append(f"{rel}: YAML parse failed: {exc}")

        for forbidden in FORBIDDEN_WORKFLOW_STRINGS:
            if forbidden in text:
                errors.append(
                    f"{rel}: contains forbidden string {forbidden!r}"
                )

        for match in SECRET_REF_RE.finditer(text):
            sec_name = match.group(1) or match.group(2)
            if sec_name not in ALLOWED_SECRETS:
                errors.append(
                    f"{rel}: references unallowed secret {sec_name!r} "
                    f"(allowed: {sorted(ALLOWED_SECRETS)})"
                )

    # 2. Check manifests/engines.json structure, tracks, upstreams, and 40-hex pins
    manifest: dict[str, Any] | None = None
    if not MANIFEST_PATH.is_file():
        errors.append(f"Missing manifest: {MANIFEST_PATH.relative_to(REPO_ROOT)}")
    else:
        try:
            manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
        except Exception as exc:
            errors.append(f"manifests/engines.json: invalid JSON: {exc}")

    if isinstance(manifest, dict):
        if manifest.get("version") != 1:
            errors.append(
                f"manifests/engines.json: expected version == 1, got {manifest.get('version')!r}"
            )
        tracks = manifest.get("tracks")
        if not isinstance(tracks, dict):
            errors.append("manifests/engines.json: 'tracks' must be an object")
        else:
            actual_track_keys = set(tracks.keys())
            expected_track_keys = set(EXPECTED_TRACKS.keys())
            if actual_track_keys != expected_track_keys:
                errors.append(
                    f"manifests/engines.json: track keys {sorted(actual_track_keys)} "
                    f"do not match expected {sorted(expected_track_keys)}"
                )

            for track_id, (exp_repo, exp_branch) in EXPECTED_TRACKS.items():
                entry = tracks.get(track_id)
                if not isinstance(entry, dict):
                    errors.append(f"manifests/engines.json: track '{track_id}' missing or invalid")
                    continue
                upstream = entry.get("upstream")
                if not isinstance(upstream, dict):
                    errors.append(
                        f"manifests/engines.json: track '{track_id}' missing upstream object"
                    )
                else:
                    if upstream.get("repo") != exp_repo or upstream.get("branch") != exp_branch:
                        errors.append(
                            f"manifests/engines.json: track '{track_id}' upstream "
                            f"{upstream!r} != expected repo={exp_repo!r}, branch={exp_branch!r}"
                        )
                wf_pins = entry.get("workflows")
                if not isinstance(wf_pins, dict) or set(wf_pins.keys()) != set(
                    WORKFLOW_SLOT_FILES.keys()
                ):
                    errors.append(
                        f"manifests/engines.json: track '{track_id}' workflows must have "
                        f"exact keys {sorted(WORKFLOW_SLOT_FILES.keys())}"
                    )
                    continue

                for slot_name, wf_path in WORKFLOW_SLOT_FILES.items():
                    pin = wf_pins.get(slot_name)
                    if not isinstance(pin, str) or not HEX40_RE.match(pin):
                        errors.append(
                            f"manifests/engines.json: {track_id}.{slot_name} pin {pin!r} "
                            "is not a 40-char lowercase hex SHA"
                        )
                        continue

                    # 3. Verify manifest pin matches inline repository+ref in workflow
                    if wf_path not in parsed_workflows:
                        errors.append(
                            f"Missing or unparseable builder workflow: "
                            f"{wf_path.relative_to(REPO_ROOT)}"
                        )
                        continue

                    yaml_pins = extract_checkout_pins(parsed_workflows[wf_path])
                    text_pins = extract_inline_checkout_pins_text(raw_workflows[wf_path])

                    repo_refs_yaml = yaml_pins.get(exp_repo, [])
                    repo_refs_text = text_pins.get(exp_repo, [])
                    wf_rel = wf_path.relative_to(REPO_ROOT)

                    if len(repo_refs_yaml) != 1 or repo_refs_yaml[0] != pin:
                        errors.append(
                            f"{wf_rel}: checkout ref for {exp_repo} in parsed YAML is "
                            f"{repo_refs_yaml!r}, expected [{pin!r}]"
                        )
                    if len(repo_refs_text) != 1 or repo_refs_text[0] != pin:
                        errors.append(
                            f"{wf_rel}: inline repository+ref for {exp_repo} is "
                            f"{repo_refs_text!r}, expected [{pin!r}]"
                        )

    # 4. Ensure no workflow references experiments/pocket-settings
    for wf, text in raw_workflows.items():
        if EXPERIMENTS_REF_RE.search(text):
            errors.append(
                f"{wf.relative_to(REPO_ROOT)}: must not reference inactive experiments/pocket-settings files"
            )

    # 5. Scan repository files for PRIVATE KEY material
    this_file = Path(__file__).resolve()
    for path in iter_tracked_text_files(REPO_ROOT):
        if path.resolve() == this_file:
            continue
        try:
            content = path.read_bytes().decode("utf-8", errors="ignore")
        except Exception:
            continue
        if PRIVATE_KEY_RE.search(content):
            errors.append(
                f"{path.relative_to(REPO_ROOT)}: contains forbidden key material marker"
            )

    if errors:
        print("PREFLIGHT FAILED (L0):", file=sys.stderr)
        for err in errors:
            print(f"  - {err}", file=sys.stderr)
        return 1

    print(
        f"PREFLIGHT PASSED (L0): {len(workflow_files)} workflows parsed, "
        f"{len(EXPECTED_TRACKS) * len(WORKFLOW_SLOT_FILES)} engine pins verified, "
        "secrets allowlist and merge/key guards clean."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
