#!/usr/bin/env python3
"""Apply Pocket Builder host & UI upgrades to a checked-out NxNative engine tree.

Designed to work cleanly across all three engine tracks:
- `nx2apple` (`LNPANDY/NX2Apple` after `tools/engine.py sync`)
- `standard` (`seedds/nxnative`)
- `compat` (`widmonstertony/nxnative`, including its exported classic iOS 16/17 tree)

No whole-file SHA-256 locks are used, so daily upstream tracking PRs can advance
commits safely while structural post-conditions (brace balance, Han-character
hygiene, and required markers) fail closed if an upstream refactor conflicts.
"""

from __future__ import annotations

import argparse
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))

from classic_renderer_fixes import apply_classic_renderer_fixes

MARK_REPREP = "REPREP fs ReadFile EFAULT retry fix"
BUDGET = 64
TOTAL_BUDGET = 4096
NOTES = 8

HAN_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")


def _span_end(text: str, start: int) -> int:
    idx = text.index("{", start)
    depth = 0
    while idx < len(text):
        ch = text[idx]
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return idx + 1
        idx += 1
    raise RuntimeError("Unbalanced braces while scanning C block")


def patch_hle_fs_efault(engine_dir: Path) -> str:
    path = engine_dir / "dm/host/hle_fs.c"
    if not path.is_file():
        raise RuntimeError(f"Expected host filesystem source missing: {path}")

    text = path.read_text(encoding="utf-8")
    if MARK_REPREP in text:
        return "hle_fs.c: EFAULT retry fix already present"

    before_balance = text.count("{") - text.count("}")
    before_keeps = text.count('err_res("pread"')

    m_ptr = re.search(r"if \(errno == EFAULT && \(\*reprep\)\+\+ < (?P<n>\d+)\) \{", text)
    m_val = re.search(r"if \(errno == EFAULT && reprep\+\+ < (?P<n>\d+)\) \{", text)
    if m_ptr:
        start = m_ptr
        counter = "(*reprep)"
        decls = list(re.finditer(r"^(?P<indent>[ \t]*)(?P<decl>size_t got = 0;)$", text[: start.start()], re.M))
        if not decls:
            raise RuntimeError("hle_fs.c: could not find `size_t got = 0;` before `(*reprep)++`")
        decl_m = decls[-1]
    elif m_val:
        start = m_val
        counter = "reprep"
        decls = list(
            re.finditer(r"^(?P<indent>[ \t]*)(?P<decl>[^\n]*\bint reprep = 0\b[^\n]*)$", text[: start.start()], re.M)
        )
        if not decls:
            raise RuntimeError("hle_fs.c: could not find `int reprep = 0` before `reprep++`")
        decl_m = decls[-1]
    else:
        raise RuntimeError("hle_fs.c: unrecognized EFAULT retry pattern")

    decl_added = (
        f"{decl_m.group('indent')}long reprep_at = -1, reprep_total = 0; "
        f"static _Atomic unsigned reprep_notes;   /* fs ReadFile EFAULT retry fix */"
    )
    delta = len("\n" + decl_added)
    text = text[: decl_m.end()] + "\n" + decl_added + text[decl_m.end() :]
    s_idx = start.start() + delta
    end_idx = text.index("continue; }", start.end() + delta) + len("continue; }")

    retry_block = f"""if (errno == EFAULT) {{   /* {MARK_REPREP}: retry per stalled offset, cap per call, zero-fill permanently unreadable spans */
                if ((long)got != reprep_at) {{ {counter} = 0; reprep_at = (long)got; }}
                if ({counter}++ < {BUDGET} && ++reprep_total < {TOTAL_BUDGET}) {{
                    dm_guest_write_prepare((uint8_t *)buf + got, sz - got); continue; }}
                if (reprep_notes++ < {NOTES}) {{
                    vm_address_t ra = (vm_address_t)((uint8_t *)buf + got); vm_size_t rs = 0; vm_region_basic_info_data_64_t vi; mach_msg_type_number_t cnt = VM_REGION_BASIC_INFO_COUNT_64; mach_port_t obj = MACH_PORT_NULL;
                    kern_return_t kr = vm_region_64(mach_task_self(), &ra, &rs, VM_REGION_BASIC_INFO_64, (vm_region_info_t)&vi, &cnt, &obj);
                    LOG("[RED] fs ReadFile into %p+%#zx failed at +%#zx (EFAULT) after %d retries: VM region %#lx+%#lx protection %d%s -- returning the span zero-filled",
                        buf, sz, got, {counter} - 1, (unsigned long)ra, (unsigned long)rs, kr == KERN_SUCCESS ? vi.protection : -1, kr == KERN_SUCCESS ? "" : " (none)"); }}
                else LOG("[RED] fs ReadFile into %p+%#zx: page at +%#zx stayed read-only after %d retries (zero-filled)", buf, sz, got, {counter} - 1);
                memset((uint8_t *)buf + got, 0, sz - got);
                got = sz;
                break; }}"""

    text = text[:s_idx] + retry_block + text[end_idx:]
    stale = text.find("if (errno == EFAULT) {", s_idx + len(retry_block))
    if stale >= 0 and stale - (s_idx + len(retry_block)) < 200:
        stale_end = _span_end(text, stale)
        if "vm_region_64" not in text[stale:stale_end]:
            raise RuntimeError("hle_fs.c: unrecognized trailing EFAULT branch")
        stripped = text[stale_end:].lstrip()
        if stripped.startswith("return err_res"):
            stripped = "            " + stripped
        text = text[:stale].rstrip(" \t") + stripped

    if (text.count("{") - text.count("}")) != before_balance:
        raise RuntimeError("hle_fs.c: brace balance changed after EFAULT patch")
    if text.count('err_res("pread"') != before_keeps:
        raise RuntimeError("hle_fs.c: pread error return count changed after EFAULT patch")

    path.write_text(text, encoding="utf-8")
    return "hle_fs.c: applied converging EFAULT retry fix"


