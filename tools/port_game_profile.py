#!/usr/bin/env python3
"""Bring a game profile from another tracked engine when the one being built has none.

The three engine tracks are forks of the same codebase, and their `dm/games` folders are not identical: a title
can have a profile in one track and none in another. Without a profile the build surveys the packages and packs
from a provisional one, whose values are guessed from the game's files - a legitimate path, but a weaker build,
and one that can produce generated code that does not compile.

Where a profile exists in another tracked engine, this copies it into a folder of its own and points the build's
profile search path (`DM_GAMES_DIR`) at it, so the engine reads the real profile while its own tree stays as it
was checked out. The copy is validated with the engine's own loader before it is used: a profile the engine cannot
read is deleted and the build falls back to the provisional path it would have taken anyway.

Nothing here writes to the engine tree, and nothing here is fatal: a title with no profile anywhere just builds as
before.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import urllib.error
import urllib.request

API = "https://api.github.com/repos/{repo}/contents/{path}?ref={ref}"
TIMEOUT = 30


class PortError(RuntimeError):
    pass


def _request(url: str, token: str | None, raw: bool = False) -> bytes:
    headers = {"Accept": "application/vnd.github.raw" if raw else "application/vnd.github+json",
               "User-Agent": "nxnative-pocket-builder"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as response:
            return response.read()
    except urllib.error.HTTPError as exc:
        raise PortError(f"HTTP {exc.code} for {url}") from exc
    except urllib.error.URLError as exc:
        raise PortError(f"cannot reach {url}: {exc.reason}") from exc


def profile_files(repo: str, ref: str, title_id: str, token: str | None) -> list[dict]:
    """The profile folder's entries, from the contents API. Empty when the folder does not exist."""
    listing = json.loads(_request(API.format(repo=repo, path=f"dm/games/{title_id}", ref=ref), token) or b"[]")
    if isinstance(listing, dict):  # a 404 comes back as an object with a message
        raise PortError(f"{repo}@{ref[:7]} has no dm/games/{title_id}: {listing.get('message', 'not found')}")
    return [entry for entry in listing if entry.get("type") == "file"]


def fetch_profile(repo: str, ref: str, title_id: str, dest: Path, token: str | None) -> list[str]:
    dest.mkdir(parents=True, exist_ok=True)
    names: list[str] = []
    for entry in profile_files(repo, ref, title_id, token):
        name = entry["name"]
        if Path(name).name != name:  # a listing never holds a path, and a copy that does is not written
            continue
        data = _request(API.format(repo=repo, path=f"dm/games/{title_id}/{name}", ref=ref), token, raw=True)
        (dest / name).write_bytes(data)
        names.append(name)
    if not names:
        raise PortError(f"{repo}@{ref[:7]} lists no files under dm/games/{title_id}")
    return names


PATCH_KINDS = ("MATCH_CUTS", "MATCH_FRAME_STEP", "MATCH_STUBS")   # the tables nso_match.validate judges


