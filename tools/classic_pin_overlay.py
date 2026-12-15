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
import subprocess
import sys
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

    written.extend(restore_ios_metal_tools(engine))
    written.extend(restore_legacy_resource_audit(engine))
    written.extend(restore_launcher_availability(engine))
    written.extend(restore_loader_sdk_api(engine))
    written.extend(restore_loader_mod0_scan(engine))
    written.extend(restore_loader_image_slide(engine))
    written.extend(restore_loader_force_dedupe(engine))
    written.extend(restore_hle_legacy_err_dedupe(engine))
    written.extend(restore_shader_image_stamp(engine))
    written.extend(restore_legacy_typed_output(engine))
    written.extend(restore_legacy_msaa_guard(engine))
    written.extend(restore_legacy_companion_maps(engine))
    written.extend(restore_rewriter_header_guard(engine))
    written.extend(restore_front_screenshot(engine))
    written.extend(stamp_chain_headers(engine))
    return written


# dm/gfx/tools/dmsh_build.py calls ios_metal.tools() when it sets up the iOS precompiled header, but
# 4bb2f47f defines no tools() (and its own test, test_shader_pch.py::test_ios_tools_resolves_once_and_
# falls_back, fails at the pin with "module 'ios_metal' has no attribute '_tools'"). Without it the
# build dies before xcodebuild with "AttributeError: module 'ios_metal' has no attribute 'tools'".
# The patch restores tools() to the contract those tests describe.
_TOOLS_PATCH = Path(__file__).resolve().parents[1] / "patches/classic-tools/ios_metal-tools.patch"
_AUDIT_PATCH = Path(__file__).resolve().parents[1] / "patches/classic-tools/legacy-audit-image-reads.patch"
_LAUNCHER_PATCH = Path(__file__).resolve().parents[1] / "patches/classic-tools/launcher-availability.patch"
_LOADER_PATCH = Path(__file__).resolve().parents[1] / "patches/classic-tools/loader-sdk-api.patch"
_SHOT_PATCH = Path(__file__).resolve().parents[1] / "patches/classic-tools/front-screenshot.patch"
_MOD0_PATCH = Path(__file__).resolve().parents[1] / "patches/classic-tools/loader-mod0-scan.patch"
_MOD0_PATCH2 = Path(__file__).resolve().parents[1] / "patches/classic-tools/loader-mod0-scan.pin2.patch"
_SLIDE_PATCH = Path(__file__).resolve().parents[1] / "patches/classic-tools/loader-image-slide.patch"
_FORCE_DEDUPE_PATCH = Path(__file__).resolve().parents[1] / "patches/classic-tools/loader-force-dedupe.patch"
_ERR_DEDUPE_PATCH = Path(__file__).resolve().parents[1] / "patches/classic-tools/hle-legacy-err-dedupe.patch"
_SHADER_STAMP_PATCH = Path(__file__).resolve().parents[1] / "patches/classic-tools/loader-shader-image-stamp.patch"
_TYPED_OUTPUT_PATCH = Path(__file__).resolve().parents[1] / "patches/classic-tools/legacy-typed-output-side-lib.patch"
_MSAA_GUARD_PATCH = Path(__file__).resolve().parents[1] / "patches/classic-tools/legacy-msaa-guard.patch"
_HEADER_PATCH = Path(__file__).resolve().parents[1] / "patches/classic-tools/rewriter-header-guard.patch"
_HEADER_PATCH2 = Path(__file__).resolve().parents[1] / "patches/classic-tools/rewriter-header-guard.pin2.patch"


def restore_ios_metal_tools(engine: Path) -> list[str]:
    """Apply the missing ios_metal.tools() that the shader step calls. Idempotent."""
    target = engine / "dm/ios/tools/ios_metal.py"
    if not target.is_file():
        return []
    if "def tools(" in target.read_text(encoding="utf-8"):
        return []
    if not (engine / "dm/gfx/tools/dmsh_build.py").is_file() or \
            "ios_metal.tools" not in (engine / "dm/gfx/tools/dmsh_build.py").read_text(encoding="utf-8"):
        # A shader toolchain that never calls ios_metal.tools() needs no such function (b5ac83de-era).
        return []
    if not _TOOLS_PATCH.is_file():
        raise OverlayError(f"missing overlay patch {_TOOLS_PATCH}")
    applied = subprocess.run(["git", "apply", "--whitespace=nowarn", str(_TOOLS_PATCH)],
                             cwd=engine, capture_output=True, text=True)
    if applied.returncode != 0:
        raise OverlayError(
            "could not restore ios_metal.tools() in the classic tree, and the shader step calls it: "
            + (applied.stderr or applied.stdout).strip()[-400:]
        )
    return [target]


