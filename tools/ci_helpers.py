#!/usr/bin/env python3
"""Shared CI build, cache, GoFile upload, IPA inspection, and log-redaction helpers.

Subcommands:
- `smoke`: Early dependency & shader-tool verification before downloading game files
- `record-env`: Write version-only `nxnative-build-environment.json` & candidate constraints
- `prebuild-summary`: Write pre-build package, disk-space, and privacy summary
- `shader-hash`: Compute deterministic SHA-256 cache key over engine + toolchain + packages
- `stage-shader-cache`: Copy safe compiled iOS shader outputs (`ios`, `cache`, `pso_pairs.tsv`)
- `verify-romfs-handoff`: Validate `nxnative-romfs-handoff.json` and export `ROMFS_IMAGE_PATH`
- `inspect-ipa`: Verify IPA structure, compute SHA-256, and append installation notes to summary
- `env-defaults`: Write the bundled `dm/env.txt` for LAN play and/or a launcher-free start
- `upload-gofile`: Upload an IPA or separate `RomFS.img` to an expiring (~5h) GoFile guest folder
- `redact-logs`: Scrub URLs, IDs, and `prod.keys` values from engine build/survey text logs
- `export-classic-compat`: Export `widmonstertony/nxnative` classic iOS 16/17 tree (Python 3.11+ safe)
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import ipaddress
import json
import os
from pathlib import Path
import platform
import plistlib
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
from urllib.parse import parse_qsl, unquote, urlsplit
from urllib.request import Request, urlopen
import zipfile


def append_summary(text: str) -> None:
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as f:
            f.write(text)


def append_env(key: str, val: str) -> None:
    github_env = os.environ.get("GITHUB_ENV")
    if github_env:
        with open(github_env, "a", encoding="utf-8") as f:
            f.write(f"{key}={val}\n")


def cmd_smoke(args: argparse.Namespace) -> None:
    engine_dir = args.engine_dir.resolve()
    if sys.version_info < (3, 11):
        raise RuntimeError("Python 3.11 or newer is required")

    for cmd_name in ("xcodegen", "zstd", "glslangValidator", "unar", "gdown", "nsz"):
        if shutil.which(cmd_name) is None:
            raise RuntimeError(f"Required CLI utility missing from PATH: {cmd_name}")

    for mod_name in ("lz4.block", "capstone", "fontTools", "gdown", "nsz"):
        __import__(mod_name)

    import capstone
    import lz4.block

    cs = capstone.Cs(capstone.CS_ARCH_ARM64, capstone.CS_MODE_ARM)
    if next(cs.disasm(bytes.fromhex("c0035fd6"), 0)).mnemonic != "ret":
        raise RuntimeError("Capstone ARM64 disassembly smoke test failed")
    sample = b"NxNative Pocket Builder smoke test" * 4
    if lz4.block.decompress(lz4.block.compress(sample)) != sample:
        raise RuntimeError("lz4 round-trip smoke test failed")

    for sdk in ("macosx", "iphoneos"):
        r = subprocess.run(["xcrun", "--sdk", sdk, "metal", "--version"], capture_output=True, text=True)
        line = (r.stdout.splitlines() or [""])[0]
        if r.returncode != 0 or not line.startswith("Apple metal version "):
            raise RuntimeError(f"Metal compiler unavailable for SDK {sdk}: {line or r.stderr.strip()}")
        print(f"Metal ({sdk}): {line}")

    lock = shader_tool_lock(engine_dir)
    lines = [
        "## Early toolchain checks",
        f"- Engine track: `{args.track_label}`",
        "- Python libraries, compression, ARM64 disassembly, and macOS/iOS Metal SDKs verified.",
    ]
    if lock["checked"]:
        lines.append(
            f"- Bundled shader tools checked against this tree's `dmsh_chain.lock` ({lock['keys']} shared keys)."
        )
        metal_exact = lock["metal_exact"]
        lines.append(
            "- Runner Metal matches this lock verbatim: **"
            + ("yes" if metal_exact else "no - updated for the runner's Xcode" if metal_exact is not None else "not compared")
            + "**."
        )
        for warning in lock["warnings"]:
            lines.append(f"- Advisory: {warning}")
    lines.append("")
    append_summary("\n".join(lines) + "\n")
    print("Early toolchain and dependency checks passed.")


def shader_tool_lock(engine_dir: Path) -> dict:
    """Compare an engine tree's own shader tools against its `dmsh_chain.lock`.

    The tree owns the vocabulary, because the tracks do not agree on it: upstream's
    `tool_lock.tools_now(check_metal=True)` and the Compat fork's classic tree
    (`tools_now()` with no parameter, fingerprinting `dmsh_xlate.dll` beside the Ryujinx
    libraries) are both asked for what they know, and only the keys the lock and the tree
    have in common are compared. Passing a keyword a tree's `tools_now` does not take used
    to abort every Compat build at this step with a `TypeError` before the game was read.

    Returns `{"checked", "warnings", "metal_exact", "keys"}`; a real mismatch raises.
    """
    tools_dir = (engine_dir / "dm/gfx/tools").resolve()
    lock_file = tools_dir / "dmsh_chain.lock"
    tool_lock = tools_dir / "tool_lock.py"
    result = {"checked": False, "warnings": [], "metal_exact": None, "keys": 0}
    if not (lock_file.is_file() and tool_lock.is_file()):
        return result

    probe_code = (
        "import inspect, json, sys\n"
        "sys.path.insert(0, sys.argv[1])\n"
        "import tool_lock\n"
        "kw = {}\n"
        "try:\n"
        "    params = inspect.signature(tool_lock.tools_now).parameters\n"
        "except (TypeError, ValueError):\n"
        "    params = {}\n"
        "if 'check_metal' in params:\n"
        "    kw['check_metal'] = True\n"
        "print(json.dumps({'actual': tool_lock.tools_now(**kw), 'source': tool_lock.xlate_source_sha()}))\n"
    )
    res = subprocess.run(
        [sys.executable, "-I", "-B", "-c", probe_code, str(tools_dir)],
        capture_output=True,
        text=True,
        timeout=180,
    )
    if res.returncode != 0:
        print(res.stderr.strip(), flush=True)
        last = (res.stderr.strip().splitlines() or ["no output"])[-1]
        raise RuntimeError(f"Shader tool check failed in {tools_dir}: {last}")

    data = json.loads(res.stdout.strip().splitlines()[-1])
    want = {
        line.split("\t", 1)[0]: line.split("\t", 1)[1]
        for line in lock_file.read_text(encoding="utf-8").splitlines()
        if "\t" in line and not line.startswith("#")
    }
    actual = data["actual"]
    bad: list[str] = []
    compared = 0
    embedded = actual.get("xlate_source")
    translator_ran = bool(embedded) and not str(embedded).startswith("does not run")
    if embedded and not translator_ran:
        result["warnings"].append(
            f"the translator {embedded}; its source digest is not compared with the lock "
            "(upstream's own check_tools skips that key when the translator does not run)"
        )
    for key, expected in want.items():
        if key.startswith("metal_"):
            continue
        got = actual.get(key)
        if got is None:
            continue
        if key == "xlate_source" and not translator_ran:
            continue
        compared += 1
        if got == expected:
            continue
        if key == "spirv-cross":
            result["warnings"].append(
                f"`spirv-cross` differs from the lock (lock `{expected}`, runner `{got}`); "
                "it comes from Homebrew, so a version bump changes it - the translator digests are the ones that matter"
            )
        else:
            bad.append(f"shader tool `{key}` mismatch: lock=`{expected}`, actual=`{got}`")

    in_repo = data.get("source")
    if translator_ran and in_repo and embedded != in_repo:
        bad.append(f"translator embedded source digest `{embedded}` does not match the in-repo C# source `{in_repo}`")
    if bad:
        raise RuntimeError("; ".join(bad))

    result["checked"] = compared > 0
    result["keys"] = compared
    metal_keys = [k for k in ("metal_macosx", "metal_iphoneos") if k in want and k in actual]
    if metal_keys:
        result["metal_exact"] = all(actual.get(k) == want.get(k) for k in metal_keys)
    return result


def cmd_record_env(args: argparse.Namespace) -> None:
    rt = Path(os.environ["RUNNER_TEMP"]).resolve()

    def probe(argv: list[str]) -> str:
        try:
            r = subprocess.run(argv, capture_output=True, text=True, timeout=45)
            return r.stdout.strip() if r.returncode == 0 else ""
        except OSError:
            return ""

    packages = {}
    for dist in importlib.metadata.distributions():
        name = dist.metadata.get("Name", "")
        if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}", name):
            packages[name] = dist.version

    brew = {}
    for line in probe(["brew", "list", "--formula", "--versions"]).splitlines():
        parts = line.split()
        if len(parts) >= 2:
            brew[parts[0]] = parts[1:]

    record = {
        "schema": 2,
        "track": args.track_label,
        "run_id": os.environ.get("GITHUB_RUN_ID", "unknown"),
        "workflow_revision": os.environ.get("WORKFLOW_REV", "unknown"),
        "engine_revision": os.environ.get("ENGINE_REV", "unknown"),
        "nx2_upstream_pin": os.environ.get("NX2_UPSTREAM_PIN", ""),
        "python": platform.python_version(),
        "macos": platform.mac_ver()[0],
        "architecture": platform.machine(),
        "xcode": probe(["xcodebuild", "-version"]).splitlines()[:2],
        "iphoneos_sdk": probe(["xcrun", "--sdk", "iphoneos", "--show-sdk-version"]),
        "metal_iphoneos": (probe(["xcrun", "-sdk", "iphoneos", "metal", "--version"]).splitlines() or [""])[0],
        "dotnet_sdk": probe(["dotnet", "--version"]),
        "python_packages": dict(sorted(packages.items())),
        "homebrew_formulae": dict(sorted(brew.items())),
    }
    (rt / "nxnative-build-environment.json").write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    print("Recorded version-only build environment metadata.")


def cmd_prebuild_summary(args: argparse.Namespace) -> None:
    rt = Path(os.environ["RUNNER_TEMP"]).resolve()
    game_dir = rt / "GameFiles"
    packages = sorted(
        p for p in game_dir.iterdir() if p.is_file() and p.suffix.lower() in {".nsp", ".xci", ".nsz", ".xcz", ".nup"}
    )
    total_gb = sum(p.stat().st_size for p in packages) / 1e9
    free_gb = shutil.disk_usage(rt).free / 1e9
    tid = os.environ.get("DETECTED_TITLE_ID", "unknown")
    profile = os.environ.get("DM_GAME", "DEFAULT")
    lines = [
        "## Pre-build summary",
        f"- Engine workflow: **{args.track_label}** (`{os.environ.get('ENGINE_REV', 'unknown')[:12]}`)",
        f"- Title ID: `{tid}` | Profile: `{profile}`",
        f"- Prepared packages: {len(packages)} ({total_gb:.2f} GB) | Free runner disk: {free_gb:.2f} GB",
        f"- Build mode: `{args.build_mode}` | RomFS mode: `{args.romfs_mode}` | Shader cache: `{'on' if args.shader_cache == 'true' else 'off'}`",
    ]
    if os.environ.get("NX2_UPSTREAM_PIN"):
        lines.append(f"- NX2Apple upstream base: `{os.environ['NX2_UPSTREAM_PIN'][:12]}`")
    if args.controls_editor == "true":
        lines.append("- Touch Controls Layout Editor: **enabled** (`Edit Touch Layout` in the in-game menu, or on the pad bar when the layout has no menu)")
    if args.lan_play == "true":
        peers = (args.lan_peers or "").strip()
        lines.append(
            "- LAN play: **baked in on** (`DM_NETWORK=lan`"
            + (f", peers `{peers}`" if peers else ", peers found on Wi-Fi")
            + "); the launcher locks the LAN play row while it is baked in, and `DM_NETWORK=off` in the app's `Documents/env.txt` turns it back off"
        )
    elif args.lan_play == "false":
        lines.append("- LAN play: off (turn it on in the app, or rebuild with `lan_play` checked)")
    if args.skip_launcher == "true":
        lines.append("- Launcher: **skipped** (`DM_LAUNCHER=0`) - the game starts at once, settings in the in-game gear menu")
    elif args.skip_launcher == "false":
        lines.append("- Launcher: shown before the game (`skip_launcher` unchecked)")
    if args.launcher_toggle == "true":
        lines.append("- In-game launcher toggle: **added** (gear menu -> *Skip the start screen next time*)")
    if args.pad_swap == "true":
        lines.append("- In-game controller swap: **added** (gear menu -> *Swap A/B and X/Y*, physical pads)")
    if args.mods_url.strip():
        lines.append(f"- Mods: **baked in** from `{args.mods_url.strip()}` (RomFS mods; code mods are refused on iOS)")
    lines.append(
        "- Privacy note: Bundled IPAs and separate RomFS artifacts contain your game data. "
        "Set repository variable `GOFILE_UPLOAD=false` to disable external GoFile mirrors.\n\n"
    )
    append_summary("\n".join(lines))


def cmd_shader_hash(args: argparse.Namespace) -> None:
    engine_dir = args.engine_dir.resolve()
    game_dir = args.game_dir.resolve()
    h = hashlib.sha256()

    def add(label: str, data: bytes) -> None:
        b = label.encode("utf-8")
        h.update(len(b).to_bytes(4, "big") + b + len(data).to_bytes(8, "big") + data)

    def add_file(path: Path, label: str) -> None:
        fh = hashlib.sha256()
        with path.open("rb") as f:
            for chunk in iter(lambda: f.read(4 * 1024 * 1024), b""):
                fh.update(chunk)
        add(label, fh.digest())

    for key in ("ENGINE_REV", "WORKFLOW_REV", "NX2_UPSTREAM_PIN", "DETECTED_TITLE_ID", "DM_GAME"):
        add(key, os.environ.get(key, "").encode("utf-8"))
    add("track", args.track_label.encode("utf-8"))
    add("extra", args.extra_key.encode("utf-8"))

    for cmd in (
        ["xcodebuild", "-version"],
        ["xcrun", "-sdk", "iphoneos", "metal", "--version"],
        ["spirv-cross", "--version"],
        ["glslangValidator", "--version"],
    ):
        try:
            r = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            add(" ".join(cmd), r.stdout)
        except OSError:
            add(" ".join(cmd), b"missing")

    for sub in ("dm/gfx", "dm/games", "scripts"):
        root = engine_dir / sub
        if not root.is_dir():
            continue
        for p in sorted(root.rglob("*")):
            if p.is_file() and "__pycache__" not in p.parts:
                add_file(p, str(p.relative_to(engine_dir)))

    pkgs = sorted(p for p in game_dir.iterdir() if p.is_file() and p.suffix.lower() in {".nsp", ".xci", ".nup"})
    if not pkgs:
        raise RuntimeError("No prepared packages found to fingerprint shader cache")
    for p in pkgs:
        add_file(p, f"pkg/{p.name}")

    digest = h.hexdigest()
    append_env("SHADER_CACHE_HASH", digest)
    print(f"Computed deterministic shader cache key: {digest[:16]}...")


def cmd_stage_shader_cache(args: argparse.Namespace) -> None:
    src = args.shader_dir.resolve()
    dst = args.cache_dir.resolve()
    if not src.is_dir():
        print("No shader build directory found to cache.")
        return
    shutil.rmtree(dst, ignore_errors=True)
    (dst / "shader").mkdir(parents=True, exist_ok=True)
    blocked = {"prod.keys", "keys.txt", "env.txt"}

    def safe_copy(s: Path, d: Path) -> None:
        if s.is_symlink() or s.name.lower() in blocked or s.suffix.lower() in {".p12", ".pfx"}:
            return
        if s.is_dir():
            d.mkdir(parents=True, exist_ok=True)
            for child in s.iterdir():
                safe_copy(child, d / child.name)
        elif s.is_file():
            d.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(s, d)

    for sub in ("ios", "cache", "legacy-renderer", "pso_pairs.tsv", "geo_pairs.tsv"):
        if (src / sub).exists():
            safe_copy(src / sub, dst / "shader" / sub)
    print(f"Staged compiled iOS shaders into {dst / 'shader'}.")


def cmd_verify_romfs_handoff(_: argparse.Namespace) -> None:
    rt = Path(os.environ["RUNNER_TEMP"]).resolve()
    meta_path = rt / "nxnative-romfs-handoff.json"
    if not meta_path.is_file():
        raise RuntimeError("Separate RomFS handoff metadata missing; stage pass did not complete.")
    data = json.loads(meta_path.read_text(encoding="utf-8"))
    img = Path(data["path"])
    if (
        not img.is_file()
        or img.is_symlink()
        or img.name != "RomFS.img"
        or img.stat().st_size != data["size"]
        or not re.fullmatch(r"[0-9a-f]{64}", data.get("sha256", ""))
    ):
        raise RuntimeError("Separate RomFS image failed safety validation.")
    append_env("ROMFS_IMAGE_PATH", str(img))
    append_summary(
        "## Separate RomFS image\n"
        f"- Title: `{data['title']}` (`{data['package_version']}`)\n"
        f"- Size: {data['size']:,} bytes (`{data['size'] / 1e9:.2f} GB`)\n"
        f"- SHA-256: `{data['sha256']}`\n"
        "- After installing the IPA, rename `RomFS.img` to `romfs.img` inside the app's `Documents` folder.\n\n"
    )
    print(f"Verified separate RomFS image: {img} ({data['size']:,} bytes)")


def cmd_inspect_ipa(args: argparse.Namespace) -> None:
    ipa = args.ipa.resolve()
    if not ipa.is_file() or ipa.stat().st_size == 0:
        raise RuntimeError(f"Output IPA missing or empty: {ipa}")

    sha = hashlib.sha256()
    with ipa.open("rb") as f:
        for chunk in iter(lambda: f.read(4 * 1024 * 1024), b""):
            sha.update(chunk)
    digest = sha.hexdigest()
    append_env("IPA_SHA256", digest)

    expected_env = list(args.expect_env or [])
    if args.expect_lan:
        expected_env.append("DM_NETWORK=lan")
    env_notes: list[str] = []
    with zipfile.ZipFile(ipa) as z:
        if expected_env:
            candidates = [n for n in z.namelist() if re.fullmatch(r"Payload/[^/]+\.app/(?:.*/)?env\.txt", n)]
            found = [n for n in candidates if all(exp.encode() in z.read(n) for exp in expected_env)]
            wanted = ", ".join(f"`{exp}`" for exp in expected_env)
            if found:
                env_notes.append(f"- Bundled environment: **{wanted}** in `{found[0].split('/', 2)[-1]}`")
                print(f"Verified {wanted} in {found[0]}")
            else:
                env_notes.append(
                    f"- Bundled environment: **requested but not written** - no `env.txt` inside the IPA carries {wanted}; "
                    "this engine pin may not support `--env-file`, so set it in the app instead."
                )
                print(f"::warning title=Bundled env defaults missing::no env.txt inside the IPA carries {wanted}")
        plists = [n for n in z.namelist() if re.fullmatch(r"Payload/[^/]+\.app/Info\.plist", n)]
        if len(plists) != 1:
            raise RuntimeError(f"Unexpected IPA bundle structure (found {len(plists)} Info.plist files)")
        info = plistlib.loads(z.read(plists[0]))
        display_name = info.get("CFBundleDisplayName") or info.get("CFBundleName") or ipa.stem
        bundle_id = info.get("CFBundleIdentifier", "unknown")
        min_os = info.get("MinimumOSVersion", "unknown")
        version = info.get("CFBundleShortVersionString", "unknown")

    lines = [
        "## Built IPA summary",
        f"- App name: **{display_name}** (`{bundle_id}`, version `{version}`, min iOS `{min_os}`)",
        f"- File: `{ipa.name}` ({ipa.stat().st_size:,} bytes / `{ipa.stat().st_size / 1e9:.2f} GB`)",
        f"- SHA-256: `{digest}`",
    ]
    for note in env_notes:
        lines.append(note)
    if args.romfs_mode.startswith("separate"):
        lines.append(
            "- Separate RomFS mode: copy `romfs.img` (from the `NxNative-RomFS-*` artifact or GoFile link) "
            "into this app's `Documents` container via Finder / Apple Devices / Files."
        )
    lines.append("\n")
    append_summary("\n".join(lines))
    print(f"Verified IPA {ipa.name}: min_os={min_os}, sha256={digest}")


def lan_peer_list(text: str) -> list[str]:
    """Comma-separated IPv4 addresses, in order, without duplicates (DM_LAN_PEERS)."""
    peers: list[str] = []
    for raw in re.split(r"[,\s]+", (text or "").strip()):
        if not raw:
            continue
        try:
            addr = ipaddress.ip_address(raw)
        except ValueError as exc:
            raise RuntimeError(f"LAN peer {raw!r} is not an IP address ({exc})") from exc
        if addr.version != 4:
            raise RuntimeError(f"LAN peer {raw!r} is not IPv4: the engine's peer list takes IPv4 addresses only")
        # The engine compares peers by their text form and rejects anything not on a link-local subnet.
        if addr.is_loopback or addr.is_unspecified:
            raise RuntimeError(f"LAN peer {raw!r} cannot be a loopback or unspecified address")
        if str(addr) not in peers:
            peers.append(str(addr))
    return peers


def cmd_env_defaults(args: argparse.Namespace) -> None:
    """The bundled environment file (dm/env.txt) this build ships with.

    The app reads its bundled dm/env.txt first and the user's Documents/env.txt over it, so these
    are shipped defaults, not settings taken away from the player. Nothing is written unless a
    switch was actually asked for, so a plain build keeps the launcher and the engine defaults.

    `DM_LAUNCHER=0` makes the host skip the settings screen and go straight into the game
    (Launcher.swift): the saved choices still apply, and the in-game gear menu carries the
    settings that can change while a game runs.
    """
    lan = args.lan_play == "true"
    skip_launcher = args.skip_launcher == "true"
    if args.lan_play not in {"", "true", "false"}:
        raise RuntimeError(f"--lan-play takes true or false, not {args.lan_play!r}")
    if args.skip_launcher not in {"", "true", "false"}:
        raise RuntimeError(f"--skip-launcher takes true or false, not {args.skip_launcher!r}")
    if args.lan_peers and not lan:
        raise RuntimeError("--lan-peers needs --lan-play true: the peer list only matters when LAN play is on")
    peers = lan_peer_list(args.lan_peers) if lan else []
    if not lan and not skip_launcher:
        raise RuntimeError("nothing to write: ask for --lan-play true, --skip-launcher true, or both")

    out = args.out.resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        "# Written by Pocket Builder for this build. Documents/env.txt in the app's folder overrides",
        "# every line here, so a player can still change these without a rebuild.",
    ]
    if skip_launcher:
        lines += [
            "# Straight into the game: no settings screen before it (Launcher.swift reads DM_LAUNCHER).",
            "# Saved choices still apply; the in-game gear menu carries the settings that can change live.",
            "DM_LAUNCHER=0",
        ]
    if lan:
        lines += [
            "# LAN play: local wireless over the same network. The launcher shows the row as",
            "# 'Set by an env file' and locks it; DM_NETWORK=off in Documents/env.txt turns it off.",
            "DM_NETWORK=lan",
        ]
        if peers:
            lines.append("DM_LAN_PEERS=" + ",".join(peers))
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")

    wrote = []
    if skip_launcher:
        wrote.append("straight into the game (`DM_LAUNCHER=0`)")
    if lan:
        wrote.append("LAN play on (`DM_NETWORK=lan`" + (f", peers `{','.join(peers)}`" if peers else ", peers discovered on Wi-Fi") + ")")
    print(f"Bundled env defaults: {out} -> " + "; ".join(wrote))
    append_summary(f"- Bundled env defaults: `{out.name}` sets " + "; ".join(wrote) + "\n")


def cmd_upload_gofile(args: argparse.Namespace) -> None:
    target = args.file.resolve()
    if not target.is_file():
        raise RuntimeError(f"File to upload does not exist: {target}")

    api = "https://api.gofile.io"
    token: str | None = None
    folder: str | None = None
    published = False

    def call(method: str, path: str, body: dict, cred: str | None = None) -> dict:
        payload = json.dumps(body).encode("utf-8")
        headers = {"Content-Type": "application/json"}
        if cred:
            headers["Authorization"] = "Bearer " + cred
        req = Request(api + path, data=payload, headers=headers, method=method)
        with urlopen(req, timeout=40) as resp:
            res = json.load(resp)
        if res.get("status") != "ok":
            raise RuntimeError("GoFile API rejected request")
        return res.get("data", {})

    def valid_uuid(val: object) -> bool:
        return isinstance(val, str) and bool(
            re.fullmatch(r"[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}", val)
        )

    try:
        acct = call("POST", "/accounts", {})
        token, root = acct.get("token"), acct.get("rootFolder")
        if not isinstance(token, str) or not token or "\n" in token or not valid_uuid(root):
            raise RuntimeError("Incomplete GoFile guest account response")
        created = call(
            "POST",
            "/contents/createFolder",
            {"parentFolderId": root, "folderName": f"NxNative temporary {args.label}", "public": True},
            token,
        )
        folder = created.get("id")
        if not valid_uuid(folder):
            raise RuntimeError("Incomplete GoFile folder response")
        expiry = int(time.time()) + 5 * 3600
        exp_resp = call("PUT", f"/contents/{folder}/update", {"attribute": "expiry", "attributeValue": expiry}, token)
        if exp_resp.get("expire") != expiry:
            raise RuntimeError("GoFile did not confirm folder expiry")

        with tempfile.TemporaryDirectory(prefix="nx-gofile-", dir=os.environ["RUNNER_TEMP"]) as tmp:
            cfg = Path(tmp) / "curl.conf"
            out_json = Path(tmp) / "response.json"
            fd = os.open(cfg, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write("header = " + json.dumps("Authorization: Bearer " + token) + "\n")
                f.write("form = " + json.dumps("folderId=" + folder) + "\n")
                f.write("form = " + json.dumps("file=@" + str(target)) + "\n")
            uploaded = None
            for endpoint in ("https://upload-ap-sgp.gofile.io/uploadfile", "https://upload.gofile.io/uploadfile"):
                out_json.unlink(missing_ok=True)
                r = subprocess.run(
                    [
                        "curl",
                        "--silent",
                        "--show-error",
                        "--fail",
                        "--connect-timeout",
                        "30",
                        "--max-time",
                        "3600",
                        "--config",
                        str(cfg),
                        "--output",
                        str(out_json),
                        endpoint,
                    ],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                if r.returncode == 0 and out_json.is_file():
                    cand = json.loads(out_json.read_text(encoding="utf-8"))
                    d = cand.get("data", {})
                    if cand.get("status") == "ok" and d.get("parentFolder") == folder:
                        uploaded = d
                        break
            if not uploaded:
                raise RuntimeError("GoFile file upload failed")
            url = uploaded.get("downloadPage", "")
            parts = urlsplit(url)
            if parts.scheme != "https" or parts.netloc != "gofile.io" or not re.fullmatch(r"/d/[A-Za-z0-9_-]{4,}", parts.path):
                raise RuntimeError("Invalid GoFile download URL")

        published = True
        when = time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(expiry))
        print(f"GoFile {args.label} download page: {url}")
        append_summary(
            f"## Temporary GoFile {args.label} download\n"
            f"- [Open the {args.label} download page]({url})\n"
            f"- Confirmed GoFile expiry: `{when}` (~5 hours).\n\n"
        )
    except Exception:
        print(f"::warning::GoFile {args.label} upload skipped/unavailable; use the 1-day GitHub Actions artifact instead.")
    finally:
        if not published and token and valid_uuid(folder):
            try:
                call("DELETE", "/contents", {"contentsId": folder}, token)
            except Exception:
                pass


def cmd_redact_logs(_: argparse.Namespace) -> None:
    rt = Path(os.environ["RUNNER_TEMP"]).resolve()
    game_dir = rt / "GameFiles"
    out_dir = rt / "nxnative-redacted-logs"
    out_dir.mkdir(parents=True, exist_ok=True)

    sensitive: set[str] = set()
    for var in (
        "INPUT_GAME_URL",
        "INPUT_UPDATE_URL",
        "INPUT_DLC_URL",
        "SECRET_GAME_URL",
        "SECRET_UPDATE_URL",
        "SECRET_DLC_URL",
        "KEYS_URL",
    ):
        raw = os.environ.get(var, "").strip()
        for tok in re.split(r"[\s,;]+", raw):
            if len(tok) >= 6:
                sensitive.add(tok)
                sensitive.add(unquote(tok))
                try:
                    parts = urlsplit(tok)
                    for _, v in parse_qsl(parts.query):
                        if len(v) >= 6:
                            sensitive.add(v)
                    for seg in parts.path.split("/"):
                        if re.fullmatch(r"[-A-Za-z0-9_]{20,}", seg):
                            sensitive.add(seg)
                except ValueError:
                    pass

    keyfile = rt / "nxnative/prod.keys"
    key_names: set[str] = set()
    if keyfile.is_file() and keyfile.stat().st_size <= 2_000_000:
        for line in keyfile.read_text(encoding="utf-8", errors="replace").splitlines():
            if "=" in line:
                k, v = line.split("=", 1)
                if re.fullmatch(r"[A-Za-z0-9_]+", k.strip()):
                    key_names.add(k.strip())
                v = v.strip()
                if len(v) >= 6:
                    sensitive.add(v)
                sensitive.update(re.findall(r"(?i)\b[0-9a-f]{16,}\b", v))

    ordered = sorted((s for s in sensitive if len(s) >= 6), key=len, reverse=True)
    key_re = (
        re.compile(r"(?<![A-Za-z0-9_])(?:" + "|".join(re.escape(k) for k in key_names) + r")(?![A-Za-z0-9_])", re.I)
        if key_names
        else None
    )

    count = 0
    if game_dir.is_dir():
        # The xcodebuild logs live outside logs/ (build/ios/pkg/build.log): they carry every Swift
        # and resource error of the app step, which the annotations only show the first lines of.
        folders = (
            list(game_dir.glob("*_build/logs"))
            + list(game_dir.glob("*_survey"))
            + list(game_dir.glob("**/legacy-resource-audit.json"))
            + list(game_dir.glob("*_build/ipa/build/ios/pkg/build.log"))
            + list(game_dir.glob("*_build/ipa/build/ios/build.log"))
        )
        seen_files: set[Path] = set()
        for entry in folders:
            candidates = [entry] if entry.is_file() else list(entry.rglob("*")) if entry.is_dir() else []
            for p in candidates:
                if (
                    not p.is_file()
                    or p.is_symlink()
                    or p in seen_files
                    or p.suffix.lower() not in {".log", ".txt", ".md", ".json"}
                    or p.stat().st_size > 25_000_000
                ):
                    continue
                seen_files.add(p)
                text = p.read_text(encoding="utf-8", errors="replace")
                for val in ordered:
                    text = text.replace(val, "[REDACTED]")
                text = re.sub(r'https?://[^\s<>"\']+', "[REDACTED URL]", text, flags=re.I)
                if key_re:
                    text = "\n".join("[REDACTED KEY LINE]" if key_re.search(l) else l for l in text.split("\n"))
                label = "build_ipa" if p.name == "build_ipa.log" else "audit" if p.name.endswith(".json") else "log"
                count += 1
                (out_dir / f"{count:03d}-{label}{p.suffix.lower()}").write_text(text, encoding="utf-8")
    print(f"Prepared {count} redacted diagnostic log file(s).")


# nacp is backfilled too: the classic commit's copy predates NACP_AOC_BASE, which the backported
# pack_nup.py reads at import time. The pin's nacp is a superset (name/version/languages are all
# still there), so the classic pipeline's own callers are unaffected.
CLASSIC_MODULE_BACKFILL = ("npdm", "decomp", "nacp")


def _export_with_overlay(build_tonton_ios, cache: Path, repo_dir: Path, classic_sha: str,
                         overlay_version: int, overlay) -> Path:
    """Run the branch's transactional export around our overlay.

    Mirrors classic_engine()'s contract: a lock, a stamp that identifies an engine already built from
    this commit, never reusing a half-written directory, and an atomic rename at the end. Only the
    overlay body differs.
    """
    import fcntl
    import tempfile

    cache.mkdir(parents=True, exist_ok=True)
    target = cache / f"classic-{classic_sha[:12]}-v{overlay_version}"
    with (cache / ".classic.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        stamp = target / ".tonton-engine.json"
        if stamp.is_file():
            saved = json.loads(stamp.read_text())
            if saved.get("commit") != classic_sha or any(
                hashlib.sha256((target / path).read_bytes()).hexdigest() != digest
                for path, digest in saved["overlays"].items()
            ):
                raise ValueError(f"Compatibility engine was modified: {target}; choose a new cache directory")
            return target
        if target.exists():
            raise ValueError(f"Incomplete engine directory: {target}; choose a new cache directory")
        with tempfile.TemporaryDirectory(prefix=".classic-", dir=cache) as tmp:
            root = Path(tmp)
            archive = root / "engine.tar"
            with archive.open("wb") as output:
                subprocess.run(["git", "-C", str(repo_dir), "archive", classic_sha], stdout=output, check=True)
            with tarfile.open(archive) as tar:
                tar.extractall(root / "engine", filter="data")
            archive.unlink()
            engine = root / "engine"
            overlay(engine, repo_dir, classic_sha, overlay_version)
            engine.rename(target)
    return target


def backfill_classic_modules(repo_dir: Path, engine_dir: Path) -> list[str]:
    """Copy the support modules the classic export's backported pack_nup.py expects.

    build_tonton_ios.classic_engine() backports scripts/pack_nup.py from the *source* pin into
    the classic tree, but that file imports npdm, decomp and nacp from dm/tools, and the classic
    commit predates those modules. Without them `import pack_nup` raises ModuleNotFoundError and
    the build dies in its first second, before xcodebuild. Copying them in is enough: on the
    classic tree npdm/nacp are leaf readers and decomp only falls back to compression.zstd when
    the import fails, exactly as at the source pin.
    """
    copied: list[str] = []
    for name in CLASSIC_MODULE_BACKFILL:
        src = repo_dir / "dm" / "tools" / f"{name}.py"
        dst = engine_dir / "dm" / "tools" / f"{name}.py"
        if not src.is_file():
            continue
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst)
        copied.append(name)
    return copied


def verify_classic_imports(engine_dir: Path) -> None:
    """Fail the export, not the build, when the classic tree cannot import its own pipeline."""
    probe = (
        "import sys\n"
        "sys.path.insert(0, 'scripts')\n"
        "sys.path.insert(0, 'dm/tools')\n"
        "import pack_nup\n"
        "print('classic pipeline imports OK')\n"
    )
    proc = subprocess.run([sys.executable, "-c", probe], cwd=engine_dir, capture_output=True, text=True)
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout).strip().splitlines()
        raise RuntimeError(
            "The classic engine tree cannot import scripts/pack_nup.py, so every build would "
            "fail before xcodebuild: " + (detail[-1] if detail else "no output")
        )


def cmd_export_classic_compat(args: argparse.Namespace) -> None:
    """Export widmonstertony/nxnative's classic iOS 16/17 tree into args.out_dir."""
    repo_dir = args.repo_dir.resolve()
    out_dir = args.out_dir.resolve()
    tonton_script = repo_dir / "scripts/build_tonton_ios.py"
    if not tonton_script.is_file():
        raise RuntimeError(f"Expected compatibility builder script not found: {tonton_script}")

    sys.path.insert(0, str(repo_dir / "scripts"))
    import build_tonton_ios  # type: ignore

    classic_sha = getattr(build_tonton_ios, "CLASSIC", "")
    if not re.fullmatch(r"[0-9a-f]{40}", classic_sha):
        raise RuntimeError("Could not determine CLASSIC commit SHA from scripts/build_tonton_ios.py")

    # The branch's CLASSIC is what the export would use; we decide it instead. The branch froze it at
    # b5ac83de (2026-11-07), so the iOS 16/17 build never received a fix after that date, while bumping
    # the track pin looked like it should. The manifest names the revision we actually build, and
    # preflight fails if the two disagree, so this is the single place the choice is made.
    override = str(getattr(args, "classic_pin", "") or "").strip()
    if override:
        if not re.fullmatch(r"[0-9a-f]{40}", override):
            raise RuntimeError(f"--classic-pin must be a 40-char lowercase hex SHA, got {override!r}")
        if override != classic_sha:
            print(f"Overriding the branch's CLASSIC {classic_sha[:12]} with {override[:12]}")
            classic_sha = override
            # classic_engine() names its output from CLASSIC and archives that commit, so the module's
            # global has to move too, not just the local the message prints.
            build_tonton_ios.CLASSIC = override
            # The branch's overlay is a pile of exact-text edits written against b5ac83de and it stops at
            # the first edit that no longer matches. Swap in the overlay for the pin we asked for.
            sys.path.insert(0, str(Path(__file__).resolve().parent))
            from classic_pin_overlay import classic_engine_overlay, OverlayError

            def _classic_engine(cache, _ses=classic_sha, _ov=getattr(build_tonton_ios, "OVERLAY_VERSION", 1)):
                return _export_with_overlay(build_tonton_ios, cache, repo_dir, _ses, _ov, classic_engine_overlay)

            build_tonton_ios.classic_engine = _classic_engine

    # Fetch CLASSIC commit on demand if the checkout was shallow.
    chk = subprocess.run(["git", "-C", str(repo_dir), "cat-file", "-e", f"{classic_sha}^{{commit}}"], capture_output=True)
    if chk.returncode != 0:
        print(f"Fetching classic compatibility engine commit {classic_sha[:12]}...")
        subprocess.run(["git", "-C", str(repo_dir), "fetch", "--depth=1", "origin", classic_sha], check=True)

    # Ensure Python < 3.12 compatibility if TarFile.extractall lacks `filter=`
    orig_extractall = tarfile.TarFile.extractall
    if "filter" not in orig_extractall.__code__.co_varnames:
        def _compat_extractall(self, path=".", members=None, *, numeric_owner=False, filter=None):  # type: ignore
            return orig_extractall(self, path=path, members=members, numeric_owner=numeric_owner)
        tarfile.TarFile.extractall = _compat_extractall  # type: ignore

    exported = build_tonton_ios.classic_engine(out_dir)
    backfilled = backfill_classic_modules(repo_dir, exported)
    if backfilled:
        print(f"Backfilled classic support modules from the pin: {', '.join(backfilled)}")
    verify_classic_imports(exported)
    append_env("COMPAT_CLASSIC_DIR", str(exported.resolve()))
    append_env("COMPAT_CLASSIC_REV", classic_sha)
    print(f"Exported coherent classic iOS 16/17 engine ({classic_sha[:12]}) to {exported}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_smoke = sub.add_parser("smoke")
    p_smoke.add_argument("--engine-dir", type=Path, default=Path.cwd())
    p_smoke.add_argument("--track-label", required=True)
    p_smoke.set_defaults(func=cmd_smoke)

    p_env = sub.add_parser("record-env")
    p_env.add_argument("--track-label", required=True)
    p_env.set_defaults(func=cmd_record_env)

    p_pre = sub.add_parser("prebuild-summary")
    p_pre.add_argument("--track-label", required=True)
    p_pre.add_argument("--build-mode", required=True)
    p_pre.add_argument("--romfs-mode", required=True)
    p_pre.add_argument("--shader-cache", default="false")
    p_pre.add_argument("--controls-editor", default="false")
    p_pre.add_argument("--lan-play", default="")
    p_pre.add_argument("--skip-launcher", default="")
    p_pre.add_argument("--launcher-toggle", default="")
    p_pre.add_argument("--pad-swap", default="")
    p_pre.add_argument("--mods-url", default="")
    p_pre.add_argument("--lan-peers", default="")
    p_pre.set_defaults(func=cmd_prebuild_summary)

    p_sh = sub.add_parser("shader-hash")
    p_sh.add_argument("--engine-dir", type=Path, default=Path.cwd())
    p_sh.add_argument("--game-dir", type=Path, required=True)
    p_sh.add_argument("--track-label", required=True)
    p_sh.add_argument("--extra-key", default="")
    p_sh.set_defaults(func=cmd_shader_hash)

    p_stage = sub.add_parser("stage-shader-cache")
    p_stage.add_argument("--shader-dir", type=Path, required=True)
    p_stage.add_argument("--cache-dir", type=Path, required=True)
    p_stage.set_defaults(func=cmd_stage_shader_cache)

    p_romfs = sub.add_parser("verify-romfs-handoff")
    p_romfs.set_defaults(func=cmd_verify_romfs_handoff)

    p_envd = sub.add_parser("env-defaults")
    p_envd.add_argument("--out", type=Path, required=True, help="Path of the env.txt to write (bundled dm/env.txt)")
    p_envd.add_argument("--lan-play", default="", help="true: DM_NETWORK=lan")
    p_envd.add_argument("--lan-peers", default="", help="Comma-separated IPv4 addresses of the other players (DM_LAN_PEERS)")
    p_envd.add_argument("--skip-launcher", default="", help="true: DM_LAUNCHER=0, straight into the game")
    p_envd.set_defaults(func=cmd_env_defaults)

    p_ipa = sub.add_parser("inspect-ipa")
    p_ipa.add_argument("--ipa", type=Path, required=True)
    p_ipa.add_argument("--romfs-mode", required=True)
    p_ipa.add_argument("--expect-lan", action="store_true", help="Require the bundled env.txt to carry DM_NETWORK=lan")
    p_ipa.add_argument("--expect-env", action="append", metavar="KEY=VALUE", help="Require the bundled env.txt to carry this switch (repeatable)")
    p_ipa.set_defaults(func=cmd_inspect_ipa)

    p_gf = sub.add_parser("upload-gofile")
    p_gf.add_argument("--file", type=Path, required=True)
    p_gf.add_argument("--label", required=True)
    p_gf.set_defaults(func=cmd_upload_gofile)

    p_red = sub.add_parser("redact-logs")
    p_red.set_defaults(func=cmd_redact_logs)

    p_exp = sub.add_parser("export-classic-compat")
    p_exp.add_argument("--repo-dir", type=Path, default=Path.cwd())
    p_exp.add_argument("--out-dir", type=Path, required=True)
    p_exp.add_argument("--classic-pin", default="", help="the CLASSIC revision to export instead of the branch's own")
    p_exp.set_defaults(func=cmd_export_classic_compat)

    args = parser.parse_args(argv)
    try:
        args.func(args)
    except Exception as exc:
        print(f"::error::{exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
