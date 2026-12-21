"""Dedicated libtorrent session worker with security hardening, fastresume, and graceful shutdown.

Runs a single libtorrent session lazily in a background daemon thread so BrassFork
incurs zero overhead when only HTTP downloads are used. Enforces VPN network
interface binding, MSE/PE transport encryption, anonymous mode, proxy DNS-leak
prevention, connection/rate caps, strict torrent metadata path sanitization, and
atomic `.fastresume` persistence under `%LOCALAPPDATA%\\BrassFork\\torrent_state`.
"""

from __future__ import annotations

import hmac
import json
import logging
import math
import stat
import os
import re
import socket
import subprocess
import sys
import threading
import time
import urllib.parse
import uuid
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

import libtorrent_installer


_WIN_RESERVED_NAMES = frozenset(
    {
        "CON", "PRN", "AUX", "NUL",
        *(f"COM{i}" for i in range(1, 10)),
        *(f"LPT{i}" for i in range(1, 10)),
    }
)


DEFAULT_SEED_RATIO_LIMIT = 1.0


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
        "seed_ratio_limit": DEFAULT_SEED_RATIO_LIMIT,  # 1.0 = standard 1:1 fair-share convention (0.0 = stop immediately)
    }


_VALID_ENCRYPTION_MODES = frozenset({"required", "preferred", "allowed"})
_VALID_PROXY_TYPES = frozenset({"none", "socks5", "socks5_pw", "http", "http_pw"})


