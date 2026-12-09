#!/usr/bin/env python3
"""Download, extract, validate, and normalize game packages & prod.keys for CI builds.

Supports:
- Google Drive file/folder links, raw Drive IDs, and direct HTTP/HTTPS URLs
- RAR, ZIP, and 7z archives (extracted via `unar`, deleting archives immediately to save disk space)
- `.nsp`, `.xci`, `.nsz`, `.xcz`, and Switch 2 `.nup` packages
- Automatic `.nsz`/`.xcz` decompression via `nsz`
- Ticketless NCA header Title ID tagging (`[0100...]`) when `header_key` is present in `prod.keys`
- Base Title ID detection, profile selection, and clean output IPA filename derivation
"""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import hashlib
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import time
import sys
from urllib.parse import parse_qs, urlparse

PACKAGE_EXTENSIONS = {".nsp", ".xci", ".nsz", ".xcz", ".nup"}
ARCHIVE_SIGNATURES = (
    b"Rar!\x1a\x07\x00",
    b"Rar!\x1a\x07\x01\x00",
    b"PK\x03\x04",
    b"7z\xbc\xaf\x27\x1c",
)


def mask_value(val: str) -> None:
    val = val.strip()
    if len(val) < 6:
        return
    escaped = val.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
    print(f"::add-mask::{escaped}", flush=True)


def subprocess_error_line(res: subprocess.CompletedProcess, secret: str = "") -> str:
    """One line from a failed download command, with the URL taken back out."""
    text = f"{res.stderr or ''}\n{res.stdout or ''}".strip()
    cleaned: list[str] = []
    for raw in text.splitlines():
        line = raw.strip()
        if secret:
            line = line.replace(secret, "<url>")
        if line in ("", "<url>"):
            continue
        cleaned.append(line)
    if not cleaned:
        return f"exit code {res.returncode}"
    return f"exit code {res.returncode}: {cleaned[-1]}"


ARCHIVE_ORG_DETAILS = re.compile(r"(?i)^https?://(?:www\.)?archive\.org/details/([^/?#]+)")


def archive_org_details_id(url: str) -> str | None:
    """The item id when the URL is an archive.org item page rather than one of its files."""
    match = ARCHIVE_ORG_DETAILS.match(url.strip())
    return match.group(1) if match else None


def html_page_note(path: Path) -> str:
    """Say so when a downloaded 'file' is really a web page."""
    try:
        with path.open("rb") as handle:
            head = handle.read(512)
    except OSError:
        return ""
    text = head.lstrip().lower()
    if text.startswith(b"<!doctype html") or text.startswith(b"<html") or b"<html" in text[:64]:
        first = head.lstrip().splitlines()[0][:80].decode("utf-8", "replace").strip()
        note = f" - it is a web page starting with `{first}`"
        if b"account/login" in head.lower() or b"login.php" in head.lower():
            note += " (an archive.org login page: that item is access-restricted - its files are not public)"
        return note
    return ""


def parse_download_tokens(raw: str) -> list[tuple[str, str, str]]:
    """Return list of (kind, target, raw_token) where kind in {'file', 'folder', 'direct'}."""
    tokens = [t.strip() for t in re.split(r"[\s,;]+", raw.strip()) if t.strip()]
    results: list[tuple[str, str, str]] = []
    for token in tokens:
        parsed = urlparse(token)
        query = parse_qs(parsed.query)
        file_id = None
        kind = "file"
        if "google.com" in parsed.netloc.lower():
            folder_match = re.search(r"/folders/([^/?#]+)", parsed.path)
            file_match = re.search(r"/(?:file/d|d)/([^/?#]+)", parsed.path)
            if folder_match:
                file_id = folder_match.group(1)
                kind = "folder"
            elif file_match:
                file_id = file_match.group(1)
            elif query.get("id"):
                file_id = query["id"][0]
        if not file_id and re.fullmatch(r"[-A-Za-z0-9_]{20,}", token):
            file_id = token
        if file_id:
            results.append((kind, file_id, token))
        elif parsed.scheme.lower() in ("http", "https"):
            results.append(("direct", token, token))
    if not results:
        raise RuntimeError("Could not extract a Google Drive ID or direct HTTP/HTTPS URL.")
    return results


def _clear_output(output: Path) -> None:
    """Remove what an earlier link left behind, so the next one is judged on its own."""
    if output.is_dir():
        for path in output.iterdir():
            if path.is_dir():
                shutil.rmtree(path, ignore_errors=True)
            else:
                path.unlink(missing_ok=True)
    elif output.exists():
        output.unlink()


