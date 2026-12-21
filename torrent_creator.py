"""Pure-Python BEP-3 / BEP-12 / BEP-19 .torrent file creator for BrassFork.

Creates standard BitTorrent v1 .torrent files from a single file, a folder,
or an arbitrary list of files and folders using only the Python standard
library so torrent creation works even when libtorrent is not yet installed.
"""

from __future__ import annotations

import hashlib
import os
import time
import urllib.parse
from typing import Callable, Dict, List, Optional, Sequence, Tuple, Union


PIECE_SIZE_OPTIONS: Tuple[Tuple[str, int], ...] = (
    ("Auto", 0),
    ("32 KiB", 32 * 1024),
    ("64 KiB", 64 * 1024),
    ("128 KiB", 128 * 1024),
    ("256 KiB", 256 * 1024),
    ("512 KiB", 512 * 1024),
    ("1 MiB", 1024 * 1024),
    ("2 MiB", 2 * 1024 * 1024),
    ("4 MiB", 4 * 1024 * 1024),
    ("8 MiB", 8 * 1024 * 1024),
    ("16 MiB", 16 * 1024 * 1024),
)


class TorrentCreationCancelled(Exception):
    """Raised when the user cancels piece hashing before completion."""


def bencode(value) -> bytes:
    """Encode a Python value into BEP-3 bencoded bytes."""
    if isinstance(value, bool):
        return f"i{1 if value else 0}e".encode("ascii")
    if isinstance(value, int):
        return f"i{value}e".encode("ascii")
    if isinstance(value, bytes):
        return f"{len(value)}:".encode("ascii") + value
    if isinstance(value, str):
        raw = value.encode("utf-8")
        return f"{len(raw)}:".encode("ascii") + raw
    if isinstance(value, (list, tuple)):
        return b"l" + b"".join(bencode(item) for item in value) + b"e"
    if isinstance(value, dict):
        items = []
        for k, v in value.items():
            kb = k if isinstance(k, bytes) else str(k).encode("utf-8")
            items.append((kb, v))
        # BEP-3 requires dictionary keys to be sorted as raw byte strings.
        items.sort(key=lambda pair: pair[0])
        out = bytearray(b"d")
        for kb, v in items:
            out.extend(bencode(kb))
            out.extend(bencode(v))
        out.append(ord("e"))
        return bytes(out)
    raise TypeError(f"Unsupported type for bencode: {type(value).__name__}")


def suggest_piece_length(total_bytes: int) -> int:
    """Pick a standard power-of-2 piece size that keeps piece count reasonable."""
    size = max(0, int(total_bytes))
    if size <= 16 * 1024 * 1024:
        return 32 * 1024
    if size <= 64 * 1024 * 1024:
        return 64 * 1024
    if size <= 128 * 1024 * 1024:
        return 128 * 1024
    if size <= 256 * 1024 * 1024:
        return 256 * 1024
    if size <= 512 * 1024 * 1024:
        return 512 * 1024
    if size <= 1024 * 1024 * 1024:
        return 1024 * 1024
    if size <= 4 * 1024 * 1024 * 1024:
        return 2 * 1024 * 1024
    if size <= 8 * 1024 * 1024 * 1024:
        return 4 * 1024 * 1024
    if size <= 16 * 1024 * 1024 * 1024:
        return 8 * 1024 * 1024
    return 16 * 1024 * 1024


def parse_tracker_tiers(raw_text: str) -> List[List[str]]:
    """Parse multiline tracker input into BEP-12 tiers (blank line starts a new tier)."""
    tiers: List[List[str]] = []
    current_tier: List[str] = []
    seen = set()
    valid_schemes = ("http://", "https://", "udp://", "ws://", "wss://")

    for raw_line in (raw_text or "").splitlines():
        line = raw_line.strip()
        if not line:
            if current_tier:
                tiers.append(current_tier)
                current_tier = []
            continue
        if not line.lower().startswith(valid_schemes):
            continue
        if line in seen:
            continue
        seen.add(line)
        current_tier.append(line)

    if current_tier:
        tiers.append(current_tier)
    return tiers