def localize_ios_sources(engine_dir: Path) -> list[str]:
    """Ensure 100% English host UI strings across modern and classic iOS front ends."""
    notes: list[str] = []
    sources_dir = engine_dir / "dm/ios/Sources"
    if not sources_dir.is_dir():
        return notes

    # 1. Gamepad & Legacy Gamepad button labels
    pad_replacements = [
        ('@"\u5954\u8dd1"', '@"Run"'),
        ('@"\u7784\u51c6"', '@"Aim"'),
        ('@"\u6295\u63b7"', '@"Throw"'),
        ('@"\u5df2\u9501\u6cb9\u95e8"', '@"Gas ON"'),
        ('@"\u6cb9\u95e8\u9501"', '@"Gas"'),
        ('@"\u5239\u8f66"', '@"Brake"'),
    ]
    for name in ("DmGamepad.m", "DmGamepad_legacy.inc"):
        p = sources_dir / name
        if p.is_file():
            orig = p.read_text(encoding="utf-8")
            updated = orig
            for old, new in pad_replacements:
                updated = updated.replace(old, new)
            if updated != orig:
                p.write_text(updated, encoding="utf-8")
                notes.append(f"{name}: localized touch button labels to English")

    # 2. FPS / framegen overlay label in front_ios.m and front_ios_legacy.inc
    for name in ("front_ios.m", "front_ios_legacy.inc"):
        p = sources_dir / name
        if p.is_file():
            orig = p.read_text(encoding="utf-8")
            updated = orig.replace(
                '@"\u6e32\u67d3 %.0f \u00b7 \u663e\u793a %.0f"',
                '@"Render %.0f \u00b7 Display %.0f"',
            )
            if updated != orig:
                p.write_text(updated, encoding="utf-8")
                notes.append(f"{name}: localized framegen counter label to English")

    # 3. LauncherSettings.swift (classic A12Z engine ships a simplifiedChinese dictionary + zh_Hans override)
    ls = sources_dir / "LauncherSettings.swift"
    if ls.is_file():
        orig = ls.read_text(encoding="utf-8")
        updated = re.sub(
            r"static let simplifiedChinese:\s*\[String:\s*String\]\s*=\s*\[.*?\]",
            "static let simplifiedChinese: [String: String] = [:]",
            orig,
            flags=re.S,
        )
        updated = updated.replace("return chinese(source)", "return source")
        if updated != orig:
            ls.write_text(updated, encoding="utf-8")
            notes.append("LauncherSettings.swift: switched host UI strings to English")

    # 4. Launcher.swift (classic A12Z iCloud save section + zh_Hans_CN locale override)
    launcher = sources_dir / "Launcher.swift"
    if launcher.is_file():
        orig = launcher.read_text(encoding="utf-8")
        updated = orig
        launcher_map = [
            ("/// \u4e91\u5b58\u6863:", "/// Cloud saves:"),
            ("/// \u4e91\u5b58\u6863 too).", "/// Cloud saves too)."),
            ('"iCloud \u5b58\u6863"', '"iCloud Saves"'),
            ('"\u81ea\u52a8\u540c\u6b65"', '"Auto Sync"'),
            (
                '"\u5404\u8bbe\u5907\u4f7f\u7528\u540c\u4e00 iCloud \u8d26\u53f7\u3002\u8fdb\u5165\u6e38\u620f\u65f6\u8bfb\u53d6\u5b58\u6863\uff0c\u4fdd\u5b58\u540e\u81ea\u52a8\u540c\u6b65\u3002"',
                '"Uses the same iCloud account across devices. Syncs automatically on launch and save."',
            ),
            ('"\u4e91\u5b58\u6863"', '"Cloud Saves"'),
            ('"\u5173\u95ed"', '"Off"'),
            ('"\u9009\u62e9 iCloud \u4e91\u76d8\u6587\u4ef6\u5939\u2026"', '"Choose iCloud Drive Folder\u2026"'),
            ('"\u9009\u62e9\u5176\u4ed6\u6587\u4ef6\u5939\u2026"', '"Choose Another Folder\u2026"'),
            ('"\u5df2\u4fdd\u5b58\u3002\u5f00\u59cb\u6e38\u620f\u540e\u5c06\u4f7f\u7528\u6b64\u6587\u4ef6\u5939\u3002"', '"Saved. This folder will be used when the game starts."'),
            ('"\u65e0\u6cd5\u4fdd\u5b58\u6b64\u6587\u4ef6\u5939\uff0c\u8bf7\u9009\u62e9\u5176\u4ed6\u6587\u4ef6\u5939\u3002"', '"Could not save this folder. Please choose another folder."'),
            ('"\u5173\u95ed\u4e91\u5b58\u6863"', '"Turn Off Cloud Saves"'),
            (
                '"\u8bf7\u9009\u62e9 iCloud \u4e91\u76d8\u6587\u4ef6\u5939\uff0c\u5e76\u5728 Mac \u7aef\u9009\u62e9\u540c\u4e00\u6587\u4ef6\u5939\u3002\u6e38\u620f\u542f\u52a8\u65f6\u8bfb\u53d6\u4e91\u5b58\u6863\uff0c\u4fdd\u5b58\u540e\u540c\u6b65\uff1b\u88ab\u66ff\u6362\u7684\u5b58\u6863\u4fdd\u7559\u5728 save-backups \u4e2d\u3002"',
                '"Choose an iCloud Drive folder to sync saves on launch and after saving; replaced saves are kept in save-backups."',
            ),
            (
                '"\u4e4b\u524d\u9009\u62e9\u7684\u6587\u4ef6\u5939\u5df2\u65e0\u6cd5\u8bfb\u53d6\uff08\u5e94\u7528\u7b7e\u540d\u5df2\u6539\u53d8\uff09\uff0c\u8bf7\u91cd\u65b0\u9009\u62e9\u3002"',
                '"The previously chosen folder can no longer be read (app signature changed). Please choose it again."',
            ),
            ('.environment(\\.locale, Locale(identifier: "zh_Hans_CN"))', '.environment(\\.locale, Locale(identifier: "en_US"))'),
        ]
        for old, new in launcher_map:
            updated = updated.replace(old, new)
        if updated != orig:
            launcher.write_text(updated, encoding="utf-8")
            notes.append("Launcher.swift: localized cloud-save UI and locale to English")

    # 5. main.m (classic A12Z cartridge error alerts)
    main_m = sources_dir / "main.m"
    if main_m.is_file():
        orig = main_m.read_text(encoding="utf-8")
        updated = (
            orig.replace('@"\u5361\u5e26\u6682\u65f6\u65e0\u6cd5\u542f\u52a8"', '@"Unable to Start Game"')
            .replace(
                '@"\u8bf7\u68c0\u67e5\u8be5\u6e38\u620f\u7684\u8d44\u6e90\u662f\u5426\u5df2\u5b8c\u6574\u79fb\u5165\u6e38\u620f\u5323\u3002"',
                '@"Check that all game resources have been copied into the app folder."',
            )
            .replace('@"\u6e38\u620f\u81ea\u5e26\u5f15\u64ce\u672a\u80fd\u542f\u52a8\u3002"', '@"The bundled game host failed to start."')
            .replace('@"\u597d"', '@"OK"')
        )
        if updated != orig:
            main_m.write_text(updated, encoding="utf-8")
            notes.append("main.m: localized startup alert strings to English")

    return notes


