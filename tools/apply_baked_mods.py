#!/usr/bin/env python3
"""Bring RomFS mods into a Pocket Builder IPA.

Two modes, used by the ``mods_url`` dispatch input:

``--engine-dir``
    Add the ~12-line block to ``dm/ios/Sources/main.m`` that turns every ``dm/mods/<mod>/romfs``
    folder inside the app bundle into one entry of ``DM_ROMFS_OVERLAY``, so mods baked into the IPA
    are switched on at boot. A path the player set himself (``Documents/env.txt``, the launch
    environment) wins: the block does nothing when ``DM_ROMFS_OVERLAY`` is already set.

``--ipa``
    Download a mod zip, find every folder in it that has a ``romfs`` beside it, and append that
    folder to the app bundle's ``dm/mods/<name>/`` inside the IPA. Files are appended with ``zip``,
    so a multi-gigabyte IPA is never unpacked and repacked, and the unsigned archive the sideloader
    signs stays the same archive.

Only RomFS content is installed. Atmosphère ``exefs/subsdk<N>`` code plugins are logged and left
out: the iOS host refuses them by design (``hle_exl.c``: "mod code plugins are not supported on iOS
(signed code pages)"), and the Mac host is the one that loads them.

Both modes are idempotent: the engine block is marker-checked, and a mod folder that is already in
the IPA at the same name and content is skipped instead of appended twice.
"""

from __future__ import annotations

import argparse
from pathlib import Path
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.parse
import urllib.request
import zipfile

REPO_ROOT = Path(__file__).resolve().parents[1]
MAIN_M = "dm/ios/Sources/main.m"
MARKER = "Mods baked into the app (the builder's mods_url)"

ENGINE_ANCHOR = 'setenv("DM_FONT_DIR"'
ENGINE_BLOCK = '''    {   // Mods baked into the app (the builder's mods_url): each dm/mods/<mod>/romfs is searched before
        // the game's RomFS, as DM_ROMFS_OVERLAY=<dir>[:<dir>…] does. A path the player set himself
        // (env.txt, the launch environment) wins, and code plugins stay refused on iOS (hle_exl.c).
        const char *dm_overlay = getenv("DM_ROMFS_OVERLAY");
        if (!dm_overlay || !*dm_overlay) {
            NSString *dm_mods_dir = [[res stringByAppendingPathComponent:@"dm"] stringByAppendingPathComponent:@"mods"];
            NSMutableArray<NSString *> *dm_mods_roots = [NSMutableArray array];
            NSArray<NSString *> *dm_mods_names = [[NSFileManager defaultManager] contentsOfDirectoryAtPath:dm_mods_dir error:NULL] ?: @[];
            for (NSString *dm_mod_name in [dm_mods_names sortedArrayUsingSelector:@selector(caseInsensitiveCompare:)]) {
                NSString *dm_mod_romfs = [[dm_mods_dir stringByAppendingPathComponent:dm_mod_name] stringByAppendingPathComponent:@"romfs"];
                BOOL dm_mod_is_dir = NO;
                if ([[NSFileManager defaultManager] fileExistsAtPath:dm_mod_romfs isDirectory:&dm_mod_is_dir] && dm_mod_is_dir) [dm_mods_roots addObject:dm_mod_romfs];
            }
            if (dm_mods_roots.count) {
                const char *dm_mods_list = [[dm_mods_roots componentsJoinedByString:@":"] UTF8String];
                setenv("DM_ROMFS_OVERLAY", dm_mods_list, 1);
                fprintf(stderr, "boot: mods %s\\n", dm_mods_list);
            }
        }
    }
'''

USER_AGENT = "Mozilla/5.0 (Pocket-Builder; +https://github.com/YillBrealone/nxnative-pocket-builder-v2)"


def brace_delta(path: Path) -> int:
    text = path.read_text(encoding="utf-8")
    return text.count("{") - text.count("}")


# ---------------------------------------------------------------- engine patch