def parse_web_seeds(raw_text: str) -> List[str]:
    """Parse multiline HTTP/HTTPS web seed URLs (BEP-19 url-list)."""
    seeds: List[str] = []
    seen = set()
    for raw_line in (raw_text or "").splitlines():
        line = raw_line.strip()
        if not line or line in seen:
            continue
        if line.lower().startswith(("http://", "https://")):
            seen.add(line)
            seeds.append(line)
    return seeds


def normalize_source_paths(source_paths: Union[str, Sequence[str]]) -> List[str]:
    """Normalize a single path or sequence of paths into a deduplicated list."""
    if isinstance(source_paths, str):
        raw_list = [source_paths]
    else:
        raw_list = list(source_paths or [])
    cleaned: List[str] = []
    seen = set()
    for p in raw_list:
        if not isinstance(p, str):
            continue
        s = p.strip().strip('"').strip("'")
        if not s:
            continue
        norm = os.path.abspath(s).rstrip(os.sep)
        key = os.path.normcase(norm)
        if key not in seen:
            seen.add(key)
            cleaned.append(norm)
    return cleaned


def _common_parent_dir(abs_paths: List[str]) -> str:
    """Return the common parent directory for abs_paths, or the first item's parent."""
    parents = [os.path.dirname(p) for p in abs_paths if os.path.dirname(p)]
    if not parents:
        return ""
    try:
        common = os.path.commonpath(parents)
        if os.path.isdir(common):
            return common
    except ValueError:
        pass
    return parents[0]


def default_torrent_name_and_output(
    source_paths: Union[str, Sequence[str]],
) -> Tuple[str, str]:
    """Suggest (torrent_name, output_torrent_path) for one or more source paths."""
    paths = normalize_source_paths(source_paths)
    if not paths:
        return "", ""
    if len(paths) == 1:
        p = paths[0]
        name = os.path.basename(p)
        parent = os.path.dirname(p)
        return name, (os.path.join(parent, f"{name}.torrent") if name else "")

    common_dir = _common_parent_dir(paths)
    folder_name = os.path.basename(common_dir.rstrip(os.sep)) if common_dir else ""
    name = folder_name or os.path.splitext(os.path.basename(paths[0]))[0] or "BrassFork_Torrent"
    out = os.path.join(common_dir, f"{name}.torrent") if common_dir else f"{name}.torrent"
    return name, out


def default_output_torrent_path(source_paths: Union[str, Sequence[str]]) -> str:
    """Suggest a default .torrent output path for one or more source files/folders."""
    _, out = default_torrent_name_and_output(source_paths)
    return out


def _dedupe_rel_parts(rel_parts: List[str], used_rel_paths: set) -> List[str]:
    """Ensure every file entry inside a multi-file torrent has a unique relative path."""
    key = tuple(p.lower() for p in rel_parts)
    if key not in used_rel_paths:
        used_rel_paths.add(key)
        return rel_parts
    stem, ext = os.path.splitext(rel_parts[-1])
    counter = 2
    while True:
        candidate = rel_parts[:-1] + [f"{stem} ({counter}){ext}"]
        ckey = tuple(p.lower() for p in candidate)
        if ckey not in used_rel_paths:
            used_rel_paths.add(ckey)
            return candidate
        counter += 1