def tune_stick_curve(engine_dir: Path) -> list[str]:
    """Tune virtual thumbstick full-deflection & deadzone constants for responsive mobile play."""
    notes: list[str] = []
    sources_dir = engine_dir / "dm/ios/Sources"
    for name in ("DmPadGeometry.h", "DmGamepad.m", "DmGamepad_legacy.inc"):
        p = sources_dir / name
        if p.is_file():
            orig = p.read_text(encoding="utf-8")
            updated = orig.replace("K_FULL = 0.8,", "K_FULL = 0.72,").replace("K_DEAD = 0.1,", "K_DEAD = 0.05,")
            if updated != orig:
                p.write_text(updated, encoding="utf-8")
                notes.append(f"{name}: tuned stick responsiveness (K_FULL=0.72, K_DEAD=0.05)")
    return notes


def install_separate_romfs_handoff(engine_dir: Path) -> str:
    """Install guarded two-phase separate-RomFS stage/resume hook into build_ipa_from_nsp.py."""
    script = engine_dir / "scripts/build_ipa_from_nsp.py"
    if not script.is_file():
        raise RuntimeError(f"Missing build script: {script}")

    text = script.read_text(encoding="utf-8")
    if "NX_ROMFS_HANDOFF_V2" in text:
        return "build_ipa_from_nsp.py: separate-RomFS handoff already installed"

    matches = list(re.finditer(r"(?m)^([ ]+)game = dirs\[pkg_ver\]\n", text))
    if len(matches) != 1:
        raise RuntimeError(
            f"build_ipa_from_nsp.py: expected exactly one `game = dirs[pkg_ver]` anchor, found {len(matches)}"
        )

    indent = matches[0].group(1)
    hook_lines = [
        "# NX_ROMFS_HANDOFF_V2: guarded two-phase separate-RomFS extraction & SHA-256 verification.",
        "if os.environ.get('NX_ROMFS_PHASE') in ('stage', 'resume'):",
        "    import hashlib as _handoff_hashlib, json as _handoff_json",
        "    _handoff_phase = os.environ['NX_ROMFS_PHASE']",
        "    _handoff_rt = Path(os.environ['RUNNER_TEMP']).resolve()",
        "    _handoff_image = game / 'RomFS.img'",
        "    _handoff_meta = _handoff_rt / 'nxnative-romfs-handoff.json'",
        "    if (romfs_mode != 'separate' or work.is_symlink()",
        "            or not _handoff_image.is_file() or _handoff_image.is_symlink()",
        "            or _handoff_image.stat().st_size <= 0",
        "            or not _handoff_image.resolve().is_relative_to((work.resolve() / 'extract').resolve())",
        "            or g.get('programs', '') or globals().get('PROGRAM_INDEX', 0)",
        "            or getattr(args, 'in_programs', None) is not None):",
        "        raise BuildError('Separate RomFS handoff: unsupported or unsafe image, work folder, or multi-program game.')",
        "    _handoff_sha = _handoff_hashlib.sha256()",
        "    with _handoff_image.open('rb') as _hf:",
        "        for _hc in iter(lambda: _hf.read(4 * 1024 * 1024), b''):",
        "            _handoff_sha.update(_hc)",
        "    _handoff_data = {",
        "        'title': f'{app:016X}',",
        "        'package_version': str(pkg_ver),",
        "        'path': str(_handoff_image.resolve()),",
        "        'size': _handoff_image.stat().st_size,",
        "        'sha256': _handoff_sha.hexdigest(),",
        "    }",
        "    if _handoff_phase == 'stage':",
        "        _handoff_meta.write_text(_handoff_json.dumps(_handoff_data, indent=2) + '\\n', encoding='utf-8')",
        "        say('Separate RomFS extracted and verified; pausing before shader compilation for early artifact upload.')",
        "        raise SystemExit(0)",
        "    if not _handoff_meta.is_file() or _handoff_json.loads(_handoff_meta.read_text(encoding='utf-8')) != _handoff_data:",
        "        raise BuildError('Separate RomFS handoff: staged RomFS.img changed after upload; refusing to build mismatched IPA.')",
        "    say('Separate RomFS: selected image matches staged artifact (SHA-256 verified).')",
    ]
    indented = "".join(indent + line + "\n" for line in hook_lines)
    patched = text[: matches[0].end()] + indented + text[matches[0].end() :]
    compile(patched, str(script), "exec")
    script.write_text(patched, encoding="utf-8")
    return "build_ipa_from_nsp.py: installed guarded separate-RomFS handoff"


