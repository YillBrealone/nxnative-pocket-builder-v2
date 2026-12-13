#!/usr/bin/env python3
"""Fail when one of our patches no longer applies to the engine it is meant to change.

The failure this guards against is quiet. `apply_touch_editor.py` is only run when a build sets
``controls_editor``, and only after a fresh engine tree has been synced on a runner. So when
upstream refactors a file our patch edits, nothing fails: the next build simply drops the
feature, and the pull request that moved the pin is green.

That happened twice. NX2Apple and `seedds/nxnative` both replaced the ``dm_pad_layout_*`` API with
``dm_pad_custom_*`` on 2026-12-07/08, and our NX2Apple patch silently stopped applying while
``track-upstreams`` kept reporting the pins as healthy.

``check-patches`` fetches each track's pinned engine tree and checks every patch that track's
build applies, without syncing or building anything heavy:

* the compat track reads ``CLASSIC`` out of the branch's ``scripts/build_tonton_ios.py`` (or the
  ``--classic-pin`` the workflow passes), fetches that commit and runs the editor check;
* NX2Apple runs its own ``tools/engine.py sync``, because that is the tree the build patches;
* `standard` runs its patch through `apply_launcher_toggle.py`.

Exit code 1 when any patch no longer applies, with the failing hunks in the message.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "manifests" / "engines.json"
WORKFLOWS = ROOT / ".github" / "workflows"
TOOLS = ROOT / "tools"


class CheckFailed(RuntimeError):
    """A patch did not apply."""


def _run(cmd: list[str], cwd: Path | None = None, timeout: int = 1800) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout)


def _clone(repository: str, sha: str, dest: Path, depth: int = 1) -> None:
    """A shallow clone at one commit, falling back to a full clone when `sha` is not the tip."""
    url = f"https://github.com/{repository}"
    shallow = _run(["git", "clone", "-q", "--depth", str(depth), "--no-single-branch", url, str(dest)])
    if shallow.returncode == 0:
        got = _run(["git", "-C", str(dest), "cat-file", "-e", f"{sha}^{{commit}}"])
        if got.returncode == 0:
            _run(["git", "-C", str(dest), "checkout", "-q", sha])
            return
    shutil.rmtree(dest, ignore_errors=True)
    full = _run(["git", "clone", "-q", url, str(dest)], timeout=3600)
    if full.returncode != 0:
        raise CheckFailed(f"could not clone {repository}: {full.stderr.strip()[-400:]}")
    checkout = _run(["git", "-C", str(dest), "checkout", "-q", sha])
    if checkout.returncode != 0:
        raise CheckFailed(f"could not check out {sha[:12]} in {repository}: {checkout.stderr.strip()[-400:]}")


def _python_tool(tool: str, *args: str) -> subprocess.CompletedProcess:
    return _run([sys.executable, str(ROOT / "tools" / tool), *args])


def check_compat(work: Path) -> list[str]:
    """The editor on the classic export. Reads the pin the way the workflow does."""
    track = json.loads(MANIFEST.read_text())["tracks"]["compat"]
    branch_pin = track["workflow_pins"]["compat"]
    repo = work / "compat-repo"
    _clone(track["repository"], branch_pin, repo)

    # The workflow decides the classic revision; prefer an explicit --classic-pin, else the
    # manifest's classic_engine_pin, which preflight already keeps in step with the workflow.
    import re

    classic = track.get("classic_engine_pin", "")
    workflow = (WORKFLOWS / "nxnative-compat-ipa-builder.yml").read_text(encoding="utf-8")
    cli = re.search(r"--classic-pin\s+([0-9a-f]{40})", workflow)
    if cli:
        classic = cli.group(1)
    if classic and classic != branch_pin:
        got = _run(["git", "-C", str(repo), "cat-file", "-e", f"{classic}^{{commit}}"])
        if got.returncode != 0:
            _run(["git", "-C", str(repo), "fetch", "-q", "--depth=1", "origin", classic])

    export = work / "classic-cache"
    export.mkdir(parents=True, exist_ok=True)
    out = _python_tool("ci_helpers.py", "export-classic-compat",
                       "--repo-dir", str(repo), "--out-dir", str(export),
                       *(["--classic-pin", classic] if classic else []))
    if out.returncode != 0:
        raise CheckFailed(f"classic export failed: {(out.stderr or out.stdout).strip()[-600:]}")
    engine = next(export.glob("classic-*"), None)
    if engine is None:
        raise CheckFailed("classic export produced no engine directory")
    check = _python_tool("apply_touch_editor.py", "--engine-dir", str(engine), "--check")
    if check.returncode != 0:
        raise CheckFailed(f"touch editor does not apply to the compat classic tree:\n"
                          f"{(check.stderr or check.stdout).strip()[-1500:]}")
    # The shader step calls ios_metal.tools(), which 4bb2f47f does not define; the overlay restores it.
    # Guard it here so a re-sync to a tree that still lacks tools() cannot reach a build again.
    metal = engine / "dm/ios/tools/ios_metal.py"
    if metal.is_file():
        sys.path.insert(0, str(TOOLS))
        import classic_pin_overlay
        classic_pin_overlay.restore_ios_metal_tools(engine)
        if "def tools(" not in metal.read_text(encoding="utf-8"):
            raise CheckFailed(
                f"ios_metal.tools() is missing at {classic[:12]} and the overlay did not restore it; "
                "own_compilers.py would die with AttributeError: module 'ios_metal' has no attribute 'tools'")
    # The graft path (apply_touch_editor's bridge_editor_api) is what the build runs on this pin: the
    # menu's pad functions must land in DmGamepad_legacy.inc or GameMenu.o fails the link with
    # undefined dm_pad_* symbols. Run the real apply and read them back.
    applied = _python_tool("apply_touch_editor.py", "--engine-dir", str(engine), "--variant", "auto")
    if applied.returncode != 0:
        raise CheckFailed(f"touch editor did not apply to the compat classic tree:\n"
                          f"{(applied.stderr or applied.stdout).strip()[-1500:]}")
    inc = engine / "dm/ios/Sources/DmGamepad_legacy.inc"
    body = inc.read_text(encoding="utf-8", errors="replace") if inc.is_file() else ""
    for marker in ("menu_group_on", "menu_hide_key(b)", "g_menu_swap_face ? b ^ 1", "void dm_pad_scale_set",
                   "bool dm_pad_custom_offered", "bool dm_pad_custom_changed", "void dm_pad_custom_reset",
                   "void dm_pad_control_set", "bool dm_pad_tap(void)", "void dm_pad_tap_set",
                   "bool dm_pad_swap_face(void)", "void dm_pad_swap_face_set",
                   "- (void)applyLayout;"):
        if marker not in body:
            raise CheckFailed(f"the menu pad API is missing from DmGamepad_legacy.inc ({marker!r}); "
                              "GameMenu.o would fail the link with undefined dm_pad_* symbols")
    # loader.c keeps dm_sdk_modules / dm_sdk_swkbd_workbuf_offset / guest_next_sym for its own
    # branch; the legacy loader needs them too (hle_os.c, hle_swkbd.c, hle_stack_alloc.c and
    # hle_ro.c call them unconditionally), and front_ios.m keeps front_screenshot_take in its
    # modern branch while the menu calls it from GameMenu.swift.
    sys.path.insert(0, str(TOOLS))
    import classic_pin_overlay
    classic_pin_overlay.restore_loader_sdk_api(engine)
    classic_pin_overlay.restore_loader_mod0_scan(engine)
    classic_pin_overlay.restore_rewriter_header_guard(engine)
    classic_pin_overlay.restore_front_screenshot(engine)
    loader = engine / "dm/host/loader_legacy.inc"
    body = loader.read_text(encoding="utf-8", errors="replace") if loader.is_file() else ""
    for marker in ("int dm_sdk_modules", "size_t dm_sdk_swkbd_workbuf_offset", "void *guest_next_sym",
                   "found MOD0 at", "MOD0 dynamic offset out of range"):
        if marker not in body:
            raise CheckFailed(f"the loader SDK queries are missing from loader_legacy.inc ({marker!r}); "
                              "hle_os / hle_swkbd / hle_stack_alloc / hle_ro would fail the link")
    nso_code = engine / "dm/tools/nso_code.py"
    body = nso_code.read_text(encoding="utf-8", errors="replace") if nso_code.is_file() else ""
    for marker in ("road map (parse_dynamic)",):
        if marker not in body:
            raise CheckFailed(f"the module header guard is missing from nso_code.data_blocks ({marker!r}); "
                              "a code scan could rewrite a module's MOD0 words and the game would die in parse_dynamic at boot")
    patch_nso = engine / "dm/tools/patch_nso.py"
    body = patch_nso.read_text(encoding="utf-8", errors="replace") if patch_nso.is_file() else ""
    for marker in ("CONV_OK", "the MOD0 header at"):
        if marker not in body:
            raise CheckFailed(f"the header checks are missing from patch_nso.py ({marker!r}); "
                              "a rewrite that clobbers +4 or the MOD0 header would ship silently")
    front = engine / "dm/ios/Sources/front_ios_legacy.inc"
    body = front.read_text(encoding="utf-8", errors="replace") if front.is_file() else ""
    for marker in ("void front_screenshot_take(void)", "shot_import_photos"):
        if marker not in body:
            raise CheckFailed(f"the screenshot capture is missing from front_ios_legacy.inc ({marker!r}); "
                              "GameMenu.o would fail the link with an undefined front_screenshot_take")
    return [f"compat: touch editor applies to the classic tree at {classic[:12]}; "
            f"ios_metal.tools() present; menu pad API, loader SDK queries and screenshot land"]


def check_nx2apple(work: Path) -> list[str]:
    """The editor on NX2Apple's synced tree. Its patch edits what `engine.py sync` produces."""
    track = json.loads(MANIFEST.read_text())["tracks"]["nx2apple"]
    sha = track["workflow_pins"]["nx2apple"]
    repo = work / "nx2apple"
    _clone(track["repository"], sha, repo)
    sync = _run([sys.executable, "tools/engine.py", "sync"], cwd=repo, timeout=3600)
    if sync.returncode != 0:
        raise CheckFailed(f"NX2Apple engine sync failed: {(sync.stderr or sync.stdout).strip()[-800:]}")
    engine = repo / "engine"
    if not engine.is_dir():
        raise CheckFailed("NX2Apple engine sync produced no engine/ directory")
    check = _python_tool("apply_touch_editor.py", "--engine-dir", str(engine), "--variant", "nx2apple", "--check")
    if check.returncode != 0:
        raise CheckFailed(f"touch editor does not apply to the NX2Apple tree:\n"
                          f"{(check.stderr or check.stdout).strip()[-1500:]}")
    return [f"nx2apple: touch editor applies at {sha[:12]}"]