def restore_legacy_resource_audit(engine: Path) -> list[str]:
    """Make prepare_legacy_resources.py read the packed library images. Idempotent.

    dmsh_build.py publishes a finished library as one image (b-<V>.img) and removes the folder, while
    the legacy companion audit and the export_* tools it calls read plain folder paths: the audit died
    on FileNotFoundError for b-<V>/_b_build.json. The patch wraps its reads in a folder-first, then
    image view and keeps its writes in the folder beside the image, where the packer finds the
    companions.
    """
    target = engine / "dm/ios/tools/prepare_legacy_resources.py"
    if not target.is_file():
        return []
    if "class Sources" in target.read_text(encoding="utf-8"):
        return []
    if not _AUDIT_PATCH.is_file():
        raise OverlayError(f"missing overlay patch {_AUDIT_PATCH}")
    applied = subprocess.run(["git", "apply", "--whitespace=nowarn", str(_AUDIT_PATCH)],
                             cwd=engine, capture_output=True, text=True)
    if applied.returncode != 0:
        raise OverlayError(
            "could not make the legacy resource audit read the packed library images: "
            + (applied.stderr or applied.stdout).strip()[-400:]
        )
    return [target]


def restore_launcher_availability(engine: Path) -> list[str]:
    """Gate the launcher's newer SwiftUI calls behind #available. Idempotent.

    Launcher.swift calls onChange with two closures (iOS 17's) and scrollBounceBehavior (iOS 16.4)
    while the classic export compiles the app for iOS 16.1, so xcodebuild stopped on three
    availability errors. The patch routes both through the launcher's own launcherScrollMargins
    pattern of a #available-gated View helper.
    """
    target = engine / "dm/ios/Sources/Launcher.swift"
    if not target.is_file():
        return []
    text = target.read_text(encoding="utf-8")
    if "launcherScrollBounce" in text:
        return []
    if "scrollBounceBehavior" not in text and "onChange(of:" not in text:
        # A launcher that predates the iOS 17 calls compiles for iOS 16.1 as it is (b5ac83de-era).
        return []
    if not _LAUNCHER_PATCH.is_file():
        raise OverlayError(f"missing overlay patch {_LAUNCHER_PATCH}")
    applied = subprocess.run(["git", "apply", "--whitespace=nowarn", str(_LAUNCHER_PATCH)],
                             cwd=engine, capture_output=True, text=True)
    if applied.returncode != 0:
        raise OverlayError(
            "could not gate the launcher's SwiftUI calls for the classic deployment target: "
            + (applied.stderr or applied.stdout).strip()[-400:]
        )
    return [target, engine / "dm/ios/Sources/LauncherRow.swift"]


def restore_loader_sdk_api(engine: Path) -> list[str]:
    """Give loader_legacy.inc the SDK queries loader.c keeps for its own branch. Idempotent.

    dm.h declares dm_sdk_modules and dm_sdk_swkbd_workbuf_offset and hle_os.c / hle_swkbd.c /
    hle_stack_alloc.c call them unconditionally, but loader.c defines them only in the branch the
    modern host compiles; the 16.1 Metal 3 build compiles loader_legacy.inc, which never had them,
    so the link failed on two undefined symbols. The patch ports both functions (and the export /
    work-buffer scans they need) onto the legacy loader's own g_mod table.
    """
    target = engine / "dm/host/loader_legacy.inc"
    if not target.is_file():
        return []
    if "dm_sdk_swkbd_workbuf_offset" in target.read_text(encoding="utf-8"):
        return []
    if not _LOADER_PATCH.is_file():
        raise OverlayError(f"missing overlay patch {_LOADER_PATCH}")
    applied = subprocess.run(["git", "apply", "--whitespace=nowarn", str(_LOADER_PATCH)],
                             cwd=engine, capture_output=True, text=True)
    if applied.returncode != 0:
        raise OverlayError(
            "could not port the SDK queries onto the legacy loader: "
            + (applied.stderr or applied.stdout).strip()[-400:]
        )
    return [target]


