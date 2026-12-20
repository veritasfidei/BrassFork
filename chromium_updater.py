"""Silent, zero-interruption Chromium (Chrome for Testing) auto-updater,
boot integrity checker, and first-boot installer for BrassFork.

Keeps BrassFork's managed Chromium binary patched against browser CVEs using
Google's official Chrome for Testing Stable channel feed:
    https://googlechromelabs.github.io/chrome-for-testing/last-known-good-versions-with-downloads.json

Design guarantees:
  - User-writable storage under %LOCALAPPDATA%\\BrassFork\\playwright-chromium
    (no Administrator/UAC elevation needed).
  - Zip-slip path traversal protection and strict HTTPS/host verification
    on official Google Chrome for Testing download URLs.
  - Boot integrity verification of BrassFork's own Chromium folder (checks
    core binary, engine DLL, resources.pak, icudtl.dat, and recorded size)
    — never fooled by an unrelated external ms-playwright dev cache.
  - First-boot / repair setup dialog with live progress and cancellation
    when Chromium is missing or damaged.
  - Zero mid-download interruption on updates: downloads and extracts into
    staging/, then swaps staging/ -> current/ immediately ONLY if BrassFork
    is idle; if downloads or a browser session are active, defers the atomic
    swap to the next boot before any downloads start.
"""

import json
import logging
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import urllib.request
import zipfile

try:
    from PyQt6.QtCore import QThread, pyqtSignal
    _HAS_PYQT6 = True
except ImportError:
    _HAS_PYQT6 = False


CFT_STABLE_JSON_URL = (
    "https://googlechromelabs.github.io/chrome-for-testing/"
    "last-known-good-versions-with-downloads.json"
)
ALLOWED_DOWNLOAD_HOSTS = {
    "storage.googleapis.com",
    "edgedl.me.gvt1.com",
}
DEFAULT_CHECK_INTERVAL_SECONDS = 86400  # 24 hours

_CHROME_VER_RE = re.compile(r"(\d+(?:\.\d+){1,3})")
_MANIFEST_VER_RE = re.compile(r"^(\d+\.\d+\.\d+\.\d+)\.manifest$", re.IGNORECASE)


def parse_chrome_version(version_str: str):
    """Parse a dotted Chrome version (e.g. '143.0.7499.40') into a 4-int tuple."""
    if not version_str:
        return None
    m = _CHROME_VER_RE.search(str(version_str).strip())
    if not m:
        return None
    parts = [int(p) for p in m.group(1).split(".")]
    while len(parts) < 4:
        parts.append(0)
    return tuple(parts[:4])


def is_newer_chrome_version(remote_version: str, local_version: str) -> bool:
    """Return True if remote_version is strictly newer than local_version.
    If local_version is unknown/None, returns True so a managed copy is installed."""
    remote_key = parse_chrome_version(remote_version)
    if remote_key is None:
        return False
    if not local_version:
        return True
    local_key = parse_chrome_version(local_version)
    if local_key is None:
        return True
    return remote_key > local_key


def detect_cft_platform(sys_platform: str = None, machine: str = None) -> str:
    """Map the current OS/architecture to a Chrome for Testing platform key."""
    plat = (sys_platform or sys.platform).lower()
    arch = (machine or platform.machine() or "").lower()
    if plat == "win32":
        return "win64" if ("64" in arch or not arch) else "win32"
    if plat == "darwin":
        return "mac-arm64" if ("arm" in arch or "aarch64" in arch) else "mac-x64"
    if plat.startswith("linux"):
        return "linux-arm64" if ("arm" in arch or "aarch64" in arch) else "linux64"
    return "win64"


def chrome_exe_name(sys_platform: str = None) -> str:
    return "chrome.exe" if (sys_platform or sys.platform) == "win32" else "chrome"


def _required_core_files(sys_platform: str = None):
    """Return list of (filename, min_bytes) required for a valid Chromium folder."""
    plat = (sys_platform or sys.platform).lower()
    if plat == "win32":
        return [
            ("chrome.exe", 64 * 1024),
            ("chrome.dll", 1024 * 1024),
            ("resources.pak", 64 * 1024),
            ("icudtl.dat", 64 * 1024),
        ]
    return [
        ("chrome", 64 * 1024),
        ("resources.pak", 64 * 1024),
        ("icudtl.dat", 64 * 1024),
    ]


