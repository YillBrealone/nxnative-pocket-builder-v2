#!/usr/bin/env python3
"""Single-slot upstream engine pin updater for nxnative-pocket-builder-v2.

Usage:
  python3 tools/track_upstream.py --track {nx2apple,standard,a12z-legacy} \
      --workflow {generic,controls} [--dry-run] [--upstream-sha <40-hex>]
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
MANIFEST_PATH = REPO_ROOT / "manifests" / "engines.json"

WORKFLOW_FILES = {
    "generic": REPO_ROOT / ".github" / "workflows" / "generic-ipa-builder.yml",
    "controls": REPO_ROOT / ".github" / "workflows" / "controls-editor.yml",
}

TRACK_CHOICES = ("nx2apple", "standard", "a12z-legacy")
WORKFLOW_CHOICES = ("generic", "controls")
HEX40_RE = re.compile(r"^[0-9a-f]{40}$")


def github_api_get_json(url: str) -> dict:
    headers = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "nxnative-pocket-builder-v2-tracker",
    }
    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))


def resolve_upstream_head(repo: str, branch: str) -> str:
    url = f"https://api.github.com/repos/{repo}/commits/{branch}"
    data = github_api_get_json(url)
    sha = str(data.get("sha", "")).strip().lower()
    if not HEX40_RE.match(sha):
        raise RuntimeError(f"Unexpected commit SHA from {url}: {sha!r}")
    return sha


def fetch_ahead_by(repo: str, base_sha: str, head_sha: str) -> str:
    if base_sha == head_sha:
        return "0"
    url = f"https://api.github.com/repos/{repo}/compare/{base_sha}...{head_sha}"
    try:
        data = github_api_get_json(url)
        ahead_by = data.get("ahead_by")
        if isinstance(ahead_by, int):
            return str(ahead_by)
    except urllib.error.HTTPError as exc:
        return f"unknown (HTTP {exc.code})"
    except Exception as exc:
        return f"unknown ({exc})"
    return "unknown"


def update_single_workflow_ref(
    wf_path: Path, upstream_repo: str, expected_old_sha: str, new_sha: str
) -> str:
    text = wf_path.read_text(encoding="utf-8")
    lines = text.splitlines(keepends=True)

    match_indices: list[tuple[int, int]] = []
    for i, line in enumerate(lines):
        if line.strip() != f"repository: {upstream_repo}":
            continue
        base_indent = len(line) - len(line.lstrip())
        ref_line_idx = None
        for j in range(i + 1, min(i + 12, len(lines))):
            cand = lines[j]
            cand_strip = cand.strip()
            if not cand_strip or cand_strip.startswith("#"):
                continue
            cand_indent = len(cand) - len(cand.lstrip())
            if cand_indent < base_indent or cand_strip.startswith("- "):
                break
            if cand_strip.startswith("ref:"):
                ref_line_idx = j
                break
        if ref_line_idx is None:
            raise RuntimeError(
                f"{wf_path.relative_to(REPO_ROOT)}: found 'repository: {upstream_repo}' "
                f"at line {i + 1} without a following 'ref:' line"
            )
        match_indices.append((i, ref_line_idx))

    if len(match_indices) != 1:
        raise RuntimeError(
            f"{wf_path.relative_to(REPO_ROOT)}: expected exactly 1 checkout block for "
            f"{upstream_repo}, found {len(match_indices)}"
        )

    _, ref_idx = match_indices[0]
    ref_line = lines[ref_idx]
    current_inline = ref_line.strip().split(":", 1)[1].strip().strip("'\"")
    if current_inline != expected_old_sha:
        raise RuntimeError(
            f"{wf_path.relative_to(REPO_ROOT)}: inline ref {current_inline!r} does not "
            f"match manifest pin {expected_old_sha!r}"
        )

    indent = ref_line[: len(ref_line) - len(ref_line.lstrip())]
    newline = "\r\n" if ref_line.endswith("\r\n") else "\n"
    lines[ref_idx] = f"{indent}ref: {new_sha}{newline}"
    return "".join(lines)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Resolve upstream HEAD and update a single (track, workflow) pin slot."
    )
    parser.add_argument(
        "--track",
        required=True,
        choices=TRACK_CHOICES,
        help="Engine track in manifests/engines.json",
    )
    parser.add_argument(
        "--workflow",
        required=True,
        choices=WORKFLOW_CHOICES,
        help="Target workflow slot (generic or controls)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Report current/HEAD/ahead status without modifying files",
    )
    parser.add_argument(
        "--upstream-sha",
        default=None,
        help="Optional explicit 40-char hex SHA instead of querying GitHub commits API",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()

    manifest_raw = MANIFEST_PATH.read_text(encoding="utf-8")
    manifest = json.loads(manifest_raw)

    track_entry = manifest["tracks"][args.track]
    upstream_repo = track_entry["upstream"]["repo"]
    upstream_branch = track_entry["upstream"]["branch"]
    current_pin = track_entry["workflows"][args.workflow]

    if not HEX40_RE.match(current_pin):
        raise SystemExit(f"Invalid current manifest pin for {args.track}/{args.workflow}: {current_pin!r}")

    wf_path = WORKFLOW_FILES[args.workflow]
    if not wf_path.is_file():
        raise SystemExit(f"Missing workflow file: {wf_path}")

    if args.upstream_sha is not None:
        head_sha = args.upstream_sha.strip().lower()
        if not HEX40_RE.match(head_sha):
            raise SystemExit(f"--upstream-sha must be a 40-character lowercase hex SHA, got {args.upstream_sha!r}")
    else:
        head_sha = resolve_upstream_head(upstream_repo, upstream_branch)

    # Always validate single-match and manifest consistency in target workflow before reporting/writing
    updated_wf_text = update_single_workflow_ref(
        wf_path=wf_path,
        upstream_repo=upstream_repo,
        expected_old_sha=current_pin,
        new_sha=head_sha,
    )

    if args.upstream_sha is not None and head_sha == current_pin:
        ahead_by = "0"
    else:
        ahead_by = fetch_ahead_by(upstream_repo, current_pin, head_sha)

    print(f"track: {args.track}")
    print(f"workflow: {args.workflow} ({wf_path.relative_to(REPO_ROOT)})")
    print(f"upstream: {upstream_repo}@{upstream_branch}")
    print(f"current_pin: {current_pin}")
    print(f"upstream_head: {head_sha}")
    print(f"commits_ahead: {ahead_by}")

    if head_sha == current_pin:
        print("status: up-to-date (no changes needed)")
        return 0

    if args.dry_run:
        print("status: update-available (dry-run, no files written)")
        return 0

    wf_path.write_text(updated_wf_text, encoding="utf-8")
    track_entry["workflows"][args.workflow] = head_sha
    MANIFEST_PATH.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(f"status: updated {args.track}/{args.workflow} -> {head_sha}")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(1)