def restore_loader_mod0_scan(engine: Path) -> list[str]:
    """Bound and repair parse_dynamic's MOD0 lookup. Idempotent.

    parse_dynamic trusted the u32 at the module base + 4 as the MOD0 offset and read
    through it unchecked: Lucky Tower Ultimate's sdk image begins with branch stubs,
    +4 read as the offset walked the loader off the map (CRASH sig=11 at
    base + 0x14342df7, pc=parse_dynamic+0x30) and the game never booted. The patch
    checks the word against the image size, finds MOD0 by its magic when the head
    convention is missing, and keeps a wrong dynamic offset inside the image.
    """
    target = engine / "dm/host/loader_legacy.inc"
    if not target.is_file():
        # The b5ac83de-era loader keeps parse_dynamic in loader.c itself.
        target = engine / "dm/host/loader.c"
    if not target.is_file():
        return []
    if "found MOD0 at" in target.read_text(encoding="utf-8"):
        return []
    errors = []
    for patch in (_MOD0_PATCH, _MOD0_PATCH2):
        if not patch.is_file():
            continue
        applied = subprocess.run(["git", "apply", "--whitespace=nowarn", str(patch)],
                                 cwd=engine, capture_output=True, text=True)
        if applied.returncode == 0:
            return [target]
        errors.append(f"{patch.name}: " + (applied.stderr or applied.stdout).strip()[-300:])
    raise OverlayError(
        "could not harden parse_dynamic in the classic tree: " + " | ".join(errors)
    )


def restore_loader_image_slide(engine: Path) -> list[str]:
    """Slide the guest image past linker branch islands. Idempotent.

    The app's __TEXT exceeds one 128 MB branch reach, so ld64 pages branch
    islands in at 16K boundaries; one landed at the start of the sdk module
    section and the whole guest image shifted a page. The loader then read
    every image offset 0x4000 early (FATAL sdk: no MOD0) and the game never
    booted. The patch finds the image's own head inside the section and
    treats everything before it as the island prefix.
    """
    target = engine / "dm/host/loader_legacy.inc"
    if not target.is_file():
        return []
    if "past linker branch islands" in target.read_text(encoding="utf-8"):
        return []
    if not _SLIDE_PATCH.is_file():
        raise OverlayError(f"missing overlay patch {_SLIDE_PATCH}")
    applied = subprocess.run(["git", "apply", "--whitespace=nowarn", str(_SLIDE_PATCH)],
                             cwd=engine, capture_output=True, text=True)
    if applied.returncode != 0:
        raise OverlayError(
            "could not teach the loader to slide past branch islands in the classic tree: "
            + (applied.stderr or applied.stdout).strip()[-400:]
        )
    return [target]


def restore_shader_image_stamp(engine: Path) -> list[str]:
    """The classic shader loader accepts the packed library image without a folder stamp.

    An IPA packs a finished shader library as the one file b-<chain>.img (pack_ipa.py),
    whose inputs.tsv lives inside the image; the folder beside it exists only when the
    library ships as separate files. The loader used to demand the folder's stamp before
    opening the image, so every shader load failed and the game drew a black screen.
    Idempotent.
    """
    target = engine / "dm/gfx/nvn/legacy/nvn_shader_image.h"
    if not target.is_file():
        return []
    if "The image's own inputs.tsv stands" in target.read_text(encoding="utf-8"):
        return []
    if not _SHADER_STAMP_PATCH.is_file():
        raise OverlayError(f"missing overlay patch {_SHADER_STAMP_PATCH}")
    applied = subprocess.run(["git", "apply", "--whitespace=nowarn", str(_SHADER_STAMP_PATCH)],
                             cwd=engine, capture_output=True, text=True)
    if applied.returncode != 0:
        raise OverlayError(
            "could not teach the loader to open the packed shader image: "
            + (applied.stderr or applied.stdout).strip()[-400:]
        )
    return [target, engine / "dm/gfx/nvn/nvn_shader_image.h"]