def verify_chromium_dir_integrity(
    folder: str,
    sys_platform: str = None,
    expected_exe_size: int = None,
    strict_sizes: bool = True,
):
    """Run a fast integrity check on a Chromium directory.

    Returns (ok: bool, reason: str).
    Checks:
      - Directory exists
      - Core binary & runtime files exist (chrome.exe, chrome.dll on Win,
        resources.pak, icudtl.dat) and meet minimum sane sizes
      - Optional expected_exe_size matches recorded install size
    """
    if not folder or not os.path.isdir(folder):
        return False, "missing_folder"

    exe = chrome_exe_name(sys_platform)
    exe_path = os.path.join(folder, exe)
    if not os.path.isfile(exe_path):
        return False, f"missing:{exe}"

    if strict_sizes:
        for fname, min_bytes in _required_core_files(sys_platform):
            fpath = os.path.join(folder, fname)
            if not os.path.isfile(fpath):
                return False, f"missing:{fname}"
            try:
                fsize = os.path.getsize(fpath)
            except OSError:
                return False, f"unreadable:{fname}"
            if fsize < min_bytes:
                return False, f"corrupt:{fname}"
    else:
        for fname, _ in _required_core_files(sys_platform):
            fpath = os.path.join(folder, fname)
            if not os.path.isfile(fpath) or os.path.getsize(fpath) <= 0:
                return False, f"missing:{fname}"

    if expected_exe_size is not None:
        try:
            if os.path.getsize(exe_path) != int(expected_exe_size):
                return False, f"size_mismatch:{exe}"
        except OSError:
            return False, f"unreadable:{exe}"

    return True, "ok"


def get_managed_chromium_root(base_dir: str = None) -> str:
    """Return the user-writable root directory for managed Chromium updates."""
    if base_dir:
        return os.path.abspath(base_dir)
    if sys.platform == "win32":
        local_app = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
        return os.path.join(local_app, "BrassFork", "playwright-chromium")
    return os.path.join(os.path.expanduser("~/.local/share"), "BrassFork", "playwright-chromium")


def get_managed_chromium_exe(base_dir: str = None, exe_name: str = None, verify: bool = True):
    """Return the path to the managed updated Chromium binary if intact, else None."""
    root = get_managed_chromium_root(base_dir)
    cur_dir = os.path.join(root, "current")
    exe_path = os.path.join(cur_dir, exe_name or chrome_exe_name())
    if not os.path.isfile(exe_path):
        return None
    if verify:
        state = read_updater_state(root)
        ok, _ = verify_chromium_dir_integrity(
            cur_dir,
            expected_exe_size=state.get("installed_exe_size"),
        )
        if not ok:
            return None
    return exe_path


def verify_chromium_installation(
    bundled_dir: str = None,
    base_dir: str = None,
    sys_platform: str = None,
    strict_sizes: bool = True,
):
    """Check BrassFork's own Chromium installation (managed %LOCALAPPDATA% first,
    then legacy bundled playwright-chromium beside the exe).

    Does NOT fall back to external dev ms-playwright caches so first-boot and
    boot-time integrity checks accurately reflect BrassFork's own install.

    Returns (ok: bool, status_code: str, detail: str):
      - (True, "ok", "<path>")
      - (False, "missing", "No BrassFork Playwright Chromium installation found.")
      - (False, "corrupt", "Chromium installation is incomplete or damaged (<reason>).")
    """
    root = get_managed_chromium_root(base_dir)
    cur_dir = os.path.join(root, "current")
    state = read_updater_state(root)

    managed_exists = os.path.isdir(cur_dir)
    if managed_exists:
        ok, reason = verify_chromium_dir_integrity(
            cur_dir,
            sys_platform=sys_platform,
            expected_exe_size=state.get("installed_exe_size"),
            strict_sizes=strict_sizes,
        )
        if ok:
            return True, "ok", os.path.join(cur_dir, chrome_exe_name(sys_platform))
        # Managed folder exists but is damaged — check if legacy bundled copy is intact
        if bundled_dir and os.path.isdir(bundled_dir):
            b_ok, _ = verify_chromium_dir_integrity(
                bundled_dir, sys_platform=sys_platform, strict_sizes=strict_sizes
            )
            if b_ok:
                return True, "ok", os.path.join(bundled_dir, chrome_exe_name(sys_platform))
        return False, "corrupt", f"Managed Playwright Chromium folder is incomplete or damaged ({reason})."

    if bundled_dir and os.path.isdir(bundled_dir):
        b_ok, b_reason = verify_chromium_dir_integrity(
            bundled_dir, sys_platform=sys_platform, strict_sizes=strict_sizes
        )
        if b_ok:
            return True, "ok", os.path.join(bundled_dir, chrome_exe_name(sys_platform))
        return False, "corrupt", f"Bundled Playwright Chromium folder is incomplete or damaged ({b_reason})."

    return False, "missing", "No Playwright Chromium installation was detected for BrassFork."