def filter_patches(engine_dir: Path, title_id: str, profile_dir: Path) -> list[tuple[str, str, str]]:
    """Drop the patch rules this engine's nso_match would refuse, keeping everything else.

    A profile from another track can carry function-matched rules written for a newer rewriter: the classic
    (iOS 16/17) engine rejects any replacement holding a PC-relative instruction, so a cut that newer trees accept
    as a branch inside the matched function stops the build there. Validating the rules with the engine's own
    validate() and dropping only those keeps the rest of the profile - identity, shader tables, the pipeline
    archive - in play. Returns [(kind, rule name, why)] for what was dropped.
    """
    patch_file = profile_dir / title_id / "patches.py"
    tools = engine_dir / "dm" / "tools"
    if not patch_file.is_file() or not (tools / "nso_match.py").is_file():
        return []
    probe = r"""
import importlib.util, json, sys
tools, patch_file, out = sys.argv[1], sys.argv[2], sys.argv[3]
sys.path.insert(0, tools)
import nso_match
spec = importlib.util.spec_from_file_location("ported_patches", patch_file)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
tables = {name: getattr(module, name) for name in dir(module)
          if name.isupper() and not name.startswith("_") and not callable(getattr(module, name))}
dropped = []

def keep(kind, rules, module_name):
    kept = []
    for rule in rules or []:
        try:
            nso_match.validate(rule)
        except Exception as exc:
            dropped.append([kind, str(rule.get("name", module_name)), str(exc)])
            continue
        kept.append(rule)
    return kept

for kind in ("MATCH_CUTS", "MATCH_FRAME_STEP", "MATCH_STUBS"):
    table = tables.get(kind)
    if not isinstance(table, dict):
        continue
    new_table = {}
    for key, value in table.items():
        if isinstance(value, list):                      # {module: [rules]}, what a profile's own file holds
            kept = keep(kind, value, key)
            if kept:
                new_table[key] = kept
        elif isinstance(value, dict):                    # {profile: {module: [rules]}}, as patch_nso.py tables it
            modules = {}
            for module_name, rules in value.items():
                kept = keep(kind, rules, module_name)
                if kept:
                    modules[module_name] = kept
            if modules:
                new_table[key] = modules
        else:
            new_table[key] = value
    if new_table:
        tables[kind] = new_table
    else:
        tables.pop(kind, None)
if dropped:
    lines = ["# Written for this engine by tools/port_game_profile.py.",
             "# Rules its nso_match refuses were dropped:"]
    lines += ["#   %s %r: %s" % (kind, name, why) for kind, name, why in dropped]
    with open(out, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
        for name in sorted(tables):
            f.write("%s = %r\n" % (name, tables[name]))
json.dump({"dropped": dropped}, sys.stdout)
"""
    out = patch_file.with_name("patches.filtered.py")
    try:
        result = subprocess.run([sys.executable, "-c", probe, str(tools), str(patch_file), str(out)],
                                capture_output=True, text=True, timeout=300)
    except (OSError, subprocess.SubprocessError):
        return []
    if result.returncode:
        print(f"::warning title=Game profile patches left as they are::the engine's nso_match could not judge {patch_file.name}: {(result.stderr.strip().splitlines() or ['no output'])[-1]}")
        return []
    try:
        dropped = [tuple(x) for x in json.loads(result.stdout.strip().splitlines()[-1])["dropped"]]
    except (ValueError, KeyError, IndexError):
        return []
    if dropped:
        out.replace(patch_file)
    else:
        out.unlink(missing_ok=True)
    return dropped


GENERATED_TABLES = ("shader_map.tsv", "shader_facts.tsv", "shader_pairs.tsv", "pso_pairs.tsv", "c1_full.tsv")

TABLES_NOTE = (
    "# The generated shader tables (shader_map.tsv, shader_facts.tsv, shader_pairs.tsv, pso_pairs.tsv, c1_full.tsv) are",
    "# gitignored in the engine this profile comes from, so it ships without them; the build makes them from the game's",
    "# own files when the version it packs is one the profile's tables were not made from (scripts/build_ipa_from_nsp.py,",
    "# derive_profile), so this stands for the version they are missing for. The rest of the profile is used as it is.",
)


def marks_tables_missing(profile_dir: Path, title_id: str) -> str | None:
    """Point the version row at tables this profile does not carry, so the build derives them instead of checking them.

    A profile in the engine that owns it keeps its split tables in the working tree: they are gitignored, so a copy taken
    from the repository has none. The build compares the split's tables with the profile's and stops on the first missing
    one (FileNotFoundError: .../shader_map.tsv). Naming a version the tables were not made from is how the engine is told
    to derive them from this build's own files - it does the same for any version the profile was not brought up on - and
    keeps the profile's keys, settings and notes. Returns the version it named before, or None when nothing changed.
    """
    pdir = profile_dir / title_id
    game = pdir / "game.tsv"
    if not game.is_file() or any((pdir / name).is_file() for name in GENERATED_TABLES):
        return None
    out, was = [], None
    for line in game.read_text(encoding="utf-8").splitlines():
        fields = line.split("\t")
        if fields[0] == "shader_versions" and was is None:
            was = fields[1] if len(fields) > 1 else ""
            out += list(TABLES_NOTE) + ["shader_versions\t0"]
            continue
        out.append(line)
    if was is None:
        return None
    game.write_text("\n".join(out) + "\n", encoding="utf-8")
    return was