def restore_legacy_typed_output(engine: Path) -> list[str]:
    """Take the fragment's typed-output entry from its side library <key>_bx,
    and specialize it per pipeline the way the modern renderer does.

    dmsh_build.py cuts main0_u (the typed-integer output entry) into the side
    library <key>_bx.metallib, and the modern host reads it from there when the
    reflection carries entry_u_side. The legacy host only ever looked in the base
    <key>_b library, reported 'integer-output entry main0_u unavailable', and drew
    every integer-target pipeline with the float entry -- whose mismatched output
    typing faulted the GPU at the first real passes (page fault, then every command
    buffer ignored: a dead screen with the game and music running).

    Even once found, main0_u's colour outputs are gated on function constants
    (dmsh_entry.py fs_uint: DMSH_UINT_FC + n / DMSH_SINT_FC + n), so the
    specialization must name the pipeline's target classes: the all-default
    specialization the loader starts from makes every output float again. The
    patch ports the modern host's pso_cls_cfmt / typed_fn (nvn_mtl.m): the PSO
    compares each attachment's class with what main0 declares (the reflection's
    float_colors / uint_colors / sint_colors), and on a mismatch takes main0_u
    specialized for those classes, stripping a depth output for a pass with no
    depth attachment. Idempotent.
    """
    target = engine / "dm/gfx/nvn/legacy/nvn_mtl_legacy.inc"
    if not target.is_file():
        return []
    if "taken from its side library" in target.read_text(encoding="utf-8"):
        return []
    if not _TYPED_OUTPUT_PATCH.is_file():
        raise OverlayError(f"missing overlay patch {_TYPED_OUTPUT_PATCH}")
    applied = subprocess.run(["git", "apply", "--whitespace=nowarn", str(_TYPED_OUTPUT_PATCH)],
                             cwd=engine, capture_output=True, text=True)
    if applied.returncode != 0:
        raise OverlayError(
            "could not teach the legacy loader the typed-output side library: "
            + (applied.stderr or applied.stdout).strip()[-400:]
        )
    return [target]


def restore_legacy_msaa_guard(engine: Path) -> list[str]:
    """Multisample guard for one title, in the pocket builder's legacy method.

    Metal holds one rasterSampleCount per pipeline, so a render pass whose
    attachments disagree in sample counts is unrepresentable and its first draw
    faults the GPU address space (Lucky Tower Ultimate's Unity first frame mixes
    counts; the fault then wedges the whole device). The guard keeps the largest
    attachment group and drops the rest, remaps multisample backings the GPU
    cannot create, and traces both cases as [LTU-MSAA-v1]. Idempotent.
    """
    target = engine / "dm/gfx/nvn/legacy/nvn_mtl_legacy.inc"
    if not target.is_file():
        return []
    if "LTU-MSAA-v1" in target.read_text(encoding="utf-8"):
        return []
    if not _MSAA_GUARD_PATCH.is_file():
        raise OverlayError(f"missing overlay patch {_MSAA_GUARD_PATCH}")
    applied = subprocess.run(["git", "apply", "--whitespace=nowarn", str(_MSAA_GUARD_PATCH)],
                             cwd=engine, capture_output=True, text=True)
    if applied.returncode != 0:
        raise OverlayError(
            "could not install the legacy multisample guard: "
            + (applied.stderr or applied.stdout).strip()[-400:]
        )
    return [target]


# The legacy GPU companions (nonpoint-v1, atomic-v1 and friends) are real folders that
# dm/ios/tools/prepare_legacy_resources.py exports beside the packed shader library folder,
# and the runtime reads them as plain files (nvn_mtl_legacy.inc: nonpoint_vertex and the
# atomic/layered/zero-image readers). The library itself ships as the single file
# b-<chain>.img, whose pack_ipa.py map (library_map) drops any loose folder beside the
# image -- so the companions never reached the app and every triangle pipeline failed with
# "Missing or mismatched non-point source": the game ran (music) but drew nothing.
# Each companion folder is now mapped into the app beside the image (the guard keeps the
# mapping out of builds that shipped the library as one folder). Idempotent.
_COMPANION_DIRS = (
    "atomic-v1", "fragment-image-v1", "guarded-index-v1", "layered-v1",
    "min-reduction-v1", "nonpoint-v1", "sampler-limit-v1", "zero-image-v1",
)
_MSL_MAP_ANCHOR = 'if [ "$MSLDIR" != none ]; then MAPS+=("$P/msl/$MSLDIR=$MSL_IOS/$MSLDIR"); fi'
_MSL_MAP_PROG_ANCHOR = ('    if [ "$MSLDIR" != none ]; then '
                        'MAPS+=("$P/msl/p$PN/$MSLDIR=$MSL_IOS/$MSLDIR"); fi')