def has_playwright_chromium(
    bundled_dir: str = None,
    base_dir: str = None,
    sys_platform: str = None,
    strict_sizes: bool = True,
) -> bool:
    """Return True only if BrassFork's own Chromium folder exists and passes integrity checks."""
    ok, _, _ = verify_chromium_installation(
        bundled_dir=bundled_dir,
        base_dir=base_dir,
        sys_platform=sys_platform,
        strict_sizes=strict_sizes,
    )
    return ok


def _state_path(root: str) -> str:
    return os.path.join(root, "state.json")


def read_updater_state(root: str) -> dict:
    path = _state_path(root)
    try:
        if os.path.isfile(path):
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, dict):
                    return data
    except Exception:
        pass
    return {}


def write_updater_state(root: str, state: dict) -> None:
    os.makedirs(root, exist_ok=True)
    path = _state_path(root)
    tmp_path = path + ".tmp"
    try:
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(state, f, indent=2)
        os.replace(tmp_path, path)
    except Exception:
        try:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)
        except OSError:
            pass


def detect_installed_chromium_version(root: str, bundled_dir: str = None):
    """Detect the currently active Chromium version from state.json,
    bundled Chrome .manifest filename, or (on non-Windows) --version."""
    state = read_updater_state(root)
    managed_exe = os.path.join(root, "current", chrome_exe_name())
    if os.path.isfile(managed_exe) and state.get("installed_version"):
        return str(state["installed_version"]).strip()

    search_dirs = []
    if os.path.isdir(os.path.join(root, "current")):
        search_dirs.append(os.path.join(root, "current"))
    if bundled_dir and os.path.isdir(bundled_dir):
        search_dirs.append(bundled_dir)

    for folder in search_dirs:
        try:
            for entry in os.listdir(folder):
                m = _MANIFEST_VER_RE.match(entry)
                if m:
                    return m.group(1)
        except OSError:
            continue

    if sys.platform != "win32":
        for folder in search_dirs:
            exe = os.path.join(folder, chrome_exe_name())
            if os.path.isfile(exe):
                try:
                    out = subprocess.check_output([exe, "--version"], timeout=5, text=True)
                    m = _CHROME_VER_RE.search(out or "")
                    if m:
                        return m.group(1)
                except Exception:
                    pass

    return None


def parse_cft_stable_feed(payload: dict, target_platform: str = None):
    """Extract (version, download_url) for the Stable Chrome for Testing build."""
    if not isinstance(payload, dict):
        return None, None
    stable = (payload.get("channels") or {}).get("Stable") or {}
    version = (stable.get("version") or "").strip()
    downloads = (stable.get("downloads") or {}).get("chrome") or []
    plat = target_platform or detect_cft_platform()

    for item in downloads:
        if (item.get("platform") or "").strip().lower() == plat.lower():
            url = (item.get("url") or "").strip()
            if version and is_allowed_download_url(url):
                return version, url
    return None, None


def is_allowed_download_url(url: str) -> bool:
    """Verify the download URL uses HTTPS and an official Google CfT host."""
    if not url:
        return False
    try:
        parsed = urllib.parse.urlparse(url)
        return (
            parsed.scheme.lower() == "https"
            and (parsed.hostname or "").lower() in ALLOWED_DOWNLOAD_HOSTS
            and bool(parsed.path)
        )
    except Exception:
        return False


