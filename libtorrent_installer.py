"""On-demand, verified installer for BrassFork's optional BitTorrent support.

Downloads the official PyPI `libtorrent` wheel matching BrassFork's embedded
Python ABI and Windows architecture into `%LOCALAPPDATA%\\BrassFork\\extensions\\libtorrent`,
verifies its exact SHA-256 checksum, extracts safely with zip-slip protection,
and activates it in-process without requiring an app restart.
"""

from __future__ import annotations

import importlib
import importlib.util
import tempfile
import urllib.request
import hmac
import json
import logging
import os
import platform
import shutil
import sys
import time
from typing import Callable, Dict, Optional, Tuple

try:
    from PyQt6.QtCore import QThread, pyqtSignal
    _HAS_PYQT6 = True
except ImportError:
    _HAS_PYQT6 = False


PYPI_LIBTORRENT_JSON_URL = "https://pypi.org/pypi/libtorrent/json"
ALLOWED_DOWNLOAD_HOSTS = ("pypi.org", "files.pythonhosted.org")
MIN_LIBTORRENT_VERSION = (2, 1, 3)
MANIFEST_FILENAME = "manifest.json"
USER_AGENT = "BrassFork-BitTorrentInstaller/1.0"

_DLL_DIR_HANDLES = []


def parse_version_tuple(version_str: str) -> Tuple[int, ...]:
    """Parse a version string like '2.1.3' into a comparable tuple of ints."""
    parts = []
    for token in (version_str or "").strip().split("."):
        digits = "".join(ch for ch in token if ch.isdigit())
        if digits:
            parts.append(int(digits))
    return tuple(parts)


def current_python_abi() -> str:
    """Return the CPython ABI tag for the running interpreter (e.g. 'cp312')."""
    return f"cp{sys.version_info.major}{sys.version_info.minor}"


def current_platform_tag() -> str:
    """Return the wheel platform tag for the running OS/architecture."""
    if sys.platform == "win32":
        is_64 = sys.maxsize > 2**32 or platform.machine().lower() in ("amd64", "x86_64")
        return "win_amd64" if is_64 else "win32"
    if sys.platform == "darwin":
        return "macosx"
    return "manylinux"


def get_install_root(override_root: Optional[str] = None) -> str:
    """Return the user-writable extension root for optional BitTorrent support."""
    if override_root:
        return os.path.abspath(override_root)
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
        return os.path.join(base, "BrassFork", "extensions", "libtorrent")
    return os.path.join(os.path.expanduser("~"), ".local", "share", "BrassFork", "extensions", "libtorrent")


def is_allowed_download_url(url: str) -> bool:
    import urllib.parse
    """Strictly allow HTTPS downloads from official PyPI hosts only."""
    try:
        parsed = urllib.parse.urlparse((url or "").strip())
    except Exception:
        return False
    if parsed.scheme.lower() != "https":
        return False
    host = (parsed.hostname or "").lower()
    return host in ALLOWED_DOWNLOAD_HOSTS


def select_matching_wheel(
    pypi_payload: Dict,
    python_abi: Optional[str] = None,
    platform_tag: Optional[str] = None,
    min_version: Tuple[int, ...] = MIN_LIBTORRENT_VERSION,
) -> Optional[Dict[str, str]]:
    """Select the newest official libtorrent wheel matching ABI and platform.

    Returns a dict with keys: version, filename, url, sha256, size.
    """
    abi = (python_abi or current_python_abi()).lower()
    plat = (platform_tag or current_platform_tag()).lower()

    releases = pypi_payload.get("releases") or {}
    candidates = []
    for ver_str, files in releases.items():
        ver_tuple = parse_version_tuple(ver_str)
        if not ver_tuple or ver_tuple < min_version:
            continue
        if not isinstance(files, list):
            continue
        for entry in files:
            if entry.get("yanked"):
                continue
            if entry.get("packagetype") != "bdist_wheel":
                continue
            fname = (entry.get("filename") or "").strip()
            url = (entry.get("url") or "").strip()
            sha256 = ((entry.get("digests") or {}).get("sha256") or "").strip().lower()
            if not fname.endswith(".whl") or not url or not sha256:
                continue
            if not is_allowed_download_url(url):
                continue
            low = fname.lower()
            if f"-{abi}-{abi}-" not in low:
                continue
            if plat not in low:
                continue
            candidates.append(
                (
                    ver_tuple,
                    {
                        "version": ver_str,
                        "filename": fname,
                        "url": url,
                        "sha256": sha256,
                        "size": int(entry.get("size") or 0),
                    },
                )
            )

    if not candidates:
        return None
    candidates.sort(key=lambda item: item[0], reverse=True)
    return candidates[0][1]


