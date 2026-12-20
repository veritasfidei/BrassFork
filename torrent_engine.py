"""Dedicated libtorrent session worker with security hardening, fastresume, and graceful shutdown.

Runs a single libtorrent session lazily in a background daemon thread so BrassFork
incurs zero overhead when only HTTP downloads are used. Enforces VPN network
interface binding, MSE/PE transport encryption, anonymous mode, proxy DNS-leak
prevention, connection/rate caps, strict torrent metadata path sanitization, and
atomic `.fastresume` persistence under `%LOCALAPPDATA%\\BrassFork\\torrent_state`.
"""

from __future__ import annotations

import logging
import os
import re
import socket
import subprocess
import sys
import threading
import time
from typing import Any, Dict, Iterable, List, Optional, Tuple

import libtorrent_installer


_WIN_RESERVED_NAMES = frozenset(
    {
        "CON", "PRN", "AUX", "NUL",
        *(f"COM{i}" for i in range(1, 10)),
        *(f"LPT{i}" for i in range(1, 10)),
    }
)


def default_torrent_settings() -> Dict[str, Any]:
    """Return hardened default BitTorrent security, privacy, and rate settings."""
    return {
        "bind_interface": "",           # "" = Any Network; otherwise adapter name or IP
        "listen_port": 6881,            # 0 = random ephemeral port
        "encryption_mode": "required",  # "required" | "preferred" | "allowed"
        "anonymous_mode": True,
        "enable_dht": True,
        "enable_pex": True,
        "enable_lsd": False,
        "enable_upnp": False,
        "proxy_type": "none",           # "none" | "socks5" | "socks5_pw" | "http" | "http_pw"
        "proxy_host": "",
        "proxy_port": 1080,
        "proxy_username": "",
        "proxy_password": "",
        "proxy_hostnames": True,
        "proxy_peer_connections": True,
        "proxy_tracker_connections": True,
        "max_connections": 200,
        "upload_limit_mb_s": 0.0,       # 0.0 = unlimited
        "seed_ratio_limit": 0.0,        # 0.0 = stop seeding immediately after completion
    }