def safe_extract_chromium_zip(
    zip_path: str,
    dest_dir: str,
    exe_name: str = None,
    sys_platform: str = None,
    strict_sizes: bool = True,
) -> str:
    """Safely extract a Chrome for Testing zip into dest_dir, unwrapping the
    single top-level platform folder (e.g. 'chrome-win64/') and blocking
    zip-slip path traversal. Verifies core files before returning chrome path."""
    exe = exe_name or chrome_exe_name(sys_platform)
    if os.path.exists(dest_dir):
        shutil.rmtree(dest_dir, ignore_errors=True)
    os.makedirs(dest_dir, exist_ok=True)
    real_dest = os.path.realpath(dest_dir)

    with zipfile.ZipFile(zip_path, "r") as zf:
        infos = zf.infolist()
        if not infos:
            raise ValueError("Chromium archive is empty.")

        top_levels = set()
        for info in infos:
            norm = info.filename.replace("\\", "/").lstrip("/")
            if not norm:
                continue
            top_levels.add(norm.split("/", 1)[0])
        strip_prefix = next(iter(top_levels)) + "/" if len(top_levels) == 1 else ""

        for info in infos:
            raw_name = info.filename.replace("\\", "/")
            if raw_name.startswith("/") or ".." in raw_name.split("/"):
                raise ValueError(f"Unsafe path in Chromium archive: {info.filename}")
            rel_name = raw_name[len(strip_prefix):] if (strip_prefix and raw_name.startswith(strip_prefix)) else raw_name
            if not rel_name or rel_name.endswith("/"):
                if rel_name:
                    target_dir = os.path.realpath(os.path.join(real_dest, rel_name))
                    if not (target_dir == real_dest or target_dir.startswith(real_dest + os.sep)):
                        raise ValueError(f"Zip-slip directory blocked: {info.filename}")
                    os.makedirs(target_dir, exist_ok=True)
                continue

            target_path = os.path.realpath(os.path.join(real_dest, rel_name))
            if not target_path.startswith(real_dest + os.sep):
                raise ValueError(f"Zip-slip file blocked: {info.filename}")

            os.makedirs(os.path.dirname(target_path), exist_ok=True)
            with zf.open(info, "r") as src, open(target_path, "wb") as dst:
                shutil.copyfileobj(src, dst, length=65536)

            if sys.platform != "win32":
                unix_mode = (info.external_attr >> 16) & 0o777
                if unix_mode:
                    try:
                        os.chmod(target_path, unix_mode)
                    except OSError:
                        pass

    ok, reason = verify_chromium_dir_integrity(
        dest_dir, sys_platform=sys_platform, strict_sizes=strict_sizes
    )
    if not ok:
        shutil.rmtree(dest_dir, ignore_errors=True)
        raise RuntimeError(f"Extracted Chromium failed integrity check ({reason}).")
    return os.path.join(dest_dir, exe)


def download_and_stage_chromium(
    remote_ver: str,
    download_url: str,
    root: str,
    progress_cb=None,
    cancel_check=None,
    exe_name: str = None,
) -> str:
    """Download a verified Chrome for Testing zip and extract it into root/staging/.
    Returns the extracted chrome executable path."""
    if not is_allowed_download_url(download_url):
        raise ValueError(f"Blocked untrusted Chromium download URL: {download_url}")

    os.makedirs(root, exist_ok=True)
    staging_dir = os.path.join(root, "staging")
    tmp_zip = None
    try:
        fd, tmp_zip = tempfile.mkstemp(prefix="brassfork_chrome_", suffix=".zip", dir=root)
        os.close(fd)

        dl_req = urllib.request.Request(
            download_url,
            headers={"User-Agent": "BrassFork-ChromiumUpdater/1.0"},
        )
        with urllib.request.urlopen(dl_req, timeout=180) as dl_resp:
            total = int(dl_resp.headers.get("Content-Length") or 0)
            downloaded = 0
            if progress_cb:
                progress_cb("downloading", downloaded, total, remote_ver)
            with open(tmp_zip, "wb") as out:
                while True:
                    if cancel_check and cancel_check():
                        raise RuntimeError("Chromium installation cancelled.")
                    chunk = dl_resp.read(131072)
                    if not chunk:
                        break
                    out.write(chunk)
                    downloaded += len(chunk)
                    if progress_cb:
                        progress_cb("downloading", downloaded, total, remote_ver)

        if cancel_check and cancel_check():
            raise RuntimeError("Chromium installation cancelled.")

        if progress_cb:
            progress_cb("extracting", 0, 0, remote_ver)

        exe_path = safe_extract_chromium_zip(tmp_zip, staging_dir, exe_name=exe_name)
        state = read_updater_state(root)
        state["pending_version"] = remote_ver
        state["pending_exe_size"] = os.path.getsize(exe_path)
        state["last_check"] = time.time()
        write_updater_state(root, state)
        return exe_path
    finally:
        if tmp_zip and os.path.exists(tmp_zip):
            try:
                os.remove(tmp_zip)
            except OSError:
                pass