def check_standard(work: Path) -> list[str]:
    """The launcher toggle, the one patch the standard build applies."""
    track = json.loads(MANIFEST.read_text())["tracks"]["standard"]
    sha = track["workflow_pins"]["standard"]
    repo = work / "standard"
    _clone(track["repository"], sha, repo)
    check = _python_tool("apply_launcher_toggle.py", "--engine-dir", str(repo), "--check")
    if check.returncode != 0:
        raise CheckFailed(f"launcher toggle does not apply to the standard tree:\n"
                          f"{(check.stderr or check.stdout).strip()[-1500:]}")
    return [f"standard: launcher toggle applies at {sha[:12]}"]


TRACKS = {"compat": check_compat, "nx2apple": check_nx2apple, "standard": check_standard}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_check = sub.add_parser("check-patches", help="verify every track's patches still apply")
    p_check.add_argument("--track", action="append", choices=sorted(TRACKS),
                         help="check only these tracks (default: all)")
    p_check.add_argument("--keep", action="store_true", help="keep the cloned trees for inspection")
    args = parser.parse_args(argv)

    tracks = args.track or sorted(TRACKS)
    work = Path(tempfile.mkdtemp(prefix="pb-patchcheck-"))
    failures: list[str] = []
    notes: list[str] = []
    try:
        for name in tracks:
            print(f"== {name} ==", flush=True)
            slot = work / name
            slot.mkdir(parents=True, exist_ok=True)
            try:
                notes.extend(TRACKS[name](slot))
            except CheckFailed as exc:
                failures.append(f"{name}: {exc}")
                print(f"   FAILED: {exc}", flush=True)
    finally:
        if not args.keep:
            shutil.rmtree(work, ignore_errors=True)
        else:
            print(f"kept: {work}")

    print()
    for note in notes:
        print(f"  ok  {note}")
    if failures:
        print()
        for failure in failures:
            print(f"::error::{failure.splitlines()[0]}")
            for line in failure.splitlines()[1:]:
                print(f"         {line}")
        return 1
    print("\nEvery track's patches still apply.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