def _fetch_item(kind: str, target_id: str, output: Path, env: dict, label: str) -> str | None:
    """Fetch one link into output. Returns None when the file arrived, or why it did not."""
    if kind == "folder":
        output.mkdir(parents=True, exist_ok=True)
        res = subprocess.run(
            ["gdown", "--folder", target_id, "-O", str(output)],
            env=env,
            capture_output=True,
            text=True,
        )
        if res.returncode != 0 or not any(output.iterdir()):
            return (f"Google Drive folder download failed ({subprocess_error_line(res, target_id)}). "
                    "Check sharing permissions.")
        return None
    if output.name == "prod.keys":
        if kind == "direct":
            res = subprocess.run(
                ["curl", "-fsSL", "--retry", "5", "--retry-all-errors", "--retry-delay", "5", "-o", str(output), target_id],
                capture_output=True,
                text=True,
            )
        else:
            res = subprocess.run(
                ["gdown", target_id, "-O", str(output)],
                env=env,
                capture_output=True,
                text=True,
            )
        if res.returncode != 0 or not output.is_file() or output.stat().st_size == 0:
            return "Keys download failed or prod.keys is empty. Check the Keys_URL secret."
        return None
    if kind == "direct":
        output.mkdir(parents=True, exist_ok=True)
        res = subprocess.run(
            ["curl", "-fsSL", "--retry", "5", "--retry-all-errors", "--retry-delay", "5", "-O", "-J", target_id],
            cwd=output,
            capture_output=True,
            text=True,
        )
        if res.returncode != 0 or not any(output.iterdir()):
            return (f"Direct download failed ({subprocess_error_line(res, target_id)}). "
                    "Check the URL and access permissions: a signed or time-limited link "
                    "(a `ts=` / `expires=` / `token=` query, a one-time link, or a link tied to a browser session) "
                    "expires long before the job runs - host the file somewhere durable instead.")
        return None
    output.mkdir(parents=True, exist_ok=True)
    res = gdown_with_retries(["gdown", target_id, "-O", str(output) + "/"], env, output, label)
    if res is None or res.returncode != 0 or not any(output.iterdir()):
        return (f"Google Drive download failed after {DRIVE_TRIES} attempts "
                f"({subprocess_error_line(res, target_id) if res is not None else 'no result'}). "
                "Check link sharing permissions and the drive quota: a per-file quota block follows the file, "
                "so uploading it again as a new Drive file gets a link that downloads.")
    return None


def download_target(url: str, output: Path, work_dir: Path, label: str) -> None:
    """Fetch the label's file from the first link that works.

    A label's URL may name several links (separated by spaces or commas). Hosts fail for their own reasons -
    a Drive file's per-file quota block, a host's bandwidth cap, a link that expired - so each link is tried in
    turn and the first one that delivers the file ends the search. What an earlier link left behind is removed
    first, so a link that half-downloaded cannot make the next one look like it succeeded.
    """
    mask_value(url)
    items = parse_download_tokens(url)
    for kind, target_id, raw_tok in items:
        mask_value(target_id)
        mask_value(raw_tok)

    gdown_home = work_dir / f"gdown_home_{label}"
    gdown_home.mkdir(parents=True, exist_ok=True)
    gdown_home.chmod(0o700)
    env = dict(os.environ, HOME=str(gdown_home))

    failures: list[str] = []
    for idx, (kind, target_id, _) in enumerate(items, 1):
        item_id = archive_org_details_id(target_id)
        if item_id:
            failures.append(
                f"link #{idx}: that is the archive.org item page, not a file. Use the file's own link "
                f"`https://archive.org/download/{item_id}/<file name>` - copy it from the item's "
                "**Download Options** list (right-click -> Copy Link), not from the address bar."
            )
            continue
        print(f"Downloading {label} item #{idx} ({kind})...", flush=True)
        _clear_output(output)
        why = _fetch_item(kind, target_id, output, env, label)
        if why is None:
            report_downloaded(output, label)
            print(f"Finished downloading {label}.", flush=True)
            return
        failures.append(f"link #{idx}: {why}")
        print(f"{label}: link #{idx} did not work ({why}); trying the next one", flush=True)
    raise RuntimeError(f"None of the {len(items)} link(s) for {label} worked. " + " ".join(failures))


DRIVE_TRIES = 3
DRIVE_WAITS = (60, 180)   # seconds between attempts: Drive's per-file quota refusals often clear in minutes


def gdown_with_retries(args: list[str], env: dict, output: Path, label: str) -> subprocess.CompletedProcess | None:
    """Run gdown, waiting out the transient refusals a busy or throttled Drive file answers with.

    A public file that many runners have just pulled answers the download page with a quota notice, and gdown reports
    it as `but Gdown can't. Please check connections and permissions.`; the same file usually downloads again a few
    minutes later. Returns the last attempt's result (None if every attempt raised), and never retries a run that
    produced a file, so a slow but working download is left alone.
    """
    res = None
    for attempt in range(DRIVE_TRIES):
        try:
            res = subprocess.run(args, env=env, capture_output=True, text=True)
        except OSError as exc:
            return subprocess.CompletedProcess(args, 1, "", str(exc))
        if res.returncode == 0 and any(output.iterdir()):
            return res
        if attempt + 1 < DRIVE_TRIES:
            wait = DRIVE_WAITS[min(attempt, len(DRIVE_WAITS) - 1)]
            print(f"{label}: Drive refused the download (attempt {attempt + 1} of {DRIVE_TRIES}), trying again in {wait}s", flush=True)
            time.sleep(wait)
    return res


