"""Archive integrity verification for BrassFork (Qt-free, stdlib only).

Combines fast per-file structural checks (existence, expected size, magic bytes,
and RAR4/RAR5 block-header CRC validation) with full stream CRC verification via
7-Zip (`7z t`) or UnRAR (`unrar t`) without extracting anything to disk.
"""

import os
import re
import struct
import subprocess
import sys
import threading
import time
import zipfile
import zlib

_CREATIONFLAGS = 0x08000000 if sys.platform == "win32" else 0
_PERCENT_RE = re.compile(rb"(\d{1,3})%")

RAR5_MAGIC = b"Rar!\x1a\x07\x01\x00"
RAR4_MAGIC = b"Rar!\x1a\x07\x00"
SEVENZ_MAGIC = b"7z\xbc\xaf\x27\x1c"
ZIP_MAGICS = (b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08")

ARCHIVE_EXTENSIONS = (".rar", ".zip", ".7z")
PART_RAR_RE = re.compile(r"^(.*)\.part(\d+)\.rar$", re.IGNORECASE)
SEQ_SPLIT_RE = re.compile(r"^(.*)\.(\d{3})$")


class VerificationCancelled(Exception):
    """Raised when the user cancels an in-progress verification."""


def is_archive_filename(filename: str) -> bool:
    low = (filename or "").lower()
    if low.endswith(ARCHIVE_EXTENSIONS):
        return True
    if SEQ_SPLIT_RE.match(low):
        return True
    return False


def _read_vint(buf: bytes, offset: int):
    """Read a RAR5 variable-length integer starting at offset.
    Returns (value, new_offset) or (None, offset) if truncated."""
    value = 0
    shift = 0
    n = len(buf)
    pos = offset
    while pos < n and shift <= 63:
        b = buf[pos]
        pos += 1
        value |= (b & 0x7F) << shift
        if not (b & 0x80):
            return value, pos
        shift += 7
    return None, offset


def _verify_rar5_structure(filepath: str, file_size: int):
    """Walk RAR5 blocks in a single volume and verify every block header CRC32
    and block boundary against EOF. Returns (ok: bool, reason: str)."""
    try:
        with open(filepath, "rb") as f:
            sig = f.read(8)
            if sig != RAR5_MAGIC:
                return False, "Invalid RAR5 header signature"

            pos = 8
            blocks = 0
            while pos < file_size:
                f.seek(pos)
                # Read CRC32 (4 bytes) + up to 10 bytes for header_size vint
                prefix = f.read(14)
                if len(prefix) < 5:
                    return False, f"Truncated RAR5 block header at byte {pos:,}"

                stored_crc = struct.unpack("<I", prefix[:4])[0]
                hdr_size, after_vint = _read_vint(prefix, 4)
                if hdr_size is None or hdr_size <= 0 or hdr_size > 16 * 1024 * 1024:
                    return False, f"Invalid RAR5 header size at byte {pos:,}"

                vint_len = after_vint - 4
                hdr_start = pos + 4 + vint_len
                if hdr_start + hdr_size > file_size:
                    return False, f"Truncated RAR5 block (ends past EOF at byte {pos:,})"

                f.seek(pos + 4)
                crc_region = f.read(vint_len + hdr_size)
                if len(crc_region) != vint_len + hdr_size:
                    return False, f"Unexpected EOF reading RAR5 header at byte {pos:,}"

                calc_crc = zlib.crc32(crc_region) & 0xFFFFFFFF
                if calc_crc != stored_crc:
                    return False, f"Corrupt RAR5 header CRC at byte {pos:,}"

                # Parse header fields to find optional extra_area and data_area sizes
                hbuf = crc_region[vint_len:]
                htype, hpos = _read_vint(hbuf, 0)
                if htype is None:
                    return False, f"Corrupt RAR5 header type at byte {pos:,}"
                hflags, hpos = _read_vint(hbuf, hpos)
                if hflags is None:
                    return False, f"Corrupt RAR5 header flags at byte {pos:,}"

                if hflags & 0x0001:  # extra area present
                    _, hpos = _read_vint(hbuf, hpos)
                data_size = 0
                if hflags & 0x0002:  # data area present
                    data_size, hpos = _read_vint(hbuf, hpos)
                    if data_size is None:
                        return False, f"Corrupt RAR5 data size at byte {pos:,}"

                next_pos = hdr_start + hdr_size + data_size
                if next_pos > file_size:
                    return False, f"Truncated RAR5 data block (needs {next_pos:,} bytes, file is {file_size:,})"

                pos = next_pos
                blocks += 1
                # Block type 5 = End of Archive
                if htype == 5:
                    break

            if blocks == 0:
                return False, "RAR5 file contains no archive blocks"
            return True, "RAR5 block headers valid"
    except OSError as exc:
        return False, f"Read error: {exc}"


def _verify_rar4_structure(filepath: str, file_size: int):
    """Walk RAR4 blocks in a single volume and verify block header CRC16
    and boundaries against EOF. Returns (ok: bool, reason: str)."""
    try:
        with open(filepath, "rb") as f:
            sig = f.read(7)
            if sig != RAR4_MAGIC:
                return False, "Invalid RAR4 header signature"

            pos = 7
            blocks = 0
            while pos < file_size:
                f.seek(pos)
                base = f.read(7)
                if len(base) < 7:
                    return False, f"Truncated RAR4 block header at byte {pos:,}"

                stored_crc, htype, hflags, hsize = struct.unpack("<HBHH", base)
                if hsize < 7 or pos + hsize > file_size:
                    return False, f"Invalid/truncated RAR4 header at byte {pos:,}"

                f.seek(pos + 2)
                hdr_body = f.read(hsize - 2)
                if len(hdr_body) != hsize - 2:
                    return False, f"Unexpected EOF in RAR4 header at byte {pos:,}"

                calc_crc = zlib.crc32(hdr_body) & 0xFFFF
                if calc_crc != stored_crc:
                    return False, f"Corrupt RAR4 header CRC at byte {pos:,}"

                add_size = 0
                # LONG_BLOCK flag (0x8000) or file header (0x74) carries a 4-byte ADD_SIZE
                if (hflags & 0x8000) or htype == 0x74:
                    if len(hdr_body) >= 9:
                        add_size = struct.unpack("<I", hdr_body[5:9])[0]
                        # RAR4 LARGE_FILE flag (0x0100 on file header) adds high 32-bit packed size
                        if htype == 0x74 and (hflags & 0x0100) and len(hdr_body) >= 34:
                            high_pack = struct.unpack("<I", hdr_body[30:34])[0]
                            add_size |= (high_pack << 32)

                next_pos = pos + hsize + add_size
                if next_pos > file_size:
                    return False, f"Truncated RAR4 data block (needs {next_pos:,} bytes, file is {file_size:,})"

                pos = next_pos
                blocks += 1
                if htype == 0x7B:  # ENDARC
                    break

            if blocks == 0:
                return False, "RAR4 file contains no archive blocks"
            return True, "RAR4 block headers valid"
    except OSError as exc:
        return False, f"Read error: {exc}"


def verify_single_file_structure(filepath: str, expected_size: int = 0) -> dict:
    """Fast per-file structural integrity check (no extraction, milliseconds).

    Catches:
      - Missing or 0-byte files
      - Truncated downloads (actual size != expected_size)
      - HTML error pages or garbage saved with an archive extension
      - Corrupt RAR4/RAR5 block header CRCs or truncated trailing blocks
      - Corrupt ZIP central directory / bad ZIP structure
    """
    filename = os.path.basename(filepath) if filepath else ""
    if not filepath or not os.path.isfile(filepath):
        return {
            "ok": False,
            "filepath": filepath,
            "filename": filename,
            "archive_type": "missing",
            "reason": "File not found on disk",
        }

    try:
        actual_size = os.path.getsize(filepath)
    except OSError as exc:
        return {
            "ok": False,
            "filepath": filepath,
            "filename": filename,
            "archive_type": "error",
            "reason": f"Cannot stat file: {exc}",
        }

    if actual_size <= 0:
        return {
            "ok": False,
            "filepath": filepath,
            "filename": filename,
            "archive_type": "empty",
            "reason": "File is empty (0 bytes)",
        }

    if expected_size and expected_size > 0 and actual_size != expected_size:
        return {
            "ok": False,
            "filepath": filepath,
            "filename": filename,
            "archive_type": "truncated",
            "reason": f"Size mismatch ({actual_size:,} bytes on disk vs expected {expected_size:,} bytes)",
        }

    low = filename.lower()
    try:
        with open(filepath, "rb") as f:
            head = f.read(16)
    except OSError as exc:
        return {
            "ok": False,
            "filepath": filepath,
            "filename": filename,
            "archive_type": "error",
            "reason": f"Cannot read file: {exc}",
        }

    # Catch HTML error pages masquerading as downloads
    head_l = head.lstrip().lower()
    if head_l.startswith((b"<!doctype", b"<html", b"<?xml")):
        return {
            "ok": False,
            "filepath": filepath,
            "filename": filename,
            "archive_type": "html",
            "reason": "Corrupt file (contains HTML error page instead of archive data)",
        }

    if low.endswith(".rar"):
        if head.startswith(RAR5_MAGIC):
            ok, reason = _verify_rar5_structure(filepath, actual_size)
            return {"ok": ok, "filepath": filepath, "filename": filename, "archive_type": "rar5", "reason": reason}
        if head.startswith(RAR4_MAGIC):
            ok, reason = _verify_rar4_structure(filepath, actual_size)
            return {"ok": ok, "filepath": filepath, "filename": filename, "archive_type": "rar4", "reason": reason}
        return {
            "ok": False,
            "filepath": filepath,
            "filename": filename,
            "archive_type": "rar",
            "reason": "Invalid RAR signature (corrupt header or wrong file type)",
        }

    if low.endswith(".zip"):
        if not any(head.startswith(m) for m in ZIP_MAGICS):
            return {
                "ok": False,
                "filepath": filepath,
                "filename": filename,
                "archive_type": "zip",
                "reason": "Invalid ZIP signature (corrupt header)",
            }
        try:
            with zipfile.ZipFile(filepath, "r") as zf:
                zf.infolist()
            return {"ok": True, "filepath": filepath, "filename": filename, "archive_type": "zip", "reason": "ZIP directory valid"}
        except (zipfile.BadZipFile, OSError) as exc:
            return {
                "ok": False,
                "filepath": filepath,
                "filename": filename,
                "archive_type": "zip",
                "reason": f"Corrupt ZIP structure: {exc}",
            }

    if low.endswith(".7z"):
        if not head.startswith(SEVENZ_MAGIC):
            return {
                "ok": False,
                "filepath": filepath,
                "filename": filename,
                "archive_type": "7z",
                "reason": "Invalid 7z signature (corrupt header)",
            }
        return {"ok": True, "filepath": filepath, "filename": filename, "archive_type": "7z", "reason": "7z header valid"}

    # Split volumes (.001, .002, ...) or generic non-archive files
    if low.endswith(".001"):
        if head.startswith(SEVENZ_MAGIC):
            return {"ok": True, "filepath": filepath, "filename": filename, "archive_type": "7z_split", "reason": "7z split volume header valid"}
        if any(head.startswith(m) for m in ZIP_MAGICS):
            return {"ok": True, "filepath": filepath, "filename": filename, "archive_type": "zip_split", "reason": "ZIP split volume header valid"}

    return {"ok": True, "filepath": filepath, "filename": filename, "archive_type": "generic", "reason": "File size and readability valid"}


def find_test_targets(filepaths: list) -> list:
    """Given a list of filepaths, pick the entry-point archives suitable for
    full CRC testing via `7z t` / `unrar t` (avoiding redundant tests on
    non-first parts like .part02.rar when .part01.rar is present)."""
    present = {os.path.normcase(os.path.abspath(p)): p for p in filepaths if p and os.path.isfile(p)}
    targets = []
    seen_sets = set()

    for p in sorted(present.values()):
        fname = os.path.basename(p)
        folder = os.path.dirname(p)

        m_rar = PART_RAR_RE.match(fname)
        if m_rar:
            prefix, part_num_str = m_rar.group(1), m_rar.group(2)
            set_key = (os.path.normcase(folder), prefix.lower(), "rar")
            if set_key in seen_sets:
                continue
            # Prefer part01/part1 in the same directory if it exists
            first_vol = None
            for cand_name in sorted(os.listdir(folder)):
                cm = PART_RAR_RE.match(cand_name)
                if cm and cm.group(1).lower() == prefix.lower() and int(cm.group(2)) == 1:
                    first_vol = os.path.join(folder, cand_name)
                    break
            if first_vol and os.path.isfile(first_vol):
                seen_sets.add(set_key)
                targets.append(first_vol)
            continue

        m_seq = SEQ_SPLIT_RE.match(fname)
        if m_seq:
            prefix = m_seq.group(1)
            set_key = (os.path.normcase(folder), prefix.lower(), "seq")
            if set_key in seen_sets:
                continue
            first_vol = os.path.join(folder, f"{prefix}.001")
            if os.path.isfile(first_vol):
                seen_sets.add(set_key)
                targets.append(first_vol)
            continue

        if fname.lower().endswith(ARCHIVE_EXTENSIONS):
            targets.append(p)

    return targets


def parse_corrupt_volume_names(output_text: str, candidate_filenames: list) -> list:
    """Inspect 7-Zip / UnRAR test output for any specific volume filenames
    mentioned alongside error lines."""
    if not output_text or not candidate_filenames:
        return []
    found = []
    low_out = output_text.lower()
    for name in candidate_filenames:
        if not name:
            continue
        if name.lower() in low_out:
            # Confirm the filename appears near an error keyword
            for line in output_text.splitlines():
                ll = line.lower()
                if name.lower() in ll and any(
                    kw in ll for kw in ("error", "corrupt", "crc", "unexpected", "cannot open", "failed", "missing")
                ):
                    if name not in found:
                        found.append(name)
                    break
    return found


def test_archive_with_tool(tool_cmd: str, tool_type: str, archive_path: str, on_progress=None, should_stop=None) -> dict:
    """Run full CRC integrity test (`7z t` or `unrar t`) without extracting."""
    if not tool_cmd or not os.path.exists(archive_path):
        return {
            "ok": False,
            "returncode": -1,
            "error": "No archive verification tool (7-Zip / UnRAR) available",
            "output_tail": "",
        }

    if tool_type == "7z":
        cmd = [tool_cmd, "t", "-y", "-bsp1", archive_path]
    elif tool_type in ("winrar", "unrar"):
        cmd = [tool_cmd, "t", "-y", archive_path]
    else:
        return {
            "ok": False,
            "returncode": -1,
            "error": f"Unsupported verification tool: {tool_type}",
            "output_tail": "",
        }

    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        stdin=subprocess.DEVNULL,
        creationflags=_CREATIONFLAGS,
    )
    stopped = threading.Event()
    if should_stop:
        def _watch():
            while proc.poll() is None:
                if should_stop():
                    stopped.set()
                    try:
                        proc.kill()
                    except Exception:
                        pass
                    return
                time.sleep(0.2)
        threading.Thread(target=_watch, daemon=True).start()

    chunks = []
    tail = b""
    while True:
        chunk = proc.stdout.read1(4096)
        if not chunk:
            break
        chunks.append(chunk)
        tail = (tail + chunk)[-8000:]
        if on_progress:
            found = _PERCENT_RE.findall(chunk)
            if found:
                on_progress(min(100, int(found[-1])))

    rc = proc.wait()
    if stopped.is_set():
        raise VerificationCancelled()

    full_out = b"".join(chunks).decode("utf-8", "replace")
    tail_text = tail.decode("utf-8", "replace")
    if rc == 0:
        return {"ok": True, "returncode": 0, "error": "", "output_tail": tail_text, "full_output": full_out}

    # Summarize the most relevant error line from 7z / unrar output
    err_line = "Archive CRC / integrity check failed"
    for line in full_out.splitlines():
        ls = line.strip()
        ll = ls.lower()
        if any(kw in ll for kw in ("data error", "crc failed", "unexpected end", "headers error", "cannot open", "error:")):
            err_line = ls
            break

    return {
        "ok": False,
        "returncode": rc,
        "error": err_line,
        "output_tail": tail_text,
        "full_output": full_out,
    }


