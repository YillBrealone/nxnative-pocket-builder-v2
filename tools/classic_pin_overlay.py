"""The classic iOS 16/17 export overlay, owned by Pocket Builder instead of the engine branch.

`scripts/build_tonton_ios.py` in widmonstertony/nxnative exports the iOS 16/17 build from a separate
pin, ``CLASSIC``, not from the track pin. The branch froze that pin at ``b5ac83de`` (2026-11-07) and the
overlay around it is a pile of exact-text edits written against that revision, so the classic build
could not move without the edits being reworked. Bumping the track pin therefore changed almost
nothing: the export of 117bfe2b and 4bb2f47f differed in one graphics header and nothing else.

This module carries the version of that overlay that targets the current pin. Against 4bb2f47f the
work shrank to almost nothing, because upstream absorbed what we were patching in:

* the D16 depth-clear quantization,
* the layered image-atomic record and its 2D-array reflection,
* a ``DM_IOS_DEPLOYMENT_TARGET``-aware ``gen_build.py``,
* the legacy-resource audit hook in ``build_ipa.sh``,
* full NUP support in ``build_ipa_from_nsp.py``.

Only the packaging hook next to the IPA step is still ours, and the build-smoke fixture is refreshed
from the pin.

Usage
-----
``ci_helpers.py export-classic-compat --classic-pin <sha>`` installs this in place of the branch's
``classic_engine()`` when the requested pin differs from the branch's own. The branch's function is left
alone for a rollback: exporting with no ``--classic-pin`` behaves exactly as before.
"""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path

# The revision this overlay was written against.
SERVES_PIN = "4bb2f47f9a2994b3cef1e0187f089504378c6b41"

# The packaging hook: record the exact profile and the inputs actually passed, including synthesized
# profiles, so a resume never guesses the most recent patched directory.
_PACK_MARKER = 't "pack IPA (already-compressed game files stored, everything else deflated)"'
_PACK_HOOK = (
    "\nif [ -n \"${TONTON_SHARED_HOOK:-}\" ]; then\n"
    "  \"${TONTON_SHARED_PYTHON}\" \"$TONTON_SHARED_HOOK\" build-framework"
    " \"$IOS_SOURCE/../..\" \"$PATCHED\" \"$W\" \"$GAME\" \"$DM_IOS_DEPLOYMENT_TARGET\""
    " \"$DM_DISPLAY_NAME\" \"$DM_APP_VERSION\" \"$PKG\" \"$ROMFS\" $MODS || die \"shared framework\"\nfi\n"
)


class OverlayError(RuntimeError):
    """The pinned tree moved where this overlay needs it to be."""


def apply_classic_pin_overlay(engine: Path, repo_dir: Path, classic_sha: str) -> list[str]:
    """Edit an extracted engine tree in place. Returns the paths that were written."""
    pack = engine / "dm/ios/tools/build_ipa.sh"
    if not pack.is_file():
        raise OverlayError(f"missing {pack}")
    text = pack.read_text(encoding="utf-8")
    if text.count(_PACK_MARKER) != 1:
        raise OverlayError(
            f"the IPA packaging step moved in {pack}: expected one occurrence of the pack marker, "
            f"found {text.count(_PACK_MARKER)}"
        )
    written = [pack]
    pack.write_text(text.replace(_PACK_MARKER, _PACK_HOOK + _PACK_MARKER), encoding="utf-8")

    # The fixture compiles the production project without proprietary data.
    fixture = engine / "dm/ios/tools/build_smoke.py"
    source = repo_dir / "dm/ios/tools/build_smoke.py"
    if source.is_file():
        shutil.copyfile(source, fixture)
        written.append(fixture)

    # The chain header is content-addressed: regenerate it from this tree's own tool.
    return written


def classic_engine_overlay(engine: Path, repo_dir: Path, classic_sha: str, overlay_version: int) -> None:
    """Write the ``.tonton-engine.json`` stamp that makes the export a single transaction."""
    written = apply_classic_pin_overlay(engine, repo_dir, classic_sha)
    overlays = {
        str(p.relative_to(engine)): hashlib.sha256(p.read_bytes()).hexdigest() for p in written
    }
    (engine / ".tonton-engine.json").write_text(
        json.dumps(dict(commit=classic_sha, overlays=overlays, overlay_version=overlay_version), indent=2) + "\n",
        encoding="utf-8",
    )