MARK_TEX_ARC = "tex_fast_rid hand-off through void* (ARC)"

LEGACY_TEX_CALL = "id<MTLTexture> texture = nil; (void)tex_fast_rid(tid, &texture);"
LEGACY_TEX_FIX = ("void *view = NULL; (void)tex_fast_rid(tid, &view);   /* " + MARK_TEX_ARC + " */\n"
                  "    id<MTLTexture> texture = (__bridge id<MTLTexture>)view;")
# The hand-off as the engine's own classic export (and the raw classic pin) write it: the void*
# view and the bridge cast, on one line or two. Both must follow the renderer's pointer type.
LEGACY_TEX_PAIR = ("void *view = NULL; (void)tex_fast_rid(tid, &view);\n"
                   "    id<MTLTexture> texture = (__bridge id<MTLTexture>)view;")
LEGACY_TEX_ONE_LINE = ("void *view = NULL; (void)tex_fast_rid(tid, &view); "
                       "id<MTLTexture> texture = (__bridge id<MTLTexture>)view;")

LEGACY_RENDERER = "dm/gfx/nvn/nvn_mtl_legacy.inc"
STRONG_TEX_FAST_RID = "tex_fast_rid(int tid, id<MTLTexture> __strong *out)"


def fix_legacy_zero_image_arc(engine_dir: Path) -> str:
    """Hand the classic tree's zero-image texture out the way its renderer expects.

    The compatibility tree's classic (iOS 16/17) export overlays its own
    dm/gfx/nvn/legacy/nvn_zero_image_runtime.h, and that copy passes the address of an Objective-C pointer where
    tex_fast_rid() takes a `void **`:

        id<MTLTexture> texture = nil; (void)tex_fast_rid(tid, &texture);

    ARC refuses the implicit conversion for an indirect pointer to an Objective-C pointer, so Xcode stops the build
    (error: implicit conversion of an indirect pointer to an Objective-C pointer to 'void **' is disallowed with ARC).
    The engine's own iOS 16/17 renderer hands the same texture out as `void *` and bridge-casts it, which is what this
    restores.

    When the classic renderer has been given the stronger hand-out (a texture that stays alive until Metal has been
    told about it), the runtime must use that hand-out too: the two must agree on the pointer's type.
    Tracks whose tree has no classic overlay are left alone.
    """
    path = engine_dir / "dm/gfx/nvn/nvn_zero_image_runtime.h"
    if not path.is_file():
        return "nvn_zero_image_runtime.h: no classic overlay in this tree, nothing to hand out"
    text = path.read_text(encoding="utf-8")
    renderer = engine_dir / LEGACY_RENDERER
    strong = False
    if renderer.is_file():
        strong = STRONG_TEX_FAST_RID in renderer.read_text(encoding="utf-8")
    if strong:
        if MARK_TEX_ARC in text:
            path.write_text(text.replace(LEGACY_TEX_FIX, LEGACY_TEX_CALL), encoding="utf-8")
            return "nvn_zero_image_runtime.h: texture handed out through a strong pointer, as the renderer does"
        if LEGACY_TEX_CALL in text:
            return "nvn_zero_image_runtime.h: texture hand-out already matches the renderer's strong pointer"
        for shape in (LEGACY_TEX_ONE_LINE, LEGACY_TEX_PAIR):
            if shape in text:
                path.write_text(text.replace(shape, LEGACY_TEX_CALL), encoding="utf-8")
                return "nvn_zero_image_runtime.h: texture handed out through a strong pointer, as the renderer does"
        return "nvn_zero_image_runtime.h: texture hand-off not written the expected way, left as it is"
    if MARK_TEX_ARC in text:
        return "nvn_zero_image_runtime.h: ARC-safe texture hand-off already present"
    if LEGACY_TEX_CALL not in text:
        return "nvn_zero_image_runtime.h: texture hand-off not written the ARC-unsafe way, left as it is"
    path.write_text(text.replace(LEGACY_TEX_CALL, LEGACY_TEX_FIX), encoding="utf-8")
    return "nvn_zero_image_runtime.h: texture handed out through void* for ARC"