def sanitize_torrent_settings(raw: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Merge and clamp BitTorrent settings against hardened defaults."""
    cfg = default_torrent_settings()
    if isinstance(raw, dict):
        cfg.update(raw)

    cfg["bind_interface"] = str(cfg.get("bind_interface", "") or "").strip()
    try:
        cfg["listen_port"] = max(0, min(65535, int(cfg.get("listen_port", 6881) or 0)))
    except (TypeError, ValueError):
        cfg["listen_port"] = 6881

    enc = str(cfg.get("encryption_mode", "required") or "required").strip().lower()
    cfg["encryption_mode"] = enc if enc in _VALID_ENCRYPTION_MODES else "required"

    cfg["anonymous_mode"] = bool(cfg.get("anonymous_mode", True))
    cfg["enable_dht"] = bool(cfg.get("enable_dht", True))
    cfg["enable_pex"] = bool(cfg.get("enable_pex", True))
    cfg["enable_lsd"] = bool(cfg.get("enable_lsd", False))
    cfg["enable_upnp"] = bool(cfg.get("enable_upnp", False))

    p_type = str(cfg.get("proxy_type", "none") or "none").strip().lower()
    cfg["proxy_type"] = p_type if p_type in _VALID_PROXY_TYPES else "none"
    cfg["proxy_host"] = str(cfg.get("proxy_host", "") or "").strip()
    try:
        cfg["proxy_port"] = max(1, min(65535, int(cfg.get("proxy_port", 1080) or 1080)))
    except (TypeError, ValueError):
        cfg["proxy_port"] = 1080
    cfg["proxy_username"] = str(cfg.get("proxy_username", "") or "")
    cfg["proxy_password"] = str(cfg.get("proxy_password", "") or "")
    cfg["proxy_hostnames"] = bool(cfg.get("proxy_hostnames", True))
    cfg["proxy_peer_connections"] = bool(cfg.get("proxy_peer_connections", True))
    cfg["proxy_tracker_connections"] = bool(cfg.get("proxy_tracker_connections", True))

    try:
        cfg["max_connections"] = max(10, min(2000, int(cfg.get("max_connections", 200) or 200)))
    except (TypeError, ValueError):
        cfg["max_connections"] = 200
    try:
        cfg["upload_limit_mb_s"] = round(max(0.0, min(1000.0, float(cfg.get("upload_limit_mb_s", 0.0) or 0.0))), 2)
    except (TypeError, ValueError):
        cfg["upload_limit_mb_s"] = 0.0
    try:
        raw_ratio = cfg.get("seed_ratio_limit", DEFAULT_SEED_RATIO_LIMIT)
        if raw_ratio is None or raw_ratio == "":
            raw_ratio = DEFAULT_SEED_RATIO_LIMIT
        f_ratio = float(raw_ratio)
        if f_ratio < 0.0:
            cfg["seed_ratio_limit"] = -1.0
        else:
            cfg["seed_ratio_limit"] = round(min(100000.0, f_ratio), 2)
    except (TypeError, ValueError):
        cfg["seed_ratio_limit"] = DEFAULT_SEED_RATIO_LIMIT

    return cfg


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

    base_real = os.path.realpath(save_dir)
    target_real = os.path.realpath(os.path.join(base_real, *parts))
    if os.path.commonpath([base_real, target_real]) != base_real:
        raise ValueError(f"Blocked path escape outside save directory: {rel_path!r}")
    return target_real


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


def extract_magnet_info_hash(source: str) -> str:
    """Extract a normalized lowercase hex info hash from a magnet URI (v1 hex/base32 or v2 btmh)."""
    text = (source or "").strip().strip('"').strip("'")
    if not text.lower().startswith("magnet:?"):
        return ""
    try:
        qs = urllib.parse.parse_qs(urllib.parse.urlsplit(text).query)
        for xt in qs.get("xt") or []:
            m_v1 = re.search(r"urn:btih:([A-Fa-f0-9]{40}|[A-Za-z2-7]{32})", xt, re.IGNORECASE)
            if m_v1:
                raw = m_v1.group(1)
                if len(raw) == 40:
                    return raw.lower()
                if len(raw) == 32:
                    try:
                        alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567"
                        bits = 0
                        for ch in raw.upper():
                            bits = (bits << 5) | alphabet.index(ch)
                        return bits.to_bytes(20, "big").hex().lower()
                    except Exception:
                        pass
            m_v2 = re.search(r"urn:btmh:1220([A-Fa-f0-9]{64})", xt, re.IGNORECASE)
            if m_v2:
                return m_v2.group(1).lower()
    except Exception:
        pass
    return ""


def _scan_torrent_files_in_dir(torrent_info: Any, candidate_dir: str) -> Tuple[bool, int, int, int]:
    """Return (all_exact_match, matched_bytes, total_bytes, matched_files) for candidate_dir."""
    if torrent_info is None or not candidate_dir or not os.path.isdir(candidate_dir):
        return (False, 0, 0, 0)
    files = torrent_info.files() if hasattr(torrent_info, "files") else None
    if files is None:
        return (False, 0, 0, 0)
    num_files = files.num_files() if hasattr(files, "num_files") else 0
    if num_files <= 0:
        return (False, 0, 0, 0)
    all_exact = True
    matched_bytes = 0
    total_bytes = 0
    matched_files = 0
    for idx in range(num_files):
        try:
            rel_path = files.file_path(idx)
            expected_size = max(0, int(files.file_size(idx)))
            total_bytes += expected_size
            full_path = os.path.join(candidate_dir, rel_path)
            if not os.path.isfile(full_path):
                all_exact = False
                continue
            actual_size = os.path.getsize(full_path)
            if actual_size != expected_size:
                all_exact = False
            if actual_size > 0 or expected_size == 0:
                matched_files += 1
                matched_bytes += min(actual_size, expected_size)
        except Exception:
            all_exact = False
    return (all_exact, matched_bytes, total_bytes, matched_files)


def _torrent_files_exist_on_disk(torrent_info: Any, save_dir: str) -> bool:
    """Return True when every file listed in torrent_info exists under save_dir with matching size."""
    all_exact, _matched_bytes, _total_bytes, matched_files = _scan_torrent_files_in_dir(torrent_info, save_dir)
    return bool(all_exact and matched_files > 0)


def resolve_existing_torrent_save_dir(
    torrent_info: Any,
    base_save_dir: str,
    default_save_dir: str = "",
) -> Tuple[str, bool, int, int]:
    """Find which candidate save directory already contains complete or partial torrent files.

    Checks default_save_dir (BrassFork's nested folder), base_save_dir (standard BitTorrent root),
    and base_save_dir's parent (when the user pointed directly at the torrent's own folder).
    Returns (chosen_save_dir, all_exact_match, matched_bytes, total_bytes).
    """
    fallback = os.path.normpath(default_save_dir or base_save_dir or ".")
    if torrent_info is None:
        return (fallback, False, 0, 0)

    candidates: List[str] = []
    seen = set()

    def _add_cand(path: str) -> None:
        if not path:
            return
        norm = os.path.normpath(path)
        key = os.path.normcase(norm)
        if key not in seen:
            seen.add(key)
            candidates.append(norm)

    ti_name = ""
    try:
        ti_name = str(torrent_info.name() or "").strip()
    except Exception:
        ti_name = ""

    def _add_with_parent_if_named(path: str) -> None:
        if not path:
            return
        _add_cand(path)
        norm_p = os.path.normpath(path)
        parent = os.path.dirname(norm_p)
        if ti_name and parent and parent != norm_p:
            if os.path.basename(norm_p).lower() == ti_name.lower():
                _add_cand(parent)

    _add_with_parent_if_named(default_save_dir)
    _add_with_parent_if_named(base_save_dir)

    best_dir = fallback
    best_score = (0, 0, 0)
    best_result = (fallback, False, 0, 0)
    for cand in candidates:
        all_exact, matched_bytes, total_bytes, matched_files = _scan_torrent_files_in_dir(torrent_info, cand)
        if matched_files <= 0:
            continue
        score = (1 if all_exact else 0, matched_bytes, matched_files)
        if score > best_score:
            best_score = score
            best_dir = cand
            best_result = (best_dir, all_exact, matched_bytes, total_bytes)
    return best_result


def resolve_existing_save_dir_from_info(
    info: Dict[str, Any],
    base_save_dir: str,
    default_save_dir: str = "",
) -> Tuple[str, bool, int, int]:
    """Same candidate-root scan as resolve_existing_torrent_save_dir, using an inspect_torrent_file dict."""
    fallback = os.path.normpath(default_save_dir or base_save_dir or ".")
    files_list = info.get("files") or [] if isinstance(info, dict) else []
    if not files_list:
        return (fallback, False, 0, 0)

    class _DictFiles:
        def num_files(self) -> int:
            return len(files_list)
        def file_path(self, i: int) -> str:
            return str(files_list[i].get("path", ""))
        def file_size(self, i: int) -> int:
            return int(files_list[i].get("size", 0) or 0)

    class _DictTI:
        def name(self) -> str:
            return str(info.get("name", "") or "")
        def files(self) -> Any:
            return _DictFiles()

    return resolve_existing_torrent_save_dir(_DictTI(), base_save_dir, default_save_dir)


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
        "active_downloads": -1,
        "active_seeds": -1,
        "active_limit": -1,
        "stop_tracker_timeout": 1,
        # Cap libtorrent 2.x disk/mmap RAM usage on Windows so multi-GB torrents
        # do not balloon BrassFork's process working set.
        "disk_io_read_mode": 0,   # disable_os_cache (no mmap read bloat)
        "disk_io_write_mode": 0,  # disable_os_cache (normal writes, no mmap write bloat)
        "max_queued_disk_bytes": 8 * 1024 * 1024,
        "checking_mem_usage": 128,
        "send_buffer_watermark": 512 * 1024,
        "send_buffer_low_watermark": 10 * 1024,
        "send_buffer_watermark_factor": 50,
        "max_out_request_queue": 500,
        "file_pool_size": 40,
        "aio_threads": 4,
        "hashing_threads": 2,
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



# ---------------------------------------------------------------------------
# Task 7 pure-Python helpers (Swarm display, safe disk cleanup, VPN indicator)
# ---------------------------------------------------------------------------

SPEED_DISPLAY_EPS = 0.005

TORRENT_ACTIVE_STATUSES = (
    "Downloading",
    "Starting...",
    "Fetching Metadata...",
    "Solving CAPTCHA...",
    "Waiting for you to solve CAPTCHA",
    "Extracting...",
    "Verifying...",
)

BATCH_ACTIVE_STATUSES = (
    "Downloading",
    "Starting...",
    "Fetching Metadata...",
    "Pending",
)

BATCH_COMPLETED_STATUSES = (
    "Completed",
    "Completed ✓",
    "Extracted",
    "Extracting...",
    "Extract Cancelled",
    "Verified",
    "Verifying...",
    "Seeding",
)

ACTIVE_POST_PROCESS_STATUSES = frozenset({"Extracting...", "Verifying..."})

TERMINAL_POST_PROCESS_STATUSES = frozenset({
    "Completed ✓",
    "Extracted",
    "Corrupt",
    "Extract Cancelled",
    "Extract Error",
})

PROTECTED_TORRENT_STATUSES = (
    ACTIVE_POST_PROCESS_STATUSES
    | TERMINAL_POST_PROCESS_STATUSES
    | frozenset({"Cancelled", "Error", "Completed"})
)


def resolve_post_process_status(task: Any, *, is_seeding: bool) -> str:
    """Resolve the proper task status after verification/extraction or when seeding ends."""
    if is_seeding:
        return "Seeding"
    note = (getattr(task, "post_process_note", "") or "").strip()
    if note in ("Corrupt", "Extract Cancelled", "Extract Error"):
        return note
    if bool(getattr(task, "torrent_extracted", False)):
        return "Extracted"
    if bool(getattr(task, "torrent_verified", False)):
        return "Completed ✓"
    return "Completed"


def _safe_speed(val: Any) -> float:
    try:
        v = float(val)
    except (TypeError, ValueError):
        return 0.0
    if math.isnan(v) or math.isinf(v) or v <= 0.0:
        return 0.0
    return v


def _safe_count(val: Any) -> int:
    try:
        v = int(val)
    except (TypeError, ValueError):
        return 0
    return v if v > 0 else 0


def _safe_ratio(val: Any) -> float:
    try:
        v = float(val)
    except (TypeError, ValueError):
        return 0.0
    if math.isnan(v) or math.isinf(v) or v < 0.0:
        return 0.0
    return v


def format_torrent_status(task: Any) -> str:
    """Format queue Status column text; appends inline swarm counts for active torrents."""
    status = getattr(task, "status", "") or ""
    if getattr(task, "backend_type", "http") != "torrent":
        return status
    if status in ("Downloading", "Seeding"):
        seeds = _safe_count(getattr(task, "seeds", 0))
        peers = _safe_count(getattr(task, "peers", 0))
        return f"{status} · S:{seeds} P:{peers}"
    return status


def format_torrent_speed(task: Any) -> str:
    """Format queue Speed column text with ↓/↑ indicators for torrents; HTTP unchanged."""
    status = getattr(task, "status", "") or ""
    dl = _safe_speed(getattr(task, "speed", 0.0))
    if getattr(task, "backend_type", "http") != "torrent":
        return f"{dl:.2f} MB/s" if status == "Downloading" else "-"

    ul = _safe_speed(getattr(task, "upload_speed", 0.0))
    if status == "Downloading":
        if dl >= SPEED_DISPLAY_EPS and ul >= SPEED_DISPLAY_EPS:
            return f"↓ {dl:.2f} · ↑ {ul:.2f} MB/s"
        if dl < SPEED_DISPLAY_EPS and ul >= SPEED_DISPLAY_EPS:
            return f"↓ 0.00 · ↑ {ul:.2f} MB/s"
        if dl >= SPEED_DISPLAY_EPS:
            return f"↓ {dl:.2f} MB/s"
        return "↓ 0.00 MB/s"
    if status == "Seeding":
        return f"↑ {ul:.2f} MB/s" if ul >= SPEED_DISPLAY_EPS else "-"
    return "-"


def format_torrent_tooltip(task: Any) -> Optional[str]:
    """Return a plain-text multi-line swarm tooltip for torrent tasks, or None for HTTP."""
    if getattr(task, "backend_type", "http") != "torrent":
        return None

    info_hash = (getattr(task, "info_hash", "") or "").strip() or "N/A"
    seeds = _safe_count(getattr(task, "seeds", 0))
    peers = _safe_count(getattr(task, "peers", 0))
    ratio = _safe_ratio(getattr(task, "ratio", 0.0))
    dl = _safe_speed(getattr(task, "speed", 0.0))
    ul = _safe_speed(getattr(task, "upload_speed", 0.0))

    lines = [
        f"Info Hash: {info_hash}",
        f"Swarm: {seeds} seeds · {peers} peers",
        f"Ratio: {ratio:.2f}",
        f"Speed: ↓ {dl:.2f} MB/s · ↑ {ul:.2f} MB/s",
    ]
    badges = []
    if bool(getattr(task, "torrent_verified", False)):
        badges.append("Piece-verified")
    if bool(getattr(task, "torrent_extracted", False)):
        badges.append("Extracted")
    if badges:
        lines.append(f"Status: {' · '.join(badges)}")
    err = (getattr(task, "error_message", "") or "").strip()
    if err:
        lines.append(f"Error: {err}")
    return "\n".join(lines)


def _is_reparse_or_symlink(path: str) -> bool:
    """Return True if path is a symlink or Windows NTFS reparse point (junction)."""
    try:
        if os.path.islink(path):
            return True
        st = os.lstat(path)
        attrs = getattr(st, "st_file_attributes", 0)
        reparse_flag = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
        if reparse_flag and (attrs & reparse_flag):
            return True
    except OSError:
        return False
    return False


def _is_strictly_inside(resolved_root: str, candidate: str) -> bool:
    """Return True iff candidate resolves strictly inside resolved_root (never equal)."""
    try:
        resolved_target = os.path.realpath(candidate)
        if resolved_target == resolved_root:
            return False
        return os.path.commonpath([resolved_root, resolved_target]) == resolved_root
    except (ValueError, OSError):
        return False


def safe_delete_torrent_payload(task: Any) -> int:
    """Safely delete local payload files for a torrent task without a live libtorrent handle.

    Enforces strict containment inside task.save_dir, never deletes save_dir itself,
    filesystem roots, or home directories, and never follows symlinks or NTFS junctions.
    Returns the count of deleted files.
    """
    raw_save_dir = (getattr(task, "save_dir", "") or "").strip()
    if not raw_save_dir or "\x00" in raw_save_dir:
        return 0
    if not os.path.isdir(raw_save_dir) or _is_reparse_or_symlink(raw_save_dir):
        return 0

    resolved_root = os.path.realpath(raw_save_dir)
    home_dir = os.path.realpath(os.path.expanduser("~"))
    if resolved_root == home_dir or os.path.dirname(resolved_root) == resolved_root:
        return 0

    candidates: List[str] = []
    for attr_name in ("filename", "folder_name"):
        val = (getattr(task, attr_name, "") or "").strip()
        if val and "\x00" not in val and not val.startswith("magnet:"):
            if not os.path.isabs(val) and ".." not in val.replace("\\", "/").split("/"):
                cand_path = os.path.join(resolved_root, val)
                if cand_path not in candidates:
                    candidates.append(cand_path)

    filepath = (getattr(task, "filepath", "") or "").strip()
    if filepath and "\x00" not in filepath:
        if _is_strictly_inside(resolved_root, filepath) and filepath not in candidates:
            candidates.append(filepath)

    deleted_files = 0
    seen: set = set()
    for target in candidates:
        if not target or not os.path.lexists(target):
            continue
        if _is_reparse_or_symlink(target):
            logging.warning("Skipping symlink/reparse point during torrent cleanup: %s", target)
            continue
        if not _is_strictly_inside(resolved_root, target):
            logging.warning("Blocked out-of-bounds torrent cleanup target: %s", target)
            continue
        norm_target = os.path.normcase(os.path.realpath(target))
        if norm_target in seen:
            continue
        seen.add(norm_target)

        if os.path.isfile(target):
            try:
                os.unlink(target)
                deleted_files += 1
            except OSError as exc:
                logging.warning("Failed deleting torrent file %s: %s", target, exc)
        elif os.path.isdir(target):
            for dirpath, dirnames, filenames in os.walk(target, topdown=False, followlinks=False):
                if _is_reparse_or_symlink(dirpath) or not _is_strictly_inside(resolved_root, dirpath):
                    continue
                for fname in filenames:
                    fpath = os.path.join(dirpath, fname)
                    if _is_reparse_or_symlink(fpath) or not _is_strictly_inside(resolved_root, fpath):
                        continue
                    try:
                        os.unlink(fpath)
                        deleted_files += 1
                    except OSError as exc:
                        logging.warning("Failed deleting torrent file %s: %s", fpath, exc)
                for dname in dirnames:
                    dpath = os.path.join(dirpath, dname)
                    if _is_reparse_or_symlink(dpath) or not _is_strictly_inside(resolved_root, dpath):
                        continue
                    try:
                        os.rmdir(dpath)
                    except OSError:
                        pass
            try:
                os.rmdir(target)
            except OSError:
                pass
    return deleted_files


def _flag_is_set(flags_val: Any, mask_val: Any) -> bool:
    """Safely test a bitflag across both Python int and libtorrent 2.x torrent_flags_t."""
    if not mask_val:
        return False
    try:
        return bool(flags_val & mask_val)
    except Exception:
        pass
    try:
        return bool(int(flags_val) & int(mask_val))
    except Exception:
        return False


def _clear_flag(flags_val: Any, mask_val: Any) -> Any:
    """Safely clear a bitflag across both Python int and libtorrent 2.x torrent_flags_t."""
    if not mask_val:
        return flags_val
    try:
        return flags_val & (~mask_val)
    except Exception:
        pass
    try:
        return int(flags_val) & (~int(mask_val))
    except Exception:
        return flags_val


def _set_flag(flags_val: Any, mask_val: Any) -> Any:
    """Safely set a bitflag across both Python int and libtorrent 2.x torrent_flags_t."""
    if not mask_val:
        return flags_val
    try:
        return flags_val | mask_val
    except Exception:
        pass
    try:
        return int(flags_val) | int(mask_val)
    except Exception:
        return flags_val


def cleanup_empty_task_folder(save_dir: str, base_save_dir: str) -> bool:
    """Remove empty subdirectories inside save_dir and save_dir itself if strictly inside base_save_dir.

    Never deletes base_save_dir itself, filesystem roots, home directories, or symlinks/junctions.
    Returns True if save_dir itself was removed.
    """
    raw_save = (save_dir or "").strip()
    raw_base = (base_save_dir or "").strip()
    if not raw_save or not raw_base or "\x00" in raw_save or "\x00" in raw_base:
        return False
    if not os.path.isdir(raw_save) or not os.path.isdir(raw_base):
        return False
    if _is_reparse_or_symlink(raw_save) or _is_reparse_or_symlink(raw_base):
        return False

    resolved_base = os.path.realpath(raw_base)
    resolved_save = os.path.realpath(raw_save)
    home_dir = os.path.realpath(os.path.expanduser("~"))
    if resolved_save == home_dir or os.path.dirname(resolved_save) == resolved_save:
        return False
    if not _is_strictly_inside(resolved_base, resolved_save):
        return False

    # Remove any nested empty directories bottom-up first
    for dirpath, _dirnames, _filenames in os.walk(resolved_save, topdown=False, followlinks=False):
        if _is_reparse_or_symlink(dirpath):
            continue
        if dirpath == resolved_save:
            continue
        if not _is_strictly_inside(resolved_base, dirpath):
            continue
        try:
            if not os.listdir(dirpath):
                os.rmdir(dirpath)
        except OSError:
            pass

    # Remove save_dir itself if now completely empty
    try:
        if not os.listdir(resolved_save):
            os.rmdir(resolved_save)
            return True
    except OSError:
        pass
    return False


def _truncate_iface(name: str, max_len: int = 12) -> str:
    clean = (name or "").strip()
    if len(clean) <= max_len:
        return clean
    return clean[: max(1, max_len - 1)].rstrip() + "…"


def compute_vpn_indicator_state(
    torrent_settings: Optional[Dict[str, Any]],
    active_interfaces: Optional[Iterable[Any]] = None,
) -> Dict[str, Any]:
    """Compute Live Telemetry VPN/proxy pill state purely from settings + interface snapshot.

    Returns dict with keys: visible (bool), text (str), level ("ok"|"warn"|"info"|"hidden"), tooltip (str).
    When active_interfaces is None (background probe still pending), returns level="info"
    rather than a false "warn"/"VPN: Offline" flash.
    """
    cfg = sanitize_torrent_settings(torrent_settings)
    iface = (cfg.get("bind_interface") or cfg.get("network_interface") or "").strip()
    proxy_type = (cfg.get("proxy_type") or "none").strip().lower()
    proxy_host = (cfg.get("proxy_host") or "").strip()
    proxy_port = int(cfg.get("proxy_port", 0) or 0)
    has_proxy = proxy_type in ("socks5", "socks5_pw", "http", "http_pw") and bool(proxy_host)
    proxy_display = proxy_type.replace("_pw", "").upper() if has_proxy else ""
    proxy_label = f"{proxy_display} ({proxy_host}:{proxy_port})" if has_proxy else ""

    if not iface and not has_proxy:
        return {"visible": False, "text": "", "level": "hidden", "tooltip": ""}

    if not iface and has_proxy:
        return {
            "visible": True,
            "text": f"Proxy: {proxy_display}",
            "level": "info",
            "tooltip": f"BitTorrent proxy active: {proxy_label}",
        }

    short_iface = _truncate_iface(iface)
    if active_interfaces is None:
        tip = f"Checking bound VPN interface: {iface}"
        if has_proxy:
            tip += f"\nProxy: {proxy_label}"
        return {
            "visible": True,
            "text": f"VPN: {short_iface}",
            "level": "info",
            "tooltip": tip,
        }

    target_cf = iface.casefold()
    matched = False
    for entry in active_interfaces:
        if isinstance(entry, (tuple, list)):
            names = [str(x).strip() for x in entry if x]
        else:
            names = [str(entry).strip()]
        for n in names:
            if n.casefold() == target_cf:
                matched = True
                break
        if matched:
            break

    if matched:
        tip = f"BitTorrent bound to active interface: {iface}"
        if has_proxy:
            tip += f"\nProxy: {proxy_label}"
        return {
            "visible": True,
            "text": f"VPN: {short_iface}",
            "level": "ok",
            "tooltip": tip,
        }

    tip = (
        f"Bound VPN interface '{iface}' is not currently active.\n"
        "BitTorrent kill-switch: traffic is paused until the interface reconnects."
    )
    if has_proxy:
        tip += f"\nProxy: {proxy_label}"
    return {
        "visible": True,
        "text": "VPN: Offline",
        "level": "warn",
        "tooltip": tip,
    }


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
        self._torrent_config: Dict[str, Any] = sanitize_torrent_settings(torrent_config)

        self._stop_event = threading.Event()
        self._worker_thread: Optional[threading.Thread] = None
        self._last_periodic_resume = time.monotonic()
        self._banned_ips: set = set()
        self._first_last_uids: set = set()
        self._paused_uids: set = set()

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

    def _cached_torrent_path(self, uid: str) -> str:
        return os.path.join(self.state_dir, f"{_safe_uid_filename(uid)}.torrent")

    def _cached_torrent_by_hash_path(self, info_hash: str) -> str:
        cleaned = re.sub(r"[^a-f0-9]", "", (info_hash or "").strip().lower())
        if not cleaned:
            return ""
        return os.path.join(self.state_dir, f"meta_{cleaned}.torrent")

    def cache_torrent_file(self, torrent_path: str, info_hash: str = "", uid: str = "") -> Optional[str]:
        """Copy an existing .torrent file into BrassFork's persistent metadata cache by info_hash and uid."""
        if not torrent_path or not os.path.isfile(torrent_path):
            return None
        try:
            with open(torrent_path, "rb") as fh:
                raw = fh.read()
            if not raw:
                return None
            os.makedirs(self.state_dir, exist_ok=True)
            saved_path = None
            if info_hash:
                hp = self._cached_torrent_by_hash_path(info_hash)
                if hp:
                    _atomic_write_bytes(hp, raw)
                    saved_path = hp
            if uid:
                up = self._cached_torrent_path(uid)
                _atomic_write_bytes(up, raw)
                if saved_path is None:
                    saved_path = up
            return saved_path
        except Exception:
            return None

    def get_cached_torrent_path_for_task(self, task_or_source: Any) -> Optional[str]:
        """Locate a local .torrent file for a task or magnet URI (direct file, uid cache, or info_hash cache)."""
        if isinstance(task_or_source, str):
            link = task_or_source.strip()
            uid = ""
            ih = extract_magnet_info_hash(link)
        else:
            link = (getattr(task_or_source, "link", "") or "").strip()
            uid = getattr(task_or_source, "uid", "") or ""
            ih = (getattr(task_or_source, "info_hash", "") or "").strip().lower()
            if not ih and link.lower().startswith("magnet:?"):
                ih = extract_magnet_info_hash(link)

        if link and not link.lower().startswith("magnet:?") and os.path.isfile(link):
            return link
        if uid:
            up = self._cached_torrent_path(uid)
            if os.path.isfile(up):
                return up
        if ih:
            hp = self._cached_torrent_by_hash_path(ih)
            if hp and os.path.isfile(hp):
                return hp
        return None

    def _save_metadata_cache(self, uid: str, handle: Any) -> None:
        """Persist a torrent's info metadata as a local .torrent file keyed by uid and info_hash."""
        if handle is None or self._lt is None:
            return
        try:
            if not handle.is_valid():
                return
            ti = handle.torrent_file() if hasattr(handle, "torrent_file") else None
            if ti is None:
                return
            if hasattr(self._lt, "create_torrent") and hasattr(self._lt, "bencode"):
                raw = self._lt.bencode(self._lt.create_torrent(ti).generate())
                if raw:
                    os.makedirs(self.state_dir, exist_ok=True)
                    if uid:
                        _atomic_write_bytes(self._cached_torrent_path(uid), raw)
                    ih = _format_info_hash(ti) or _format_info_hash(handle)
                    if ih:
                        hp = self._cached_torrent_by_hash_path(ih)
                        if hp:
                            _atomic_write_bytes(hp, raw)
        except Exception:
            pass

    def has_local_metadata(self, task: Any) -> bool:
        """Return True if a .torrent file or cached metadata exists locally for task."""
        if self.get_cached_torrent_path_for_task(task):
            return True
        uid = getattr(task, "uid", "")
        if uid and os.path.isfile(self._resume_file_path(uid)):
            return True
        return False

    def reconcile_existing_torrent_files(self, task: Any) -> Dict[str, Any]:
        """Scan disk for complete or partial files matching task's local .torrent metadata.

        Checks task.save_dir, task.base_save_dir, and parent folders if the user pointed
        directly at the torrent root folder. Removes stale 0% .fastresume files when
        existing files are discovered at a resolved location.
        Returns dict with keys: found, all_exact, save_dir, matched_bytes, total_bytes.
        """
        result = {
            "found": False,
            "all_exact": False,
            "save_dir": getattr(task, "save_dir", "") or "",
            "matched_bytes": 0,
            "total_bytes": int(getattr(task, "total_bytes", 0) or 0),
        }
        if getattr(task, "backend_type", "http") != "torrent":
            return result
        local_tf = self.get_cached_torrent_path_for_task(task)
        if not local_tf or not os.path.isfile(local_tf):
            return result
        try:
            lt = self._load_libtorrent()
            ti = lt.torrent_info(local_tf)
        except Exception:
            return result

        cur_save = getattr(task, "save_dir", "") or ""
        base_save = getattr(task, "base_save_dir", "") or ""
        resolved_dir, all_exact, matched_bytes, total_bytes = resolve_existing_torrent_save_dir(
            ti, base_save, cur_save
        )
        if matched_bytes <= 0 and not all_exact:
            return result

        dir_changed = bool(resolved_dir and os.path.normcase(resolved_dir) != os.path.normcase(cur_save))
        if dir_changed:
            task.save_dir = resolved_dir
            if getattr(task, "filename", ""):
                task.filepath = os.path.normpath(os.path.join(resolved_dir, task.filename))
        if total_bytes > 0:
            task.total_bytes = total_bytes

        # Delete stale .fastresume if save_dir changed or disk already has complete files while progress < 100%
        uid = getattr(task, "uid", "")
        if uid and (dir_changed or (all_exact and float(getattr(task, "progress", 0.0) or 0.0) < 100.0)):
            resume_path = self._resume_file_path(uid)
            try:
                if os.path.exists(resume_path):
                    os.remove(resume_path)
            except Exception:
                pass

        ih = _format_info_hash(ti)
        if ih:
            if not getattr(task, "info_hash", ""):
                task.info_hash = ih
            self.cache_torrent_file(local_tf, info_hash=ih, uid=uid)

        result["found"] = True
        result["all_exact"] = bool(all_exact)
        result["save_dir"] = resolved_dir
        result["matched_bytes"] = int(matched_bytes)
        result["total_bytes"] = int(total_bytes)
        return result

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
            # Prefer standard POSIX/file disk I/O over mmap_disk_io on libtorrent 2.x
            # when exposed by the Python binding so multi-GB torrents stay low-RAM.
            _sess = None
            if hasattr(lt, "session_params") and hasattr(lt, "posix_disk_io_constructor"):
                try:
                    _sp = lt.session_params(pack)
                    _sp.disk_io_constructor = lt.posix_disk_io_constructor
                    _sess = lt.session(_sp)
                except Exception:
                    _sess = None
            self._session = _sess if _sess is not None else lt.session(pack)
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
            merged = dict(self._torrent_config)
            if isinstance(config, dict):
                merged.update(config)
            self._torrent_config = sanitize_torrent_settings(merged)
            if self._session is not None and self._lt is not None:
                pack = build_libtorrent_settings_pack(
                    config=self._torrent_config,
                    lt_module=self._lt,
                    download_limit_mb_s=self._bandwidth_limit_mb_s,
                )
                self._session.apply_settings(pack)
                tflags = getattr(self._lt, "torrent_flags", None)
                disable_pex = getattr(tflags, "disable_pex", 0)
                if disable_pex:
                    pex_on = bool(self._torrent_config.get("enable_pex", True))
                    for handle in list(self._handles.values()):
                        if not handle.is_valid():
                            continue
                        try:
                            if pex_on and hasattr(handle, "unset_flags"):
                                handle.unset_flags(disable_pex)
                            elif not pex_on and hasattr(handle, "set_flags"):
                                handle.set_flags(disable_pex)
                        except Exception:
                            pass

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

        loaded_from_fastresume = atp is not None
        local_tf = self.get_cached_torrent_path_for_task(task)
        if atp is None:
            link = (getattr(task, "link", "") or "").strip()
            if local_tf and os.path.isfile(local_tf):
                ti = lt.torrent_info(local_tf)
                base_dir = getattr(task, "base_save_dir", "") or ""
                if base_dir:
                    resolved_dir, _all_exact, _mbytes, _tbytes = resolve_existing_torrent_save_dir(ti, base_dir, save_dir)
                    if resolved_dir and os.path.normcase(resolved_dir) != os.path.normcase(save_dir):
                        save_dir = resolved_dir
                        try:
                            task.save_dir = resolved_dir
                        except Exception:
                            pass
                validate_torrent_info_paths(ti, save_dir)
                atp = lt.add_torrent_params()
                atp.ti = ti
                # Ensure hash-keyed cache exists for future re-adds
                ih = _format_info_hash(ti)
                if ih:
                    self.cache_torrent_file(local_tf, info_hash=ih, uid=getattr(task, "uid", ""))
            elif link.lower().startswith("magnet:?"):
                atp = lt.parse_magnet_uri(link)
            else:
                ti = lt.torrent_info(link)
                validate_torrent_info_paths(ti, save_dir)
                atp = lt.add_torrent_params()
                atp.ti = ti
        else:
            if getattr(atp, "ti", None) is None and local_tf and os.path.isfile(local_tf):
                try:
                    atp.ti = lt.torrent_info(local_tf)
                except Exception:
                    pass
            if getattr(atp, "ti", None) is not None:
                validate_torrent_info_paths(atp.ti, save_dir)

        os.makedirs(save_dir, exist_ok=True)
        atp.save_path = save_dir

        # Always disable libtorrent's internal auto_managed flag so BrassFork's
        # queue manager (not libtorrent's 30s auto_manage_interval) controls pause/resume.
        tflags = getattr(lt, "torrent_flags", None)
        auto_managed_flag = getattr(tflags, "auto_managed", 0)
        paused_flag = getattr(tflags, "paused", 0)
        if hasattr(atp, "flags"):
            try:
                if auto_managed_flag:
                    atp.flags = _clear_flag(atp.flags, auto_managed_flag)
                if paused_flag:
                    if getattr(task, "pause_flag", False) or getattr(task, "uid", "") in self._paused_uids:
                        atp.flags = _set_flag(atp.flags, paused_flag)
                    else:
                        atp.flags = _clear_flag(atp.flags, paused_flag)
            except Exception:
                pass

        # When seeding a torrent whose files are already present on disk (explicit seed_mode
        # or restarting a completed/seeding torrent without a .fastresume file), set seed_mode
        # so libtorrent enters Seeding immediately instead of queuing a download from 0%.
        want_seed_mode = bool(getattr(task, "seed_mode", False))
        if (
            not want_seed_mode
            and not loaded_from_fastresume
            and getattr(atp, "ti", None) is not None
            and (
                getattr(task, "status", "") == "Seeding"
                or float(getattr(task, "progress", 0.0) or 0.0) >= 100.0
            )
            and _torrent_files_exist_on_disk(atp.ti, save_dir)
        ):
            want_seed_mode = True
            try:
                task.seed_mode = True
            except Exception:
                pass
        if want_seed_mode and hasattr(atp, "flags"):
            seed_mode_flag = getattr(tflags, "seed_mode", 0)
            if seed_mode_flag:
                try:
                    atp.flags = _set_flag(atp.flags, seed_mode_flag)
                except Exception:
                    pass

        # Respect PEX disable flag if configured
        if not self._torrent_config.get("enable_pex", True):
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
                    task.pause_flag = False
                    self._paused_uids.discard(uid)
                    if hasattr(existing, "clear_error"):
                        try:
                            existing.clear_error()
                        except Exception:
                            pass
                    self._disable_auto_managed(existing)
                    tflags = getattr(self._lt, "torrent_flags", None)
                    for flag_name in ("paused", "stop_when_ready", "upload_mode"):
                        fl = getattr(tflags, flag_name, 0)
                        if fl and hasattr(existing, "unset_flags"):
                            try:
                                existing.unset_flags(fl)
                            except Exception:
                                pass
                    existing.resume()
                    # Wake trackers & DHT immediately after long pauses so peers reconnect right away
                    if hasattr(existing, "force_reannounce"):
                        try:
                            existing.force_reannounce()
                        except Exception:
                            pass
                    if hasattr(existing, "force_dht_announce"):
                        try:
                            existing.force_dht_announce()
                        except Exception:
                            pass
                    self._request_resume_save(existing)
                    try:
                        st_now = existing.status()
                        has_meta = bool(getattr(st_now, "has_metadata", True))
                        is_seed_now = bool(getattr(st_now, "is_seeding", False)) or float(getattr(st_now, "progress", 0.0)) >= 1.0
                    except Exception:
                        has_meta = True
                        is_seed_now = False
                    if is_seed_now or getattr(task, "status", "") == "Seeding" or getattr(task, "seed_mode", False):
                        task.status = "Seeding"
                    else:
                        task.status = "Downloading" if has_meta else "Fetching Metadata..."
                    return True
                except Exception as exc:
                    task.status = "Error"
                    task.error_message = str(exc)
                    return False

            try:
                task.pause_flag = False
                self._paused_uids.discard(uid)
                atp = self._build_add_params(self._lt, task)
                handle = self._session.add_torrent(atp)
                self._disable_auto_managed(handle)
                self._handles[uid] = handle
                self._uid_by_handle_key[self._handle_key(handle)] = uid
                ih = _format_info_hash(handle)
                if ih:
                    task.info_hash = ih
                link = (getattr(task, "link", "") or "").strip().lower()
                has_local_ti = getattr(atp, "ti", None) is not None
                if getattr(task, "status", "") == "Seeding" or getattr(task, "seed_mode", False):
                    task.status = "Seeding"
                elif has_local_ti:
                    task.status = "Downloading"
                else:
                    task.status = "Fetching Metadata..." if link.startswith("magnet:?") else "Downloading"
                return True
            except Exception as exc:
                task.status = "Error"
                task.error_message = str(exc)
                return False

    def _disable_auto_managed(self, handle: Any) -> None:
        """Ensure libtorrent's auto-manager never overrides BrassFork's pause/resume state."""
        tflags = getattr(self._lt, "torrent_flags", None)
        auto_managed = getattr(tflags, "auto_managed", 0)
        if auto_managed and hasattr(handle, "unset_flags"):
            try:
                handle.unset_flags(auto_managed)
            except Exception:
                pass
        if hasattr(handle, "auto_managed"):
            try:
                handle.auto_managed(False)
            except Exception:
                pass

    def _enforce_pause_handle(self, handle: Any) -> None:
        """Permanently pause a handle (stripping auto_managed so libtorrent never resumes it)."""
        self._disable_auto_managed(handle)
        tflags = getattr(self._lt, "torrent_flags", None)
        paused_flag = getattr(tflags, "paused", 0)
        if paused_flag and hasattr(handle, "set_flags"):
            try:
                handle.set_flags(paused_flag)
            except Exception:
                pass
        try:
            handle.pause()
        except Exception:
            pass
        # Strip auto_managed a second time after pause() in case libtorrent re-asserted it
        self._disable_auto_managed(handle)

    def _is_handle_paused(self, st: Any) -> bool:
        """Check paused state across both libtorrent 1.x (.paused) and 2.x (.flags & paused)."""
        if bool(getattr(st, "paused", False)):
            return True
        tflags = getattr(self._lt, "torrent_flags", None)
        paused_flag = getattr(tflags, "paused", 0)
        if paused_flag:
            st_flags = getattr(st, "flags", 0)
            if _flag_is_set(st_flags, paused_flag):
                return True
        return False

    def pause_task(self, task: Any) -> None:
        uid = getattr(task, "uid", "")
        task.pause_flag = True
        task.speed = 0.0
        task.upload_speed = 0.0
        if getattr(task, "status", "") not in ("Cancelled", "Completed", "Completed ✓", "Extracted"):
            task.status = "Paused"
        with self._lock:
            if uid:
                self._paused_uids.add(uid)
            handle = self._handles.get(uid)
            if handle is not None and handle.is_valid():
                try:
                    self._enforce_pause_handle(handle)
                    self._request_resume_save(handle)
                except Exception as exc:
                    logging.warning("Error pausing torrent %s: %s", uid, exc)

    def cancel_task(self, task: Any) -> None:
        self.remove_task(task, delete_files=False)

    def stop_seeding(self, task: Any) -> bool:
        """Stop seeding a completed torrent, detaching its handle while keeping files on disk."""
        if getattr(task, "backend_type", "http") != "torrent":
            return False
        uid = getattr(task, "uid", "")
        removed_live = False
        with self._lock:
            handle = self._handles.pop(uid, None)
            self._tasks_by_uid.pop(uid, None)
            if handle is not None:
                self._uid_by_handle_key.pop(self._handle_key(handle), None)
                if self._session is not None and handle.is_valid():
                    self._save_metadata_cache(uid, handle)
                    try:
                        self._session.remove_torrent(handle)
                        removed_live = True
                    except Exception as exc:
                        logging.warning("Error stopping seeding for torrent %s: %s", uid, exc)

        resume_path = self._resume_file_path(uid)
        try:
            if os.path.exists(resume_path):
                os.remove(resume_path)
        except Exception:
            pass

        was_seeding = getattr(task, "status", "") == "Seeding"
        if removed_live or was_seeding:
            task.progress = 100.0
            task.speed = 0.0
            task.upload_speed = 0.0
            if getattr(task, "status", "") not in ACTIVE_POST_PROCESS_STATUSES:
                task.status = resolve_post_process_status(task, is_seeding=False)
            return True
        return False

    def is_task_seeding(self, task: Any) -> bool:
        """Return True iff task has an active, non-paused seeding handle in libtorrent."""
        uid = getattr(task, "uid", "")
        with self._lock:
            handle = self._handles.get(uid)
            if handle is None or not handle.is_valid():
                return False
            try:
                st = handle.status()
                return bool(getattr(st, "is_seeding", False)) and not self._is_handle_paused(st)
            except Exception:
                return False

    def remove_task(self, task: Any, delete_files: bool = False) -> None:
        uid = getattr(task, "uid", "")
        removed_live = False
        with self._lock:
            self._paused_uids.discard(uid)
            self._first_last_uids.discard(uid)
            handle = self._handles.pop(uid, None)
            self._tasks_by_uid.pop(uid, None)
            if handle is not None:
                self._uid_by_handle_key.pop(self._handle_key(handle), None)
                if self._session is not None and handle.is_valid():
                    if not delete_files:
                        self._save_metadata_cache(uid, handle)
                    try:
                        if delete_files and hasattr(self._lt, "session") and hasattr(self._lt.session, "delete_files"):
                            self._session.remove_torrent(handle, self._lt.session.delete_files)
                        else:
                            self._session.remove_torrent(handle)
                        removed_live = True
                    except Exception as exc:
                        logging.warning("Error removing torrent %s: %s", uid, exc)

        if delete_files:
            save_dir = getattr(task, "save_dir", "") or ""
            base_save_dir = getattr(task, "base_save_dir", "") or ""
            sub_names = [
                v for v in (
                    (getattr(task, "folder_name", "") or "").strip(),
                    (getattr(task, "filename", "") or "").strip(),
                )
                if v and "\x00" not in v and not v.startswith("magnet:") and not os.path.isabs(v)
                and ".." not in v.replace("\\", "/").split("/")
            ]

            def _cleanup_all_folders() -> bool:
                removed_any = False
                if save_dir and os.path.isdir(save_dir):
                    for sub in dict.fromkeys(sub_names):
                        sub_path = os.path.join(save_dir, sub)
                        if os.path.isdir(sub_path):
                            if cleanup_empty_task_folder(sub_path, save_dir):
                                removed_any = True
                if cleanup_empty_task_folder(save_dir, base_save_dir):
                    removed_any = True
                return removed_any

            if not removed_live:
                safe_delete_torrent_payload(task)
                _cleanup_all_folders()
            else:
                # libtorrent removes files asynchronously on its disk thread; clean up leftover
                # torrent subfolder and empty task folder once disk unlinks finish.
                def _deferred_folder_cleanup():
                    for delay in (0.35, 1.0, 2.5, 5.0, 10.0):
                        time.sleep(delay)
                        try:
                            safe_delete_torrent_payload(task)
                        except Exception:
                            pass
                        try:
                            if _cleanup_all_folders():
                                return
                        except Exception:
                            pass
                threading.Thread(target=_deferred_folder_cleanup, daemon=True).start()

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

    def get_effective_seed_ratio_limit(self, task: Any) -> float:
        """Return effective ratio limit for a torrent (-1.0 = unlimited, 0.0 = stop immediately)."""
        task_limit = getattr(task, "seed_ratio_limit", None)
        if task_limit is not None and task_limit != "":
            try:
                val = float(task_limit)
                return -1.0 if val < 0.0 else round(min(100000.0, val), 2)
            except (TypeError, ValueError):
                pass
        raw_global = self._torrent_config.get("seed_ratio_limit", DEFAULT_SEED_RATIO_LIMIT)
        if raw_global is None or raw_global == "":
            return DEFAULT_SEED_RATIO_LIMIT
        try:
            gval = float(raw_global)
            return -1.0 if gval < 0.0 else round(min(100000.0, gval), 2)
        except (TypeError, ValueError):
            return DEFAULT_SEED_RATIO_LIMIT

    def _check_seeding_limit(self, task: Any, handle: Any) -> bool:
        """Pause and complete handle when seeding ratio limit is reached. Returns True if stopped."""
        limit = self.get_effective_seed_ratio_limit(task)
        if limit < 0.0:
            return False
        if limit == 0.0 or task.ratio >= limit:
            try:
                if handle is not None and handle.is_valid():
                    self._enforce_pause_handle(handle)
                    self._request_resume_save(handle)
            except Exception:
                pass
            task.progress = 100.0
            task.speed = 0.0
            task.upload_speed = 0.0
            if task.status not in PROTECTED_TORRENT_STATUSES:
                task.status = resolve_post_process_status(task, is_seeding=False)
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
                            self._save_metadata_cache(uid, handle)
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
                            if task.status not in ACTIVE_POST_PROCESS_STATUSES:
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
                    ts_enum = getattr(self._lt, "torrent_status", None)
                    checking_states = {
                        v for v in (
                            getattr(ts_enum, "checking_files", None),
                            getattr(ts_enum, "checking_resume_data", None),
                        )
                        if v is not None
                    }
                    st_state = getattr(st, "state", None)
                    is_checking = (st_state in checking_states) if checking_states else False
                    if not (is_checking and getattr(task, "seed_mode", False) and float(getattr(task, "progress", 0.0) or 0.0) >= 100.0):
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
                    num_comp = int(getattr(st, "num_complete", -1))
                    num_incomp = int(getattr(st, "num_incomplete", -1))
                    task.total_seeds = num_comp if num_comp >= 0 else 0
                    task.total_peers = num_incomp if num_incomp >= 0 else 0
                    all_dl = max(1, int(getattr(st, "all_time_download", task.downloaded_bytes) or 0))
                    all_ul = int(getattr(st, "all_time_upload", 0) or 0)
                    task.uploaded_bytes = all_ul
                    task.ratio = round(all_ul / all_dl, 3) if task.downloaded_bytes > 0 else 0.0
                    task.availability = float(getattr(st, "distributed_copies", 0.0) or 0.0)
                    task.current_tracker = str(getattr(st, "current_tracker", "") or "")
                    added_t = getattr(st, "added_time", 0)
                    if added_t and not getattr(task, "added_on", 0.0):
                        task.added_on = float(added_t)
                    comp_t = getattr(st, "completed_time", 0)
                    if comp_t:
                        task.completed_on = float(comp_t)

                    ih = _format_info_hash(st)
                    if ih:
                        task.info_hash = ih

                    name = getattr(st, "name", "")
                    if name and (not task.filename or task.filename.startswith("magnet:")):
                        task.filename = name

                    # Respect explicit resume/start intent: when the UI or scheduler queues a
                    # paused torrent back to "Pending" with pause_flag=False, never clobber
                    # "Pending" back to "Paused" before download_manager dispatches start_task().
                    if task.status == "Pending" and not getattr(task, "pause_flag", False):
                        self._paused_uids.discard(uid)
                        continue

                    tflags = getattr(self._lt, "torrent_flags", None)
                    auto_managed_flag = getattr(tflags, "auto_managed", 0)
                    st_flags = getattr(st, "flags", 0)
                    is_paused = self._is_handle_paused(st)
                    want_paused = bool(getattr(task, "pause_flag", False)) or (uid in self._paused_uids)
                    if want_paused:
                        # Never allow a user-paused torrent to auto-resume under any circumstance
                        if (not is_paused) or _flag_is_set(st_flags, auto_managed_flag) or dl_bps > 0 or ul_bps > 0:
                            try:
                                self._enforce_pause_handle(handle)
                            except Exception:
                                pass
                        is_paused = True
                    if is_paused:
                        task.speed = 0.0
                        task.upload_speed = 0.0
                        if task.status not in PROTECTED_TORRENT_STATUSES:
                            task.status = "Paused"
                    elif is_checking and not getattr(st, "is_seeding", False):
                        if task.status not in PROTECTED_TORRENT_STATUSES:
                            task.status = "Checking Files..."
                    elif getattr(st, "is_seeding", False) or task.progress >= 100.0:
                        if not self._check_seeding_limit(task, handle):
                            task.progress = 100.0
                            task.speed = 0.0
                            if task.status not in ACTIVE_POST_PROCESS_STATUSES and task.status not in TERMINAL_POST_PROCESS_STATUSES:
                                task.status = "Seeding"
                    elif not getattr(st, "has_metadata", True):
                        if task.status not in PROTECTED_TORRENT_STATUSES:
                            task.status = "Fetching Metadata..."
                    else:
                        if task.status not in PROTECTED_TORRENT_STATUSES:
                            task.status = "Downloading"
                except Exception as exc:
                    logging.debug("Failed polling torrent %s: %s", uid, exc)

    # ------------------------------------------------------------------
    # qBittorrent-grade Torrent Inspection & Management APIs
    # ------------------------------------------------------------------
    def _get_live_handle(self, task: Any) -> Any:
        uid = getattr(task, "uid", "") if not isinstance(task, str) else task
        handle = self._handles.get(uid)
        if handle is None or not handle.is_valid():
            return None
        return handle

    def get_torrent_details(self, task: Any) -> Dict[str, Any]:
        """Return a rich qBittorrent-style snapshot (General, Trackers, Peers, Files, Web Seeds)."""
        uid = getattr(task, "uid", "")
        fallback_hash = getattr(task, "info_hash", "") or ""
        fallback_save = getattr(task, "save_dir", "") or getattr(task, "base_save_dir", "") or ""
        details: Dict[str, Any] = {
            "active": False,
            "uid": uid,
            "name": getattr(task, "filename", "") or getattr(task, "folder_name", "") or "Torrent",
            "info_hash": fallback_hash,
            "info_hash_v2": "",
            "save_path": fallback_save,
            "state_str": getattr(task, "status", "Paused"),
            "progress": float(getattr(task, "progress", 0.0) or 0.0),
            "total_size": int(getattr(task, "total_bytes", 0) or 0),
            "downloaded": int(getattr(task, "downloaded_bytes", 0) or 0),
            "uploaded": 0,
            "session_download": 0,
            "session_upload": 0,
            "wasted": 0,
            "ratio": float(getattr(task, "ratio", 0.0) or 0.0),
            "download_rate": float(getattr(task, "speed", 0.0) or 0.0) * 1024.0 * 1024.0,
            "upload_rate": float(getattr(task, "upload_speed", 0.0) or 0.0) * 1024.0 * 1024.0,
            "download_limit": 0,
            "upload_limit": 0,
            "num_pieces": 0,
            "piece_length": 0,
            "pieces_done": 0,
            "availability": 0.0,
            "seeds": int(getattr(task, "seeds", 0) or 0),
            "total_seeds": 0,
            "peers": int(getattr(task, "peers", 0) or 0),
            "total_peers": 0,
            "active_time": 0,
            "seeding_time": 0,
            "sequential": False,
            "first_last_piece_prio": uid in self._first_last_uids,
            "super_seeding": False,
            "private": False,
            "comment": "",
            "creator": "",
            "creation_date": 0,
            "magnet_uri": self.get_magnet_uri(task),
            "piece_bins": [],
            "trackers": [],
            "peers_list": [],
            "files": [],
            "web_seeds": [],
        }

        with self._lock:
            handle = self._get_live_handle(task)
            if handle is None:
                return details

            details["active"] = True
            tflags = getattr(self._lt, "torrent_flags", None)
            try:
                st = handle.status()
                details["name"] = getattr(st, "name", "") or details["name"]
                details["save_path"] = getattr(st, "save_path", "") or details["save_path"]
                details["progress"] = round(float(getattr(st, "progress", 0.0)) * 100.0, 2)
                details["total_size"] = int(getattr(st, "total_wanted", 0) or details["total_size"])
                details["downloaded"] = int(getattr(st, "all_time_download", getattr(st, "total_wanted_done", 0)) or 0)
                details["uploaded"] = int(getattr(st, "all_time_upload", 0) or 0)
                details["session_download"] = int(getattr(st, "total_payload_download", getattr(st, "total_download", 0)) or 0)
                details["session_upload"] = int(getattr(st, "total_payload_upload", getattr(st, "total_upload", 0)) or 0)
                details["wasted"] = int(getattr(st, "total_failed_bytes", 0) or 0) + int(getattr(st, "total_redundant_bytes", 0) or 0)
                all_dl = max(1, details["downloaded"])
                details["ratio"] = round(details["uploaded"] / all_dl, 3) if details["downloaded"] > 0 else 0.0
                details["download_rate"] = float(getattr(st, "download_payload_rate", getattr(st, "download_rate", 0.0)) or 0.0)
                details["upload_rate"] = float(getattr(st, "upload_payload_rate", getattr(st, "upload_rate", 0.0)) or 0.0)
                details["seeds"] = int(getattr(st, "num_seeds", 0) or 0)
                details["total_seeds"] = int(getattr(st, "list_seeds", getattr(st, "num_complete", 0)) or 0)
                details["peers"] = int(getattr(st, "num_peers", 0) or 0)
                details["total_peers"] = int(getattr(st, "list_peers", getattr(st, "num_incomplete", 0)) or 0)
                details["availability"] = round(float(getattr(st, "distributed_copies", 0.0) or 0.0), 2)
                details["pieces_done"] = int(getattr(st, "num_pieces", 0) or 0)
                active_dur = getattr(st, "active_duration", getattr(st, "active_time", 0))
                seeding_dur = getattr(st, "seeding_duration", getattr(st, "seeding_time", 0))
                details["active_time"] = int(active_dur.total_seconds()) if hasattr(active_dur, "total_seconds") else int(active_dur or 0)
                details["seeding_time"] = int(seeding_dur.total_seconds()) if hasattr(seeding_dur, "total_seconds") else int(seeding_dur or 0)

                ih = _format_info_hash(st) or _format_info_hash(handle)
                if ih:
                    details["info_hash"] = ih
                ihs = getattr(st, "info_hashes", None)
                if ihs is not None and hasattr(ihs, "has_v2") and ihs.has_v2():
                    try:
                        details["info_hash_v2"] = str(ihs.v2)
                    except Exception:
                        pass

                st_flags = getattr(st, "flags", 0)
                seq_flag = getattr(tflags, "sequential_download", 0)
                super_flag = getattr(tflags, "super_seeding", 0)
                details["sequential"] = _flag_is_set(st_flags, seq_flag) if seq_flag else bool(getattr(st, "sequential_download", False))
                details["super_seeding"] = _flag_is_set(st_flags, super_flag) if super_flag else bool(getattr(st, "super_seeding", False))

                if self._is_handle_paused(st):
                    details["state_str"] = "Paused"
                elif getattr(st, "is_seeding", False):
                    details["state_str"] = "Seeding"
                else:
                    details["state_str"] = str(getattr(st, "state", getattr(task, "status", "Downloading")))

                # Downsample piece bitfield into up to 160 bins for fast UI painting
                pieces = getattr(st, "pieces", None)
                if pieces is not None:
                    try:
                        n_p = len(pieces)
                        if n_p > 0:
                            bins = min(160, n_p)
                            out_bins = []
                            for b in range(bins):
                                lo = (b * n_p) // bins
                                hi = max(lo + 1, ((b + 1) * n_p) // bins)
                                done_cnt = sum(1 for k in range(lo, hi) if pieces[k])
                                out_bins.append(done_cnt / float(hi - lo))
                            details["piece_bins"] = out_bins
                    except Exception:
                        pass
            except Exception as exc:
                logging.debug("get_torrent_details status error: %s", exc)

            # Per-torrent rate limits
            try:
                if hasattr(handle, "download_limit"):
                    details["download_limit"] = max(0, int(handle.download_limit()))
                if hasattr(handle, "upload_limit"):
                    details["upload_limit"] = max(0, int(handle.upload_limit()))
            except Exception:
                pass

            # Torrent metadata + files
            try:
                ti = handle.torrent_file() if hasattr(handle, "torrent_file") else None
                if ti is not None:
                    details["num_pieces"] = int(ti.num_pieces()) if hasattr(ti, "num_pieces") else 0
                    details["piece_length"] = int(ti.piece_length()) if hasattr(ti, "piece_length") else 0
                    details["private"] = bool(ti.priv()) if hasattr(ti, "priv") else False
                    details["comment"] = str(ti.comment() or "") if hasattr(ti, "comment") else ""
                    details["creator"] = str(ti.creator() or "") if hasattr(ti, "creator") else ""
                    details["creation_date"] = int(ti.creation_date() or 0) if hasattr(ti, "creation_date") else 0
                    files_obj = ti.files() if hasattr(ti, "files") else None
                    if files_obj is not None and hasattr(files_obj, "num_files"):
                        f_prog = list(handle.file_progress()) if hasattr(handle, "file_progress") else []
                        f_prio = list(handle.get_file_priorities()) if hasattr(handle, "get_file_priorities") else []
                        n_files = files_obj.num_files()
                        for idx in range(n_files):
                            fsize = max(0, int(files_obj.file_size(idx))) if hasattr(files_obj, "file_size") else 0
                            fdone = int(f_prog[idx]) if idx < len(f_prog) else 0
                            fpct = round((fdone * 100.0 / fsize), 1) if fsize > 0 else (100.0 if details["progress"] >= 100.0 else 0.0)
                            prio = int(f_prio[idx]) if idx < len(f_prio) else 4
                            details["files"].append({
                                "index": idx,
                                "path": str(files_obj.file_path(idx)),
                                "size": fsize,
                                "downloaded": fdone,
                                "progress": min(100.0, max(0.0, fpct)),
                                "priority": prio,
                            })
            except Exception as exc:
                logging.debug("get_torrent_details files error: %s", exc)

            # Trackers
            try:
                if hasattr(handle, "trackers"):
                    for tr in handle.trackers():
                        if isinstance(tr, dict):
                            url = str(tr.get("url", ""))
                            tier = int(tr.get("tier", 0))
                            msg = str(tr.get("message", ""))
                            verified = bool(tr.get("verified", False))
                            updating = bool(tr.get("updating", False))
                            fails = int(tr.get("fails", 0))
                            peers = int(tr.get("scrape_incomplete", -1))
                            seeds = int(tr.get("scrape_complete", -1))
                            downloaded = int(tr.get("scrape_downloaded", -1))
                            next_ann = int(tr.get("next_announce_in", 0) or 0)
                        else:
                            url = str(getattr(tr, "url", ""))
                            tier = int(getattr(tr, "tier", 0))
                            endpoints = getattr(tr, "endpoints", None) or []
                            msg = str(getattr(tr, "message", ""))
                            verified = bool(getattr(tr, "verified", False))
                            updating = bool(getattr(tr, "updating", False))
                            fails = int(getattr(tr, "fails", 0))
                            seeds = int(getattr(tr, "scrape_complete", -1))
                            peers = int(getattr(tr, "scrape_incomplete", -1))
                            downloaded = int(getattr(tr, "scrape_downloaded", -1))
                            next_ann = 0
                            if endpoints:
                                ep = endpoints[0]
                                info_v4 = getattr(ep, "info_hashes", None)
                                src_ep = info_v4[0] if isinstance(info_v4, (list, tuple)) and info_v4 else ep
                                msg = str(getattr(src_ep, "message", msg) or msg)
                                updating = bool(getattr(src_ep, "updating", updating))
                                fails = int(getattr(src_ep, "fails", fails))
                                seeds = int(getattr(src_ep, "scrape_complete", seeds))
                                peers = int(getattr(src_ep, "scrape_incomplete", peers))
                                downloaded = int(getattr(src_ep, "scrape_downloaded", downloaded))
                                if hasattr(src_ep, "last_error") and src_ep.last_error and getattr(src_ep.last_error, "value", lambda: 0)():
                                    msg = msg or str(src_ep.last_error.message())
                        if updating:
                            status_str = "Updating..."
                        elif fails > 0:
                            status_str = f"Error ({fails} fail)"
                        elif verified or seeds >= 0 or peers >= 0:
                            status_str = "Working"
                        else:
                            status_str = "Not contacted yet"
                        details["trackers"].append({
                            "tier": tier,
                            "url": url,
                            "status": status_str,
                            "seeds": seeds,
                            "peers": peers,
                            "downloaded": downloaded,
                            "next_announce": max(0, next_ann),
                            "message": msg,
                        })
            except Exception as exc:
                logging.debug("get_torrent_details trackers error: %s", exc)

            # Peers
            try:
                if hasattr(handle, "get_peer_info"):
                    for peer in handle.get_peer_info():
                        ip_port = getattr(peer, "ip", ("", 0))
                        ip_str = str(ip_port[0]) if isinstance(ip_port, (tuple, list)) and len(ip_port) >= 1 else str(ip_port)
                        port_int = int(ip_port[1]) if isinstance(ip_port, (tuple, list)) and len(ip_port) >= 2 else 0
                        raw_client = getattr(peer, "client", b"")
                        if isinstance(raw_client, bytes):
                            client_str = raw_client.decode("utf-8", errors="replace")
                        else:
                            client_str = str(raw_client or "")
                        pflags = int(getattr(peer, "flags", 0) or 0)
                        flag_chars = []
                        if pflags & 0x01: flag_chars.append("I")
                        if pflags & 0x02: flag_chars.append("C")
                        if pflags & 0x04: flag_chars.append("i")
                        if pflags & 0x08: flag_chars.append("c")
                        if pflags & 0x100: flag_chars.append("E")
                        if pflags & 0x800: flag_chars.append("uTP")
                        ctype = int(getattr(peer, "connection_type", 0) or 0)
                        conn_label = {0: "BT", 1: "WebSeed", 2: "HTTPSeed"}.get(ctype, "BT")
                        details["peers_list"].append({
                            "ip": ip_str,
                            "port": port_int,
                            "client": client_str or "Unknown",
                            "flags": " ".join(flag_chars),
                            "progress": round(float(getattr(peer, "progress", 0.0) or 0.0) * 100.0, 1),
                            "down_speed": float(getattr(peer, "payload_down_speed", getattr(peer, "down_speed", 0.0)) or 0.0),
                            "up_speed": float(getattr(peer, "payload_up_speed", getattr(peer, "up_speed", 0.0)) or 0.0),
                            "downloaded": int(getattr(peer, "total_download", 0) or 0),
                            "uploaded": int(getattr(peer, "total_upload", 0) or 0),
                            "connection": conn_label,
                        })
            except Exception as exc:
                logging.debug("get_torrent_details peers error: %s", exc)

            # Web seeds (HTTP sources)
            try:
                if hasattr(handle, "url_seeds"):
                    details["web_seeds"] = [str(u) for u in handle.url_seeds()]
            except Exception:
                pass

        return details

    def get_magnet_uri(self, task: Any) -> str:
        with self._lock:
            handle = self._get_live_handle(task)
            if handle is not None and self._lt is not None and hasattr(self._lt, "make_magnet_uri"):
                try:
                    uri = self._lt.make_magnet_uri(handle)
                    if uri:
                        return str(uri)
                except Exception:
                    pass
        link = (getattr(task, "link", "") or "").strip()
        if link.lower().startswith("magnet:?"):
            return link
        ih = (getattr(task, "info_hash", "") or "").strip()
        if ih:
            dn = urllib.parse.quote(getattr(task, "filename", "") or "Torrent")
            return f"magnet:?xt=urn:btih:{ih}&dn={dn}"
        return ""

    def add_trackers(self, task: Any, urls: Iterable[str]) -> int:
        added = 0
        with self._lock:
            handle = self._get_live_handle(task)
            if handle is None:
                return 0
            existing = set()
            try:
                for tr in handle.trackers():
                    existing.add(tr["url"] if isinstance(tr, dict) else getattr(tr, "url", ""))
            except Exception:
                pass
            for raw in urls:
                u = (raw or "").strip()
                if not u or u in existing:
                    continue
                if not u.lower().startswith(("http://", "https://", "udp://")):
                    continue
                try:
                    handle.add_tracker({"url": u, "tier": 0})
                    existing.add(u)
                    added += 1
                except Exception as exc:
                    logging.warning("Failed to add tracker %s: %s", u, exc)
            if added:
                try:
                    handle.force_reannounce()
                except Exception:
                    pass
                self._request_resume_save(handle)
        return added

    def remove_trackers(self, task: Any, urls: Iterable[str]) -> int:
        to_remove = {(u or "").strip() for u in urls if (u or "").strip()}
        if not to_remove:
            return 0
        with self._lock:
            handle = self._get_live_handle(task)
            if handle is None or not hasattr(handle, "replace_trackers"):
                return 0
            try:
                current = list(handle.trackers())
                kept = []
                removed = 0
                for tr in current:
                    t_url = tr["url"] if isinstance(tr, dict) else getattr(tr, "url", "")
                    if t_url in to_remove:
                        removed += 1
                    else:
                        kept.append(tr)
                if removed:
                    handle.replace_trackers(kept)
                    self._request_resume_save(handle)
                return removed
            except Exception as exc:
                logging.warning("Failed to remove trackers: %s", exc)
                return 0

    def force_reannounce(self, task: Any) -> bool:
        with self._lock:
            handle = self._get_live_handle(task)
            if handle is None:
                return False
            try:
                handle.force_reannounce()
                if hasattr(handle, "force_dht_announce"):
                    handle.force_dht_announce()
                return True
            except Exception as exc:
                logging.warning("Force reannounce failed: %s", exc)
                return False

    def force_recheck(self, task: Any) -> bool:
        prev_save = getattr(task, "save_dir", "") or ""
        rec = self.reconcile_existing_torrent_files(task)
        new_save = getattr(task, "save_dir", "") or ""
        dir_changed = bool(new_save and os.path.normcase(new_save) != os.path.normcase(prev_save))

        with self._lock:
            handle = self._get_live_handle(task)
            # If the files live in a different resolved folder than the live handle's save_path,
            # detach the stale handle so re-adding points libtorrent at the real files on disk.
            if handle is not None and dir_changed:
                uid = getattr(task, "uid", "")
                self._handles.pop(uid, None)
                self._uid_by_handle_key.pop(self._handle_key(handle), None)
                try:
                    if self._session is not None and handle.is_valid():
                        self._session.remove_torrent(handle)
                except Exception:
                    pass
                handle = None

        if handle is None:
            # Start the torrent so libtorrent loads metadata and checks existing files on disk
            uid = getattr(task, "uid", "")
            if uid:
                resume_path = self._resume_file_path(uid)
                try:
                    if os.path.exists(resume_path):
                        os.remove(resume_path)
                except Exception:
                    pass
            if rec.get("all_exact"):
                task.seed_mode = True
                task.progress = 100.0
                if rec.get("total_bytes"):
                    task.downloaded_bytes = int(rec["total_bytes"])
                task.status = "Seeding"
                return self.start_task(task)
            task.seed_mode = False
            task.status = "Checking Files..."
            if not self.start_task(task):
                return False
            with self._lock:
                handle = self._get_live_handle(task)
                if handle is not None:
                    try:
                        handle.force_recheck()
                    except Exception:
                        pass
            return True

        with self._lock:
            try:
                task.seed_mode = False
                self._disable_auto_managed(handle)
                handle.force_recheck()
                if not getattr(task, "pause_flag", False):
                    try:
                        handle.resume()
                    except Exception:
                        pass
                task.status = "Checking Files..."
                return True
            except Exception as exc:
                logging.warning("Force recheck failed: %s", exc)
                return False

    def set_file_priorities(self, task: Any, priorities_by_index: Dict[int, int]) -> bool:
        if not priorities_by_index:
            return False
        with self._lock:
            handle = self._get_live_handle(task)
            if handle is None:
                return False
            try:
                for idx, prio in priorities_by_index.items():
                    clamped = max(0, min(7, int(prio)))
                    handle.file_priority(int(idx), clamped)
                if hasattr(handle, "get_file_priorities"):
                    all_prios = list(handle.get_file_priorities())
                    task.selected_files = [i for i, p in enumerate(all_prios) if int(p) > 0]
                self._request_resume_save(handle)
                return True
            except Exception as exc:
                logging.warning("set_file_priorities failed: %s", exc)
                return False

    def set_torrent_download_limit(self, task: Any, kb_s: int) -> bool:
        rate_bps = max(0, int(kb_s)) * 1024
        with self._lock:
            handle = self._get_live_handle(task)
            if handle is None or not hasattr(handle, "set_download_limit"):
                return False
            try:
                handle.set_download_limit(rate_bps)
                self._request_resume_save(handle)
                return True
            except Exception as exc:
                logging.warning("set_torrent_download_limit failed: %s", exc)
                return False

    def set_torrent_upload_limit(self, task: Any, kb_s: int) -> bool:
        rate_bps = max(0, int(kb_s)) * 1024
        with self._lock:
            handle = self._get_live_handle(task)
            if handle is None or not hasattr(handle, "set_upload_limit"):
                return False
            try:
                handle.set_upload_limit(rate_bps)
                self._request_resume_save(handle)
                return True
            except Exception as exc:
                logging.warning("set_torrent_upload_limit failed: %s", exc)
                return False

    def set_sequential_download(self, task: Any, enabled: bool) -> bool:
        with self._lock:
            handle = self._get_live_handle(task)
            if handle is None:
                return False
            try:
                tflags = getattr(self._lt, "torrent_flags", None)
                seq_flag = getattr(tflags, "sequential_download", 0)
                if seq_flag and hasattr(handle, "set_flags") and hasattr(handle, "unset_flags"):
                    if enabled:
                        handle.set_flags(seq_flag)
                    else:
                        handle.unset_flags(seq_flag)
                elif hasattr(handle, "set_sequential_download"):
                    handle.set_sequential_download(bool(enabled))
                self._request_resume_save(handle)
                return True
            except Exception as exc:
                logging.warning("set_sequential_download failed: %s", exc)
                return False

    def set_first_last_piece_priority(self, task: Any, enabled: bool) -> bool:
        uid = getattr(task, "uid", "")
        with self._lock:
            handle = self._get_live_handle(task)
            if handle is None:
                return False
            try:
                ti = handle.torrent_file() if hasattr(handle, "torrent_file") else None
                if ti is None:
                    return False
                files_obj = ti.files()
                num_pieces = ti.num_pieces()
                prio_val = 7 if enabled else 4
                for idx in range(files_obj.num_files()):
                    fsize = files_obj.file_size(idx)
                    if fsize <= 0:
                        continue
                    first_p = ti.map_file(idx, 0, 1).piece
                    last_p = ti.map_file(idx, max(0, fsize - 1), 1).piece
                    for p_idx in {first_p, last_p}:
                        if 0 <= p_idx < num_pieces:
                            handle.piece_priority(p_idx, prio_val)
                if enabled:
                    self._first_last_uids.add(uid)
                else:
                    self._first_last_uids.discard(uid)
                self._request_resume_save(handle)
                return True
            except Exception as exc:
                logging.warning("set_first_last_piece_priority failed: %s", exc)
                return False

    def set_super_seeding(self, task: Any, enabled: bool) -> bool:
        with self._lock:
            handle = self._get_live_handle(task)
            if handle is None:
                return False
            try:
                tflags = getattr(self._lt, "torrent_flags", None)
                ss_flag = getattr(tflags, "super_seeding", 0)
                if ss_flag and hasattr(handle, "set_flags") and hasattr(handle, "unset_flags"):
                    if enabled:
                        handle.set_flags(ss_flag)
                    else:
                        handle.unset_flags(ss_flag)
                elif hasattr(handle, "super_seeding"):
                    handle.super_seeding(bool(enabled))
                self._request_resume_save(handle)
                return True
            except Exception as exc:
                logging.warning("set_super_seeding failed: %s", exc)
                return False

    def add_peers(self, task: Any, endpoints: Iterable[str]) -> int:
        connected = 0
        with self._lock:
            handle = self._get_live_handle(task)
            if handle is None or not hasattr(handle, "connect_peer"):
                return 0
            for raw in endpoints:
                ep = (raw or "").strip()
                if not ep:
                    continue
                try:
                    if ep.startswith("[") and "]:" in ep:
                        ip_part, port_part = ep[1:].split("]:", 1)
                    elif ":" in ep:
                        ip_part, port_part = ep.rsplit(":", 1)
                    else:
                        continue
                    port = int(port_part.strip())
                    if not (1 <= port <= 65535):
                        continue
                    handle.connect_peer((ip_part.strip(), port))
                    connected += 1
                except Exception as exc:
                    logging.debug("Failed to connect peer %s: %s", ep, exc)
        return connected

    def ban_peer(self, ip: str) -> bool:
        ip_clean = (ip or "").strip()
        if not ip_clean:
            return False
        with self._lock:
            if self._session is None or self._lt is None or not hasattr(self._lt, "ip_filter"):
                return False
            try:
                self._banned_ips.add(ip_clean)
                ipf = self._lt.ip_filter()
                for banned in self._banned_ips:
                    try:
                        ipf.add_rule(banned, banned, 1)
                    except Exception:
                        pass
                self._session.set_ip_filter(ipf)
                return True
            except Exception as exc:
                logging.warning("ban_peer failed for %s: %s", ip_clean, exc)
                return False

    def add_web_seed(self, task: Any, url: str) -> bool:
        u = (url or "").strip()
        if not u.lower().startswith(("http://", "https://")):
            return False
        with self._lock:
            handle = self._get_live_handle(task)
            if handle is None or not hasattr(handle, "add_url_seed"):
                return False
            try:
                handle.add_url_seed(u)
                self._request_resume_save(handle)
                return True
            except Exception as exc:
                logging.warning("add_web_seed failed: %s", exc)
                return False

    def remove_web_seed(self, task: Any, url: str) -> bool:
        u = (url or "").strip()
        if not u:
            return False
        with self._lock:
            handle = self._get_live_handle(task)
            if handle is None or not hasattr(handle, "remove_url_seed"):
                return False
            try:
                handle.remove_url_seed(u)
                self._request_resume_save(handle)
                return True
            except Exception as exc:
                logging.warning("remove_web_seed failed: %s", exc)
                return False

    def move_torrent_storage(self, task: Any, new_dir: str) -> bool:
        if not new_dir:
            return False
        dest = os.path.abspath(new_dir)
        os.makedirs(dest, exist_ok=True)
        task.save_dir = dest
        task.base_save_dir = dest
        if getattr(task, "filename", ""):
            task.filepath = os.path.normpath(os.path.join(dest, task.filename))

        # Check if complete or partial files already exist at dest (or its parent if dest IS the torrent folder)
        rec = self.reconcile_existing_torrent_files(task)
        if rec.get("found"):
            resolved = rec["save_dir"]
            with self._lock:
                handle = self._get_live_handle(task)
                if handle is not None:
                    uid = getattr(task, "uid", "")
                    self._handles.pop(uid, None)
                    self._uid_by_handle_key.pop(self._handle_key(handle), None)
                    try:
                        if self._session is not None and handle.is_valid():
                            self._session.remove_torrent(handle)
                    except Exception:
                        pass
            if rec.get("all_exact"):
                task.seed_mode = True
                task.progress = 100.0
                if rec.get("total_bytes"):
                    task.downloaded_bytes = int(rec["total_bytes"])
                task.pause_flag = False
                task.status = "Seeding"
                return self.start_task(task)
            task.seed_mode = False
            task.status = "Checking Files..."
            return self.start_task(task)

        with self._lock:
            handle = self._get_live_handle(task)
            if handle is None or not hasattr(handle, "move_storage"):
                return True
            try:
                handle.move_storage(dest)
                self._request_resume_save(handle)
                return True
            except Exception as exc:
                logging.warning("move_torrent_storage failed: %s", exc)
                return False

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

    def shutdown(self, timeout_sec: float = 1.5) -> None:
        """Pause session, flush active fastresume files atomically, and tear down non-blockingly."""
        self._stop_event.set()
        worker = self._worker_thread
        if worker is not None and worker.is_alive() and worker is not threading.current_thread():
            worker.join(timeout=0.35)

        with self._lock:
            if self._session is None:
                self._worker_thread = None
                return
            try:
                self._session.pause()
            except Exception:
                pass

            outstanding = 0
            for uid_key, handle in list(self._handles.items()):
                self._save_metadata_cache(uid_key, handle)
                if self._request_resume_save(handle):
                    outstanding += 1

        if outstanding > 0:
            deadline = time.monotonic() + max(0.15, min(float(timeout_sec), 1.5))
            while outstanding > 0 and time.monotonic() < deadline:
                handled = self._drain_alerts_once()
                outstanding -= handled
                if outstanding > 0:
                    time.sleep(0.02)

        with self._lock:
            session_to_close = self._session
            self._handles.clear()
            self._tasks_by_uid.clear()
            self._uid_by_handle_key.clear()
            self._session = None
            self._worker_thread = None

        # Destroying libtorrent's C++ session synchronously can block 2-5+ seconds
        # waiting for DHT/tracker/socket teardown; abort & drop it on a daemon thread.
        if session_to_close is not None:
            def _bg_teardown(sess: Any) -> None:
                try:
                    if hasattr(sess, "abort"):
                        _proxy = sess.abort()
                        del _proxy
                except Exception:
                    pass
                del sess

            threading.Thread(
                target=_bg_teardown,
                args=(session_to_close,),
                name="BrassFork-TorrentTeardown",
                daemon=True,
            ).start()


def parse_torrent_display_name(source: str) -> str:
    """Extract a clean human-readable name from a magnet URI or .torrent file path."""
    text = (source or "").strip().strip('"').strip("'")
    if not text:
        return "Torrent"
    low = text.lower()
    if low.startswith("magnet:?"):
        try:
            qs = urllib.parse.parse_qs(urllib.parse.urlsplit(text).query)
            dn_list = qs.get("dn") or []
            if dn_list and dn_list[0].strip():
                return urllib.parse.unquote_plus(dn_list[0]).strip()
            for xt in qs.get("xt") or []:
                m = re.search(r"urn:bt(?:ih|mh):([A-Za-z0-9]+)", xt, re.IGNORECASE)
                if m:
                    return f"Torrent ({m.group(1)[:12]})"
        except Exception:
            pass
        return "Magnet Torrent"
    if low.startswith("file://"):
        try:
            text = urllib.parse.unquote(urllib.parse.urlsplit(text).path)
            if sys.platform == "win32" and text.startswith("/") and len(text) > 2 and text[2] == ":":
                text = text[1:]
        except Exception:
            pass
    base = os.path.basename(text.rstrip("/\\"))
    if base.lower().endswith(".torrent"):
        base = base[:-8]
    return base.strip() or "Torrent"


def inspect_torrent_file(
    torrent_path: str,
    save_dir: str = ".",
    lt_module: Optional[Any] = None,
) -> Dict[str, Any]:
    """Validate and inspect a .torrent file, returning name, info_hash, total_size, and files."""
    if not torrent_path or not os.path.isfile(torrent_path):
        raise FileNotFoundError(f"Torrent file not found: {torrent_path}")

    if lt_module is not None:
        lt = lt_module
    else:
        libtorrent_installer.activate_installed_libtorrent()
        import libtorrent as lt

    ti = lt.torrent_info(torrent_path)
    validate_torrent_info_paths(ti, save_dir or ".")

    files_out: List[Dict[str, Any]] = []
    total_size = 0
    files_obj = ti.files() if hasattr(ti, "files") else None
    if files_obj is not None and hasattr(files_obj, "num_files"):
        for idx in range(files_obj.num_files()):
            rel_path = files_obj.file_path(idx)
            fsize = int(files_obj.file_size(idx)) if hasattr(files_obj, "file_size") else 0
            files_out.append({"index": idx, "path": rel_path, "size": max(0, fsize)})
            total_size += max(0, fsize)

    if total_size == 0 and hasattr(ti, "total_size"):
        try:
            total_size = int(ti.total_size())
        except Exception:
            pass

    name = ""
    if hasattr(ti, "name"):
        try:
            name = str(ti.name() or "").strip()
        except Exception:
            name = ""
    if not name:
        name = parse_torrent_display_name(torrent_path)

    return {
        "name": name,
        "info_hash": _format_info_hash(ti),
        "total_size": total_size,
        "files": files_out,
    }


def _default_windows_launch_command() -> Tuple[str, str, str]:
    """Return (exe_path, open_command, icon_path) for registering BrassFork on Windows."""
    if getattr(sys, "frozen", False):
        exe = os.path.abspath(sys.executable)
        cmd = f'"{exe}" "%1"'
        icon = f'"{exe}",0'
        return exe, cmd, icon
    py_exe = os.path.abspath(sys.executable)
    script = os.path.abspath(os.path.join(os.path.dirname(__file__), "pyqt_downloader.py"))
    cmd = f'"{py_exe}" "{script}" "%1"'
    ico_file = os.path.abspath(os.path.join(os.path.dirname(__file__), "BrassFork.ico"))
    icon = f'"{ico_file}",0' if os.path.isfile(ico_file) else f'"{py_exe}",0'
    return py_exe, cmd, icon


def register_windows_torrent_associations(
    open_command: Optional[str] = None,
    icon_path: Optional[str] = None,
    winreg_module: Optional[Any] = None,
) -> Tuple[bool, str]:
    """Register BrassFork in HKCU for .torrent files and magnet: links (no admin required)."""
    if winreg_module is None and sys.platform != "win32":
        return False, "Default app registration is only supported on Windows."

    try:
        wr = winreg_module
        if wr is None:
            import winreg as wr
        _, default_cmd, default_icon = _default_windows_launch_command()
        cmd = open_command or default_cmd
        icon = icon_path or default_icon
        root = wr.HKEY_CURRENT_USER

        def _set_val(subkey: str, name: str, value: str) -> None:
            with wr.CreateKey(root, subkey) as k:
                wr.SetValueEx(k, name, 0, wr.REG_SZ, value)

        # 1. .torrent ProgID + OpenWithProgids
        _set_val(r"Software\Classes\BrassFork.Torrent", "", "BitTorrent File")
        _set_val(r"Software\Classes\BrassFork.Torrent\DefaultIcon", "", icon)
        _set_val(r"Software\Classes\BrassFork.Torrent\shell\open\command", "", cmd)
        _set_val(r"Software\Classes\.torrent\OpenWithProgids", "BrassFork.Torrent", "")

        # 2. magnet: ProgID + direct HKCU protocol handler
        _set_val(r"Software\Classes\BrassFork.Magnet", "", "URL:Magnet Protocol")
        _set_val(r"Software\Classes\BrassFork.Magnet", "URL Protocol", "")
        _set_val(r"Software\Classes\BrassFork.Magnet\DefaultIcon", "", icon)
        _set_val(r"Software\Classes\BrassFork.Magnet\shell\open\command", "", cmd)

        _set_val(r"Software\Classes\magnet", "", "URL:Magnet Protocol")
        _set_val(r"Software\Classes\magnet", "URL Protocol", "")
        _set_val(r"Software\Classes\magnet\DefaultIcon", "", icon)
        _set_val(r"Software\Classes\magnet\shell\open\command", "", cmd)

        # 3. Windows Default Apps Capabilities + RegisteredApplications
        _set_val(r"Software\BrassFork\Capabilities", "ApplicationName", "BrassFork")
        _set_val(
            r"Software\BrassFork\Capabilities",
            "ApplicationDescription",
            "BrassFork Download Manager and BitTorrent Client",
        )
        _set_val(r"Software\BrassFork\Capabilities\FileAssociations", ".torrent", "BrassFork.Torrent")
        _set_val(r"Software\BrassFork\Capabilities\URLAssociations", "magnet", "BrassFork.Magnet")
        _set_val(r"Software\RegisteredApplications", "BrassFork", r"Software\BrassFork\Capabilities")

        # Notify Explorer / Windows Settings of association changes
        if winreg_module is None and sys.platform == "win32":
            try:
                import ctypes
                ctypes.windll.shell32.SHChangeNotify(0x08000000, 0x0000, None, None)
            except Exception:
                pass

        return True, "BrassFork is registered for .torrent files and magnet: links."
    except Exception as exc:
        return False, f"Failed to register Windows associations: {exc}"


def _default_windows_create_torrent_command() -> Tuple[str, str]:
    """Return (create_command, icon_path) for the Windows Explorer context menu."""
    if getattr(sys, "frozen", False):
        exe = os.path.abspath(sys.executable)
        return f'"{exe}" --create-torrent "%1"', f'"{exe}",0'
    py_exe = os.path.abspath(sys.executable)
    script = os.path.abspath(os.path.join(os.path.dirname(__file__), "pyqt_downloader.py"))
    ico_file = os.path.abspath(os.path.join(os.path.dirname(__file__), "BrassFork.ico"))
    icon = f'"{ico_file}",0' if os.path.isfile(ico_file) else f'"{py_exe}",0'
    return f'"{py_exe}" "{script}" --create-torrent "%1"', icon


_EXPLORER_CTX_ROOT_KEYS: Tuple[str, str] = (
    r"Software\Classes\*\shell\BrassFork",
    r"Software\Classes\Directory\shell\BrassFork",
)
_EXPLORER_CTX_LEGACY_KEYS: Tuple[str, str] = (
    r"Software\Classes\*\shell\BrassForkCreateTorrent",
    r"Software\Classes\Directory\shell\BrassForkCreateTorrent",
)
_EXPLORER_CTX_SUBVERB = r"shell\CreateTorrent"


def _delete_reg_tree_best_effort(wr, root, subkey: str) -> None:
    """Recursively remove a registry key and its subkeys without failing on missing entries."""
    try:
        with wr.OpenKey(root, subkey) as k:
            children = []
            idx = 0
            while True:
                try:
                    children.append(wr.EnumKey(k, idx))
                    idx += 1
                except OSError:
                    break
        for child in children:
            _delete_reg_tree_best_effort(wr, root, subkey + "\\" + child)
    except OSError:
        pass
    try:
        wr.DeleteKey(root, subkey)
    except OSError:
        pass


def register_windows_explorer_context_menu(
    create_command: Optional[str] = None,
    icon_path: Optional[str] = None,
    winreg_module: Optional[Any] = None,
) -> Tuple[bool, str]:
    """Register a cascading 'BrassFork -> Create .torrent with BrassFork' Explorer submenu (HKCU)."""
    if winreg_module is None and sys.platform != "win32":
        return False, "Explorer context menu registration is only supported on Windows."

    try:
        wr = winreg_module
        if wr is None:
            import winreg as wr
        default_cmd, default_icon = _default_windows_create_torrent_command()
        cmd = create_command or default_cmd
        icon = icon_path or default_icon
        root = wr.HKEY_CURRENT_USER

        def _set_val(subkey: str, name: str, value: str) -> None:
            with wr.CreateKey(root, subkey) as k:
                wr.SetValueEx(k, name, 0, wr.REG_SZ, value)

        # Clean up any legacy flat context menu entries so there are no duplicates.
        for legacy_key in _EXPLORER_CTX_LEGACY_KEYS:
            _delete_reg_tree_best_effort(wr, root, legacy_key)

        for base_key in _EXPLORER_CTX_ROOT_KEYS:
            _set_val(base_key, "MUIVerb", "BrassFork")
            _set_val(base_key, "Icon", icon)
            _set_val(base_key, "SubCommands", "")
            # MultiSelectModel=Player allows selecting many files/folders at once in Explorer.
            _set_val(base_key, "MultiSelectModel", "Player")

            verb_key = base_key + "\\" + _EXPLORER_CTX_SUBVERB
            _set_val(verb_key, "", "Create .torrent with BrassFork")
            _set_val(verb_key, "MUIVerb", "Create .torrent with BrassFork")
            _set_val(verb_key, "Icon", icon)
            _set_val(verb_key, "MultiSelectModel", "Player")
            _set_val(verb_key + r"\command", "", cmd)

        if winreg_module is None and sys.platform == "win32":
            try:
                import ctypes
                ctypes.windll.shell32.SHChangeNotify(0x08000000, 0x0000, None, None)
            except Exception:
                pass

        return True, "Added the 'BrassFork -> Create .torrent with BrassFork' submenu to Windows Explorer."
    except Exception as exc:
        return False, f"Failed to register Explorer context menu: {exc}"


def unregister_windows_explorer_context_menu(
    winreg_module: Optional[Any] = None,
) -> Tuple[bool, str]:
    """Remove the cascading BrassFork submenu (and any legacy flat entries) from Windows Explorer."""
    if winreg_module is None and sys.platform != "win32":
        return False, "Explorer context menu registration is only supported on Windows."

    try:
        wr = winreg_module
        if wr is None:
            import winreg as wr
        root = wr.HKEY_CURRENT_USER

        for base_key in _EXPLORER_CTX_ROOT_KEYS + _EXPLORER_CTX_LEGACY_KEYS:
            _delete_reg_tree_best_effort(wr, root, base_key)

        if winreg_module is None and sys.platform == "win32":
            try:
                import ctypes
                ctypes.windll.shell32.SHChangeNotify(0x08000000, 0x0000, None, None)
            except Exception:
                pass

        return True, "Removed the BrassFork submenu from the Windows Explorer right-click menu."
    except Exception as exc:
        return False, f"Failed to remove Explorer context menu: {exc}"


def get_windows_explorer_context_menu_status(
    winreg_module: Optional[Any] = None,
) -> Dict[str, bool]:
    """Return {'registered': bool, 'files': bool, 'folders': bool} for the cascading Explorer menu."""
    status = {"registered": False, "files": False, "folders": False}
    if winreg_module is None and sys.platform != "win32":
        return status
    try:
        wr = winreg_module
        if wr is None:
            import winreg as wr
        root = wr.HKEY_CURRENT_USER

        def _has_submenu(base_key: str) -> bool:
            try:
                with wr.OpenKey(root, base_key + "\\" + _EXPLORER_CTX_SUBVERB + r"\command") as k:
                    val, _ = wr.QueryValueEx(k, "")
                    return bool(val)
            except OSError:
                return False

        status["files"] = _has_submenu(_EXPLORER_CTX_ROOT_KEYS[0])
        status["folders"] = _has_submenu(_EXPLORER_CTX_ROOT_KEYS[1])
        status["registered"] = bool(status["files"] and status["folders"])
    except Exception:
        pass
    return status


def get_windows_association_status(winreg_module: Optional[Any] = None) -> Dict[str, bool]:
    """Return {'registered': bool, 'torrent': bool, 'magnet': bool} for HKCU registrations."""
    status = {"registered": False, "torrent": False, "magnet": False}
    if winreg_module is None and sys.platform != "win32":
        return status
    try:
        wr = winreg_module
        if wr is None:
            import winreg as wr
        root = wr.HKEY_CURRENT_USER
        try:
            with wr.OpenKey(root, r"Software\RegisteredApplications") as k:
                val, _ = wr.QueryValueEx(k, "BrassFork")
                status["registered"] = bool(val)
        except OSError:
            pass
        try:
            with wr.OpenKey(root, r"Software\Classes\BrassFork.Torrent\shell\open\command") as k:
                val, _ = wr.QueryValueEx(k, "")
                status["torrent"] = bool(val)
        except OSError:
            pass
        try:
            with wr.OpenKey(root, r"Software\Classes\magnet\shell\open\command") as k:
                val, _ = wr.QueryValueEx(k, "")
                status["magnet"] = "brassfork" in str(val).lower() or "pyqt_downloader.py" in str(val).lower()
        except OSError:
            pass
    except Exception:
        pass
    return status


def open_windows_default_apps_settings() -> bool:
    """Open Windows Settings -> Apps -> Default Apps."""
    if sys.platform != "win32":
        return False
    try:
        os.startfile("ms-settings:defaultapps")
        return True
    except Exception:
        return False


def get_ipc_state_path(override_path: Optional[str] = None) -> str:
    """Return the per-user file storing BrassFork's active loopback IPC port and auth token."""
    if override_path:
        return os.path.abspath(override_path)
    return os.path.expanduser("~/.brassfork_ipc.json")


class LoopbackIpcServer:
    """Pure-stdlib authenticated TCP loopback IPC server for single-instance handoff.

    Avoids PyQt6.QtNetwork / PyInstaller bundling issues and works reliably on Windows
    when browsers or Explorer launch BrassFork with magnet: or .torrent arguments.
    """

    def __init__(
        self,
        on_sources: Callable[[List[str]], None],
        state_path: Optional[str] = None,
    ):
        self._on_sources = on_sources
        self.state_path = get_ipc_state_path(state_path)
        self._token = uuid.uuid4().hex
        self._sock: Optional[socket.socket] = None
        self._thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()
        self.port: int = 0

    def start(self) -> bool:
        try:
            srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            srv.bind(("127.0.0.1", 0))
            srv.listen(8)
            srv.settimeout(0.5)
            self._sock = srv
            self.port = int(srv.getsockname()[1])
            meta = json.dumps(
                {"port": self.port, "token": self._token, "pid": os.getpid()}
            ).encode("utf-8")
            _atomic_write_bytes(self.state_path, meta)
            if os.name != "nt":
                try:
                    os.chmod(self.state_path, 0o600)
                except OSError:
                    pass
            self._stop_event.clear()
            self._thread = threading.Thread(
                target=self._serve_loop,
                name="BrassFork-IpcServer",
                daemon=True,
            )
            self._thread.start()
            return True
        except Exception as exc:
            logging.debug("Failed to start loopback IPC server: %s", exc)
            self.stop()
            return False

    def _serve_loop(self) -> None:
        while not self._stop_event.is_set() and self._sock is not None:
            try:
                conn, _ = self._sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            try:
                conn.settimeout(1.5)
                chunks: List[bytes] = []
                total = 0
                oversized = False
                while True:
                    data = conn.recv(4096)
                    if not data:
                        break
                    total += len(data)
                    if total > 256 * 1024:
                        oversized = True
                        break
                    chunks.append(data)
                    if b"\n" in data:
                        break
                if oversized:
                    conn.sendall(b"ERR\n")
                    continue
                raw = b"".join(chunks).decode("utf-8", errors="replace").strip()
                if not raw:
                    continue
                payload = json.loads(raw)
                if not isinstance(payload, dict):
                    conn.sendall(b"ERR\n")
                    continue
                provided_token = payload.get("token")
                if not isinstance(provided_token, str) or not hmac.compare_digest(provided_token, self._token):
                    conn.sendall(b"ERR\n")
                    continue
                sources = [str(s) for s in (payload.get("sources") or []) if s]
                conn.sendall(b"OK\n")
                try:
                    self._on_sources(sources)
                except Exception as cb_exc:
                    logging.debug("IPC callback error: %s", cb_exc)
            except Exception as exc:
                logging.debug("IPC connection error: %s", exc)
            finally:
                try:
                    conn.close()
                except Exception:
                    pass

    def stop(self) -> None:
        self._stop_event.set()
        sock = self._sock
        self._sock = None
        if sock is not None:
            try:
                sock.close()
            except Exception:
                pass
        # Listener thread is a daemon thread; do not block the UI thread waiting for accept() timeout.
        self._thread = None
        try:
            if os.path.isfile(self.state_path):
                with open(self.state_path, "r", encoding="utf-8") as fh:
                    data = json.load(fh)
                if data.get("pid") == os.getpid():
                    os.remove(self.state_path)
        except Exception:
            pass


def send_ipc_sources(
    sources: List[str],
    state_path: Optional[str] = None,
    retries: int = 5,
    retry_delay_sec: float = 0.15,
    timeout_sec: float = 1.5,
) -> bool:
    """Send magnet/.torrent CLI sources (or activation ping) to the running BrassFork instance."""
    path = get_ipc_state_path(state_path)
    payload_sources = list(sources or ["__ACTIVATE__"])
    for attempt in range(max(1, int(retries))):
        try:
            if not os.path.isfile(path):
                if attempt + 1 < retries:
                    time.sleep(retry_delay_sec)
                continue
            with open(path, "r", encoding="utf-8") as fh:
                meta = json.load(fh)
            port = int(meta.get("port", 0))
            token = str(meta.get("token", ""))
            if port <= 0 or not token:
                return False
            msg = (json.dumps({"token": token, "sources": payload_sources}) + "\n").encode("utf-8")
            with socket.create_connection(("127.0.0.1", port), timeout=timeout_sec) as sock:
                sock.settimeout(timeout_sec)
                sock.sendall(msg)
                ack = sock.recv(64).decode("utf-8", errors="replace").strip()
                if ack == "OK":
                    return True
        except Exception:
            pass
        if attempt + 1 < retries:
            time.sleep(retry_delay_sec)
    return False