def _companion_map_lines(prefix: str) -> str:
    dirs = " ".join(_COMPANION_DIRS)
    return (
        "\n# The legacy GPU companions (nonpoint-v1 and friends) are real folders beside the\n"
        "# shader image (dm/ios/tools/prepare_legacy_resources.py exports them there): the\n"
        "# runtime reads them as plain files (nvn_mtl_legacy.inc), so each is mapped into the\n"
        "# app beside the image that pack_ipa.py's library_map would otherwise ship alone.\n"
        f"for d in {dirs}; do\n"
        f'  if [ -d "$MSL_IOS/$MSLDIR/$d" ]; then MAPS+=("{prefix}/$d=$MSL_IOS/$MSLDIR/$d"); fi\n'
        "done"
    )


def restore_legacy_companion_maps(engine: Path) -> list[str]:
    """Map the legacy GPU companion folders into the app beside the shader image.

    pack_ipa.py's library_map ships an img-backed shader library as just b-<chain>.img and
    drops the loose nonpoint-v1/ and sibling folders beside it, so the runtime could not
    build any non-point vertex variant and every triangle pipeline was rejected (black
    screen with music). This maps each companion folder that exists beside the library
    into the app at msl/b-<chain>/<kind>-v1, exactly where the runtime reads it. The guard
    leaves img-less folder libraries alone (their library map already carries the folders).
    Idempotent.
    """
    target = engine / "dm/ios/tools/build_ipa.sh"
    if not target.is_file():
        return []
    text = target.read_text(encoding="utf-8")
    if "The legacy GPU companions" in text:
        return []
    if '"$P/msl/$MSLDIR/$leaf=' in text:
        # A packer that already maps each companion leaf (b5ac83de's build_ipa.sh) needs no overlay.
        return []
    for anchor, prefix in ((_MSL_MAP_ANCHOR, "$P/msl/$MSLDIR"),
                           (_MSL_MAP_PROG_ANCHOR, "$P/msl/p$PN/$MSLDIR")):
        if text.count(anchor) != 1:
            raise OverlayError(
                f"the shader library mapping moved in {target}: expected one occurrence of "
                f"{anchor!r}, found {text.count(anchor)}"
            )
        text = text.replace(anchor, anchor + _companion_map_lines(prefix), 1)
    target.write_text(text, encoding="utf-8")
    return [target]


def restore_loader_force_dedupe(engine: Path) -> list[str]:
    """A duplicate forced-takeover registration keeps the first entry at run time.

    The same guest symbol can arrive from two eras of the HLE table, and the boot
    used to abort on the first duplicate (FATAL duplicate entry ... err::ShowError).
    Idempotent.
    """
    target = engine / "dm/host/loader.c"
    if not target.is_file():
        return []
    text = target.read_text(encoding="utf-8")
    if "keeping the first" in text:
        return []
    if "force_entry_label" not in text:
        # The dual-era registration shape the patch handles is absent at this pin (b5ac83de-era).
        return []
    if not _FORCE_DEDUPE_PATCH.is_file():
        raise OverlayError(f"missing overlay patch {_FORCE_DEDUPE_PATCH}")
    applied = subprocess.run(["git", "apply", "--whitespace=nowarn", str(_FORCE_DEDUPE_PATCH)],
                             cwd=engine, capture_output=True, text=True)
    if applied.returncode != 0:
        raise OverlayError(
            "could not teach the loader to keep the first forced-takeover entry: "
            + (applied.stderr or applied.stdout).strip()[-400:]
        )
    return [target]


def restore_hle_legacy_err_dedupe(engine: Path) -> list[str]:
    """The legacy misc HLE table's err::ShowError entry is gone (hle_err.c owns it)."""
    target = engine / "dm/host/hle_misc_legacy.inc"
    if not target.is_file():
        return []
    if "moved to hle_err.c" in target.read_text(encoding="utf-8"):
        return []
    if not _ERR_DEDUPE_PATCH.is_file():
        raise OverlayError(f"missing overlay patch {_ERR_DEDUPE_PATCH}")
    applied = subprocess.run(["git", "apply", "--whitespace=nowarn", str(_ERR_DEDUPE_PATCH)],
                             cwd=engine, capture_output=True, text=True)
    if applied.returncode != 0:
        raise OverlayError(
            "could not drop the legacy err::ShowError registration: "
            + (applied.stderr or applied.stdout).strip()[-400:]
        )
    return [target]