def report_downloaded(output: Path, label: str) -> None:
    """Say what actually arrived - the file names are what tell a split archive from a package."""
    if output.is_dir():
        arrived = sorted((p for p in output.rglob("*") if p.is_file()), key=lambda p: -p.stat().st_size)
        if not arrived:
            print(f"{label}: the download produced no files", flush=True)
            return
        for path in arrived[:8]:
            print(f"{label}: downloaded {path.relative_to(output)} ({human_size(path.stat().st_size)})", flush=True)
        if len(arrived) > 8:
            print(f"{label}: ... and {len(arrived) - 8} more file(s)", flush=True)
    elif output.is_file():
        print(f"{label}: downloaded {output.name} ({human_size(output.stat().st_size)})", flush=True)


def mask_keys_file(keys_path: Path) -> None:
    if not keys_path.is_file():
        return
    keys_path.chmod(0o600)
    if keys_path.stat().st_size > 2_000_000:
        raise RuntimeError("Downloaded prod.keys exceeds 2 MB; check Keys_URL.")
    for line in keys_path.read_text(encoding="utf-8", errors="replace").splitlines():
        if "=" in line:
            val = line.split("=", 1)[1].strip()
            mask_value(val)
            for tok in re.findall(r"(?i)\b[0-9a-f]{16,}\b", val):
                mask_value(tok)


def pfs0_entries(path: Path) -> list[str]:
    try:
        with path.open("rb") as f:
            header = f.read(16)
            if len(header) != 16 or header[:4] != b"PFS0":
                return []
            count, string_size = struct.unpack_from("<II", header, 4)
            if count > 100_000 or string_size > 100_000_000:
                return []
            entries = f.read(count * 0x18)
            strings = f.read(string_size)
            if len(entries) != count * 0x18:
                return []
            names: list[str] = []
            for i in range(count):
                offset = struct.unpack_from("<I", entries, i * 0x18 + 0x10)[0]
                if offset >= len(strings):
                    continue
                end = strings.find(b"\0", offset)
                if end < 0:
                    continue
                names.append(strings[offset:end].decode(errors="replace"))
            return names
    except (OSError, struct.error):
        return []


def detect_package_extension(path: Path) -> str | None:
    with path.open("rb") as f:
        header = f.read(0x104)
    if header[:4] == b"NUP\x01":
        return ".nup"
    if header[:4] == b"PFS0":
        names = [n.lower() for n in pfs0_entries(path)]
        return ".nsz" if any(n.endswith(".ncz") for n in names) else ".nsp"
    if len(header) >= 0x104 and header[0x100:0x104] == b"HEAD":
        return ".xcz" if path.suffix.lower() == ".xcz" else ".xci"
    return None


def validate_package(path: Path) -> None:
    with path.open("rb") as f:
        header = f.read(0x104)
    suffix = path.suffix.lower()
    if suffix == ".nup" and header[:4] != b"NUP\x01":
        raise RuntimeError(f"Invalid {suffix} signature: {path.name}")
    if suffix in (".nsp", ".nsz") and header[:4] != b"PFS0":
        raise RuntimeError(f"Invalid {suffix} signature: {path.name}")
    if suffix in (".xci", ".xcz") and (len(header) < 0x104 or header[0x100:0x104] != b"HEAD"):
        raise RuntimeError(f"Invalid {suffix} signature: {path.name}")


def stream_sha256(path: Path) -> bytes:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(4 * 1024 * 1024), b""):
            h.update(chunk)
    return h.digest()


def add_package(source: Path, game_dir: Path, label: str) -> None:
    validate_package(source)
    incoming_hash: bytes | None = None
    for candidate in (game_dir / source.name, game_dir / f"{label}_{source.name}"):
        if not candidate.exists() and not candidate.is_symlink():
            shutil.move(str(source), str(candidate))
            print(f"Added {label}: {candidate.name} ({candidate.stat().st_size:,} bytes)")
            return
        if not candidate.is_file() or candidate.is_symlink():
            raise RuntimeError("Package filename conflict with non-regular destination.")
        if candidate.stat().st_size == source.stat().st_size:
            if incoming_hash is None:
                incoming_hash = stream_sha256(source)
            if stream_sha256(candidate) == incoming_hash:
                print(f"Skipping duplicate package ({label}): {candidate.name}")
                source.unlink(missing_ok=True)
                return
    raise RuntimeError(f"Package filename conflict for {source.name}; rename incoming package and retry.")


SPLIT_PART_RE = re.compile(r"(?i)(\.z\d{2}|\.r\d{2}|\.part\d+\.(rar|zip|7z)|\.\d{3}|\.part\d+)$")
DUMP_DIR_NAMES = {"base", "exefs", "romfs", "dlc", "updates", "control", "secure", "registered"}