def validates(engine_dir: Path, title_id: str, profile_dir: Path) -> tuple[bool, str]:
    """Whether the engine's own loader reads the ported profile, in a subprocess so its imports stay out of ours."""
    # The loader is lenient - it will hand back something for a profile folder it cannot parse - so the probe
    # asks for what a build actually needs: a profile that registers at least one build of the game.
    probe = (
        "import sys, os\n"
        f"sys.path.insert(0, {str(engine_dir / 'dm' / 'games')!r})\n"
        "import game\n"
        f"g = game.load({title_id!r})\n"
        "builds = list(g.builds())\n"
        "if not builds: raise SystemExit('the profile registers no builds')\n"
        "print(g.id + ' ' + ','.join(builds))\n"
    )
    env = dict(os.environ)
    env["DM_GAMES_DIR"] = os.pathsep.join([str(profile_dir)] + [d for d in env.get("DM_GAMES_DIR", "").split(os.pathsep) if d])
    try:
        games = engine_dir / "dm" / "games"
        result = subprocess.run([sys.executable, "-c", probe], capture_output=True, text=True, timeout=180, env=env,
                                cwd=games if games.is_dir() else engine_dir)
    except (OSError, subprocess.SubprocessError) as exc:
        return False, f"the engine's loader did not run: {exc}"
    if result.returncode:
        tail = (result.stderr.strip().splitlines() or ["no output"])[-1]
        return False, f"the engine's loader rejected it: {tail}"
    return True, result.stdout.strip()


def standard_pin(manifests: Path) -> tuple[str, str]:
    """(repository, ref) of the standard track, which carries the game profiles."""
    try:
        tracks = json.loads(manifests.read_text())["tracks"]
        standard = tracks["standard"]
        repo = standard["repository"]
        ref = standard["workflow_pins"]["standard"]
    except (OSError, KeyError, TypeError, ValueError) as exc:
        raise PortError(f"cannot read the standard track from {manifests}: {exc}") from exc
    return repo, ref


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--engine-dir", type=Path, required=True, help="the engine tree being built (engine-src)")
    parser.add_argument("--title-id", required=True, help="the game's base title ID, e.g. 01006F600FFC8000")
    parser.add_argument("--profile-dir", type=Path, required=True, help="where a ported profile is kept (not the engine tree)")
    parser.add_argument("--manifests", type=Path, default=Path("manifests/engines.json"), help="the pin manifest")
    parser.add_argument("--source-repo", help="port from this repository instead of the standard track")
    parser.add_argument("--source-ref", help="and from this commit")
    parser.add_argument("--github-env", default=os.environ.get("GITHUB_ENV", ""), help="file to append DM_GAMES_DIR to")
    args = parser.parse_args(argv)

    title_id = args.title_id.strip().upper()
    engine_games = args.engine_dir / "dm" / "games"
    if (engine_games / title_id).is_dir():
        print(f"{title_id}: the engine has its own profile, nothing to port.")
        return 0

    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    try:
        repo, ref = (args.source_repo, args.source_ref) if args.source_repo and args.source_ref else standard_pin(args.manifests)
    except PortError as exc:
        print(f"::warning title=Game profile not ported::{exc}")
        return 0

    dest = args.profile_dir / title_id
    try:
        names = fetch_profile(repo, ref, title_id, dest, token)
    except PortError as exc:
        print(f"::warning title=No game profile to port::{title_id} has no profile in {repo}@{ref[:7]} either ({exc}); the build will survey the packages and use a provisional profile.")
        shutil.rmtree(dest, ignore_errors=True)
        return 0

    ok, detail = validates(args.engine_dir, title_id, args.profile_dir)
    if not ok:
        shutil.rmtree(dest, ignore_errors=True)
        print(f"::warning title=Ported game profile rejected::{repo}@{ref[:7]}'s profile for {title_id} ({', '.join(names)}) does not load in this engine ({detail}); the build will use a provisional profile instead.")
        return 0

    dropped = filter_patches(args.engine_dir, title_id, args.profile_dir)
    marked = marks_tables_missing(args.profile_dir, title_id)
    print(f"{title_id}: took the profile from {repo}@{ref[:7]} ({', '.join(sorted(names))}); the engine's loader reads it.")
    if marked is not None:
        print(f"::notice title=Game profile tables will be derived::{repo}@{ref[:7]} ships the profile without its generated shader tables (they are gitignored there), so game.tsv names version 0 as the one its tables are missing for and the build makes them from the game's own files. The profile's keys, settings and notes still apply.")
    for kind, name, why in dropped:
        print(f"::warning title=Game profile patch dropped::{kind} rule {name!r} comes from {repo}@{ref[:7]} and this engine's nso_match refuses it ({why}), so it is not applied; the rest of the profile is.")
    print(f"::notice title=Game profile ported::{title_id}'s profile comes from {repo}@{ref[:7]}, which this engine's tree does not carry. The build uses it through DM_GAMES_DIR; the engine tree is untouched.")
    if args.github_env:
        with open(args.github_env, "a", encoding="utf-8") as f:
            f.write(f"DM_GAMES_DIR={dest.parent}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