def verify_file_batch(
    file_entries: list,
    tool_cmd: str = None,
    tool_type: str = None,
    on_progress=None,
    should_stop=None,
) -> dict:
    """Verify a batch of files:
      file_entries: list of dicts {"filepath": str, "expected_size": int}

    Phase 1: Fast per-file structural & header CRC validation on EVERY file.
    Phase 2: Full CRC stream test via `7z t` / `unrar t` on archive sets whose
             parts passed Phase 1 (or standalone archives).
    """
    passed = []
    corrupt = []
    corrupt_paths = set()

    total = max(1, len(file_entries))
    for idx, entry in enumerate(file_entries):
        if should_stop and should_stop():
            raise VerificationCancelled()
        fp = entry.get("filepath", "")
        exp = int(entry.get("expected_size") or 0)
        res = verify_single_file_structure(fp, expected_size=exp)
        if res["ok"]:
            passed.append(res)
        else:
            corrupt.append(res)
            corrupt_paths.add(os.path.normcase(os.path.abspath(fp)) if fp else "")
        if on_progress:
            # Phase 1 maps to 0..15%
            on_progress(int(((idx + 1) / total) * 15))

    # Phase 2: Full CRC test via 7z/unrar on clean archive targets
    clean_paths = [r["filepath"] for r in passed]
    targets = find_test_targets(clean_paths) if tool_cmd else []
    candidate_names = [os.path.basename(p) for p in clean_paths]

    # Skip multi-part full test if any sibling part in the same set already failed Phase 1
    filtered_targets = []
    for tpath in targets:
        tname = os.path.basename(tpath)
        m_rar = PART_RAR_RE.match(tname)
        if m_rar:
            prefix = m_rar.group(1).lower()
            folder_norm = os.path.normcase(os.path.dirname(tpath))
            has_bad_sibling = any(
                os.path.normcase(os.path.dirname(c["filepath"])) == folder_norm
                and os.path.basename(c["filepath"]).lower().startswith(prefix + ".part")
                for c in corrupt
            )
            if has_bad_sibling:
                continue
        filtered_targets.append(tpath)

    if filtered_targets and tool_cmd:
        n_targets = len(filtered_targets)
        for tidx, tpath in enumerate(filtered_targets):
            if should_stop and should_stop():
                raise VerificationCancelled()

            def _sub_progress(pct, i=tidx, n=n_targets):
                if on_progress:
                    overall = 15 + int(((i + pct / 100.0) / n) * 85)
                    on_progress(min(99, overall))

            tres = test_archive_with_tool(tool_cmd, tool_type, tpath, on_progress=_sub_progress, should_stop=should_stop)
            if not tres["ok"]:
                named_bad = parse_corrupt_volume_names(tres.get("full_output", ""), candidate_names)
                if named_bad:
                    bad_set = {n.lower() for n in named_bad}
                    still_passed = []
                    for r in passed:
                        if r["filename"].lower() in bad_set:
                            corrupt.append({
                                "ok": False,
                                "filepath": r["filepath"],
                                "filename": r["filename"],
                                "archive_type": r["archive_type"],
                                "reason": tres["error"],
                            })
                        else:
                            still_passed.append(r)
                    passed = still_passed
                else:
                    # Flag the entry-point archive itself so the user sees the exact CRC failure
                    t_norm = os.path.normcase(os.path.abspath(tpath))
                    still_passed = []
                    flagged = False
                    for r in passed:
                        if os.path.normcase(os.path.abspath(r["filepath"])) == t_norm:
                            corrupt.append({
                                "ok": False,
                                "filepath": r["filepath"],
                                "filename": r["filename"],
                                "archive_type": r["archive_type"],
                                "reason": tres["error"],
                            })
                            flagged = True
                        else:
                            still_passed.append(r)
                    passed = still_passed
                    if not flagged:
                        corrupt.append({
                            "ok": False,
                            "filepath": tpath,
                            "filename": os.path.basename(tpath),
                            "archive_type": "archive",
                            "reason": tres["error"],
                        })

    if on_progress:
        on_progress(100)

    return {
        "ok": len(corrupt) == 0,
        "passed": passed,
        "corrupt": corrupt,
        "tested_archives": len(filtered_targets),
    }