NSO_MATCH_RELAXED_MARK = "except branches inside the matched function"

NSO_MATCH_STRICT = (
    "        if any(_pc_relative(w) for w, in struct.iter_unpack('<I', nb)): "
    "raise ValueError('replacement must not contain PC-relative instructions')\n"
)

NSO_MATCH_RELAXED = (
    "        for i, (w,) in enumerate(struct.iter_unpack('<I', nb)):\n"
    "            # The fingerprint keeps a function's internal branches exact, so a branch that stays inside it "
    "means the same on every build that matches. Anything else depends on an address\n"
    "            branch = _relative(w)\n"
    "            if _pc_relative(w) and not (branch and 0 <= delta + i * 4 + branch[1] < rule['size']):\n"
    "                raise ValueError('replacement must not contain PC-relative instructions, "
    "except branches inside the matched function')\n"
)


def relax_nso_match_branch_cuts(engine_dir: Path) -> str:
    """Let the matcher accept a replacement's branch that stays inside the matched function.

    The classic (iOS 16/17) export is a snapshot of the engine from before upstream relaxed this rule
    (upstream commit dd6ce5bac1fd), so its `dm/tools/nso_match.py` refuses any replacement that holds a
    PC-relative instruction, while the engine's later matcher accepts a branch that stays inside the matched
    function: the function's fingerprint keeps its internal branches exact, so such a branch means the same on
    every build that matches, and the rewriter writes the cut's bytes verbatim and checks the branches after.

    A title's profile that was written against the later rule is then refused by the classic tree - the cut is
    dropped and the bug it fixes stays in the game. This brings the classic tree's matcher up to the engine's
    own later rule; trees that already have it are left alone.
    """
    path = engine_dir / "dm/tools/nso_match.py"
    if not path.is_file():
        return "nso_match.py: no matcher in this tree, nothing to relax"
    text = path.read_text(encoding="utf-8")
    if NSO_MATCH_RELAXED_MARK in text:
        return "nso_match.py: already accepts a replacement's branch that stays inside the matched function"
    if NSO_MATCH_STRICT not in text:
        return "nso_match.py: no blanket refusal of PC-relative replacements found, left as it is"
    patched = text.replace(NSO_MATCH_STRICT, NSO_MATCH_RELAXED)
    compile(patched, str(path), "exec")
    path.write_text(patched, encoding="utf-8")
    return "nso_match.py: a replacement's branch that stays inside the matched function is accepted again"