def apply_pending_chromium_update(
    base_dir: str = None,
    exe_name: str = None,
    sys_platform: str = None,
    strict_sizes: bool = True,
):
    """Atomically promote staging/ -> current/ if a verified Chromium update is
    waiting. Designed to run synchronously at app boot before any downloads or
    browser sessions start. Returns the activated version string or None."""
    root = get_managed_chromium_root(base_dir)
    state = read_updater_state(root)
    pending_ver = (state.get("pending_version") or "").strip()
    if not pending_ver:
        return None

    exe = exe_name or chrome_exe_name(sys_platform)
    staging_dir = os.path.join(root, "staging")
    current_dir = os.path.join(root, "current")
    previous_dir = os.path.join(root, "previous")

    ok, _ = verify_chromium_dir_integrity(
        staging_dir,
        sys_platform=sys_platform,
        expected_exe_size=state.get("pending_exe_size"),
        strict_sizes=strict_sizes,
    )
    if not ok:
        state["pending_version"] = None
        state["pending_exe_size"] = None
        write_updater_state(root, state)
        return None

    if os.path.exists(previous_dir):
        shutil.rmtree(previous_dir, ignore_errors=True)

    moved_current = False
    try:
        if os.path.exists(current_dir):
            os.replace(current_dir, previous_dir)
            moved_current = True
        os.replace(staging_dir, current_dir)
    except OSError as exc:
        logging.warning("Deferred Chromium swap (files busy): %s", exc)
        if moved_current and not os.path.exists(current_dir) and os.path.exists(previous_dir):
            try:
                os.replace(previous_dir, current_dir)
            except OSError:
                pass
        return None

    if os.path.exists(previous_dir):
        shutil.rmtree(previous_dir, ignore_errors=True)

    installed_exe = os.path.join(current_dir, exe)
    state["installed_version"] = pending_ver
    state["installed_exe_size"] = os.path.getsize(installed_exe) if os.path.isfile(installed_exe) else None
    state["pending_version"] = None
    state["pending_exe_size"] = None
    state["last_updated"] = time.time()
    write_updater_state(root, state)
    logging.info("Activated Chromium %s in %s", pending_ver, current_dir)
    return pending_ver