def _get_field(obj, key, default=None):
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def verify_torrent_payload(task_or_dict) -> dict:
    """Verify a completed/seeding BitTorrent download without redundant archive CRC passes.

    BitTorrent (libtorrent) cryptographically verifies SHA-1/SHA-256 piece hashes during
    download. This helper trusts piece verification once progress >= 100% and confirms
    the local file or multi-file directory payload is intact and non-empty on disk.
    """
    filepath = (_get_field(task_or_dict, "filepath", "") or "").strip()
    save_dir = (_get_field(task_or_dict, "save_dir", "") or "").strip()
    filename = (_get_field(task_or_dict, "filename", "") or "").strip()
    status_in = (_get_field(task_or_dict, "status", "") or "").strip()
    target = filepath or (os.path.join(save_dir, filename) if save_dir and filename else "")
    display_name = filename or (os.path.basename(target) if target else "Torrent")

    raw_progress = _get_field(task_or_dict, "progress", 100.0)
    try:
        progress = float(raw_progress) if raw_progress is not None else 100.0
    except (TypeError, ValueError):
        progress = 0.0

    try:
        expected_size = int(_get_field(task_or_dict, "total_bytes", 0) or 0)
    except (TypeError, ValueError):
        expected_size = 0

    if not target:
        reason = "Missing payload path on disk"
        return {
            "ok": False,
            "status": "corrupt",
            "method": "bittorrent_piece_hash",
            "filepath": "",
            "filename": display_name,
            "is_dir": False,
            "file_count": 0,
            "actual_size": 0,
            "expected_size": expected_size,
            "reason": reason,
            "tooltip": f"Integrity check failed: {reason}",
        }

    if progress < 100.0:
        reason = f"Torrent is incomplete ({progress:.1f}% < 100%)"
        return {
            "ok": False,
            "status": "incomplete",
            "method": "bittorrent_piece_hash",
            "filepath": target,
            "filename": display_name,
            "is_dir": False,
            "file_count": 0,
            "actual_size": 0,
            "expected_size": expected_size,
            "reason": reason,
            "tooltip": f"Verification skipped: {reason}",
        }

    try:
        if not os.path.exists(target):
            reason = f"Payload not found on disk: {target}"
            return {
                "ok": False,
                "status": "corrupt",
                "method": "bittorrent_piece_hash",
                "filepath": target,
                "filename": display_name,
                "is_dir": False,
                "file_count": 0,
                "actual_size": 0,
                "expected_size": expected_size,
                "reason": reason,
                "tooltip": f"Integrity check failed: {reason}",
            }

        if os.path.isfile(target):
            actual_size = os.path.getsize(target)
            if actual_size <= 0:
                reason = "File payload is empty (0 bytes)"
                return {
                    "ok": False,
                    "status": "corrupt",
                    "method": "bittorrent_piece_hash",
                    "filepath": target,
                    "filename": display_name,
                    "is_dir": False,
                    "file_count": 1,
                    "actual_size": 0,
                    "expected_size": expected_size,
                    "reason": reason,
                    "tooltip": f"Integrity check failed: {reason}",
                }
            if expected_size > 0 and actual_size != expected_size:
                reason = f"Size mismatch ({actual_size:,} bytes on disk vs expected {expected_size:,} bytes)"
                return {
                    "ok": False,
                    "status": "corrupt",
                    "method": "bittorrent_piece_hash",
                    "filepath": target,
                    "filename": display_name,
                    "is_dir": False,
                    "file_count": 1,
                    "actual_size": actual_size,
                    "expected_size": expected_size,
                    "reason": reason,
                    "tooltip": f"Integrity check failed: {reason}",
                }
            prefix = "Seeding — " if status_in == "Seeding" else ""
            tip = (
                f"{prefix}Integrity verified via BitTorrent piece hashes (SHA-1/SHA-256). "
                f"Local file confirmed on disk ({actual_size:,} bytes)."
            )
            return {
                "ok": True,
                "status": "ok",
                "method": "bittorrent_piece_hash",
                "filepath": target,
                "filename": display_name,
                "is_dir": False,
                "file_count": 1,
                "actual_size": actual_size,
                "expected_size": expected_size,
                "reason": "",
                "tooltip": tip,
            }

        if os.path.isdir(target):
            file_count = 0
            total_disk_bytes = 0
            for dirpath, _dirnames, filenames in os.walk(target, followlinks=False):
                for fname in filenames:
                    fpath = os.path.join(dirpath, fname)
                    if os.path.islink(fpath):
                        continue
                    try:
                        sz = os.path.getsize(fpath)
                    except OSError:
                        continue
                    file_count += 1
                    total_disk_bytes += sz

            if file_count == 0 or total_disk_bytes <= 0:
                reason = "Directory payload is empty (0 files or 0 bytes)"
                return {
                    "ok": False,
                    "status": "corrupt",
                    "method": "bittorrent_piece_hash",
                    "filepath": target,
                    "filename": display_name,
                    "is_dir": True,
                    "file_count": file_count,
                    "actual_size": total_disk_bytes,
                    "expected_size": expected_size,
                    "reason": reason,
                    "tooltip": f"Integrity check failed: {reason}",
                }

            prefix = "Seeding — " if status_in == "Seeding" else ""
            tip = (
                f"{prefix}Integrity verified via BitTorrent piece hashes (SHA-1/SHA-256). "
                f"Local folder confirmed on disk ({file_count} files, {total_disk_bytes:,} bytes)."
            )
            return {
                "ok": True,
                "status": "ok",
                "method": "bittorrent_piece_hash",
                "filepath": target,
                "filename": display_name,
                "is_dir": True,
                "file_count": file_count,
                "actual_size": total_disk_bytes,
                "expected_size": expected_size,
                "reason": "",
                "tooltip": tip,
            }

        reason = f"Payload path is neither a regular file nor a directory: {target}"
        return {
            "ok": False,
            "status": "corrupt",
            "method": "bittorrent_piece_hash",
            "filepath": target,
            "filename": display_name,
            "is_dir": False,
            "file_count": 0,
            "actual_size": 0,
            "expected_size": expected_size,
            "reason": reason,
            "tooltip": f"Integrity check failed: {reason}",
        }
    except OSError as exc:
        reason = f"Cannot access payload on disk: {exc}"
        return {
            "ok": False,
            "status": "corrupt",
            "method": "bittorrent_piece_hash",
            "filepath": target,
            "filename": display_name,
            "is_dir": False,
            "file_count": 0,
            "actual_size": 0,
            "expected_size": expected_size,
            "reason": reason,
            "tooltip": f"Integrity check failed: {reason}",
        }


def verify_torrent_batch(entries, on_progress=None, should_stop=None) -> dict:
    """Verify a batch of torrent tasks/dicts via BitTorrent piece-hash trust + disk check."""
    items = list(entries or [])
    total = len(items)
    passed = []
    corrupt = []
    incomplete = []

    for idx, entry in enumerate(items):
        if should_stop and should_stop():
            raise VerificationCancelled()
        res = verify_torrent_payload(entry)
        if res["ok"]:
            passed.append(res)
        elif res["status"] == "incomplete":
            incomplete.append(res)
        else:
            corrupt.append(res)
        if on_progress and total > 0:
            on_progress(int(((idx + 1) / total) * 100))

    return {
        "passed": passed,
        "corrupt": corrupt,
        "incomplete": incomplete,
        "total": total,
    }