def list_network_interfaces() -> List[Tuple[str, str]]:
    """Return available network adapters as [(adapter_name, ipv4_or_empty), ...].

    Uses OS-native tools/APIs with zero third-party dependencies.
    """
    results: List[Tuple[str, str]] = []
    if sys.platform == "win32":
        try:
            proc = subprocess.run(
                ["ipconfig"],
                capture_output=True,
                text=True,
                timeout=3,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            current_name = None
            current_ip = ""
            for raw_line in proc.stdout.splitlines():
                line = raw_line.rstrip()
                if line and not line.startswith(" ") and line.endswith(":"):
                    if current_name:
                        results.append((current_name, current_ip))
                    # Strip leading "Ethernet adapter " / "Wireless LAN adapter " / "Unknown adapter "
                    header = line[:-1].strip()
                    header = re.sub(
                        r"^(?:Ethernet|Wireless LAN|Unknown|Tunnel|PPP)\s+adapter\s+",
                        "",
                        header,
                        flags=re.IGNORECASE,
                    ).strip()
                    current_name = header
                    current_ip = ""
                elif current_name and "IPv4" in line and ":" in line:
                    ip_val = line.split(":", 1)[1].strip()
                    ip_val = re.sub(r"\(.*?\)", "", ip_val).strip()
                    if ip_val and not current_ip:
                        current_ip = ip_val
            if current_name:
                results.append((current_name, current_ip))
        except Exception as exc:
            logging.debug("Failed enumerating Windows network adapters: %s", exc)
    else:
        try:
            for _, name in socket.if_nameindex():
                if name != "lo":
                    results.append((name, ""))
        except Exception:
            pass
    return results


def validate_torrent_relative_path(rel_path: str, save_dir: str) -> str:
    """Validate a single file path from torrent metadata against traversal and Windows hazards.

    Raises ValueError on any unsafe path; returns normalized absolute destination path.
    """
    if not rel_path or not isinstance(rel_path, str):
        raise ValueError("Empty torrent file path.")
    if "\x00" in rel_path:
        raise ValueError("Null byte detected in torrent file path.")

    # Reject absolute paths, UNC paths, and drive-prefixed paths
    stripped = rel_path.strip()
    if stripped.startswith(("/", "\\")) or re.match(r"^[A-Za-z]:", stripped):
        raise ValueError(f"Blocked absolute or drive-prefixed torrent path: {rel_path!r}")

    # Normalize separators and inspect every path component
    parts = [p for p in re.split(r"[\\/]+", rel_path) if p != ""]
    if not parts:
        raise ValueError(f"Invalid empty torrent path: {rel_path!r}")

    for part in parts:
        if part in (".", ".."):
            raise ValueError(f"Blocked path traversal in torrent metadata: {rel_path!r}")
        if ":" in part:
            raise ValueError(f"Blocked NTFS alternate data stream / colon in path: {rel_path!r}")
        if part.endswith(" ") or part.endswith("."):
            raise ValueError(f"Blocked trailing dot/space in Windows filename: {rel_path!r}")
        stem = part.split(".", 1)[0].upper()
        if stem in _WIN_RESERVED_NAMES:
            raise ValueError(f"Blocked reserved Windows device name in torrent path: {rel_path!r}")

    base_abs = os.path.abspath(save_dir)
    target_abs = os.path.abspath(os.path.join(base_abs, *parts))
    if os.path.commonpath([base_abs, target_abs]) != base_abs:
        raise ValueError(f"Blocked path escape outside save directory: {rel_path!r}")
    return target_abs


def validate_torrent_info_paths(torrent_info: Any, save_dir: str) -> None:
    """Validate every file path (and reject symlinks) in a libtorrent torrent_info object."""
    if torrent_info is None:
        return
    files = torrent_info.files() if hasattr(torrent_info, "files") else None
    if files is None:
        return
    num_files = files.num_files() if hasattr(files, "num_files") else 0
    for idx in range(num_files):
        rel_path = files.file_path(idx)
        validate_torrent_relative_path(rel_path, save_dir)
        # Reject symlink entries inside torrent metadata
        if hasattr(files, "file_flags"):
            flags = files.file_flags(idx)
            flag_symlink = getattr(files, "flag_symlink", 0)
            if flag_symlink and (flags & flag_symlink):
                raise ValueError(f"Blocked symlink entry in torrent metadata: {rel_path!r}")


def build_libtorrent_settings_pack(
    config: Optional[Dict[str, Any]] = None,
    lt_module: Optional[Any] = None,
    download_limit_mb_s: float = 0.0,
) -> Dict[str, Any]:
    """Translate BrassFork's BitTorrent config into a hardened libtorrent settings_pack dict."""
    cfg = default_torrent_settings()
    if config:
        cfg.update(config)

    # Alert mask
    alert_mask = 0
    if lt_module is not None and hasattr(lt_module, "alert") and hasattr(lt_module.alert, "category_t"):
        cat = lt_module.alert.category_t
        alert_mask = (
            getattr(cat, "status_notification", 0)
            | getattr(cat, "storage_notification", 0)
            | getattr(cat, "error_notification", 0)
        )

    # Encryption policy (MSE/PE)
    enc_pol = getattr(lt_module, "enc_policy", None)
    enc_lvl = getattr(lt_module, "enc_level", None)
    pol_forced = getattr(enc_pol, "forced", 0)
    pol_enabled = getattr(enc_pol, "enabled", 1)
    lvl_rc4 = getattr(enc_lvl, "rc4", 2)
    lvl_both = getattr(enc_lvl, "both", 3)

    mode = str(cfg.get("encryption_mode", "required")).lower()
    if mode == "required":
        in_enc, out_enc, allowed_lvl, prefer_rc4 = pol_forced, pol_forced, lvl_rc4, True
    elif mode == "preferred":
        in_enc, out_enc, allowed_lvl, prefer_rc4 = pol_enabled, pol_enabled, lvl_both, True
    else:
        in_enc, out_enc, allowed_lvl, prefer_rc4 = pol_enabled, pol_enabled, lvl_both, False

    # VPN network interface binding (kill-switch)
    bind_iface = str(cfg.get("bind_interface", "") or "").strip()
    port = max(0, min(65535, int(cfg.get("listen_port", 6881) or 0)))
    if bind_iface:
        listen_ifaces = f"{bind_iface}:{port}"
        outgoing_ifaces = bind_iface
        enable_upnp = False
        enable_natpmp = False
    else:
        listen_ifaces = f"0.0.0.0:{port},[::]:{port}"
        outgoing_ifaces = ""
        enable_upnp = bool(cfg.get("enable_upnp", False))
        enable_natpmp = bool(cfg.get("enable_upnp", False))

    anon = bool(cfg.get("anonymous_mode", True))
    max_conns = max(10, min(2000, int(cfg.get("max_connections", 200) or 200)))
    dl_rate = int(max(0.0, float(download_limit_mb_s or 0.0)) * 1024 * 1024)
    ul_rate = int(max(0.0, float(cfg.get("upload_limit_mb_s", 0.0) or 0.0)) * 1024 * 1024)

    pack: Dict[str, Any] = {
        "alert_mask": alert_mask,
        "listen_interfaces": listen_ifaces,
        "outgoing_interfaces": outgoing_ifaces,
        "anonymous_mode": anon,
        "user_agent": "" if anon else "BrassFork",
        "enable_dht": bool(cfg.get("enable_dht", True)),
        "enable_lsd": bool(cfg.get("enable_lsd", False)),
        "enable_upnp": enable_upnp,
        "enable_natpmp": enable_natpmp,
        "in_enc_policy": in_enc,
        "out_enc_policy": out_enc,
        "allowed_enc_level": allowed_lvl,
        "prefer_rc4": prefer_rc4,
        "connections_limit": max_conns,
        "download_rate_limit": dl_rate,
        "upload_rate_limit": ul_rate,
    }

    # Proxy configuration (DNS leak prevention enabled by default)
    proxy_enum = getattr(lt_module, "proxy_type_t", None)
    proxy_map = {
        "none": getattr(proxy_enum, "none", 0),
        "socks4": getattr(proxy_enum, "socks4", 1),
        "socks5": getattr(proxy_enum, "socks5", 2),
        "socks5_pw": getattr(proxy_enum, "socks5_pw", 3),
        "http": getattr(proxy_enum, "http", 4),
        "http_pw": getattr(proxy_enum, "http_pw", 5),
    }
    p_type_key = str(cfg.get("proxy_type", "none") or "none").lower()
    p_host = str(cfg.get("proxy_host", "") or "").strip()
    if p_type_key != "none" and p_host:
        pack["proxy_type"] = proxy_map.get(p_type_key, proxy_map["none"])
        pack["proxy_hostname"] = p_host
        pack["proxy_port"] = max(1, min(65535, int(cfg.get("proxy_port", 1080) or 1080)))
        pack["proxy_username"] = str(cfg.get("proxy_username", "") or "")
        pack["proxy_password"] = str(cfg.get("proxy_password", "") or "")
        pack["proxy_hostnames"] = bool(cfg.get("proxy_hostnames", True))
        pack["proxy_peer_connections"] = bool(cfg.get("proxy_peer_connections", True))
        pack["proxy_tracker_connections"] = bool(cfg.get("proxy_tracker_connections", True))
    else:
        pack["proxy_type"] = proxy_map["none"]
        pack["proxy_hostname"] = ""
        pack["proxy_port"] = 0

    return pack


def get_torrent_state_dir(override_dir: Optional[str] = None) -> str:
    """Return the user-writable folder storing `.fastresume` state files."""
    if override_dir:
        return os.path.abspath(override_dir)
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
        return os.path.join(base, "BrassFork", "torrent_state")
    return os.path.join(os.path.expanduser("~"), ".local", "share", "BrassFork", "torrent_state")


def _safe_uid_filename(uid: str) -> str:
    cleaned = "".join(ch for ch in (uid or "") if ch.isalnum() or ch in ("-", "_"))
    return cleaned or "unknown"


def _atomic_write_bytes(path: str, payload: bytes) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp_path = f"{path}.tmp"
    with open(tmp_path, "wb") as fh:
        fh.write(payload)
    os.replace(tmp_path, path)


def _format_info_hash(handle_or_status: Any) -> str:
    try:
        ih = getattr(handle_or_status, "info_hashes", None)
        if ih is not None:
            if callable(ih):
                ih = ih()
            if hasattr(ih, "has_v2") and ih.has_v2() and hasattr(ih, "v2"):
                return str(ih.v2)
            if hasattr(ih, "has_v1") and ih.has_v1() and hasattr(ih, "v1"):
                return str(ih.v1)
        ih1 = getattr(handle_or_status, "info_hash", None)
        if ih1 is not None:
            return str(ih1() if callable(ih1) else ih1)
    except Exception:
        pass
    return ""


class TorrentEngine:
    """Thread-safe wrapper around a single hardened libtorrent session."""

    PERIODIC_RESUME_INTERVAL_SEC = 60.0
    ALERT_POLL_INTERVAL_SEC = 0.25

    def __init__(
        self,
        state_dir: Optional[str] = None,
        lt_module: Optional[Any] = None,
        torrent_config: Optional[Dict[str, Any]] = None,
    ):
        self.state_dir = get_torrent_state_dir(state_dir)
        self._lt_override = lt_module
        self._lt: Optional[Any] = None
        self._session: Optional[Any] = None
        self._lock = threading.RLock()
        self._handles: Dict[str, Any] = {}          # task.uid -> torrent_handle
        self._tasks_by_uid: Dict[str, Any] = {}     # task.uid -> DownloadTask
        self._uid_by_handle_key: Dict[str, str] = {}
        self._bandwidth_limit_mb_s: float = 0.0
        self._torrent_config: Dict[str, Any] = default_torrent_settings()
        if torrent_config:
            self._torrent_config.update(torrent_config)

        self._stop_event = threading.Event()
        self._worker_thread: Optional[threading.Thread] = None
        self._last_periodic_resume = time.monotonic()

    def _load_libtorrent(self) -> Any:
        if self._lt is not None:
            return self._lt
        if self._lt_override is not None:
            self._lt = self._lt_override
            return self._lt
        libtorrent_installer.activate_installed_libtorrent()
        import libtorrent as lt
        self._lt = lt
        return lt

    def _resume_file_path(self, uid: str) -> str:
        return os.path.join(self.state_dir, f"{_safe_uid_filename(uid)}.fastresume")

    def _handle_key(self, handle: Any) -> str:
        ih = _format_info_hash(handle)
        return ih if ih else str(id(handle))

    def ensure_started(self) -> bool:
        """Lazily initialize the hardened libtorrent session and background alert thread."""
        with self._lock:
            if self._session is not None:
                return True
            lt = self._load_libtorrent()
            os.makedirs(self.state_dir, exist_ok=True)
            pack = build_libtorrent_settings_pack(
                config=self._torrent_config,
                lt_module=lt,
                download_limit_mb_s=self._bandwidth_limit_mb_s,
            )
            self._session = lt.session(pack)
            self._stop_event.clear()
            self._worker_thread = threading.Thread(
                target=self._session_loop,
                name="BrassFork-TorrentSession",
                daemon=True,
            )
            self._worker_thread.start()
            return True

    def is_running(self) -> bool:
        with self._lock:
            return self._session is not None and not self._stop_event.is_set()

    def update_torrent_config(self, config: Dict[str, Any]) -> None:
        """Update BrassFork's BitTorrent security/privacy config and apply live."""
        with self._lock:
            self._torrent_config.update(config or {})
            if self._session is not None and self._lt is not None:
                pack = build_libtorrent_settings_pack(
                    config=self._torrent_config,
                    lt_module=self._lt,
                    download_limit_mb_s=self._bandwidth_limit_mb_s,
                )
                self._session.apply_settings(pack)

    def apply_bandwidth_limit(self, limit_mb_s: float) -> None:
        """Apply global download rate cap in MB/s (0 = unlimited)."""
        cap_mb = max(0.0, float(limit_mb_s or 0.0))
        rate_bps = int(cap_mb * 1024 * 1024) if cap_mb > 0 else 0
        with self._lock:
            self._bandwidth_limit_mb_s = cap_mb
            if self._session is not None:
                self._session.apply_settings({"download_rate_limit": rate_bps})

    def _build_add_params(self, lt: Any, task: Any) -> Any:
        save_dir = getattr(task, "save_dir", "") or getattr(task, "base_save_dir", ".")
        resume_path = self._resume_file_path(task.uid)
        atp = None

        if os.path.isfile(resume_path) and hasattr(lt, "read_resume_data"):
            try:
                with open(resume_path, "rb") as fh:
                    atp = lt.read_resume_data(fh.read())
            except Exception as exc:
                logging.warning("Ignoring corrupt fastresume for %s: %s", task.uid, exc)
                atp = None

        if atp is None:
            link = (getattr(task, "link", "") or "").strip()
            if link.lower().startswith("magnet:?"):
                atp = lt.parse_magnet_uri(link)
            else:
                ti = lt.torrent_info(link)
                validate_torrent_info_paths(ti, save_dir)
                atp = lt.add_torrent_params()
                atp.ti = ti
        elif getattr(atp, "ti", None) is not None:
            validate_torrent_info_paths(atp.ti, save_dir)

        os.makedirs(save_dir, exist_ok=True)
        atp.save_path = save_dir

        # Respect PEX disable flag if configured
        if not self._torrent_config.get("enable_pex", True):
            tflags = getattr(lt, "torrent_flags", None)
            disable_pex = getattr(tflags, "disable_pex", 0)
            if disable_pex and hasattr(atp, "flags"):
                try:
                    atp.flags |= disable_pex
                except Exception:
                    pass

        selected = getattr(task, "selected_files", None)
        if selected is not None and getattr(atp, "ti", None) is not None:
            try:
                num_files = atp.ti.num_files()
                selected_set = set(selected)
                atp.file_priorities = [4 if i in selected_set else 0 for i in range(num_files)]
            except Exception:
                pass

        return atp

    def start_task(self, task: Any) -> bool:
        """Add or resume a torrent task inside the shared hardened libtorrent session."""
        try:
            self.ensure_started()
        except Exception as exc:
            task.status = "Error"
            task.error_message = f"Failed to start BitTorrent session: {exc}"
            return False

        with self._lock:
            uid = getattr(task, "uid", "")
            self._tasks_by_uid[uid] = task

            existing = self._handles.get(uid)
            if existing is not None and existing.is_valid():
                try:
                    existing.resume()
                    task.status = "Downloading"
                    return True
                except Exception as exc:
                    task.status = "Error"
                    task.error_message = str(exc)
                    return False

            try:
                atp = self._build_add_params(self._lt, task)
                handle = self._session.add_torrent(atp)
                self._handles[uid] = handle
                self._uid_by_handle_key[self._handle_key(handle)] = uid
                ih = _format_info_hash(handle)
                if ih:
                    task.info_hash = ih
                link = (getattr(task, "link", "") or "").strip().lower()
                task.status = "Fetching Metadata..." if link.startswith("magnet:?") else "Downloading"
                return True
            except Exception as exc:
                task.status = "Error"
                task.error_message = str(exc)
                return False

    def pause_task(self, task: Any) -> None:
        with self._lock:
            handle = self._handles.get(getattr(task, "uid", ""))
            if handle is not None and handle.is_valid():
                try:
                    handle.pause()
                    self._request_resume_save(handle)
                except Exception as exc:
                    logging.warning("Error pausing torrent %s: %s", task.uid, exc)

    def cancel_task(self, task: Any) -> None:
        self.remove_task(task, delete_files=False)

    def remove_task(self, task: Any, delete_files: bool = False) -> None:
        uid = getattr(task, "uid", "")
        with self._lock:
            handle = self._handles.pop(uid, None)
            self._tasks_by_uid.pop(uid, None)
            if handle is not None:
                self._uid_by_handle_key.pop(self._handle_key(handle), None)
                if self._session is not None and handle.is_valid():
                    try:
                        if delete_files and hasattr(self._lt, "session") and hasattr(self._lt.session, "delete_files"):
                            self._session.remove_torrent(handle, self._lt.session.delete_files)
                        else:
                            self._session.remove_torrent(handle)
                    except Exception as exc:
                        logging.warning("Error removing torrent %s: %s", uid, exc)

        resume_path = self._resume_file_path(uid)
        try:
            if os.path.exists(resume_path):
                os.remove(resume_path)
        except Exception:
            pass

    def _request_resume_save(self, handle: Any) -> bool:
        try:
            if not handle.is_valid():
                return False
            flags = 0
            if hasattr(self._lt, "save_resume_flags_t"):
                flags = getattr(self._lt.save_resume_flags_t, "flush_disk_cache", 0)
            if flags:
                handle.save_resume_data(flags)
            else:
                handle.save_resume_data()
            return True
        except Exception:
            return False

    def _write_resume_alert(self, alert: Any) -> None:
        try:
            handle = getattr(alert, "handle", None)
            uid = self._resolve_uid_for_handle(handle)
            if not uid:
                return
            params = getattr(alert, "params", None)
            if params is None:
                return
            if hasattr(self._lt, "write_resume_data_buf"):
                raw = bytes(self._lt.write_resume_data_buf(params))
            else:
                raw = bytes(self._lt.bencode(self._lt.write_resume_data(params)))
            _atomic_write_bytes(self._resume_file_path(uid), raw)
        except Exception as exc:
            logging.warning("Failed writing fastresume data: %s", exc)

    def _resolve_uid_for_handle(self, handle: Any) -> Optional[str]:
        if handle is None:
            return None
        key = self._handle_key(handle)
        uid = self._uid_by_handle_key.get(key)
        if uid:
            return uid
        for cand_uid, cand_handle in self._handles.items():
            if cand_handle == handle:
                return cand_uid
        return None

    def _check_seeding_limit(self, task: Any, handle: Any) -> bool:
        """Pause and complete handle when seeding ratio limit is reached. Returns True if stopped."""
        limit = max(0.0, float(self._torrent_config.get("seed_ratio_limit", 0.0) or 0.0))
        if limit == 0.0 or task.ratio >= limit:
            try:
                if handle is not None and handle.is_valid():
                    handle.pause()
                    self._request_resume_save(handle)
            except Exception:
                pass
            task.progress = 100.0
            task.speed = 0.0
            task.upload_speed = 0.0
            if task.status not in ("Completed ✓", "Extracted", "Extracting..."):
                task.status = "Completed"
            return True
        return False

    def _drain_alerts_once(self) -> int:
        """Process pending libtorrent alerts. Returns count of resume responses handled."""
        resume_events = 0
        with self._lock:
            if self._session is None:
                return 0
            alerts = self._session.pop_alerts()
            for alert in alerts:
                cls_name = type(alert).__name__
                if cls_name == "save_resume_data_alert":
                    self._write_resume_alert(alert)
                    resume_events += 1
                elif cls_name == "save_resume_data_failed_alert":
                    resume_events += 1
                elif cls_name == "metadata_received_alert":
                    handle = getattr(alert, "handle", None)
                    uid = self._resolve_uid_for_handle(handle)
                    task = self._tasks_by_uid.get(uid) if uid else None
                    if task is not None and handle is not None and handle.is_valid():
                        try:
                            ti = handle.torrent_file() if hasattr(handle, "torrent_file") else None
                            save_dir = getattr(task, "save_dir", "") or getattr(task, "base_save_dir", ".")
                            validate_torrent_info_paths(ti, save_dir)
                            if ti is not None:
                                if ti.name():
                                    task.filename = ti.name()
                                task.total_bytes = int(ti.total_size())
                            ih = _format_info_hash(handle)
                            if ih:
                                task.info_hash = ih
                            self._request_resume_save(handle)
                        except ValueError as sec_exc:
                            # Immediately quarantine and remove malicious magnet metadata
                            logging.error("Security block on torrent %s: %s", uid, sec_exc)
                            task.status = "Error"
                            task.error_message = f"Security check failed: {sec_exc}"
                            self.remove_task(task, delete_files=False)
                        except Exception:
                            pass
                elif cls_name == "torrent_finished_alert":
                    handle = getattr(alert, "handle", None)
                    uid = self._resolve_uid_for_handle(handle)
                    task = self._tasks_by_uid.get(uid) if uid else None
                    if task is not None:
                        if not self._check_seeding_limit(task, handle):
                            task.progress = 100.0
                            task.speed = 0.0
                            task.status = "Seeding"
                    if handle is not None:
                        self._request_resume_save(handle)
                elif cls_name == "torrent_error_alert":
                    handle = getattr(alert, "handle", None)
                    uid = self._resolve_uid_for_handle(handle)
                    task = self._tasks_by_uid.get(uid) if uid else None
                    if task is not None:
                        task.status = "Error"
                        task.error_message = str(getattr(alert, "error", "Torrent error"))
        return resume_events

    def _session_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                self._drain_alerts_once()
                now = time.monotonic()
                if now - self._last_periodic_resume >= self.PERIODIC_RESUME_INTERVAL_SEC:
                    self._last_periodic_resume = now
                    with self._lock:
                        for handle in list(self._handles.values()):
                            if handle.is_valid():
                                st = handle.status()
                                if getattr(st, "need_save_resume", True):
                                    self._request_resume_save(handle)
            except Exception as exc:
                logging.warning("Torrent session loop error: %s", exc)
            self._stop_event.wait(self.ALERT_POLL_INTERVAL_SEC)

    def poll_tasks(self, tasks: Iterable[Any]) -> None:
        """Snapshot live libtorrent handle stats onto BrassFork DownloadTask objects."""
        with self._lock:
            if self._session is None:
                return
            for task in tasks:
                uid = getattr(task, "uid", "")
                handle = self._handles.get(uid)
                if handle is None or not handle.is_valid():
                    continue
                try:
                    st = handle.status()
                    task.progress = round(float(getattr(st, "progress", 0.0)) * 100.0, 2)
                    dl_bps = float(getattr(st, "download_payload_rate", getattr(st, "download_rate", 0.0)))
                    ul_bps = float(getattr(st, "upload_payload_rate", getattr(st, "upload_rate", 0.0)))
                    task.speed = dl_bps / (1024.0 * 1024.0)
                    task.upload_speed = ul_bps / (1024.0 * 1024.0)
                    task.downloaded_bytes = int(getattr(st, "total_wanted_done", getattr(st, "total_done", 0)))
                    total_wanted = int(getattr(st, "total_wanted", 0))
                    if total_wanted > 0:
                        task.total_bytes = total_wanted
                    task.peers = int(getattr(st, "num_peers", 0))
                    task.seeds = int(getattr(st, "num_seeds", 0))
                    all_dl = max(1, int(getattr(st, "all_time_download", task.downloaded_bytes) or 0))
                    all_ul = int(getattr(st, "all_time_upload", 0) or 0)
                    task.ratio = round(all_ul / all_dl, 3) if task.downloaded_bytes > 0 else 0.0

                    ih = _format_info_hash(st)
                    if ih:
                        task.info_hash = ih

                    name = getattr(st, "name", "")
                    if name and (not task.filename or task.filename.startswith("magnet:")):
                        task.filename = name

                    if getattr(st, "paused", False):
                        if task.status not in ("Cancelled", "Error", "Completed", "Completed ✓", "Extracted"):
                            task.status = "Paused"
                    elif getattr(st, "is_seeding", False) or task.progress >= 100.0:
                        if not self._check_seeding_limit(task, handle):
                            task.progress = 100.0
                            task.speed = 0.0
                            task.status = "Seeding"
                    elif not getattr(st, "has_metadata", True):
                        task.status = "Fetching Metadata..."
                    else:
                        task.status = "Downloading"
                except Exception as exc:
                    logging.debug("Failed polling torrent %s: %s", uid, exc)

    def get_aggregate_download_bps(self) -> float:
        with self._lock:
            if self._session is None:
                return 0.0
            total = 0.0
            for handle in self._handles.values():
                if handle.is_valid():
                    try:
                        st = handle.status()
                        total += float(getattr(st, "download_payload_rate", getattr(st, "download_rate", 0.0)))
                    except Exception:
                        pass
            return max(0.0, total)

    def shutdown(self, timeout_sec: float = 5.0) -> None:
        """Pause session, flush all fastresume files atomically, and stop worker cleanly."""
        self._stop_event.set()
        worker = self._worker_thread
        if worker is not None and worker.is_alive() and worker is not threading.current_thread():
            worker.join(timeout=2.0)

        with self._lock:
            if self._session is None:
                return
            try:
                self._session.pause()
            except Exception:
                pass

            outstanding = 0
            for handle in list(self._handles.values()):
                if self._request_resume_save(handle):
                    outstanding += 1

        deadline = time.monotonic() + max(0.2, float(timeout_sec))
        while outstanding > 0 and time.monotonic() < deadline:
            handled = self._drain_alerts_once()
            outstanding -= handled
            if outstanding > 0:
                time.sleep(0.05)

        with self._lock:
            self._handles.clear()
            self._tasks_by_uid.clear()
            self._uid_by_handle_key.clear()
            self._session = None
            self._worker_thread = None
