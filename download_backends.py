"""Shared download backend abstraction for BrassFork (HTTP + BitTorrent).

Decouples queue management, scheduling, bandwidth caps, and live telemetry from
protocol-specific download engines so HTTP file-host downloads and BitTorrent
swarms share one uniform lifecycle interface.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any, Callable, Dict, Optional

import libtorrent_installer


class BackendType:
    HTTP = "http"
    TORRENT = "torrent"


def detect_backend_type(source: str) -> str:
    """Classify an input link or local path as 'torrent' or 'http'."""
    text = (source or "").strip()
    low = text.lower()
    if low.startswith("magnet:?"):
        return BackendType.TORRENT
    # Strip query/fragment before checking .torrent suffix
    clean = low.split("?", 1)[0].split("#", 1)[0]
    if clean.endswith(".torrent"):
        return BackendType.TORRENT
    return BackendType.HTTP


@dataclass
class DownloadTelemetrySnapshot:
    """Protocol-agnostic speed and progress snapshot for UI & Live Telemetry."""

    download_bps: float = 0.0
    upload_bps: float = 0.0
    progress_pct: float = 0.0
    downloaded_bytes: int = 0
    total_bytes: int = 0
    peers: int = 0
    seeds: int = 0
    ratio: float = 0.0
    status: str = "Queued"


class DownloadBackend(ABC):
    """Common interface implemented by HTTP and BitTorrent download engines."""

    backend_type: str = BackendType.HTTP

    @abstractmethod
    def is_available(self) -> bool:
        """Return True if this backend's runtime dependencies are ready."""

    @abstractmethod
    def can_handle(self, source: str) -> bool:
        """Return True if this backend handles the given URL, magnet, or file."""

    @abstractmethod
    def apply_bandwidth_limit(self, limit_mb_s: float) -> None:
        """Update global download rate cap in MB/s (0 = unlimited)."""

    @abstractmethod
    def get_aggregate_download_bps(self) -> float:
        """Return current combined download throughput in bytes/sec."""

    @abstractmethod
    def shutdown(self) -> None:
        """Gracefully stop background workers and persist state."""


class HttpDownloadBackend(DownloadBackend):
    """Adapter wrapping BrassFork's built-in HTTP / file-host download pipeline."""

    backend_type = BackendType.HTTP

    def __init__(self, speed_provider: Optional[Callable[[], float]] = None):
        self._speed_provider = speed_provider
        self.bandwidth_limit_mb_s: float = 0.0

    def is_available(self) -> bool:
        return True

    def can_handle(self, source: str) -> bool:
        return detect_backend_type(source) == BackendType.HTTP

    def apply_bandwidth_limit(self, limit_mb_s: float) -> None:
        self.bandwidth_limit_mb_s = max(0.0, float(limit_mb_s or 0.0))

    def get_aggregate_download_bps(self) -> float:
        if self._speed_provider is None:
            return 0.0
        try:
            return max(0.0, float(self._speed_provider()))
        except Exception:
            return 0.0

    def shutdown(self) -> None:
        return None


class TorrentDownloadBackend(DownloadBackend):
    """Scaffold for BrassFork's optional libtorrent backend (populated in Task 3)."""

    backend_type = BackendType.TORRENT

    def __init__(self, install_root: Optional[str] = None):
        self._install_root = install_root
        self.bandwidth_limit_mb_s: float = 0.0
        self._session_active = False

    def is_available(self) -> bool:
        return libtorrent_installer.is_libtorrent_installed(override_root=self._install_root)

    def can_handle(self, source: str) -> bool:
        return detect_backend_type(source) == BackendType.TORRENT

    def apply_bandwidth_limit(self, limit_mb_s: float) -> None:
        self.bandwidth_limit_mb_s = max(0.0, float(limit_mb_s or 0.0))

    def get_aggregate_download_bps(self) -> float:
        return 0.0

    def shutdown(self) -> None:
        self._session_active = False


class BackendRegistry:
    """Central registry coordinating HTTP and BitTorrent backends."""

    def __init__(
        self,
        http_backend: Optional[HttpDownloadBackend] = None,
        torrent_backend: Optional[TorrentDownloadBackend] = None,
    ):
        self._backends: Dict[str, DownloadBackend] = {
            BackendType.HTTP: http_backend or HttpDownloadBackend(),
            BackendType.TORRENT: torrent_backend or TorrentDownloadBackend(),
        }

    def get(self, backend_type: str) -> DownloadBackend:
        return self._backends.get(backend_type, self._backends[BackendType.HTTP])

    def route_source(self, source: str) -> DownloadBackend:
        kind = detect_backend_type(source)
        return self.get(kind)

    def is_torrent_ready(self) -> bool:
        return self._backends[BackendType.TORRENT].is_available()

    def apply_bandwidth_limit(self, limit_mb_s: float) -> None:
        for backend in self._backends.values():
            backend.apply_bandwidth_limit(limit_mb_s)

    def total_download_bps(self) -> float:
        return sum(b.get_aggregate_download_bps() for b in self._backends.values())

    def shutdown_all(self) -> None:
        for backend in self._backends.values():
            try:
                backend.shutdown()
            except Exception:
                pass
