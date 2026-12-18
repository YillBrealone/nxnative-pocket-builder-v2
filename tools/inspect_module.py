#!/usr/bin/env python3
"""Dump one code module's header facts and what the rewriter does to them.

A game's loader reads three things out of a module's first words: the entry
branch at +0, the MOD0 offset at +4 and, at that offset, the MOD0 header with
the dynamic table. A rewrite that touches any of them leaves a module that
passes every build check and still dies at boot (Lucky Tower Ultimate's sdk,
2026-12-13). This tool records those bytes before and after dm/tools/patch_nso.py
runs on the same file, so the step that clobbers them can be named.

It writes a text report to stdout: per word of the head, its hex, its
disassembly and whether the rewriter's site scan would flag it (the x18 and
system register masks of patch_nso.py's kinds loop); the MOD0 and dynamic table
walk; a "MOD0" byte scan of the whole image; then the same after the rewrite
plus the changed words near the head (<name>.changed.tsv).

Usage: inspect_module.py --engine-dir <repo> --name sdk --in <nso> [--rewrite]
       [--profile <dir>] [--out report.txt]
"""

from __future__ import annotations

import argparse
import os
import re
import struct
import subprocess
import sys
import tempfile

MASKS = [  # patch_nso.py's kinds loop, in its order
    ('svc',      lambda w: w & 0xFFE0001F == 0xD4000001),
    ('tpidr_r',  lambda w: w & 0xFFFFFFE0 == 0xD53BD040),
    ('tpidr_w',  lambda w: w & 0xFFFFFFE0 == 0xD51BD040),
    ('tpidrro_r', lambda w: w & 0xFFFFFFE0 == 0xD53BD060),
    ('cntpct',   lambda w: w & 0xFFFFFFE0 == 0xD53BE020),
    ('cntvct',   lambda w: w & 0xFFFFFFE0 == 0xD53BE040),
    ('ctr',      lambda w: w & 0xFFFFFFE0 == 0xD53B0020),
    ('sp_align', lambda w: w & 0xFFE0FFFF == 0xCB2063FF),
]
R18 = re.compile(r'\b[xw]18\b')


def disasm(md, word: int, addr: int) -> str:
    for i in md.disasm_lite(struct.pack('<I', word), addr):
        return f'{i[2]} {i[3]}'
    return '(undecodable)'


def flags(md, word: int, addr: int) -> str:
    hits = [n for n, f in MASKS if f(word)]
    ins = next(md.disasm_lite(struct.pack('<I', word), addr), None)
    if ins and R18.search(ins[3]):
        hits.append('x18')
    return ','.join(hits) if hits else '-'


