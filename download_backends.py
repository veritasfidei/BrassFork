"""Shared download backend abstraction for BrassFork (HTTP + BitTorrent).

Decouples queue management, scheduling, bandwidth caps, pause/cancel/remove
lifecycle, and live telemetry from protocol-specific download engines so HTTP
file-host downloads and BitTorrent swarms share one uniform interface.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any, Callable, Dict, Iterable, List, Optional

import libtorrent_installer


class BackendType:
    HTTP = "http"
    TORRENT = "torrent"


ACTIVE_TRANSFER_STATUSES = (
    "Downloading",
    "Starting...",
    "Fetching Metadata...",
    "Solving CAPTCHA...",
    "Waiting for you to solve CAPTCHA",
)

TERMINAL_DONE_STATUSES = (
    "Completed",
    "Completed ✓",
    "Extracted",
    "Extract Cancelled",
    "Verified",
    "Seeding",
)


def detect_backend_type(source: str) -> str:
    """Classify an input link or local path as 'torrent' or 'http'."""
    text = (source or "").strip()
    low = text.lower()
    if low.startswith("magnet:?"):
        return BackendType.TORRENT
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
    """Common lifecycle interface implemented by HTTP and BitTorrent engines."""

    backend_type: str = BackendType.HTTP

    @abstractmethod
    def is_available(self) -> bool:
        """Return True if this backend's runtime dependencies are ready."""

    @abstractmethod
    def can_handle(self, source: str) -> bool:
        """Return True if this backend handles the given URL, magnet, or file."""

    @abstractmethod
    def start_task(self, task: Any) -> bool:
        """Start or resume downloading a task. Returns True if launched."""

    @abstractmethod
    def pause_task(self, task: Any) -> None:
        """Pause an active or pending task."""

    @abstractmethod
    def cancel_task(self, task: Any) -> None:
        """Cancel a task cleanly."""

    @abstractmethod
    def remove_task(self, task: Any, delete_files: bool = False) -> None:
        """Detach a task from this backend (and optionally remove local files)."""

    def stop_seeding(self, task: Any) -> bool:
        """Stop seeding a completed task while keeping local files (no-op for HTTP)."""
        return False

    def is_task_seeding(self, task: Any) -> bool:
        """Return True iff task has an active seeding handle (always False for HTTP)."""
        return False

    @abstractmethod
    def poll_tasks(self, tasks: Iterable[Any]) -> None:
        """Refresh live progress/speed/peer state for tasks owned by this backend."""

    @abstractmethod
    def apply_bandwidth_limit(self, limit_mb_s: float) -> None:
        """Update global download rate cap in MB/s (0 = unlimited)."""

    @abstractmethod
    def get_aggregate_download_bps(self, tasks: Optional[Iterable[Any]] = None) -> float:
        """Return current combined download throughput in bytes/sec."""

    @abstractmethod
    def shutdown(self) -> None:
        """Gracefully stop background workers and persist state."""


class HttpDownloadBackend(DownloadBackend):
    """Adapter wrapping BrassFork's built-in HTTP / file-host download pipeline."""

    backend_type = BackendType.HTTP

    def __init__(
        self,
        worker_starter: Optional[Callable[[Any], None]] = None,
        speed_provider: Optional[Callable[[], float]] = None,
    ):
        self._worker_starter = worker_starter
        self._speed_provider = speed_provider
        self.bandwidth_limit_mb_s: float = 0.0

    def is_available(self) -> bool:
        return True

    def can_handle(self, source: str) -> bool:
        return detect_backend_type(source) == BackendType.HTTP

    _PAUSABLE_STATUSES = frozenset({
        "Downloading",
        "Pending",
        "Starting...",
        "Solving CAPTCHA...",
        "Waiting for you to solve CAPTCHA",
        "Resolving Container...",
    })

    @classmethod
    def _is_pausable_status(cls, status: Any) -> bool:
        return status in cls._PAUSABLE_STATUSES or (
            isinstance(status, str) and status.startswith("Waiting (")
        )

    def start_task(self, task: Any) -> bool:
        if getattr(task, "_http_worker_active", False):
            return False
        task.pause_flag = False
        task.cancel_flag = False
        task.error_message = ""
        task._run_token = getattr(task, "_run_token", 0) + 1
        task.status = "Starting..."
        if self._worker_starter is not None:
            task._http_worker_active = True
            try:
                self._worker_starter(task)
            except Exception:
                task._http_worker_active = False
                raise
        return True

    def pause_task(self, task: Any) -> None:
        status = getattr(task, "status", "")
        if self._is_pausable_status(status):
            task.pause_flag = True
            task._run_token = getattr(task, "_run_token", 0) + 1
            task.speed = 0.0
            task.status = "Pausing..." if status == "Downloading" else "Paused"

    def cancel_task(self, task: Any) -> None:
        status = getattr(task, "status", "")
        if status == "Extracting...":
            task.cancel_flag = True
        elif self._is_pausable_status(status) or status in ("Paused", "Pausing...", "Queued", "CAPTCHA Timeout"):
            task.cancel_flag = True
            task.pause_flag = False
            task._run_token = getattr(task, "_run_token", 0) + 1
            task.speed = 0.0
            task.status = "Cancelled"

    def remove_task(self, task: Any, delete_files: bool = False) -> None:
        self.cancel_task(task)

    def poll_tasks(self, tasks: Iterable[Any]) -> None:
        # HTTP worker threads push progress/speed onto DownloadTask directly.
        return None

    def apply_bandwidth_limit(self, limit_mb_s: float) -> None:
        self.bandwidth_limit_mb_s = max(0.0, float(limit_mb_s or 0.0))

    def get_aggregate_download_bps(self, tasks: Optional[Iterable[Any]] = None) -> float:
        if self._speed_provider is not None:
            try:
                return max(0.0, float(self._speed_provider()))
            except Exception:
                return 0.0
        if tasks is None:
            return 0.0
        total_mb_s = sum(
            max(0.0, float(getattr(t, "speed", 0.0) or 0.0))
            for t in tasks
            if getattr(t, "backend_type", BackendType.HTTP) == BackendType.HTTP
            and getattr(t, "status", "") == "Downloading"
        )
        return total_mb_s * 1024.0 * 1024.0

    def shutdown(self) -> None:
        return None


