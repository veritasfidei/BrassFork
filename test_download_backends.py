"""Unit tests for Task 2: shared HTTP/Torrent download backend abstraction & lifecycle."""

import tempfile
import unittest
from types import SimpleNamespace

from download_backends import (
    ACTIVE_TRANSFER_STATUSES,
    BackendRegistry,
    BackendType,
    HttpDownloadBackend,
    TorrentDownloadBackend,
    detect_backend_type,
)


def _make_task(link: str, status: str = "Pending", speed: float = 0.0):
    return SimpleNamespace(
        link=link,
        backend_type=detect_backend_type(link),
        status=status,
        speed=speed,
        upload_speed=0.0,
        peers=0,
        seeds=0,
        ratio=0.0,
        pause_flag=False,
        cancel_flag=False,
        error_message="",
    )


class _MockTorrentEngine:
    def __init__(self):
        self.started = []
        self.paused = []
        self.cancelled = []
        self.removed = []
        self.polled = 0
        self.limit = None
        self.shut_down = False
        self.agg_bps = 8.0 * 1024.0 * 1024.0

    def start_task(self, task):
        self.started.append(task)
        task.status = "Downloading"
        return True

    def pause_task(self, task):
        self.paused.append(task)

    def cancel_task(self, task):
        self.cancelled.append(task)

    def remove_task(self, task, delete_files=False):
        self.removed.append((task, delete_files))

    def poll_tasks(self, tasks):
        self.polled += 1
        for t in tasks:
            t.peers = 14
            t.seeds = 6
            t.speed = 8.0

    def apply_bandwidth_limit(self, limit_mb_s):
        self.limit = limit_mb_s

    def get_aggregate_download_bps(self):
        return self.agg_bps

    def update_torrent_config(self, cfg):
        self.last_config = dict(cfg)

    def shutdown(self):
        self.shut_down = True


class TestDownloadBackends(unittest.TestCase):
    def test_detect_backend_type_classifies_magnets_torrents_and_http(self):
        self.assertEqual(
            detect_backend_type("magnet:?xt=urn:btih:0123456789abcdef0123456789abcdef01234567"),
            BackendType.TORRENT,
        )
        self.assertEqual(detect_backend_type("C:\\Downloads\\ubuntu.torrent"), BackendType.TORRENT)
        self.assertEqual(detect_backend_type("https://example.com/file.torrent?dl=1"), BackendType.TORRENT)
        self.assertEqual(detect_backend_type("https://example.com/archive.part1.rar"), BackendType.HTTP)
        self.assertEqual(detect_backend_type(""), BackendType.HTTP)

    def test_http_backend_lifecycle_start_pause_cancel(self):
        launched = []
        http_b = HttpDownloadBackend(worker_starter=lambda t: launched.append(t))
        reg = BackendRegistry(http_backend=http_b)

        task = _make_task("https://example.com/game.part1.rar", status="Pending")
        self.assertTrue(reg.start_task(task))
        self.assertEqual(launched, [task])
        self.assertEqual(task.status, "Starting...")
        self.assertIn(task.status, ACTIVE_TRANSFER_STATUSES)

        task.status = "Downloading"
        reg.pause_task(task)
        self.assertTrue(task.pause_flag)
        self.assertEqual(task.status, "Pausing...")

        task.status = "Downloading"
        reg.cancel_task(task)
        self.assertTrue(task.cancel_flag)
        self.assertEqual(task.status, "Cancelled")

    def test_torrent_backend_fails_cleanly_when_not_installed(self):
        with tempfile.TemporaryDirectory() as empty_root:
            tor_b = TorrentDownloadBackend(install_root=empty_root)
            reg = BackendRegistry(torrent_backend=tor_b)

            task = _make_task("magnet:?xt=urn:btih:0123456789abcdef0123456789abcdef01234567")
            self.assertFalse(reg.start_task(task))
            self.assertEqual(task.status, "Error")
            self.assertIn("File -> Settings -> BitTorrent", task.error_message)

    def test_mixed_http_and_torrent_registry_dispatch_polling_and_shutdown(self):
        engine = _MockTorrentEngine()
        http_b = HttpDownloadBackend()
        tor_b = TorrentDownloadBackend()
        tor_b.is_available = lambda: True  # Simulate installed libtorrent
        tor_b.attach_engine(engine)
        reg = BackendRegistry(http_backend=http_b, torrent_backend=tor_b)

        http_task = _make_task("https://example.com/a.rar", status="Downloading", speed=4.0)
        tor_task = _make_task("magnet:?xt=urn:btih:abc", status="Pending")

        self.assertTrue(reg.start_task(tor_task))
        self.assertEqual(engine.started, [tor_task])
        self.assertEqual(tor_task.status, "Downloading")

        reg.poll_all([http_task, tor_task])
        self.assertEqual(engine.polled, 1)
        self.assertEqual(tor_task.peers, 14)
        self.assertEqual(tor_task.seeds, 6)

        reg.apply_bandwidth_limit(30.0)
        self.assertEqual(http_b.bandwidth_limit_mb_s, 30.0)
        self.assertEqual(engine.limit, 30.0)

        reg.update_torrent_config({"bind_interface": "wg0", "seed_ratio_limit": 1.5})
        self.assertEqual(engine.last_config["bind_interface"], "wg0")
        self.assertEqual(engine.last_config["seed_ratio_limit"], 1.5)

        # 4.0 MB/s HTTP + 8.0 MB/s Torrent = 12.0 MB/s combined
        self.assertAlmostEqual(reg.total_download_mb_s([http_task, tor_task]), 12.0, places=3)

        reg.pause_task(tor_task)
        self.assertEqual(engine.paused, [tor_task])
        self.assertEqual(tor_task.status, "Paused")

        reg.remove_task(tor_task, delete_files=True)
        self.assertEqual(engine.removed, [(tor_task, True)])

        self.assertIs(reg.torrent_backend.engine, engine)
        reg.shutdown_all()
        self.assertTrue(engine.shut_down)




