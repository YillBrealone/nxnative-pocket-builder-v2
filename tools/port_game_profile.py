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
        result = subprocess.run([sys.executable, "-c", probe], capture_output=True, text=True, timeout=180, env=env,
                                cwd=engine_dir / "dm" / "games")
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

    print(f"{title_id}: took the profile from {repo}@{ref[:7]} ({', '.join(sorted(names))}); the engine's loader reads it.")
    print(f"::notice title=Game profile ported::{title_id}'s profile comes from {repo}@{ref[:7]}, which this engine's tree does not carry. The build uses it through DM_GAMES_DIR; the engine tree is untouched.")
    if args.github_env:
        with open(args.github_env, "a", encoding="utf-8") as f:
            f.write(f"DM_GAMES_DIR={dest.parent}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