def human_size(n: int) -> str:
    size = float(n)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.0f} B" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} GB"


def archive_manifest(extract_dir: Path) -> dict:
    """What an extracted download actually held, so a failure can say so instead of 'nothing found'."""
    files: list[tuple[str, int]] = []
    nested: list[Path] = []
    split: list[str] = []
    dump: set[str] = set()
    for path in sorted(extract_dir.rglob("*")):
        if path.is_dir():
            if path.name.lower() in DUMP_DIR_NAMES:
                dump.add(path.name)
            continue
        if path.name.startswith("._") or "__MACOSX" in path.parts:
            continue
        try:
            size = path.stat().st_size
            with path.open("rb") as handle:
                signature = handle.read(8)
        except OSError:
            continue
        files.append((str(path.relative_to(extract_dir)), size))
        is_split_part = bool(SPLIT_PART_RE.search(path.name))
        if any(signature.startswith(m) for m in ARCHIVE_SIGNATURES) and not is_split_part:
            nested.append(path)
        if is_split_part:
            split.append(path.name)
    files.sort(key=lambda item: -item[1])
    return {"files": files, "nested": nested, "split": split, "dump": sorted(dump)}


def describe_empty_archive(manifest: dict, label: str, unar_error: str = "") -> str:
    parts = [f"No .nsp/.xci/.nsz/.xcz/.nup package inside the {label} archive."]
    if unar_error:
        parts.append(f"`unar` reported: `{unar_error}`.")
    files = manifest["files"]
    if files:
        biggest = ", ".join(f"`{name}` ({human_size(size)})" for name, size in files[:8])
        parts.append(f"It held {len(files)} file(s); largest: {biggest}.")
    else:
        parts.append(
            "It held no files at all - the download was an error page, a quota message or an empty folder, "
            "not the package."
        )
    if manifest["split"]:
        parts.append(
            "It looks like a multi-part archive ("
            + ", ".join(f"`{name}`" for name in manifest["split"][:4])
            + "); put every part in `game_url`, comma-separated, so they are extracted together."
        )
    if any(name.lower().endswith((".html", ".htm")) for name, _ in files):
        parts.append(
            "One of them is an HTML page, so the link returned a web page (expired, quota, or sign-in required) "
            "instead of the file."
        )
    if manifest["dump"]:
        parts.append(
            "It looks like an extracted dump ("
            + ", ".join(f"`{name}/`" for name in manifest["dump"])
            + "); this workflow takes .nsp/.xci/.nsz/.xcz/.nup packages, not dump folders - use the package the dump came from."
        )
    if manifest["nested"]:
        parts.append(
            "Nested archives it also tried: " + ", ".join(f"`{p.name}`" for p in manifest["nested"][:4]) + "."
        )
    return " ".join(parts)


def collect_packages(extract_dir: Path, game_dir: Path, label: str) -> bool:
    found = False
    for p in sorted(extract_dir.rglob("*")):
        if not p.is_file() or p.name.startswith("._") or "__MACOSX" in p.parts:
            continue
        if p.suffix.lower() in PACKAGE_EXTENSIONS:
            add_package(p, game_dir, label)
            found = True
        else:
            ext = detect_package_extension(p)
            if ext:
                renamed = p.with_name(f"{p.name}{ext}")
                p.rename(renamed)
                add_package(renamed, game_dir, label)
                found = True
    return found


def unar_extract(archive_path: Path, dest: Path) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["unar", "-o", str(dest), str(archive_path)],
        capture_output=True,
        text=True,
        stdin=subprocess.DEVNULL,
        timeout=7200,
    )


def extract_archive(archive_path: Path, work_dir: Path, game_dir: Path, label: str) -> None:
    extract_dir = work_dir / f"extracted-{label}-{archive_path.stem}"
    extract_dir.mkdir(parents=True, exist_ok=True)
    print(f"{label}: archive detected ({archive_path.name}); extracting with unar...")
    result = unar_extract(archive_path, extract_dir)
    unar_error = ""
    if result.returncode != 0:
        unar_error = ((result.stderr or result.stdout or "").strip().splitlines() or ["no output"])[-1]
        print(f"{label}: unar exited {result.returncode}: {unar_error}", flush=True)
    else:
        archive_path.unlink(missing_ok=True)

    # A package is often one archive deeper (site zips that contain the rar, and so on).
    found = collect_packages(extract_dir, game_dir, label)
    manifest = archive_manifest(extract_dir)
    if not found and manifest["nested"]:
        for nested in sorted(manifest["nested"], key=lambda p: -p.stat().st_size)[:4]:
            print(f"{label}: no package yet; extracting the nested archive {nested.name}", flush=True)
            inner = unar_extract(nested, nested.parent)
            if inner.returncode != 0:
                unar_error = ((inner.stderr or inner.stdout or "").strip().splitlines() or [unar_error])[-1]
                print(f"{label}: nested unar exited {inner.returncode}: {unar_error}", flush=True)
                continue
            nested.unlink(missing_ok=True)
            if collect_packages(extract_dir, game_dir, label):
                found = True
                break
        manifest = archive_manifest(extract_dir)

    shutil.rmtree(extract_dir, ignore_errors=True)
    if not found:
        raise RuntimeError(describe_empty_archive(manifest, label, unar_error))