class TestStopSeedingRegistry(unittest.TestCase):
    def test_stop_seeding_routes_torrent_and_ignores_http(self):
        from types import SimpleNamespace

        class _FakeEngine:
            def __init__(self):
                self.stopped = []
            def stop_seeding(self, task):
                self.stopped.append(task)
                task.status = "Completed"
                task.upload_speed = 0.0
                return True

        eng = _FakeEngine()
        reg = BackendRegistry(
            http_backend=HttpDownloadBackend(),
            torrent_backend=TorrentDownloadBackend(engine=eng),
        )
        http_t = SimpleNamespace(backend_type="http", link="https://example.com/a.zip", status="Completed")
        tor_t = SimpleNamespace(backend_type="torrent", link="magnet:?xt=urn:btih:abc", status="Seeding", upload_speed=1.2)
        self.assertFalse(reg.stop_seeding(http_t))
        self.assertTrue(reg.stop_seeding(tor_t))
        self.assertEqual(eng.stopped, [tor_t])
        self.assertEqual(tor_t.status, "Completed")


    def test_http_pause_and_cancel_during_captcha_and_resolving_states(self):
        launched = []
        http_b = HttpDownloadBackend(worker_starter=lambda t: launched.append(t))
        reg = BackendRegistry(http_backend=http_b)

        for status in (
            "Solving CAPTCHA...",
            "Waiting for you to solve CAPTCHA",
            "Resolving Container...",
            "Waiting (12s)...",
        ):
            task = _make_task("https://fuckingfast.co/abc123#game.part1.rar", status=status, speed=1.5)
            reg.pause_task(task)
            self.assertTrue(task.pause_flag, f"pause_flag not set for {status}")
            self.assertEqual(task.status, "Paused", f"status not Paused for {status}")
            self.assertEqual(task.speed, 0.0)
            self.assertGreaterEqual(getattr(task, "_run_token", 0), 1)

            task2 = _make_task("https://fuckingfast.co/abc123#game.part2.rar", status=status, speed=1.5)
            reg.cancel_task(task2)
            self.assertTrue(task2.cancel_flag, f"cancel_flag not set for {status}")
            self.assertFalse(task2.pause_flag)
            self.assertEqual(task2.status, "Cancelled", f"status not Cancelled for {status}")
            self.assertEqual(task2.speed, 0.0)

    def test_http_start_task_skips_while_prior_worker_is_winding_down(self):
        launched = []
        http_b = HttpDownloadBackend(worker_starter=lambda t: launched.append(t))
        task = _make_task("https://fuckingfast.co/abc123#game.part1.rar", status="Pending")
        task._http_worker_active = True
        self.assertFalse(http_b.start_task(task))
        self.assertEqual(launched, [])
        self.assertEqual(task.status, "Pending")

        task._http_worker_active = False
        self.assertTrue(http_b.start_task(task))
        self.assertEqual(launched, [task])
        self.assertEqual(task.status, "Starting...")


if __name__ == "__main__":
    unittest.main()