if _HAS_PYQT6:
    class ChromiumInstallWorker(QThread):
        """Interactive first-boot / repair installer thread for Chromium with live progress."""

        progress_changed = pyqtSignal(str, int, int)
        install_succeeded = pyqtSignal(str)
        install_failed = pyqtSignal(str)

        def __init__(self, base_dir: str = None, parent=None):
            super().__init__(parent)
            self.base_dir = base_dir
            self._cancel_event = threading.Event()

        def cancel(self):
            self._cancel_event.set()

        def run(self):
            try:
                root = get_managed_chromium_root(self.base_dir)
                self.progress_changed.emit("Checking latest Stable Chromium build...", 0, 0)
                req = urllib.request.Request(
                    CFT_STABLE_JSON_URL,
                    headers={"User-Agent": "BrassFork-ChromiumUpdater/1.0"},
                )
                with urllib.request.urlopen(req, timeout=20) as resp:
                    payload = json.loads(resp.read().decode("utf-8", "replace"))

                remote_ver, download_url = parse_cft_stable_feed(payload)
                if not remote_ver or not download_url:
                    raise RuntimeError("Could not find a compatible Stable Chromium build.")

                def _on_progress(stage, downloaded, total, ver):
                    if stage == "downloading":
                        if total > 0:
                            pct = min(100, int((downloaded * 100) / total))
                            dl_mb = downloaded / (1024 * 1024)
                            tot_mb = total / (1024 * 1024)
                            self.progress_changed.emit(
                                f"Downloading Chromium {ver} ({dl_mb:.1f} / {tot_mb:.1f} MB)...",
                                pct,
                                100,
                            )
                        else:
                            dl_mb = downloaded / (1024 * 1024)
                            self.progress_changed.emit(
                                f"Downloading Chromium {ver} ({dl_mb:.1f} MB)...",
                                0,
                                0,
                            )
                    elif stage == "extracting":
                        self.progress_changed.emit(
                            f"Extracting and verifying Chromium {ver}...",
                            0,
                            0,
                        )

                download_and_stage_chromium(
                    remote_ver,
                    download_url,
                    root,
                    progress_cb=_on_progress,
                    cancel_check=self._cancel_event.is_set,
                )
                activated = apply_pending_chromium_update(base_dir=self.base_dir)
                if not activated:
                    raise RuntimeError("Downloaded Chromium could not be activated.")
                self.progress_changed.emit(f"Chromium {activated} installed and ready!", 100, 100)
                self.install_succeeded.emit(activated)
            except Exception as exc:
                self.install_failed.emit(str(exc))

    class ChromiumUpdaterThread(QThread):
        """Checks Google Chrome for Testing Stable channel in the background,
        silently downloads/stages newer builds, and swaps immediately only if
        BrassFork has no active downloads or browser sessions."""

        update_applied = pyqtSignal(str)
        update_staged = pyqtSignal(str)
        check_finished = pyqtSignal(bool)

        def __init__(
            self,
            is_busy_fn=None,
            bundled_dir: str = None,
            base_dir: str = None,
            force: bool = False,
            parent=None,
        ):
            super().__init__(parent)
            self.is_busy_fn = is_busy_fn or (lambda: False)
            self.bundled_dir = bundled_dir
            self.base_dir = base_dir
            self.force = force

        def run(self):
            try:
                root = get_managed_chromium_root(self.base_dir)
                state = read_updater_state(root)
                now = time.time()
                last_check = float(state.get("last_check", 0.0) or 0.0)
                if not self.force and (now - last_check < DEFAULT_CHECK_INTERVAL_SECONDS):
                    self.check_finished.emit(False)
                    return

                req = urllib.request.Request(
                    CFT_STABLE_JSON_URL,
                    headers={"User-Agent": "BrassFork-ChromiumUpdater/1.0"},
                )
                with urllib.request.urlopen(req, timeout=15) as resp:
                    payload = json.loads(resp.read().decode("utf-8", "replace"))

                remote_ver, download_url = parse_cft_stable_feed(payload)
                state["last_check"] = now
                write_updater_state(root, state)

                if not remote_ver or not download_url:
                    self.check_finished.emit(False)
                    return

                installed_ver = detect_installed_chromium_version(root, bundled_dir=self.bundled_dir)
                pending_ver = (state.get("pending_version") or "").strip()

                if not is_newer_chrome_version(remote_ver, installed_ver):
                    self.check_finished.emit(False)
                    return

                staging_dir = os.path.join(root, "staging")
                ok_staged, _ = verify_chromium_dir_integrity(
                    staging_dir, expected_exe_size=state.get("pending_exe_size")
                )
                already_staged = (pending_ver == remote_ver and ok_staged)

                if not already_staged:
                    download_and_stage_chromium(remote_ver, download_url, root)

                busy = False
                try:
                    busy = bool(self.is_busy_fn())
                except Exception:
                    busy = True

                if not busy:
                    activated = apply_pending_chromium_update(base_dir=self.base_dir)
                    if activated:
                        self.update_applied.emit(activated)
                        self.check_finished.emit(True)
                        return

                logging.info(
                    "Chromium %s staged silently; will activate on next launch.",
                    remote_ver,
                )
                self.update_staged.emit(remote_ver)
                self.check_finished.emit(True)

            except Exception as exc:
                logging.warning("Background Chromium update check skipped/failed: %s", exc)
                self.check_finished.emit(False)
