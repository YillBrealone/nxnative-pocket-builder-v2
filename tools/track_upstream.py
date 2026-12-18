#!/usr/bin/env python3
"""Controlled upstream engine tracker for nxnative-pocket-builder-v2.

Checks the configured upstream repository/branch for one track + workflow slot
in `manifests/engines.json`, compares against the currently pinned commit SHA,
and optionally updates both `manifests/engines.json` and the matching workflow
YAML cleanly (never auto-merging).

Usage:
  python3 tools/track_upstream.py --dry-run
  python3 tools/track_upstream.py --track nx2apple --slot nx2apple --target-sha <40-hex> --write
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import sys
import urllib.error
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
MANIFEST_PATH = ROOT / "manifests" / "engines.json"
WORKFLOWS_DIR = ROOT / ".github" / "workflows"

SLOT_WORKFLOWS = {
    "nx2apple": WORKFLOWS_DIR / "nx2apple-ipa-builder.yml",
    "standard": WORKFLOWS_DIR / "nxnative-standard-ipa-builder.yml",
    "compat": WORKFLOWS_DIR / "nxnative-compat-ipa-builder.yml",
}

HEX40_RE = re.compile(r"^[0-9a-f]{40}$")


def github_get_json(url: str) -> dict:
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "nxnative-pocket-builder-v2-tracker",
    }
    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))


def github_get_raw_file(repo: str, ref: str, path: str) -> str | None:
    url = f"https://raw.githubusercontent.com/{repo}/{ref}/{path}"
    req = urllib.request.Request(url, headers={"User-Agent": "nxnative-pocket-builder-v2-tracker"})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return resp.read().decode("utf-8", errors="replace").strip()
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return None
        raise


def resolve_branch_head(repo: str, branch: str) -> tuple[str, str] | None:
    """Return (sha, first line) for the branch head, or None when upstream no longer has it.

    Upstream repos delete and rename branches (widmonstertony/nxnative's ios16-ios17-compat
    was merged into main and removed on 2026-12-16); the commits endpoint answers 422 and the
    branches endpoint 404 for a name that matches no ref. A gone branch is information, not a
    crash: the caller keeps the existing pin and says so.
    """
    try:
        data = github_get_json(f"https://api.github.com/repos/{repo}/commits/{branch}")
    except urllib.error.HTTPError as exc:
        if exc.code in (404, 422):
            return None
        raise
    sha = data["sha"].lower()
    first_line = (data.get("commit", {}).get("message", "") or "").splitlines()[0] if data.get("commit") else ""
    return sha, first_line


def update_workflow_pin(wf_path: Path, repo: str, old_sha: str, new_sha: str) -> bool:
    text = wf_path.read_text(encoding="utf-8")
    pattern = re.compile(
        rf"(repository:\s*{re.escape(repo)}\b[\s\S]*?ref:\s*){re.escape(old_sha)}\b"
    )
    new_text, count = pattern.subn(rf"\g<1>{new_sha}", text, count=1)
    if count != 1:
        raise RuntimeError(
            f"Expected exactly 1 checkout ref match for {repo}@{old_sha} in {wf_path.name}, found {count}"
        )
    wf_path.write_text(new_text, encoding="utf-8")
    return new_text != text


def write_github_outputs(outputs: dict[str, str]) -> None:
    out_path = os.environ.get("GITHUB_OUTPUT")
    if not out_path:
        return
    with open(out_path, "a", encoding="utf-8") as f:
        for k, v in outputs.items():
            f.write(f"{k}={v}\n")


def run_dry_check(manifest: dict) -> int:
    tracks = manifest["tracks"]
    print("Upstream status report (dry-run):")
    for track_id, tdata in tracks.items():
        repo = tdata["repository"]
        branch = tdata["branch"]
        resolved = resolve_branch_head(repo, branch)
        print(f"\n[{track_id}] {repo}@{branch}")
        if resolved is None:
            print("  Upstream HEAD : (gone - this branch no longer exists upstream)")
            for slot, cur_sha in tdata["workflow_pins"].items():
                print(f"  Slot {slot:<8} : {cur_sha} -> PIN KEPT (no upstream branch to track)")
            continue
        head_sha, msg = resolved
        print(f"  Upstream HEAD : {head_sha} ({msg[:72]})")
        for slot, cur_sha in tdata["workflow_pins"].items():
            state = "UP-TO-DATE" if cur_sha == head_sha else "UPDATE AVAILABLE"
            print(f"  Slot {slot:<8} : {cur_sha} -> {state}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Check or update a single upstream engine pin.")
    parser.add_argument("--track", choices=("nx2apple", "standard", "compat"))
    parser.add_argument("--slot", choices=("nx2apple", "standard", "compat"))
    parser.add_argument("--target-sha", default="", help="Explicit 40-char commit SHA (defaults to branch HEAD)")
    parser.add_argument("--write", action="store_true", help="Write updated pin to manifest and workflow YAML")
    parser.add_argument("--dry-run", action="store_true", help="Check all tracks against live GitHub HEADs")
    args = parser.parse_args()

    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))

    if args.dry_run:
        return run_dry_check(manifest)

    if not args.track or not args.slot:
        parser.error("--track and --slot are required unless --dry-run is set")

    tdata = manifest["tracks"][args.track]
    if args.slot not in tdata["workflow_pins"]:
        parser.error(
            f"Track '{args.track}' does not have slot '{args.slot}' "
            f"(available: {list(tdata['workflow_pins'])})"
        )

    repo = tdata["repository"]
    branch = tdata["branch"]
    old_sha = tdata["workflow_pins"][args.slot]

    if args.target_sha.strip():
        new_sha = args.target_sha.strip().lower()
        if not HEX40_RE.match(new_sha):
            raise SystemExit(f"Invalid --target-sha '{args.target_sha}': expected 40 lowercase hex chars")
        commit_data = github_get_json(f"https://api.github.com/repos/{repo}/commits/{new_sha}")
        commit_subject = (commit_data.get("commit", {}).get("message", "") or "").splitlines()[0]
    else:
        resolved = resolve_branch_head(repo, branch)
        if resolved is None:
            print(
                f"::warning title=Upstream branch gone::{args.track}/{args.slot}: {repo}@{branch} no longer exists "
                f"upstream (it may have been merged or renamed). Keeping pin {old_sha[:12]}. Update the track's "
                f"'branch' in manifests/engines.json if it moved, or pass --target-sha to pin deliberately."
            )
            write_github_outputs(
                {"changed": "false", "old_sha": old_sha, "new_sha": old_sha, "repo": repo, "commit_subject": ""}
            )
            return 0
        new_sha, commit_subject = resolved

    if new_sha == old_sha:
        print(f"{args.track}/{args.slot} ({repo}) is already at {new_sha}; nothing to update.")
        write_github_outputs(
            {
                "changed": "false",
                "old_sha": old_sha,
                "new_sha": new_sha,
                "repo": repo,
                "commit_subject": commit_subject,
            }
        )
        return 0

    upstream_ref_pin = None
    if args.track == "nx2apple":
        raw_up = github_get_raw_file(repo, new_sha, ".upstream-ref")
        if raw_up and HEX40_RE.match(raw_up.lower()):
            upstream_ref_pin = raw_up.lower()

    print(f"Candidate update for {args.track}/{args.slot} ({repo}):")
    print(f"  Old SHA : {old_sha}")
    print(f"  New SHA : {new_sha} ({commit_subject})")
    if upstream_ref_pin:
        print(f"  NX2 .upstream-ref : {upstream_ref_pin}")

    if args.write:
        wf_path = SLOT_WORKFLOWS[args.slot]
        update_workflow_pin(wf_path, repo, old_sha, new_sha)
        tdata["workflow_pins"][args.slot] = new_sha
        if upstream_ref_pin and "upstream_nxnative_pin" in tdata:
            tdata["upstream_nxnative_pin"][args.slot] = upstream_ref_pin
        manifest["updated_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        MANIFEST_PATH.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        print(f"Updated {wf_path.relative_to(ROOT)} and manifests/engines.json.")

    write_github_outputs(
        {
            "changed": "true",
            "old_sha": old_sha,
            "new_sha": new_sha,
            "short_new": new_sha[:12],
            "short_old": old_sha[:12],
            "repo": repo,
            "commit_subject": commit_subject,
        }
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