def verify_sha256(filepath: str, expected_hex: str) -> bool:
    """Compute and verify SHA-256 digest of a downloaded wheel file."""
    import hashlib
    h = hashlib.sha256()
    with open(filepath, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 128), b""):
            h.update(chunk)
    return hmac.compare_digest(h.hexdigest().lower(), (expected_hex or "").strip().lower())


def safe_extract_wheel(wheel_path: str, dest_dir: str) -> None:
    """Safely extract a .whl archive into dest_dir while blocking zip-slip, symlinks, and ADS."""
    import stat as _stat
    import zipfile
    os.makedirs(dest_dir, exist_ok=True)
    dest_real = os.path.realpath(dest_dir)
    with zipfile.ZipFile(wheel_path, "r") as zf:
        for member in zf.infolist():
            name = member.filename
            if not name or name.endswith("/"):
                continue
            # Reject POSIX symlink entries inside wheel archives
            mode = (member.external_attr >> 16) & 0xFFFF
            if _stat.S_ISLNK(mode):
                raise ValueError(f"Blocked symlink entry in wheel archive: {name}")
            if ":" in name:
                raise ValueError(f"Blocked unsafe colon/ADS archive path: {name}")
            norm_rel = os.path.normpath(name)
            if os.path.isabs(norm_rel) or norm_rel.startswith(".."):
                raise ValueError(f"Blocked unsafe archive path: {name}")
            target = os.path.realpath(os.path.join(dest_real, norm_rel))
            if os.path.commonpath([dest_real, target]) != dest_real:
                raise ValueError(f"Blocked zip-slip path traversal: {name}")
            os.makedirs(os.path.dirname(target), exist_ok=True)
            with zf.open(member, "r") as src, open(target, "wb") as dst:
                shutil.copyfileobj(src, dst)


def _has_native_binary(directory: str) -> bool:
    """Return True if the extracted wheel contains a compiled Python extension (.pyd/.so)."""
    if not os.path.isdir(directory):
        return False
    for _, _, files in os.walk(directory):
        for fname in files:
            if fname.lower().endswith((".pyd", ".so")):
                return True
    return False


def get_libtorrent_status(
    override_root: Optional[str] = None,
    python_abi: Optional[str] = None,
) -> Tuple[bool, str, str]:
    """Check whether optional BitTorrent support is installed and ABI-compatible.

    Returns (is_installed, version_or_code, human_detail).
    """
    abi = (python_abi or current_python_abi()).lower()
    root = get_install_root(override_root)
    current_dir = os.path.join(root, "current")
    manifest_path = os.path.join(current_dir, MANIFEST_FILENAME)

    if os.path.isfile(manifest_path):
        try:
            with open(manifest_path, "r", encoding="utf-8") as f:
                manifest = json.load(f)
            installed_abi = (manifest.get("python_abi") or "").lower()
            installed_ver = (manifest.get("version") or "").strip()
            if installed_abi != abi:
                return (
                    False,
                    "abi_mismatch",
                    f"Installed BitTorrent support was built for {installed_abi}, "
                    f"but BrassFork is running {abi}. Please reinstall to update it.",
                )
            if not _has_native_binary(current_dir):
                return (
                    False,
                    "corrupt",
                    "BitTorrent support files appear incomplete. Click Reinstall to repair.",
                )
            return True, installed_ver or "installed", f"BitTorrent support v{installed_ver} is installed and ready."
        except Exception as exc:
            return False, "corrupt", f"Could not read BitTorrent manifest: {exc}"

    # Fallback: check if libtorrent is already available in the active Python env (e.g. dev .venv)
    if override_root is None:
        try:
            spec = importlib.util.find_spec("libtorrent")
            if spec is not None:
                import libtorrent as lt
                ver = getattr(lt, "__version__", "installed")
                return True, ver, f"BitTorrent support v{ver} is available."
        except Exception:
            pass

    return False, "missing", "Optional BitTorrent support is not installed yet."