def restore_rewriter_header_guard(engine: Path) -> list[str]:
    """Keep the module header words out of the rewriter's code scans, and check them
    at the end. Idempotent.

    parse_dynamic reads the entry word, the MOD0 pointer at +4 and the header and
    dynamic table they name. nso_code.data_blocks only kept code scans off an NRO0
    header: when a module's MOD0 header sits in text (Lucky Tower Ultimate's sdk has
    it next to the entry), the scan read its words as instructions and a site replaced
    them, so the shipped module had no MOD0 left anywhere and died in parse_dynamic
    at boot. The patch extends the same protection to NSO heads and makes patch_nso.py
    fail the build if any pass rewrote those words.
    """
    nso_code = engine / "dm/tools/nso_code.py"
    patch_nso = engine / "dm/tools/patch_nso.py"
    if not nso_code.is_file() or not patch_nso.is_file():
        return []
    if ("road map (parse_dynamic)" in nso_code.read_text(encoding="utf-8")
            and "CONV_OK" in patch_nso.read_text(encoding="utf-8")):
        return []
    if not _HEADER_PATCH.is_file():
        raise OverlayError(f"missing overlay patch {_HEADER_PATCH}")
    errors = []
    for patch in (_HEADER_PATCH, _HEADER_PATCH2):
        if not patch.is_file():
            continue
        applied = subprocess.run(["git", "apply", "--whitespace=nowarn", str(patch)],
                                 cwd=engine, capture_output=True, text=True)
        if applied.returncode == 0:
            return [nso_code, patch_nso]
        errors.append(f"{patch.name}: " + (applied.stderr or applied.stdout).strip()[-300:])
    raise OverlayError(
        "could not guard the module header in the classic tree: " + " | ".join(errors)
    )


def restore_front_screenshot(engine: Path) -> list[str]:
    """Port front_screenshot_take onto the legacy front. Idempotent.

    The in-game menu's Take Screenshot row (GameMenu.swift) and the controller Capture button call
    front_screenshot_take, which front_ios.m defines only inside its modern-renderer branch; the
    16.1 Metal 3 build compiles front_ios_legacy.inc instead and the link failed on the missing
    symbol. The patch ports the capture cluster (dm_gfx_capture_next into Photos, Documents/album/
    fallback) with its g_root / g_layer statics matching the legacy front's own.
    """
    target = engine / "dm/ios/Sources/front_ios_legacy.inc"
    if not target.is_file():
        return []
    if "front_screenshot_take" in target.read_text(encoding="utf-8"):
        return []
    if not _SHOT_PATCH.is_file():
        raise OverlayError(f"missing overlay patch {_SHOT_PATCH}")
    applied = subprocess.run(["git", "apply", "--whitespace=nowarn", str(_SHOT_PATCH)],
                             cwd=engine, capture_output=True, text=True)
    if applied.returncode != 0:
        raise OverlayError(
            "could not port the screenshot capture onto the legacy front: "
            + (applied.stderr or applied.stdout).strip()[-400:]
        )
    return [target]


def stamp_chain_headers(engine: Path) -> list[str]:
    """Re-stamp the chain version headers from this tree's own dmsh_chain.py. Idempotent.

    The chain version is content-addressed: dmsh_chain.version() hashes the sources the chain runs
    (dmsh_chain.FILES, ios_metal.py among them), so the overlay's own edits change it. dmsh_build
    then writes its libraries to ``b-<V>/`` for the V this tree computes while build_ipa.sh packs
    against the DMSH_CHAIN the chain header names, and a header that no longer matches dies at
    "no iOS shader libraries". The classic renderer reads dm/gfx/nvn/legacy/dmsh_chain.h, which
    nothing re-stamps (scripts/build_ipa_from_nsp.py chain_header() covers only the main copy), and
    at 4bb2f47f the committed copy is already stale. Both copies are the same generated text:
    stamp the main one with the engine's own tool and mirror it.
    """
    tool = engine / "dm/gfx/tools/dmsh_chain.py"
    if not tool.is_file():
        raise OverlayError(f"missing {tool}")
    ran = subprocess.run([sys.executable, str(tool), "--header"], cwd=engine,
                         capture_output=True, text=True)
    if ran.returncode != 0:
        raise OverlayError("dmsh_chain.py --header failed: " + (ran.stderr or ran.stdout).strip()[-400:])
    main = engine / "dm/gfx/nvn/dmsh_chain.h"
    if not main.is_file() or "#define DMSH_CHAIN" not in main.read_text(encoding="utf-8"):
        raise OverlayError(f"dmsh_chain.py --header wrote no chain version to {main}")
    written = [main]
    legacy = engine / "dm/gfx/nvn/legacy/dmsh_chain.h"
    if legacy.parent.is_dir():
        legacy.write_bytes(main.read_bytes())
        written.append(legacy)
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