def walk(img: bytes, md, label: str, out) -> None:
    n = len(img)
    out(f'== {label}: image {n:#x} bytes')
    m0 = struct.unpack_from('<I', img, 4)[0] if n >= 8 else -1
    out(f'+4 names MOD0 at {m0:#x}' + ('' if 0 <= m0 and m0 + 28 <= n else ' (OUT OF RANGE)'))
    magic_ok = 0 <= m0 and m0 + 4 <= n and img[m0:m0 + 4] == b'MOD0'
    out(f'MOD0 magic at that offset: {"ok" if magic_ok else "NOT MOD0"}')
    if magic_ok and m0 + 28 <= n:
        dyn, b0, b1, eh, ehs, ehe = struct.unpack_from('<6i', img, m0 + 4)
        out(f'MOD0 fields: dyn {dyn:#x} bss {b0:#x}..{b1:#x} eh {eh:#x} hdr {ehs:#x}..{ehe:#x}')
        p, count = m0 + dyn, 0
        while 0 <= p <= n - 16 and count < 24:
            tag, val = struct.unpack_from('<QQ', img, p)
            out(f'  dyn[{count}] @{p:#x} tag {tag:#x} val {val:#x}')
            if tag == 0:
                break
            p, count = p + 16, count + 1
    out(f'"MOD0" byte occurrences in image: {img.count(b"MOD0")}')
    out('head words (offset hex value disasm flags):')
    for o in range(0, min(n, 0x80), 4):
        w = struct.unpack_from('<I', img, o)[0]
        out(f'  +{o:03x} {w:08x} {disasm(md, w, o):40s} {flags(md, w, o)}')


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--engine-dir', required=True)
    ap.add_argument('--name', required=True, help='module name (sdk, subsdk0, main, ...)')
    ap.add_argument('--in', dest='src', required=True)
    ap.add_argument('--rewrite', action='store_true', help='run patch_nso.py on the file and report its output')
    ap.add_argument('--profile', default='', help='DM_GAME value for the rewrite (a game profile folder)')
    ap.add_argument('--out', default='')
    args = ap.parse_args()

    repo = os.path.abspath(args.engine_dir)
    sys.path.insert(0, os.path.join(repo, 'dm', 'tools'))
    from capstone import Cs, CS_ARCH_ARM64, CS_MODE_ARM
    import nso

    lines: list[str] = []
    def out(s: str = '') -> None:
        lines.append(s)

    md = Cs(CS_ARCH_ARM64, CS_MODE_ARM)
    nc_src = open(os.path.join(repo, 'dm', 'tools', 'nso_code.py'), encoding='utf-8').read()
    out(f'-- engine nso_code.py has header guard: {"road map (parse_dynamic)" in nc_src}')


    def find_b_runs(buf: bytes, label: str) -> None:
        """Offsets where eight consecutive words are B's whose immediates step by 7
        (the shape the shipped Lucky Tower Ultimate sdk head had: a run of stub
        branches). Finding it in the rewriter's output means the head on the device
        is a misplaced copy of this region."""
        hits = []
        for o in range(0, len(buf) - 32, 4):
            w = [struct.unpack_from('<I', buf, o + 4 * i)[0] for i in range(8)]
            if all((x >> 26) == 5 for x in w) and all(w[i + 1] - w[i] == 7 for i in range(7)):
                hits.append(o)
        out(f'-- {label}: stride-7 B runs at: ' + (', '.join(f'{o:#x}' for o in hits[:12]) if hits else 'none'))
        for o in hits[:4]:
            out(f'   window at {o:#x}: ' + ' '.join(f'{struct.unpack_from("<I", buf, o + 4 * i)[0]:08x}' for i in range(8)))


    raw = open(args.src, 'rb').read()
    out(f'## module {args.name} ({args.src}, {len(raw)} bytes)')
    if raw[:4] == b'NSO0':
        mod = nso.load(raw, args.src)
        m0v = struct.unpack_from('<I', mod.image, 4)[0]
        out(f'-- text_end {mod.text_end:#x}; +4 names {m0v:#x} ({"inside text" if m0v < mod.text_end else "at or past text_end"})')
        walk(bytes(mod.image), md, f'{args.name} as loaded (before rewrite)', out)
        find_b_runs(bytes(mod.image), f'{args.name} as loaded')
        import nso_code
        blocks = nso_code.data_blocks(mod.image, mod.text_end, md)
        out(f'-- nso_code.data_blocks: ' + ', '.join(f'{s:#x}..{e:#x}' for s, e in blocks))
    else:
        walk(raw, md, f'{args.name} raw bytes', out)
        find_b_runs(raw, f'{args.name} raw')

    if args.rewrite:
        tmp = tempfile.mkdtemp(prefix=f'rewrite_{args.name}_')
        env = dict(os.environ)
        env['DM_GAME'] = args.profile
        env.setdefault('DM_REWRITE_J', '4')
        cmd = [sys.executable, os.path.join(repo, 'dm', 'tools', 'patch_nso.py'), args.src, tmp, args.name]
        out(f'-- running: DM_GAME={args.profile!r} {" ".join(cmd[1:])}')
        r = subprocess.run(cmd, env=env, capture_output=True, text=True, errors='replace')
        out(f'-- rewrite exit {r.returncode}; log tail:')
        for line in (r.stdout + r.stderr).splitlines()[-15:]:
            out(f'   {line}')
        patched = os.path.join(tmp, f'{args.name}.patched.bin')
        if r.returncode == 0 and os.path.exists(patched):
            pdata = open(patched, 'rb').read()
            # the output is the raw image with a key page and patch area appended; its head is the image head
            img = pdata
            walk(img, md, f'{args.name} after rewrite', out)
            find_b_runs(pdata, f'{args.name} after rewrite (whole file)')
            changed = os.path.join(tmp, f'{args.name}.changed.tsv')
            if os.path.exists(changed):
                rows = [l for l in open(changed, errors='replace').read().splitlines() if l.strip()]
                near = []
                for l in rows:
                    try:
                        off = int(l.split('\t')[0].split()[0], 0)
                    except (ValueError, IndexError):
                        continue
                    if off < 0x400:
                        near.append(l)
                out(f'-- changed.tsv: {len(rows)} rows; below 0x400: {len(near)}')
                for l in near[:40]:
                    out(f'   {l}')
        else:
            out(f'-- no {args.name}.patched.bin (exit {r.returncode})')

    text = '\n'.join(lines) + '\n'
    if args.out:
        open(args.out, 'w', encoding='utf-8').write(text)
    sys.stdout.write(text)
    return 0


if __name__ == '__main__':
    sys.exit(main())