def is_libtorrent_installed(override_root: Optional[str] = None) -> bool:
    ok, _, _ = get_libtorrent_status(override_root=override_root)
    return ok


def activate_installed_libtorrent(override_root: Optional[str] = None) -> bool:
    """Register the installed extension folder on sys.path and Windows DLL search path."""
    ok, _, _ = get_libtorrent_status(override_root=override_root)
    if not ok:
        return False

    root = get_install_root(override_root)
    current_dir = os.path.join(root, "current")
    if os.path.isdir(current_dir):
        if current_dir not in sys.path:
            sys.path.insert(0, current_dir)
        if hasattr(os, "add_dll_directory"):
            dll_dirs = [current_dir, os.path.join(current_dir, "libtorrent")]
            try:
                for entry in os.listdir(current_dir):
                    if entry.lower().endswith(".libs"):
                        dll_dirs.append(os.path.join(current_dir, entry))
            except Exception:
                pass
            for candidate in dll_dirs:
                if os.path.isdir(candidate):
                    try:
                        _DLL_DIR_HANDLES.append(os.add_dll_directory(candidate))
                    except Exception:
                        pass
    importlib.invalidate_caches()
    return True


def install_libtorrent_from_wheel(
    wheel_path: str,
    version: str,
    expected_sha256: str,
    override_root: Optional[str] = None,
    python_abi: Optional[str] = None,
    platform_tag: Optional[str] = None,
) -> str:
    """Verify SHA-256, safely extract wheel to staging/, and atomically swap into current/."""
    if not verify_sha256(wheel_path, expected_sha256):
        raise ValueError("Downloaded BitTorrent package failed SHA-256 verification.")

    root = get_install_root(override_root)
    os.makedirs(root, exist_ok=True)
    staging_dir = os.path.join(root, "staging")
    current_dir = os.path.join(root, "current")
    backup_dir = os.path.join(root, "backup_prev")

    if os.path.exists(staging_dir):
        shutil.rmtree(staging_dir, ignore_errors=True)
    safe_extract_wheel(wheel_path, staging_dir)

    if not _has_native_binary(staging_dir):
        shutil.rmtree(staging_dir, ignore_errors=True)
        raise ValueError("Extracted BitTorrent package did not contain the native module.")

    manifest = {
        "version": version,
        "python_abi": (python_abi or current_python_abi()).lower(),
        "platform_tag": (platform_tag or current_platform_tag()).lower(),
        "sha256": expected_sha256.lower(),
        "installed_at": time.time(),
    }
    with open(os.path.join(staging_dir, MANIFEST_FILENAME), "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2)

    if os.path.exists(backup_dir):
        shutil.rmtree(backup_dir, ignore_errors=True)
    if os.path.exists(current_dir):
        os.replace(current_dir, backup_dir)
    swapped = False
    try:
        os.replace(staging_dir, current_dir)
        swapped = True
    except Exception:
        if os.path.exists(backup_dir) and not os.path.exists(current_dir):
            try:
                os.replace(backup_dir, current_dir)
            except Exception:
                pass
        raise
    finally:
        if swapped and os.path.exists(backup_dir):
            shutil.rmtree(backup_dir, ignore_errors=True)

    activate_installed_libtorrent(override_root=override_root)
    return version


def uninstall_libtorrent(override_root: Optional[str] = None) -> bool:
    """Remove the on-demand BitTorrent extension folder."""
    root = get_install_root(override_root)
    current_dir = os.path.join(root, "current")
    if current_dir in sys.path:
        try:
            sys.path.remove(current_dir)
        except ValueError:
            pass
    if os.path.exists(root):
        shutil.rmtree(root, ignore_errors=True)
        return not os.path.exists(root)
    return True


def fetch_and_install_libtorrent(
    progress_cb: Optional[Callable[[str, int, int], None]] = None,
    cancel_check: Optional[Callable[[], bool]] = None,
    override_root: Optional[str] = None,
) -> str:
    """Download the verified official PyPI libtorrent wheel and install it."""
    def _report(msg: str, val: int, max_val: int) -> None:
        if progress_cb:
            progress_cb(msg, val, max_val)

    def _cancelled() -> bool:
        return bool(cancel_check and cancel_check())

    _report("Checking for latest BitTorrent support package...", 0, 0)
    class _AllowlistedRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            if not is_allowed_download_url(newurl):
                raise ValueError(f"Blocked untrusted redirect host: {newurl}")
            return super().redirect_request(req, fp, code, msg, headers, newurl)

    opener = urllib.request.build_opener(_AllowlistedRedirect())

    req = urllib.request.Request(
        PYPI_LIBTORRENT_JSON_URL,
        headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
    )
    with opener.open(req, timeout=20) as resp:
        payload = json.loads(resp.read().decode("utf-8", "replace"))

    if _cancelled():
        raise InterruptedError("Installation cancelled.")

    wheel = select_matching_wheel(payload)
    if not wheel:
        raise RuntimeError(
            f"No compatible BitTorrent package found for {current_python_abi()} ({current_platform_tag()})."
        )

    ver = wheel["version"]
    url = wheel["url"]
    expected_sha = wheel["sha256"]
    total_size = wheel["size"]

    if not is_allowed_download_url(url):
        raise ValueError(f"Blocked untrusted download host: {url}")

    fd, tmp_wheel = tempfile.mkstemp(prefix="brassfork_lt_", suffix=".whl")
    os.close(fd)
    try:
        _report(f"Downloading BitTorrent support v{ver}...", 0, total_size if total_size > 0 else 0)
        dl_req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        downloaded = 0
        with opener.open(dl_req, timeout=60) as resp, open(tmp_wheel, "wb") as out:
            content_len = int(resp.headers.get("Content-Length") or total_size or 0)
            while True:
                if _cancelled():
                    raise InterruptedError("Installation cancelled.")
                chunk = resp.read(1024 * 64)
                if not chunk:
                    break
                out.write(chunk)
                downloaded += len(chunk)
                if content_len > 0:
                    mb_done = downloaded / (1024 * 1024)
                    mb_total = content_len / (1024 * 1024)
                    pct = min(99, int((downloaded * 100) / content_len))
                    _report(f"Downloading BitTorrent support v{ver}... ({mb_done:.1f} / {mb_total:.1f} MB)", pct, 100)

        if _cancelled():
            raise InterruptedError("Installation cancelled.")

        _report("Verifying checksum and installing...", 0, 0)
        installed_ver = install_libtorrent_from_wheel(
            wheel_path=tmp_wheel,
            version=ver,
            expected_sha256=expected_sha,
            override_root=override_root,
        )
        _report(f"BitTorrent support v{installed_ver} is ready.", 100, 100)
        return installed_ver
    finally:
        try:
            if os.path.exists(tmp_wheel):
                os.remove(tmp_wheel)
        except Exception:
            pass


if _HAS_PYQT6:
    class LibtorrentInstallWorker(QThread):
        """Background QThread that downloads, verifies, and installs BitTorrent support."""

        progress_changed = pyqtSignal(str, int, int)
        install_succeeded = pyqtSignal(str)
        install_failed = pyqtSignal(str)

        def __init__(self, parent=None, override_root: Optional[str] = None):
            super().__init__(parent)
            self._cancel_requested = False
            self._override_root = override_root

        def request_cancel(self) -> None:
            self._cancel_requested = True

        def run(self) -> None:
            try:
                version = fetch_and_install_libtorrent(
                    progress_cb=lambda msg, v, m: self.progress_changed.emit(msg, v, m),
                    cancel_check=lambda: self._cancel_requested,
                    override_root=self._override_root,
                )
                self.install_succeeded.emit(version)
            except InterruptedError:
                self.install_failed.emit("Installation cancelled.")
            except Exception as exc:
                logging.warning("BitTorrent support installation failed: %s", exc)
                self.install_failed.emit(str(exc))