def ingest_download(work_dir: Path, game_dir: Path, label: str) -> None:
    source = work_dir / f"{label}.download"
    if not source.exists():
        return
    if source.is_dir():
        found_any = False
        for item in sorted(source.rglob("*")):
            if not item.is_file() or item.name.startswith("._") or "__MACOSX" in item.parts:
                continue
            with item.open("rb") as f:
                sig = f.read(8)
            if any(sig.startswith(m) for m in ARCHIVE_SIGNATURES):
                extract_archive(item, work_dir, game_dir, label)
                found_any = True
            elif item.suffix.lower() in PACKAGE_EXTENSIONS:
                add_package(item, game_dir, label)
                found_any = True
            else:
                ext = detect_package_extension(item)
                if ext:
                    renamed = item.with_name(f"{item.name}{ext}")
                    item.rename(renamed)
                    add_package(renamed, game_dir, label)
                    found_any = True
        shutil.rmtree(source, ignore_errors=True)
        if not found_any:
            raise RuntimeError(f"No supported game packages found in {label} download.")
        return

    with source.open("rb") as f:
        sig = f.read(8)
    if any(sig.startswith(m) for m in ARCHIVE_SIGNATURES):
        extract_archive(source, work_dir, game_dir, label)
    else:
        ext = detect_package_extension(source)
        if not ext:
            raise RuntimeError(
                f"{label} is not a recognized archive or NSP/XCI/NSZ/XCZ/NUP package"
                f"{html_page_note(source)} ({source.name}, {human_size(source.stat().st_size)}). "
                "Use a link that downloads the file itself: an archive.org `/details/` page, a Google Drive "
                "quota page and a site's landing page all return HTML."
            )
        renamed = source.with_name(f"{label}{ext}")
        source.rename(renamed)
        add_package(renamed, game_dir, label)


def decompress_nsz_packages(work_dir: Path, game_dir: Path, keys_path: Path) -> None:
    compressed = sorted(p for p in game_dir.iterdir() if p.is_file() and p.suffix.lower() in (".nsz", ".xcz"))
    if not compressed:
        return
    if not keys_path.is_file() or keys_path.stat().st_size == 0:
        raise RuntimeError("prod.keys is required to decompress NSZ/XCZ packages. Set Keys_URL.")
    nsz_tmp = work_dir / "nsz_tmp"
    nsz_tmp.mkdir(parents=True, exist_ok=True)
    keys_link = nsz_tmp / "keys.txt"
    if not keys_link.exists():
        keys_link.symlink_to(keys_path.resolve())
    for pkg in compressed:
        print(f"Decompressing {pkg.name}...")
        subprocess.run(
            [
                sys.executable,
                "-c",
                "import sys; sys.argv[0]='nsz'; from nsz import main; main()",
                "-D",
                "-o",
                str(game_dir),
                str(pkg.resolve()),
            ],
            cwd=nsz_tmp,
            check=True,
        )
        pkg.unlink()


def probe_nca_title_id(pkg_path: Path, header_key_hex: str | None) -> int | None:
    if not header_key_hex:
        return None
    try:
        from nsz.nut import aes128

        xts_key = bytes.fromhex(header_key_hex)
        with pkg_path.open("rb") as f:
            h = f.read(16)
            if len(h) != 16 or h[:4] != b"PFS0":
                return None
            count, str_size = struct.unpack_from("<II", h, 4)
            entries = f.read(count * 0x18)
            strings = f.read(str_size)
            data_base = 16 + count * 0x18 + str_size
            meta_tids: list[int] = []
            other_tids: list[int] = []
            for i in range(count):
                d_off, d_sz, s_off = struct.unpack_from("<QQI", entries, i * 0x18)
                end = strings.find(b"\0", s_off)
                name = strings[s_off:end].decode(errors="replace") if end >= 0 else ""
                if not name.lower().endswith(".nca") or d_sz < 0x400:
                    continue
                f.seek(data_base + d_off + 0x200)
                sec1 = f.read(0x200)
                if len(sec1) != 0x200:
                    continue
                dec = aes128.AESXTS(xts_key, sector=1).decrypt(sec1)
                if dec[:4] in (b"NCA3", b"NCA2"):
                    ctype = dec[0x05]
                    tid = struct.unpack_from("<Q", dec, 0x10)[0]
                    if ctype == 1:
                        meta_tids.append(tid)
                    else:
                        other_tids.append(tid)
            if meta_tids:
                return min(meta_tids)
            if other_tids:
                return min(other_tids)
    except Exception as exc:
        print(f"Warning: NCA header Title ID probe skipped for {pkg_path.name}: {exc}")
    return None