NSO_MATCH_TRAP_CONST_OLD = (
    "class MatchError(ValueError):\n"
    "    pass\n"
)

NSO_MATCH_TRAP_CONST_NEW = (
    "class MatchError(ValueError):\n"
    "    pass\n"
    "\n"
    "\n"
    "TRAP_WORD, BRK = 0xe7ffdefe, 0xd4200000  "
    "# the word some compilers leave after a call that does not return, which Capstone cannot decode; brk #0\n"
)

NSO_MATCH_TRAP_BODY_OLD = (
    "        ins = list(self.md.disasm(code, start))\n"
    "        if len(ins) * 4 != len(code): raise MatchError(f'undecodable function at {start:#x}')\n"
    "        words = list(struct.unpack('<' + 'I' * len(ins), code))\n"
)

NSO_MATCH_TRAP_BODY_NEW = (
    "        words = list(struct.unpack('<' + 'I' * (len(code) // 4), code))\n"
    "        # Decoded as brk so that the rest of the function can be read; the digest below still covers the word itself\n"
    "        decode = struct.pack('<' + 'I' * len(words), *(BRK if w == TRAP_WORD else w for w in words))\n"
    "        ins = list(self.md.disasm(decode, start))\n"
    "        if len(ins) * 4 != len(code): raise MatchError(f'undecodable function at {start:#x}')\n"
)


def relax_nso_match_trap_word(engine_dir: Path) -> str:
    """Let the matcher read a function that holds the word Capstone cannot decode.

    Some compilers leave the word `0xe7ffdefe` after a call that does not return. Capstone cannot decode it, so a
    matcher that hands the function's bytes to the disassembler as they are gives up on the whole function and
    never reports a fingerprint for it - and a rule that names that function's fingerprint then never matches.
    The engine's later matcher decodes that word as `brk` instead (so the rest of the function is still read) and
    keeps the word itself in the digest, which is what makes a fingerprint from one tree the same as one from
    another.

    A profile's fingerprints are written against the tree that wrote them, so a tree that computes them differently
    cannot match a rule written elsewhere. This brings the classic tree's matcher to the engine's own way of
    reading a function, which is the same upstream commit that relaxed the rule about a replacement's branch.
    """
    path = engine_dir / "dm/tools/nso_match.py"
    if not path.is_file():
        return "nso_match.py: no matcher in this tree, nothing to change"
    text = path.read_text(encoding="utf-8")
    if "TRAP_WORD, BRK = " in text:
        return "nso_match.py: already reads a function that holds the word Capstone cannot decode"
    if NSO_MATCH_TRAP_CONST_OLD not in text or NSO_MATCH_TRAP_BODY_OLD not in text:
        return "nso_match.py: no word Capstone cannot decode found, left as it is"
    patched = text.replace(NSO_MATCH_TRAP_CONST_OLD, NSO_MATCH_TRAP_CONST_NEW, 1)
    patched = patched.replace(NSO_MATCH_TRAP_BODY_OLD, NSO_MATCH_TRAP_BODY_NEW, 1)
    compile(patched, str(path), "exec")
    path.write_text(patched, encoding="utf-8")
    return "nso_match.py: a function holding the word Capstone cannot decode is read again"


