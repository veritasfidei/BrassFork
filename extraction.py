"""Archive helpers for the auto-extractor.

Kept Qt-free (stdlib only) so it can be unit-tested headlessly. Listing uses
7-Zip's technical listing (-slt), which reads only the archive headers, so it
is quick even for multi-GB multipart RARs.
"""
import os
import re
import subprocess
import sys
import threading
import time

# Hide the console window the extractor would otherwise open on Windows.
_CREATIONFLAGS = 0x08000000 if sys.platform == "win32" else 0
_PERCENT_RE = re.compile(rb"(\d{1,3})%")


class ExtractionCancelled(Exception):
    """The extractor was stopped because the user cancelled."""


def list_archive(seven_zip, archive):
    """[(relative_path, size)] for every file in the archive, or None if 7-Zip
    can't read it (not an archive, missing volume, password, ...)."""
    try:
        result = subprocess.run(
            [seven_zip, "l", "-slt", "-ba", "-sccUTF-8", archive],
            capture_output=True,
            stdin=subprocess.DEVNULL,
            creationflags=_CREATIONFLAGS,
            timeout=120,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if result.returncode != 0:
        return None
    return parse_listing(result.stdout.decode("utf-8", "replace"))


def parse_listing(text):
    """Files (not folders) from `7z l -slt -ba` output, as [(path, size)]."""
    entries = []
    for block in text.replace("\r\n", "\n").split("\n\n"):
        fields = dict(
            line.split(" = ", 1) for line in block.split("\n") if " = " in line
        )
        path = fields.get("Path")
        if not path:
            continue
        if fields.get("Folder") == "+" or fields.get("Attributes", "").startswith("D"):
            continue
        try:
            size = int(fields.get("Size") or 0)
        except ValueError:
            size = 0
        entries.append((path, size))
    return entries


def is_extracted(entries, dest_dir):
    """True if every file in the listing already exists in dest_dir with the
    same size. A partial or interrupted extraction therefore doesn't count."""
    if not entries:
        return False
    for path, size in entries:
        try:
            if os.path.getsize(os.path.join(dest_dir, path)) != size:
                return False
        except OSError:
            return False
    return True


def run_with_progress(cmd, on_progress, should_stop=None):
    """Run an extractor, calling on_progress(percent) whenever its output
    reports one (7-Zip with -bsp1, unrar). Returns (returncode, output tail).

    If should_stop() turns true the extractor is killed (checked every 0.2 s,
    so it works even while the extractor prints nothing) and
    ExtractionCancelled is raised."""
    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        stdin=subprocess.DEVNULL,
        creationflags=_CREATIONFLAGS,
    )
    stopped = threading.Event()
    if should_stop:
        def watch():
            while proc.poll() is None:
                if should_stop():
                    stopped.set()
                    proc.kill()
                    return
                time.sleep(0.2)
        threading.Thread(target=watch, daemon=True).start()
    tail = b""
    while True:
        chunk = proc.stdout.read1(4096)
        if not chunk:
            break
        tail = (tail + chunk)[-2000:]
        found = _PERCENT_RE.findall(chunk)
        if found:
            on_progress(min(100, int(found[-1])))
    returncode = proc.wait()
    if stopped.is_set():
        raise ExtractionCancelled()
    return returncode, tail.decode("utf-8", "replace")


_MULTIPART_RAR_ANY_RE = re.compile(r"^(.+)\.part(\d+)\.rar$", re.IGNORECASE)
_SPLIT_001_RE = re.compile(r"^(.+)\.001$", re.IGNORECASE)
_STANDALONE_ARCHIVE_EXTS = (".rar", ".zip", ".7z")
_SKIP_DIR_NAMES = frozenset({"__macosx", "$recycle.bin", "system volume information"})
_SKIP_DIR_SUFFIXES = (".tmp", ".temp", ".partial", ".incomplete")


def _is_first_archive_volume(filename: str) -> bool:
    """Return True iff filename is a primary extractable archive volume."""
    lower = (filename or "").lower()
    m = _MULTIPART_RAR_ANY_RE.match(lower)
    if m:
        return int(m.group(2)) == 1 and re.fullmatch(r"0*1", m.group(2)) is not None
    if _SPLIT_001_RE.match(lower):
        return True
    return lower.endswith(_STANDALONE_ARCHIVE_EXTS)


def _should_skip_scan_dir(name: str) -> bool:
    lower = name.lower()
    return (
        name.startswith(".")
        or lower in _SKIP_DIR_NAMES
        or lower.endswith(_SKIP_DIR_SUFFIXES)
    )


def _is_symlink_or_reparse(path: str) -> bool:
    """Return True if path is a symlink or a Windows NTFS reparse point (junction/symlink)."""
    try:
        if os.path.islink(path):
            return True
        st = os.lstat(path)
        attrs = getattr(st, "st_file_attributes", 0)
        if attrs & 0x0400:  # FILE_ATTRIBUTE_REPARSE_POINT
            return True
    except OSError:
        return True
    return False


def discover_archive_volumes(
    root_dir: str,
    recursive: bool = False,
    max_depth: int = 3,
) -> list:
    """Discover primary extractable archive volumes (.rar, .part01.rar, .zip, .7z, .001).

    Never falls back to arbitrary non-archive files or directories.
    When recursive=True, walks up to max_depth with followlinks=False, skipping symlinks
    and hidden/temp directories.
    """
    if not root_dir or not os.path.isdir(root_dir):
        return []

    root_abs = os.path.abspath(root_dir)
    found = []
    seen_real = set()
    seen_multipart_rar = set()

    for dirpath, dirnames, filenames in os.walk(root_abs, topdown=True, followlinks=False):
        rel = os.path.relpath(dirpath, root_abs)
        depth = 0 if rel == "." else rel.count(os.sep) + 1

        if not recursive or depth >= max_depth:
            dirnames[:] = []
        else:
            dirnames[:] = sorted(
                (
                    d
                    for d in dirnames
                    if not _should_skip_scan_dir(d)
                    and not _is_symlink_or_reparse(os.path.join(dirpath, d))
                ),
                key=str.lower,
            )

        dir_key = os.path.normcase(os.path.abspath(dirpath))
        for fname in sorted(filenames, key=str.lower):
            if not _is_first_archive_volume(fname):
                continue

            full = os.path.join(dirpath, fname)
            if _is_symlink_or_reparse(full) or not os.path.isfile(full):
                continue

            m = _MULTIPART_RAR_ANY_RE.match(fname.lower())
            if m:
                mp_key = (dir_key, m.group(1))
                if mp_key in seen_multipart_rar:
                    continue
                seen_multipart_rar.add(mp_key)

            canon = os.path.normcase(os.path.abspath(full))
            if canon in seen_real:
                continue
            seen_real.add(canon)
            found.append(full)

    return found


def validate_entry_paths(entries, dest_dir: str) -> list:
    """Return list of archive entry paths that escape dest_dir (empty = safe against Zip Slip)."""
    if not entries:
        return []
    dest_real = os.path.realpath(dest_dir)
    unsafe = []
    for item in entries:
        entry = item[0] if isinstance(item, (tuple, list)) else str(item)
        norm = entry.replace("\\", "/")
        if not norm or norm.startswith("/") or ":" in norm:
            unsafe.append(entry)
            continue
        try:
            target = os.path.realpath(os.path.join(dest_real, entry))
            if os.path.commonpath([dest_real, target]) != dest_real:
                unsafe.append(entry)
        except ValueError:
            unsafe.append(entry)
    return unsafe