def read_keyset(keys_path: Path) -> dict[str, str]:
    """The key set as {name: hex value}, from the `name = hex` file the community distributes as prod.keys."""
    keys: dict[str, str] = {}
    if not keys_path.is_file():
        return keys
    for line in keys_path.read_text(errors="replace").splitlines():
        line = line.split("#", 1)[0]
        if "=" not in line:
            continue
        name, _, value = line.partition("=")
        name, value = name.strip().lower(), value.strip()
        if re.fullmatch(r"[0-9A-Fa-f]{16}|[0-9A-Fa-f]{32}|[0-9A-Fa-f]{64}", value):
            keys[name] = value
    return keys


def nca_headers_decrypt(pkg_path: Path, header_key_hex: str) -> tuple[int, int]:
    """(NCA entries the package holds, how many of their headers decrypt to an NCA3/NCA2 magic with the key).
    A header that does not decrypt means the key is not the one the package was encrypted with, or that the
    file is not what its name says: the engine's reader (LibHac) then stops with ResultFsOutOfRange."""
    total = decrypted = 0
    try:
        from nsz.nut import aes128

        xts_key = bytes.fromhex(header_key_hex)
        with pkg_path.open("rb") as f:
            header = f.read(16)
            if len(header) != 16 or header[:4] != b"PFS0":
                return (0, 0)
            count, string_size = struct.unpack_from("<II", header, 4)
            if count > 100_000 or string_size > 100_000_000:
                return (0, 0)
            entries = f.read(count * 0x18)
            strings = f.read(string_size)
            if len(entries) != count * 0x18:
                return (0, 0)
            data_base = 16 + count * 0x18 + string_size
            for i in range(count):
                data_offset, data_size, name_offset = struct.unpack_from("<QQI", entries, i * 0x18)
                end = strings.find(b"\0", name_offset)
                name = strings[name_offset:end].decode(errors="replace") if end >= 0 else ""
                if not name.lower().endswith(".nca") or data_size < 0x400:
                    continue
                total += 1
                f.seek(data_base + data_offset + 0x200)
                header_sector = f.read(0x200)
                if len(header_sector) != 0x200:
                    continue
                if aes128.AESXTS(xts_key, sector=1).decrypt(header_sector)[:4] in (b"NCA3", b"NCA2"):
                    decrypted += 1
    except Exception as exc:  # an unreadable package is reported as such, not raised from here
        print(f"Warning: NCA header check skipped for {pkg_path.name}: {exc}")
        return (0, 0)
    return (total, decrypted)


def verify_packages_readable(game_dir: Path, keys_path: Path) -> None:
    """Report whether the packages on disk can be read with the keys the build will get.

    The engine's reader stops with LibHac's ResultFsOutOfRange (2002-3005) in NcaHeader.DecryptHeader when an
    NCA header does not decrypt - the keys do not match the package, or the file is not the NSP its name says -
    and it does so inside a .NET tool whose stack trace names neither the package nor the reason. Checking the
    headers here, where the package names and the key set are known, turns that into a sentence."""
    keys = read_keyset(keys_path)
    header_key = keys.get("header_key", "")
    generations = sorted(
        m.group(1) for name in keys if (m := re.fullmatch(r"master_key_([0-9A-Fa-f]{2})", name))
    )
    print(
        f"Keyset: {len(keys)} entries in {keys_path.name}"
        + (f", master keys 00-{generations[-1]}" if generations else ", no master keys")
        + (", header_key present" if header_key else ", NO header_key")
    )
    if not header_key:
        print(
            "::warning title=prod.keys has no header_key::Without header_key no package's NCA header can be "
            "decrypted, so the engine cannot read the game. Check the Keys_URL secret."
        )
        return

    unreadable: list[Path] = []
    checked = 0
    for pkg in sorted(game_dir.iterdir()):
        if not pkg.is_file() or pkg.suffix.lower() not in (".nsp", ".xci"):
            continue
        total, decrypted = nca_headers_decrypt(pkg, header_key)
        if not total:
            continue
        checked += 1
        if decrypted == total:
            print(f"Package NCA headers: {pkg.name}: {decrypted}/{total} decrypt")
        else:
            unreadable.append(pkg)
            print(f"Package NCA headers: {pkg.name}: only {decrypted}/{total} decrypt")
            print(
                f"::warning title=Package not readable with these keys::{pkg.name}: only {decrypted} of {total} NCA "
                "headers decrypt with header_key from prod.keys. The engine will stop with LibHac "
                "ResultFsOutOfRange (2002-3005) if it has to read this package: the keys are not the ones it was "
                "encrypted with, or the file is not the package its name says (re-download it)."
            )
    if checked and len(unreadable) == checked:
        raise RuntimeError(
            "not one package's NCA headers decrypt with header_key from prod.keys ("
            + ", ".join(p.name for p in unreadable)
            + "): the key set and the packages do not belong together. Check the Keys_URL secret against a "
            "package that is known to read, and re-download the packages."
        )