NSO_MATCH_TEST_STRICT = (
    "    def test_relocations_in_replacement_are_rejected(self):\n"
    "        for w in (B(0, 4), ADRP(0, 0, 0x1000), 0x58000020):\n"
)

NSO_MATCH_TEST_RELAXED = (
    "    def test_relocations_in_replacement_are_rejected(self):\n"
    "        for w in (B(0, 0x1000), ADRP(0, 0, 0x1000), 0x58000020):\n"
)

NSO_MATCH_TEST_NEW = """
    def test_replacement_branches_must_stay_inside_the_function(self):
        def cut(w): return (8, 'e00317aa', struct.pack('<I', w).hex(), 'heap')
        last = self.rule['size'] - 12  # the last instruction a branch at +8 may reach
        for target in (-8, last):  # the function's first instruction and its last
            rule = copy.deepcopy(self.rule); rule['cuts'][0] = cut(B(0, target)); validate(rule)
        for target in (-12, last + 4):  # before the function and just past it
            rule = copy.deepcopy(self.rule); rule['cuts'][0] = cut(B(0, target))
            with self.assertRaisesRegex(ValueError, 'PC-relative'): validate(rule)
        # The second word of a replacement counts from its own place
        rule = copy.deepcopy(self.rule); rule['cuts'][0] = (8, 'e00317aa' + '00000014', struct.pack('<II', NOP, B(0, last)).hex(), 'heap')
        with self.assertRaisesRegex(ValueError, 'PC-relative'): validate(rule)
"""


def relax_nso_match_tests(engine_dir: Path) -> str:
    """Give the tree's own matcher test the rule the tree now uses.

    The test that came with the snapshot expects every PC-relative instruction in a replacement to be refused, so
    it would fail on the tree once the matcher accepts a branch that stays inside the matched function. Its
    rejection case now reaches outside the function (as upstream's own test does), and a test for the rule that
    replaced it is added: a branch that stays inside is accepted, one that reaches before or past the function is
    refused, and the second word of a replacement counts from its own place.
    """
    path = engine_dir / "dm/tools/tests/test_nso_match.py"
    if not path.is_file():
        return "test_nso_match.py: no matcher test in this tree, nothing to change"
    text = path.read_text(encoding="utf-8")
    if "test_replacement_branches_must_stay_inside_the_function" in text:
        return "test_nso_match.py: already tests the branch rule the tree uses"
    if NSO_MATCH_TEST_STRICT not in text:
        return "test_nso_match.py: no test of the blanket refusal found, left as it is"
    patched = text.replace(NSO_MATCH_TEST_STRICT, NSO_MATCH_TEST_RELAXED)
    anchor = "            with self.assertRaisesRegex(ValueError, 'PC-relative'): validate(rule)\n"
    if anchor not in patched:
        return "test_nso_match.py: the refusal test's shape is not the one expected, left as it is"
    patched = patched.replace(anchor, anchor + NSO_MATCH_TEST_NEW, 1)
    compile(patched, str(path), "exec")
    path.write_text(patched, encoding="utf-8")
    return "test_nso_match.py: the test now matches the rule the tree uses"


DERIVE_PROFILE_ANCHOR = re.compile(r"(?m)^([ ]+)disp = derive_profile\((.*)\)\n")