def collect_source_files(
    source_paths: Union[str, Sequence[str]],
    torrent_name: str = "",
) -> Tuple[bool, str, List[Tuple[str, List[str], int]], int]:
    """Collect payload files for a single file, a single folder, or multiple files/folders.

    Returns (is_multi_file, root_name, entries, total_bytes) where each entry is
    (absolute_path, relative_path_parts, byte_size).
    """
    paths = normalize_source_paths(source_paths)
    if not paths:
        raise ValueError("Select at least one file or folder.")

    for abs_src in paths:
        if not os.path.exists(abs_src):
            raise FileNotFoundError(f"Source path not found: {abs_src}")

    # Single file -> BEP-3 single-file torrent
    if len(paths) == 1 and os.path.isfile(paths[0]):
        abs_src = paths[0]
        base = os.path.basename(abs_src)
        if not base:
            raise ValueError("Cannot create a torrent from a drive root directly; pick a file or folder.")
        size = os.path.getsize(abs_src)
        if size <= 0:
            raise ValueError("Cannot create a torrent from an empty (0-byte) file.")
        root_name = (torrent_name or "").strip() or base
        return False, root_name, [(abs_src, [root_name], size)], size

    # Single folder -> BEP-3 multi-file torrent rooted at that folder
    if len(paths) == 1 and os.path.isdir(paths[0]):
        abs_src = paths[0]
        base = os.path.basename(abs_src)
        if not base:
            raise ValueError("Cannot create a torrent from a drive root directly; pick a file or folder.")
        root_name = (torrent_name or "").strip() or base
        entries: List[Tuple[str, List[str], int]] = []
        total_bytes = 0
        for dirpath, dirnames, filenames in os.walk(abs_src, followlinks=False):
            dirnames[:] = sorted(
                d for d in dirnames if not os.path.islink(os.path.join(dirpath, d))
            )
            for fn in sorted(filenames):
                full = os.path.join(dirpath, fn)
                if os.path.islink(full) or not os.path.isfile(full):
                    continue
                rel = os.path.relpath(full, abs_src)
                parts = [p for p in rel.replace("\\", "/").split("/") if p and p != "."]
                if not parts:
                    continue
                size = os.path.getsize(full)
                entries.append((full, parts, size))
                total_bytes += size
        if not entries:
            raise ValueError("Selected folder contains no files.")
        if total_bytes <= 0:
            raise ValueError("Selected folder has 0 total bytes of file data.")
        return True, root_name, entries, total_bytes

    # Multiple selected files and/or folders -> BEP-3 multi-file torrent
    suggested_name, _ = default_torrent_name_and_output(paths)
    root_name = (torrent_name or "").strip() or suggested_name or "BrassFork_Torrent"

    entries = []
    total_bytes = 0
    seen_abs_files = set()
    used_rel_paths = set()

    for abs_src in paths:
        if os.path.isfile(abs_src):
            if os.path.islink(abs_src):
                continue
            fkey = os.path.normcase(abs_src)
            if fkey in seen_abs_files:
                continue
            seen_abs_files.add(fkey)
            rel_parts = _dedupe_rel_parts([os.path.basename(abs_src)], used_rel_paths)
            size = os.path.getsize(abs_src)
            entries.append((abs_src, rel_parts, size))
            total_bytes += size
        elif os.path.isdir(abs_src):
            folder_base = os.path.basename(abs_src)
            for dirpath, dirnames, filenames in os.walk(abs_src, followlinks=False):
                dirnames[:] = sorted(
                    d for d in dirnames if not os.path.islink(os.path.join(dirpath, d))
                )
                for fn in sorted(filenames):
                    full = os.path.join(dirpath, fn)
                    if os.path.islink(full) or not os.path.isfile(full):
                        continue
                    fkey = os.path.normcase(full)
                    if fkey in seen_abs_files:
                        continue
                    seen_abs_files.add(fkey)
                    rel = os.path.relpath(full, abs_src)
                    sub_parts = [p for p in rel.replace("\\", "/").split("/") if p and p != "."]
                    rel_parts = _dedupe_rel_parts([folder_base] + sub_parts, used_rel_paths)
                    size = os.path.getsize(full)
                    entries.append((full, rel_parts, size))
                    total_bytes += size

    if not entries:
        raise ValueError("Selected items contain no files.")
    if total_bytes <= 0:
        raise ValueError("Selected items have 0 total bytes of file data.")

    return True, root_name, entries, total_bytes


def build_magnet_uri(info_hash: str, name: str, trackers: Optional[List[str]] = None) -> str:
    """Build a standard magnet URI from an info hash, display name, and trackers."""
    parts = [f"xt=urn:btih:{info_hash}"]
    if name:
        parts.append(f"dn={urllib.parse.quote(name)}")
    for tr in trackers or []:
        if tr:
            parts.append(f"tr={urllib.parse.quote(tr, safe='')}")
    return "magnet:?" + "&".join(parts)