def tag_ticketless_packages(game_dir: Path, keys_path: Path) -> None:
    header_key_hex: str | None = None
    if keys_path.is_file():
        for line in keys_path.read_text(errors="replace").splitlines():
            m = re.match(r"^\s*header_key\s*=\s*([0-9A-Fa-f]{64})\s*$", line)
            if m:
                header_key_hex = m.group(1)
                break
    for pkg in sorted(game_dir.iterdir()):
        if not pkg.is_file() or pkg.suffix.lower() not in (".nsp", ".xci"):
            continue
        has_tik = any(re.fullmatch(r"[0-9A-Fa-f]{32}\.tik", n) for n in pfs0_entries(pkg))
        has_tag = bool(re.search(r"\[[0-9A-Fa-f]{16}\]", pkg.name))
        if not has_tik and not has_tag:
            tid = probe_nca_title_id(pkg, header_key_hex)
            if tid is not None:
                renamed = pkg.with_name(f"{pkg.stem} [{tid:016X}]{pkg.suffix}")
                pkg.rename(renamed)
                print(f"Tagged ticketless package with NCA Title ID: {renamed.name}")


def detect_base_title_id(game_dir: Path, engine_dir: Path, keys_path: Path) -> str:
    candidates: set[str] = set()
    for path in sorted(game_dir.iterdir()):
        if not path.is_file() or path.suffix.lower() not in PACKAGE_EXTENSIONS:
            continue
        if path.suffix.lower() == ".nup":
            try:
                sys.path.insert(0, str(engine_dir / "scripts"))
                import pack_nup  # type: ignore

                with pack_nup.Nup(path) as n:
                    app, _, _, _ = pack_nup.scan(n)
                    if app and (app & 0xFFF) == 0:
                        candidates.add(f"{app:016X}")
            except Exception as exc:
                print(f"Warning: pack_nup scan failed for {path.name}: {exc}", file=sys.stderr)
        for name in pfs0_entries(path):
            m = re.fullmatch(r"([0-9A-Fa-f]{16})[0-9A-Fa-f]{16}\.tik", name)
            if m:
                tid = int(m.group(1), 16)
                if (tid & 0xFFF) == 0:
                    candidates.add(f"{tid:016X}")
        m = re.search(r"\[([0-9A-Fa-f]{16})\]", path.name)
        if m:
            tid = int(m.group(1), 16)
            if (tid & 0xFFF) == 0:
                candidates.add(f"{tid:016X}")

    if not candidates:
        try:
            sys.path.insert(0, str(engine_dir / "scripts"))
            import build_ipa_from_nsp as b  # type: ignore

            keys = b.load_keys(keys_path) if keys_path.is_file() else {}
            for path in sorted(game_dir.iterdir()):
                if path.is_file() and path.suffix.lower() in {".nsp", ".xci"}:
                    tid_str = b.probe_nca_title_id(path, keys)
                    if tid_str:
                        val = int(tid_str, 16)
                        if (val & 0xFFF) == 0:
                            candidates.add(f"{val:016X}")
        except Exception:
            pass

    if len(candidates) != 1:
        raise RuntimeError(
            f"Could not uniquely identify the base game's 16-hex Title ID (candidates: {sorted(candidates)}). "
            "Ensure exactly one base NSP/XCI/NUP is provided."
        )
    return next(iter(candidates))


def clean_ipa_name(raw: str, tid: str) -> str:
    raw = re.sub(r"\[[^\]]*\]", "", raw)
    raw = re.sub(r"\([^\)]*\)", "", raw)
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "", raw.title().replace(" ", "")).strip("._-")
    if not cleaned:
        return f"NxNative-{tid}.ipa"
    if not cleaned.lower().endswith(".ipa"):
        cleaned += ".ipa"
    return cleaned


def derive_ipa_filename(game_dir: Path, engine_dir: Path, tid: str) -> str:
    tsv = engine_dir / "dm/games" / tid / "game.tsv"
    if tsv.is_file():
        for line in tsv.read_text(encoding="utf-8", errors="replace").splitlines():
            if line.startswith("ipa\t"):
                val = line.split("\t", 1)[1].strip()
                if val:
                    stem = val[:-4] if val.lower().endswith(".ipa") else val
                    return clean_ipa_name(stem, tid)
            if line.startswith("name\t"):
                val = line.split("\t", 1)[1].strip()
                if val:
                    return clean_ipa_name(val, tid)
    for p in sorted(game_dir.iterdir()):
        if p.is_file() and p.suffix.lower() in {".nsp", ".xci", ".nup"}:
            if tid.lower() in p.name.lower() or p.suffix.lower() == ".nup":
                return clean_ipa_name(p.stem, tid)
    return f"NxNative-{tid}.ipa"