def carry_profile_patches_into_derived(engine_dir: Path) -> str:
    """Give the derived profile the source profile's patches.py, so the rewriter finds the title's rules.

    A profile that lives outside the engine's own `dm/games` - one this repository ported in - has its rules
    read from the first profile folder the rewriter finds for that title, and the folders on `DM_GAMES_DIR` are
    searched in order. When the build derives a profile (the ported one ships no generated shader tables, so the
    build makes them from the game's own files), the derived folder is put first, and it holds no `patches.py`:
    the rewriter therefore finds no rule for the title, and the profile's function-matched cuts are never applied.
    A profile registered in the engine's own `dm/games` keeps its rules, because that folder is searched first.

    Copying the source profile's `patches.py` into the derived folder gives the title's rules to whichever
    folder the rewriter reads, and leaves a registered profile's behaviour unchanged (its own folder is still
    the one read, and the copy holds the same rules).
    """
    script = engine_dir / "scripts/build_ipa_from_nsp.py"
    if not script.is_file():
        raise RuntimeError(f"Missing build script: {script}")

    text = script.read_text(encoding="utf-8")
    if "NX_PROFILE_PATCHES" in text:
        return "build_ipa_from_nsp.py: the derived profile already carries the source profile's patches.py"

    matches = list(DERIVE_PROFILE_ANCHOR.finditer(text))
    if len(matches) != 1:
        raise RuntimeError(
            "build_ipa_from_nsp.py: expected exactly one `disp = derive_profile(...)` anchor, "
            f"found {len(matches)}"
        )

    indent = matches[0].group(1)
    hook_lines = [
        "# NX_PROFILE_PATCHES: the derived profile leaves the source profile's patches.py out (DERIVED_SKIP), and",
        "# the rewriter takes a title's rules from the first profile folder it finds for that title. For a profile",
        "# that lives outside the engine's own dm/games - one this repository ported in - that folder is the derived",
        "# one, so the source profile's rules are never seen and its function-matched cuts are never applied.",
        "_nx_src_patches = Path(g.dir) / 'patches.py'",
        "_nx_dst_patches = Path(pdir) / g.id / 'patches.py'",
        "if _nx_src_patches.is_file():",
        "    _nx_dst_patches.parent.mkdir(parents=True, exist_ok=True)",
        "    shutil.copyfile(_nx_src_patches, _nx_dst_patches)",
        "    say(f\"the derived profile carries the source profile's patches.py ({_nx_dst_patches})\")",
    ]
    indented = "".join(indent + line + "\n" for line in hook_lines)
    patched = text[: matches[0].end()] + indented + text[matches[0].end() :]
    compile(patched, str(script), "exec")
    script.write_text(patched, encoding="utf-8")
    return "build_ipa_from_nsp.py: the derived profile carries the source profile's patches.py"


def audit_host_sources(engine_dir: Path) -> None:
    """Verify no literal Han characters remain in host UI sources or settings.tsv."""
    sources_dir = engine_dir / "dm/ios/Sources"
    checked: list[Path] = []
    if sources_dir.is_dir():
        for p in sorted(sources_dir.rglob("*")):
            if p.is_file() and p.suffix in {".swift", ".m", ".mm", ".h", ".inc"}:
                checked.append(p)
    settings_tsv = engine_dir / "dm/games/settings.tsv"
    if settings_tsv.is_file():
        checked.append(settings_tsv)

    for p in checked:
        text = p.read_text(encoding="utf-8", errors="replace")
        m = HAN_RE.search(text)
        if m:
            line_no = text[: m.start()].count("\n") + 1
            raise RuntimeError(f"Host UI English audit failed: literal Han character in {p}:{line_no}")


def apply_all(engine_dir: Path, install_romfs_hook: bool = True) -> list[str]:
    notes: list[str] = []
    notes.append(patch_hle_fs_efault(engine_dir))
    notes.extend(apply_classic_renderer_fixes(engine_dir))
    notes.append(fix_legacy_zero_image_arc(engine_dir))
    notes.append(relax_nso_match_branch_cuts(engine_dir))
    notes.append(relax_nso_match_trap_word(engine_dir))
    notes.append(relax_nso_match_tests(engine_dir))
    notes.extend(localize_ios_sources(engine_dir))
    notes.extend(tune_stick_curve(engine_dir))
    if install_romfs_hook:
        notes.append(install_separate_romfs_handoff(engine_dir))
    notes.append(carry_profile_patches_into_derived(engine_dir))
    audit_host_sources(engine_dir)
    return notes


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--engine-dir",
        type=Path,
        default=Path.cwd(),
        help="Root of the target engine source tree",
    )
    parser.add_argument(
        "--no-romfs-hook",
        action="store_true",
        help="Skip installing the two-phase separate-RomFS handoff hook",
    )
    args = parser.parse_args(argv)
    try:
        notes = apply_all(args.engine_dir.resolve(), install_romfs_hook=not args.no_romfs_hook)
        for note in notes:
            print(f"  - {note}")
        print(f"Pocket Builder upgrades applied and audited cleanly on {args.engine_dir.resolve()}.")
    except Exception as exc:
        print(f"::error::{exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