class TorrentDownloadBackend(DownloadBackend):
    """Backend adapter for BrassFork's optional libtorrent engine.

    Delegates live session operations to an attached `engine` (wired in Task 3)
    while handling uninstalled/disabled states cleanly with zero crashes.
    """

    backend_type = BackendType.TORRENT

    def __init__(self, install_root: Optional[str] = None, engine: Optional[Any] = None):
        self._install_root = install_root
        self._engine = engine
        self.bandwidth_limit_mb_s: float = 0.0
        self._torrent_config: Optional[Dict[str, Any]] = None

    @property
    def engine(self) -> Optional[Any]:
        return self._engine

    def attach_engine(self, engine: Any) -> None:
        """Attach a live torrent engine instance and sync current rate limits and config."""
        self._engine = engine
        if self._engine is not None and hasattr(self._engine, "apply_bandwidth_limit"):
            self._engine.apply_bandwidth_limit(self.bandwidth_limit_mb_s)
        if self._engine is not None and self._torrent_config is not None and hasattr(self._engine, "update_torrent_config"):
            self._engine.update_torrent_config(self._torrent_config)

    def update_torrent_config(self, config: Dict[str, Any]) -> None:
        """Store and apply updated BitTorrent security, privacy, and seeding settings."""
        self._torrent_config = dict(config or {})
        if self._engine is not None and hasattr(self._engine, "update_torrent_config"):
            self._engine.update_torrent_config(self._torrent_config)

    def is_available(self) -> bool:
        return libtorrent_installer.is_libtorrent_installed(override_root=self._install_root)

    def can_handle(self, source: str) -> bool:
        return detect_backend_type(source) == BackendType.TORRENT

    def start_task(self, task: Any) -> bool:
        if not self.is_available():
            task.status = "Error"
            task.error_message = (
                "BitTorrent support is not installed. "
                "Install it in File -> Settings -> BitTorrent."
            )
            return False
        if self._engine is None:
            task.status = "Error"
            task.error_message = "BitTorrent engine is not initialized yet."
            return False
        task.pause_flag = False
        task.cancel_flag = False
        task.error_message = ""
        task.status = "Starting..."
        return bool(self._engine.start_task(task))

    def pause_task(self, task: Any) -> None:
        if task.status not in ("Cancelled", "Completed", "Completed ✓", "Extracted"):
            task.pause_flag = True
            if self._engine is not None and hasattr(self._engine, "pause_task"):
                self._engine.pause_task(task)
            else:
                task.status = "Paused"
            task.status = "Paused"

    def cancel_task(self, task: Any) -> None:
        if task.status in ("Extracting...", "Verifying..."):
            task.cancel_flag = True
            return
        if task.status in ("Downloading", "Pending", "Paused", "Starting...", "Fetching Metadata...", "Queued", "Seeding"):
            task.cancel_flag = True
            task.pause_flag = False
            if self._engine is not None and hasattr(self._engine, "cancel_task"):
                self._engine.cancel_task(task)
            task.status = "Cancelled"

    def stop_seeding(self, task: Any) -> bool:
        if self._engine is not None and hasattr(self._engine, "stop_seeding"):
            return bool(self._engine.stop_seeding(task))
        if getattr(task, "status", "") == "Seeding":
            task.progress = 100.0
            task.speed = 0.0
            task.upload_speed = 0.0
            task.status = "Completed"
            return True
        return False

    def is_task_seeding(self, task: Any) -> bool:
        if self._engine is not None and hasattr(self._engine, "is_task_seeding"):
            return bool(self._engine.is_task_seeding(task))
        return False

    def remove_task(self, task: Any, delete_files: bool = False) -> None:
        task.cancel_flag = True
        if self._engine is not None and hasattr(self._engine, "remove_task"):
            self._engine.remove_task(task, delete_files=delete_files)

    def poll_tasks(self, tasks: Iterable[Any]) -> None:
        if self._engine is None or not hasattr(self._engine, "poll_tasks"):
            return
        torrent_tasks = [
            t for t in tasks
            if getattr(t, "backend_type", BackendType.HTTP) == BackendType.TORRENT
        ]
        if torrent_tasks:
            self._engine.poll_tasks(torrent_tasks)

    def apply_bandwidth_limit(self, limit_mb_s: float) -> None:
        self.bandwidth_limit_mb_s = max(0.0, float(limit_mb_s or 0.0))
        if self._engine is not None and hasattr(self._engine, "apply_bandwidth_limit"):
            self._engine.apply_bandwidth_limit(self.bandwidth_limit_mb_s)

    def get_aggregate_download_bps(self, tasks: Optional[Iterable[Any]] = None) -> float:
        if self._engine is not None and hasattr(self._engine, "get_aggregate_download_bps"):
            try:
                return max(0.0, float(self._engine.get_aggregate_download_bps()))
            except Exception:
                pass
        if tasks is None:
            return 0.0
        total_mb_s = sum(
            max(0.0, float(getattr(t, "speed", 0.0) or 0.0))
            for t in tasks
            if getattr(t, "backend_type", BackendType.HTTP) == BackendType.TORRENT
            and getattr(t, "status", "") == "Downloading"
        )
        return total_mb_s * 1024.0 * 1024.0

    def shutdown(self) -> None:
        if self._engine is not None and hasattr(self._engine, "shutdown"):
            self._engine.shutdown()