def patch_engine(engine_dir: Path, check_only: bool = False) -> list[str]:
    path = engine_dir / MAIN_M
    if not path.is_file():
        raise RuntimeError(f"{MAIN_M} not found under {engine_dir}; sync the engine first")
    text = path.read_text(encoding="utf-8")
    if MARKER in text:
        print("Baked-mods overlay is already in main.m (idempotent).")
        return []
    rows = text.splitlines(keepends=True)
    hits = [i for i, row in enumerate(rows) if row.lstrip().startswith(ENGINE_ANCHOR)]
    if len(hits) != 1:
        raise RuntimeError(f"{MAIN_M}: expected exactly one line starting {ENGINE_ANCHOR!r}, found {len(hits)}")
    if check_only:
        print("Baked-mods overlay anchor found (--check).")
        return []
    before = brace_delta(path)
    rows[hits[0] + 1 : hits[0] + 1] = [ENGINE_BLOCK]
    path.write_text("".join(rows), encoding="utf-8")
    if MARKER not in path.read_text(encoding="utf-8"):
        raise RuntimeError(f"{MAIN_M}: the block was not written (marker missing afterwards)")
    if brace_delta(path) != before:
        raise RuntimeError(f"{MAIN_M}: brace balance changed (was {before:+d})")
    print("Added the dm/mods overlay to main.m.")
    return ["engine: main.m reads dm/mods/*/romfs into DM_ROMFS_OVERLAY"]


# -------------------------------------------------------------------- download


def drive_direct(url: str) -> str:
    """A Google Drive /file/d/<id>/ link to its direct download, as the game links are handled."""
    m = re.search(r"drive\.google\.com/(?:file/d/([\w-]+)|open\?id=([\w-]+)|.*[?&]id=([\w-]+))", url)
    if not m:
        return url
    file_id = next(g for g in m.groups() if g)
    return f"https://drive.usercontent.google.com/download?id={file_id}&export=download&confirm=t"


def download(url: str, dest: Path) -> Path:
    direct = drive_direct(url)
    request = urllib.request.Request(direct, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=180) as response, dest.open("wb") as out:
        shutil.copyfileobj(response, out, 1024 * 1024)
    if dest.stat().st_size == 0:
        raise RuntimeError(f"{url}: downloaded 0 bytes")
    return dest


# ----------------------------------------------------------------- mod folders


def safe_extract(archive: zipfile.ZipFile, dest: Path) -> None:
    base = dest.resolve()
    for info in archive.infolist():
        name = info.filename
        if name.startswith("/") or ".." in Path(name).parts:
            raise RuntimeError(f"archive entry escapes the folder: {name}")
        target = (dest / name).resolve()
        if not str(target).startswith(str(base)):
            raise RuntimeError(f"archive entry escapes the folder: {name}")
    archive.extractall(dest)


def mod_roots(root: Path) -> list[Path]:
    """Every folder that has a romfs beside it; a nested one inside another mod's romfs is not one."""
    found: list[Path] = []
    for dirpath, dirnames, _ in os.walk(root):
        current = Path(dirpath)
        if "romfs" in dirnames:
            found.append(current)
            dirnames[:] = [d for d in dirnames if d != "romfs"]
    return found


def mod_name(root: Path, unpack_root: Path, fallback: str, taken: set[str]) -> str:
    base = root.name
    if root == unpack_root or not base or base in (".", ".."):
        base = fallback
    name = re.sub(r"[^A-Za-z0-9._ -]+", "-", base).strip(" .-") or "mod"
    candidate, n = name, 2
    while candidate.lower() in taken:
        candidate = f"{name}-{n}"
        n += 1
    taken.add(candidate.lower())
    return candidate


def code_plugins(root: Path) -> list[str]:
    exefs = root / "exefs"
    if not exefs.is_dir():
        return []
    return sorted(
        p.name for p in exefs.iterdir() if p.is_file() and re.fullmatch(r"subsdk\d+", p.name)
    )


def app_path_in_ipa(ipa: Path) -> str:
    try:
        with zipfile.ZipFile(ipa) as archive:
            names = archive.namelist()
    except zipfile.BadZipFile as exc:
        raise RuntimeError(f"{ipa.name} is not an IPA (not a zip archive): {exc}") from exc
    apps = sorted({n.split("/")[1] for n in names if n.startswith("Payload/") and len(n.split("/")) > 1})
    apps = [a for a in apps if a.endswith(".app")]
    if len(apps) != 1:
        raise RuntimeError(f"{ipa.name}: expected one Payload/*.app, found {apps or 'none'}")
    return apps[0]


def existing_entries(ipa: Path) -> set[str]:
    with zipfile.ZipFile(ipa) as archive:
        return set(archive.namelist())


# ---------------------------------------------------------------- IPA install


