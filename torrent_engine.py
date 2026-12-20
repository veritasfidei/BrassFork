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
        cfg["seed_ratio_limit"] = round(max(0.0, min(50.0, float(raw_ratio))), 2)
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
    filename = (getattr(task, "filename", "") or "").strip()
    if filename and "\x00" not in filename and not filename.startswith("magnet:"):
        if not os.path.isabs(filename) and ".." not in filename.replace("\\", "/").split("/"):
            candidates.append(os.path.join(resolved_root, filename))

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
                return bool(getattr(st, "is_seeding", False)) and not bool(getattr(st, "paused", False))
            except Exception:
                return False

    def remove_task(self, task: Any, delete_files: bool = False) -> None:
        uid = getattr(task, "uid", "")
        removed_live = False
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
                        removed_live = True
                    except Exception as exc:
                        logging.warning("Error removing torrent %s: %s", uid, exc)

        if delete_files and not removed_live:
            safe_delete_torrent_payload(task)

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
        raw_limit = self._torrent_config.get("seed_ratio_limit", DEFAULT_SEED_RATIO_LIMIT)
        limit = DEFAULT_SEED_RATIO_LIMIT if raw_limit is None else max(0.0, float(raw_limit))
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
                            if task.status not in ACTIVE_POST_PROCESS_STATUSES and task.status not in TERMINAL_POST_PROCESS_STATUSES:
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
                        if task.status not in PROTECTED_TORRENT_STATUSES:
                            task.status = "Paused"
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
            for handle in list(self._handles.values()):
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