class BackendRegistry:
    """Central registry coordinating HTTP and BitTorrent download backends."""

    def __init__(
        self,
        http_backend: Optional[HttpDownloadBackend] = None,
        torrent_backend: Optional[TorrentDownloadBackend] = None,
    ):
        self._backends: Dict[str, DownloadBackend] = {
            BackendType.HTTP: http_backend or HttpDownloadBackend(),
            BackendType.TORRENT: torrent_backend or TorrentDownloadBackend(),
        }

    def register(self, backend_type: str, backend: DownloadBackend) -> None:
        self._backends[backend_type] = backend

    @property
    def torrent_backend(self) -> DownloadBackend:
        return self._backends[BackendType.TORRENT]

    @property
    def torrent_engine(self) -> Optional[Any]:
        tb = self._backends.get(BackendType.TORRENT)
        if tb is None:
            return None
        return getattr(tb, "_engine", None) or getattr(tb, "engine", None)

    def get(self, backend_type: str) -> DownloadBackend:
        return self._backends.get(backend_type, self._backends[BackendType.HTTP])

    def for_task(self, task: Any) -> DownloadBackend:
        kind = getattr(task, "backend_type", None) or detect_backend_type(getattr(task, "link", ""))
        return self.get(kind)

    def route_source(self, source: str) -> DownloadBackend:
        return self.get(detect_backend_type(source))

    def is_torrent_ready(self) -> bool:
        return self._backends[BackendType.TORRENT].is_available()

    def start_task(self, task: Any) -> bool:
        return self.for_task(task).start_task(task)

    def pause_task(self, task: Any) -> None:
        self.for_task(task).pause_task(task)

    def cancel_task(self, task: Any) -> None:
        self.for_task(task).cancel_task(task)

    def is_task_seeding(self, task: Any) -> bool:
        return bool(self.for_task(task).is_task_seeding(task))

    def stop_seeding(self, task: Any) -> bool:
        return bool(self.for_task(task).stop_seeding(task))

    def remove_task(self, task: Any, delete_files: bool = False) -> None:
        self.for_task(task).remove_task(task, delete_files=delete_files)

    def poll_all(self, tasks: Iterable[Any]) -> None:
        task_list: List[Any] = list(tasks)
        for backend in self._backends.values():
            try:
                backend.poll_tasks(task_list)
            except Exception:
                pass

    def apply_bandwidth_limit(self, limit_mb_s: float) -> None:
        for backend in self._backends.values():
            backend.apply_bandwidth_limit(limit_mb_s)

    def update_torrent_config(self, config: Dict[str, Any]) -> None:
        torrent_backend = self._backends.get(BackendType.TORRENT)
        if torrent_backend is not None and hasattr(torrent_backend, "update_torrent_config"):
            torrent_backend.update_torrent_config(config)

    def total_download_bps(self, tasks: Optional[Iterable[Any]] = None) -> float:
        task_list = list(tasks) if tasks is not None else None
        return sum(b.get_aggregate_download_bps(task_list) for b in self._backends.values())

    def total_download_mb_s(self, tasks: Optional[Iterable[Any]] = None) -> float:
        return self.total_download_bps(tasks) / (1024.0 * 1024.0)

    def shutdown_all(self) -> None:
        for backend in self._backends.values():
            try:
                backend.shutdown()
            except Exception:
                pass
