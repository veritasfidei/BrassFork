"""GitHub Releases update checker and silent background downloader for BrassFork."""

import json
import logging
import os
import re
import sys
import tempfile
import time
import urllib.error
import urllib.request

try:
    from PyQt6.QtCore import QThread, pyqtSignal
    _HAS_PYQT6 = True
except ImportError:
    _HAS_PYQT6 = False


_VERSION_PATTERN = re.compile(r"^v?(\d+(?:\.\d+)*)(.*)$", re.IGNORECASE)


def version_key(version: str):
    """Parse dotted numeric version strings (e.g. v1.0.2, v1.0.2.1, v1.1.0)
    into a comparable tuple padded to 4 numeric segments."""
    if not version:
        return None
    match = _VERSION_PATTERN.fullmatch(version.strip())
    if not match:
        return None
    nums_str, suffix = match.groups()
    parts = [int(x) for x in nums_str.split(".")]
    while len(parts) < 4:
        parts.append(0)
    return tuple(parts), bool(suffix.strip()), suffix.strip().casefold()


def is_newer_version(latest_version: str, current_version: str) -> bool:
    latest_key = version_key(latest_version)
    current_key = version_key(current_version)
    return latest_key is not None and current_key is not None and latest_key > current_key



ALLOWED_UPDATE_HOSTS = frozenset({
    "github.com",
    "objects.githubusercontent.com",
    "release-assets.githubusercontent.com",
    "github-releases.githubusercontent.com",
})


def is_allowed_update_url(url: str) -> bool:
    """Return True iff url is HTTPS on an official GitHub release host."""
    if not isinstance(url, str) or not url.strip():
        return False
    try:
        import urllib.parse
        parsed = urllib.parse.urlparse(url.strip())
    except Exception:
        return False
    if parsed.scheme.lower() != "https":
        return False
    if parsed.username or parsed.password:
        return False
    host = (parsed.hostname or "").lower()
    return host in ALLOWED_UPDATE_HOSTS


def select_release_asset(assets: list):
    """Pick the best BrassFork Windows release asset from GitHub Releases API.

    Priority:
      1. BrassFork Setup installer (.exe)
      2. Any Windows .exe installer
      3. BrassFork portable archive (.zip)
      4. Any .zip archive
    Returns (asset_name, download_url) or (None, None).
    """
    if not assets:
        return None, None

    exes = []
    zips = []
    for asset in assets:
        name = (asset.get("name") or "").strip()
        url = (asset.get("browser_download_url") or "").strip()
        if not name or not url:
            continue
        low = name.lower()
        if low.endswith(".exe"):
            exes.append((name, url))
        elif low.endswith(".zip"):
            zips.append((name, url))

    # 1. BrassFork Setup.exe
    for name, url in exes:
        low = name.lower()
        if "brassfork" in low and "setup" in low:
            return name, url
    # 2. Any BrassFork .exe or generic Setup .exe
    for name, url in exes:
        if "brassfork" in name.lower() or "setup" in name.lower():
            return name, url
    if exes:
        return exes[0]

    # 3. BrassFork .zip fallback
    for name, url in zips:
        if "brassfork" in name.lower():
            return name, url
    if zips:
        return zips[0]

    return None, None