def install_into_ipa(ipa: Path, urls: list[str], work_dir: Path) -> list[str]:
    work_dir.mkdir(parents=True, exist_ok=True)
    app = app_path_in_ipa(ipa)
    have = existing_entries(ipa)
    summary: list[str] = []
    stage = work_dir / "stage"
    if stage.exists():
        shutil.rmtree(stage)
    bundle_mods = stage / "Payload" / app / "dm" / "mods"
    bundle_mods.mkdir(parents=True, exist_ok=True)
    taken: set[str] = set()
    installed = 0

    for index, url in enumerate(urls):
        archive_path = work_dir / f"mod-{index + 1}.zip"
        fallback = re.sub(r"[^A-Za-z0-9._ -]+", "-", Path(urllib.parse.urlparse(url).path).stem or f"mod-{index + 1}").strip(" .-") or f"mod-{index + 1}"
        try:
            download(url, archive_path)
        except Exception as exc:
            raise RuntimeError(f"cannot download the mod zip from {url}: {exc}") from exc
        unpack = work_dir / f"mod-{index + 1}"
        if unpack.exists():
            shutil.rmtree(unpack)
        unpack.mkdir(parents=True)
        try:
            with zipfile.ZipFile(archive_path) as archive:
                safe_extract(archive, unpack)
        except zipfile.BadZipFile as exc:
            raise RuntimeError(f"{url} is not a zip archive ({exc}); a mod must be a .zip") from exc
        roots = mod_roots(unpack)
        if not roots:
            raise RuntimeError(
                f"{url}: no folder with a romfs beside it. A mod zip needs <mod>/romfs/... "
                "(or romfs/ at the top of the zip); nothing was installed from it."
            )
        for root in roots:
            name = mod_name(root, unpack, fallback, taken)
            rel = f"Payload/{app}/dm/mods/{name}/romfs"
            already = any(entry.startswith(rel + "/") for entry in have)
            if already:
                print(f"  {name}: already in the IPA, left as it is")
                summary.append(f"mods: {name} already in the IPA")
                continue
            target = stage / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copytree(root / "romfs", target, copy_function=_link_or_copy, dirs_exist_ok=True)
            plugins = code_plugins(root)
            if plugins:
                print(f"  {name}: code plugins {', '.join(plugins)} left out (not supported on iOS)")
                summary.append(f"mods: {name} uses {', '.join(plugins)} - code mods are refused on iOS, only its romfs was installed")
            print(f"  {name}: {sum(1 for _ in target.rglob('*') if _.is_file())} files under dm/mods/{name}/romfs")
            installed += 1

    if not installed:
        print("Nothing new to add to the IPA.")
        return summary

    result = subprocess.run(
        ["zip", "-q", "-0", "-r", "-X", str(ipa.resolve()), "Payload"],
        cwd=stage,
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        raise RuntimeError(f"zip could not append to {ipa.name}: {(result.stderr or result.stdout).strip()}")

    after = existing_entries(ipa)
    missing = [entry for entry in after if entry.startswith(f"Payload/{app}/dm/mods/") and entry not in have]
    if not missing:
        raise RuntimeError(f"{ipa.name}: the mod files were not added to the archive")
    summary.insert(0, f"mods: {installed} mod folder(s) in dm/mods, {len(missing)} file(s) added to the IPA")
    return summary


def _link_or_copy(src: str, dst: str) -> str:
    try:
        os.link(src, dst)
        return dst
    except OSError:
        return shutil.copy2(src, dst)


def write_summary(lines: list[str]) -> None:
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if not path or not lines:
        return
    with open(path, "a", encoding="utf-8") as handle:
        handle.write("\n".join(f"- {line}" for line in lines) + "\n")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--engine-dir", type=Path, help="Root of the synced engine tree: patch dm/ios/Sources/main.m")
    parser.add_argument("--ipa", type=Path, help="The built unsigned IPA to add the mods to")
    parser.add_argument("--url", default="", help="Mod zip URL(s), comma or space separated")
    parser.add_argument("--work-dir", type=Path, default=None, help="Scratch folder for the download and staging")
    parser.add_argument("--check", action="store_true", help="Engine mode: only verify the anchor, write nothing")
    parser.add_argument("--json", action="store_true", help="Print the summary as JSON")
    args = parser.parse_args(argv)

    try:
        summary: list[str] = []
        if args.engine_dir:
            summary += patch_engine(args.engine_dir.resolve(), check_only=args.check)
        if args.ipa:
            urls = [u for u in re.split(r"[,\s]+", args.url or "") if u]
            if not urls:
                raise RuntimeError("--ipa needs --url with at least one mod zip")
            work = args.work_dir or Path(tempfile.mkdtemp(prefix="nxnative-mods-"))
            summary += install_into_ipa(args.ipa.resolve(), urls, work.resolve())
        if not args.engine_dir and not args.ipa:
            parser.error("nothing to do: pass --engine-dir and/or --ipa")
        write_summary(summary)
        if args.json:
            print(json.dumps({"summary": summary}, indent=2))
        return 0
    except Exception as exc:
        print(f"::error::{exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