def create_torrent_file(
    source_path: Union[str, Sequence[str]],
    output_path: str,
    piece_length: int = 0,
    trackers: Optional[List[List[str]]] = None,
    web_seeds: Optional[List[str]] = None,
    comment: str = "",
    private: bool = False,
    created_by: str = "BrassFork",
    torrent_name: str = "",
    progress_cb: Optional[Callable[[int, int], None]] = None,
    cancel_check: Optional[Callable[[], bool]] = None,
) -> Dict[str, object]:
    """Hash one or more source files/folders and write a BEP-3 .torrent file atomically."""
    norm_sources = normalize_source_paths(source_path)
    is_multi, root_name, entries, total_bytes = collect_source_files(
        norm_sources, torrent_name=torrent_name
    )

    plen = int(piece_length or 0)
    if plen <= 0:
        plen = suggest_piece_length(total_bytes)
    if plen < 16 * 1024:
        raise ValueError("Piece size must be at least 16 KiB.")

    total_pieces = (total_bytes + plen - 1) // plen
    pieces_digest = bytearray()
    hasher = hashlib.sha1()
    in_piece = 0
    done_pieces = 0
    read_chunk_size = min(plen, 512 * 1024)

    if progress_cb is not None:
        progress_cb(0, total_pieces)

    for full_path, _rel_parts, _size in entries:
        with open(full_path, "rb") as fh:
            while True:
                if cancel_check is not None and cancel_check():
                    raise TorrentCreationCancelled("Torrent creation cancelled.")
                need = min(read_chunk_size, plen - in_piece)
                chunk = fh.read(need)
                if not chunk:
                    break
                hasher.update(chunk)
                in_piece += len(chunk)
                if in_piece == plen:
                    pieces_digest.extend(hasher.digest())
                    hasher = hashlib.sha1()
                    in_piece = 0
                    done_pieces += 1
                    if progress_cb is not None:
                        progress_cb(done_pieces, total_pieces)

    if in_piece > 0:
        pieces_digest.extend(hasher.digest())
        done_pieces += 1
        if progress_cb is not None:
            progress_cb(done_pieces, total_pieces)

    info: Dict[str, object] = {
        "name": root_name,
        "piece length": plen,
        "pieces": bytes(pieces_digest),
    }
    if is_multi:
        info["files"] = [
            {"length": size, "path": rel_parts}
            for _full, rel_parts, size in entries
        ]
    else:
        info["length"] = total_bytes

    if private:
        info["private"] = 1

    info_hash = hashlib.sha1(bencode(info)).hexdigest()

    meta: Dict[str, object] = {
        "info": info,
        "creation date": int(time.time()),
    }
    if created_by:
        meta["created by"] = str(created_by)
    if comment and comment.strip():
        meta["comment"] = comment.strip()

    clean_tiers = [tier for tier in (trackers or []) if tier]
    flat_trackers: List[str] = []
    if clean_tiers:
        meta["announce"] = clean_tiers[0][0]
        if len(clean_tiers) > 1 or len(clean_tiers[0]) > 1:
            meta["announce-list"] = clean_tiers
        for tier in clean_tiers:
            flat_trackers.extend(tier)

    clean_seeds = [s for s in (web_seeds or []) if s]
    if clean_seeds:
        meta["url-list"] = clean_seeds[0] if len(clean_seeds) == 1 else clean_seeds

    raw_torrent = bencode(meta)

    abs_out = os.path.abspath(output_path)
    out_dir = os.path.dirname(abs_out)
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)
    tmp_path = f"{abs_out}.{os.getpid()}.tmp"
    try:
        with open(tmp_path, "wb") as out_fh:
            out_fh.write(raw_torrent)
        os.replace(tmp_path, abs_out)
    finally:
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass

    save_dir = os.path.dirname(norm_sources[0]) if len(norm_sources) == 1 else _common_parent_dir(norm_sources)
    can_seed_in_place = len(norm_sources) == 1 and root_name == os.path.basename(norm_sources[0])

    return {
        "output_path": abs_out,
        "info_hash": info_hash,
        "magnet_uri": build_magnet_uri(info_hash, root_name, flat_trackers),
        "name": root_name,
        "total_bytes": total_bytes,
        "piece_length": plen,
        "piece_count": total_pieces,
        "file_count": len(entries),
        "is_multi_file": is_multi,
        "save_dir": save_dir,
        "can_seed_in_place": can_seed_in_place,
    }