if _HAS_PYQT6:
    class UpdateCheckerThread(QThread):
        update_available = pyqtSignal(str, str, str)  # version, changelog, download_url
        no_update_found = pyqtSignal()
        error_checking = pyqtSignal(str)
        check_finished = pyqtSignal(float)

        def __init__(self, current_version, repo, settings_path, force=False, respect_cooldown=True):
            super().__init__()
            self.current_version = current_version
            self.repo = repo
            self.settings_path = settings_path
            self.force = force
            self.respect_cooldown = respect_cooldown

        def _read_last_check(self):
            try:
                if os.path.exists(self.settings_path):
                    with open(self.settings_path, "r", encoding="utf-8") as f:
                        return float(json.load(f).get("last_update_check", 0.0))
            except Exception:
                pass
            return 0.0

        def _write_last_check(self, timestamp):
            data = {}
            try:
                if os.path.exists(self.settings_path):
                    with open(self.settings_path, "r", encoding="utf-8") as f:
                        data = json.load(f)
            except Exception:
                pass
            data["last_update_check"] = timestamp
            try:
                with open(self.settings_path, "w", encoding="utf-8") as f:
                    json.dump(data, f, indent=4)
            except Exception:
                pass

        def run(self):
            try:
                if sys.platform != "win32" or (not hasattr(sys, "frozen") and not self.force):
                    return

                now = time.time()
                last_check = self._read_last_check()
                if not self.force and self.respect_cooldown and (now - last_check < 86400):
                    return

                headers = {
                    "User-Agent": f"BrassFork-Updater/{self.current_version}",
                    "Accept": "application/vnd.github+json",
                }
                data = None
                try:
                    req = urllib.request.Request(
                        f"https://api.github.com/repos/{self.repo}/releases/latest",
                        headers=headers,
                    )
                    with urllib.request.urlopen(req, timeout=15) as res:
                        data = json.loads(res.read().decode("utf-8", "replace"))
                except urllib.error.HTTPError as http_err:
                    if http_err.code == 404:
                        # GitHub returns 404 on /releases/latest when no stable release is published yet.
                        # Fall back to /releases (which also lists pre-releases); if none exist, treat as up-to-date.
                        try:
                            req_all = urllib.request.Request(
                                f"https://api.github.com/repos/{self.repo}/releases?per_page=5",
                                headers=headers,
                            )
                            with urllib.request.urlopen(req_all, timeout=15) as res_all:
                                rels = json.loads(res_all.read().decode("utf-8", "replace"))
                            if isinstance(rels, list):
                                published = [r for r in rels if not r.get("draft")]
                                if published:
                                    data = published[0]
                        except urllib.error.HTTPError as http_err2:
                            if http_err2.code != 404:
                                raise
                    else:
                        raise

                if not data:
                    if self.force:
                        self.no_update_found.emit()
                    self._write_last_check(now)
                    self.check_finished.emit(now)
                    return

                latest_version = (data.get("tag_name") or "").strip()
                if latest_version and is_newer_version(latest_version, self.current_version):
                    _, download_url = select_release_asset(data.get("assets", []))
                    if download_url:
                        self.update_available.emit(
                            latest_version,
                            data.get("body") or "No release notes provided.",
                            download_url,
                        )
                        self._write_last_check(now)
                        self.check_finished.emit(now)
                        return

                if self.force:
                    self.no_update_found.emit()

                self._write_last_check(now)
                self.check_finished.emit(now)

            except Exception as exc:
                now = time.time()
                self._write_last_check(now)
                self.check_finished.emit(now)
                if self.force:
                    self.error_checking.emit(str(exc))

    class SilentUpdateDownloader(QThread):
        """Silently downloads a BrassFork release installer/archive in the
        background without cluttering the user's download queue."""

        download_finished = pyqtSignal(str, str)  # version, local_filepath
        download_failed = pyqtSignal(str, str)    # version, error_message

        def __init__(self, version: str, download_url: str, parent=None):
            super().__init__(parent)
            self.version = version
            self.download_url = download_url

        def run(self):
            dest_path = None
            try:
                update_dir = os.path.join(tempfile.gettempdir(), "BrassFork_Update")
                os.makedirs(update_dir, exist_ok=True)
                raw_name = os.path.basename(self.download_url.split("?", 1)[0]) or f"BrassFork-{self.version}-Setup.exe"
                safe_name = re.sub(r'[<>:"/\\|?*]', "_", raw_name)
                dest_path = os.path.join(update_dir, safe_name)

                if not is_allowed_update_url(self.download_url):
                    raise RuntimeError("Blocked untrusted update download URL.")

                class _SafeUpdateRedirect(urllib.request.HTTPRedirectHandler):
                    def redirect_request(self, req, fp, code, msg, headers, newurl):
                        if not is_allowed_update_url(newurl):
                            raise RuntimeError(f"Blocked redirect to untrusted update host: {newurl}")
                        return super().redirect_request(req, fp, code, msg, headers, newurl)

                opener = urllib.request.build_opener(_SafeUpdateRedirect())
                req = urllib.request.Request(
                    self.download_url,
                    headers={"User-Agent": f"BrassFork-Updater/{self.version}"},
                )
                tmp_path = dest_path + ".tmp"
                written = 0
                expected_len = None
                try:
                    with opener.open(req, timeout=120) as resp:
                        if not is_allowed_update_url(resp.geturl()):
                            raise RuntimeError("Blocked untrusted final update URL.")
                        cl = resp.headers.get("Content-Length")
                        if cl and cl.strip().isdigit():
                            expected_len = int(cl.strip())
                        with open(tmp_path, "wb") as out:
                            while True:
                                chunk = resp.read(65536)
                                if not chunk:
                                    break
                                out.write(chunk)
                                written += len(chunk)
                    if written <= 0:
                        raise RuntimeError("Downloaded update file is empty.")
                    if expected_len is not None and written != expected_len:
                        raise RuntimeError(
                            f"Truncated update download ({written} of {expected_len} bytes)."
                        )
                    os.replace(tmp_path, dest_path)
                except Exception:
                    if os.path.exists(tmp_path):
                        try:
                            os.remove(tmp_path)
                        except OSError:
                            pass
                    raise

                self.download_finished.emit(self.version, dest_path)
            except Exception as exc:
                logging.error("Silent update download failed (%s): %s", self.version, exc)
                if dest_path and os.path.exists(dest_path):
                    try:
                        os.remove(dest_path)
                    except OSError:
                        pass
                self.download_failed.emit(self.version, str(exc))