def cmd_download_and_prepare(args: argparse.Namespace) -> None:
    work_dir = args.work_dir.resolve()
    game_dir = args.game_dir.resolve()
    engine_dir = args.engine_dir.resolve()
    work_dir.mkdir(parents=True, exist_ok=True)
    game_dir.mkdir(parents=True, exist_ok=True)

    in_game = os.environ.get("INPUT_GAME_URL", "").strip()
    in_upd = os.environ.get("INPUT_UPDATE_URL", "").strip()
    in_dlc = os.environ.get("INPUT_DLC_URL", "").strip()
    sec_game = os.environ.get("SECRET_GAME_URL", "").strip()
    sec_upd = os.environ.get("SECRET_UPDATE_URL", "").strip()
    sec_dlc = os.environ.get("SECRET_DLC_URL", "").strip()
    keys_url = os.environ.get("KEYS_URL", "").strip()

    if in_game:
        print("Using game URLs from workflow dispatch inputs.")
        game_url = in_game
        update_url = in_upd
        dlc_url = in_dlc
    else:
        print("Using game URLs from repository secrets.")
        game_url = sec_game
        update_url = in_upd or sec_upd
        dlc_url = in_dlc or sec_dlc

    if not game_url:
        raise RuntimeError("No base game URL provided. Supply `game_url` in Run workflow or set the `Game_URL` secret.")

    tasks: list[tuple[str, Path, str]] = [(game_url, work_dir / "game.download", "game")]
    if keys_url:
        tasks.append((keys_url, work_dir / "prod.keys", "keys"))
    else:
        print("No Keys_URL configured (only Switch 2 .nup packages can build without prod.keys).")
    if update_url:
        tasks.append((update_url, work_dir / "update.download", "update"))
    if dlc_url:
        tasks.append((dlc_url, work_dir / "dlc.download", "dlc"))

    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = {pool.submit(download_target, u, out, work_dir, lbl): lbl for u, out, lbl in tasks}
        for fut in as_completed(futures):
            fut.result()

    keys_path = work_dir / "prod.keys"
    mask_keys_file(keys_path)

    for label in ("game", "update", "dlc"):
        ingest_download(work_dir, game_dir, label)

    decompress_nsz_packages(work_dir, game_dir, keys_path)
    verify_packages_readable(game_dir, keys_path)
    tag_ticketless_packages(game_dir, keys_path)

    packages = sorted(p for p in game_dir.iterdir() if p.is_file() and p.suffix.lower() in PACKAGE_EXTENSIONS)
    if not packages:
        raise RuntimeError("No supported game packages were prepared.")
    if any(p.suffix.lower() != ".nup" for p in packages) and (not keys_path.is_file() or keys_path.stat().st_size == 0):
        raise RuntimeError("prod.keys is required for NSP/XCI/NSZ/XCZ packages. Configure the Keys_URL secret.")

    tid = detect_base_title_id(game_dir, engine_dir, keys_path)
    override = os.environ.get("PROFILE_OVERRIDE", "").strip().upper()
    if override:
        profile_id = override
        if profile_id != "DEFAULT" and not (engine_dir / "dm/games" / profile_id).is_dir():
            raise RuntimeError(f"Profile override {profile_id!r} does not exist under dm/games/.")
    elif (engine_dir / "dm/games" / tid).is_dir():
        profile_id = tid
    else:
        profile_id = "DEFAULT"
        # No profile in this engine: the build surveys the packages and packs from a provisional profile, whose
        # values are guessed from the game's files. That is a supported path, but a less certain build, and it is
        # worth saying before an hour of shader work rather than after it.
        print(
            f"::warning title=No game profile in this engine for {tid}::"
            f"dm/games/{tid} does not exist in the engine tree this workflow builds, so unless another track's engine "
            "carries a profile for this title - the step after this one brings it in when it does, and then its keys, "
            "settings and notes are the ones used - the build surveys the packages and packs from a provisional "
            "profile: its values are guessed from the game's files, the game may not boot, and the generated code "
            "can fail to compile."
        )

    ipa_filename = derive_ipa_filename(game_dir, engine_dir, tid)
    print(f"Detected Title ID: {tid} | Profile: {profile_id} | Output IPA: {ipa_filename}")

    github_env = os.environ.get("GITHUB_ENV")
    if github_env:
        with open(github_env, "a", encoding="utf-8") as f:
            f.write(f"DETECTED_TITLE_ID={tid}\n")
            f.write(f"DM_GAME={profile_id}\n")
            f.write(f"IPA_FILENAME={ipa_filename}\n")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work-dir", type=Path, required=True)
    parser.add_argument("--game-dir", type=Path, required=True)
    parser.add_argument("--engine-dir", type=Path, default=Path.cwd())
    args = parser.parse_args(argv)
    try:
        cmd_download_and_prepare(args)
    except Exception as exc:
        print(f"::error::{exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
